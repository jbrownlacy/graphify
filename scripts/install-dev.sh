#!/usr/bin/env bash
#
# Build and install the graphify CLI from this repo, replacing whatever
# `graphify` is currently on PATH.
#
# graphify is distributed as a uv tool: `uv tool install` creates a small
# launcher executable (graphify.exe / graphify-mcp.exe on Windows) in the uv
# bin directory and points it at an isolated venv holding the package and its
# ~30 tree-sitter grammar wheels. Installing from a local path builds a wheel
# from the working tree and swaps that venv's contents, so the same launcher
# now runs repo code.
#
# Without this, a stale PyPI install shadows the working tree: you edit
# graphify/build.py, run `graphify`, and get the released version instead.
#
# Usage:
#   scripts/install-dev.sh              # install working tree as the CLI
#   scripts/install-dev.sh --editable   # link the working tree; edits apply with no rebuild
#   scripts/install-dev.sh --mcp        # include the mcp extra (graphify-mcp)
#   scripts/install-dev.sh --all-extras # include every optional extra
#   scripts/install-dev.sh --no-skill   # do not refresh the agent skill files
#   scripts/install-dev.sh --dry-run    # print the uv command and exit
#
# The CLI is only half the install. `graphify install` copies the skill body
# into each detected agent's config dir (~/.claude/skills/graphify/ and
# friends), and that copy carries its own version stamp. Upgrading the package
# alone leaves the skill behind, and graphify warns on every invocation:
#   warning: skill is from graphify X, package is Y
# So this script refreshes both by default.

set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
PACKAGE="graphifyy"

EDITABLE=0
DRY_RUN=0
SKILL=1
EXTRAS=()

# Print the header comment as help text: everything from line 3 up to the first
# line that is not a comment. Anchored this way so editing the header cannot
# silently start leaking code into --help.
usage() {
    awk 'NR<3 {next} !/^#/ {exit} {sub(/^# ?/, ""); print}' "${BASH_SOURCE[0]}"
}

while [ $# -gt 0 ]; do
    case "$1" in
        -e|--editable)   EDITABLE=1 ;;
        --mcp)           EXTRAS+=("mcp") ;;
        --neo4j)         EXTRAS+=("neo4j") ;;
        --all-extras)    EXTRAS+=("mcp" "neo4j") ;;
        --no-skill)      SKILL=0 ;;
        -n|--dry-run)    DRY_RUN=1 ;;
        -h|--help)       usage; exit 0 ;;
        *)               echo "install-dev: unknown option '$1'" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

if ! command -v uv >/dev/null 2>&1; then
    cat >&2 <<'EOF'
install-dev: uv is not on PATH.

graphify's CLI is installed as a uv tool. Install uv first:
  winget install astral-sh.uv          # Windows
  curl -LsSf https://astral.sh/uv/install.sh | sh   # macOS / Linux
EOF
    exit 1
fi

# Version declared by the working tree. The only line-anchored `version` key in
# pyproject.toml belongs to [project]; `requires-python` and the dependency
# pins are all indented or differently named.
repo_version="$(sed -n 's/^version = "\(.*\)"/\1/p' "$REPO_ROOT/pyproject.toml" | head -1)"
if [ -z "$repo_version" ]; then
    echo "install-dev: could not read version from $REPO_ROOT/pyproject.toml" >&2
    exit 1
fi

# What is on PATH right now, so the script can report an honest before/after.
# A missing or broken existing install is not an error -- first run is normal.
before_version="$(graphify --version 2>/dev/null | awk '{print $2}' || true)"
before_path="$(command -v graphify 2>/dev/null || true)"

# uv is a native Windows binary under Git Bash, so hand it a native path.
# MSYS auto-converts bare POSIX paths, but appending '[mcp]' makes the argument
# stop looking like a path and the conversion silently does not happen --
# uv then gets '/d/Repos/graphify[mcp]' and cannot resolve it. `cygpath -m`
# yields 'D:/Repos/graphify': native drive letter, forward slashes, no
# backslash escaping to get wrong.
if command -v cygpath >/dev/null 2>&1; then
    repo_arg="$(cygpath -m "$REPO_ROOT")"
else
    repo_arg="$REPO_ROOT"
fi

# Build the install target. Extras ride on the path itself: uv accepts
# `uv tool install '.[mcp,neo4j]'` the same way pip does.
target="$repo_arg"
if [ ${#EXTRAS[@]} -gt 0 ]; then
    # Deduplicate so --mcp --all-extras does not produce '[mcp,mcp,neo4j]'.
    joined="$(printf '%s\n' "${EXTRAS[@]}" | sort -u | paste -sd, -)"
    target="${repo_arg}[${joined}]"
fi

cmd=(uv tool install --force --reinstall)
[ "$EDITABLE" -eq 1 ] && cmd+=(--editable)
cmd+=("$target")

echo "repo      $REPO_ROOT"
echo "version   ${before_version:-<not installed>} -> $repo_version"
[ -n "$before_path" ] && echo "replacing $before_path"
echo "command   ${cmd[*]}"
echo

if [ "$DRY_RUN" -eq 1 ]; then
    echo "install-dev: dry run, nothing installed."
    exit 0
fi

"${cmd[@]}"

# uv writes launchers into its own bin dir, which is not guaranteed to be the
# PATH entry that wins. Re-resolve rather than assuming the install took effect.
hash -r 2>/dev/null || true

after_path="$(command -v graphify 2>/dev/null || true)"
if [ -z "$after_path" ]; then
    cat >&2 <<EOF

install-dev: install reported success but 'graphify' is not on PATH.
Add uv's bin directory to PATH:
  $(uv tool dir --bin 2>/dev/null || echo '~/.local/bin')
EOF
    exit 1
fi

after_version="$(graphify --version 2>/dev/null | awk '{print $2}' || true)"

echo
echo "installed $after_path"
echo "reports   ${after_version:-<no version output>}"

if [ "$after_version" != "$repo_version" ]; then
    cat >&2 <<EOF

install-dev: FAILED verification.
  pyproject.toml declares  $repo_version
  '$after_path' reports    ${after_version:-<none>}

Another 'graphify' earlier on PATH is probably shadowing the uv launcher.
Check for competing installs:
  command -v -a graphify
  uv tool list
EOF
    exit 1
fi

if [ "$EDITABLE" -eq 1 ]; then
    echo "mode      editable -- edits under $REPO_ROOT/graphify apply on the next run"
else
    echo "mode      snapshot -- re-run this script after changing graphify/*.py"
fi

# Refresh the per-agent skill copies so their version stamp matches the package
# we just installed. `graphify install` with no --platform detects which agents
# are present and updates only those.
if [ "$SKILL" -eq 1 ]; then
    echo
    echo "refreshing agent skills (graphify install)"
    if graphify install; then
        # The warning is emitted on stderr by every invocation while the stamps
        # disagree, so a clean run here is the actual proof they now match.
        if graphify --version 2>&1 | grep -q "skill is from graphify"; then
            echo "install-dev: warning -- skill version stamp still mismatched." >&2
            echo "             Run 'graphify install --platform <name>' for the agent that lags." >&2
        fi
    else
        echo "install-dev: warning -- 'graphify install' failed; CLI is current but skills are stale." >&2
        echo "             Re-run it yourself, or pass --no-skill to silence this step." >&2
    fi
fi
