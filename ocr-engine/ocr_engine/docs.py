"""The two documents the app reads, generated from the code and the measurements."""
from __future__ import annotations

import datetime

from . import const, envelope, measurements

NOT_APPLICABLE_MANIFEST = [
    {"field": "accepts[].text_languages",
     "reason": "this engine recognises text in pictures; it does not take text as "
               "input, so no input language list applies"},
    {"field": "accepts[].encodings",
     "reason": "encodings are the character encodings a text input may arrive in; "
               "this engine reads pictures, PDF pages and video frames, so no "
               "character encoding applies to any input it accepts"},
    {"field": "accepts[].codecs.video",
     "reason": "codecs names a stream codec this engine restricts itself to; it "
               "restricts none, and reads whatever video stream ffmpeg can decode, "
               "so no codec is named"},
]

NOT_APPLICABLE_CAPABILITIES = [
    {"field": "costs[].codecs",
     "reason": "codecs describes the streams a row's conversion involves; an image "
               "or a PDF page is not a stream, so those rows carry no codec"},
    {"field": "languages[].costs[].codecs",
     "reason": "the per-language rows are image reads too: a picture is not a "
               "stream, so those rows carry no codec either"},
    {"field": "operations[].reason",
     "reason": "a null reason means the operation is available; a string explains "
               "why it is not"},
]

# R13: a manifest declares what the engine does now. Anything designed but not
# built lives here, with a reason, and no reader may treat it as accepted.
PLANNED = [
    {"capability": "produces.subtitles",
     "reason": "video is read and its cues are returned, but the contract's file "
               "outputs are text and structured only: srt and vtt are written by "
               "the command-line tool, not by the contract path"},
    {"capability": "operations.calibrate",
     "reason": "the cost refresh is designed and its sample set is recorded, but "
               "run() does not implement it: a caller gets bad_job, not a calibration"},
]

# R14: the rule is prose a person reads; min_samples is a number a machine uses.
COST_RULE = (
    "Costs are medians of successful runs on this machine. Low and high are the min "
    "and max of the same sample set, and the tolerance is half that spread. A run "
    "whose cost falls outside the range widened by the tolerance triggers a refresh. "
    "An expired envelope is never used as a number: cost_state is unknown and the "
    "dispatcher routes on capability until an ok run measures it again. Fewer than "
    "min_samples ok runs leaves the cost unknown.")


def min_samples() -> dict:
    return envelope.policy(const.MIN_SAMPLES, "ok runs",
                           rule="a range is not established from fewer ok runs")


def _package():
    import ocr_engine as package
    return package


def engine_id() -> str:
    return getattr(_package(), "ID", const.ID)


def version() -> str:
    return getattr(_package(), "VERSION", const.VERSION)


def operations() -> tuple:
    return tuple(getattr(_package(), "OPERATIONS", const.OPERATIONS))


def _worst_case() -> dict:
    auto = measurements.median("cost.read.auto")
    return envelope.derived(
        int(auto), "ms",
        derived_from=[f"the median of cost.read.auto, {auto:g} ms, is one frame in "
                      f"auto mode"])


