# eval-attest

Publish an evaluation score that other people can check, without publishing the data behind it.

`eval-attest` runs an evaluation and signs a statement that binds the metric values to the exact
dataset, config, prompt, model, code and per-item results. Anyone with your public key can check that
the published numbers are the ones you signed. Anyone who also holds the data can check the rest.

## What an attestation does NOT prove

A signature shows who stated a result, and that it has not changed since. It does **not** prove:

- **that the labels are honest.** Wrong or generous labels are signed just as happily as good ones.
- **that the dataset is representative.** A score on 28 questions about one small repo says little
  about yours. The interval covers sampling error only.
- **that this was the only run.** Someone can run ten configs and sign the best. Repeating a run shows
  that it can be reproduced, not that it wasn't picked.
- **that the evaluation ran at all.** The key holder could sign made-up numbers. To rule that out, you
  need the data, and to run it again.
- **when it ran.** The times come from the signer's own clock.

## Quick start

You need Python 3.10+, git, and a clone of
[local-repo-assistant](https://github.com/NoelKhan/local-repo-assistant) (`lra`), whose retrieval eval is
the first one wrapped. Its sample corpus has a PDF, so you also need `pdftotext` from poppler.
No model is used.

```bash
python3 -m venv .venv && .venv/bin/pip install -e . && source .venv/bin/activate

eval-attest keygen ~/eval-attest.key                       # private key, plus ~/eval-attest.key.pub
eval-attest run lra-bm25 --lra ../local-repo-assistant --out out
eval-attest sign out --key ~/eval-attest.key               # writes out/attestation.json
eval-attest card out/attestation.json --key ~/eval-attest.key.pub --out out/card.md
```

## Verify the example

[examples/lra-greenhouse/](examples/lra-greenhouse/) is a real signed run. Its data is public, so
everything is there to check:

```bash
cd examples/lra-greenhouse
LRA=../../../local-repo-assistant/examples
eval-attest verify attestation.json --key signer.pub --card card.md \
  --results results.jsonl --config config.json --manifest manifest.json \
  --dataset corpus=$LRA/corpus/greenhouse --dataset cases=$LRA/eval/greenhouse.jsonl
```

| metric | value | basis      | 95% Wilson interval |
| ------ | ----- | ---------- | ------------------- |
| hit@1  | 0.893 | 25/28      | 0.728 to 0.963      |
| hit@3  | 1.000 | 28/28      | 0.879 to 1.000      |
| hit@5  | 1.000 | 28/28      | 0.879 to 1.000      |
| MRR    | 0.946 | mean of 28 | not a proportion    |

Add `--code ../../../local-repo-assistant` to check the code too. With the public clone at commit
`ad2badd`, `code` passes, because the folder's git tree is the same as the attested one. `commit`
fails, because the run was made in the private monorepo this project is developed in, and that commit
is not in the public repo.

BM25 only, on lra's bundled greenhouse set. A perfect 28 out of 28 still leaves room for a true rate
of 0.88. The key beside the example shows only that the files match each other. To know who signed
something, get the key from somewhere you trust.

## What verify checks

Each check ends as `ok`, `FAIL`, `--` (not checked, for lack of evidence) or `says` (only the signer's
word: nobody can confirm "no model was used"). The last lines list the last two kinds. The exit code is
0 when nothing failed, 1 when something did, and 2 for bad usage or unreadable input. `--strict` also
fails when a check could not run. It accepts `says`.

| check       | fails when                                                                                                                  | needs                 |
| ----------- | --------------------------------------------------------------------------------------------------------------------------- | --------------------- |
| `key`       | another key signed it, going by its key id                                                                                  | `--key`               |
| `signature` | any byte of the statement or the signature changed                                                                          |                       |
| `statement` | it is not a valid eval-result statement, or a name in it holds invisible or control characters                              |                       |
| `intervals` | a proportion, its counts and its interval disagree                                                                          |                       |
| `dataset`   | a file was edited, added, removed or renamed (`--manifest` names it), or the manifest contradicts itself or the signed root | `--dataset NAME=PATH` |
| `results`   | the per-item results changed                                                                                                | `--results`           |
| `metrics`   | a value or kind doesn't follow from the results, or a scored metric was left out                                            | `--results`           |
| `config`    | the config changed                                                                                                          | `--config`            |
| `prompt`    | the prompt changed, or one is given where none was used                                                                     | `--prompt`            |
| `model`     | the digest differs, or one is given where none was used                                                                     | `--model-sha256`      |
| `code`      | the folder's git tree differs, or the run used uncommitted code (this needs no evidence)                                    | `--code`              |
| `commit`    | the attested commit is missing, or holds different code                                                                     | `--code`              |
| `card`      | the published card differs from what the attestation says, in anything but Windows line endings                             | `--card`              |

Nothing in the statement is read until the signature holds.

## What to publish

| file                                          | publish for private data? | holds                                                                                             |
| --------------------------------------------- | ------------------------- | ------------------------------------------------------------------------------------------------- |
| `attestation.json`, `card.md`, the `.pub` key | yes                       | metrics, dataset name and size, hashes, code folder path, commit, OS and tool versions, run times |
| `config.json`                                 | usually                   | the settings                                                                                      |
| `manifest.json`                               | no                        | every file name and size                                                                          |
| `results.jsonl`                               | no                        | per-item ranks and matching paths                                                                 |
| the private key                               | **never**                 |                                                                                                   |

The dataset's name defaults to the corpus folder's name. Set it with `--name`. The code path is the
evaluated folder's path inside its repository, which can also be a private name.
Hashes can confirm a guess, so read [what a published attestation gives
away](docs/predicate.md#what-a-published-attestation-gives-away) first.

## How it works

```
manifest.py    Merkle manifest of the dataset (RFC 6962 tree)
evaluators/    lra.py runs `lra eval`, gets per-question ranks, and checks they add up to its totals
metrics.py     values, kinds and Wilson intervals from per-item scores
code.py        git commit, folder tree, and whether it was clean
statement.py   the in-toto statement and its shape
dsse.py keys.py   ed25519 signing
verify.py card.py bundle.py cli.py
```

[docs/predicate.md](docs/predicate.md) documents every field, and says which ones are only the signer's word.

`run` evaluates a fresh copy of the committed code, written byte for byte from git's stored objects.
Ignored files, hidden local edits, git filters, line-ending rules and replace refs can't take part.
It refuses to go on when:

- the code has uncommitted changes. `--allow-dirty` runs and records them instead, and `verify` then
  always fails the `code` check;
- the evaluated folder has a submodule, or a link to something outside it: the attested tree does not
  hold those files;
- the dataset or the code changes during the run;
- lra would leave out a file that it should search: one it can't read, one over 1 MB (20 MB for a PDF), a binary or
  UTF-16 file, or a PDF without text or without `pdftotext`;
- the folder for temporary files (`TMPDIR`) is inside the corpus, where lra would search it too.

`sign` refuses a bundle whose files contradict its statement. `keygen` refuses to write a key where git
could add it: in a repository that does not ignore it, or one that git can't read.

## Limits

- One evaluator so far. The predicate supports models and prompts, but no evaluator uses them yet, so
  those checks are only covered by tests on a toy evaluation.
- lra searches only some file types, and skips some folders. Such files in the corpus are hashed and
  counted, but never searched, and `run` does not say so.
- Names that hold invisible characters are refused, but lookalike letters from another
  alphabet are not noticed.
- Private keys are stored unencrypted, with mode 600. There is no revocation or expiry.
- `keygen` asks the repository around the key's folder whether git could add the key. It can't see a
  repository kept somewhere else that tracks that folder, such as a dotfiles repository whose work tree
  is your home folder. If you have one, keep the key out of what it tracks.
- The model is bound by a digest you supply. Nothing checks that the digest was the model that ran.
- Per-item results can change with the poppler or SQLite version. The statement records both.

## CI

`ci/run.sh` runs preflight, static (ruff, shellcheck), unit, example (verifies the committed
attestation) and e2e. The e2e stage runs, signs and verifies with a throwaway key, compares its
per-item results with the example's, then tampers with eight things and expects each to be refused.
`--fast` leaves e2e out. A stage that could not run everything is reported as `partial` or `skip`.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), the [code of conduct](CODE_OF_CONDUCT.md) and
[ROADMAP.md](ROADMAP.md).

## Licence

MIT. See [LICENSE](LICENSE).
