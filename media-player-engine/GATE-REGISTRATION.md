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
   `ci/windows-job.yml` (Python tests on Windows; nothing to
   build — Python talks to libmpv directly, no wrapper layer)
   and wire it into the report job's needs and the
   expected-steps manifest: add "Put a pinned FFmpeg on PATH"
   after "Install pytest" and remove the old "Build native core
   and run native tests" step. The pinned FFmpeg step only
   provisions ffprobe for the test environment, which passes it
   explicitly; the engine itself never looks FFmpeg up on PATH
   and carries no FFmpeg copy of its own — probing uses the host
   program's FFmpeg by explicit path, playback uses libmpv with
   its own internal libraries.

Workflow edits need workflow permission; the integration token gets
403 on `.github/workflows/*`, so step 2/3 are pushed with the
owner's permissions or by the merge owner. Contract surface reworked 2027-01-02 after Mohamed review
(entry/costs/state/refresh_after/result document); gate verdict
on the candidate bytes is recorded in the PR comment. No gate
verdict is claimed for signed bytes until the gate judges them.