def manifest() -> dict:
    return {
        "contract_version": const.CONTRACT_VERSION,
        "id": engine_id(),
        "name": const.NAME,
        "version": version(),
        "kind": const.KIND,
        # the codes the app will actually see, in the document rather than in its
        # surprise: a code that only exists in a changelog is a code the app meets
        # by failing on it
        "error_codes": {
            "errors": [
                {"code": "bad_job", "means": "the job is not shaped as the contract says"},
                {"code": "bad_option", "means": "an option was given a value it cannot take"},
                {"code": "cancelled", "means": "the caller cancelled the job"},
                {"code": "input_too_large", "means": "the file is over the declared size limit"},
                {"code": "unsupported_input", "means": "the file is not a format this engine reads"},
                {"code": "unsupported_language", "means": "the language tag is not one this engine declares"},
                {"code": "tesseract_missing", "means": "no tesseract binary was found"},
                {"code": "tesseract_version_unsupported", "means": "the binary is outside the measured range"},
                {"code": "tesseract_failed", "means": "the binary failed and named nothing more specific"},
                {"code": "model_missing", "means": "a model file or the output configs are not in the tessdata"},
                {"code": "language_not_loaded", "means": "the model is there and the binary would not load it, or the model the caller asked for is not there"},
                {"code": "no_text_read", "means": "the page carried ink and the reading holds fewer than two characters"},
                {"code": "no_text_found", "means": "nothing was recognised and no ink was found"},
                {"code": "low_confidence_reading", "means": "text came back below the confidence floor"},
                {"code": "frames_missing", "means": "two or more frames the duration called for were not read"},
                {"code": "frames_short_by_one", "means": "one frame was short: a rounding difference, accepted and reported"},
                {"code": "video_length_unknown", "means": "the clip's length could not be read"},
                {"code": "video_too_long", "means": "the clip is longer than one job may read"},
                {"code": "video_undecodable", "means": "the container or stream could not be decoded"},
                {"code": "no_video_stream", "means": "the file holds no video stream"},
                {"code": "ffmpeg_missing", "means": "no ffmpeg or ffprobe was found"},
                {"code": "pdf_unreadable", "means": "the PDF could not be opened"},
                {"code": "pdf_too_long", "means": "the PDF has more pages than one job may read"},
                {"code": "pdf_renderer_missing", "means": "pypdfium2 is not installed"},
                {"code": "pdf_pages_failed", "means": "some pages could not be rendered"},
                {"code": "output_exists", "means": "an output would overwrite an existing file"},
                {"code": "output_would_overwrite_input", "means": "an output path is the input path"},
                {"code": "readback_failed", "means": "what was written does not match what the read said it would write"},
                {"code": "state_recreated", "means": "the state store was missing and a new one was made"},
                {"code": "internal_error", "means": "a defect in this engine, not in the input"},
            ],
            "warnings": [
                {"code": "language_detected", "means": "no language was declared and one was guessed"},
                {"code": "numerals_repaired", "means": "a Latin-digit repair changed a reading"},
                {"code": "numerals_unreliable", "means": "the language's numerals are a declared limit"},
                {"code": "multi_frame_image", "means": "the image held several frames and one was read"},
                {"code": "read_from_unprepared_page", "means": "preparation made the page worse and it was re-read as it arrived"},
                {"code": "lines_below_confidence", "means": "some lines were dropped below the confidence floor"},
            ],
        },
        "operations": [
            {"id": "read", "accepts": ["image", "pdf", "video"],
             "produces": ["text", "structured"]},
        ],
        "accepts": [
            {"kind": "image", "formats": ["png", "jpeg", "webp", "tiff", "bmp", "gif"],
             "encodings": None, "text_languages": None},
            {"kind": "pdf", "formats": ["pdf"], "encodings": None,
             "text_languages": None},
            {"kind": "video", "formats": ["mp4", "mkv", "mov", "webm", "avi"],
             "encodings": None, "text_languages": None,
             "codecs": {"video": None}},
        ],
        "produces": [
            {"kind": "text", "formats": ["txt"]},
            {"kind": "structured", "formats": ["json"]},
        ],
        "planned": [dict(row) for row in PLANNED],
        "languages": [{"tag": row["tag"], "name": row["name"], "proven": True,
                       "shipped": bool(row.get("shipped")),
                       "model_variant": const.MODEL_VARIANT,
                       "obtain": None if row.get("shipped")
                                 else {"mechanism": "optional_download",
                                       "source": const.OPTIONAL_MODEL_SOURCE},
                       "offered_for": list(row["offered_for"]),
                       "limits": [{"code": limit["code"],
                                   "sample_ref": measurements.sample_ref(limit["record"]),
                                   "requirement": (
                                       "a repair may be enabled for this language only "
                                       "after a measured figure shows it improves "
                                       "accuracy; until then the language is flagged, "
                                       "never repaired")
                                   if limit["code"] == "numerals_unreliable" else None}
                                  for limit in row.get("limits") or []]}
                      for row in const.LANGUAGES],
        "frame_region": {
            "default": const.DEFAULT_FRAME_REGION,
            "values": [
                {"id": "full",
                 "purpose": dict(const.FRAME_REGIONS)["full"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s", "ms per 10 s clip", with_range=True)},
                {"id": "subtitle_band",
                 "purpose": dict(const.FRAME_REGIONS)["subtitle_band"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s_band", "ms per 10 s clip",
                     with_range=True)},
            ],
            "why_this_default": const.FRAME_REGION_DEFAULT_RULE,
        },
        "resources": {
            "cpu_cores": envelope.policy(
                1, "cores", rule="one worker per process; concurrency is the app's "
                                 "decision"),
            "ram_mb": measurements.measured_envelope("cost.memory.peak"),
            "disk_mb_per_minute": envelope.policy(
                0, "mb per minute", rule="the models are a fixed cost and a read "
                                         "writes only its own outputs"),
            "network": False,
            "gpu": False,
            "external_binaries": [
                f"tesseract {const.TESSERACT_SUPPORTED_MAJORS[0]}.x or "
                f"{const.TESSERACT_SUPPORTED_MAJORS[-1]}.x "
                f"(measured: {', '.join(const.TESSERACT_TESTED)})"],
            "external_binaries_detail": {
                "tesseract": {
                    # strings, not ints: every number in the manifest has to be an envelope,
                    # and a major version is a label here, not a measurement
                    "supported_majors": [str(m) for m in const.TESSERACT_SUPPORTED_MAJORS],
                    "tested_versions": list(const.TESSERACT_TESTED),
                    "rule": const.TESSERACT_SUPPORTED_RULE,
                    "checked_at_runtime": True,
                    "on_unsupported": "the read is refused with "
                                      "tesseract_version_unsupported, naming the "
                                      "version found and the range declared",
                    "reported": "routing.chosen.tesseract names the binary, the "
                                "tessdata and the version that was used",
                },
            },
        },
        "model_resolution": {
            "order": ["the path the caller passes", "OCR_TESSDATA or OCR_TESSERACT",
                      "the copy the app ships beside the package",
                      "the system install"],
            "rule": "the copy the app ships wins over a system install: a machine "
                    "with an old system tesseract and no Arabic model must not read "
                    "Arabic with the wrong thing",
            "reported": "every run names the binary and the tessdata it used, in "
                        "routing.chosen",
        },
        "licence": dict(const.LICENCE),
        "providers": [dict(row) for row in const.PROVIDERS],
        "python_dependencies": {
            "install": "pip install -r requirements.txt, which ships beside this "
                       "manifest",
            "file": "requirements.txt",
            "packages": [dict(row) for row in const.PYTHON_DEPENDENCIES],
            "rule": "none of these is bundled: without them the package cannot be "
                    "imported, so an app installs them before it reads this manifest",
        },
        "does_not_establish": [
            "that any character in the reading is right",
            "that no line was dropped by the confidence floor",
            "that no part of the input was skipped",
            "that the model matched the language of the document",
            "that any numeral was read correctly",
        ],
        "verification_rule": "verified means the file on disk is the file this job "
                             "wrote: it exists, is not empty, decodes or parses, "
                             "carries exactly the text this job produced and the page "
                             "or frame count this job read. It is a write check and an "
                             "internal consistency check, and it is not evidence that "
                             "the reading is correct.",
        "limits": {
            "max_file_mb": envelope.policy(
                const.MAX_FILE_MB, "mb", rule="one job may not exceed 8 GB of input"),
            "max_image_pixels": envelope.policy(
                const.MAX_IMAGE_PIXELS, "pixels",
                rule="one image may not exceed 100 megapixels"),
            "max_pdf_pages": envelope.policy(
                const.MAX_PDF_PAGES, "pages",
                rule="one PDF may not exceed 2000 pages"),
            "max_video_seconds": envelope.policy(
                const.MAX_VIDEO_SECONDS, "seconds", rule=const.MAX_VIDEO_SECONDS_RULE),
            "frames_per_second": envelope.policy(
                const.FRAMES_PER_SECOND, "fps", rule=const.FRAMES_PER_SECOND_RULE),
            "max_frames": envelope.policy(
                const.MAX_FRAMES, "frames", rule=const.MAX_FRAMES_RULE),
            "max_parallel": envelope.policy(
                const.MAX_PARALLEL, "workers", rule=const.MAX_PARALLEL_RULE),
        },
        "not_applicable": [dict(row) for row in NOT_APPLICABLE_MANIFEST]
                          + [*[{"field": f"languages[{index}].obtain",
               "reason": f"{row['name']} ships inside the package, so there is "
                         f"nothing to download and obtain is null"}
              for index, row in enumerate(const.LANGUAGES) if row.get("shipped")],],
        "entry": {"module": "ocr_engine", "factory": "create_engine"},
        "expiry_rule": "90 days or an engine version change, whichever comes first",
        "cost_rule": COST_RULE,
        "min_samples": min_samples(),
        "streaming": False,
        "translates": False,
        "cancellation": {"granularity": "page", "worst_case_ms": _worst_case()},
    }


def _quality_record(tag: str) -> dict:
    """The facts an app renders a sentence from. The words are the app's.

    The headline is the worst error measured, not the median: a median of four
    reads reported 0.0 for a language whose outlined text was a quarter wrong.
    Raw and normalised sit side by side, because normalising folds away exactly
    the errors some scripts actually make."""
    record_id = f"quality.read.named.{tag}"
    rec = measurements.record(record_id)
    values = [float(v) for v in rec.get("values") or []]
    raws = [float(v) for v in rec.get("raw_values") or []]
    if not values:
        return {"measured": False}
    conditions = dict(rec.get("conditions") or {})
    raw_conditions = dict(rec.get("raw_conditions") or {})
    by_value = dict(rec.get("by_value_conditions") or {})

    def env(value: float, unit: str, what: str) -> dict:
        return envelope.measured(
            value, unit, sample=f"{what} for {tag}, {rec['n']} reads of two pages",
            source=measurements.MEASUREMENTS_FILE,
            sample_ref=measurements.sample_ref(record_id),
            measured_at=rec["recorded_at"])

    worst = max(conditions, key=lambda name: conditions[name])
    worst_raw = max(raw_conditions, key=lambda name: raw_conditions[name])
    return {"measured": True,
            "conditions": {name: env(value, "cer", f"normalised character error "
                                                   f"when the page is {name}")
                           for name, value in conditions.items()},
            "raw_conditions": {name: env(value, "cer", f"raw character error when "
                                                        f"the page is {name}")
                               for name, value in raw_conditions.items()},
            "worst_condition": worst,
            "worst_error": env(conditions[worst], "cer",
                               f"normalised character error when the page is {worst}"),
            "worst_raw_condition": worst_raw,
            "worst_raw_error": env(raw_conditions[worst_raw], "cer",
                                   f"raw character error when the page is {worst_raw}"),
            "by_value_conditions": {
                name: env(value, "cer", f"character error with numerals compared by "
                                        f"value when the page is {name}")
                for name, value in by_value.items()},
            "reads": env(rec["n"], "reads", "reads behind these numbers"),
            "what_was_read": "two pages of this language's own text, several lines "
                             "each, four conditions"}


def _language_rows() -> list:
    rows = []
    for row in const.LANGUAGES:
        tag = row["tag"]
        rows.append({
            "quality_facts": _quality_record(tag),
            "tag": tag,
            "name": row["name"],
            "proven": True,
            "model": row["model"],
            "shipped": bool(row.get("shipped")),
            "model_variant": const.MODEL_VARIANT,
            "available": _model_present(row["model"]),
            "offered_for": list(row["offered_for"]),
            # The numbers behind a limit live in its record, not inline: a bare
            # number in the manifest is a number nobody can reproduce.
            "limits": [{"code": limit["code"],
                        "sample_ref": measurements.sample_ref(limit["record"])}
                       for limit in row.get("limits") or []],
            "quality": measurements.measured_envelope(f"quality.read.named.{tag}",
                                                      with_range=True),
            "costs": [measurements.cost_row(
                f"cost.read.named.{tag}", operation="read", format="image",
                intent="language supplied",
                codecs=None,
                note=f"median of the {tag} reads on this machine")],
        })
    return rows


def _model_present(model: str) -> bool:
    """Whether this machine can read the language right now: the models named by
    the language row, each one present in the tessdata that would be used."""
    from .tesseract import Tesseract
    try:
        installed = Tesseract().available_langs()
    except Exception:
        return False
    return all(part in installed for part in str(model).split("+"))


def _live_probe() -> dict:
    """What is on this machine right now: live means probed, not remembered."""
    import shutil

    from .tesseract import Tesseract

    probe = {"probed_at": datetime.datetime.now(datetime.timezone.utc).replace(
                 microsecond=0).isoformat(),
             "tesseract": None, "models": [], "pdfium": False, "ffmpeg": None,
             "problems": []}
    try:
        engine = Tesseract()
        probe["tesseract"] = engine.version
        probe["models"] = sorted(engine.available_langs())
    except Exception as exc:  # a missing binary or model is a fact about the machine
        probe["problems"].append(f"tesseract: {exc}")
    try:
        import pypdfium2  # noqa: F401
        probe["pdfium"] = True
    except ImportError:
        probe["problems"].append("pdfium is not importable, so no PDF page can be "
                                 "rendered")
    probe["ffmpeg"] = shutil.which("ffmpeg")
    if not probe["ffmpeg"]:
        probe["problems"].append("ffmpeg is not on PATH, so no video frame can be "
                                 "sampled")
    missing = [row["tag"] for row in const.LANGUAGES
               if row["model"].split("+")[0] not in probe["models"]]
    if missing:
        probe["problems"].append("no model for: " + ", ".join(missing))
    probe["ready"] = not probe["problems"]
    return probe


def capabilities(state, live: bool = False) -> dict:
    costs = [
        measurements.cost_row(
            "cost.read.named", operation="read", format="image",
            intent="language supplied", codecs=None,
            note="one pass with the language the caller chose"),
        measurements.cost_row(
            "cost.read.auto", operation="read", format="image",
            intent="auto detect (four models: ara, eng, jpn, kor)", codecs=None,
            note="a broad pass over the four models, then a focused pass on the "
                 "script that won; it still confuses languages that share an alphabet"),
        measurements.cost_row(
            "cost.read.pdf_page", operation="read", format="pdf",
            intent="auto detect, 200 dpi", codecs=None,
            note="one page rendered at 200 dpi, then read like an image",
            unit="ms per page"),
        measurements.cost_row(
            "cost.read.video_10s", operation="read", format="video",
            intent="language supplied, 2 fps, full frame, one worker",
            codecs={"video": "h264"},
            note="a ten-second clip sampled at the stated rate, every frame read "
                 "whole; auto mode costs what the image auto row costs per frame",
            unit="ms per 10 s clip"),
        measurements.cost_row(
            "cost.read.video_10s_band", operation="read", format="video",
            intent="language supplied, 2 fps, subtitle_band, one worker",
            codecs={"video": "h264"},
            note="the same clip read only in the bottom quarter of each frame",
            unit="ms per 10 s clip"),
        measurements.cost_row(
            "cost.read.video_10s_full_parallel", operation="read", format="video",
            intent="language supplied, 2 fps, full frame, two workers",
            codecs={"video": "h264"},
            note="the same frames, read two at a time; the result is unchanged",
            unit="ms per 10 s clip"),
        measurements.cost_row(
            "cost.read.video_10s_band_parallel", operation="read", format="video",
            intent="language supplied, 2 fps, subtitle_band, two workers",
            codecs={"video": "h264"},
            note="the same band frames, read two at a time",
            unit="ms per 10 s clip"),
    ]
    return {
        "contract_version": const.CONTRACT_VERSION,
        "engine": engine_id(),
        "version": version(),
        "generated_at": datetime.datetime.now(datetime.timezone.utc).replace(
            microsecond=0).isoformat(),
        "live": bool(live),
        **({"live_probe": _live_probe()} if live else {}),
        "operations": [
            {"id": "read", "available": True, "reason": None},
        ],
        "languages": _language_rows(),
        "frame_region": {
            "default": const.DEFAULT_FRAME_REGION,
            "values": [
                {"id": "full",
                 "purpose": dict(const.FRAME_REGIONS)["full"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s", "ms per 10 s clip", with_range=True)},
                {"id": "subtitle_band",
                 "purpose": dict(const.FRAME_REGIONS)["subtitle_band"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s_band", "ms per 10 s clip",
                     with_range=True)},
            ],
            "max_parallel": envelope.policy(
                const.MAX_PARALLEL, "workers", rule=const.MAX_PARALLEL_RULE),
            "parallel_gain": "two workers read the same frames in the same order and "
                             "the same result, in about half the time on this machine",
        },
        "costs": costs,
        "costs_not_measured": {
            "pdf_page_render": "page rendering is timed inside the PDF read; it is "
                               "never timed on its own",
            "video_per_language[ar,fr,de,tr,es,ko,ja,zh-Hans]": "video cost is not "
                "measured per language; the row above is one clip in auto mode",
            "ffmpeg_decode": "included in the frame cost, never timed on its own",
            "writer[txt,json,srt,vtt]": "file writing is below the measurement noise",
        },
        "does_not_establish": [
            "that any character in the reading is right",
            "that no line was dropped by the confidence floor",
            "that no part of the input was skipped",
            "that the model matched the language of the document",
            "that any numeral was read correctly",
        ],
        "verification_rule": "verified means the file on disk is the file this job "
                             "wrote: it exists, is not empty, decodes or parses, "
                             "carries exactly the text this job produced and the page "
                             "or frame count this job read. It is a write check and an "
                             "internal consistency check, and it is not evidence that "
                             "the reading is correct.",
        "limits": {
            "max_file_mb": envelope.policy(
                const.MAX_FILE_MB, "mb", rule="one job may not exceed 8 GB of input"),
            "max_pdf_pages": envelope.policy(
                const.MAX_PDF_PAGES, "pages",
                rule="one PDF may not exceed 2000 pages"),
            "max_video_seconds": envelope.policy(
                const.MAX_VIDEO_SECONDS, "seconds", rule=const.MAX_VIDEO_SECONDS_RULE),
            "frames_per_second": envelope.policy(
                const.FRAMES_PER_SECOND, "fps", rule=const.FRAMES_PER_SECOND_RULE),
            "max_frames": envelope.policy(
                const.MAX_FRAMES, "frames", rule=const.MAX_FRAMES_RULE),
        },
        "state": {"store": state.dir, "key": const.STATE_KEY,
                  "files": state.files()},
        "settings_state": {"store": state.dir, "key": const.SETTINGS_KEY,
                           "files": state.settings_files()},
        "streaming": False,
        "translates": False,
        "cancellation": {"granularity": "page", "worst_case_ms": _worst_case()},
        "refresh_after": envelope.derived(
            90, "days", derived_from=["the envelope expiry rule"]),
        "not_applicable": [dict(row) for row in NOT_APPLICABLE_CAPABILITIES]
                          + [[]],
        "cost_rule": COST_RULE,
        "min_samples": min_samples(),
    }
