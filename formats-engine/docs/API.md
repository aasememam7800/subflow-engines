# The entry point

One call answers the only question the application needs to ask:

> Can I take this file, and write that target, and if so with what command?

```python
from formats_engine.api import Engine

engine = Engine.load()                      # once, at start-up
answer = engine.decide(input_path, target_path, intent="audio")
```

`decide` returns a dictionary. It does not raise for a bad file or an
impossible target; those come back as `ok: false` with a reason code. It
raises only for a programming error, such as an unknown `intent`.

## Signature

```python
Engine.load(capability_path="data/capability.json",
            audit_path="data/audit.json",
            ffmpeg=None, ffprobe=None) -> Engine

engine.decide(input_path,
              target_path=None,     # omit to ask only about the input
              intent=None,          # "audio" | "video" | "subtitle"
              deep=False) -> dict   # deep=True decodes the whole input
```

When `intent` is omitted it is inferred, and the inference avoids throwing
work away: a subtitle target is a subtitle job; an input that carries video
going into a container the audit proved can hold video is a video job; an
input that carries only subtitles is a subtitle job; otherwise it is audio.
Pass `intent` explicitly when the answer matters.

## What comes back

```json
{
  "schema": "formats-engine/decision/1",
  "ok": true,
  "intent": "audio",
  "input": {
    "path": "C:/videos/talk.mkv",
    "usable": true,
    "status": "ready",
    "reason": "ok",
    "container": ["matroska", "webm"],
    "duration": 92.4,
    "decoded_duration": 92.4,
    "size_bytes": 48120333,
    "detail": "audio can be decoded",
    "streams": {
      "audio": {"codec": "aac", "channels": 2, "sample_rate": 48000, "language": "eng"},
      "video": {"codec": "h264", "width": 1920, "height": 1080},
      "subtitle": null
    }
  },
  "target": {"path": "C:/out/talk.flac", "extension": "flac", "containers": ["flac"]},
  "command": ["ffmpeg", "-hide_banner", "...", "-f", "flac", "C:/out/talk.flac"],
  "codecs": {"video": null, "audio": "flac", "subtitle": null},
  "refusal": null,
  "detail": "flac with audio flac (measured)",
  "warnings": [],
  "measured": true,
  "engine": {
    "build": "8.1.3",
    "capability_generated_at": "2026-12-26T02:48:09+00:00",
    "audit_generated_at": "2026-12-26T03:06:30+00:00"
  }
}
```

`command` is the exact argv to run: a list, ready for the process launcher,
with no shell quoting needed. It is `null` when `ok` is false or when no
target was given.

`refusal` is a stable code; `detail` is written for a developer and can carry
tool messages, file paths and memory addresses. Show the person a sentence of
your own built from the code, not `detail` verbatim.

## Cost entries and their state

`engine.capabilities()` carries one entry per measured capability. Beside the
numbers, each entry says whether they may be used at all:

```json
{"operation": "convert", "format": "mp3", "intent": "audio",
 "codecs": {"video": null, "audio": "mp3", "subtitle": null},
 "cost": {"wall_clock_seconds": {"value": 0.008, "unit": "s", ...,
                                 "samples": {"value": 1, "unit": "runs", ...},
                                 "tolerance": {"value": 0.0, "unit": "s", ...}},
          "output_bytes": {...}, "seconds_per_megabyte": {...}},
 "expired": false,
 "usable": false,
 "cost_state": "unknown",
 "note": "only 1 ok run behind this cost and 3 are needed, so the cost is unknown; re-measure it"}
```

| field | meaning |
| --- | --- |
| `expired` | the measurement is past `expires_at` |
| `usable` | true only when the cost may be routed on |
| `cost_state` | `"current"` or `"unknown"` |
| `note` | one sentence for a person: why it is unknown, or what the number is |

`cost_rule` and `min_samples` are in the manifest and in the capabilities,
with the same sentence in all three engines. The rule in short: the value is
the median of the ok runs, the range is their min and max, the tolerance is
half that spread, an expired envelope is never used as a number, and fewer
than `min_samples` ok runs leaves the cost unknown. Only a successful run
writes a sample.

A cost with `usable: false` is not a number to route on. It is still a
measurement that something ran, which is why it is reported rather than
dropped.

`capabilities["costs_not_measured"]` names every supported operation with no
measured cost, each with a reason, so a gap is stated rather than left for the
reader to notice.

## Re-measuring a cost

```python
engine.measure_cost("mp3", "audio") -> dict
```

Writes one 0.4 s sample file of that format and kind and reads it back,
repeated `min_samples` times, and returns `{row, verified, measured_at, cost,
took_ms, detail, expired, usable, cost_state, note}`. `took_ms` is the price
of asking. A run that fails writes no cost: its wall time covers work that
produced nothing usable, so `cost` is `null`.

## Reason codes

`input.status` and `refusal` use a fixed vocabulary:

