# Evaluation result: greenhouse (local-repo-assistant)

| metric | value | basis | 95% Wilson interval |
| --- | --- | --- | --- |
| hit@1 | 0.893 | 25/28 | 0.728 to 0.963 |
| hit@3 | 1.000 | 28/28 | 0.879 to 1.000 |
| hit@5 | 1.000 | 28/28 | 0.879 to 1.000 |
| mrr | 0.946 | mean of 28 | not a proportion |

| bound to | value |
| --- | --- |
| evaluator | local-repo-assistant eval 0.1.0 |
| dataset Merkle root | `12df8db9dd0f64c5d55fd8c70e3c3ea475c663b7c5aa30e3f70886e91ec0368b` |
| dataset size | 16 files, 17498 bytes |
| model | none (no model was used) |
| prompt SHA-256 | none |
| config SHA-256 | `3fa7add55baefb7fa42cdaae5d04d33d440e5909fca049f90a34d1e8663b6d94` |
| code commit | `ab4cd224d67253165b8682616867a93826be74bf` |
| code tree | `fb7977d73b6a3ba4d2a063922e9ec3355d9548ad` |
| per-item results SHA-256 | `f73033af00e368904f478beb3440876714936f0df727a45fcf554cdfdadcb101` |
| finished | 2026-12-22T17:16:13Z |
| signing key | `46b7f4cce9510eb76c0d8164a3d46b484accf63e86824fb14a28821862ed0590` |

## What this does not prove

The signature shows that the key holder stated these values, and that nobody changed them since.
It does not prove:

- that the labels are honest or correct;
- that the dataset is representative of anything beyond itself;
- that this was the only run, or that the best one was not picked;
- that the evaluation really ran as stated, unless you repeat it on the same data.

The intervals cover sampling error only, and assume the items are independent.
