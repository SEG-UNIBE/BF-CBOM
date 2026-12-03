import datetime as dt
import io
import json
import os
import time
import uuid
import zipfile

import redis
import requests
import streamlit as st

from common.cbom_analysis import (
    create_component_match_instruction,
)
from common.config import EXPERIMENT_MEMORY_BUDGET_GB, GITHUB_CACHE_TTL_SEC, GITHUB_TOKEN
from common.jobs import EXPERIMENT_ROUTE_PREFIX, JOB_ROUTING_KEY, tool_supports  # noqa: F401  re-exported
from common.models import ComponentMatchJobInstruction, Inspection
from common.tools_registry import load_tools, plan_waves, tool_memory_gb
from common.utils import repo_dict_to_info, resolve_remote_commit
from coordinator.logger_config import logger


# ----- Job instruction helper -----
def create_job_instruction(repo: dict, worker: str, job_id: str):
    """Construct a JobInstruction object."""

    from common.models import JobInstruction

    repo_info = repo_dict_to_info(repo)
    job_instr = JobInstruction(job_id=job_id, tool=worker, repo_info=repo_info)
    logger.info(
        "New JobInstruction created: %r \t (%r on %r)",
        job_instr.job_id,
        job_instr.tool,
        job_instr.repo_info.full_name,
    )
    return job_instr


def collect_repo_cboms(
    r: redis.Redis,
    insp_id: str,
    repo_full_name: str,
    workers: list[str],
) -> dict[str, str]:
    job_idx = r.hgetall(f"insp:{insp_id}:job_index") or {}
    cboms: dict[str, str] = {}

    for worker in workers:
        job_id = job_idx.get(pair_key(repo_full_name, worker))
        if not job_id:
            continue
        job_meta = r.hgetall(f"insp:{insp_id}:job:{job_id}") or {}
        if job_meta.get("status") != "completed":
            continue
        raw = job_meta.get("result_json")
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        cbom_text = payload.get("json")
        if not cbom_text:
            continue
        cboms[worker] = cbom_text

    return cboms


def prepare_component_match_instruction(
    r: redis.Redis,
    insp_id: str,
    repo: dict,
    exclude_types: bool = True,
) -> ComponentMatchJobInstruction | None:
    workers = get_insp_workers(r, insp_id)
    full_name = (repo.get("full_name") or "").strip()
    if not full_name:
        return None
    cbom_map = collect_repo_cboms(r, insp_id, full_name, workers)
    return create_component_match_instruction(
        repo,
        insp_id,
        cbom_map,
        exclude_types=exclude_types,
    )


def enqueue_component_match_instruction(
    r: redis.Redis,
    instruction: ComponentMatchJobInstruction,
    queue_name: str,
) -> None:
    """Push a component match instruction onto the worker queue."""
    logger.info(f"enqueue, job id: {instruction.job_id} to {queue_name}")
    r.rpush(queue_name, instruction.to_json())


# ----- GitHub enrichment helpers (module-level, cache-aware) -----


def _cache_ttl_seconds() -> int:
    return int(GITHUB_CACHE_TTL_SEC)


def _github_headers(token: str | None) -> dict:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def fetch_repo_meta(r: redis.Redis, fullname: str, token: str | None) -> dict | None:
    """Fetch /repos metadata with Redis caching (stars, default_branch, etc)."""
    try:
        key = f"gh:repo:{fullname}:meta"
        cached = r.get(key)
        if cached:
            try:
                return json.loads(cached)
            except Exception:
                pass
        url = f"https://api.github.com/repos/{fullname}"
        resp = requests.get(url, headers=_github_headers(token), timeout=10)
        if resp.status_code == 200:
            data = resp.json() or {}
            try:
                r.set(key, json.dumps(data), ex=_cache_ttl_seconds())
            except Exception:
                pass
            return data
    except Exception:
        pass
    return None


def fetch_default_branch(r: redis.Redis, fullname: str, token: str | None) -> str | None:
    meta = fetch_repo_meta(r, fullname, token)
    if isinstance(meta, dict):
        return meta.get("default_branch")
    return None


def fetch_top_language(r: redis.Redis, fullname: str, token: str | None) -> str | None:
    """Return the dominant language by bytes using /languages with caching."""
    try:
        key = f"gh:repo:{fullname}:languages"
        cached = r.get(key)
        if cached:
            try:
                data = json.loads(cached) or {}
                if isinstance(data, dict) and data:
                    return max(data.items(), key=lambda kv: kv[1])[0]
            except Exception:
                pass
        url = f"https://api.github.com/repos/{fullname}/languages"
        resp = requests.get(url, headers=_github_headers(token), timeout=10)
        if resp.status_code == 200:
            data = resp.json() or {}
            try:
                r.set(key, json.dumps(data), ex=_cache_ttl_seconds())
            except Exception:
                pass
            if isinstance(data, dict) and data:
                return max(data.items(), key=lambda kv: kv[1])[0]
    except Exception:
        pass
    return None


# ----- Core helpers -----


