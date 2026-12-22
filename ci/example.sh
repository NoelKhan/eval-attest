#!/usr/bin/env bash
# Verify the committed example. Usage: ci/example.sh <python> <out-dir> <lra-dir or empty>
# Without local-repo-assistant the dataset check is left out; everything else still runs.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
PY=$1 OUT=$2 LRA=$3 EX=examples/lra-greenhouse
args=(--results "$EX/results.jsonl" --config "$EX/config.json" --manifest "$EX/manifest.json" --card "$EX/card.md")
want="code, commit"
if [ -n "$LRA" ]; then
  args+=(--dataset "corpus=$LRA/examples/corpus/greenhouse" --dataset "cases=$LRA/examples/eval/greenhouse.jsonl")
else
  want="dataset, code, commit"
  echo "PARTIAL: local-repo-assistant not found, so the example's dataset is not checked"
fi
"$PY" -m eval_attest verify "$EX/attestation.json" --key "$EX/signer.pub" "${args[@]}" | tee "$OUT/example.txt" || exit 1
# The code is left out on purpose: it names the commit that was evaluated, not today's.
grep -qx "not checked: $want" "$OUT/example.txt" || { echo "FAIL: expected only these unchecked: $want"; exit 1; }
