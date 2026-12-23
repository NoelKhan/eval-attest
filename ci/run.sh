#!/usr/bin/env bash
# shellcheck disable=SC2329  # stage_* functions are called indirectly
# eval-attest local CI. Usage: ci/run.sh [--fast]   (STAGES=a,b to pick stages)
#   full : preflight, static, unit, example, e2e (e2e skips without local-repo-assistant or pdftotext)
#   fast : preflight, static, unit, example
set -uo pipefail
# In a git hook GIT_DIR names the hook's repository, and wins over `git -C`.
# shellcheck disable=SC2046  # one name per word
unset $(git rev-parse --local-env-vars 2>/dev/null)
cd "$(dirname "$0")/.." || exit 1
ROOT=$PWD
FAST=0
for a in "$@"; do
  case "$a" in
    --fast) FAST=1 ;;
    -h|--help) sed -n 2,5p "$0"; exit 0 ;;
    *) echo "unknown option: $a" >&2; exit 64 ;;
  esac
done
if [ -n "${STAGES:-}" ]; then
  IFS=',' read -r -a RUN_STAGES <<<"$STAGES"
elif [ "$FAST" = 1 ]; then
  RUN_STAGES=(preflight static unit example)
else
  RUN_STAGES=(preflight static unit example e2e)
fi

RUN_ID="$(date +%Y%m%d-%H%M%S)"
OUT="$ROOT/.data/ci/$RUN_ID"
mkdir -p "$OUT"
PY="$ROOT/.venv/bin/python"
BASE_PY="${EVAL_ATTEST_BASE_PYTHON:-}"
if [ -z "$BASE_PY" ]; then
  if [ -x /usr/local/bin/python3.13 ]; then BASE_PY=/usr/local/bin/python3.13; else BASE_PY=python3; fi
fi
export PYTHONPYCACHEPREFIX="$ROOT/.data/pycache"
export PIP_CACHE_DIR="$ROOT/.data/pip-cache"
RESULTS=()
FAILED=0

stage_preflight() {
  if [ ! -x "$PY" ]; then
    echo "creating .venv from $BASE_PY"
    "$BASE_PY" -m venv "$ROOT/.venv" || return 1
  fi
  "$PY" -c 'import sys; assert sys.version_info >= (3, 10), sys.version; print(sys.version)' || return 1
  if ! "$PY" -c 'import eval_attest, cryptography, pytest, ruff' 2>/dev/null; then
    # Wheels only for cryptography: a source build needs a Rust toolchain.
    "$PY" -m pip install -q --only-binary cryptography,cffi -e '.[dev]' || return 1
  fi
  echo "local-repo-assistant: ${EVAL_ATTEST_LRA_DIR:-not found}"
}

stage_static() {
  "$PY" -m ruff check --no-cache src tests || return 1
  "$PY" -m ruff format --no-cache --check src tests || return 1
  if command -v shellcheck >/dev/null; then shellcheck ci/*.sh; else echo "PARTIAL: shellcheck not installed"; fi
}

# Four parts side by side: together they take as long as the slowest one.
stage_unit() {
  local rc=0 part pids=() a=tests/test_verify.py b=tests/test_review_findings.py c=tests/test_second_review.py
  "$PY" -m pytest -q -p no:cacheprovider -rs "$a" >"$OUT/unit-1.log" 2>&1 & pids+=($!)
  "$PY" -m pytest -q -p no:cacheprovider -rs "$b" >"$OUT/unit-2.log" 2>&1 & pids+=($!)
  "$PY" -m pytest -q -p no:cacheprovider -rs "$c" >"$OUT/unit-3.log" 2>&1 & pids+=($!)
  "$PY" -m pytest -q -p no:cacheprovider -rs --ignore "$a" --ignore "$b" --ignore "$c" >"$OUT/unit-4.log" 2>&1 & pids+=($!)
  for part in "${pids[@]}"; do wait "$part" || rc=1; done
  cat "$OUT"/unit-[1234].log
  if [ -z "${EVAL_ATTEST_LRA_DIR:-}" ] || ! command -v pdftotext >/dev/null; then
    echo "PARTIAL: the lra tests need local-repo-assistant and pdftotext"
  fi
  return "$rc"
}

stage_example() { "$ROOT/ci/example.sh" "$PY" "$OUT" "${EVAL_ATTEST_LRA_DIR:-}"; }

stage_e2e() { "$ROOT/ci/e2e.sh" "$PY" "$OUT" "${EVAL_ATTEST_LRA_DIR:-}"; }

EVAL_ATTEST_LRA_DIR=$("$ROOT/ci/find-lra.sh" "$OUT") || { echo "find-lra failed" >&2; exit 1; }
if [ -n "$EVAL_ATTEST_LRA_DIR" ]; then export EVAL_ATTEST_LRA_DIR; else unset EVAL_ATTEST_LRA_DIR; fi

for s in "${RUN_STAGES[@]}"; do
  if ! declare -F "stage_$s" >/dev/null; then echo "unknown stage: $s" >&2; exit 64; fi
  printf '== %s\n' "$s"
  start=$(date +%s)
  stage_"$s" >"$OUT/$s.log" 2>&1
  rc=$?
  dur=$(( $(date +%s) - start ))
  status=pass
  if [ $rc -eq 0 ] && grep -q '^SKIP:' "$OUT/$s.log"; then status=skip; fi
  if [ $rc -eq 0 ] && grep -q '^PARTIAL:' "$OUT/$s.log"; then status=partial; fi
  if [ $rc -ne 0 ]; then status=fail; FAILED=1; fi
  tail -n 3 "$OUT/$s.log" | sed 's/^/   /'
  printf '   -> %s (%ss)\n' "$status" "$dur"
  RESULTS+=("$s|$status|$dur")
  [ $rc -ne 0 ] && break
done

{
  echo "# eval-attest CI $RUN_ID"
  echo
  echo "| stage | result | seconds |"
  echo "|---|---|---|"
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; echo "| $n | $st | $d |"; done
} >"$OUT/report.md"
{
  printf '{"run":"%s","ok":%s,"stages":[' "$RUN_ID" "$([ $FAILED = 0 ] && echo true || echo false)"
  sep=""
  for r in "${RESULTS[@]}"; do IFS='|' read -r n st d <<<"$r"; printf '%s{"name":"%s","result":"%s","seconds":%s}' "$sep" "$n" "$st" "$d"; sep=","; done
  printf ']}\n'
} >"$OUT/report.json"
echo "report: $OUT/report.md"
exit $FAILED