def now_iso() -> str:
    """Return current UTC time in ISO-8601 format with Z suffix (no micros)."""
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@st.cache_resource(show_spinner=False)
def get_redis() -> redis.Redis:
    """Return a cached Redis client, halting Streamlit app on connection error."""
    host = os.getenv("REDIS_HOST", "localhost")
    port = int(os.getenv("REDIS_PORT", "6379"))
    r = redis.Redis(host=host, port=port, decode_responses=True)
    try:
        r.ping()
    except redis.exceptions.RedisError as e:
        st.error(f"Cannot connect to Redis at {host}:{port}: {e}")
        st.stop()
    return r


# ----- Worker liveness -----


def get_worker_liveness(r: redis.Redis, workers: list[str]) -> dict[str, dict | None]:
    """Return worker -> heartbeat payload ({state, job_id, ts}) or None when the worker is down.

    Workers refresh `worker:<name>:alive` (see common.worker.publish_heartbeat); the key
    expires on its own, so a missing key means no live process is consuming that queue.
    """
    names = list(workers or [])
    if not names:
        return {}
    pipe = r.pipeline()
    for name in names:
        pipe.get(f"worker:{name}:alive")
    out: dict[str, dict | None] = {}
    for name, raw in zip(names, pipe.execute(), strict=True):
        payload = None
        if raw:
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {"state": "unknown"}
        out[name] = payload
    return out


def dead_workers(r: redis.Redis, workers: list[str]) -> list[str]:
    """Names from `workers` that currently have no live process."""
    return [name for name, payload in get_worker_liveness(r, workers).items() if payload is None]


# ----- Inspection schema helpers -----


def list_inspections(r: redis.Redis) -> list[tuple[str, dict[str, str]]]:
    """Return list of (insp_id, meta) sorted newest-first by created/started timestamp.

    Falls back to a minimal timestamp when parsing fails so newer items float to top.
    """
    ids = list(r.smembers("inspects"))
    items: list[tuple[str, dict[str, str], str]] = []
    for bid in ids:
        meta = r.hgetall(f"insp:{bid}") or {}
        created = meta.get("created_at") or meta.get("started_at") or ""
        items.append((bid, meta, created))

    def _parse_iso(s: str) -> dt.datetime:
        """Parse ISO timestamp, always returning offset-aware datetime for consistent comparison."""
        if not s:
            return dt.datetime.min.replace(tzinfo=dt.UTC)
        try:
            parsed = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            # Ensure offset-aware for consistent comparison
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt.UTC)
            return parsed
        except Exception:
            return dt.datetime.min.replace(tzinfo=dt.UTC)

    items.sort(key=lambda t: _parse_iso(t[2]), reverse=True)
    return [(bid, meta) for (bid, meta, _) in items]


def get_insp_meta(r: redis.Redis, insp_id: str) -> dict[str, str]:
    """Return inspection metadata hash as a plain dict (may be empty)."""
    return r.hgetall(f"insp:{insp_id}") or {}


def get_insp_repos(r: redis.Redis, insp_id: str) -> list[dict]:
    """Return the list of repository dicts snapshot for an inspection."""
    items = r.lrange(f"insp:{insp_id}:repos", 0, -1) or []
    return [json.loads(x) for x in items]


def get_insp_workers(r: redis.Redis, insp_id: str) -> list[str]:
    """Return the list of worker names associated with an inspection."""
    meta = get_insp_meta(r, insp_id)
    try:
        return json.loads(meta.get("workers_json", "[]"))
    except Exception:
        return []


def pair_key(repo_full_name: str, worker: str) -> str:
    """Return a stable join key for repo/worker pairs used in Redis indices."""
    return f"{repo_full_name}|{worker}"


# Global hash job_id -> insp_id, so any poller can route any worker result.
# JOB_ROUTING_KEY / EXPERIMENT_ROUTE_PREFIX live in common/jobs.py (workers use them to mark jobs running).
# Routing targets with the experiment prefix are batch experiments (misc/cli experiment), not inspections:
# their results are forwarded untouched to `results:exp:<name>` for the runner to persist.
# Statuses that count a job as done for progress purposes.
TERMINAL_JOB_STATUSES = ("completed", "failed", "cancelled", "unsupported")
UNSUPPORTED_STATUS = "unsupported"
# Flat job-hash fields that are enough to render status/duration/size without the CBOM body.
JOB_SUMMARY_FIELDS = ("status", "worker_status", "duration_sec", "size_bytes", "started_at")


def job_fields_from_result(job_dict: dict) -> dict[str, str]:
    """Flatten the cheap-to-read parts of a worker JobResult into hash fields.

    Readers use these instead of re-parsing `result_json` (which embeds the whole CBOM).
    """
    worker_status = str(job_dict.get("status") or "error")
    fields = {
        "worker_status": worker_status,  # ok | timeout | error
        "received_at": now_iso(),
        "result_json": json.dumps(job_dict, ensure_ascii=False),
    }
    dur = job_dict.get("duration_sec")
    if isinstance(dur, int | float):
        fields["duration_sec"] = f"{float(dur):.3f}"
    size = job_dict.get("size_bytes")
    if size is None:
        size = len((job_dict.get("json") or "").encode("utf-8"))
    fields["size_bytes"] = str(int(size))
    return fields


