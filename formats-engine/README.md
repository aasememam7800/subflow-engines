# Formats engine

A standalone piece that answers three questions about media formats with
measurements taken from the FFmpeg build it is pointed at, not from a table
someone typed:

1. **Can this build read this file?** `probe` runs ffprobe on the actual file,
   confirms the audio codec has a decoder, and checks the packet tail with one
   bounded seek for a large shortfall. It does not decode the whole file unless
   `deep=True` is requested.
2. **Can this build write this format?** `audit` writes a real file in every
   container the build offers, then reads it back and decodes it. A format
   counts as supported only after that round trip.
3. **What command converts this file to that format?** `plan` returns the
   exact argv, or refuses with the reason the build cannot do it.

It does not import, modify, or require any application. Nothing here touches
the app's tree and nothing here is part of a build.

## Requirements

- Python 3.10 or newer, standard library only.
- `ffmpeg` and `ffprobe` on `PATH`, or passed with `--ffmpeg` / `--ffprobe`
  (or `FORMATS_FFMPEG` / `FORMATS_FFPROBE`).

## The call the application uses

```python
from formats_engine.api import Engine

engine = Engine.load(state_dir="C:/app/state")           # once; the app owns
                                                        # the state directory
answer = engine.decide("C:/videos/talk.mkv", "C:/out/talk.flac")
if answer["ok"]:
    run(answer["command"])                              # exact argv
else:
    show(answer["refusal"], answer["detail"])           # why not
```

`decide` is the only entry point a program needs; its shape and reason codes
are frozen in `docs/API.md`. Everything else in this package is internal.
`Engine.load` needs the app's `state_dir`: the measured tables live there,
seeded from the shipped ones on first run, and the engine creates nothing
beside its own code. A shipped table measured on another FFmpeg build is
foreign row by row - each pair it declares is published with
`cost_state: "not_measured_here"` and no cost, and the first conversion of a
format measures that row on this build (see `docs/CONTRACT.md`).

## Use

```bash
# 1. Measure the build and write the capability table (~3 s)
python3 -m formats_engine.cli catalog

# 2. Ask about one file
python3 -m formats_engine.cli probe movie.mkv

# 3. Ask for a conversion plan (refuses when the build cannot do it)
python3 -m formats_engine.cli plan movie.mkv --to out.flac --probe

# 4. Prove every container by writing and reading it back (~20 s)
for i in 0 1 2 3 4 5 6 7; do
  python3 -m formats_engine.cli audit --shard $i/8 --out data/audit-part-$i.json
done
python3 -m formats_engine.cli merge-audit data/audit-part-*.json --out data/audit.json

# 5. Compose the report
python3 -m formats_engine.cli report

# Tests
python3 -m unittest discover -s tests -v
```

`python3 -m formats_engine.cli --help` lists the options.

## What the numbers mean

| Word | Meaning |
| --- | --- |
| declared | The build's own `-formats` / `-h muxer=NAME` listing. |
| verified | The engine wrote a real file with that container, ffprobe read it, and it decoded. |
| written not readable | The muxer produced a file that this build then could not read back. |
| failed | The build refused, or wrote nothing, with the parameters tried. |
| excluded | Not attempted on purpose: network endpoints, pipes, checksum sinks, segmenters. The reason is recorded. |

A failure is not proof that a container is unusable in another build, and it
is not proof that no parameters would work. It is what this build did when
asked.

## Outputs

- `data/capability.json` — the measured table: every format, its extensions,
  its declared default codecs, and the codec lists. Regenerate it on the
  machine that will run the engine; a Windows FFmpeg build produces its own.
- `data/audit.json` — one row per container per intent with the encoder that
  ran (not the codec name the muxer declared), the output size, and the
  tool's own reason when it failed.
- `reports/capability-report.md` — the human report.
- `reports/audit.csv` — the same rows for a spreadsheet.

## Layout

```
formats_engine/
  api.py        the single entry point a program calls (Engine.load/decide/run)
  ffmpeg.py     locate and call ffmpeg/ffprobe
  inventory.py  parse -formats, -decoders, -encoders, -h muxer/demuxer
  catalog.py    extension maps, codec choices, serialisation
  probe.py      read one file and decide, with a bounded tail check
  plan.py       build a conversion command or refuse
  audit.py      write and read back every container
  contract.py   the shared manifest, capabilities and run call
  report.py     compose the report, merge audit shards and passes
  cli.py        command line
tests/          226 tests; parsing, decisions, the API, real round trips
docs/           API.md, CONTRACT.md, INTEGRATION.md, METHOD.md
data/           the shipped capability and audit tables
reports/        the human report and the audit as CSV
tools/          pack-time and coverage checks
CONTRACT.md     the shared contract text, shipped verbatim
STATUS.md       what is measured, what is not published, and why
CHANGELOG.md    what changed, release by release
manifest.json   the generated manifest the app reads
```

## Licence and ownership

Internal piece for Aasem Emam's subtitle app. No third-party code.
