import json
import os
import sys
import time
from pathlib import Path

import redis
import typer

from common.models import InspectionConfig, RepoRef
from coordinator.redis_io import (
    TERMINAL_JOB_STATUSES,
    build_cboms_zip,
    cancel_inspection,
    collect_results_once,
    create_inspection,
    get_insp_meta,
    get_insp_repos,
    get_insp_workers,
    job_status_counts,
    list_inspections,
    mark_completed,
    repo_ref,
    start_inspection,
)
from misc.cli.analysis_cmd import analysis_app
from misc.cli.experiment_cmd import experiment_app
from misc.cli.stack_cmd import stack_app

app = typer.Typer(
    add_completion=False,
    help="BF-CBOM CLI: create and run inspections",
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)

export_app = typer.Typer(
    help="Export inspection artifacts",
    add_completion=False,
    no_args_is_help=True,
    context_settings={"help_option_names": ["-h", "--help"]},
)
app.add_typer(export_app, name="export")
app.add_typer(experiment_app, name="experiment")
app.add_typer(analysis_app, name="analysis")
app.add_typer(stack_app, name="stack")


EXPORT_DEST_OPTION = typer.Option(..., "--dest", "-d", help="Directory to write the ZIP")


_STATUS_COLORS = {
    "completed": typer.colors.GREEN,
    "running": typer.colors.CYAN,
    "pending": typer.colors.BLUE,
    "failed": typer.colors.RED,
    "cancelled": typer.colors.YELLOW,
}


def _style_status(status: str) -> str:
    color = _STATUS_COLORS.get((status or "").lower(), typer.colors.WHITE)
    return typer.style((status or "").ljust(9), fg=color, bold=True)


def _style_count(value: int, color: str, width: int = 3, align_left: bool = False) -> str:
    text = str(value)
    text = text.ljust(width) if align_left else text.rjust(width)
    return typer.style(text, fg=color, bold=True)


def _connect_redis(host: str, port: int) -> redis.Redis:
    r = redis.Redis(host=host, port=port, decode_responses=True)
    try:
        r.ping()
    except redis.exceptions.RedisError as e:
        typer.echo(f"Error: cannot connect to Redis at {host}:{port}: {e}", err=True)
        raise typer.Exit(2) from e
    return r


