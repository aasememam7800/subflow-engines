# What this build exercised — gate 1.3.6, contract 1.3

**The three real engine packages are not available to this build**, so nothing here
is a claim about them. What was exercised is the gate against the fixtures it ships,
and a stand-in layer package shaped like `engine_link` (relative imports) built by the
self-test.

`selftest.txt` is the verbatim self-test output; `selftest.json` carries every case's
report, the failing checks and the field each finding named.

## The independent review of 1.3.5, and how each item was closed

| # | finding | closed by | mutation that turns it red |
|---|---|---|---|
| 1 | the run-version comparison was dead code: it read `evidence["calls"]["run"]["value"]` while the result lives at `evidence["run"]["result"]` | the path is fixed and the finding names `run.contract_version`; a fixture (`c02c-run-result-version`) declares 1.2 in its result against a 1.3 manifest | `if False and engine in run_versions` turns `a-run-result-version-differing-from-the-manifest-fails-c02` red |
| 2 | the implemented version was inferred from ordering: `--contract-versions 1.3,1.2` switched the below rule off | more than one version without `--implemented-version` is a gate error, an implemented version outside the set is a gate error, and a stated version is what is used | restoring `pairs[-1]` turns `two-versions-with-no-implemented-version-is-refused` red |
| 3 | the report did not say what the run was judged against | every report carries the set, the implemented version and the source, in text and markdown | the line is asserted on every rendered report in the self-test |
| 4 | the mirror rule was missing: a runtime behind the gate was silent | `behind_the_gate()` now refuses both directions with their own reason | `if False and implemented < newest` turns `a-runtime-behind-the-gate-is-a-gate-error` red |
| 5 | the decoy guard tested the interface, not identity, and the changelog described a different program | the changelog now says what the code does: any module the run names that carries the two declarations is the layer | the sentence and the guard are the same claim; `a-named-module-that-is-not-the-layer-is-refused` covers a module without them |
| 6 | the layer path could not run in our repo at all | `--layer` / `--layer-root`, imported as a package, plus `CONFORMANCE_LAYER` for callers that cannot pass flags | `a-package-layer-with-relative-imports-is-consulted` fails if the import is not package-aware |
| 7 | the design split did not hold: `below_implemented_contract()` was an identity token | the function is dropped from the interface; the layer declares the set and the implemented version, the gate compares | `a-named-module-that-is-not-the-layer-is-refused` and the two layer cases |

## What was not verified here

- **engine-link 1.3.10 as shipped**: unpacked fresh to `/tmp/layer-unpack/engine-link`
  (sha256 7de76ce5d12df78e36b8793f0de9406fcfb72e4c698c94e1434be10767dcc679) and named
  with `--layer engine_link.link --layer-root /tmp/layer-unpack/engine-link`. The
  gate refuses it, by name and for the right reason: the package publishes
  `supported_contract_versions` and `implemented_contract_version` as uppercase
  constants in `engine_link/contract.py` and as properties on `EngineLink`, not as
  module attributes of `link`, so the refusal reads "missing
  supported_contract_versions, implemented_contract_version; the module does carry
  contract, EngineLink". The layer side is adding the two module attributes; until it
  does, the layer path is unproven and the run is told by flag or environment.

- Windows: no Windows machine was available. The c16-output-directory variant now
  reports `verified: false`, so c09's zero-byte rule cannot fire there.
- `os.path.normcase` is a no-op on POSIX, so the case-fold branch of containment is
  exercised only on Windows.
