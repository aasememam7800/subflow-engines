# engine_link — the app side of the shared engine contract

The layer the Windows app calls to use the three engines (OCR, TTS, formats)
through the contract only. It loads an engine from a directory, asks what it can
do, chooses between engines and options by measured cost, runs one job, and
treats the result the engine returned as the only truth.

It does not reach into an engine's internals and it does not carry a product
name: the app injects that, and every sentence a person reads comes from
`engine_link/brand.py`.

**Trust model, stated plainly:** loading an engine imports its code into the
app's process. An engine is a trusted executable extension, and a hostile one
could do anything the app can. The layer contains the engine's *outputs* — the
result document, the files it claims, the numbers it reports — so a broken or
lying engine cannot make the app say a job succeeded. It does not sandbox the
engine's code, and no part of this package should be read as if it did. See
`CONTRACT.md`.

```
app
 └── engine_link                      ← this package
      ├── loader.py    one directory in, one engine handle out
      ├── contract.py  the manifest and capability documents, in one shape
      ├── capability.py (via model.py) cost states: current, expired, unknown
      ├── router.py    which engine, which options, and the reason
      ├── choices.py   every option offered, with its real cost
      ├── run.py       one run call; the result is the only truth
      ├── state.py     the app's state directory, one subdirectory per engine
      └── brand.py     the product name and every user-facing sentence
```

## The four calls the app makes

```python
from engine_link import Brand, EngineLink, Request

link = EngineLink(
    engine_dirs=[r"engines\ocr", r"engines\tts", r"engines\formats"],
    state_root=r"C:\Users\me\AppData\Local\App\engines",   # the app decides
    brand=Brand("YourApp"),                                # the app names it
)
link.discover()                       # 1. load every package, report failures

link.capability("tts")                # 2. what it can do now, and what it costs
link.choices("dub", {"languages": [{"tag": "ar"}]})   # every option, with cost

plan = link.route(Request(             # 3. choose, and keep the reason
    "dub", {"subtitles": path}, {"languages": [{"tag": "ar"}], "format": "mp3"}))
outcome = link.run(plan)              # 4. run once; the result is the truth

print(link.plan_sentence(plan))       # "YourApp chose the tts engine tts: …"
print(link.outcome_sentence(outcome)) # "Finished. 6 output(s), each one read back…"
```

`link.run` accepts `progress=` (one normalized event per engine event) and
`cancel=` (a `threading.Event` or any callable), and an optional `timeout=` in
seconds. A deadline of zero is refused by name, not read as "no deadline".

Two numbers matter when jobs queue: `outcome.duration_ms` is the run,
`outcome.lock_wait_ms` is how long it waited for the previous job to let go of
the engine state, and `outcome.elapsed_ms` is both plus the bookkeeping. The
deadline covers the run and not the queue, and a queued job emits one progress
event with stage `waiting` before it blocks.

## Two verdicts, and the app has to read both

`outcome.verified` is the layer's check of the files: status ok, every output
passed the layer's own checks, and the result document is this job's.

`outcome.conforming` is contract 1.2: one primary per `(kind, language)` slot,
`primary` a real boolean, and every file output's kind one of the six file kinds.
**It is false whenever there is a finding, false whenever the status is not ok,
and false when there was no result at all** — `outcome.conformance` is `None`
then and `outcome.conformance_assessed` says the rules were never judged.

A job can be verified and not conforming. Today all three engines are: their
files pass every check the layer can make and they mark no primary. That is
reported rather than enforced until they conform (`slot_rule="report"` is the
default and `"enforce"` fails the job; `CONTRACT.md` carries the count and the
death date). An app built from this document that reads only `verified` will show
a job as clean when its outputs break the rule, which is why the sentence the app
shows comes from `link.outcome_sentence(outcome)` and ends with the finding in
words.

## What it guarantees

- **No per-engine branch.** The loader resolves the entry the manifest names
  (including a dotted factory such as `Engine.load`), passes the state location
  in the parameter name the engine uses, and calls only the keyword arguments
  each callable accepts.
- **A cost is never presented as current when it is not.** The layer decides a
  cost's state from the envelope itself (expiry, sample count) *and* the
  engine's own verdict; the stricter wins. An unknown or expired cost is not
  compared, not estimated, and not shown as a number — the engine is still
  eligible and is routed on capability, and the record says so.
