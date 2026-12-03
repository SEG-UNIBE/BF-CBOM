#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ]; then
  echo "usage: $0 <semver e.g., 0.3.2>" >&2
  exit 1
fi

V="$1"

# Always operate from repo root (not scripts/)
ROOT_DIR="$(git rev-parse --show-toplevel 2>/dev/null || pwd)"
cd "$ROOT_DIR"

echo "Bumping version to: $V"

# 1) Write VERSION file
echo "$V" > VERSION

# 2) Update pyproject.toml version
if [ -f pyproject.toml ]; then
  echo "Updating pyproject.toml ..."
  awk -v ver="$V" '
    BEGIN { inproj=0 }
    /^\[project\]/ { inproj=1 }
    /^\[/ && $0 !~ /^\[project\]/ { inproj=0 }
    inproj && /^[[:space:]]*version[[:space:]]*=/ {
      sub(/version[[:space:]]*=[[:space:]]*"[^\"]*"/, "version = \"" ver "\"")
      inproj=0
    }
    { print }
  ' pyproject.toml > pyproject.toml.__new__ && mv pyproject.toml.__new__ pyproject.toml
else
  echo "pyproject.toml not found in repo root ($ROOT_DIR); skipping."
fi

# 2b) Update CITATION.cff version (and its release date, when the file has one)
if [ -f CITATION.cff ]; then
  echo "Updating CITATION.cff ..."
  # portable (BSD/GNU sed): rewrite the existing top-level version and date-released lines
  TODAY="$(date -u +%Y-%m-%d)"
  sed -i.bak -E -e "s/^version: .*/version: $V/" -e "s/^date-released: .*/date-released: '$TODAY'/" CITATION.cff \
    && rm -f CITATION.cff.bak
fi

# 3) Refresh uv.lock so its version matches; CI installs with `uv sync --locked`, which fails on a stale lock, so a
# release without a refreshed lock stops here instead of shipping one
if ! command -v uv >/dev/null 2>&1; then
  echo "uv not found: it is needed to refresh uv.lock (https://docs.astral.sh/uv/)" >&2
  exit 1
fi
echo "Syncing uv.lock ..."
uv lock

# # 3) Commit and tag
# git add VERSION pyproject.toml 2>/dev/null || true
# if ! git diff --cached --quiet; then
#   git commit -m "chore(release): bump version to v$V"
# else
#   echo "Nothing to commit (version already set?)."
# fi

# # Create or move tag to new value
# if git rev-parse "v$V" >/dev/null 2>&1; then
#   echo "Tag v$V already exists; updating annotated tag."
#   git tag -fa "v$V" -m "BF-CBOM v$V"
# else
#   git tag -a "v$V" -m "BF-CBOM v$V"
# fi

# git push --follow-tags
