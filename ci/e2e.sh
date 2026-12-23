#!/usr/bin/env bash
# The real CLI, end to end: run, sign with a throwaway key, card, strict verify, repeat the committed
# example's result, then tamper with each thing a verifier can hold. Usage: ci/e2e.sh <python> <out-dir> <lra-dir>
set -uo pipefail
# In a git hook GIT_DIR names the hook's repository, and wins over `git -C`.
# shellcheck disable=SC2046  # one name per word
unset $(git rev-parse --local-env-vars 2>/dev/null)
cd "$(dirname "$0")/.." || exit 1
PY=$1 W=$2/e2e LRA=$3
[ -n "$LRA" ] || { echo "SKIP: local-repo-assistant not found"; exit 0; }
command -v pdftotext >/dev/null || { echo "SKIP: pdftotext (poppler) not found"; exit 0; }
rm -rf "$W"; mkdir -p "$W/keys"
trap 'rm -rf "$W/keys"' EXIT
fail() { echo "FAIL: $*"; exit 1; }
EA() { "$PY" -m eval_attest "$@"; }

# Work on a committed copy, so uncommitted work in the sibling folder does not matter.
# -L copies what a link points at: the tampering below must not write through one into the caller's files.
mkdir "$W/repo" || fail "mkdir"
cp -RL "$LRA/src" "$LRA/examples" "$W/repo/" || fail "copy"
find "$W/repo" -name .lra -prune -exec rm -rf {} +
g() { git -C "$W/repo" -c user.name=ci -c user.email=ci@localhost -c commit.gpgsign=false -c core.hooksPath=/dev/null "$@"; }
{ g init -q && g add -A -f && g commit -qm snapshot; } || fail "git"

for k in ci other; do EA keygen "$W/keys/$k.key" >/dev/null || fail "keygen"; done
EA run lra-bm25 --lra "$W/repo" --out "$W/run" || fail "run"
EA sign "$W/run" --key "$W/keys/ci.key" || fail "sign"
EA card "$W/run/attestation.json" --key "$W/keys/ci.key.pub" --out "$W/run/card.md" || fail "card"

check() { # check <attestation> <key> <card> <results> <config>
  EA verify "$1" --key "$2" --card "$3" --results "$4" --config "$5" --manifest "$W/run/manifest.json" \
    --dataset "corpus=$W/repo/examples/corpus/greenhouse" --dataset "cases=$W/repo/examples/eval/greenhouse.jsonl" \
    --code "$W/repo" --strict >"$W/verify.txt" 2>&1
}
A=$W/run/attestation.json K=$W/keys/ci.key.pub C=$W/run/card.md R=$W/run/results.jsonl F=$W/run/config.json
check "$A" "$K" "$C" "$R" "$F" || { cat "$W/verify.txt"; fail "strict verify"; }
echo "strict verify ok"

if cmp -s "$R" examples/lra-greenhouse/results.jsonl; then echo "repeats the committed example's per-item results"
else diff "$R" examples/lra-greenhouse/results.jsonl | head -5; fail "results differ from the committed example"; fi

refused() { # refused <check name> <args for check>
  local name=$1; shift
  if check "$@"; then fail "tampered $name was accepted"; fi
  grep -q "^FAIL *$name " "$W/verify.txt" || { cat "$W/verify.txt"; fail "$name was not the check that failed"; }
  echo "tampered $name refused"
}
edit() { "$PY" - "$@" <<'P'
import base64, json, sys
src, dst, what = sys.argv[1:]
env = json.load(open(src))
if what == "metric":
    st = json.loads(base64.b64decode(env["payload"]))
    st["predicate"]["metrics"][0]["value"] = 0.99
    env["payload"] = base64.b64encode(json.dumps(st).encode()).decode()
else:
    raw = bytearray(base64.b64decode(env["signatures"][0]["sig"])); raw[5] ^= 1
    env["signatures"][0]["sig"] = base64.b64encode(bytes(raw)).decode()
json.dump(env, open(dst, "w"))
P
}
edit "$A" "$W/metric.json" metric; refused signature "$W/metric.json" "$K" "$C" "$R" "$F"
edit "$A" "$W/sig.json" sig; refused signature "$W/sig.json" "$K" "$C" "$R" "$F"
refused key "$A" "$W/keys/other.key.pub" "$C" "$R" "$F"
sed 's/| mrr | 0\../| mrr | 0.99/' "$C" >"$W/card.md"; refused card "$A" "$K" "$W/card.md" "$R" "$F"
sed '1s/"rank":[0-9]*/"rank":9/' "$R" >"$W/results.jsonl"; refused results "$A" "$K" "$C" "$W/results.jsonl" "$F"
sed 's/5/3/' "$F" >"$W/config.json"; refused config "$A" "$K" "$C" "$R" "$W/config.json"
echo "# edit" >>"$W/repo/src/local_repo_assistant/search.py"; refused code "$A" "$K" "$C" "$R" "$F"
g checkout -q -- . ; echo '{"q": "extra?", "expect": ["README.md"]}' >>"$W/repo/examples/eval/greenhouse.jsonl"
refused dataset "$A" "$K" "$C" "$R" "$F"
grep -q "changed cases" "$W/verify.txt" || fail "the changed file is not named"
echo "e2e ok"
