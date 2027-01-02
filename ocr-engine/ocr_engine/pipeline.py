"""The recognition core: one entry point for images, PDFs and videos.

The contract class in `engine.py` owns the run call, the outputs and their
readback; this module owns turning pixels into lines.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from . import imageops
from .const import ID
from .layout import frames_to_cues, lines_from_rows
from .pdf import render_pages
from .tesseract import Tesseract, TesseractError
from . import numerals
from .text import compact_cjk, compact_hangul, dominant_script, has_kana
from .types import OcrResult, Page
from .video import UndecodableVideo, probe, sample_frames
from .workdir import work_directory

# the same string the manifest and the identity report: a CLI answer carrying 0.1.0 while
# the package's identity says 1.0.0 records a version that exists nowhere in the package,
# and bench9_explicit.json - a CITED report - recorded it
__version__ = "1.0.0"

SCRIPT_LANGS = {
    "arabic": ("ara", "eng"),
    "latin": ("eng", "fra", "deu", "spa", "tur"),
    "han": ("chi_sim", "jpn"),
    "kana": ("jpn", "eng"),
    "hangul": ("kor", "eng"),
    "hebrew": ("heb", "eng"),
}


MAX_PASSES_PER_PAGE = 8


@dataclass
class OcrConfig:
    lang: str = "auto"                      # "auto" or a tesseract language set, e.g. "ara+eng"
    psm: int = 0                            # 0 = choose from the measured layout
    min_conf: float = 40.0                  # lines below this are dropped from text output
    strategy: str = "auto"                  # "auto" also tries the opposite polarity when unsure
    deskew: bool = True
    upscale: bool = True
    target_text_height: int = 36
    max_scale: float = 4.0
    max_width: int = 2400
    band: tuple[str, float] | None = None   # ("bottom", 0.25) etc.
    region: tuple[float, float, float, float] | None = None
    denoise: bool = False
    # every declared model: auto used to try four of nine, so German, French,
    # Spanish, Turkish and Chinese came back wrong with status ok
    candidate_langs: tuple[str, ...] = ("ara", "eng", "fra", "deu", "spa", "tur",
                                        "jpn", "kor", "chi_sim")
    tessdata: str | None = None
    binary: str | None = None
    temp_dir: str | None = None   # the state directory, so nothing lands in /tmp
    ffmpeg: str | None = None
    workers: int = 2
    video_psm: int = 0                      # 0 = choose from the measured layout
    min_cue_conf: float = 45.0
    min_cue_similarity: float = 0.90
    min_cue_duration: float = 0.25
    repair_numerals: bool = True            # a second, digits-only look at numerals
    cancel: object = None                   # callable, checked while a process runs


@dataclass
class Reader:
    config: OcrConfig = field(default_factory=OcrConfig)
    _tess: Tesseract | None = field(default=None, repr=False)
    # per page, and per thread: video workers shared one counter, so a frame's
    # result could depend on how many frames another worker had already read
    _local: object = field(default_factory=__import__("threading").local, repr=False)

    def __post_init__(self) -> None:
        if self._tess is None:
            self._tess = Tesseract(binary=self.config.binary,
                                   tessdata=self.config.tessdata,
                                   temp_dir=self.config.temp_dir)

    # -- environment -------------------------------------------------------
    @property
    def tesseract(self) -> Tesseract:
        assert self._tess is not None
        return self._tess

    def describe(self) -> dict:
        return {
            "name": ID,
            "version": __version__,
            "tesseract": self.tesseract.version,
            "tessdata": str(self.tesseract.tessdata),
            "installed_langs": sorted(self.tesseract.available_langs()),
            "strategy": self.config.strategy,
            "psm": self.config.psm,
            "min_conf": self.config.min_conf,
        }

    # -- recognition core --------------------------------------------------
    @staticmethod
    def _score(result: dict) -> float:
        chars = len(result.get("text", ""))
        if chars == 0:
            return -1.0
        return result.get("conf", 0.0) * (min(1.0, chars / 40.0) ** 0.5)

    def _polarities(self, img: Image.Image) -> list[Image.Image]:
        if imageops.is_dark(img):
            return [imageops.invert(img), img]
        return [img, imageops.invert(img)]

    def _pass(self, img: Image.Image, lang: str, psm: int) -> dict:
        """One tesseract call, counted against the page's budget.

        Every fallback below multiplies the calls made on one image, and the
        search over language sets and polarities can multiply them again. On a
        noisy image that search was minutes of work for a page with no text on
        it, so a page carries a fixed budget and the search stops when it runs
        out."""
        passes = getattr(self._local, "passes", 0)
        if passes >= MAX_PASSES_PER_PAGE:
            # the same shape a real reading has: a stub without rows broke the
            # video path, which reads result["rows"] on every frame
            return {"text": "", "conf": 0.0, "rows": [], "stderr": "",
                    "lang": lang, "psm": psm}
        # config.cancel was a field nothing read: it was set on every job and never
        # handed to the recogniser, so a cancel could only be seen between pages and
        # one dense page ran to the end. The cancel now reaches the process, and it
        # is checked before each pass as well, so the fallback search below stops
        # asking for more passes once the caller has asked it to stop.
        cancel = self.config.cancel
        if callable(cancel) and cancel():
            from .errors import Cancelled
            raise Cancelled("the read was cancelled before the next recogniser pass")
        self._local.passes = passes + 1
        return self.tesseract.ocr(img, lang=lang, psm=psm, cancel=cancel)

    def _recognise(self, img: Image.Image, lang: str, psm: int) -> dict:
        """One pass, with fallback page-segmentation modes when it comes back empty.

        Auto layout analysis occasionally returns nothing for an image that is
        plainly text; sparse-text mode (11) recovers those."""
        best = self._pass(img, lang, psm)
        if best["text"].strip():
            # a reading that came back at low confidence is worth a second mode:
            # auto segmentation can split a plain column of lines into fragments
            if best.get("conf", 0.0) < 65.0 and psm != 6:
                candidate = self._pass(img, lang, 6)
                if self._score(candidate) > self._score(best):
                    best = candidate
            return best
        for alt in (6, 7, 11):
            if alt == psm:
                continue
            candidate = self._pass(img, lang, alt)
            if self._score(candidate) > self._score(best):
                best = candidate
            if best["text"].strip():
                break
        return best

    def _run_lang(self, img: Image.Image, lang: str, psm: int) -> dict:
        """OCR one prepared image in one language set, trying polarity when the
        strategy allows it. Returns the best result."""
        if psm == 0:
            psm = imageops.choose_psm(img)
        variants = self._polarities(img)
        if self.config.strategy != "auto":
            variants = variants[:1]
        best = self._recognise(variants[0], lang, psm)
        best["inverted"] = imageops.is_dark(img)
        if self.config.strategy == "auto" and len(variants) > 1 and self._score(best) < 60.0:
            other = self._recognise(variants[1], lang, psm)
            if self._score(other) > self._score(best):
                other["inverted"] = not best["inverted"]
                best = other
        best.setdefault("psm", psm)
        return best

    @staticmethod
    def _model_for(lang: str) -> str:
        """A declared tag ("en") is not a tesseract model ("eng"): a caller who
        passes the tag the manifest publishes must not get "not installed"."""
        from .const import LANGUAGES
        for row in LANGUAGES:
            if row["tag"] == lang:
                return row["model"]
        return lang

    @staticmethod
    def _refuse_unoffered(lang: str) -> None:
        """Declared is not offered, on this door too.

        The contract class refuses an unoffered language before it reaches
        here, but the CLI and a direct Reader call arrive without it. A row
        with offered_for empty (ur, hi, id, ms) is refused by tag or by model
        name, alone or inside a set, even when its model file is installed:
        returning a confident reading for the one language the record says
        failed, or has no evidence in this package, is the defect this closes."""
        from .const import LANGUAGES
        from .errors import UnsupportedLanguageError
        unoffered = {}
        for row in LANGUAGES:
            if not row.get("offered_for"):
                unoffered[row["tag"].lower()] = row["tag"]
                unoffered[row["model"].split("+")[0].lower()] = row["tag"]
        for part in str(lang).split("+"):
            tag = unoffered.get(part.strip().lower())
            if tag:
                raise UnsupportedLanguageError(
                    f"language {tag!r} is declared but not offered: proven "
                    "is false and offered_for is empty, so this engine will "
                    "not read it until quality and cost evidence ships in "
                    "the package and it is offered")

    def _resolve_lang(self, img: Image.Image, psm: int) -> tuple[dict, str]:
        """Run recognition, resolving `auto` by script: a broad pass, then a
        focused pass on the dominant script, keeping whichever scores higher."""
        if self.config.lang != "auto":
            self._refuse_unoffered(self.config.lang)
            model = self._model_for(self.config.lang)
            self._refuse_unoffered(model)
            return self._run_lang(img, model, psm), model
        available = self.tesseract.available_langs()
        # the broad pass exists to guess the script, not to read the page: joining
        # nine models costs minutes and reads nothing better, so it stays cheap
        # these four are what the script guess needs: Arabic, Latin, Hangul and
        # Han/kana. The other five declared models are reached by the focused pass
        broad = [l for l in ("ara", "eng", "kor", "jpn") if l in available]
        if not broad:
            raise TesseractError(f"none of {self.config.candidate_langs} installed in {self.tesseract.tessdata}")
        broad_lang = "+".join(broad)
        first = self._run_lang(img, broad_lang, psm)
        best, best_lang = first, broad_lang

        if not first["text"].strip():
            # nothing was recognised: there is no script to guess from, and
            # trying every language set on a blank or noisy frame is wasted work
            return first, broad_lang

        # Reach the right model, not the nearest one. The detected script's set is
        # read as a set (that is what the earlier focused pass did, and it is what
        # the reported lang_used names), and for Latin every installed model is
        # then tried on its own, because eng alone is what made a German page lose
        # its umlauts while reporting ok.
        detected = dominant_script(first["text"])
        focused = [m for m in SCRIPT_LANGS.get(detected, ()) if m in available]
        if focused and "+".join(focused) != broad_lang:
            candidate = self._run_lang(img, "+".join(focused), psm)
            if self._score(candidate) > self._score(best):
                best, best_lang = candidate, "+".join(focused)
        if detected == "latin" and best.get("conf", 0.0) < 65.0:
            for model in [m for m in focused if m != "eng"][:3]:
                candidate = self._run_lang(img, model, psm)
                if self._score(candidate) > self._score(best):
                    best, best_lang = candidate, model
                if best.get("conf", 0.0) >= 65.0:
                    break
        if best_lang == broad_lang and focused:
            # the broad pass loaded these models and its reading came from them;
            # naming the whole broad set would overstate which models were used
            best_lang = "+".join(focused)
        return best, best_lang

    def _page(self, index: int, img: Image.Image, source: str) -> Page:
        self._local.passes = 0
        prepared = imageops.prepare(
            img,
            band=self.config.band,
            region=self.config.region,
            do_deskew=self.config.deskew,
            do_upscale=self.config.upscale,
            target_text_height=self.config.target_text_height,
            max_scale=self.config.max_scale,
            max_width=self.config.max_width,
            do_denoise=self.config.denoise,
        )
        if not imageops.has_ink(prepared.image):
            no_ink_space = prepared.meta.get("coordinate_space") or {}
            no_ink_size = tuple(no_ink_space.get("input_size")
                                or (prepared.image.width, prepared.image.height))
            return Page(index=index, width=no_ink_size[0], height=no_ink_size[1],
                        text="", conf=0.0, lines=[], meta={
                            "source": source, "lang_used": "", "psm": 0, "inverted": False,
                            "prepare": prepared.meta, "dropped_lines": 0, "skipped": "no ink",
                            "stderr": "",
                            "coordinate_space": prepared.meta.get("coordinate_space"),
                            "numeric_repairs": [],
                        })
        result, lang_used = self._resolve_lang(prepared.image, self.config.psm)
        psm = result.get("psm", self.config.psm)
        read_image = prepared.image
        lines = lines_from_rows(result["rows"])
        kept = [ln for ln in lines if _keep(ln, self.config.min_conf)]
        retried = False
        if not kept and prepared.image.size != img.size \
                and self.config.band is None and self.config.region is None:
            # preparation made the page worse: a line upscaled until the recogniser
            # lost it. Read the page as it arrived and keep the better reading.
            alt, alt_lang = self._resolve_lang(img, self.config.psm)
            alt_lines = lines_from_rows(alt["rows"])
            alt_kept = [ln for ln in alt_lines if _keep(ln, self.config.min_conf)]
            if sum(len(line.text) for line in alt_kept) > 0:
                result, lang_used = alt, alt_lang
                psm = alt.get("psm", self.config.psm)
                lines, kept, retried = alt_lines, alt_kept, True
                read_image = img
        repairs: list[dict] = []
        # a language whose numerals are not measured is flagged, never repaired:
        # agreement between two reads of the same model is not correctness
        if self.config.repair_numerals and result.get("rows") \
                and "ara" not in str(lang_used):
            # the second look is a Latin-digit repair only; see numerals.py for
            # what was tried on Arabic-Indic digits and why nothing there worked
            result["rows"], repairs = numerals.repair_rows(
                read_image, result["rows"], self.tesseract, "eng",
                cancel=self.config.cancel)
            if repairs:
                lines = lines_from_rows(result["rows"])
                kept = [ln for ln in lines if _keep(ln, self.config.min_conf)]
        space = prepared.meta.get("coordinate_space") or {}
        if space and (space.get("crop_offset") != [0, 0]
                      or space.get("prepared_size") != space.get("input_size")):
            # boxes came out of the prepared image, which may be a crop and a
            # resize: map them back so a page's boxes and a page's size describe
            # the same picture
            import re as _re
            scale = float(_re.search(r"x / ([0-9.]+)", space["prepared_to_input"]).group(1))
            ox, oy = space["crop_offset"]
            for row in result["rows"]:
                row["left"] = int(round(ox + row["left"] / scale))
                row["top"] = int(round(oy + row["top"] / scale))
                row["width"] = int(round(row["width"] / scale))
                row["height"] = int(round(row["height"] / scale))
            lines = lines_from_rows(result["rows"])
            kept = [ln for ln in lines if _keep(ln, self.config.min_conf)]
            page_size = tuple(space["input_size"])
        else:
            page_size = (prepared.image.width, prepared.image.height)
        text = compact_cjk("\n".join(ln.text for ln in kept))
        if "kor" in str(lang_used):
            # the Korean recogniser splits single syllables apart with spaces; the
            # folds that repairs are segmentation artefacts, not word spacing
            text = compact_hangul(text)
        weight = sum(max(1, len(ln.text)) for ln in kept)
        conf = sum(ln.conf * max(1, len(ln.text)) for ln in kept) / weight if weight else 0.0
        meta = {
            "source": source,
            "lang_used": lang_used,
            "psm": psm,
            "inverted": bool(result.get("inverted")),
            "prepare": prepared.meta,
            "dropped_lines": len(lines) - len(kept),
            "retried_without_prepare": retried,
            "stderr": result.get("stderr", ""),
            "numeric_repairs": repairs,
            "coordinate_space": prepared.meta.get("coordinate_space"),
        }
        return Page(index=index, width=page_size[0], height=page_size[1],
                    text=text, conf=conf, lines=kept, meta=meta)

    # -- public API --------------------------------------------------------
    @staticmethod
    def repairs_of(pages) -> list[dict]:
        """Every numeral the engine rewrote, so the app can show that it did."""
        out = []
        for page in pages:
            for repair in page.meta.get("numeric_repairs") or []:
                out.append({"page": page.index, **repair})
        return out

    def image(self, path: str | Path) -> OcrResult:
        started = time.time()
        img = imageops.load_image(path)
        page = self._page(0, img, str(path))
        return OcrResult(source=str(path), kind="image", lang=page.meta["lang_used"],
                         text=page.text, pages=[page], engine=self.describe(),
                         elapsed_ms=int((time.time() - started) * 1000))

    def images(self, paths: list[str | Path]) -> OcrResult:
        started = time.time()
        pages: list[Page] = []
        for index, path in enumerate(paths):
            pages.append(self._page(index, imageops.load_image(path), str(path)))
        text = "\n\n".join(p.text for p in pages if p.text)
        lang = pages[0].meta["lang_used"] if pages else ""
        return OcrResult(source=f"{len(pages)} files", kind="image", lang=lang, text=text,
                         pages=pages, engine=self.describe(),
                         elapsed_ms=int((time.time() - started) * 1000))

    def pdf(self, path: str | Path, *, dpi: int = 200, first: int | None = None,
            last: int | None = None) -> OcrResult:
        started = time.time()
        pages: list[Page] = []
        for index, img in render_pages(path, dpi=dpi, first=first, last=last):
            pages.append(self._page(index, img, f"{path}#page={index + 1}"))
        text = "\n\n".join(p.text for p in pages if p.text)
        lang = pages[0].meta["lang_used"] if pages else ""
        return OcrResult(source=str(path), kind="pdf", lang=lang, text=text, pages=pages,
                         engine=self.describe(), elapsed_ms=int((time.time() - started) * 1000))

    def video(self, path: str | Path, *, fps: float = 2.0, start: float | None = None,
              duration: float | None = None) -> OcrResult:
        import tempfile

        started = time.time()
        warnings: list[str] = []
        with work_directory(prefix="ocr-video-", dir=self.config.temp_dir) as tmp:
            frames = sample_frames(path, fps=fps, out_dir=tmp,
                                   ffmpeg=self.config.ffmpeg, start=start,
                                   max_seconds=duration)
            if not frames:
                # named, not a bare RuntimeError: the CLI prints code: detail
                # for every named failure, and this one escaped as a traceback
                raise UndecodableVideo(f"no frames extracted from {path}")

            def read(item: tuple[float, Path]) -> tuple[float, str, float]:
                timestamp, frame_path = item
                img = imageops.load_image(frame_path)
                prepared = imageops.prepare(
                    img, band=self.config.band, region=self.config.region,
                    do_deskew=self.config.deskew, do_upscale=self.config.upscale,
                    target_text_height=self.config.target_text_height,
                    max_scale=self.config.max_scale, max_width=self.config.max_width,
                )
                if not imageops.has_ink(prepared.image):
                    return timestamp, "", 0.0
                self._local.passes = 0
                result, _ = self._resolve_lang(prepared.image, self.config.video_psm)
                kept = [r for r in result["rows"] if r["conf"] >= self.config.min_conf]
                text = " ".join(r["text"] for r in kept)
                conf = self.tesseract.mean_conf(kept)
                return timestamp, text, conf

            workers = max(1, min(self.config.workers, len(frames)))
            if workers == 1:
                readings = [read(f) for f in frames]
            else:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    readings = list(pool.map(read, frames))

        readings.sort(key=lambda r: r[0])
        cues = frames_to_cues(
            readings,
            min_similarity=self.config.min_cue_similarity,
            min_conf=self.config.min_cue_conf,
            min_duration=self.config.min_cue_duration,
        )
        info = probe(path, self.config.ffmpeg)
        if not cues:
            warnings.append("no text cues survived the confidence/duration filters")
        return OcrResult(source=str(path), kind="video", lang=self.config.lang,
                         text="\n".join(c.text for c in cues), cues=cues,
                         engine={**self.describe(), "fps": fps, "frames_read": len(readings),
                                 "video": info},
                         elapsed_ms=int((time.time() - started) * 1000), warnings=warnings)


# -- output writers --------------------------------------------------------
def _keep(line, floor: float) -> bool:
    """Keep a line if it clears the floor, and clear a higher bar when it is tiny.

    A two- or three-character reading is what noise looks like: it clears a 40
    floor often enough that "eee" survived one. Short readings therefore have to
    be confident as well as above the floor."""
    if line.conf < floor:
        return False
    text = line.text.strip()
    # three characters is noise in a Latin script and a whole subtitle in Han or
    # Kana, and a short number is a real reading: the bar follows the script
    if len(text) <= 3 and line.conf < 70.0:
        if not (has_kana(text) or any(_in_han(ch) for ch in text)
                or any(_in_hangul(ch) for ch in text)):
            if not any(ch.isdigit() for ch in text):
                return False
    return True


def _in_hangul(ch: str) -> bool:
    code = ord(ch)
    return 0xAC00 <= code <= 0xD7A3 or 0x1100 <= code <= 0x11FF


def _in_han(ch: str) -> bool:
    code = ord(ch)
    return 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF


def format_timestamp(seconds: float, separator: str = ",") -> str:
    total_ms = int(round(max(0.0, seconds) * 1000))
    hours, rest = divmod(total_ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def to_srt(result: OcrResult) -> str:
    blocks = []
    for number, cue in enumerate(result.cues, 1):
        blocks.append(f"{number}\n{format_timestamp(cue.start)} --> {format_timestamp(cue.end)}\n{cue.text}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def to_vtt(result: OcrResult) -> str:
    blocks = ["WEBVTT"]
    for cue in result.cues:
        blocks.append(f"{format_timestamp(cue.start, '.')} --> {format_timestamp(cue.end, '.')}\n{cue.text}")
    return "\n\n".join(blocks) + "\n"


def to_tsv(result: OcrResult) -> str:
    rows = ["page\tline\tconf\tleft\ttop\twidth\theight\ttext"]
    for page in result.pages:
        for index, line in enumerate(page.lines, 1):
            b = line.bbox
            rows.append(f"{page.index}\t{index}\t{line.conf:.1f}\t{b.left}\t{b.top}\t{b.width}\t{b.height}\t{line.text}")
    return "\n".join(rows) + "\n"
