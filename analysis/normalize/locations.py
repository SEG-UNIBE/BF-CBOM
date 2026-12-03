"""Where a reported location points: repo-relative paths, and the source-code extensions per language
(`common/languages.py`, shared with the runner, which counts a snapshot's source files into the record)."""

from __future__ import annotations

from common.languages import CODE_EXT  # noqa: F401  re-exported for the normalizer and the analysis CLI


def relative_location(location: str, *, repo_markers: tuple[str, ...] = ("/repo/",)) -> str:
    """Repo-relative path: strip `./`; an absolute path (a tool's temporary clone, `/tmp/cradar-x/repo/src/a.py`) is cut
    after its first marker (`/repo/`). A relative path is the repository's own and stays whole, even with a `repo`
    directory in it (`tools/tuf/pkg/repo/repo.go`)."""
    loc = str(location).strip().replace("\\", "/")
    if loc.startswith("/"):
        for marker in repo_markers:
            idx = loc.find(marker)
            if idx >= 0:
                return loc[idx + len(marker) :]
    while loc.startswith("./"):
        loc = loc[2:]
    return loc
