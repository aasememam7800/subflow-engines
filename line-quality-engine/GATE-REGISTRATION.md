# Conformance gate registration — prepared, not yet landed

Line Quality Engine now carries the contract door the gate probes
(`line_quality_engine.contract`: `manifest()` / `capabilities(live=False)` /
`run(job, progress, cancel)`, contract 1.5, kind `line-quality`), and
the shipped archive carries no `tests/` or `tools/`. The gate in CI
still judges only the three signed packages, because registering a
fourth subject needs two things this branch must not do on its own:

1. **Signing (Aasem's approval):** place the candidate archive at
   `packages/line-quality-engine.tar.gz` and record it in
   `packages/EXPECTED.json` under `engines.line-quality-engine`
   (file, cut, build, sha256, status) in the same commit. Until then
   the candidate stays unsigned in `dist/candidate-record.json`.
2. **Workflow edit (workflows permission):** in
   `.github/workflows/windows.yml`, conformance job:
   - extraction list `@('formats-engine', 'tts-engine', 'ocr-engine')`
     becomes `@('formats-engine', 'tts-engine', 'ocr-engine',
     'line-quality-engine')`;
   - gate run gains
     `--engine .cold/line-quality-engine:line-quality`.

No gate verdict on Line Quality Engine is claimed until that CI run exists
on the signed bytes.

— سراج

## Local gate run 2027-01-02 (before signing)

Gate 1.5.1 run locally on the extracted unsigned candidate first
failed 9 checks (c04, c06, c08, c12, c18, c19, c20, c21, c22, c23
across rounds); the contract was fixed, not the gate: identifier
name, token units, split not_applicable per document, languages
cost measured, state file declared absolute and written, sample_ref
records with recorded_at/evidence/how_to_reproduce, live always
False with no generated_at, shipped_paths sorted without
manifest.json, build digest by the gate tree_build algorithm,
refresh_after 90 days, gate job options.languages accepted,
metrics enveloped, progress stage/fraction/detail, readback
"<bytes> bytes sha256:<digest>".
Final local verdict on build 0.1.0+7914cc01e0c8: PASS, 23 pass,
0 fail, 1 not applicable. CI gate registration still needs the
workflow edit above; no CI gate verdict is claimed yet.

— سراج
