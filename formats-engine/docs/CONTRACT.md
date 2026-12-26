# The shared engine contract

Three engines - OCR, TTS and this one - sit behind one interface. These are the
documents and the field names they share. The names are identical in all three;
a reader written for one engine reads the others.

`formats_engine.contract` builds them, and `Engine.manifest()`,
`Engine.capabilities()` and `Engine.run(job)` return them.

## Rules that hold for every document

1. **Every number is an envelope.** A bare number outside an envelope is a
   defect, and the test suite walks every document to prove there is none:

   ```json
   {"value": 0.041, "unit": "s", "basis": "measured",
    "measured_at": "2026-12-26T04:12:59+00:00",
    "sample": "audit row matroska/video, 0.4 s synthetic source",
    "source": "audit rows", "derived_from": null,
    "expires_at": "2027-01-25T04:12:59+00:00"}
   ```

   - `basis` is `measured` or `derived`.
   - A `derived` number names the measured numbers it came from in
     `derived_from`, and carries their date and their expiry.
   - Every envelope carries `expires_at`: when the number stops being true.
   - `sample` says what was measured (one row, one run, this build), so a
     figure nobody can define cannot appear.

2. **A field that does not apply is present as `null` and listed in
   `not_applicable`** as `{"field": "<dotted path>", "reason": "<why>"}`, never
   absent. Paths use `name[i]` for list entries.

3. **Nothing here is a user-facing sentence.** The engine answers with codes,
   and the app renders every word a person reads.

## manifest

| field | meaning |
| --- | --- |
| `contract_version` | the contract this document follows, `"1.0"` |
| `id` | engine id, `"formats-engine"` |
| `name` | display name |
| `version` | engine version |
| `kind` | `"formats"` / `"ocr"` / `"tts"` |
| `operations` | `[{id, accepts, produces}]` - operation ids, the input kinds each takes and the output kinds it makes |
| `accepts` | `[{kind, formats, encodings, text_languages}]` |
| `produces` | `[{kind, formats}]` |
| `languages` | text languages, or `null` with a reason |
| `resources` | `{cpu_cores, ram_mb, disk_mb_per_minute, network, gpu, external_binaries}` |
| `licence` | `{id, path}` |
| `providers` | external providers, or `null` with a reason |
| `limits` | `{max_concurrent_jobs, max_input_bytes, max_duration_seconds}` |
| `not_applicable` | `[{field, reason}]` |
| `entry` | `{module, factory}` - the importable entry point |

The manifest is generated from the code and the measured table, so it cannot
drift from behaviour.

## capabilities

| field | meaning |
| --- | --- |
| `contract_version` | `"1.0"` |
| `engine` | engine id |
| `version` | engine version |
| `generated_at` | when the measurement behind these numbers was taken |
| `live` | whether the measurement matches the build being used |
| `operations` | `[{id, available}]` |
| `languages` | text languages, or `null` with a reason |
| `costs` | one entry per measured capability: `{operation, format, intent, encodings, cost}`, `cost` = `{wall_clock_seconds, output_bytes, seconds_per_megabyte}` |
| `limits` | as the manifest |
| `state` | `{store, key, files}` - where this engine keeps its measured tables |
| `streaming` | `false` where the engine streams nothing |
| `translates` | `false` where the engine refuses rather than translates |
| `cancellation` | `{granularity, worst_case_ms}` |
| `refresh_after` | how long a measurement stays true |
| `not_applicable` | `[{field, reason}]` |

## run

Job:

| field | meaning |
| --- | --- |
| `job_id` | the caller's id, echoed back |
| `engine` | engine id |
| `operation` | `"probe"` or `"convert"` |
| `inputs` | `[{kind, path}]` |
| `options` | engine options; here `{intent, target_format, target_path, deep}` |
| `outputs_dir` | where to write |

Result:

| field | meaning |
| --- | --- |
| `contract_version` | `"1.0"` |
| `job_id` | echoed |
| `engine` | engine id |
| `operation` | echoed |
| `status` | `ok` / `failed` / `cancelled` |
| `outputs` | `[{kind, path, bytes, format, language, verified}]` |
| `metrics` | `{wall_clock_seconds, media_seconds, speed}` |
| `warnings` | strings |
| `errors` | `[{code, detail}]` |
| `report` | `{schema, decision}` - the engine's own measured answer |
| `not_applicable` | `[{field, reason}]` |
| `routing` | `{engine_id, eligible, basis, cost}` - why a dispatcher may route here, so the reason can be shown |

Progress event, passed to the run callback:

| field | meaning |
| --- | --- |
| `job_id` | echoed |
| `stage` | `"encode"` and so on |
| `done` | envelope, work done so far |
| `total` | envelope, work expected |
| `fraction` | derived envelope, `done / total` |
| `detail` | free text for a log, never for a person |

Cancellation: pass a `threading.Event` (or any callable) as `cancel` to
`run`. The engine stops FFmpeg, waits up to 5 s for it to exit, removes the
file it was writing, and returns `status: "cancelled"` with the error code
`cancelled`.

## What this engine cannot express

Nothing in the contract is missing for this engine. Two fields carry null and
a reason, as the rule requires:

- `languages` - this engine handles no text. It ships no user-facing strings,
  and its answers are codes the app renders.
- `providers` - it has no provider accounts; it measures one local FFmpeg
  build.

`licence.id` is `"none-declared"` and `licence.path` is null with a reason:
the package ships no licence file. The owner of the product decides it.
