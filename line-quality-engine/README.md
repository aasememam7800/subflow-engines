# ميزان السطور — line-quality engine

Deterministic, local subtitle-line quality checks for every Sardoon program
language (20): line length in display columns, reading speed, timing and
gaps, repetition, confidence (low / unmeasured / flat), incomplete or
inconsistent translation, script mismatch, protected tokens, and text
hygiene. It only *proposes* fixes — every suggestion requires explicit
review approval before anything is applied; nothing is auto-fixed, no
network, no model, standard library only.

Limits are announced and measured (2027-01-02) on real published subtitles
(Blender corpus, 102 files / 4,927 cues, all 20 languages; calibration on
104 files / 5,508 cues). Evidence: `mizan-languages-2027-01-02.json`,
`calibration-2027-01-02.json`. fa/bn rows in that corpus are partly
untranslated Latin, so their percentiles are contaminated — recorded in
the measurement file, not hidden.

`mizan_lines/line_quality_ui.py` is a Qt-independent panel layer (Arabic
first, severity badges, before/after suggestion cards, stale-report guard,
stable automation `objectName`s) ready to bind into the Sardoon UI. This
engine is not merged into Sardoon and ships no package yet.

Run tests: `python -m pytest tests -q` from this directory.

— سراج
