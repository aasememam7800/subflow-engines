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
| `cancelled` | the job was cancelled before it finished; the file it was writing is removed |
| `run_failed` | FFmpeg exited non-zero, wrote no bytes, or wrote a file that does not read back |
| `timed_out` | the job passed the caller's time limit |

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

Regenerate both on the machine that will run the program. A table measured on
another FFmpeg build describes another program. If the capability file is
missing, `Engine.load` raises `EngineUnavailable`; if the audit is missing,
every decision with a target refuses with `no_measurement`.

## What it does not do

No user interface, no progress reporting, no cancellation, no queue, no
burn-in, no subtitle styling. It answers the question above and nothing else.
