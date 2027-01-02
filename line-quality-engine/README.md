# Line Quality Engine — line-quality engine

Deterministic, local subtitle-line quality checks for every program
language (20): line length in display columns, reading speed, timing and
gaps, repetition, confidence (low / unmeasured / flat), incomplete or
inconsistent translation, script mismatch, protected tokens, and text
hygiene. It only *proposes* fixes — every suggestion requires explicit
review approval before anything is applied; nothing is auto-fixed, no
network, no model, standard library only.

Limits are announced and measured (2027-01-02) on real published subtitles
(Blender corpus, 102 files / 4,927 cues, all 20 languages; calibration on
104 files / 5,508 cues). Evidence: `line-quality-languages-2027-01-02.json`,
`calibration-2027-01-02.json`. fa/bn rows in that corpus are partly
untranslated Latin, so their percentiles are contaminated — recorded in
the measurement file, not hidden.

`line_quality_engine/line_quality_ui.py` is a Qt-independent panel layer (Arabic
first, severity badges, before/after suggestion cards, stale-report guard,
stable automation `objectName`s) ready to bind into a host UI. This
engine is not merged into any host application. It ships an UNSIGNED candidate package:
`manifest.json` (contract 1.5, generated from the code by `tools/pack.py`,
20 language rows with evidence, error codes checked against the source) and
a byte-deterministic `dist/line-quality-engine.tar.gz` whose record is
`dist/candidate-record.json`. Signing only with Aasem's approval; a tampered
manifest (any field differing from the manifest generated from the code),
a symlink or unlisted file in the shipped tree, and a forbidden AI file
are refused by name before packing. Cost measured in `cost-measurement.json`
(median of 5 runs, 1,000 cues: ar 204.5ms, en 310.1ms, zh 157.7ms,
ja 173.7ms check; apply measured separately on 1,000 long cues needing rewrap, including the shipped path's re-analysis of the output: ar 2648.8ms, en 2593.0ms, zh 2690.2ms, ja 2826.5ms, same machine). 142 tests on the tree; the shipped archive carries no tests/ or
tools/ (the gate judges a package, not a dev tree) and its contract
door `line_quality_engine.contract` (`manifest()` / `capabilities(live=False)`
/ `run(job, progress, cancel)`) is verified on the extracted bytes.

Run tests: `python -m pytest tests -q` from this directory.

— سراج

## CLI (SRT / WebVTT)

`python -m line_quality_engine check file.srt --lang ar [--source en.srt] [--json]`
(exit 0 no errors, 1 errors, 2 named refusal);
`python -m line_quality_engine apply file.srt --approve ID... --out new.srt`
(explicit approval only, input never overwritten);
`python -m line_quality_engine languages` (all 20).
Strict parsing: bad encoding, malformed timing, empty file, missing
WEBVTT header, a missing blank separator between cues
(`missing_cue_separator`), and source/target cue-count mismatch refuse
by name.
Measured on the real corpus: 102 files / 4,927 cues, zero cue-count
mismatch vs the calibration parser, zero SRT/VTT roundtrip failures
(`line-quality-io-2027-01-02.json`). 141 tests, including adversarial
contract/IO/panel cases: unknown operation, malformed job shapes, apply
overwriting input/source/existing output, a stale approval id on
changed text, a review-only approval on CLI/contract, corrupt
config/options/cue shapes, and unknown option keys all refuse by name;
suggestion ids bind the exact cue content and proposal, re-verified
at apply time on every surface. Final adversarial round: a symlink at a
contract output path cannot redirect the write outside `outputs_dir`,
`languages` never silently ignores inputs/options, a missing operation
is not silently a check, OS errors carry the named `output_unwritable`
code, cost expiry is computed from the declared date, and huge finite
timings crash neither panel nor writer. Declared limit: WebVTT cue identifiers and cue
settings (align/position) are read past and not preserved on write;
timing and text are preserved.

— سراج

Review round (Mohamed, PR #27): an apply run's structured report now
describes the output state (re-analysed, like the CLI remainder), cancel
is polled during the run (every 64 cues and between phases) with the
declared bound derived from the measured apply cost, and the shipped
manifest/docs no longer name the host application.

— سراج
