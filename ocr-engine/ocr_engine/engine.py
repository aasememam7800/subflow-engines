"""The one run call, and the factory the manifest names.

Two paths are real: a single image, and a PDF page by page. Each one is read into
two files, and each file is read back and parsed before it is called verified.
Video and the languages beyond the ones measured still say so with a named error
rather than pretending; nothing here guesses a state location or invents a cost
sample.
"""
from __future__ import annotations

import hashlib
import itertools
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

from . import const, docs, envelope
from .errors import (BadJob, Cancelled, ImageTooLargeError, OcrEngineError,
                     StateUnwritableError)
from .imageops import load_frames, load_image
from .layout import frames_to_cues
from .pdf import PdfError, PdfiumMissing, page_count, render_pages
from .pipeline import OcrConfig, Reader
from .tesseract import TesseractError
from .state import StateStore
from .video import (FfmpegMissing, NoVideoStream, UndecodableVideo, VideoError,
                    probe, sample_frames)
from .workdir import work_directory

# The formats the manifest admits, and the bytes that prove one is really there.
MAGIC = (
    ("png", (b"\x89PNG\r\n\x1a\n",)),
    ("jpeg", (b"\xff\xd8\xff",)),
    ("gif", (b"GIF87a", b"GIF89a")),
    ("bmp", (b"BM",)),
    ("tiff", (b"II*\x00", b"MM\x00*")),
    ("pdf", (b"%PDF-",)),
    ("mkv", (b"\x1a\x45\xdf\xa3",)),
)
SUFFIX_FORMAT = {
    ".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp",
    ".tif": "tiff", ".tiff": "tiff", ".bmp": "bmp", ".gif": "gif", ".pdf": "pdf",
}
IMAGE_FORMATS = ("png", "jpeg", "webp", "tiff", "bmp", "gif")
VIDEO_FORMATS = ("mp4", "mov", "mkv", "webm", "avi")
ACCEPTED = IMAGE_FORMATS + ("pdf",) + VIDEO_FORMATS
# Named so the refusal says what it is, not just that it failed.
OTHER_KINDS = {
    ".wav": "audio", ".mp3": "audio", ".flac": "audio",
    ".txt": "text", ".json": "text", ".csv": "text",
}


def _head(path: str, count: int = 32) -> bytes:
    with open(path, "rb") as handle:
        return handle.read(count)


def sniff_format(path: str) -> str | None:
    """The format the bytes are, or None. Never asks a library to guess."""
    try:
        head = _head(path)
    except OSError:
        return None
    for name, signatures in MAGIC:
        if any(head.startswith(sig) for sig in signatures):
            return name
    if head[:4] == b"RIFF":
        # RIFF carries pictures, sound and video: the form type decides which
        return {b"WEBP": "webp", b"AVI ": "avi"}.get(head[8:12])
    if head[4:8] == b"ftyp":
        return "mov" if head[8:12] in (b"qt  ", b"moov") else "mp4"
    return None


def tesseract_error_code(exc: Exception) -> str:
    """One condition, one code, on every input kind.

    The same missing configs/ returned model_missing on the video path and
    tesseract_missing on the page path: the binary was there, the models were
    there, and neither code named the thing that was missing. A caller that has to
    know which input kind failed, to learn what is missing, has been told the wrong
    thing.
    """
    # the raise site knows which machine fact it saw; ask it before guessing from
    # the text, because a guess is how a present-and-failing binary was reported as
    # a missing one
    carried = getattr(exc, "code", None)
    if carried:
        return carried
    lowered = str(exc).lower()
    if "outside the supported range" in lowered:
        return "tesseract_version_unsupported"
    if "could not be read" in lowered:
        return "model_missing"
    if "configs" in lowered:
        return "model_missing"
    if "did not load" in lowered:
        return "language_not_loaded"
    if "format" in lowered:
        return "model_version_mismatch"
    return "tesseract_missing"


