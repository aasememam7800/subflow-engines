# Contract-to-code diff, pass 1

One row per sentence in the shipped documents that makes a checkable claim about
what the code does, with the line that implements it and a verdict. AGREE means
the code does what the sentence says. DISAGREE means it does not, and the sentence
has to change. SUPERSEDED means the sentence was true of an earlier corpus or
build and the number or behaviour has since moved.

The contract text this is diffed against is the settled contract of 2026-12-26,
the gate's RULES.md for the checks it enforces mechanically, and DESIGN.md for the
engine's own claims. The gate's seventeen checks are not repeated here: the gate
asserts them on every run, and a row that said "agree" because the gate passed
would be a row nobody had read.

## DESIGN.md

| # | Sentence | Where | Code | Verdict |
| --- | --- | --- | --- | --- |
| 1 | Images: "any size; large images are scaled down for speed" | §4 | `imageops.load_image` refuses over `MAX_IMAGE_PIXELS` with `image_too_large` | FIXED: DESIGN now states the cap and the refusal |
| 2 | PDF "pages rendered to images at a chosen DPI (default 200)" | §4 | `pdf.render_pages(dpi=200)` | AGREE |
| 3 | Video "frames sampled at `fps`; audio ignored" | §4 | `const.FRAMES_PER_SECOND = 2.0`, `video.sample_frames` | AGREE |
| 4 | Outputs include "`cues`: timed segments for video, written out as `.srt` or `.vtt`" | §5 | `to_srt`/`to_vtt` exist only in `cli.py`; the contract's outputs are text/txt and structured/json | FIXED: DESIGN now says the CLI writes them and the contract does not |
| 5 | Arabic "measured 0.4% character error (§8)" | §6 | page matrix 10.5% worst normalised; line corpus 3.45-4.88% (reports/bench_arabic.json, small condition: mean 0.0345, max 0.0488) | SUPERSEDED, and the sentence names no corpus |
| 6 | §8 table: Arabic 0.008 / Korean 0.042 / Chinese 0.031 mean CER | §8 | reproducible from `reports/bench_lang_*.json`, which ship | number AGREE, rule DISAGREE: the table names no artefact |
| 7 | "one language per call, chosen by the caller" | §6.2 | `OcrConfig.lang` is a single set; "auto" resolves to one set per page | AGREE |
| 8 | Warnings cover "empty page, no text in any frame, confidence below the floor" | §5 | `no_text_found`, `no_text_in_frames`, `low_confidence_reading`, `lines_below_confidence` | AGREE |
| 9 | "Chinese: deliberately out of scope (the user excluded it)" | §10 | `const.LANGUAGES` ships `zh-Hans`, 0.025 on pages | FIXED: DESIGN now says Simplified Chinese ships |
| 10 | "One measured defect to settle in the build: cue merging ... can collapse into one cue" | §10 | merge rule in `pipeline`; the 3-cue clip reads 3 cues on the shipped band default | SUPERSEDED: settled, and the sentence still reads as open |
| 11 | "PDF pages, subtitles on real video ... expected to work but not measured here" | §10 | `reports/bench_pdf.json`, `reports/bench_video*.json` | SUPERSEDED |
| 12 | `contract_version` is "the string `"1.0"` ... compared as two integers" | §14 | `const.CONTRACT_VERSION = "1.2"`, compared as a string by the gate | FIXED: DESIGN now says "1.2", compared as a string by the gate |
| 13 | "Status: design only, for review. No build, no packaging, no integration." | line 3 | the package builds, ships and passes the gate | FIXED: DESIGN status line now says built |
| 14 | "the models are a fixed cost and a read writes only its own outputs" | §13 / `disk_mb_per_minute` | outputs go to `outputs_dir` or `state.dir/outputs`; temp work under `state.dir` | AGREE |

## Contract 1.2, the settled rulings

| # | Sentence | Code | Verdict |
| --- | --- | --- | --- |
| 15 | `contract_version` is `"1.2"` | `const.CONTRACT_VERSION` | AGREE |
| 16 | `inputs` is a list of `{kind, path}`; a mapping is refused by name | `engine.run` `bad_job`; gate c14 | AGREE |
| 17 | `state.files` is a mapping | `state.files()` returns jobs/costs/settings | AGREE |
| 18 | `manifest.json` ships beside the package | `make_dist.py`; gate c05 | AGREE |
| 19 | `live` means probed now, not remembered | `docs.capabilities(live=True)` probes binary, models, pdfium, ffmpeg | AGREE |
| 20 | No engine carries a user-facing sentence | outputs carry codes and records, no prose | AGREE |
| 21 | Every number is an envelope with basis measured/derived/policy | `envelope.py`; gate c03 | AGREE |
| 22 | A sample string names an artefact that exists | `measurements.sample_ref`; gate c12 resolves all of them | AGREE |
| 23 | One file per (kind, language) slot, exactly one `primary` | `engine.run` outputs; gate c16 | AGREE |
| 24 | A file kind is one of text, structured, audio, video, subtitles, image; `report` is not a file kind | `docs.manifest().produces`; gate c17 | AGREE |
| 25 | A run writes nothing beside the package | `outputs_dir` defaults inside the state store; `test_a_run_writes_nothing_beside_the_package`; gate c08 | AGREE |

## Not yet diffed

- DESIGN.md sections 1-3, 7, 9, 11, 12: architecture, pipeline stages, installer,
  model sizes. They claim behaviour and sizes that need reading against
  `pipeline.py`, `pdf.py`, `video.py` and the tessdata directory.
- RULES.md sentences the gate enforces mechanically: asserted on every run, and
  re-reading them here would add a second opinion rather than a check.
- DESIGN.md §13-14 on how the app renders the engine's records: the engine cannot
  verify what the app does with them.

## What this pass found

Nine rows disagree or are superseded. Five are documentation defects (1, 4, 9, 12,
13): the document says something about the code that is not true, in ways that
would mislead a reviewer rather than a user. Four are stale numbers or settled
questions (5, 6, 10, 11). None of them changes what the engine does. That is the
same shape the external review found in the TTS engine: the code was right and the
documents were describing an earlier version of it.