def job_status_key(meta: dict) -> str:
    """Map a job hash to a canonical UI status key (see common.utils._STATUS_META).

    Hash values: held | fired (= queued) | running | completed | failed | cancelled | unsupported.
    """
    stt = (meta.get("status") or "").lower()
    if stt in ("completed", "cancelled", "unsupported", "running", "held"):
        return stt
    if stt == "failed":
        return "timeout" if (meta.get("worker_status") or "").lower() == "timeout" else "failed"
    return "queued"


def job_status_counts(r: redis.Redis, insp_id: str) -> dict[str, int]:
    """The inspection's jobs per stored status (held, fired, running, completed, failed, cancelled, unsupported), in
    one pipelined round-trip."""
    jobs = r.lrange(f"insp:{insp_id}:jobs", 0, -1) or []
    pipe = r.pipeline()
    for job_id in jobs:
        pipe.hget(f"insp:{insp_id}:job:{job_id}", "status")
    counts: dict[str, int] = {}
    for stt in pipe.execute() if jobs else []:
        key = (stt or "").lower() or "fired"
        counts[key] = counts.get(key, 0) + 1
    return counts


# ----- Repository URLs -----
# A clone URL reaches `git ls-remote` here and `git clone` in every worker: only these forms are accepted, so a value
# such as `--upload-pack=<cmd>` in an uploaded config is never handed to git as an option.
GIT_URL_PREFIXES = ("https://", "http://", "ssh://", "git@")


def repo_git_url(repo: dict) -> str:
    """The URL a repository is cloned from: its `clone_url` or `git_url`, else GitHub's for its full name."""
    full = repo.get("full_name")
    return repo.get("clone_url") or repo.get("git_url") or (f"https://github.com/{full}.git" if full else "")


def valid_git_url(url: str | None) -> bool:
    """True for an https, http, ssh or `git@host:path` URL."""
    return bool(url) and url.startswith(GIT_URL_PREFIXES) and not any(c.isspace() for c in url)


def repo_ref(repo: dict) -> dict:
    """A repository of an inspection as a config entry (`InspectionConfig.repos`): its full name, clone URL, branch
    (an explicit one before the default branch) and the commit the inspection pinned, so the config scans the same
    snapshot again."""
    out: dict = {"full_name": repo.get("full_name"), "git_url": repo_git_url(repo)}
    branch = repo.get("branch") or repo.get("default_branch")
    if branch:
        out["branch"] = branch
    if repo.get("commit"):
        out["commit"] = repo["commit"]
    return out


def check_repos(repos: list[dict]) -> list[dict]:
    """The repositories of a new inspection, each once (by full name, first entry wins); ValueError names every
    repository without a full name or with a clone URL `valid_git_url` rejects."""
    out: list[dict] = []
    seen: set[str] = set()
    bad: list[str] = []
    for repo in repos:
        full = (repo.get("full_name") or "").strip()
        url = repo_git_url(repo)
        if not full or full.startswith("-") or not valid_git_url(url):
            bad.append(f"{full or '?'} ({url or 'no URL'})")
            continue
        if full not in seen:
            seen.add(full)
            out.append(repo)
    if bad:
        raise ValueError("repositories need a full name and an https, http, ssh or git@ clone URL: " + ", ".join(bad))
    return out


def enrich_repo(r: redis.Redis, repo: dict, gh_token: str | None) -> dict:
    """Return a copy of a repo snapshot with branch, commit, language, stars and size filled in.

    The branch is the explicit one if given, else the GitHub default branch. The commit is
    resolved once (git ls-remote) and then kept, so re-runs and retries scan the same snapshot.
    GitHub metadata is best-effort and cached; it is never required for a job to run.
    """
    repo = dict(repo)
    fullname = repo.get("full_name")
    branch = repo.get("branch") or repo.get("default_branch")
    if not branch:
        resolved = fetch_default_branch(r, fullname, gh_token)
        branch = resolved or "main"
        if resolved:
            repo["default_branch"] = resolved
    repo["branch"] = branch
    git_url = repo_git_url(repo)
    if not repo.get("commit") and valid_git_url(git_url):
        sha = resolve_remote_commit(git_url, branch)
        if sha:
            repo["commit"] = sha
        else:
            logger.warning("Could not resolve commit for %s@%s; jobs will scan the branch head", fullname, branch)
    if not repo.get("language"):
        top = fetch_top_language(r, fullname, gh_token)
        if top:
            repo["language"] = top
    if repo.get("stargazers_count") in (None, "") or repo.get("size") in (None, ""):
        meta = fetch_repo_meta(r, fullname, gh_token)
        if isinstance(meta, dict):
            if repo.get("stargazers_count") in (None, "") and "stargazers_count" in meta:
                repo["stargazers_count"] = meta.get("stargazers_count")
            if repo.get("size") in (None, "") and "size" in meta:  # GitHub "size" is in KB
                repo["size"] = meta.get("size")
    return repo