class OcrEngine:
    id = const.ID

    def __init__(self, state_path: str | None = None, store: str | None = None):
        self.state = StateStore(state_path, store)

    # -- documents -------------------------------------------------------
    def manifest(self) -> dict:
        return docs.manifest()

    def build_manifest(self) -> dict:
        """The same document, regenerated. The gate compares the two."""
        return docs.manifest()

    def capabilities(self, live: bool = False) -> dict:
        # the guard lives in docs.capabilities and in the probe itself, so a caller
        # of the module function gets the same rule as a caller of the engine
        return docs.capabilities(self.state, live=live)

    # -- the run ---------------------------------------------------------
    def run(self, job: dict, progress=None, cancel=None) -> dict:
        started = time.monotonic()
        job = dict(job or {})
        # looked at before the work, not after it: a store that vanished has lost
        # costs, settings and history, and the result has to say so
        if not os.path.isdir(self.state.root):
            self.state.recreated = True
        job_id = str(job.get("job_id") or "job")
        operation = job.get("operation")
        options = job.get("options") if isinstance(job.get("options"), dict) else {}
        result = {
            "contract_version": const.CONTRACT_VERSION,
            "job_id": job_id,
            "engine": docs.engine_id(),
            "operation": operation,
            "status": "failed",
            "outputs": [],
            "metrics": {},
            "warnings": [],
            "errors": [],
            "report": None,
            "recognition_verified": False,
            "not_applicable": [
                {"field": "recognition_verified",
                 "reason": "no recogniser can verify its own reading: this engine "
                           "checks the file it wrote, and reports what it can about "
                           "the reading as warnings (dropped lines, low confidence, "
                           "no text found, numerals unreliable)"},
                {"field": "report",
                 "reason": "this engine returns its decision in status, outputs and "
                           "errors; it produces no separate decision document"},
            ],
            "routing": {
                "engine_id": docs.engine_id(),
                "eligible": True,
                "basis": "the only engine that reads text out of pictures and PDF "
                         "pages",
            },
        }

        def emit(stage: str, done: int, total: int, detail: str) -> None:
            if callable(progress):
                progress({"job_id": job_id, "stage": stage, "done": done,
                          "total": total,
                          "fraction": round(done / total, 3) if total else 0.0,
                          "detail": detail})

        try:
            emit("prepare", 0, 1, "checking the job")
            if callable(cancel) and cancel():
                result["status"] = "cancelled"
                result["errors"] = [{"code": "cancelled",
                                     "detail": "cancelled before the read started"}]
            elif operation not in docs.operations():
                result["errors"] = [{
                    "code": "bad_job",
                    "detail": f"operation {operation!r} is not one of "
                              f"{list(docs.operations())}"}]
            else:
                self._read(job_id, job, options, result, emit, cancel)
        except Cancelled as exc:
            # the read was asked to stop and it stopped: a stopped job is not a
            # failed one, and the app branches on this status
            result["status"] = "cancelled"
            result["errors"] = [exc.as_error()]
        except OcrEngineError as exc:
            result["status"] = "failed"
            result["errors"] = [exc.as_error()]
        except OSError as exc:
            # a machine fault reported as an engine fault: a read-only state
            # directory arrives here as PermissionError, and a caller needs the code
            # that names the machine
            # containment, not a substring: the temp work directory lives inside the
            # state store and its name happens to start with the store's path, so
            # "state in str(exc)" matched by accident and would stop matching if the
            # prefix were renamed. The failing path is resolved and compared.
            where = getattr(exc, "filename", None)
            code = "internal_error"
            if where:
                # os.path, not pathlib: this module imports os and never Path, and
                # the NameError from reaching for it escaped run() as a traceback -
                # the very thing this clause exists to prevent
                store = os.path.realpath(self.state.root)
                failing = os.path.realpath(str(where))
                if failing == store or failing.startswith(store + os.sep):
                    code = "state_unwritable"
            result["status"] = "failed"
            result["errors"] = [{"code": code,
                                 "detail": f"{type(exc).__name__}: {exc}"}]
        except Exception as exc:  # nothing escapes the contract as an exception
            result["status"] = "failed"
            result["errors"] = [{"code": "internal_error",
                                 "detail": f"{type(exc).__name__}: {exc}"}]
        finally:
            result["metrics"] = _metrics(started, result)
            try:
                self._record(job_id, operation, result["status"], result["errors"])
            except (StateUnwritableError, OSError) as exc:
                # this module's first line says nothing the contract covers escapes
                # as an exception, and recording the job is inside the contract: a
                # read-only jobs.jsonl raised straight out of run() and the app got a
                # traceback where it expects a result. The record is lost either way;
                # the result now says which machine fault lost it.
                detail = (exc.detail if isinstance(exc, StateUnwritableError)
                          else f"the state directory {self.state.root} cannot be "
                               f"written: {exc}")
                result["status"] = "failed"
                result["errors"] = list(result["errors"]) + [
                    {"code": "state_unwritable", "detail": detail}]
            emit("done", 1, 1, "finished")
        return result

    # -- the reading path -------------------------------------------------
    def _read(self, job_id, job, options, result, emit, cancel) -> None:
        source = _source_of(job)
        if not source:
            result["errors"] = [{"code": "bad_job",
                                 "detail": "no input path was given for a read"}]
            return
        if not os.path.isfile(source):
            result["errors"] = [{"code": "bad_job",
                                 "detail": f"no file at {source!r}"}]
            return

        suffix = os.path.splitext(source)[1].lower()
        # a file the process cannot open was reported as "not an input this engine
        # reads", which is a machine fault told as a fact about the document
        try:
            with open(source, "rb") as handle:
                handle.read(1)
        except OSError as exc:
            result["errors"] = [{
                "code": "input_unreadable",
                "detail": f"{os.path.basename(source)!r} cannot be read by this "
                          f"process: {exc}. That is a fact about the machine or the "
                          f"permissions, not about the file's format"}]
            return
        found = sniff_format(source)
        if found not in ACCEPTED:
            kind = OTHER_KINDS.get(suffix, "unknown")
            detail = (f"{os.path.basename(source)!r} is not an input this engine "
                      f"reads: the bytes are {found or 'none of the accepted formats'}"
                      f" and the name ends {suffix or 'in nothing'}")
            if kind != "unknown":
                detail += (f"; {kind} input is not implemented yet, so the read "
                           f"stopped here instead of handing the file to a library")
            result["errors"] = [{"code": "unsupported_input",
                                 "detail": detail + ". Accepted: " + ", ".join(ACCEPTED)}]
            return

        tag, model = _language(options.get("lang"))
        if model is None:
            result["errors"] = [{
                "code": "unsupported_language",
                "detail": f"language {tag!r} is not one this engine declares: "
                          + ", ".join(row["tag"] for row in const.LANGUAGES)}]
            return
        unoffered = _unoffered_language(tag)
        if unoffered:
            # Declared is not offered. ur failed every Nastaliq measurement and
            # hi/id/ms have no quality or cost evidence in this package; all
            # four are declared so the pinned download and the reason stay
            # visible, and the read path refuses them even when the model file
            # is present, instead of returning a confident reading with no flag.
            result["errors"] = [{
                "code": "unsupported_language",
                "detail": f"language {unoffered!r} is declared but not offered: "
                          "proven is false and offered_for is empty, so this "
                          "engine will not read it until quality and cost "
                          "evidence ships in the package and it is offered. "
                          "Offered: " + ", ".join(
                              row["tag"] for row in const.LANGUAGES
                              if row.get("offered_for"))}]
            return

        size_mb = os.path.getsize(source) / 1_000_000
        if size_mb > const.MAX_FILE_MB:
            result["errors"] = [{
                "code": "input_too_large",
                "detail": f"{os.path.basename(source)!r} is {size_mb:.1f} MB and one "
                          f"job may not exceed {const.MAX_FILE_MB} MB"}]
            return

        asked_region = options.get("frame_region")
        region = str(asked_region or const.DEFAULT_FRAME_REGION)
        band = tuple(options["band"]) if options.get("band") else None
        if band is None and asked_region == "subtitle_band" and found not in VIDEO_FORMATS:
            # a caller who asks for the band on a picture gets the band: the crop
            # used to be taken only on the video path, so an image read returned
            # text from outside the area that was asked for
            band = ("bottom", const.SUBTITLE_BAND)
        config = OcrConfig(lang=model, band=band, tessdata=options.get("tessdata"),
                           binary=options.get("tesseract"),
                           min_conf=float(options.get("min_conf") or 40.0),
                           psm=int(options.get("psm") or 0),
                           region=tuple(options["region"]) if options.get("region") else None,
                           deskew=not options.get("no_deskew"),
                           upscale=not options.get("no_upscale"),
                           temp_dir=self.state.dir, cancel=cancel)
        video = None
        if found in VIDEO_FORMATS:
            if region == "subtitle_band":
                config.band = ("bottom", const.SUBTITLE_BAND)
            video = self._read_video(source, options, tag, config, region, emit,
                                     cancel, result)
            if video is None:
                return
            pages, cues, info, timestamps = video
            # what was due, from the duration and the rate: a verification built
            # from what was read cannot fail, and this one could not see 6 of 100
            # frames go missing
            total = int(info.get("frames_due") or len(pages))
            expect = {"frames": total}
            shortfall = total - len(pages)
            if shortfall > 1:
                result["errors"].append({
                    "code": "frames_missing",
                    "detail": f"{shortfall} of {total} frames were not read: the video "
                              f"track is {info.get('video_seconds')} s at "
                              f"{info.get('fps')} frames a second and {len(pages)} "
                              f"frames came back"})
            elif shortfall == 1:
                # a container's audio track is often longer than its video, and a
                # ceiling on that longer duration overcounts by one frame; one
                # frame is a rounding difference, not a lost page of the film
                result["warnings"].append({
                    "code": "frames_short_by_one",
                    "detail": f"{total} frames were due from the video track's "
                              f"duration and {len(pages)} came back: a one-frame "
                              f"rounding difference at the end of the clip"})
                # the tolerance has to reach the verification too: expect was set
                # to the count the duration asked for, so the readback compared a
                # document of total-1 frames against total, failed, and deleted the
                # outputs of a read the code had just decided to accept
                expect = {"frames": len(pages)}
        elif found == "pdf":
            try:
                total = page_count(source)
            except PdfiumMissing as exc:
                result["errors"] = [{"code": "pdf_renderer_missing",
                                     "detail": str(exc)}]
                return
            except PdfError as exc:
                result["errors"] = [{"code": "pdf_unreadable", "detail": str(exc)}]
                return
            if total < 1:
                result["errors"] = [{"code": "pdf_unreadable",
                                     "detail": f"{os.path.basename(source)!r} has no "
                                               f"pages"}]
                return
            if total > const.MAX_PDF_PAGES:
                result["errors"] = [{
                    "code": "pdf_too_long",
                    "detail": f"{os.path.basename(source)!r} has {total} pages and one "
                              f"job may not exceed {const.MAX_PDF_PAGES}"}]
                return
            pages_of = render_pages(source, dpi=int(options.get("dpi") or 200))
            expect = {"pages": total}
        else:
            total = 1
            try:
                frames = load_frames(source, max_pixels=const.MAX_IMAGE_PIXELS)
            except ImageTooLargeError as exc:
                # the cap was declared and enforced in load_image, which this path
                # never calls: an 11000x10000 page came back ok with no_text_found
                result["errors"] = [exc.as_error()]
                return
            if len(frames) > 1:
                result["warnings"].append({
                    "code": "multi_frame_image",
                    "detail": f"{len(frames)} frames in one image; every frame was "
                              f"read, not only the first"})
            pages_of = list(enumerate(frames))
            # a two-page TIFF used to fail its own verification against a constant
            # of one page and delete both outputs
            expect = {"pages": len(pages_of)}

        pages = []
        cues = []
        failed_pages: list[int] = []
        if video is not None:
            pages, cues, info, timestamps = video
            text = "\n".join(cue.text for cue in cues)
        else:
            emit("read", 0, total, f"reading {os.path.basename(source)} in {tag}")
            try:
                reader = Reader(config)
                reader.tesseract.check_model_major()
                reader.tesseract.check_output_configs()
                reader.tesseract.require_lang(config.lang)
            except TesseractError as exc:
                result["errors"] = [{"code": tesseract_error_code(exc),
                                     "detail": str(exc)}]
                return
            try:
                for index, image in pages_of:
                    if isinstance(image, Exception):
                        failed_pages.append(index + 1)
                        continue
                    if callable(cancel) and cancel():
                        result["status"] = "cancelled"
                        result["errors"] = [{"code": "cancelled",
                                             "detail": f"cancelled after "
                                                       f"{len(pages)} of {total} "
                                                       f"page(s)"}]
                        return
                    pages.append(reader._page(
                        index, image, f"{os.path.basename(source)}#page={index + 1}"))
                    emit("read", len(pages), total,
                         f"page {len(pages)} of {total}: "
                         f"{len(pages[-1].text)} characters")
            except PdfiumMissing as exc:
                result["errors"] = [{"code": "pdf_renderer_missing",
                                     "detail": str(exc)}]
                return
            except PdfError as exc:
                result["errors"] = [{"code": "pdf_unreadable", "detail": str(exc)}]
                return
            except Cancelled as exc:
                result["status"] = "cancelled"
                result["errors"] = [{"code": "cancelled",
                                     "detail": f"{exc.detail}; {len(pages)} of "
                                               f"{total} page(s) were read"}]
                return
            except TesseractError as exc:
                result["errors"] = [_tesseract_error(exc)]
                return

            if len(pages) == 1:
                text = pages[0].text
            else:
                text = "\n\n".join(page.text for page in pages if page.text)

        # one character is not a page of text. The guard used to fire only on an
        # empty string, so a page of ink read with the Arabic model came back ok with
        # a single hallucinated glyph and two verified outputs: the app could not
        # tell that nothing had been read, and the user got a document containing "و"
        if pages and any(int(page.meta.get("dropped_lines") or 0) >= 0 for page in pages) \
                and len(text.strip()) < 2 and found in (IMAGE_FORMATS + ("pdf",)):
            ink = any(page.meta.get("skipped") != "no ink" for page in pages)
            if ink:
                result["errors"].append({
                    "code": "no_text_read",
                    "detail": "the page carried ink and the read produced no text. "
                              "This engine cannot tell which of two things happened: "
                              "the picture may hold no text a recogniser can read, or "
                              "the language model used may not be the one the text is "
                              "written in. A different language is worth trying before "
                              "the file is called empty."})
        if failed_pages:
            result["warnings"].append({
                "code": "pdf_pages_failed",
                "detail": "these pages did not render and were not read: "
                          + ", ".join(str(number) for number in failed_pages),
                "pages": failed_pages})
        _warnings(result, pages, text, tag, config)
        store = getattr(self, "state", None)
        if store is not None and getattr(store, "recreated", False):
            result["warnings"].append({
                "code": "state_recreated",
                "detail": "the state directory was missing when this job was "
                          "recorded and was rebuilt empty: measured costs, settings "
                          "and job history from before it vanished are gone"})
            store.recreated = False
        # two halves, and the warning needs both: the read used a model whose
        # numerals are not verified, and the text it produced carries digits. Keyed
        # to the language alone, a page with no digits on it carried the warning and
        # sent the app to check numbers that were not there.
        if _digits_unverified(_read_language(tag, pages), text):
            result["warnings"].append({
                "code": "numerals_unreliable",
                "detail": "this text carries digits and the model that read it does "
                          "not read numerals reliably: Arabic-Indic ١٢٣٤ came back as "
                          "Latin look-alikes in 12 of 12 measured cases. The engine "
                          "cannot tell a digit the page wrote in Latin script from an "
                          "Arabic-Indic one it read as Latin, so every digit in this "
                          "text is unverified.",
                "count": _digit_count(text),
                "sample_ref": "file:ocr_engine/measurements.json#quality.numerals.ar"})
        lines_read = sum(len(page.lines) for page in pages)
        lines_dropped = sum(int(page.meta.get("dropped_lines") or 0) for page in pages)
        repairs = Reader.repairs_of(pages)
        result["repairs"] = repairs
        if repairs:
            # a number the engine rewrote is not a number tesseract read: the app
            # has to be able to say so, so it travels as a field and a warning
            result["warnings"].append({
                "code": "numerals_repaired",
                "detail": f"{len(repairs)} numeral run(s) were rewritten by the "
                          f"engine and confirmed by a second read of the same region",
                "repairs": repairs})
        # a fixed name overwrote the previous job's results and, when a caller
        # read a file named out.json, destroyed its own input
        stem = job_id if job_id not in ("", "job") else "job"
        if _is_reserved_name(stem):
            # CON, NUL, COM1 and friends are devices on Windows: the write goes to
            # the device, the readback returns something that is not the payload, and
            # the job reports a verification failure naming the wrong cause. Checked
            # before the directory is made, so a refused job leaves nothing behind -
            # "no file and no directory" is the claim the refusal makes.
            result["status"] = "failed"
            result["errors"] = [{"code": "job_id_reserved",
                                 "detail": f"the job id {stem!r} names a device on "
                                           f"Windows: choose another id"}]
            return
        # never the current directory: a run with no outputs_dir must not drop
        # files beside the package it happens to be running from
        outputs_dir = job.get("outputs_dir") or os.path.join(self.state.dir, "outputs")
        json_path = os.path.join(outputs_dir, f"{stem}.json")
        text_path = os.path.join(outputs_dir, f"{stem}.txt")
        # the job id is a NAME, not a path: "../../escape" wrote outside the outputs
        # directory, and "/tmp/abs_escape" wrote there because os.path.join discards
        # the first argument when the second is absolute. The containment test runs on
        # the resolved path that is about to be written, not on the pieces joined to
        # make it, because the pieces can be innocent while the result is not.
        for path in (json_path, text_path):
            unsafe = _unsafe_output_path(stem, path, outputs_dir)
            if unsafe:
                result["status"] = "failed"
                result["errors"] = [{"code": "job_id_unsafe", "detail": unsafe}]
                return
            if os.path.abspath(path) == os.path.abspath(source):
                # checked before the directory is made, so a refused job leaves
                # nothing behind; this used to run after makedirs and after the
                # output_exists test, which named the wrong cause
                result["status"] = "failed"
                result["errors"] = [{"code": "output_would_overwrite_input",
                                     "detail": f"the output {path} is the input file"}]
                return
        os.makedirs(outputs_dir, exist_ok=True)
        for path in (json_path, text_path):
            if os.path.exists(path):
                # a second job into the same directory used to replace the first
                # job's results in place; the caller picks another directory or id
                result["status"] = "failed"
                result["errors"] = [{"code": "output_exists",
                                     "detail": f"{path} already exists: give this job "
                                               f"its own outputs_dir or job_id"}]
                return
        if video is not None:
            document = _video_document(job_id, source, found, tag, pages, cues, info,
                                       timestamps, text)
        else:
            document = _document(job_id, source, found, tag, pages, text)
        payloads = [
            ("structured", json_path, "json",
             json.dumps(document, ensure_ascii=False, indent=1) + "\n"),
            ("text", text_path, "txt", text if text.endswith("\n") else text + "\n"),
        ]
        for _kind, path, _fmt, body in payloads:
            try:
                _write(path, body)
            except OSError as exc:
                # a destination that refuses the write is a result, not a traceback:
                # on Windows this is what a held destination, a path past 260
                # characters, or a read-only directory looks like, and the caller
                # needs the code rather than internal_error blaming the engine
                result["status"] = "failed"
                result["errors"] = [{"code": "output_write_failed",
                                     "detail": f"{path}: {exc}"}]
                return
        emit("write", 1, 1, f"wrote {os.path.basename(json_path)} and "
                            f"{os.path.basename(text_path)}")

        # A real engine reads its own files back before it says verified, and the
        # window this opens is the one a corruption test uses.
        time.sleep(0.08)
        emit("verify", 0, len(payloads), "reading both files back")
        for index, (kind, path, fmt, body) in enumerate(payloads, 1):
            verified, readback, error = _verify(path, fmt, body, text, expect)
            result["outputs"].append({
                # contract 1.2: one file per (kind, language) slot, and this engine
                # writes exactly one per kind, so each of them is the slot's primary
                "kind": kind, "path": path, "format": fmt, "primary": True,
                "language": _read_language(tag, pages),
                "size_bytes": os.path.getsize(path)
                if os.path.exists(path) else 0,
                # what this flag establishes: the file on disk is the file this
                # job produced. It says nothing about whether the reading is
                # right, because both sides of the comparison come from the same
                # recognition. The honest name travels beside the old one.
                "verified": verified,
                # exactly what the flag establishes, and nothing more: the file
                # exists, is not empty, decodes or parses, carries the text this
                # job produced, and has the count this job read
                # the count check is only a check where a count is compared. The text
                # file is compared byte for byte and returns before any count is looked
                # at, so it reported unit_count_matches as established without doing the
                # comparison - a check that reads as a pass, in a field the app reads.
                # Where it does not apply it is null with a reason, which is the shape the
                # contract uses for a field that does not apply.
                "checks": [
                    {"id": "exists", "established": os.path.exists(path)},
                    {"id": "non_empty", "established": os.path.getsize(path) > 0
                     if os.path.exists(path) else False},
                    {"id": "decodes_or_parses", "established": verified},
                    {"id": "carries_this_jobs_text", "established": verified},
                    ({"id": "unit_count_matches", "established": verified} if fmt == "json"
                     else {"id": "unit_count_matches", "established": None,
                           "reason": "the text file is compared byte for byte and holds no "
                                     "structure to count: this check does not apply to it"}),
                ],
                "verification_rule": ("the file on disk is the file this job wrote: it "
                                      "exists, is not empty, parses, carries exactly the "
                                      "text this job produced and the page or frame count "
                                      "this job read" if fmt == "json" else
                                      "the file on disk is the file this job wrote: it "
                                      "exists, is not empty, decodes as utf-8 and carries "
                                      "exactly the text this job produced. No count is "
                                      "compared on this file, because there is no structure "
                                      "in it to count"),
                "readback": readback,
            })
            if not verified:
                result["errors"].append({"code": "readback_failed", "detail": error})
            emit("verify", index, len(payloads), readback)

        # the languages the read actually used, not the caller's string: "ara+eng"
        # and "auto" both reach Arabic, and the digit limit applies to the text
        # either way. The old test was str(tag) == "ar", so a combined tag or auto
        # silenced a limit that still applied.
        used_languages = _read_language(tag, pages)
        result["reading"] = {
            "verified": all(o.get("verified") for o in result["outputs"])
                        if result["outputs"] else False,
            "recognition_verified": False,
            "lines_read": lines_read,
            "lines_dropped": lines_dropped,
            "ink_without_text": bool(pages) and not any(p.text.strip() for p in pages),
            "input_units_read": len(pages),
            "input_units_present": total,
            "language_used": {"value": tag,
                              "how": ("chosen"
                                      if str(options.get("lang")
                                             or options.get("language") or "")
                                      not in ("", "auto") else "guessed")},
            "digits_unverified": _digits_unverified(used_languages, text),
            "digits_record": ("file:ocr_engine/measurements.json#quality.numerals.ar"
                              if _digits_unverified(used_languages, text) else None),
        }
        if result["errors"]:
            result["status"] = "failed"
            # a failed job must not leave its partial files under final names where
            # the next reader mistakes them for results
            for _kind, path, _fmt, _body in payloads:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except OSError:
                    pass
            result["outputs"] = []
        else:
            result["status"] = "ok"
            result["routing"]["chosen"] = {"lang": tag, "model": model,
                                           "tesseract": {**_paths_used(config),
                              "version": (info.get("tesseract_version") if video
                                          else reader.tesseract.version)},
                                           **({"frames": len(pages)} if video is not None
                                              else {"pages": len(pages)})}
            result["report"] = None

    # -- video -------------------------------------------------------------
    def _read_video(self, source, options, tag, config, region, emit, cancel,
                    result):
        """Frames out of a video, read one at a time. None means an error was set."""
        name = os.path.basename(source)
        try:
            info = probe(source, options.get("ffmpeg"))
        except VideoError as exc:
            # the code is chosen where the reason is known, not by looking for the
            # word "ffprobe" in a message that carries the file's own name: a file
            # called ffprobe_session.mp4 was reported as a length problem and the
            # same bytes under another name as undecodable
            result["errors"] = [{"code": getattr(exc, "code", "video_undecodable"),
                                 "detail": str(exc)}]
            return None

        duration = info.get("duration")
        if not duration:
            result["errors"] = [{
                "code": "video_length_unknown",
                "detail": f"{name!r} has no readable duration, so the frame budget "
                          f"cannot be applied and the read is refused rather than "
                          f"cut short silently"}]
            return
        if duration > const.MAX_VIDEO_SECONDS:
            result["errors"] = [{
                "code": "video_too_long",
                "detail": f"{name!r} runs {duration:.1f} s and one job may not exceed "
                          f"{const.MAX_VIDEO_SECONDS} s at "
                          f"{const.FRAMES_PER_SECOND:g} frames a second"}]
            return None

        known = dict(const.FRAME_REGIONS)
        if region not in known:
            result["errors"] = [{
                "code": "bad_option",
                "detail": f"frame_region {region!r} is not one of "
                          f"{list(known)}: full reads the whole frame and "
                          f"subtitle_band reads only the bottom quarter"}]
            return None
        fps = float(options.get("fps") or const.FRAMES_PER_SECOND)
        if not 0 < fps <= const.FRAMES_PER_SECOND:
            # a rate the source cannot supply came back as frames_missing, which
            # reads as a lost film rather than as a refused request
            result["errors"] = [{
                "code": "bad_option",
                "detail": f"fps {fps:g} is outside the rate this engine reads at: one "
                          f"job samples at up to {const.FRAMES_PER_SECOND:g} frames a "
                          f"second, and a higher rate asks a source for frames it "
                          f"does not hold"}]
            return None
        budget = int(options.get("max_frames") or const.MAX_FRAMES)
        if budget > const.MAX_FRAMES:
            # a budget the caller can raise without bound is not a limit: the
            # declaration says one job may read MAX_FRAMES frames
            result["errors"] = [{
                "code": "video_too_long",
                "detail": f"max_frames {budget} is above this engine's declared "
                          f"ceiling of {const.MAX_FRAMES} frames: the budget can be "
                          f"lowered for one job, not raised past the limit"}]
            return None
        if budget < 1:
            result["errors"] = [{
                "code": "bad_option",
                "detail": f"max_frames {budget} leaves no frame to read"}]
            return None
        workers = max(1, min(int(options.get("workers") or const.DEFAULT_PARALLEL),
                             const.MAX_PARALLEL))
        window_asked = options.get("frame_window")
        if window_asked is not None:
            # an undocumented option that silently loses frames is worse than no
            # option: a window has to hold every worker plus one, or frames are
            # deleted while they are still being read
            smallest = 2 * workers + 1
            if not isinstance(window_asked, int) or window_asked < smallest:
                result["errors"] = [{
                    "code": "bad_option",
                    "detail": f"frame_window {window_asked!r} is below the smallest "
                              f"safe window for {workers} worker(s), which is "
                              f"{smallest}: a smaller window deletes frames before "
                              f"they are read"}]
                return None
        try:
            reader = Reader(config)
            # the same guards the page path runs: without this, a tessdata with no
            # configs/ read a video as ok with zero cues, which is the original
            # shipping defect alive on one input kind
            reader.tesseract.check_model_major()
            reader.tesseract.check_output_configs()
            reader.tesseract.require_lang(config.lang)
        except TesseractError as exc:
            result["errors"] = [{"code": tesseract_error_code(exc),
                                 "detail": str(exc)}]
            return None
        pages, readings, timestamps_seen = [], [], []
        try:
            with work_directory(prefix="ocr-video-", dir=self.state.dir) as work:
                try:
                    start = options.get("start")
                    window = options.get("duration")
                    frames = None   # streaming: see stream_frames below
                except FfmpegMissing as exc:
                    result["errors"] = [{"code": "ffmpeg_missing",
                                         "detail": str(exc)}]
                    return None
                except NoVideoStream as exc:
                    result["errors"] = [{"code": "no_video_stream",
                                         "detail": str(exc)}]
                    return None
                except (UndecodableVideo, VideoError) as exc:
                    result["errors"] = [{"code": "video_undecodable",
                                         "detail": str(exc)}]
                    return None
                from .video import stream_frames
                pending: list = []

                def window_done():
                    """Wait for every frame of the window that is about to go.

                    Wait, and only wait: the pending list is the consumer's queue of
                    pages not yet appended, and clearing it here threw away the
                    results it had just waited for. That is how a frame at a window
                    boundary went missing while the job reported ok."""
                    for future in list(pending):
                        if hasattr(future, "result"):
                            try:
                                future.result()
                            except Exception:
                                pass

                frame_stream = stream_frames(
                    source, fps=fps, out_dir=work, ffmpeg=options.get("ffmpeg"),
                    start=float(start) if start is not None else None,
                    max_frames=budget + 1,
                    max_seconds=(float(window) if window is not None
                                 else const.MAX_VIDEO_SECONDS),
                    chunk_frames=int(options.get("frame_window")
                                     or const.FRAME_WINDOW),
                    on_window_done=window_done)
                # the total is what the duration says it will be, since the frames
                # are no longer all written before reading starts - and when the
                # caller asks for a window, the window is what the total is about.
                # A duration read is not expected to yield frames from outside its
                # window: the count follows the window, so the readback and the
                # frames_missing check are both about the part of the clip that was
                # asked for.
                clip_seconds = float(info.get("video_duration") or duration)
                video_seconds = (min(clip_seconds, float(window))
                                 if window is not None else clip_seconds)
                total = int(-(-min(video_seconds, const.MAX_VIDEO_SECONDS) * fps // 1))
                if total > budget:
                    # the rule says past the budget the job is refused with
                    # video_too_long; it emitted frames_missing instead, which
                    # blames the film for a limit the engine set
                    result["errors"] = [{
                        "code": "video_too_long",
                        "detail": f"{total} frames are due from {video_seconds:g} s at "
                                  f"{fps:g} frames a second and this job may read "
                                  f"{budget}: ask for a shorter window or raise "
                                  f"max_frames, up to {const.MAX_FRAMES}"}]
                    return None
                emit("read", 0, total, f"reading {total} frame(s) of {name} at "
                                       f"{fps:g} fps in {tag}")
                def read_one(item):
                    index, (timestamp, path) = item
                    page = reader._page(index, load_image(path),
                                        f"{name}#t={timestamp:.2f}s")
                    return index, timestamp, page

                # a bounded window of frames in flight: with the whole clip queued
                # at once, every frame of a long video was decoded and written
                # before a single one was read
                window = max(2, workers * 2)
                stream = enumerate(frame_stream)
                pool = ThreadPoolExecutor(max_workers=workers) if workers > 1 else None
                exhausted = False
                try:
                    while True:
                        while not exhausted and len(pending) < window:
                            try:
                                item = next(stream)
                            except StopIteration:
                                exhausted = True
                                break
                            pending.append(pool.submit(read_one, item) if pool
                                           else read_one(item))
                        if not pending:
                            break
                        head = pending.pop(0)
                        index, timestamp, page = head.result() if pool else head
                        done = len(pages) + 1
                        if callable(cancel) and cancel():
                            result["status"] = "cancelled"
                            result["errors"] = [{
                                "code": "cancelled",
                                "detail": f"cancelled after {done - 1} of {total} "
                                          f"frames"}]
                            return None
                        pages.append(page)
                        readings.append((timestamp, page.text, page.conf))
                        emit("read", done, total,
                             f"frame {index + 1} of {total} at {timestamp:.2f} s: "
                             f"{len(page.text)} characters")
                        timestamps_seen.append(timestamp)
                finally:
                    if pool is not None:
                        # cancel_futures drops the frames that have not started:
                        # without it a cancel still read every queued frame
                        cancelled = callable(cancel) and cancel()
                        pool.shutdown(wait=not cancelled,
                                      cancel_futures=cancelled)
        except Cancelled as exc:
            result["status"] = "cancelled"
            result["errors"] = [{"code": "cancelled",
                                 "detail": f"{exc.detail}; {len(pages)} of {total} "
                                           f"frame(s) were read"}]
            return None
        except TesseractError as exc:
            result["errors"] = [_tesseract_error(exc)]
            return None
        except VideoError as exc:
            result["errors"] = [{"code": "video_undecodable", "detail": str(exc)}]
            return None

        cues = frames_to_cues(readings,
                              min_similarity=float(options.get("min_similarity")
                                                   or 0.90),
                              min_conf=float(options.get("min_cue_conf") or 45.0),
                              min_duration=float(options.get("min_cue_duration")
                                                 or 0.25))
        return (pages, cues, {**info, "fps": fps, "frames": len(pages),
                              # ceil, because the sampler emits a frame at t=0 and
                              # the last partial interval still yields one: this is
                              # the exact count a clip of this length produces
                              "frames_due": int(-(-min(video_seconds,
                                                       const.MAX_VIDEO_SECONDS) * fps // 1)),
                              "video_seconds": round(video_seconds, 3),
                              "frame_region": region, "workers": workers},
                list(timestamps_seen))

    def _record(self, job_id: str, operation, status: str, errors: list) -> None:
        self.state.record_job({"job_id": job_id, "operation": operation,
                               "status": status,
                               "error_codes": [e.get("code") for e in errors]})


# -- documents -------------------------------------------------------------
def _arabic_in(languages) -> bool:
    """True when any of these language tags carries Arabic."""
    parts = {part.strip().lower() for part in str(languages or "").split("+")}
    return bool(parts & {"ar", "ara"})


def _digit_count(text: str) -> int:
    """How many digit characters the read produced.

    str.isdigit, not an ASCII range: Arabic-Indic digits are digits, and the point
    of the count is what the app has to look at."""
    return sum(1 for character in str(text or "") if character.isdigit())


def _digits_unverified(languages, text: str) -> bool:
    """True when the read produced digits and this model's numerals are not verified.

    Two halves and both are needed. Keyed to the language alone, the flag fired on a
    page with no digits at all; keyed to digits alone, it would fire for English,
    whose numerals are measured. The measurement behind it is that Arabic-Indic
    digits come back as Latin look-alikes, so the engine cannot tell which script a
    digit on the page was written in - every digit in an Arabic reading is unverified
    rather than only the ones that arrived in Arabic-Indic form."""
    return _arabic_in(languages) and _digit_count(text) > 0


MODEL_OF_TAG = {row["tag"].lower(): row["model"] for row in const.LANGUAGES}
TAG_CANON = {row["tag"].lower(): row["tag"] for row in const.LANGUAGES}
TAG_OF_MODEL = {}
for _row in const.LANGUAGES:
    # the leading model is the one that names the language; "eng" is English even
    # though Arabic's set carries it as a second model
    TAG_OF_MODEL.setdefault(_row["model"].split("+")[0].lower(), _row["tag"])


def _paths_used(config) -> dict:
    """Which binary and which tessdata the read actually used."""
    from .tesseract import find_binary, find_tessdata
    try:
        from .tesseract import resolve_tessdata
        found = find_tessdata(config.tessdata)
        record = resolve_tessdata(found, getattr(config, "temp_dir", None))
        return {"binary": find_binary(config.binary), "tessdata": record}
    except Exception as exc:
        return {"error": str(exc)}


def _tesseract_error(exc: Exception) -> dict:
    """A missing model and a broken binary are different failures with names: an
    app has to tell "download the model" from "the recogniser broke"."""
    text = str(exc)
    lowered = text.lower()
    # a language that did not load is its own failure: "download the model" and
    # "the model is here and the binary would not load it" are different problems
    # with different fixes, and the second is the Windows path defect
    if "could not be read" in lowered:
        # a model file the filesystem refuses: the binary is present, so this is a
        # model problem, and the manifest defines model_missing for exactly that
        return {"code": "model_missing", "detail": text}
    if "did not load" in lowered:
        return {"code": "language_not_loaded", "detail": text}
    if ("not installed" in lowered or "traineddata" in lowered
            or "failed to load" in lowered or "model" in lowered
            or "language(s)" in lowered):
        return {"code": "model_missing", "detail": text}
    return {"code": "tesseract_failed", "detail": text}


def _warnings(result: dict, pages, text: str, tag: str, config) -> None:
    """What the reading itself is unsure about, so verified cannot stand alone."""
    dropped = sum(int(page.meta.get("dropped_lines") or 0) for page in pages)
    if dropped:
        result["warnings"].append({
            "code": "lines_below_confidence",
            "detail": f"{dropped} line(s) fell below the "
                       f"{config.min_conf:g} confidence floor and are not in the text",
            "count": dropped})
    if not text.strip():
        result["warnings"].append({
            "code": "no_text_found",
            "detail": "the input was read and no line survived: either it carries no "
                       "text, or its text fell below the confidence floor. An empty "
                       "text here is a reading that found nothing, not a reading that "
                       "was right",
            "count": len(pages)})
    used = sorted({page.meta.get("lang_used", "") for page in pages
                   if page.meta.get("lang_used")})
    if tag == "auto":
        result["warnings"].append({
            "code": "language_detected",
            "detail": "the language was not declared by the caller; the read used "
                       + (", ".join(used) if used
                          else "no model, because nothing was recognised"),
            "count": len(used)})
    low = [page for page in pages if page.text.strip() and page.conf < 60.0]
    if low:
        result["warnings"].append({
            "code": "low_confidence_reading",
            "detail": f"{len(low)} page(s) were read at a mean confidence below 60 "
                       f"(lowest {min(page.conf for page in low):.1f}): the text may "
                       f"be the wrong language, a rotated page, or not text at all",
            "count": len(low)})
    retried = sum(1 for page in pages if page.meta.get("retried_without_prepare"))
    if retried:
        result["warnings"].append({
            "code": "read_from_unprepared_page",
            "detail": f"{retried} page(s) were read again without the upscale step, "
                       f"because preparation lost the text the page plainly had",
            "count": retried})


def _read_language(asked: str, pages) -> str:
    """The tag a caller can trust: theirs when they named one, else what was found.

    A read that found no text has not determined a language, so it says auto
    rather than naming the first model of a broad pass."""
    if asked != "auto":
        return asked
    if not any(page.text.strip() for page in pages):
        return "auto"
    return _tag_of(pages[0].meta.get("lang_used", ""), asked)


def _tag_of(model: str, asked: str) -> str:
    """The declared tag when one was asked for, else the tag the read landed on."""
    if asked != "auto":
        return asked
    for token in str(model or "").split("+"):
        for row in const.LANGUAGES:
            if row["model"].split("+")[0] == token:
                return row["tag"]
    return "auto"


def _language(value) -> tuple[str, str | None]:
    """What the caller asked for, and the tesseract model it means.

    One vocabulary on both doors: a declared tag ("ar", "zh-Hans"), a tesseract
    model ("ara", "chi_sim"), or a set of either ("ar+en", "ara+eng"). The CLI and
    run() must not disagree about what a language is called."""
    asked = str(value or "auto").strip()
    if asked.lower() in ("auto", "detect", ""):
        return "auto", "auto"
    models: list[str] = []
    tags: list[str] = []
    for part in [piece for piece in asked.split("+") if piece]:
        low = part.lower()
        if low in MODEL_OF_TAG:
            tags.append(TAG_CANON[low])
            models.extend(MODEL_OF_TAG[low].split("+"))
        elif low in TAG_OF_MODEL:
            tags.append(TAG_OF_MODEL[low])
            models.append(low)
        else:
            return asked, None
    return "+".join(dict.fromkeys(tags)), "+".join(dict.fromkeys(models))


def _unoffered_language(tag: str) -> str:
    """The first declared-but-unoffered tag in a resolved language set, or "".

    offered_for is the offer, not decoration: a row with it empty (ur, hi, id,
    ms) must not be read even when its model file is installed, and a set that
    mixes an offered language with an unoffered one is refused whole rather
    than silently dropping the unoffered part."""
    if tag == "auto":
        return ""
    offered = {row["tag"]: bool(row.get("offered_for"))
               for row in const.LANGUAGES}
    for part in str(tag).split("+"):
        if part in offered and not offered[part]:
            return part
    return ""


def _document(job_id, source, fmt, tag, pages, text) -> dict:
    rows = []
    for page in pages:
        rows.append({
            "index": page.index,
            "width": page.width,
            "height": page.height,
            "confidence": round(page.conf, 1),
            "read_with": {"language": page.meta.get("lang_used", ""),
                          "psm": page.meta.get("psm"),
                          "inverted": bool(page.meta.get("inverted")),
                          "dropped_lines": page.meta.get("dropped_lines", 0),
                          "retried_without_prepare":
                              bool(page.meta.get("retried_without_prepare"))},
            "lines": [{"text": line.text, "confidence": round(line.conf, 1),
                       "box": {"left": line.bbox.left, "top": line.bbox.top,
                               "width": line.bbox.width,
                               "height": line.bbox.height}}
                      for line in page.lines],
        })
    return {
        "schema": "ocr/1",
        "engine": docs.engine_id(),
        "contract_version": const.CONTRACT_VERSION,
        "job_id": job_id,
        "source": {"name": os.path.basename(source), "format": fmt},
        "language": {"tag": tag,
                     "model": pages[0].meta.get("lang_used", "") if pages else ""},
        "pages": rows,
        "text": text,
    }


def _video_document(job_id, source, fmt, tag, pages, cues, info, timestamps,
                    text) -> dict:
    readings = []
    for page, timestamp in zip(pages, timestamps):
        readings.append({
            "index": page.index,
            "timestamp": round(float(timestamp), 3),
            "text": page.text,
            "confidence": round(page.conf, 1),
            "lines": [{"text": line.text, "confidence": round(line.conf, 1),
                       "box": {"left": line.bbox.left, "top": line.bbox.top,
                               "width": line.bbox.width,
                               "height": line.bbox.height}}
                      for line in page.lines],
        })
    return {
        "schema": "ocr/1",
        "engine": docs.engine_id(),
        "contract_version": const.CONTRACT_VERSION,
        "job_id": job_id,
        "source": {"name": os.path.basename(source), "format": fmt,
                   "codec": info.get("codec"),
                   "width": info.get("width"), "height": info.get("height"),
                   "duration_seconds": (round(float(info["duration"]), 3)
                                        if info.get("duration") else None)},
        "language": {"tag": tag,
                     "model": pages[0].meta.get("lang_used", "") if pages else ""},
        "sampling": {"frames_per_second": info.get("fps"),
                     "frames": len(pages),
                     # what the duration said would be read, beside what was read:
                     # the pair an app needs to see a shortfall
                     "frames_due": info.get("frames_due"),
                     "frame_region": info.get("frame_region"),
                     "workers": info.get("workers"),
                     "timestamps_from": "the sample index and the stated rate, never "
                                        "the container's metadata"},
        "frames": readings,
        "cues": [{"start": round(cue.start, 3), "end": round(cue.end, 3),
                  "text": cue.text} for cue in cues],
        "text": text,
    }


_COUNTER = itertools.count()


# Microsoft's naming document lists the reserved device names as CON, PRN, AUX, NUL,
# COM1-9, LPT1-9 and - in a note under that bullet - COM¹, COM², COM³, LPT¹, LPT² and
# LPT³, because Windows treats the superscript digits as digits ("echo test > COM¹
# fails to create a file"). U+00B9, U+00B2, U+00B3, not the ASCII digits.
_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
    | {"COM\u00b9", "COM\u00b2", "COM\u00b3", "LPT\u00b9", "LPT\u00b2", "LPT\u00b3"})


def _is_reserved_name(name: str) -> bool:
    """True when a name would open a device rather than a file on Windows."""
    return name.split(".")[0].strip().upper() in _RESERVED_NAMES


_BAD_STEM_CHARS = set('/\\:')
# the characters Windows refuses in a file name, and the control range, refused here
# so the caller gets job_id_unsafe instead of output_write_failed later - or worse,
# internal_error, which blames the engine for the caller's string
_WINDOWS_ILLEGAL = set('|<>"?*')
MAX_JOB_ID = 64
_DRIVE_LETTER = re.compile(r"^[A-Za-z]:")


def _unsafe_output_path(stem: str, path: str, outputs_dir: str) -> str | None:
    """Why this output path is not allowed, or None.

    Two shapes, both reproduced against the signed archive: a job id carrying "../.."
    climbed out of the outputs directory, and an absolute job id discarded the
    directory entirely. A name that is merely ugly - spaces, dots, unicode - is fine
    and must stay fine, so the rule is about separators, absolute paths and containment
    rather than about a character whitelist."""
    if os.path.isabs(stem):
        return f"the job id {stem!r} is an absolute path: give a name, not a path"
    if set(stem) & _BAD_STEM_CHARS:
        return f"the job id {stem!r} contains a path separator: give a name, not a path"
    if _DRIVE_LETTER.match(stem):
        return f"the job id {stem!r} starts with a drive letter: give a name, not a path"
    if ".." in stem.split(os.sep) or ".." in stem.split("/"):
        return f"the job id {stem!r} contains '..': give a name, not a path"
    if len(stem) > MAX_JOB_ID:
        return (f"the job id is {len(stem)} characters: the limit is {MAX_JOB_ID}, so a "
                f"name cannot reach a path length limit on any platform")
    bad = sorted(ch for ch in stem if ch in _WINDOWS_ILLEGAL or ord(ch) < 0x20)
    if bad:
        shown = ", ".join(repr(ch) for ch in dict.fromkeys(bad))
        return (f"the job id contains {shown}, which no file name may contain on "
                f"Windows: give a name that is legal on every platform")
    if stem != stem.rstrip(" ."):
        # Windows silently drops a trailing dot or space, so the file that is written
        # is not the file that was named - a refusal is better than a surprise
        return (f"the job id {stem!r} ends with a dot or a space: the name Windows "
                f"creates would not be the name you gave")
    root = os.path.realpath(outputs_dir)
    target = os.path.realpath(path)
    if os.path.commonpath([root, target]) != root:
        return (f"the output {target} resolves outside {root}: give a job id that is "
                f"a name rather than a path")
    return None


def _write(path: str, body: str) -> None:
    """Write the exact bytes we mean, on every platform.

    Text mode translates "\n" to "\r\n" on Windows, so the file would no longer
    be the file this job produced and the readback would fail for a correct read.
    """
    # The part name is unique per process and counter, and it is created with
    # O_CREAT|O_EXCL and O_NOFOLLOW where the platform has it. The comment here used
    # to say a symlink at <path>.part could not redirect the write; the name was
    # never <path>.part, and a link planted at the name the code DOES use was
    # followed, so the comment promised more than the open delivered. Now the open
    # fails on an existing name and fails on a link.
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)
    for _attempt in range(5):
        temporary = f"{path}.{os.getpid()}.{next(_COUNTER)}.part"
        try:
            descriptor = os.open(temporary, flags, 0o644)
        except FileExistsError:
            # a name is already there - planted, or left by a crashed run. A fresh
            # counter is the answer; following it is not
            continue
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body.encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        return
    raise OSError(17, "no free part name after five attempts", path)


def _verify(path, fmt, body, text, expect):
    """Read the file back, parse it, and say what the read found."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        return False, "", f"{os.path.basename(path)} could not be re-opened: {exc}"
    if not raw:
        return (False, "",
                f"{os.path.basename(path)} read back with 0 bytes after it was "
                f"written, so the file on disk is not the file this job produced")
    digest = hashlib.sha256(raw).hexdigest()[:12]
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return (False, "", f"{os.path.basename(path)} is not utf-8 when read back: {exc}")

    if fmt == "json":
        try:
            parsed = json.loads(decoded)
        except ValueError as exc:
            return (False, "", f"{os.path.basename(path)} did not parse as json when "
                               f"read back: {exc}")
        if not isinstance(parsed, dict) or parsed.get("schema") != "ocr/1":
            return (False, "", f"{os.path.basename(path)} parsed but carries no "
                               f"ocr/1 schema marker")
        if parsed.get("text") != text:
            return (False, "", f"{os.path.basename(path)} parsed but its text field "
                               f"is not the text this job recognised")
        counts = {}
        for key, wanted in (expect or {}).items():
            got = len(parsed.get(key) or [])
            if got != wanted:
                return (False, "", f"{os.path.basename(path)} parsed but holds {got} "
                                   f"{key} for {wanted} read")
            counts[key] = got
        lines = sum(len(row.get("lines") or [])
                    for key in ("pages", "frames")
                    for row in parsed.get(key) or [])
        sentence = _first_line(text)
        where = ", ".join(f"{count} {key}" for key, count in counts.items())
        if lines:
            where += f", {lines} lines"
        return True, (f"re-read {len(raw)} bytes and parsed them as ocr/1 ({where}); "
                      f"sha256 {hashlib.sha256(raw).hexdigest()}; "
                      + (f"the text field carries the sentence {sentence!r}"
                         if sentence else
                         "the text field is empty; whether the input carried text "
                         "is not something this check can establish")), ""

    if decoded != body:
        return (False, "", f"{os.path.basename(path)} read back different text from "
                           f"the text this job wrote")
    sentence = _first_line(decoded)
    return True, (f"re-read {len(raw)} bytes and decoded them as utf-8; sha256 "
                  f"{hashlib.sha256(raw).hexdigest()}; "
                  + (f"the first line is the sentence this job wrote: {sentence!r}"
                     if sentence else
                     "it carries no recognised text; whether the input carried text "
                     "is not something this check can establish")), ""


def _first_line(text: str) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()
    return ""


def _metrics(started: float, result: dict) -> dict:
    """Diagnostics only: a job's own clock is not a cost sample."""
    elapsed = round((time.monotonic() - started) * 1000, 1)
    lines, pages, frames = 0, 0, 0
    for output in result.get("outputs") or []:
        if output.get("format") == "json":
            try:
                with open(output["path"], "r", encoding="utf-8") as handle:
                    doc = json.load(handle)
                pages = len(doc.get("pages") or [])
                frames = len(doc.get("frames") or [])
                lines = sum(len(row.get("lines") or [])
                            for key in ("pages", "frames")
                            for row in doc.get(key) or [])
            except (OSError, ValueError):
                lines, pages, frames = 0, 0, 0
    return {
        "wall_ms": envelope.derived(
            elapsed, "ms",
            derived_from=["the job's own monotonic clock; a diagnostic that never "
                          "becomes a cost sample"]),
        "pages": envelope.derived(
            pages, "pages",
            derived_from=["the pages this job read and wrote"]),
        "frames": envelope.derived(
            frames, "frames",
            derived_from=["the frames this job sampled and read"]),
        "lines": envelope.derived(
            lines, "lines",
            derived_from=["the lines this job kept from the pages it read"]),
    }


def _source_of(job: dict) -> str | None:
    """The first input path. inputs is a list of {kind, path} and nothing else.

    A mapping or a bare string is refused rather than tolerated (contract 1.1),
    and every refusal is a named failure: R8 forbids a raise here."""
    inputs = job.get("inputs")
    if inputs is None:
        return None
    if not isinstance(inputs, list):
        raise BadJob(f"inputs must be a list of {{kind, path}}, not "
                             f"{type(inputs).__name__}")
    if not inputs:
        return None
    first = inputs[0]
    if not isinstance(first, dict):
        raise BadJob(f"each input must be an object {{kind, path}}, not "
                             f"{type(first).__name__}")
    path = first.get("path")
    if not isinstance(path, str) or not path:
        raise BadJob("the first input carries no path")
    return path


def create_engine(state_path: str | None = None, store: str | None = None) -> OcrEngine:
    """The factory the manifest names. A state location is required, never guessed."""
    return OcrEngine(state_path=state_path, store=store)