| code | meaning |
| --- | --- |
| `ok` | the input can be used |
| `file_not_found` | the path does not exist |
| `empty_file` | zero bytes |
| `probe_failed` | not media, or damaged beyond reading |
| `probe_json_invalid` | ffprobe answered with output this engine cannot parse |
| `no_streams` | the container parsed but holds no streams |
| `input_unreadable` | the input could not be read when a plan was attempted |
| `no_audio_stream` | no sound in the file |
| `no_video_stream` | a video output was asked for and the file has no picture |
| `no_subtitle_stream` | a subtitle output was asked for and the file has no subtitle track |
| `video_decode_failed` | the picture did not decode when the readback tried it |
| `tail_unverified` | the container carries no timestamped packets at the end, so the tail could not be checked (it is not a claim of damage) |
| `undecodable_audio_codec` | sound in a codec this build cannot decode |
| `truncated` | the audio stream promises more than the last packet shows (default tail check or deep decode) |
| `decode_failed` | the audio does not decode cleanly (deep only) |
| `unknown_target` | no container for that extension in this build |
| `no_measurement` | the audit never proved this container and kind |
| `audit_failed` | the audit measured this pair and it did not work |
| `no_encoder` | the container exists but no encoder of that kind does |
| `input_no_audio` | the input has no audio to take |
| `input_no_video` | the input has no video to take |
| `input_no_subtitle` | the input has no subtitle to take |
| `container_needs_video` | this container only carries that stream next to a video stream |
| `same_path` | input and target are the same file |
| `target_without_extension` | the target names no container |

## Run error codes

`run()` returns its own status and error codes; the decision codes above stay
the vocabulary of `decide()` and of `report.decision`.

| code | meaning |
| --- | --- |
| `cancelled` | the job was cancelled before it finished: status is `cancelled`, the process is terminated and killed if it has not exited within `CANCEL_GRACE_SECONDS` (5 s), the half-written file is deleted rather than left behind, and the detail is "the job was cancelled" with no path |
| `run_failed` | FFmpeg exited non-zero, wrote no bytes, or wrote a file that does not read back |
| `timed_out` | the job passed the caller's time limit |
| `bad_job` | the job could not be read: not a mapping, no input path, an unknown operation or intent, or a convert with no target. The result is a failed job, never an exception |
| `progress_callback_failed` | the caller's progress callback raised; the job still ran and its result stands, and this error carries what was raised |
| `partial_left_behind` | a cancelled or failed job could not delete the file it was writing, and names it |
| `destination_busy` | another job holds this output path; a second job onto one destination would silently overwrite the first |

## Where a measured number comes from

Every measured envelope carries `sample`, and it must name something a reader
can open: an audit row in `data/audit.json` (`audit row mp3/audio, 0.4 s
synthetic source`) or a file this run wrote (`output in.mp3 written by this
job`). A number that cannot name one is policy, and it says which rule it
comes from. The suite resolves every sample in the documents and fails on one
it cannot.

## What the promise covers

- `schema` identifies the shape. Fields may be added between versions; a field
  is never renamed or removed, and its meaning never changes, without a new
  schema string.
- The function signature above is stable.
- `ok: true` means the request can be carried out: the input is usable and,
  when a target is given, a command exists. It does **not** by itself mean the
  command was measured. `measured` says that: `true` means the command comes
  from a row the audit proved; `false` means it is a guess, which the library
  only produces when it is called with `strict=False`. An application that
  wants proof gates on `ok and measured`.
- `ok: true` with no target means only that the input can be read; `command`
  is `null` and `measured` is `false` because nothing was planned.
- `ok: false` always carries a `refusal` from the table above.

## What it needs on disk

`data/capability.json` and `data/audit.json`, produced by:

```
python3 -m formats_engine.cli catalog
python3 -m formats_engine.cli audit --shard 0/8   # 0/8 .. 7/8
python3 -m formats_engine.cli merge-audit data/audit-part-*.json
```

The manifest carries three version-shaped fields and they answer three
questions. `version` is the release label a person reads. `contract_version` is
what the package is compatible with (`1.4` here). `build` is
`<version>+<12 hex>` over the packed tree: one line per shipped file, sorted by
POSIX path, `<sha256>  <path>`, with `__pycache__`, `*.pyc`, `.git` and the
manifest itself excluded, so the same tree packs to the same value and a moved
file is a different build. The audit's `build.identity` is not this: it
fingerprints the FFmpeg binaries the numbers describe, and the two are not meant
to agree.

`name` is an identifier, not a label: `formats`, matching
`^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, 2 to 40 characters, not a reserved word. The
app owns the words a person reads. `live_volatile` is present and empty: this
engine asks no outside world anything, so `capabilities(live=True)` and
`capabilities(live=False)` return the same document.

Regenerate both on the machine that will run the program. A table measured on
another FFmpeg build describes another program. If the capability file is
missing, `Engine.load` raises `EngineUnavailable`. If the audit table is
missing, the engine still starts: it answers with no costs and names every gap
in `costs_not_measured`, and the first job that needs a row measures that row
and writes it to the audit path the store named. A row the audit never proved
is not invented: when the measurement fails, the decision still refuses with
`no_measurement` or `audit_failed`.

## What it does not do

No user interface and no queue of its own: the caller decides how many jobs run
and in what order. A job does report progress and can be cancelled, and the
manifest declares both (`streaming`, `cancellation`). No burn-in, no subtitle
styling, no translation. It answers the question above and nothing else.