# ----- Memory budget: waves of workers -----
# Every worker runs one job at a time, so an inspection needs at most the sum of the compose memory limits
# of the workers that have jobs queued. `EXPERIMENT_MEMORY_BUDGET_GB` caps that sum: workers outside the
# current wave get their jobs created as `held` (instruction kept in the job hash, nothing queued) and are
# released by `release_due_waves` once every job of the current wave is terminal. Same planner as the runner.

HELD_STATUS = "held"


def inspection_waves(workers: list[str], budget_gb: float | None = None) -> list[list[str]]:
    """Wave plan for an inspection's workers under the memory budget (one wave when the budget is 0)."""
    budget = EXPERIMENT_MEMORY_BUDGET_GB if budget_gb is None else budget_gb
    registry = load_tools()
    memory = {w: tool_memory_gb(w, registry) for w in workers}
    return plan_waves(list(workers), budget_gb=budget, memory_gb=memory)


def wave_fields(waves: list[list[str]], current: int) -> dict[str, str]:
    """Inspection hash fields describing the wave plan and the wave being fed (1-based)."""
    return {
        "waves_json": json.dumps(waves),
        "wave": str(current),
        "memory_budget_gb": f"{EXPERIMENT_MEMORY_BUDGET_GB:g}",
    }


def get_insp_waves(meta: dict) -> tuple[list[list[str]], int]:
    """(waves, current wave index 1-based) from an inspection hash; ([], 0) for inspections without a plan."""
    try:
        waves = json.loads(meta.get("waves_json") or "[]")
        current = int(meta.get("wave") or 0)
    except (ValueError, TypeError):
        return [], 0
    return (waves if isinstance(waves, list) else []), current


def wave_complete(rows: list[tuple[str, str]], wave: list[str]) -> bool:
    """True when every job (worker, status) of the wave's workers is terminal or the wave has no jobs."""
    wave_set = set(wave)
    return all(status in TERMINAL_JOB_STATUSES for worker, status in rows if worker in wave_set)


def _issue_job(
    pipe: redis.client.Pipeline,
    insp_id: str,
    repo: dict,
    worker: str,
    job_id: str,
    *,
    hold: bool,
    supported: bool = True,
) -> None:
    """Create the job record and queue it, hold it for a later wave, or close it as unsupported."""
    fields = {"worker": worker, "repo_full_name": repo.get("full_name"), "sent_at": now_iso()}
    if not supported:
        fields.update(
            {
                "status": UNSUPPORTED_STATUS,
                "worker_status": "unsupported",
                "notes": f"{worker} does not list {repo.get('language') or '?'} in common/tools.yaml; not run",
            }
        )
        pipe.rpush(f"insp:{insp_id}:jobs", job_id)
        pipe.hset(f"insp:{insp_id}:job_index", mapping={pair_key(repo.get("full_name"), worker): job_id})
        pipe.hset(f"insp:{insp_id}:job:{job_id}", mapping=fields)
        return
    instr_json = create_job_instruction(repo, worker, job_id).to_json()
    if hold:
        fields.update({"status": HELD_STATUS, "instruction_json": instr_json})
    else:
        pipe.rpush(f"jobs:{worker}", instr_json)
        fields["status"] = "fired"
    pipe.rpush(f"insp:{insp_id}:jobs", job_id)
    pipe.hset(f"insp:{insp_id}:job_index", mapping={pair_key(repo.get("full_name"), worker): job_id})
    pipe.hset(JOB_ROUTING_KEY, job_id, insp_id)
    pipe.hset(f"insp:{insp_id}:job:{job_id}", mapping=fields)


def _claim_held(r: redis.Redis, job_key: str) -> str | None:
    """Take a held job's instruction out of its hash in one transaction: the caller that gets it queues the job; every
    other caller (the scheduler thread, an open Execution page, `run --wait`) gets None and leaves the job alone."""
    pipe = r.pipeline(transaction=True)
    pipe.hget(job_key, "instruction_json")
    pipe.hdel(job_key, "instruction_json")
    instr_json, removed = pipe.execute()
    return instr_json if removed else None


def release_due_waves(r: redis.Redis, insp_id: str) -> int:
    """Queue the held jobs of the next wave(s) whose predecessor wave has finished; returns jobs released by this call.
    Several pollers may call it at once: each held job is claimed once (`_claim_held`), so it is queued once."""
    meta = get_insp_meta(r, insp_id)
    if meta.get("status") != "running":
        return 0
    waves, current = get_insp_waves(meta)
    if not waves or current <= 0 or current >= len(waves):
        return 0
    jobs = r.lrange(f"insp:{insp_id}:jobs", 0, -1) or []
    if not jobs:
        return 0
    pipe = r.pipeline()
    for job_id in jobs:
        pipe.hmget(f"insp:{insp_id}:job:{job_id}", "worker", "status")
    rows = [(w or "", (stt or "").lower()) for w, stt in pipe.execute()]
    released = 0
    while current < len(waves) and wave_complete(rows, waves[current - 1]):
        current += 1
        next_workers = set(waves[current - 1])
        pipe = r.pipeline()
        for job_id, (worker, status) in zip(jobs, rows, strict=True):
            if worker not in next_workers or status != HELD_STATUS:
                continue
            instr_json = _claim_held(r, f"insp:{insp_id}:job:{job_id}")
            if not instr_json:
                continue  # another poller queued it
            pipe.rpush(f"jobs:{worker}", instr_json)
            pipe.hset(f"insp:{insp_id}:job:{job_id}", mapping={"status": "fired", "sent_at": now_iso()})
            released += 1
        pipe.hset(f"insp:{insp_id}", mapping={"wave": str(current), "wave_released_at": now_iso()})
        pipe.execute()
        logger.info("Inspection %s: wave %d/%d released (%s)", insp_id, current, len(waves), ", ".join(next_workers))
        # the released jobs are now fired, i.e. the new current wave is not complete unless it had no jobs
        rows = [(w, "fired" if (w in next_workers and stt == HELD_STATUS) else stt) for w, stt in rows]
    return released


