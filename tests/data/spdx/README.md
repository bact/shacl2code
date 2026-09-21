# SPDX 3 model fixtures

Vendored, pinned snapshots of the SPDX 3 ontology, used by `tests/test_spdx.py`
to exercise code generation against a real, large model. They are committed
rather than downloaded at test time, so the tests are deterministic and
offline.

## Contents

| Directory  | Version                | File                                  | SHA-256                                                            |
|------------|------------------------|---------------------------------------|--------------------------------------------------------------------|
| `3.0.1/`   | SPDX 3.0.1             | `spdx-model.ttl`                      | `30ebb4af2d70a9809044ef46f44cc3dc5125226d70f818a50ed2e1d5f404c593` |
|            |                        | `spdx-json-serialize-annotations.ttl` | `c6a54b51230eb2bf3b31302546af201f303e0b7931c1db404d7f5b72b6f863e6` |
|            |                        | `spdx-context.jsonld`                 | `c72b0928f094c83e5c127784edb1ebca2af74a104fcacc007c332b23cbc788bd` |
| `3.1-dev/` | SPDX 3.1-dev build     | `spdx-model.ttl`                      | `19221054687ab80f5f8ef7e5ec8c86339e400e8c5442e662a0766ce8b6ae4335` |
|            |                        | `spdx-json-serialize-annotations.ttl` | `08d90974f96dfc9bf2c34ff75e111dcad0f2e95487bfe1e4a835ec3b58d5e931` |
|            |                        | `spdx-context.jsonld`                 | `8aba251304c7f17941d0e52abdc177b61b599a4e336990080dbd20609aadc726` |

Sources:

- 3.0.1, fetched 2026-08-28:
  - <https://spdx.org/rdf/3.0.1/spdx-model.ttl>
  - <https://spdx.org/rdf/3.0.1/spdx-json-serialize-annotations.ttl>
  - <https://spdx.org/rdf/3.0.1/spdx-context.jsonld>
- 3.1-dev, fetched 2026-12-19, built from
  [spdx/spdx-spec](https://github.com/spdx/spdx-spec) `develop` at
  `1d8c81d519f26132069b5dd55b6d8262e29512f8`. These URLs follow `develop`, so
  the SHA-256s above are authoritative for what is vendored:
  - <https://spdx.github.io/spdx-spec/v3.1-dev/rdf/spdx-model.ttl>
  - <https://spdx.github.io/spdx-spec/v3.1-dev/rdf/jsonld-annotations.ttl>
    (saved as `spdx-json-serialize-annotations.ttl`)
  - <https://spdx.github.io/spdx-spec/v3.1-dev/rdf/spdx-context.jsonld>

3.0.1 term IRIs start with `https://spdx.org/rdf/3.0.1/terms/`; 3.1-dev term
IRIs start with `https://spdx.org/rdf/3/terms/`.

The 3.1-dev build may differ from other files called "3.1" elsewhere (e.g. the
`spdx-python-model` project bundles a different one).

Check a file with `shasum -a 256 -c`, e.g. from this directory:

```shell
echo "30ebb4af2d70a9809044ef46f44cc3dc5125226d70f818a50ed2e1d5f404c593  3.0.1/spdx-model.ttl" | shasum -a 256 -c
```

## Distribution

These files are test data kept in the git repository only; nothing under
`tests/data/spdx/` is included in the sdist or wheel (see
`[tool.hatch.build.targets.sdist]` in `pyproject.toml`).

## License

The SPDX model is developed in the
[spdx/spdx-3-model](https://github.com/spdx/spdx-3-model) project and
published by the SPDX Working Group under the
[Community Specification License 1.0](https://github.com/spdx/spdx-3-model/blob/develop/License.md).
