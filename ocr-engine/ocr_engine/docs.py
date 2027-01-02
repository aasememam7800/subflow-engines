"""The two documents the app reads, generated from the code and the measurements."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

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
    # one entry per row, because "costs[].codecs" reaches every row and four of the
    # seven are video rows carrying {"video": "h264"}: the wildcard told a reader
    # that no row carries a codec while four did. An entry may name only a path
    # whose every value is null, so the three image and PDF rows are named one at a
    # time - the gate wants each null explained, and a rule that names a field with
    # a value is a false statement about the document it sits in.
    {"field": "costs[0].codecs",
     "reason": "this row reads one picture with the language the caller chose; a "
               "picture is not a stream, so the row carries no codec"},
    {"field": "costs[1].codecs",
     "reason": "this row reads one picture in auto mode; a picture is not a stream, "
               "so the row carries no codec"},
    {"field": "costs[2].codecs",
     "reason": "this row reads one rendered PDF page; a page is not a stream, so "
               "the row carries no codec"},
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


# the granularity is the pass, not the page: a cancel is seen while one recogniser
# call is running, so a single dense page no longer runs to the end with a cancel
# waiting behind it. The keys are the two the contract requires and nothing else:
# 1.4 section 3 lets only a closed list of fields carry a sentence, and a new prose
# field here would be prose the app reads and the gate refuses. What is checked and
# what is not rides in worst_case_ms.derived_from, which is on that list.
CANCELLATION = {"granularity": "pass"}


def _worst_case() -> dict:
    """How long a caller can wait after asking to stop.

    A policy number, not a measurement: it is the rule the code enforces - one
    page's preparation plus one 200 ms poll plus the kill and reap of one process.
    It used to be derived from the median of cost.read.auto and called a worst
    case, which is not what a median of one frame is, and the reviewer's dense page
    ran 53 s behind a cancel."""
    return envelope.policy(
        5000, "ms",
        rule="the cancel is checked before the read, between pages, between frames, "
             "before every recogniser pass and before every numeral repair, and "
             "polled every 200 ms while a recogniser runs, which is killed when it "
             "answers; the bound is one page's preparation (2.9 s for a 1400x1800 "
             "page, and preparation is not polled) plus one poll plus the kill and "
             "reap of one process")


# reports/ ships because every measurement row names one of its files as the artefact
# its number came from: a row cites a report by path, and a cut that publishes a number
# whose evidence is not in the archive asks a reader to trust a path they cannot open.
# tests/, corpus/ and tools/ ship from r69 so that a holder of the archive alone can run
# the suite inside it: the pages the tests read are the built corpus, the tests import
# tools/make_corpus.py, make_video.py, bench_pages.py and bench_pdf.py, and a suite that
# has to be copied in from somewhere else is a suite whose subject is whatever that other
# place happens to hold - which is exactly what happened for sixteen cuts, when the CI job
# ran a repository folder carrying an older tree's package code under a newer tree's tests.
# The cost is about 6.4 MB on a 24.4 MB archive. The corpus ships BUILT: the pages are
# byte-identical when rebuilt on this machine, but build() writes an absolute path into
# each manifest entry while the shipped copy is relative, and on a machine without the CJK
# faces the rebuild cannot make them at all.
SHIPPED_PATHS = ("CONTRACT.md", "live-rule.md", "ocr_engine", "docs",
                 "tessdata/ara.traineddata",
                 "tessdata/eng.traineddata", "tessdata/configs", "AUDIT.md",
                 "DESIGN.md", "LICENSE", "THIRD_PARTY_NOTICES.md",
                 "requirements.txt", "reports", "tests", "corpus", "tools")
# NOT manifest.json: the declared set is the files the build covers, and a package
# cannot cover its own manifest. It ships and it is the one file the coverage check
# exempts by name.


def shipped_paths() -> list:
    """The files the package ships, as the manifest declares them.

    One list, published: SHIPPED_PATHS is the source and this is it sorted, with no
    duplicates, POSIX separators, no leading ./ and no trailing /. A consumer cannot
    recompute build over "the files the package ships" unless the package says which
    those are, and a second hand-kept list would drift from the one the hash walks."""
    return sorted({entry.strip("/") for entry in SHIPPED_PATHS})


def build_text(pairs) -> str:
    """The identity text over (posix path, bytes) pairs.

    One "<sha256>  <path>" line per file, SORTED BY POSIX PATH - sorting the
    rendered line sorts by digest, which gives a different value for the same
    package - and every line ends with a single \n, including the last. The
    sha256 is over the UTF-8 bytes of exactly this text, so a consumer that
    recomputes it line by line gets the same digest."""
    rows = sorted(((rel, hashlib.sha256(data).hexdigest()) for rel, data in pairs),
                  key=lambda row: row[0])
    return "".join(f"{digest}  {rel}\n" for rel, digest in rows)


SKIP_COMPONENTS = frozenset({"__pycache__", ".git"})


def build_id(root=None, paths=None) -> str:
    """Twelve hex over the files the package ships, by the rule in build_text.

    The list is the shipped set, not the working tree: the tree carries twelve models
    and the archive carries two, so a hash over the tree would name something no
    consumer ever receives. Excludes __pycache__, .git and work as PATH COMPONENTS
    and manifest.json by name, so the value can be computed before the manifest is
    written. A .pyc outside those directories is a file in the set like any other.

    paths defaults to shipped_paths(); a caller may pass a declaration of its own,
    which is how the rule is tested against a tree the test controls."""
    root = Path(root) if root else Path(__file__).resolve().parent.parent
    entries = list(paths) if paths is not None else shipped_paths()
    files = []
    for entry in entries:
        target = root / entry
        if target.is_dir():
            files.extend(p for p in target.rglob("*") if p.is_file())
        elif target.is_file():
            files.append(target)
        else:
            # a declared path that is not there is a defect, not something to skip:
            # skipping is how a declaration becomes decoration
            raise FileNotFoundError(f"declared shipped path is missing: {entry}")
    pairs = {}
    for path in files:
        # exclusion is by path component, not by suffix: a .pyc shipped outside
        # __pycache__ is a file in the set and must be counted and reported, not
        # silently dropped. A suffix rule is a door - put anything in the tree with
        # that ending and it leaves the identity without a word.
        rel = path.relative_to(root).as_posix()
        # the contract's exclusion constant, and nothing beyond it: a __pycache__ or
        # .git component, and the manifest at the package ROOT only. A file called
        # manifest.json inside a declared directory is a shipped file and counts;
        # skipping it by name anywhere would be the suffix defect wearing a name
        if set(path.parts) & SKIP_COMPONENTS or rel == "manifest.json":
            continue
        pairs[rel] = path.read_bytes()
    return hashlib.sha256(build_text(pairs.items()).encode("utf-8")).hexdigest()[:12]


def _tests_digest() -> dict:
    """The digest of the tests the suite ran, and nothing else.

    The manifest carries the value and no prose and no bare count: c03 wants every number
    in an envelope and c20 allows a sentence only in the fields the closed list names, and
    a digest needs neither. What the digest is OF - the file set, the format, the sort, the
    directory it was hashed from, and what a holder of this archive cannot do with it - is
    in ocr_engine/tests_digest.json, which ships beside this manifest."""
    path = Path(__file__).resolve().parent / "tests_digest.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"value": None}
    return {"value": record.get("value")}


def _obtain(row: dict):
    """How a language that does not ship is obtained, size enveloped.

    The pinned download size is a number in the manifest, so it carries an
    envelope like every other number there: a bare size_bytes read as a
    measurement with no unit, no basis and no artefact, and the gate
    refused the signed r77 cut for it. The value is the byte count of the
    pinned file, derived from the file and digest the same record names,
    so a reader can recount it from exactly what would be downloaded.
    """
    if row.get("shipped"):
        return None
    obtain = row.get("obtain")
    if not obtain:
        return {"mechanism": "optional_download",
                "url": const.OPTIONAL_MODEL_URL,
                "note": const.OPTIONAL_MODEL_SOURCE}
    obtain = dict(obtain)
    size = obtain.get("size_bytes")
    if isinstance(size, int) and not isinstance(size, bool):
        obtain["size_bytes"] = envelope.derived(
            size, "bytes",
            derived_from=[f"byte count of {obtain.get('file')} at the pinned "
                          f"tessdata_best commit, sha256 "
                          f"{obtain.get('sha256')}"])
    return obtain


def manifest() -> dict:
    return {
        "contract_version": const.CONTRACT_VERSION,
        "id": engine_id(),
        "name": const.NAME,
        "version": version(),
        # the packed tree this manifest describes, so a consumer can tell one build
        # from another without trusting a version string
        # <version>+<12 hex> over the packed tree: version is the label a person
        # reads, build is the identity a consumer compares
        "build": f"{version()}+{build_id()}",
        # the set build is computed over, published so a consumer can recompute it
        # instead of walking a directory and getting a set of its own. manifest.json
        # is not in it: a package cannot cover its own manifest, so the coverage
        # check exempts that one file by name and build is over exactly this set
        "shipped_paths": shipped_paths(),
        # the live probe is what changes when live is allowed: seven measured facts
        # about this machine, plus the readiness flag that follows from them. One
        # path names the subtree, so a field added to the probe is inside the
        # declaration rather than outside it
        # THE SUITE'S TESTS, AS A DIGEST, AND WHAT IT CANNOT DO. The archive ships no
        # tests, so a suite result is not a fact about these bytes; what a reader can
        # check is whether the tests that produced the number are the tests named here.
        # The digest is written at build time (tools/build_tests_digest.py) because a
        # shipped package cannot compute it: the tests are not in the package.
        "tests_digest": _tests_digest(),
        "live_volatile": ["$.live_probe"],
        "kind": const.KIND,
        # the codes the app will actually see, in the document rather than in its
        # surprise: a code that only exists in a changelog is a code the app meets
        # by failing on it
        "error_codes": {
            "errors": [
                {"code": "bad_job", "note": "the job is not shaped as the contract says"},
                {"code": "bad_option", "note": "an option was given a value it cannot take"},
                {"code": "cancelled", "note": "the caller cancelled the job"},
                {"code": "input_too_large", "note": "the file is over the declared size limit"},
                {"code": "unsupported_input", "note": "the file is not a format this engine reads"},
                {"code": "unsupported_language", "note": "the language tag is not one this engine declares, or it is declared but not offered (proven false, offered_for empty) and the read path refuses it"},
                {"code": "tesseract_missing", "note": "no tesseract binary was found"},
                {"code": "tesseract_version_unsupported", "note": "the binary is outside the measured range"},
                {"code": "tesseract_failed", "note": "the binary failed and named nothing more specific"},
                {"code": "model_missing", "note": "a model file or the output configs are not in the tessdata"},
                {"code": "language_not_loaded", "note": "the model is there and the binary would not load it, or the model the caller asked for is not there"},
                {"code": "no_text_read", "note": "the page carried ink and the reading holds fewer than two characters"},
                {"code": "no_text_found", "note": "nothing was recognised and no ink was found"},
                {"code": "low_confidence_reading", "note": "text came back below the confidence floor"},
                {"code": "frames_missing", "note": "two or more frames the duration called for were not read"},
                {"code": "frames_short_by_one", "note": "one frame was short: a rounding difference, accepted and reported"},
                {"code": "video_length_unknown", "note": "the clip's length could not be read"},
                {"code": "video_too_long", "note": "the clip is longer than one job may read"},
                {"code": "video_undecodable", "note": "the container or stream could not be decoded"},
                {"code": "no_video_stream", "note": "the file holds no video stream"},
                {"code": "ffmpeg_missing", "note": "no ffmpeg or ffprobe was found"},
                {"code": "pdf_unreadable", "note": "the PDF could not be opened"},
                {"code": "pdf_too_long", "note": "the PDF has more pages than one job may read"},
                {"code": "pdf_renderer_missing", "note": "pypdfium2 is not installed"},
                {"code": "dependency_missing", "note": "a Python package this engine needs (numpy or Pillow) is not installed; the CLI names the package and how to install it instead of raising"},
                {"code": "pdf_pages_failed", "note": "some pages could not be rendered"},
                {"code": "output_exists", "note": "an output would overwrite an existing file"},
                {"code": "output_write_failed", "note": "the destination refused the write"},
                {"code": "job_id_reserved", "note": "the job id names a device on Windows"},
                {"code": "job_id_unsafe", "note": "the job id is a path, not a name, and would leave the outputs directory"},
                {"code": "output_would_overwrite_input", "note": "an output path is the input path"},
                {"code": "readback_failed", "note": "what was written does not match what the read said it would write"},
                {"code": "state_recreated", "note": "the state store was missing and a new one was made"},
                {"code": "internal_error", "note": "a defect in this engine, not in the input"},
                {"code": "image_too_large", "note": "an image is over the declared pixel cap"},
                {"code": "state_unwritable", "note": "the state directory could not be written"},
                # raised by create_engine, not by run(): a caller that gets it gets an
                # exception out of the factory, which is the one place the contract
                # does not cover, and it is declared so the app can name it
                {"code": "missing_state", "note": "no state location was given to create_engine"},
                # the base class's code: every named failure carries a more specific
                # one, so this is declared as the vocabulary's root and never raised
                # on its own
                {"code": "engine_error", "note": "the base code for a named failure; never raised alone"},
                {"code": "model_version_mismatch",
                 "note": "a model file is present and is not in the format this tesseract reads"},
                {"code": "input_unreadable",
                 "note": "the process could not read the input file: permissions, a lock or a fault of the machine, not a fact about its format"},
                {"code": "input_damaged",
                 "note": "the file is damaged or incomplete: the engine is fine, the file is not"},
            ],
            "warnings": [
                {"code": "language_detected", "note": "no language was declared and one was guessed"},
                {"code": "numerals_repaired", "note": "a Latin-digit repair changed a reading"},
                {"code": "numerals_unreliable", "note": "the language's numerals are a declared limit"},
                {"code": "multi_frame_image", "note": "the image held several frames and one was read"},
                {"code": "read_from_unprepared_page", "note": "preparation made the page worse and it was re-read as it arrived"},
                {"code": "lines_below_confidence", "note": "some lines were dropped below the confidence floor"},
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
        "languages": [{"tag": row["tag"], "name": row["name"],
                       "proven": bool(row.get("proven", True)),
                       "shipped": bool(row.get("shipped")),
                       "model_variant": const.MODEL_VARIANT,
                       "obtain": _obtain(row),
                       "offered_for": list(row["offered_for"]),
                       "limits": [{"code": limit["code"],
                                   "sample_ref": measurements.sample_ref(limit["record"]),
                                   "note": (
                                       "a repair may be enabled for this language only "
                                       "after a measured figure shows it improves "
                                       "accuracy; until then the language is flagged, "
                                       "never repaired. The per-read warning fires "
                                       "only when the read produced digits: a page "
                                       "with none carries no numerals warning")
                                   if limit["code"] == "numerals_unreliable" else None}
                                  for limit in row.get("limits") or []]}
                      for row in const.LANGUAGES],
        "frame_region": {
            "default": const.DEFAULT_FRAME_REGION,
            "values": [
                {"id": "full",
                 "purpose": dict(const.FRAME_REGIONS)["full"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s", "ms per 10 s", with_range=True,
                     host=False)},
                {"id": "subtitle_band",
                 "purpose": dict(const.FRAME_REGIONS)["subtitle_band"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s_band", "ms per 10 s",
                     with_range=True, host=False)},
            ],
            "why_this_default": const.FRAME_REGION_DEFAULT_RULE,
        },
        "resources": {
            "cpu_cores": envelope.policy(
                1, "cores", rule="one worker per process; concurrency is the app's "
                                 "decision"),
            # the manifest describes the package, not the machine regenerating it
            "ram_mb": measurements.measured_envelope("cost.memory.peak", host=False),
            "disk_mb_per_minute": envelope.policy(
                0, "MB/min", rule="the models are a fixed cost and a read "
                                         "writes only its own outputs"),
            # true because the process can open a socket, not because anything
            # about reading changed: capabilities(live=True) makes one TCP
            # connection to a literal address, with no payload, to prove the
            # network is there before it answers. It said false, which a
            # locked-down deployment reads as "safe to run with no egress", and a
            # note in AUDIT.md is not the field the app reads. AUDIT section 12.
            "network": True,
            "note": ("no read, no model and no output uses the network. One use "
                     "exists: capabilities(live=True) opens one TCP connection to a "
                     "literal address with no payload, to prove the network is there "
                     "before it answers; live=False never touches it"),
            "gpu": False,
            "external_binaries": [
                f"tesseract_{const.TESSERACT_SUPPORTED_MAJORS[0]}_or_{const.TESSERACT_SUPPORTED_MAJORS[-1]}"],
            "external_binaries_detail": {
                "tesseract": {
                    # strings, not ints: every number in the manifest has to be an envelope,
                    # and a major version is a label here, not a measurement
                    "supported_majors": [str(m) for m in const.TESSERACT_SUPPORTED_MAJORS],
                    "tested_versions": list(const.TESSERACT_TESTED),
                    "note": (const.TESSERACT_SUPPORTED_RULE + ". " +
                             const.TESSERACT_REFUSAL_NOTE),
                    "checked_at_runtime": True,

                },
            },
        },
        "model_resolution": {
            "order": ["caller_path", "environment", "packaged_beside_package",
                      "system_install"],
            "note": "the copy the app ships wins over a system install: a machine "
                    "with an old system tesseract and no Arabic model must not read "
                    "Arabic with the wrong thing. Every run names the binary and the "
                    "tessdata it used, in routing.chosen",
        },
        "licence": dict(const.LICENCE),
        "providers": [dict(row) for row in const.PROVIDERS],
        "python_dependencies": {
            "file": "requirements.txt",
            "packages": [dict(row) for row in const.PYTHON_DEPENDENCIES],
            "note": "none of these is bundled: without them the package cannot be "
                    "imported, so an app installs them before it reads this "
                    "manifest, with pip install -r requirements.txt, which ships "
                    "beside it",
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
        # where this engine keeps the table of numbers it publishes, and how that
        # table was constructed. Without it a gate cannot build a table the engine
        # did not measure, so it cannot tell whether a foreign table is honoured or
        # ignored - it can only skip, and a skip and a pass look the same.
        "measurement_table": {
            "path": "ocr_engine/measurements.json",
            "kind": "packaged",
            # NOTHING ABOUT THIS PROCESS GOES IN HERE. This block describes the RECORD:
            # the table that ships, and the installation that took its numbers. A process
            # that cannot identify its own binary has not lost the record's identity, so
            # its inability belongs in the answer's own identity (see "build_identity"
            # below), not in a field a consumer reads as a statement about the record.
            # Writing it here is what turned the gate's c26 red on a runner whose only
            # fault was a missing binary: the record stopped describing itself.
            # the pointer a gate rewrites to a build no host recognises, so it can
            # hand the engine a table it did not measure and see what it does with it
            "build_pointer": "/build/identity",
            "note": "the table ships inside the package and is rebuilt from reports/ "
                    "by tools/build_quality_records.py, which writes the same bytes "
                    "for the same reports; every row names the installation that took "
                    "its numbers (measured_on) and what those numbers are evidence of "
                    "(status), and a row whose installation is not this one is "
                    "published as not_measured_here rather than as a number; the "
                    "top-level re_stamped block says which rows were re-stamped from an "
                    "earlier naming rule rather than re-measured",
        },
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
                          + [{"field": f"languages[{index}].obtain",
                              "reason": f"{row['name']} ships inside the package, so "
                                        f"there is nothing to download and obtain is "
                                        f"null"}
                             for index, row in enumerate(const.LANGUAGES)
                             if row.get("shipped")],
        "entry": {"module": "ocr_engine", "factory": "create_engine"},
        "expiry_rule": "90 days or an engine version change, whichever comes first",
        "cost_rule": COST_RULE,
        "min_samples": min_samples(),
        "streaming": False,
        "translates": False,
        "cancellation": {**CANCELLATION, "worst_case_ms": _worst_case()},
    }


def _quality_record(tag: str) -> dict:
    """The facts an app renders a sentence from. The words are the app's.

    The headline is the worst error measured, not the median: a median of four
    reads reported 0.0 for a language whose outlined text was a quarter wrong.
    Raw and normalised sit side by side, because normalising folds away exactly
    the errors some scripts actually make."""
    record_id = f"quality.read.named.{tag}"
    try:
        rec = measurements.record(record_id)
    except KeyError:
        # A declared language with no quality record in this package (hi/id/ms
        # synthetic CER measured outside it, ur failed) says so, instead of
        # crashing the whole capability answer or borrowing another language.
        # Those rows are proven false and offered for nothing, and the read
        # path refuses them; proven means evidence ships in this package.
        return {"measured": False}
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
            # a sentence naming what was measured, in the field the closed list
            # reserves for exactly that; "what_was_read" was a field name the list
            # does not know, so the sentence was a finding rather than a record
            "sample": "two pages of this language's own text, several lines each, "
                      "four conditions"}


def _language_rows() -> list:
    rows = []
    for row in const.LANGUAGES:
        tag = row["tag"]
        rows.append({
            "quality_facts": _quality_record(tag),
            "tag": tag,
            "name": row["name"],
            "proven": bool(row.get("proven", True)),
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
            "quality": _quality_or_none(tag),
            # the number that could have caught the failure, beside the one that reads
            # best: normalised CER is blind to text the model never produced, so the
            # worst raw reading ships with it rather than only in a report
            "quality_raw": _raw_or_none(tag),
            # format and intent come from the row: the table is the claim, and a
            # cost row that names a different (format, intent) than the row that
            # measured it cannot be joined to it by anything
            "costs": _costs_or_empty(tag),
        })
    return rows


def _quality_or_none(tag: str):
    try:
        return _quality(tag)
    except KeyError:
        return None


def _raw_or_none(tag: str):
    try:
        return measurements.raw_envelope(f"quality.read.named.{tag}")
    except KeyError:
        return None


def _costs_or_empty(tag: str) -> list:
    try:
        return [measurements.cost_row(
            f"cost.read.named.{tag}", operation="read", codecs=None,
            note=f"median of the {tag} reads on this machine")]
    except KeyError:
        return []


def _quality(tag: str) -> dict:
    """The quality envelope for one language, with what it is a measurement OF.

    A zero-width range is not published: two rendered strings that both read perfectly
    give low == high, and a range of 0.0 to 0.0 reads as a measurement of perfection
    rather than as two samples that could not tell a good reader from a perfect one. The
    reads and the corpus travel with the number so a reader can see the sample."""
    envelope = measurements.measured_envelope(f"quality.read.named.{tag}", with_range=True)
    span = envelope.get("range") or {}
    if span and span.get("low") == span.get("high"):
        envelope.pop("range")
        # a CODE, not a sentence: the closed list is where prose lives, and a field that
        # carries a record carries a record. The reason a reader needs is that no spread
        # was measured, which is what the code says.
        envelope["range_withheld"] = "no_spread"
    record = measurements.record(f"quality.read.named.{tag}")
    # THE CORPUS IS READ FROM THE RECORD, NOT ASSERTED BESIDE IT. These were literals - two
    # pages, four conditions - while the record carried the reads and the per-condition
    # values: a document describing a corpus it does not read is how the design section went
    # stale about the bench it was describing. conditions and pages are derived here, and a
    # record that cannot produce them says so rather than borrowing the literals.
    conditions = sorted((record.get("conditions") or {}).keys())
    per_condition = record.get("reads_per_condition")
    reads = record["n"]
    pages = (reads // (len(conditions) * per_condition)
             if conditions and per_condition else None)
    envelope["sample"] = {
        "reads": reads,
        "reads_per_condition": per_condition,
        "pages": pages,
        "conditions": conditions,
        "source_kind": "rendered_page",
    }
    if pages is None or not conditions:
        envelope["sample"]["derivation"] = "corpus_unavailable_from_the_record"
    return envelope


def _model_present(model: str) -> bool:
    """Whether this machine can read the language right now: the models named by
    the language row, each one present in the tessdata that would be used."""
    from .tesseract import Tesseract
    try:
        installed = Tesseract().available_langs()
    except Exception:
        return False
    return all(part in installed for part in str(model).split("+"))


# what the guard observed, not the cause it cannot see: on a false refusal a firewall
# that drops the address the probe tries is the likelier story, and this sentence is
# the one the app quotes to a person
LIVE_REFUSAL = ("live_probe_local_only: the network could not be reached from here; "
                "a firewall that drops the address this probe tries looks the same as "
                "no network. Ask again with live=False for the snapshot: it needs no "
                "network, and it is current as of the measurements in this package")


def _require_network() -> None:
    """Refuse a live answer when the network is blocked.

    CONTRACT.md section 2, "live_volatile is required, and an empty list is a claim" -
    the paragraph on what the check states - and live-rule.md rule 3: with no network, live=True either
    answers live:false or fails with a named code. Answering live:false would tell the
    app that OCR is unavailable while every binary it needs is installed, so this
    raises instead. The check lives here, in the probe, rather than at the engine's
    entry point, so that every caller of the capability answer inherits it - a rule
    enforced at one entry point is the shape that keeps turning into a second copy.
    """
    import socket

    # The cheapest call the conformance gate blocks, bounded so that an offline app
    # pays a fraction of a second rather than seconds. There is no call that tells
    # "this process may not use the network" apart from "this network blocks the one
    # address I happened to try": a firewall that drops this address gives a false
    # refusal, which costs freshness and not function because the caller falls back to
    # live=False. That residual is written down in AUDIT.md rather than papered over.
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=0.25).close()
    except OSError:
        from .errors import OcrEngineError
        raise OcrEngineError(LIVE_REFUSAL) from None


def _live_probe() -> dict:
    """What is on this machine right now: live means probed, not remembered."""
    import shutil

    from .tesseract import Tesseract

    probe = {"tesseract": None, "models": [], "pdfium": False, "ffmpeg": None,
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


def _installation_identity():
    """This process's installation digest, or None when it cannot be named."""
    from .identity import installation
    return installation().get("identity")