def create_inspection(r: redis.Redis, name: str, params: dict, repos: list[dict], workers: list[str]) -> str:
    """Create an inspection record with a snapshot of repos and selected workers. Each repository is kept once; a
    repository without a full name or with a clone URL other than https, http, ssh or git@ raises ValueError
    (`check_repos`)."""
    repos = check_repos(repos)
    insp_id = str(uuid.uuid4())

    insp = Inspection(
        insp_id=insp_id,
        name=name,
        status="created",
        params=params,
        workers=workers,
        created_at=now_iso(),
        repo_count=len(repos),
        worker_count=len(workers),
        expected_jobs=len(repos) * len(workers),
    )

    pipe = r.pipeline()
    pipe.sadd("inspects", insp_id)
    pipe.hset(
        f"insp:{insp_id}",
        mapping={
            "name": insp.name,
            "status": insp.status,
            "params_json": json.dumps(insp.params or {}),
            "workers_json": json.dumps(insp.workers or []),
            "created_at": insp.created_at or "",
            "repo_count": str(insp.repo_count or 0),
            "worker_count": str(insp.worker_count or 0),
            "expected_jobs": str(insp.expected_jobs or 0),
        },
    )
    for repo in repos:
        pipe.rpush(f"insp:{insp_id}:repos", json.dumps(repo))
    pipe.execute()
    return insp_id


def start_inspection(r: redis.Redis, insp_id: str) -> int:
    """Queue jobs to workers for the inspection; return number of issued jobs."""
    meta = get_insp_meta(r, insp_id)
    status = meta.get("status", "created")
    if status == "running":
        return 0

    repos = get_insp_repos(r, insp_id)
    workers = get_insp_workers(r, insp_id)
    repos_key = f"insp:{insp_id}:repos"
    waves = inspection_waves(workers)
    first_wave = set(waves[0]) if waves else set(workers)

    issued = 0
    pipe = r.pipeline()
    # Optional token for higher rate limits when resolving default branches
    gh_token = GITHUB_TOKEN

    registry = load_tools()
    for idx, repo in enumerate(repos):
        repo = enrich_repo(r, repo, gh_token)
        pipe.lset(repos_key, idx, json.dumps(repo))
        for worker in workers:
            supported = tool_supports(worker, repo.get("language"), registry)
            _issue_job(
                pipe, insp_id, repo, worker, str(uuid.uuid4()), hold=worker not in first_wave, supported=supported
            )
            issued += 1
    pipe.hset(
        f"insp:{insp_id}",
        mapping={"status": "running", "started_at": now_iso(), "issued_jobs": str(issued), **wave_fields(waves, 1)},
    )
    pipe.execute()
    if len(waves) > 1:
        logger.info("Inspection %s: %d waves under %g GiB: %s", insp_id, len(waves), EXPERIMENT_MEMORY_BUDGET_GB, waves)
    return issued


def _route_result(r: redis.Redis, polling_insp_id: str, job_id: str) -> str | None:
    """Return the inspection a job belongs to, or None if unknown."""
    insp = r.hget(JOB_ROUTING_KEY, job_id)
    if insp:
        return insp
    # Jobs issued before the routing index existed: accept if the poller owns it.
    if r.exists(f"insp:{polling_insp_id}:job:{job_id}"):
        return polling_insp_id
    return None


