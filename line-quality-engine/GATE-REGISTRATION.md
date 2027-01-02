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
