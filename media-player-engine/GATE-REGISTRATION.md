# Gate registration — Media Player Engine (prepared, not executed)

Signing and conformance-gate registration happen only with the
owner's explicit approval. Prepared steps, mirroring Line Quality
Engine: — سراج

1. Sign: land `packages/media-player-engine.tar.gz` (the measured
   candidate bytes from `dist/candidate-record.json`) together with
   its `packages/EXPECTED.json` entry (`engines.media-player-engine`,
   cut r1, build/sha256/status signed) and its `packages/README.md`
   row, in one commit.
2. Register kind `media-player` in `.github/workflows/windows.yml`:
   add `media-player-engine` to the **conformance** job's extraction
   list (not the pinned 1.4.9 job — that list mistake cost a red
   gate on Line Quality Engine) and add
   `--engine .cold/media-player-engine:media-player` to the gate
   command.
3. Add the `media-player-engine` CI job from
   `ci/windows-job.yml` (native build + ctest + Python tests on
   Windows) and wire it into the report job's needs and the
   expected-steps manifest.

Workflow edits need workflow permission; the integration token gets
403 on `.github/workflows/*`, so step 2/3 are pushed with the
owner's permissions or by the merge owner. No gate verdict is
claimed until the gate actually judges the signed bytes.