def _read_config_text(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as f:
        return f.read()


def _summarize_inspection(r: redis.Redis, insp_id: str) -> dict:
    """The inspection's status and its jobs per state; `done` counts the terminal states as the UI does
    (`TERMINAL_JOB_STATUSES`: completed, failed, cancelled, unsupported), `pending` the rest (held, queued, running)."""
    meta = get_insp_meta(r, insp_id)
    by_status = job_status_counts(r, insp_id)
    counts = {status: by_status.get(status, 0) for status in TERMINAL_JOB_STATUSES}
    counts["pending"] = sum(n for status, n in by_status.items() if status not in TERMINAL_JOB_STATUSES)
    return {
        "insp_id": insp_id,
        "name": meta.get("name", insp_id),
        "status": meta.get("status", ""),
        "counts": counts,
        "done": sum(counts[status] for status in TERMINAL_JOB_STATUSES),
        "total": sum(by_status.values()),
    }


def _resolve_insp_id(r: redis.Redis, insp_id: str) -> str:
    """Allow prefix matching for inspection identifiers when unique."""

    if not insp_id:
        raise ValueError("Inspection ID is required")

    if r.exists(f"insp:{insp_id}"):
        return insp_id

    inspections = r.smembers("inspects") or []
    matches = [bid for bid in inspections if bid.startswith(insp_id)]

    if not matches:
        raise ValueError(f"No inspection found matching '{insp_id}'")
    if len(matches) > 1:
        sample = ", ".join(sorted(matches)[:5])
        raise ValueError(
            f"Inspection prefix '{insp_id}' is ambiguous "
            f"({len(matches)} matches: {sample}{'…' if len(matches) > 5 else ''})"
        )

    return matches[0]


def _clear_screen() -> None:
    # ANSI clear + home
    sys.stdout.write("\x1b[2J\x1b[H")
    sys.stdout.flush()


def _hide_cursor() -> None:
    sys.stdout.write("\x1b[?25l")
    sys.stdout.flush()


def _show_cursor() -> None:
    sys.stdout.write("\x1b[?25h")
    sys.stdout.flush()


def _render_lines(lines: list[str]) -> None:
    output = "\n".join(lines)
    _clear_screen()
    sys.stdout.write(output)
    sys.stdout.write("\n")
    sys.stdout.flush()


@app.command()
def watch(
    insp_id: str | None = typer.Option(None, "--insp-id", "-b", help="Follow a specific inspection"),
    redis_host: str = typer.Option("localhost", envvar="REDIS_HOST"),
    redis_port: int = typer.Option(6379, envvar="REDIS_PORT"),
    interval: float = typer.Option(2.0, help="Refresh interval seconds"),
):
    """Interactive-like watch view. Ctrl-C to exit."""
    r = _connect_redis(redis_host, redis_port)
    cursor_hidden = False
    try:
        _hide_cursor()
        cursor_hidden = True
        while True:
            lines: list[str] = []
            now = time.strftime("%Y-%m-%d %H:%M:%S")
            if insp_id:
                summary = _summarize_inspection(r, insp_id)
                title = typer.style("BF-CBOM Watch", fg=typer.colors.BRIGHT_BLUE, bold=True)
                timestamp = typer.style(now, fg=typer.colors.BRIGHT_BLACK)
                lines.append(f"{title} · {timestamp}")
                name = typer.style(summary["name"], fg=typer.colors.WHITE, bold=True)
                insp_short = typer.style(insp_id[:8], fg=typer.colors.BRIGHT_CYAN, bold=True)
                status = _style_status(summary["status"])
                lines.append(f"{name} · {insp_short} · status={status}")
                c = summary["counts"]
                done = typer.style(str(summary["done"]), fg=typer.colors.BRIGHT_GREEN, bold=True)
                total = typer.style(str(summary["total"]), fg=typer.colors.BRIGHT_BLACK, bold=True)
                completed = _style_count(c["completed"], typer.colors.GREEN)
                failed = _style_count(c["failed"], typer.colors.RED)
                cancelled = _style_count(c["cancelled"], typer.colors.YELLOW)
                pending = _style_count(c["pending"], typer.colors.BLUE)
                lines.append(
                    f"done {done}/{total} · "
                    f"completed={completed} failed={failed} cancelled={cancelled} pending={pending}"
                )
            else:
                inspections = list_inspections(r)
                title = typer.style("BF-CBOM Watch", fg=typer.colors.BRIGHT_BLUE, bold=True)
                timestamp = typer.style(now, fg=typer.colors.BRIGHT_BLACK)
                insp_count = typer.style(str(len(inspections)), fg=typer.colors.BRIGHT_CYAN, bold=True)
                lines.append(f"{title} · {timestamp} · {insp_count} inspections")
                header_text = (
                    "id       name                          status    done/total   completed  failed  cancelled"
                )
                lines.append(typer.style(header_text, fg=typer.colors.WHITE, bold=True))
                lines.append(typer.style("-" * 90, fg=typer.colors.BRIGHT_BLACK))
                for bid, meta in inspections[:50]:
                    s = _summarize_inspection(r, bid)
                    nm = (meta.get("name", bid) or "").strip()
                    nm = (nm[:28] + "…") if len(nm) > 29 else nm.ljust(29)
                    nm_display = typer.style(nm, fg=typer.colors.WHITE)
                    status = _style_status(s["status"])
                    done_text = str(s["done"]).rjust(3)
                    total_text = str(s["total"]).ljust(3)
                    done = typer.style(done_text, fg=typer.colors.BRIGHT_GREEN, bold=True)
                    total = typer.style(total_text, fg=typer.colors.BRIGHT_BLACK, bold=True)
                    completed = _style_count(s["counts"]["completed"], typer.colors.GREEN)
                    failed = _style_count(s["counts"]["failed"], typer.colors.RED)
                    cancelled = _style_count(s["counts"]["cancelled"], typer.colors.YELLOW)
                    lines.append(
                        f"{typer.style(bid[:8], fg=typer.colors.BRIGHT_CYAN, bold=True)}  "
                        f"{nm_display}  {status}  "
                        f"{done}/{total}      {completed}       {failed}    {cancelled}"
                    )
                lines.append("")
                lines.append("Use --insp-id to follow one. Ctrl-C to exit.")
            _render_lines(lines)
            time.sleep(max(0.2, interval))
    except KeyboardInterrupt:
        return
    finally:
        if cursor_hidden:
            _show_cursor()


@app.command()
def run(
    config: str = typer.Option(..., "--config", "-c", help="Path to config JSON or '-' for stdin"),
    name: str | None = typer.Option(None, "--name", "-n", help="Override inspection name from config"),
    redis_host: str = typer.Option("localhost", envvar="REDIS_HOST", help="Redis host"),
    redis_port: int = typer.Option(6379, envvar="REDIS_PORT", help="Redis port"),
    wait: bool = typer.Option(False, "--wait", help="Wait for completion"),
    poll_interval: float = typer.Option(2.0, help="Polling interval when waiting (sec)"),
    timeout: int | None = typer.Option(None, help="Max seconds to wait before exiting"),
):
    """Create an inspection from config, start it, and optionally wait."""

    cfg_text = _read_config_text(config)
    try:
        cfg = InspectionConfig.from_json(cfg_text)
    except Exception as e:
        typer.echo(f"Error: invalid CLI config: {e}", err=True)
        raise typer.Exit(2) from e

    workers = list(cfg.workers or [])
    repos_refs = list(cfg.repos or [])
    if not workers:
        typer.echo("Error: config must include non-empty 'workers'", err=True)
        raise typer.Exit(2)
    if not repos_refs:
        typer.echo("Error: config must include non-empty 'repos'", err=True)
        raise typer.Exit(2)

    insp_name = name or (cfg.name or f"cli-{int(time.time())}")
    params = {"source": "cli", "schema_version": str(cfg.schema_version or "1")}

    r = _connect_redis(redis_host, redis_port)
    repos_payload = [
        {
            "full_name": rr.full_name,
            "git_url": rr.git_url,
            **({"branch": rr.branch} if rr.branch else {}),
            **({"commit": rr.commit} if rr.commit else {}),
        }
        for rr in repos_refs
    ]
    try:
        insp_id = create_inspection(r, name=insp_name, params=params, repos=repos_payload, workers=workers)
    except ValueError as e:
        typer.echo(f"Error: invalid CLI config: {e}", err=True)
        raise typer.Exit(2) from e
    typer.echo(insp_id)
    issued = start_inspection(r, insp_id)
    typer.secho(f"Issued jobs: {issued}", fg=typer.colors.BLUE, err=True)

    if not wait:
        return

    start_ts = time.time()
    while True:
        done, total = collect_results_once(r, insp_id)
        summary = _summarize_inspection(r, insp_id)
        typer.secho(
            f"Progress: {summary['done']}/{summary['total']} "
            f"(completed={summary['counts']['completed']} failed={summary['counts']['failed']})",
            fg=typer.colors.BLUE,
            err=True,
        )
        if summary["status"] == "cancelled":
            break
        if total and done >= total:
            mark_completed(r, insp_id)  # as the UI does; a cancel that came first keeps its status
            break
        if timeout is not None and (time.time() - start_ts) > timeout:
            typer.secho("Timeout waiting for completion", fg=typer.colors.RED, err=True)
            raise typer.Exit(124)
        time.sleep(max(0.1, poll_interval))

    final = _summarize_inspection(r, insp_id)
    typer.echo(json.dumps(final, ensure_ascii=False))
    # 0 only when every job completed or was unsupported: a failed or cancelled job, or a cancelled inspection, is 1
    unfinished = final["counts"]["failed"] or final["counts"]["cancelled"] or final["status"] != "completed"
    raise typer.Exit(1 if unfinished else 0)


@app.command()
def status(
    insp_id: str = typer.Argument(..., help="Inspection ID (supports unique prefix)"),
    redis_host: str = typer.Option("localhost", envvar="REDIS_HOST", help="Redis host"),
    redis_port: int = typer.Option(6379, envvar="REDIS_PORT", help="Redis port"),
    json_out: bool = typer.Option(False, "--json", help="Emit JSON summary"),
):
    """Show current status of an inspection."""
    r = _connect_redis(redis_host, redis_port)
    try:
        resolved_id = _resolve_insp_id(r, insp_id)
    except ValueError as err:
        typer.echo(str(err), err=True)
        raise typer.Exit(1) from err

    if resolved_id != insp_id:
        typer.echo(f"Resolved inspection ID '{insp_id}' -> '{resolved_id}'", err=True)

    summary = _summarize_inspection(r, resolved_id)
    if json_out:
        typer.echo(json.dumps(summary, ensure_ascii=False))
    else:
        typer.echo(
            f"{summary['name']} · {resolved_id[:8]} · status={summary['status']} · "
            f"completed={summary['counts']['completed']} "
            f"failed={summary['counts']['failed']} "
            f"cancelled={summary['counts']['cancelled']} "
            f"total={summary['total']}"
        )


@app.command()
def cancel(
    insp_id: str = typer.Argument(..., help="Inspection ID (supports unique prefix)"),
    redis_host: str = typer.Option("localhost", envvar="REDIS_HOST", help="Redis host"),
    redis_port: int = typer.Option(6379, envvar="REDIS_PORT", help="Redis port"),
):
    """Cancel a running inspection by removing queued jobs and marking them cancelled."""

    r = _connect_redis(redis_host, redis_port)
    try:
        resolved_id = _resolve_insp_id(r, insp_id)
    except ValueError as err:
        typer.echo(str(err), err=True)
        raise typer.Exit(1) from err

    if resolved_id != insp_id:
        typer.echo(f"Resolved inspection ID '{insp_id}' -> '{resolved_id}'", err=True)

    meta = get_insp_meta(r, resolved_id)
    if not meta:
        typer.echo(f"No such inspection: {insp_id}", err=True)
        raise typer.Exit(1)
    if meta.get("status") != "running":
        typer.echo(f"Inspection {resolved_id[:8]} is {meta.get('status') or 'not started'}, not running: nothing to "
                   "cancel", err=True)  # fmt: skip
        raise typer.Exit(1)

    cancelled = cancel_inspection(r, resolved_id)
    typer.echo(f"Cancelled {cancelled} pending job(s) for {resolved_id[:8]}")


@export_app.command("config")
def export_config(
    insp_id: str = typer.Argument(..., help="Inspection ID"),
    out: str | None = typer.Option(
        None,
        "--out",
        "-o",
        help="Write JSON to this file instead of stdout",
    ),
    redis_host: str = typer.Option("localhost", envvar="REDIS_HOST", help="Redis host"),
    redis_port: int = typer.Option(6379, envvar="REDIS_PORT", help="Redis port"),
) -> None:
    """Export an inspection as a config for `run -c`: its name, workers and repositories at their pinned commits."""

    r = _connect_redis(redis_host, redis_port)
    try:
        resolved_id = _resolve_insp_id(r, insp_id)
    except ValueError as err:
        typer.echo(str(err), err=True)
        raise typer.Exit(1) from err

    if resolved_id != insp_id:
        typer.echo(f"Resolved inspection ID '{insp_id}' -> '{resolved_id}'", err=True)

    meta = get_insp_meta(r, resolved_id)
    if not meta:
        typer.echo(f"No such inspection: {insp_id}", err=True)
        raise typer.Exit(1)

    workers = get_insp_workers(r, resolved_id)
    repo_refs = [RepoRef.from_dict(repo_ref(data)) for data in get_insp_repos(r, resolved_id)]

    cfg_obj = InspectionConfig(
        schema_version="1",
        name=meta.get("name", resolved_id) or "",
        workers=workers,
        repos=repo_refs,
    )
    text = cfg_obj.to_json(indent=2)

    if out:
        path = Path(out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        typer.echo(str(path))
    else:
        typer.echo(text)


@export_app.command("cboms")
def export_cboms(
    insp_id: str = typer.Argument(..., help="Inspection ID"),
    dest: Path = EXPORT_DEST_OPTION,
    filename: str | None = typer.Option(
        None,
        "--filename",
        "-f",
        help="Optional ZIP filename (defaults to cboms_<insp>.zip)",
    ),
    redis_host: str = typer.Option("localhost", envvar="REDIS_HOST", help="Redis host"),
    redis_port: int = typer.Option(6379, envvar="REDIS_PORT", help="Redis port"),
) -> None:
    """Export a ZIP containing successful CBOMs for an inspection."""

    r = _connect_redis(redis_host, redis_port)
    try:
        resolved_id = _resolve_insp_id(r, insp_id)
    except ValueError as err:
        typer.echo(str(err), err=True)
        raise typer.Exit(1) from err

    if resolved_id != insp_id:
        typer.echo(f"Resolved inspection ID '{insp_id}' -> '{resolved_id}'", err=True)

    meta = get_insp_meta(r, resolved_id)
    if not meta:
        typer.echo(f"No such inspection: {insp_id}", err=True)
        raise typer.Exit(1)

    dest = dest.expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    zip_name = filename or f"cboms_{resolved_id[:8]}.zip"
    out_path = dest / zip_name

    data, count = build_cboms_zip(r, resolved_id)
    out_path.write_bytes(data)

    if count == 0:
        typer.echo(f"Created empty archive (no successful CBOMs) at {out_path}", err=True)
    else:
        typer.echo(f"Wrote {count} CBOM(s) for {resolved_id[:8]} to {out_path}")


@app.command()
def banner(
    redis_host: str = typer.Option(os.getenv("REDIS_HOST", "localhost"), "--redis-host"),
    redis_port: int = typer.Option(int(os.getenv("REDIS_PORT", "6379")), "--redis-port"),
) -> None:
    """Print usage hints and Redis connectivity, then exit."""
    ok = False
    try:
        r = redis.Redis(host=redis_host, port=redis_port, decode_responses=True)
        r.ping()
        ok = True
    except Exception:
        ok = False

    status = "ok" if ok else "unreachable"
    # Read ASCII art and print it verbatim, preserving any ANSI colors
    # embedded in the file. If there are no ANSI escapes, it will use the
    # terminal's default color.
    try:
        art_text = Path("./docs/logo.txt").read_text(encoding="utf-8")
    except OSError:
        art_text = ""

    if art_text:
        # Always preserve colors exactly as encoded in the file.
        # If the file has no ANSI codes, it will render with the terminal's default color.
        sys.stdout.write(art_text)
        if not art_text.endswith("\n"):
            sys.stdout.write("\n")
        sys.stdout.flush()

    typer.echo("")
    theme_color = typer.colors.BRIGHT_RED
    typer.secho("BF-CBOM CLI", fg=theme_color, bold=True)
    typer.echo(
        typer.style(
            "Create inspections, monitor their progress, and export artifacts.",
            fg=typer.colors.WHITE,
        )
    )

    status_color = typer.colors.GREEN if ok else typer.colors.RED
    typer.echo("")
    typer.secho(
        f"Redis {status}",
        fg=status_color,
        bold=True,
        nl=False,
    )
    typer.echo(typer.style(f"  {redis_host}:{redis_port}", fg=typer.colors.WHITE))

    typer.echo("")

    # Helper to emphasize the interesting part after the CLI path
    def _echo_uv(args: str) -> None:
        left = typer.style("uv run misc/cli/cli.py", fg=typer.colors.BRIGHT_BLACK)
        right = typer.style(args, bold=True)
        typer.echo(f"  {left} {right}")

    def _echo_piped(prefix: str, args: str) -> None:
        pre = typer.style(prefix, fg=typer.colors.BRIGHT_BLACK)
        left = typer.style("uv run misc/cli/cli.py", fg=typer.colors.BRIGHT_BLACK)
        right = typer.style(args, bold=True)
        typer.echo(f"  {pre} {left} {right}")

    typer.secho("Examples\n", fg=theme_color, bold=True)
    # 1) Watch
    typer.echo(typer.style("  # Watch live progress of existing inspection", fg=theme_color))
    _echo_uv("watch --insp-id <INSP_ID>")
    typer.echo("")
    # 2) Check status
    typer.echo(typer.style("  # Check status of a distinct inspection", fg=theme_color))
    _echo_uv("status <INSP_ID> --json")
    typer.echo("")
    # 3) Download all CBOMs
    typer.echo(typer.style("  # Download all CBOMs as zip", fg=theme_color))
    _echo_uv("export cboms <INSP_ID> --dest ./downloads")
    typer.echo("")
    # 4) Export config
    typer.echo(typer.style("  # Export a config for an existing inspection", fg=theme_color))
    _echo_uv("export config <INSP_ID> -o insp.json")
    typer.echo("")
    # 5) Run again with config (two styles)
    typer.echo(typer.style("  # Run again with config", fg=theme_color))
    _echo_uv("run -c insp.json --wait")
    _echo_piped("cat insp.json |", "run -c - --wait")
    typer.echo("")
    # 6) Cancel running inspection
    typer.echo(typer.style("  # Cancel a running inspection", fg=theme_color))
    _echo_uv("cancel <INSP_ID>")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.argv.append("--help")
    app()
