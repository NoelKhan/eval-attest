#!/usr/bin/env bash
# Print a local-repo-assistant folder to evaluate, or nothing when there is none. Usage: ci/find-lra.sh <scratch-dir>
# Order: $EVAL_ATTEST_LRA_DIR, the sibling folder, then this repo's HEAD (sparse checkouts have no sibling).
set -uo pipefail
# In a git hook GIT_DIR names the hook's repository, and wins over `git -C`.
# shellcheck disable=SC2046  # one name per word
unset $(git rev-parse --local-env-vars 2>/dev/null)
cd "$(dirname "$0")/.." || exit 1
if [ -n "${EVAL_ATTEST_LRA_DIR:-}" ]; then echo "$EVAL_ATTEST_LRA_DIR"; exit 0; fi
if [ -d ../local-repo-assistant/src ]; then (cd ../local-repo-assistant && pwd); exit 0; fi
top=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
git -C "$top" cat-file -e HEAD:local-repo-assistant/src 2>/dev/null || exit 0
rm -rf "$1/lra" && mkdir -p "$1/lra" || exit 1
# Not `git archive`: the monorepo's .gitattributes strips examples, tests and *.md from archives.
# A temporary index leaves the repo's own index alone.
out=$(cd "$1/lra" && pwd) || exit 1
(
  export GIT_INDEX_FILE="$out/index"
  git -C "$top" read-tree --prefix=local-repo-assistant/ HEAD:local-repo-assistant &&
    git -C "$top" checkout-index -a -f --ignore-skip-worktree-bits --prefix="$out/"
) || exit 1
rm -f "$out/index"
# The run needs a commit to describe. The folder's tree hash is the same as in the original repo.
g() { git -C "$out" -c user.name=ci -c user.email=ci@localhost -c commit.gpgsign=false -c core.hooksPath=/dev/null "$@"; }
{ g init -q && g add -A -f && g commit -qm snapshot; } || exit 1
if [ "$(g rev-parse HEAD:local-repo-assistant)" != "$(git -C "$top" rev-parse HEAD:local-repo-assistant)" ]; then
  echo "find-lra: the extracted copy differs from HEAD" >&2
  exit 1
fi
echo "$out/local-repo-assistant"
