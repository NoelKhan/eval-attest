# Roadmap

## v1 (done)

Merkle manifest, eval-result predicate, ed25519 signing in DSSE envelopes, `keygen`, `run`, `sign`,
`card` and `verify`, a wrapper around local-repo-assistant's BM25 eval, and a committed example.

## v2: private data

- tape-qc on real self-tapes: publish the signed card, and keep the tapes private.
- footage-finder on hand-labelled queries over real footage, with the model digest from Ollama.
- A generic `run` for any command that writes per-item results in the documented format.

## Later

- Keyless signing with sigstore, which also gives a trusted timestamp and a public log.
- Commit to a dataset and a config before the run, so that picking the best of several runs shows.
- Say what the evaluator read, so files in the dataset that it ignored are listed.
- Merkle inclusion proofs: reveal one item and prove it was in the attested dataset.
- Salted hashes for small results files that could be guessed.
- `lra eval --json` with per-question ranks upstream, so the wrapper needs no code inside lra's package.
