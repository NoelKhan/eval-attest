# Contributing to eval-attest

Issues and pull requests are welcome. This project is developed inside a larger monorepo
(Self-made), and accepted pull requests are applied there and synced out, so your commit may
land with a different hash.

## Setup and checks

```bash
ci/run.sh --fast      # makes .venv, then ruff, shellcheck, pytest, and verifies the committed example
ci/run.sh             # + the whole CLI end to end (needs local-repo-assistant and pdftotext)
```

Checks that need [local-repo-assistant](https://github.com/NoelKhan/local-repo-assistant) look for it in
`$EVAL_ATTEST_LRA_DIR` or next to this folder, and skip without it.

A new statement field needs a tampering test in `tests/test_verify.py` and a row in
[docs/predicate.md](docs/predicate.md). A test fails if it has neither a check nor an entry in
`SELF_ASSERTED`. Never commit a private key. The tests make throwaway ones.
