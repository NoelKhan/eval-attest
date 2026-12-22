#!/usr/bin/env bash
# Print a local-repo-assistant folder to evaluate, or nothing when there is none. Usage: ci/find-lra.sh <scratch-dir>
# Order: $EVAL_ATTEST_LRA_DIR, the sibling folder, then this repo's HEAD (sparse checkouts have no sibling).
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
if [ -n "${EVAL_ATTEST_LRA_DIR:-}" ]; then echo "$EVAL_ATTEST_LRA_DIR"; exit 0; fi
if [ -d ../local-repo-assistant/src ]; then (cd ../local-repo-assistant && pwd); exit 0; fi
top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
git -C "$top" cat-file -e HEAD:local-repo-assistant/src 2>/dev/null || exit 0
rm -rf "$1/lra" && mkdir -p "$1/lra" || exit 1
git -C "$top" archive HEAD local-repo-assistant | tar -x -C "$1/lra" || exit 1
# The run needs a commit to describe. The folder's tree hash is the same as in the original repo.
g() { git -C "$1/lra" -c user.name=ci -c user.email=ci@localhost -c commit.gpgsign=false -c core.hooksPath=/dev/null "${@:2}"; }
g "$1" init -q && g "$1" add -A -f && g "$1" commit -qm snapshot || exit 1
echo "$1/lra/local-repo-assistant"