def ingest_worker_results(r: redis.Redis, polling_insp_id: str, workers: list[str]) -> int:
    """Drain `results:<worker>` lists and file each result under its inspection.

    Every popped entry is consumed exactly once: routed to its inspection, stored as a
    late result if that job was already cancelled, or dropped (and logged) if it belongs
    to no known job. Nothing is left behind to be rescanned on the next poll.
    """
    ingested = 0
    for worker in workers:
        results_key = f"results:{worker}"
        while True:
            raw = r.lpop(results_key)
            if raw is None:
                break
            try:
                job_dict = json.loads(raw)
            except Exception:
                logger.warning("Dropping unparsable result from %s: %.200s", results_key, raw)
                continue
            job_id = job_dict.get("job_id")
            insp_id = _route_result(r, polling_insp_id, job_id) if job_id else None
            if not insp_id:
                logger.warning("Dropping result for unknown job %s from %s", job_id, results_key)
                continue
            if insp_id.startswith(EXPERIMENT_ROUTE_PREFIX):
                pipe = r.pipeline()
                pipe.rpush(f"results:{insp_id}", raw)
                pipe.hdel(JOB_ROUTING_KEY, job_id)
                pipe.execute()
                ingested += 1
                continue
            job_key = f"insp:{insp_id}:job:{job_id}"
            current, current_ws = r.hmget(job_key, "status", "worker_status")
            current = current or ""
            fields = job_fields_from_result(job_dict)
            if current == "cancelled":
                # Worker finished after the user cancelled: keep the data, keep the status.
                fields["late_received_at"] = fields.pop("received_at")
            elif current == "failed" and current_ws == LOST_WORKER_STATUS:
                # `mark_lost_jobs` gave up on it, but its worker did finish: the result replaces the guess
                fields["status"] = "completed" if fields["worker_status"] == "ok" else "failed"
            elif current in ("completed", "failed"):
                logger.warning("Duplicate result for job %s (status=%s); keeping the first", job_id, current)
                continue
            else:
                fields["status"] = "completed" if fields["worker_status"] == "ok" else "failed"
            pipe = r.pipeline()
            pipe.hset(job_key, mapping=fields)
            pipe.hdel(JOB_ROUTING_KEY, job_id)
            pipe.execute()
            ingested += 1
    return ingested


def count_done_jobs(r: redis.Redis, insp_id: str) -> tuple[int, int]:
    """Return (done, total) for an inspection using one pipelined round-trip."""
    jobs = r.lrange(f"insp:{insp_id}:jobs", 0, -1) or []
    if not jobs:
        return 0, 0
    pipe = r.pipeline()
    for job_id in jobs:
        pipe.hget(f"insp:{insp_id}:job:{job_id}", "status")
    statuses = pipe.execute()
    done = sum(1 for stt in statuses if (stt or "") in TERMINAL_JOB_STATUSES)
    return done, len(jobs)


# A job a worker marked running whose result never came, although no live heartbeat names it any more: its worker
# was killed or restarted in the middle of it. Two hours (the longest worker limit, the LLM workers') plus a margin
# pass before the job is given up, so a slow job is never mistaken for a lost one.
LOST_JOB_AFTER_SEC = float(os.getenv("LOST_JOB_AFTER_SEC", str(2 * 3600 + 600)))
LOST_WORKER_STATUS = "lost"


def _busy_job_ids(r: redis.Redis, workers: list[str]) -> set[str]:
    """The job ids the live heartbeats of `workers` name (shared and per-container keys, common/worker.py)."""
    keys: list[str] = []
    for w in set(workers):
        keys.append(f"worker:{w}:alive")
        keys += list(r.scan_iter(match=f"worker:{w}:replica:*", count=500))
    out: set[str] = set()
    for raw in r.mget(keys) if keys else []:
        try:
            job_id = (json.loads(raw) or {}).get("job_id") if raw else None
        except (ValueError, AttributeError):
            job_id = None
        if job_id:
            out.add(job_id)
    return out


def mark_lost_jobs(r: redis.Redis, insp_id: str, *, now: float | None = None) -> int:
    """Mark failed (worker status `lost`) every running job of the inspection that started more than
    LOST_JOB_AFTER_SEC ago and that no live heartbeat names; returns how many. A result that arrives later still
    replaces it (`ingest_worker_results`)."""
    jobs = r.lrange(f"insp:{insp_id}:jobs", 0, -1) or []
    if not jobs:
        return 0
    now = time.time() if now is None else now
    pipe = r.pipeline()
    for job_id in jobs:
        pipe.hmget(f"insp:{insp_id}:job:{job_id}", "status", "started_at", "worker")
    overdue: list[tuple[str, str]] = []
    for job_id, (stt, started, worker) in zip(jobs, pipe.execute(), strict=True):
        if stt != "running" or not started:
            continue
        try:
            t0 = dt.datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if now - t0 > LOST_JOB_AFTER_SEC:
            overdue.append((job_id, worker or ""))
    if not overdue:
        return 0
    busy = _busy_job_ids(r, [w for _, w in overdue])
    lost = [job_id for job_id, _ in overdue if job_id not in busy]
    pipe = r.pipeline()
    for job_id in lost:
        pipe.hset(
            f"insp:{insp_id}:job:{job_id}",
            mapping={
                "status": "failed",
                "worker_status": LOST_WORKER_STATUS,
                "notes": f"worker lost the job: running for over {LOST_JOB_AFTER_SEC:.0f} s and no heartbeat names it",
            },
        )
    pipe.execute()
    for job_id in lost:
        logger.warning("Inspection %s: job %s lost by its worker; marked failed", insp_id, job_id)
    return len(lost)


