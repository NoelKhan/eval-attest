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

A value of `"none"` for `model` or `prompt` is **the signer's word only**: `verify` shows it as `says`,
and fails if you supply a model or prompt anyway.

"Checked with" is the evidence a verifier needs. Without it, `verify` reports the check as not done.

| field                                            | meaning                                                                      | checked with                         |
| ------------------------------------------------ | ---------------------------------------------------------------------------- | ------------------------------------ |
| `subject[0].digest.sha256`                       | hash of the per-item results                                                 | `--results`                          |
| `predicate.dataset.merkleRoot`                   | root of the Merkle manifest (below)                                          | `--dataset`                          |
| `predicate.dataset.fileCount`, `totalBytes`      | dataset size                                                                 | `--dataset`                          |
| `predicate.dataset.algorithm`                    | always `rfc6962-sha256`                                                      | nothing                              |
| `predicate.model`                                | `{name, sha256}`, or `"none"` when no model was used                         | `--model-sha256` (digest only)       |
| `predicate.prompt`                               | `{sha256}`, or `"none"`                                                      | `--prompt`                           |
| `predicate.config.sha256`                        | hash of the config file's bytes                                              | `--config`                           |
| `predicate.code.tree`                            | git tree of the evaluated folder; the same in a fork or an export            | `--code`                             |
| `predicate.code.commit`, `path`                  | the commit, and the folder's path in that repository                         | `--code`, a clone that has it        |
| `predicate.code.dirty`                           | true if the folder had uncommitted changes; the code check then always fails | nothing (false is the signer's word) |
| `predicate.metrics[]`                            | `{name, kind, value, trials}`; a proportion adds `successes` and `interval`  | `--results`, computed again          |
| `predicate.metrics[].interval`                   | `{method: "wilson", confidence: 0.95, low, high}`                            | nothing, computed again              |
| `predicate.results.count`                        | number of items                                                              | `--results`                          |
| `predicate.evaluator`, `attestor`, `environment` | names and versions of the tools                                              | **the signer's word only**           |
| `predicate.dataset.name`, `predicate.model.name` | labels for people                                                            | **the signer's word only**           |
| `predicate.startedOn`, `finishedOn`              | the signer's clock, UTC                                                      | **the signer's word only**           |

`tests/test_verify.py` has a tampering test for each checked field. Another test fails if a new field
is neither checked nor listed as the signer's word.

Unknown extra fields are allowed, as in-toto asks, and nothing checks them. `verify` does not mention
them, so treat any field that is not in this table as the signer's word only.

### Names

Every name and version, and both times, must be printable text with no invisible characters and no
leading, trailing or repeated spaces. The `statement` check fails otherwise, because two different
names could look the same, or a name could send control codes to a terminal. Two metrics can't share a
name, even if they encode an accented letter differently. Lookalike letters from different alphabets are not detected.

## Metrics

The kind follows from the scores, and `verify --results` checks it, so a metric can't be relabelled to
lose its interval. If every score is 0 or 1 it is a `proportion`, and gets a 95% Wilson score interval.
Anything else, such as MRR, is a `mean` and gets no interval. A statement that gives a mean `successes`
or an `interval` is refused. (An MRR where every question is ranked
first or missed is therefore a proportion.) The interval treats items as independent
draws. Questions written by one person about one corpus are not that, so read it as a lower bound on
the uncertainty.

`verify --results` also fails when the results hold a score that the statement leaves out, so a poor
metric can't be dropped quietly.

## Per-item results

JSON Lines. Each line needs a unique text `id` and `scores`, a map from metric name to number. Every item needs
every score. Other keys are allowed, and are covered by the hash. A repeated JSON key is refused,
because two readers could see different values.

## Merkle manifest

- The dataset is one or more named parts, each a folder or one file. For lra they are `corpus` and
  `cases`, so the labels are bound along with the documents.
- Each file is one leaf: `SHA-256(0x00 || J)`, where `J` is the canonical JSON (sorted keys, no
  spaces, UTF-8) of `{"path", "sha256", "size"}`. `path` is `part/relative/path`, or just `part` for a
  single file.
- Leaves are sorted by the UTF-8 bytes of `path`. Inner nodes are `SHA-256(0x01 || left || right)`,
  split as in [RFC 6962](https://www.rfc-editor.org/rfc/rfc6962#section-2.1). An odd leaf is not duplicated.
- A manifest file is `{algorithm, root, fileCount, totalBytes, files}`. One given to `verify` or `sign`
  must agree with itself: the first four are recomputed from `files`. Each entry needs a text `path`, a
  lower-case hex `sha256` and a whole `size`, and no path may be listed twice.
- Symlinks, empty datasets and folders that can't be read are refused.
- Files and folders named `.DS_Store`, `.git`, `.lra` or `__pycache__` are left out. If an evaluator
  reads one of those, the attestation does not cover it.
- The reverse also happens: the manifest covers every other file, including ones the evaluator never
  reads, such as file types lra does not search.

## Code

`tree` is what git stores, not what a checkout shows: filters, line-ending rules and replace refs are
ignored. `run` evaluates exactly those bytes, and refuses a tree with submodules or with links that
leave the folder, because it does not hold their content. `verify --code` compares git trees. It does
not look for submodules or links, so check for those when you review someone else's attested code.

## What a published attestation gives away

The dataset's name, size and file count, the metrics, and hashes. Also the evaluated folder's path
inside its repository, the commit, the model's name, the operating system, the Python and tool versions,
and when it ran. The card leaves out the path, the versions and the start time, but `attestation.json`
has them all. A hash hides content only when the
content is hard to guess. Anyone who already has the exact dataset can confirm that it is yours, and
a small results file with few possible values could be found by trying them all. `manifest.json` holds
file names, and `results.jsonl` holds per-item detail. For private data, publish neither.

## Trust in the key

The verifier passes the public key it trusts. The envelope's `keyid` (SHA-256 of the DER public key)
only makes the error clearer. There is no revocation, expiry or trusted timestamp in v0.1.