def _build_reason() -> str:
    """The token that says why the identity cannot be named, or "" when it can."""
    from .identity import installation
    return str(installation().get("build_identity_reason") or "")


def _stamp_published_numbers(answer: dict) -> None:
    """Every measured number in the answer names the installation that measured it.

    This is one pass rather than a field at each call site, because the rule is about
    every object and a rule applied where someone remembered is the defect this project
    keeps finding: the cost rows carried measured_on while the quality figure beside them
    did not. The identity comes from the record the number cites, and where a number
    cites no record - a sample count, a reads count - from the installation this package
    names for itself, because that is the installation that took it.
    """
    from . import measurements as _m
    fallback = _m.document_identity()

    def visit(node):
        if isinstance(node, dict):
            if node.get("basis") == "measured" and "value" in node and not node.get("measured_on"):
                ref = node.get("sample_ref")
                stamp = None
                if isinstance(ref, str) and ref.startswith("file:") and "#" in ref:
                    try:
                        stamp = _m.stamp_of(_m.record(ref.split("#", 1)[1]))
                    except KeyError:
                        stamp = None
                node["measured_on"] = {
                    "identity_sha256": stamp or fallback,
                    "tesseract": str(((_m._document().get("build") or {})
                                      .get("tesseract") or {}).get("version") or ""),
                }
            for value in node.values():
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    visit(answer)


