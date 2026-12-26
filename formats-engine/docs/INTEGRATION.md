# If the app ever uses this piece

Nothing is wired into SubFlow today. This is the shape the integration would
take when someone decides to add it, so the decision can be made on the
interface rather than on guesswork.

## Two calls

```python
from formats_engine.catalog import build_catalog
from formats_engine.probe import probe_file
from formats_engine.plan import plan_transcode

catalog = build_catalog(locate())            # once at start-up, ~3 s
info = probe_file(path, catalog.binaries, catalog)
if not info.ok:
    show_message(info.reason)                # machine-readable, see below
else:
    plan = plan_transcode(catalog, path, target, intent="audio", info=info)
    if not plan.ok:
        show_message(plan.refusal)
    else:
        run(plan.argv)
```

## Reasons a file is refused

| reason | what it means for the person |
| --- | --- |
| `file_not_found` | the path does not exist |
| `empty_file` | zero bytes |
| `probe_failed` | not media, or damaged beyond reading |
| `no_audio_stream` | a video or image with no sound |
| `undecodable_audio_codec` | sound in a codec this build cannot decode |

## Reasons a target is refused

| refusal | meaning |
| --- | --- |
| `unknown_target` | no muxer for that extension in this build |
| `no_encoder` | the container exists but no encoder of that kind does |
| `audit_failed` | the measured audit says this container cannot take that stream |
| `input_no_audio` / `input_no_video` | the input lacks the stream asked for |
| `same_path` | input and target are the same file |

## Rules the integration must keep

- Regenerate `capability.json` on the machine that runs the app. A table
  measured on another FFmpeg build describes another program.
- Keep `--no-strict` off in the app. Strict means the app refuses what the
  audit measured as failing instead of writing a file it cannot read back.
- Do not add formats to the table by hand. If a format matters and the build
  lacks it, the answer is a different FFmpeg build, not a longer list.
