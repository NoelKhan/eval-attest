# The eval-result predicate, v0.1

An attestation is a [DSSE](https://github.com/secure-systems-lab/dsse) envelope around an
[in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md),
signed with ed25519.

- `payloadType`: `application/vnd.in-toto+json`
- `predicateType`: `https://github.com/NoelKhan/eval-attest/predicate/eval-result/v0.1`. This is
  an identifier. It does not resolve to a page yet.
- `subject`: exactly one entry, `results.jsonl`, with the SHA-256 of the per-item results.

in-toto already has a [test-result](https://github.com/in-toto/attestation/blob/main/spec/predicates/test-result.md)
predicate. It records passed and failed tests, and has no place for metric values, intervals or a
dataset, so this one is separate.

## Fields

"Checked with" is the evidence a verifier needs. Without it, `verify` reports the check as not done.

| field                                            | meaning                                                                      | checked with                   |
| ------------------------------------------------ | ---------------------------------------------------------------------------- | ------------------------------ |
| `subject[0].digest.sha256`                       | hash of the per-item results                                                 | `--results`                    |
| `predicate.dataset.merkleRoot`                   | root of the Merkle manifest (below)                                          | `--dataset`                    |
| `predicate.dataset.fileCount`, `totalBytes`      | dataset size                                                                 | `--dataset`                    |
| `predicate.dataset.algorithm`                    | always `rfc6962-sha256`                                                      | nothing                        |
| `predicate.model`                                | `{name, sha256}`, or `"none"` when no model was used                         | `--model-sha256` (digest only) |
| `predicate.prompt`                               | `{sha256}`, or `"none"`                                                      | `--prompt`                     |
| `predicate.config.sha256`                        | hash of the config file's bytes                                              | `--config`                     |
| `predicate.code.tree`                            | git tree of the evaluated folder; the same in a fork or an export            | `--code`                       |
| `predicate.code.commit`, `path`                  | the commit, and the folder's path in that repository                         | `--code`, a clone that has it  |
| `predicate.code.dirty`                           | true if the folder had uncommitted changes; the code check then always fails | nothing                        |
| `predicate.metrics[]`                            | `{name, kind, value, trials}`; a proportion adds `successes` and `interval`  | `--results`, computed again    |
| `predicate.metrics[].interval`                   | `{method: "wilson", confidence: 0.95, low, high}`                            | nothing, computed again        |
| `predicate.results.count`                        | number of items                                                              | `--results`                    |
| `predicate.evaluator`, `attestor`, `environment` | names and versions of the tools                                              | **the signer's word only**     |
| `predicate.dataset.name`, `predicate.model.name` | labels for people                                                            | **the signer's word only**     |
| `predicate.startedOn`, `finishedOn`              | the signer's clock, UTC                                                      | **the signer's word only**     |

`tests/test_verify.py` has a tampering test for each checked field. Another test fails if a new field
is neither checked nor listed as the signer's word.

## Metrics

A `proportion` has a score of 0 or 1 per item, and gets a 95% Wilson score interval. A `mean` is any
other per-item average, such as MRR, and gets no interval. The interval treats items as independent
draws. Questions written by one person about one corpus are not that, so read it as a lower bound on
the uncertainty.

`verify --results` also fails when the results hold a score that the statement leaves out, so a poor
metric can't be dropped quietly.

## Per-item results

JSON Lines. Each line needs a unique `id` and `scores`, a map from metric name to number. Other keys
are allowed, and are covered by the hash.

## Merkle manifest

- The dataset is one or more named parts, each a folder or one file. For lra they are `corpus` and
  `cases`, so the labels are bound along with the documents.
- Each file is one leaf: `SHA-256(0x00 || J)`, where `J` is the canonical JSON (sorted keys, no
  spaces, UTF-8) of `{"path", "sha256", "size"}`. `path` is `part/relative/path`, or just `part` for a
  single file.
- Leaves are sorted by the UTF-8 bytes of `path`. Inner nodes are `SHA-256(0x01 || left || right)`,
  split as in [RFC 6962](https://www.rfc-editor.org/rfc/rfc6962#section-2.1). An odd leaf is not duplicated.
- Symlinks and empty datasets are refused.
- Files and folders named `.DS_Store`, `.git`, `.lra` or `__pycache__` are left out. If an evaluator
  reads one of those, the attestation does not cover it.

## What a published attestation gives away

The dataset's name, size and file count, the metrics, and hashes. A hash hides content only when the
content is hard to guess. Anyone who already has the exact dataset can confirm that it is yours, and
a small results file with few possible values could be found by trying them all. `manifest.json` holds
file names, and `results.jsonl` holds per-item detail. For private data, publish neither.

## Trust in the key

The verifier passes the public key it trusts. The envelope's `keyid` (SHA-256 of the DER public key)
only makes the error clearer. There is no revocation, expiry or trusted timestamp in v0.1.