def capabilities(state, live: bool = False) -> dict:
    if live:
        _require_network()
    costs = [
        measurements.cost_row(
            "cost.read.named", operation="read",
            codecs=None,
            note="one pass with the language the caller chose; codecs is null on "
                 "this row because a picture is not a stream"),
        measurements.cost_row(
            "cost.read.auto", operation="read",
            codecs=None,
            note="four models: ara, eng, jpn, kor; a broad pass over them, then a "
                 "focused pass on the script that won; it still confuses languages "
                 "that share an alphabet; codecs is null because a picture is not a "
                 "stream"),
        measurements.cost_row(
            "cost.read.pdf_page", operation="read",
            codecs=None,
            note="200 dpi; one page rendered at that resolution, then read like an "
                 "image; codecs is null because a page is not a stream",
            unit="ms per page"),
        measurements.cost_row(
            "cost.read.video_10s", operation="read",
            codecs={"video": "h264"},
            note="a ten-second clip sampled at the stated rate, every frame read "
                 "whole; auto mode costs what the image auto row costs per frame",
            unit="ms per 10 s"),
        measurements.cost_row(
            "cost.read.video_10s_band", operation="read",
            codecs={"video": "h264"},
            note="the same clip read only in the bottom quarter of each frame",
            unit="ms per 10 s"),
        measurements.cost_row(
            "cost.read.video_10s_full_parallel", operation="read",
            codecs={"video": "h264"},
            note="the same frames, read two at a time; the result is unchanged",
            unit="ms per 10 s"),
        measurements.cost_row(
            "cost.read.video_10s_band_parallel", operation="read",
            codecs={"video": "h264"},
            note="the same band frames, read two at a time",
            unit="ms per 10 s"),
    ]
    languages = _language_rows()
    # A language cost row that cannot be published here keeps its three cost members
    # present and null, and this document then has to explain them: c04 fails a null
    # with no entry, and c24 fails an entry naming a path that still carries a value.
    # So the entries are emitted only in the state that makes them true - every
    # language cost row withheld - and never on a machine where they are measured.
    withheld_language_costs = all(
        (row["costs"][0].get("cost_state") == "not_measured_here")
        for row in languages if row.get("costs"))
    unmeasured_languages = [row["tag"] for row in languages
                            if row.get("quality") is None]
    withheld_costs = bool(costs) and all(
        row.get("cost_state") == "not_measured_here"
        for row in costs if isinstance(row, dict))
    # a list of records, not a mapping of sentences to sentences: the closed list
    # allows prose in a field named reason, and a dict key is a field name, so the
    # sentence was a finding wherever it sat under a key of its own
    costs_not_measured = [
        {"code": "pdf_page_render",
         "reason": "page rendering is timed inside the PDF read; it is never timed "
                   "on its own"},
        {"code": "video_per_language",
         "reason": "video cost is not measured per language; the row above is one "
                   "clip in auto mode",
         "languages": ["ar", "fr", "de", "tr", "es", "ko", "ja", "zh-Hans"]},
        {"code": "ffmpeg_decode",
         "reason": "included in the frame cost, never timed on its own"},
        {"code": "writer",
         "reason": "file writing is below the measurement noise",
         "formats": ["txt", "json", "srt", "vtt"]},
    ]
    # A withheld cost row is a cost this installation does not price, and the gate
    # reads a declared absence out of this list: c06 exempts a row that says
    # not_measured_here only when this document also names the row's operation. It
    # is emitted only in the state that makes it true - every cost row withheld,
    # which is what happens on a machine that cannot name the installation it would
    # have measured on (an archive unpacked without a tesseract binary beside it).
    # The rows themselves still carry no cost, tolerance or samples, so nothing here
    # publishes a number this machine did not take.
    if unmeasured_languages:
        costs_not_measured.append({
            "code": "language_cost_not_measured",
            "reason": "no quality or cost record for these declared languages "
                      "ships in this package yet, so their rows publish no "
                      "quality number and no cost row",
            "languages": unmeasured_languages,
        })
    if withheld_costs:
        costs_not_measured.append({
            "code": "cost_table_not_measured_here",
            "operation": "read",
            "reason": "no cost row is published here: the table was measured on "
                      "another installation, and a number from another machine is "
                      "not this machine's number, so every cost row declares "
                      "cost_state not_measured_here and carries no cost, tolerance "
                      "or samples",
        })
    answer = {
        "contract_version": const.CONTRACT_VERSION,
        "engine": engine_id(),
        "version": version(),
        # no timestamp: the live check compares two capability answers, and an answer
        # that changes on every call cannot be compared with another one. When the
        # catalogue was probed lives in measurements.json as catalogue.fetched_at.
        "live": bool(live),
        **({"live_probe": _live_probe()} if live else {}),
        "operations": [
            {"id": "read", "available": True, "reason": None},
        ],
        "languages": languages,
        "frame_region": {
            "default": const.DEFAULT_FRAME_REGION,
            "values": [
                {"id": "full",
                 "purpose": dict(const.FRAME_REGIONS)["full"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s", "ms per 10 s", with_range=True,
                     host=False)},
                {"id": "subtitle_band",
                 "purpose": dict(const.FRAME_REGIONS)["subtitle_band"],
                 "cost": measurements.measured_envelope(
                     "cost.read.video_10s_band", "ms per 10 s",
                     with_range=True, host=False)},
            ],
            "max_parallel": envelope.policy(
                const.MAX_PARALLEL, "workers", rule=const.MAX_PARALLEL_RULE),
            # the ratio the two measured rows actually show, computed from them. This field
            # published value 2, unit "workers", basis policy, derived_from the max-parallel
            # rule - a name stating a measured ratio and a value that never computed one,
            # while the two rows that measure it sat beside it in the same document. A field
            # called gain carrying a worker count is a check that reads as a pass.
            # A RATIO IS DERIVED, NOT MEASURED, AND IT NAMES BOTH ROWS IT DIVIDES. It used
            # to carry one sample_ref - the two-worker row - so a join on that ref found one
            # operand and never the ratio, and the other operand was named only inside a
            # sentence. derived_from names both, which is the only shape in which a reader
            # can recompute the number from what it points at.
            "parallel_time_ratio": envelope.derived(
                round(measurements.median("cost.read.video_10s_full_parallel")
                      / measurements.median("cost.read.video_10s"), 3),
                "ratio",
                derived_from=[measurements.sample_ref("cost.read.video_10s_full_parallel"),
                              measurements.sample_ref("cost.read.video_10s")],
                at=measurements.record("cost.read.video_10s_full_parallel")["recorded_at"],
                days=90
                if measurements.measured_by_this_engine(
                    measurements.record("cost.read.video_10s_full_parallel")) else 0),
            "note": "two workers read the same frames in the same order and the same "
                    "result, in 0.62 of the time on this machine, measured: whole "
                    "frame 20150 ms with one worker and 12519 ms with two",
        },
        # the ANSWER's own identity, which is where a fact about this process belongs:
        # the installation this run can name, or null with a token saying why it cannot.
        # A consumer reads this to know what it is talking to; the record's fields are
        # not the place for it, because the record describes itself and this describes
        # the process in front of it.
        "build_identity": {
            "identity": _installation_identity(),
            # the token exists only when there is something to say: a null with no
            # not_applicable entry is a field that "does not apply" carrying no
            # explanation, which c04 refuses, and it would be a worse answer than
            # saying nothing at all about a process that CAN name its binary
            **({"build_identity_reason": _build_reason()} if _build_reason() else {}),
        },
        "costs": costs,
        "costs_not_measured": costs_not_measured,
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
        "cancellation": {**CANCELLATION, "worst_case_ms": _worst_case()},
        "refresh_after": envelope.derived(
            90, "days", derived_from=["the envelope expiry rule"]),
        "not_applicable": [dict(row) for row in NOT_APPLICABLE_CAPABILITIES]
                          + [{"field": f"languages[{index}].{field}",
                              "reason": "this declared language has no quality "
                                        "record in this package yet, so no "
                                        "quality number is published for it"}
                             for index, row in enumerate(languages)
                             if row.get("quality") is None
                             for field in ("quality", "quality_raw")]
                          + ([{"field": "languages[].costs[].cost",
                               "reason": "no language cost row is published here: the "
                                         "table was measured on another installation, "
                                         "and a number from another machine is not "
                                         "this machine's number"},
                              {"field": "languages[].costs[].tolerance",
                               "reason": "a tolerance bounds the spread of samples "
                                         "measured here, and these rows carry none"},
                              {"field": "languages[].costs[].samples",
                               "reason": "no sample was taken on this installation, so "
                                         "these rows carry no sample set"}]
                             if withheld_language_costs else [])
                          + ([{"field": "costs[].cost",
                               "reason": "no cost row is published here: the table was "
                                         "measured on another installation, and a number "
                                         "from another machine is not this machine's"},
                              {"field": "costs[].tolerance",
                               "reason": "a tolerance bounds the spread of samples "
                                         "measured here, and these rows carry none"},
                              {"field": "costs[].samples",
                               "reason": "no sample was taken on this installation, so "
                                         "these rows carry no sample set"}]
                             if withheld_costs else [])
                          + ([{"field": "build_identity.identity",
                               "reason": "this process cannot name the installation it "
                                         "reads with, so the answer says so in "
                                         "build_identity_reason and the identity is null: "
                                         + (_build_reason() or "no reason recorded")}]
                             if _installation_identity() is None else []),
        "cost_rule": COST_RULE,
        "min_samples": min_samples(),
    }
    _stamp_published_numbers(answer)
    return answer
