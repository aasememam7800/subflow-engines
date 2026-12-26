# The shared conformance gate

Three engines (TTS, OCR, formats) sit behind one interface in the app. This
package is the gate they must pass before any of them is merged: it takes engine
packages as input, asserts the settled contract against each one, and prints a
report a person can read and a machine can gate on.

It does not fix engines, install their dependencies, or touch their repositories.
It reads them, runs one real job on each, and reports.

## Run it

```bash
python -m conformance run \
  --engine /path/to/tts_engine:tts \
  --engine /path/to/formats-engine:formats-engine \
  --absent "ocr=design only: no code exists yet" \
  --layer engine_link.link --layer-root /path/to/engine-link \
  --json-out report.json --md-out report.md
```

- `--layer MODULE_OR_PATH` — the integration layer the run asks for the contract set,
  as a dotted module or the path of its package directory. It is imported as a
  package, so a layer whose modules use relative imports (`engine_link.link`) works.
  `--layer-root DIR` puts `DIR` on `sys.path` first. `CONFORMANCE_LAYER`,
  `CONFORMANCE_LAYER_ROOT`, `CONFORMANCE_IMPLEMENTED_VERSION` and
  `CONFORMANCE_CONTRACT_VERSIONS` set the same values for a caller that cannot pass
  flags, including one that calls `run_gate` directly (a test harness, say); they are
  guarded exactly like the flags. Without `--layer` (or
  `--contract-versions`) the run is a gate error: the gate has no set of its own.

- `--engine PATH[:ID]` — an engine package directory (the directory that holds the
  importable package), repeatable. The id defaults to the directory name.
- `--absent ID=REASON` — an engine that does not exist yet. It is recorded as
  **absent with its reason**, never as a pass. A gate that silently passes a
  missing engine is the same defect as a `not_applicable` field with no reason.
- `--job ID=FILE` — a JSON file `{operation, options}` to use instead of the job
  derived from the manifest, for an engine whose default path needs a service the
  gate should not reach (the TTS engine's default provider is a network service).
- `--allow-network` — let the engine reach the network during the run and the
  live capability call. `capabilities(live=False)` is always tested with the
  network blocked.
- `--router-mode naive` — the fault injection for check 11 (see RULES.md).
- `--allow-basis policy` — admit a basis value the settled contract does not
  name (see check 3 in RULES.md). Without it, a third basis is reported.

Exit code: `0` when every check on every engine passes, `1` when any check
fails, `2` when the gate itself errors. Absent and skipped checks never count as
passes but do not fail the run on their own; the report prints them.

## Prove the gate works

```bash
python -m conformance selftest
```

It runs the gate against a conformant reference engine and against one
deliberately broken variant per check, and requires each variant to fail its own
check and nothing else. Two of the variants are fault injections into the gate
itself rather than into an engine — `--router-mode naive` for check 11 and
`--input-shape mapping` for check 14 — because those two checks judge the gate's
own dispatcher and its own harness. That is the evidence that no check passes vacuously: a
check that has never been seen to fail does not count.

## What the report says

Every finding names the engine, the field, the path in the document, what was
expected and what was found:

```
tts field=costs[0].cost.range at=capabilities.costs[0].cost.range:
    expected range {low, high} over the same sample set; found {}
```

The JSON report is the same information for a machine: `summary.verdict` is
`pass` or `fail`, and every check carries `status`, `findings[]` and `notes[]`.

## Layout

| file | what it holds |
| --- | --- |
| `conformance/spec.py` | the contract as data: required fields, envelope rules, the registered schema list |
| `conformance/probe.py` | gathers evidence from one engine, in its own process |
| `conformance/probe_home.py` | what the engine does when nobody says where state lives |
| `conformance/loader.py` | finds the package, resolves the declared factory, adapts call signatures (recording every adaptation) |
| `conformance/checks.py` | the seventeen checks |
| `conformance/provenance.py` | resolves `sample_ref` to a record or a state row |
| `conformance/router.py` | the dispatcher check 11 tests |
| `conformance/fixtures/` | the reference engine, the mutation table, the routing pair |
| `conformance/selftest.py` | builds the broken variants and proves each check fails |

## Running it in CI

```bash
python -m conformance run --engine "$TTS_DIR:tts" --engine "$FORMATS_DIR:formats-engine" \
    --absent "ocr=design only" --layer engine_link.link --layer-root "$REPO" \
    --json-out conformance.json
test $? -eq 0 || exit 1
```

The gate needs the engine's own dependencies installed in the interpreter it
runs under (TTS: `edge-tts`, `numpy`; formats: `ffmpeg`/`ffprobe` on PATH). A
missing dependency is reported as the engine failing to load, with the import
error, rather than as a contract failure.