def mark_completed(r: redis.Redis, insp_id: str) -> bool:
    """Set a running inspection to completed; False when it is no longer running (cancelled meanwhile: a cancel that
    lands between the read and the write wins, as the hash is watched)."""
    key = f"insp:{insp_id}"
    with r.pipeline() as pipe:
        try:
            pipe.watch(key)
            if pipe.hget(key, "status") != "running":
                pipe.unwatch()
                return False
            pipe.multi()
            pipe.hset(key, mapping={"status": "completed", "finished_at": now_iso()})
            pipe.execute()
            return True
        except redis.WatchError:
            return False


def collect_results_once(r: redis.Redis, insp_id: str) -> tuple[int, int]:
    """Ingest available worker results once, give up on lost jobs, release due waves; return (done, total)."""
    workers = get_insp_workers(r, insp_id)
    ingest_worker_results(r, insp_id, workers)
    mark_lost_jobs(r, insp_id)
    release_due_waves(r, insp_id)
    return count_done_jobs(r, insp_id)


def cancel_inspection(r: redis.Redis, insp_id: str) -> int:
    """Cancel an inspection: every job that is not done yet (held, queued or running) is marked cancelled; the queued
    ones are taken off the worker queues and lose their routing, so a worker that pops one anyway skips it
    (`common/jobs.py:job_is_routed`); a running job keeps its routing, so its late result is still stored.

    Returns the number of jobs marked as cancelled.
    """
    workers = get_insp_workers(r, insp_id)
    jobs = r.lrange(f"insp:{insp_id}:jobs", 0, -1) or []
    pipe = r.pipeline()
    for job_id in jobs:
        pipe.hget(f"insp:{insp_id}:job:{job_id}", "status")
    statuses = pipe.execute() if jobs else []
    pending = {job_id: stt or "" for job_id, stt in zip(jobs, statuses, strict=True)}
    pending = {job_id: stt for job_id, stt in pending.items() if stt not in TERMINAL_JOB_STATUSES}

    _unqueue(r, workers, set(pending))

    pipe = r.pipeline()
    for job_id, stt in pending.items():
        pipe.hset(
            f"insp:{insp_id}:job:{job_id}",
            mapping={"status": "cancelled", "cancelled_at": now_iso()},
        )
        pipe.hdel(f"insp:{insp_id}:job:{job_id}", "instruction_json")  # held jobs: never queued
        if stt != "running":
            pipe.hdel(JOB_ROUTING_KEY, job_id)
    pipe.hset(f"insp:{insp_id}", mapping={"status": "cancelled", "cancelled_at": now_iso()})
    pipe.execute()
    return len(pending)


def _unqueue(r: redis.Redis, workers: list[str], job_ids: set[str]) -> None:
    """Remove the queued instructions of `job_ids` from the workers' queues."""
    for w in workers:
        queue = f"jobs:{w}"
        for raw in r.lrange(queue, 0, -1) or []:
            try:
                jid = json.loads(raw).get("job_id")
            except Exception:
                continue
            if jid in job_ids:
                r.lrem(queue, 1, raw)


