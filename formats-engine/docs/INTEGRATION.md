# If the app ever uses this piece

Nothing is wired into SubFlow today. This is the shape the integration would
take when someone decides to add it, so the decision can be made on the
interface rather than on guesswork.

## The shared engine contract first

The three engines sit behind one interface, so the app reads the same
documents from each. This engine publishes them through
`formats_engine.contract`, and `docs/CONTRACT.md` is the field list:

```python
engine = Engine.load(state_dir="/var/lib/instinct/engines")
engine.manifest()        # what this engine is, what it takes, what it makes
engine.capabilities()    # what it can do, and each answer's measured cost
engine.run(job)          # job in, result out, progress and cancellation
```

A job is `{job_id, engine, operation, inputs, options, outputs_dir}`;
`operation` is `probe` or `convert`. `run` reports progress through a callback
and stops when a `threading.Event` passed as `cancel` is set, removing the
file it was writing. Every number in these documents is an envelope saying
whether it was measured or derived, on what sample, and when it expires.

## One call

```python
from formats_engine.api import Engine

engine = Engine.load()                       # once, at start-up
answer = engine.decide(path, target, intent="audio")
if answer["ok"]:
    run(answer["command"])                   # exact argv, already measured
else:
    show_message(answer["refusal"])          # machine-readable, see below
```

The contract, the full response shape and the reason codes are in
`docs/API.md`. That document is the boundary: internals can change, the
response shape does not.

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

- Regenerate `capability.json` and `audit.json` on the machine that runs the
  app. A table measured on another FFmpeg build describes another program.
- Do not build the ffmpeg command yourself from `codecs`. Use `command`: it is
  the argv the audit proved, including the frame size and sample rate the
  container demands.
- Do not treat `ok: false` as an error. It is an answer with a reason.
- Do not add formats to the table by hand. If a format matters and the build
  lacks it, the answer is a different FFmpeg build, not a longer list.