- **The layer's verdict, not the engine's.** `Output.verification` is `layer`,
  `engine_only`, `partial` or `failed`, and `RunOutcome.verified` is true only
  when the engine said ok, every output passed the layer's own checks, and the
  result document is present, inside the job's workspace and written by this job.
  A garbage file with a convincing dictionary around it comes out not verified.
  Media the layer cannot parse is marked `engine_only` and says so. The engine's
  own claim is kept beside it as `engine_verified`, never merged in. The file is
  judged through one descriptor: opened, `fstat`-ed, read, hashed, and the name
  re-checked against the same file afterwards, with `layer_digest` in the record
  so the app can confirm the file it opens later is the one the layer checked.
  `name_check` says which re-check ran: `identity` where the platform reports a
  file index, `digest` where it does not and the name was read again and hashed.
  A name that cannot be read again at all is its own code,
  `output_name_unreadable`, and not a replacement.
- **The contract's output rules are reported, not assumed.** `conforming`,
  `conformance` and `conformance_assessed` are the second verdict (above).
- **The layer holds the clock and the cancel flag.** The call runs in a child
  process: a deadline terminates and kills it, and a cancellation the engine
  ignores still comes back as `cancelled`.
- **A malformed result is a failure, not a traceback**, and the whole
  interpretation is guarded.
- **Every job gets a working directory of its own**, created fresh under the
  output base (or `<state>/jobs`). Two jobs never share one, even with the same
  job id.
- **State lives in one place, one job at a time.** `<state_root>/<engine id>/`,
  created by the layer, held under an OS file lock for the length of a run;
  nothing beside an engine's code and nothing in the user's home. Containment is
  checked on resolved, case-folded paths, so a junction or a symlink cannot
  smuggle one directory into another, and an engine that changed on disk after it
  was loaded is refused rather than run — by a fingerprint of the package's
  content, so a same-length edit with the timestamp restored is still a change.
  The two limits of that containment (a link inside the job that points inside is
  contained; a hard link is invisible to a path check) are written down in
  `CONTRACT.md`.
- **Nothing is hidden that can work.** `choices()` lists every voice, language,
  automatic detection, frame region, provider and output format the engine
  declares, each with the cost the engine states and the state of that
  measurement. A dimension an engine does not declare is absent; a dimension it
  declares is never filtered down to the measured ones.
- **The app owns every word.** `brand.py` is the only module with user-facing
  text. An engine's own `note` is kept in the record as evidence and never shown
  as the app's sentence.

## Layout of a record

`plan.as_dict()` and `outcome.as_dict()` are the two records the app can keep or
show. A plan carries the chosen engine, the reason, each decision with the
values it rejected, the cost row and its state, and the estimate when the
request states enough to compute one. An outcome carries the status, every
output with `size_bytes`, `readback`, `verified`, `verification`,
`layer_digest` and `name_check`, the lock mechanisms that held the state
(`lock_mechanism`), the metrics, the warnings, the errors with `code` and `detail`,
the nested result document with its digest, the workspace, the two verdicts
(`verified` and `conforming`, with `conformance_assessed` and the findings), and
the engine's own routing block.

## Running it

```
# the five jobs against the three real packages
python -m engine_link.runner \
    --engines ../ocr ../tts ../formats \
    --state /tmp/link-state --out /tmp/link-out --make-media --report REPORT.md

# every option each engine offers, with its cost
python -m engine_link.runner ... --live --show-choices

# the tests
python -m pytest -q
ENGINE_LINK_ENGINES=/path/ocr:/path/tts:/path/formats python -m pytest -q   # + integration
python tools/mutation_check.py        # proves the tests can fail
```

The runner needs `ffmpeg` for the video and conversion jobs and `PIL` to make
the sample media; without the three engine packages it still runs the layer's
own tests, and the integration tests skip instead of failing.

The engines are not shipped here. Drop them in `engines/ocr`, `engines/tts` and
`engines/formats`, or point `ENGINE_LINK_ENGINES` at them.

## What the engines owe the layer

`ENGINE-NOTES.md` lists what the three packages do differently from the
contract and what the layer had to absorb. It is a report, not a patch: nothing
in the engine packages was modified.

> **Built from a local checkout.** This archive was packed from a
> working copy with no origin remote, so the commit named in
> PROVENANCE.json exists only on the machine that built it. It is not
> fetchable, and it should not be treated as a release.