def build_cboms_zip(r: redis.Redis, insp_id: str) -> tuple[bytes, int]:
    """The completed CBOMs of an inspection as a ZIP (`<insp>/<worker>/<owner>_<repo>_<worker>.json`, pretty-printed,
    a `{"bom": ...}` wrapper removed) and how many it holds; one pipelined read of the job results."""
    workers = get_insp_workers(r, insp_id)
    job_idx = r.hgetall(f"insp:{insp_id}:job_index") or {}
    pairs = [
        (full, w, job_id)
        for repo in get_insp_repos(r, insp_id)
        if (full := repo.get("full_name"))
        for w in workers
        if (job_id := job_idx.get(pair_key(full, w)))
    ]
    pipe = r.pipeline()
    for _, _, job_id in pairs:
        pipe.hget(f"insp:{insp_id}:job:{job_id}", "result_json")
    raws = pipe.execute() if pairs else []

    mem = io.BytesIO()
    written: set[str] = set()
    with zipfile.ZipFile(mem, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for (full, w, _), raw in zip(pairs, raws, strict=True):
            try:
                payload = json.loads(raw) if raw else None
            except ValueError:
                continue
            if not isinstance(payload, dict) or payload.get("status") != "ok":
                continue
            content = payload.get("json") or "{}"
            try:
                parsed = json.loads(content)
                if isinstance(parsed, dict) and isinstance(parsed.get("bom"), dict):
                    parsed = parsed["bom"]
                content = json.dumps(parsed, indent=2, ensure_ascii=False, sort_keys=True)
            except ValueError:
                pass  # kept as the worker returned it
            path = f"{insp_id}/{w}/{full.replace('/', '_')}_{w}.json"
            if path in written:
                continue
            zf.writestr(path, content)
            written.add(path)
    return mem.getvalue(), len(written)


def reset_inspection_jobs(r: redis.Redis, insp_id: str) -> int:
    """Remove prior job records for an inspection so it can be re-executed cleanly.

    Returns the number of removed job records.
    """
    jobs = r.lrange(f"insp:{insp_id}:jobs", 0, -1) or []
    # Delete per-job hashes
    pipe = r.pipeline()
    for job_id in jobs:
        pipe.delete(f"insp:{insp_id}:job:{job_id}")
        pipe.hdel(JOB_ROUTING_KEY, job_id)
    # Clear job list and index
    pipe.delete(f"insp:{insp_id}:jobs")
    pipe.delete(f"insp:{insp_id}:job_index")
    # Reset meta status back to created (keep name/repos/workers)
    pipe.hset(f"insp:{insp_id}", mapping={"status": "created", "reset_at": now_iso()})
    pipe.hdel(f"insp:{insp_id}", "waves_json", "wave", "wave_released_at")
    pipe.execute()
    return len(jobs)


def reexecute_inspection(r: redis.Redis, insp_id: str) -> int:
    """Reset previous jobs and start the inspection again; return issued count."""
    reset_inspection_jobs(r, insp_id)
    return start_inspection(r, insp_id)


def retry_non_completed_inspection(r: redis.Redis, insp_id: str) -> int:
    """Queue jobs only for repo/worker pairs that did not complete.

    Leaves completed job records intact and updates the job index to point to
    the newly issued jobs. Returns the number of jobs issued.
    """
    repos = get_insp_repos(r, insp_id)
    workers = get_insp_workers(r, insp_id)
    repos_key = f"insp:{insp_id}:repos"
    gh_token = GITHUB_TOKEN

    job_index_key = f"insp:{insp_id}:job_index"
    todo: list[tuple[dict, str]] = []
    pipe = r.pipeline()
    for idx, repo in enumerate(repos):
        repo = enrich_repo(r, repo, gh_token)
        pipe.lset(repos_key, idx, json.dumps(repo))
        for worker in workers:
            prior_id = r.hget(job_index_key, pair_key(repo.get("full_name"), worker))
            prior = (r.hget(f"insp:{insp_id}:job:{prior_id}", "status") or "") if prior_id else ""
            if prior in ("completed", UNSUPPORTED_STATUS):
                continue
            todo.append((repo, worker))

    registry = load_tools()
    runnable = [(repo, w) for repo, w in todo if tool_supports(w, repo.get("language"), registry)]
    waves = inspection_waves(sorted({w for _, w in runnable}, key=workers.index))
    first_wave = set(waves[0]) if waves else set()
    for repo, worker in todo:
        supported = tool_supports(worker, repo.get("language"), registry)
        _issue_job(pipe, insp_id, repo, worker, str(uuid.uuid4()), hold=worker not in first_wave, supported=supported)
    issued = len(todo)

    if issued:
        pipe.hset(
            f"insp:{insp_id}",
            mapping={"status": "running", "started_at": now_iso(), "issued_jobs": str(issued), **wave_fields(waves, 1)},
        )
    pipe.execute()
    return issued


def delete_inspection(r: redis.Redis, insp_id: str) -> int:
    """Delete an inspection and all associated Redis keys.

    Removes:
    - `insp:{id}` meta hash
    - `insp:{id}:repos` list
    - `insp:{id}:jobs` list
    - `insp:{id}:job_index` hash
    - `insp:{id}:job:{job_id}` hashes for all jobs and their `jobs:routing` entries
    - its jobs still waiting in the worker queues (a job a worker already took finishes; its result is dropped)
    - membership in `inspects` set

    Returns count of deleted per-job hashes (for reference).
    """
    # Gather job ids
    jobs = r.lrange(f"insp:{insp_id}:jobs", 0, -1) or []
    _unqueue(r, get_insp_workers(r, insp_id), set(jobs))
    deleted_jobs = 0
    pipe = r.pipeline()
    # Delete per-job hashes
    for job_id in jobs:
        pipe.delete(f"insp:{insp_id}:job:{job_id}")
        pipe.hdel(JOB_ROUTING_KEY, job_id)
        deleted_jobs += 1
    # Delete containers
    pipe.delete(f"insp:{insp_id}:jobs")
    pipe.delete(f"insp:{insp_id}:job_index")
    pipe.delete(f"insp:{insp_id}:repos")
    pipe.delete(f"insp:{insp_id}:match_results")
    pipe.delete(f"insp:{insp_id}")
    pipe.srem("inspects", insp_id)
    pipe.execute()

    _purge_component_match_data(r, insp_id)
    return deleted_jobs


# Matcher workers that consume ComponentMatchJobInstruction payloads.
COMPONENT_MATCH_WORKERS = ("pyqun",)


def _purge_component_match_data(r: redis.Redis, insp_id: str) -> None:
    """Remove queued/finished component-match payloads that belong to an inspection."""

    def _filter_list(key: str):
        items = r.lrange(key, 0, -1) or []
        if not items:
            return
        filtered: list[str] = []
        for item in items:
            try:
                payload = json.loads(item)
            except Exception:
                filtered.append(item)
                continue
            if payload.get("inspection_id") != insp_id:
                filtered.append(item)
        if len(filtered) != len(items):
            pipe = r.pipeline()
            pipe.delete(key)
            if filtered:
                pipe.rpush(key, *filtered)
            pipe.execute()

    for worker in COMPONENT_MATCH_WORKERS:
        _filter_list(f"jobs:{worker}")
        _filter_list(f"results:{worker}")
