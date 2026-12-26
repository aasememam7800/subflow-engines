# What this build exercised — gate 1.3.5, contract 1.3

**The three real engine packages were not available to this build**, so nothing here
is a claim about them. What was exercised is the gate against the fixtures it ships.

`selftest.txt` is the verbatim self-test output; `selftest.json` carries every case's
report, the failing checks and the field each finding named. `report.md` and
`report.txt` are a run against the reference fixture.

## The findings from the independent review, and how each was closed

| # | finding | closed by | proved by |
|---|---|---|---|
| 1 | the below-implemented rule was dead: `runner.py` built the check context with `below_implemented=False`, so `contract.below()` was called only from tests | c02 now compares each engine's version with the resolved implemented version, per engine, with no flag to switch it off | self-test case `below-the-implemented-contract-fails-c02`: an engine on 1.0 judged against a set of 1.0 and 1.3 is refused, and the finding names `contract_version` and says "not one below it" |
| 2 | false green: `importlib.import_module("link")` accepted a look-alike module and the report claimed the layer had answered | the module must carry `supported_contract_versions`, `implemented_contract_version` and `below_implemented_contract()`; anything else is no layer at all and the report says which | `a-module-called-link-is-not-the-layer`: a decoy `link.py` on `sys.path` gives a gate error, not a pass |
| 3 | a runtime ahead of the gate was not a gate error: nothing compared the resolved set with what the gate implements | `contract.behind_the_gate()` refuses to judge when the layer reads or implements a version newer than this gate implements | `a-runtime-ahead-of-the-gate-is-a-gate-error`: a layer declaring 1.4/1.5 gives a gate error naming both |
| 4 | the markdown renderer never named the contract source or a gate error | `report.markdown()` carries the "Contract set … — source: …" line and a `**GATE ERROR:**` line | asserted inside the self-test, which renders every case's report through `_from_dict` |
| 5 | `run_gate` with no engines and no layer returned verdict "pass" | a run that judged nothing and recorded nothing absent is a gate error, and the verdict counts gate errors | `no-engine-no-layer-is-not-a-pass` |
| 6 | an unparseable `--contract-versions` fell through to the layer silently | refused by name, before the layer is asked | `unreadable-contract-versions-is-refused` |
| 7 | the run result's `contract_version` was never compared with the manifest's | c02 compares them as two integers and names `run.contract_version` | the reference fixture passes it; a variant that disagrees is the c02 case above |
| 8 | a flag run invented `implemented` as `max(supported)` | the last element of `--contract-versions` is the implemented version, stated in `--help` and RULES R2 | `--help` text and the RULES prose below |
| 9 | the old fallback inside c02 and the `spec.SUPPORTED_CONTRACT_VERSIONS` comment describing it | both removed; `spec` now says the tuple is what the gate implements and never what it judges against | the selftest and unit tests pass with no set resolved from `spec` |
| 10 | the self-test and packaging bypassed the layer path, so none of the above could be caught | the self-test now has five set-and-layer cases that go through `run_gate` with a decoy and an ahead layer on `sys.path` | the five lines under "the contract set and the layer" in `selftest.txt` |
| 11 | two doc contradictions (`conformance run --help`, RULES c02 prose) | both rewritten: no fallback set, the below-implemented rule stated, the run result's version included | RULES.md R2 and the c02 prose |
| 12 | Windows: `c16-output-directory` also failed c09 | the variant reports the directory as `verified: false` with no readback, so only c16 can refuse it; c09's zero-byte rule was firing because a directory's size is 0 on Windows and a block multiple on Linux | the variant is green as a single failure in the self-test on Linux; the Windows row needs the runner to confirm |

## What was not verified here

- The three real engine packages are not on this machine. The gate has been run
  against its own fixtures only.
- Windows: no Windows machine was available to this build. The c16 fix above is
  reasoned from the reported finding and the two `os.path.getsize` behaviours, not
  observed on Windows.
- `os.path.normcase` is a no-op on POSIX, so the case-fold branch of the containment
  check is exercised only by the case-spelled-inside case the reviewer ran on Windows.
