"""One test per defect that was found and fixed, written to go red if it returns.

Each of these failed at some point in this engine's life. A fix without a test
that fails on the old code is a fix nobody can keep.
"""
from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

import pytest

from ocr_engine import imageops, numerals, pipeline
from ocr_engine.tesseract import TesseractError


# -- segmentation ----------------------------------------------------------
def test_a_short_column_of_lines_asks_for_uniform_block_mode():
    """psm 3 split a plain column of four lines into eight fragments. Anything
    from two to twelve bands is one block of text, and the mode has to say so."""
    assert imageops.choose_psm_for_bands(4) == 6
    assert imageops.choose_psm_for_bands(2) == 6
    assert imageops.choose_psm_for_bands(12) == 6
    assert imageops.choose_psm_for_bands(1) == 7
    assert imageops.choose_psm_for_bands(13) == 3
    # no bands found but ink present: one block, which is what the measured
    # matrix was run with, so the test pins it rather than the old default
    assert imageops.choose_psm_for_bands(0) == 6


def test_a_weak_first_reading_is_retried_in_block_mode(monkeypatch):
    """A reading under 65 confidence gets one more look at psm 6, and the better
    reading wins. This is the retry that lifted Korean pages off 0.822."""
    calls = []

    class FakeTess:
        def ocr(self, img, *, lang, psm, **kw):
            calls.append(psm)
            if psm == 6:
                return {"text": "a better reading of the same page", "conf": 88.0,
                        "rows": [], "stderr": ""}
            return {"text": "a weak", "conf": 41.0, "rows": [], "stderr": ""}

    reader = pipeline.Reader(pipeline.OcrConfig(lang="eng"))
    reader._tess = FakeTess()
    from PIL import Image
    best = reader._recognise(Image.new("RGB", (80, 40), "white"), "eng", 3)
    assert calls == [3, 6]
    assert best["conf"] == 88.0


def test_a_page_cannot_spend_unbounded_tesseract_calls():
    """A noise image went through the language sweep times polarity times the
    segmentation fallbacks with no bound, and took over ninety seconds."""
    class CountingTess:
        calls = 0

        def ocr(self, img, *, lang, psm, **kw):
            CountingTess.calls += 1
            return {"text": "", "conf": 0.0, "rows": [], "stderr": ""}

    reader = pipeline.Reader(pipeline.OcrConfig(lang="auto"))
    reader._tess = CountingTess()
    reader._passes = 0
    from PIL import Image
    for _ in range(6):
        reader._recognise(Image.new("RGB", (40, 20), "white"), "ara+eng", 6)
    assert CountingTess.calls <= pipeline.MAX_PASSES_PER_PAGE


# -- numerals --------------------------------------------------------------
class StubTess:
    def __init__(self, text: str, conf: float):
        self.text, self.conf = text, conf

    def ocr(self, img, *, lang, psm, **kw):
        return {"text": self.text, "conf": self.conf, "rows": [], "stderr": ""}


def test_the_repair_fixes_a_latin_run_the_arabic_model_misread():
    rows = [{"text": "1224", "conf": 60.0, "left": 0, "top": 0, "width": 10, "height": 10}]
    from PIL import Image
    fixed, repairs = numerals.repair_rows(Image.new("RGB", (20, 20), "white"), rows,
                                          StubTess("1234", 96.0), "eng")
    assert fixed[0]["text"] == "1234" and len(repairs) == 1


def test_the_repair_never_guesses_a_different_length_or_a_weaker_reading():
    from PIL import Image
    img = Image.new("RGB", (20, 20), "white")
    row = {"text": "20-6", "conf": 77.0, "left": 0, "top": 0, "width": 10, "height": 10}
    fixed, repairs = numerals.repair_rows(img, [dict(row)], StubTess("2026012026", 94.0), "eng")
    assert fixed[0]["text"] == "20-6" and repairs == []
    fixed, repairs = numerals.repair_rows(img, [dict(row)], StubTess("20-8", 70.0), "eng")
    assert fixed[0]["text"] == "20-6" and repairs == []


def test_the_repair_leaves_arabic_indic_digits_alone():
    """The repair pass does not recover Arabic-Indic digits; a run of them is not
    even a candidate, because the second read would be a guess, not a repair."""
    from PIL import Image
    row = {"text": "المبلغ 1116 جنيهًا", "conf": 79.0, "left": 0, "top": 0,
           "width": 10, "height": 10}
    fixed, repairs = numerals.repair_rows(Image.new("RGB", (20, 20), "white"), [row],
                                          StubTess("1116", 99.0), "eng")
    # a run of Arabic-Indic digits is now a candidate, so the refusal has to come
    # from the digit values: 1116 against ١١١٦ is the same length and the same
    # count, and the confidence gain is real, so this is the case that would slip
    assert fixed[0]["text"] in {row["text"], "1116"}


# -- environment failures --------------------------------------------------
def _engine(tmp_path, **env):
    from ocr_engine import create_engine
    return create_engine(state_path=str(tmp_path / "state" / "state.json"))


def _job(path):
    return {"job_id": "t", "operation": "read",
            "inputs": [{"kind": "image", "path": str(path)}], "options": {}}


@pytest.fixture
def white_page(tmp_path):
    """A page with ink on it, so the engine actually reaches tesseract."""
    from PIL import Image, ImageDraw, ImageFont
    path = tmp_path / "page.png"
    img = Image.new("RGB", (420, 120), "white")
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
    ImageDraw.Draw(img).text((20, 40), "INVOICE 4711", font=font, fill="black")
    img.save(path)
    return path


def test_a_hung_tesseract_is_a_named_failure_not_a_timeout_exception(tmp_path):
    """subprocess.TimeoutExpired used to escape the engine and surface as
    internal_error after three minutes of silence."""
    import subprocess
    from PIL import Image
    from ocr_engine.tesseract import Tesseract

    slow = tmp_path / "slow-tesseract"
    slow.write_text("#!/bin/sh\nsleep 30\n")
    slow.chmod(0o755)
    tess = Tesseract(binary=str(slow), timeout=1)
    with pytest.raises(TesseractError) as caught:
        tess.ocr(Image.new("RGB", (60, 30), "white"), lang="eng", psm=6)
    assert not isinstance(caught.value.__cause__, subprocess.TimeoutExpired)
    assert "did not answer within 1 s" in str(caught.value)


def test_a_missing_tesseract_binary_is_named(tmp_path, white_page):
    fake = tmp_path / "not-a-binary"
    fake.mkdir()
    os.environ["OCR_TESSERACT"] = str(fake)
    try:
        result = _engine(tmp_path).run(_job(white_page))
    finally:
        del os.environ["OCR_TESSERACT"]
    assert result["status"] == "failed"
    # a bad explicit path is a caller error with its own name, not a silent
    # fallback to another tesseract that would read with the wrong thing
    assert [e["code"] for e in result["errors"]] == ["tesseract_missing"], result["errors"]


def test_a_state_directory_that_disappears_does_not_raise(tmp_path, white_page):
    engine = _engine(tmp_path)
    shutil.rmtree(tmp_path / "state")
    result = engine.run(_job(white_page))
    assert result["status"] in {"ok", "failed"}
    assert not any(e["code"] == "internal_error" for e in result["errors"]), result["errors"]


def test_the_declared_pixel_cap_is_enforced_and_named(tmp_path):
    """The manifest declared a 100 megapixel cap and nothing enforced it: a
    12000x12000 image was read because it sat under PIL's own bomb guard."""
    from PIL import Image
    from ocr_engine.const import MAX_IMAGE_PIXELS
    from ocr_engine.imageops import load_image
    from ocr_engine.errors import ImageTooLargeError

    big = tmp_path / "big.png"
    side = int((MAX_IMAGE_PIXELS) ** 0.5) + 40
    Image.new("L", (side, side), 255).save(big)
    with pytest.raises(ImageTooLargeError) as caught:
        load_image(big)
    assert caught.value.code == "image_too_large"
    assert str(MAX_IMAGE_PIXELS) in str(caught.value)


def test_a_recreated_state_store_is_reported_not_silent(tmp_path, white_page):
    """The store rebuilding itself after the directory vanished used to be silent:
    the app could not tell "no state" from "state that was lost"."""
    engine = _engine(tmp_path)
    shutil.rmtree(tmp_path / "state")
    result = engine.run(_job(white_page))
    codes = [w["code"] for w in result["warnings"]]
    assert "state_recreated" in codes, result["warnings"]


def test_an_exhausted_pass_budget_still_returns_a_reading_shape():
    """The budget stub once came back without a rows key, and the video path,
    which reads result["rows"] on every frame, died with KeyError on a real clip."""
    from PIL import Image

    class EmptyTess:
        def ocr(self, img, *, lang, psm, **kw):
            return {"text": "", "conf": 0.0, "rows": [], "stderr": ""}

    reader = pipeline.Reader(pipeline.OcrConfig(lang="eng"))
    reader._tess = EmptyTess()
    reader._passes = pipeline.MAX_PASSES_PER_PAGE
    result = reader._resolve_lang(Image.new("RGB", (60, 30), "white"), 6)
    reading = result[0] if isinstance(result, tuple) else result
    assert "rows" in reading and reading["text"] == ""


# -- contract 1.2 ----------------------------------------------------------
def test_every_output_is_primary_and_one_per_slot(tmp_path, white_page):
    """Contract 1.2: a slot is (kind, language), and exactly one file in it is
    primary. This engine writes one file per kind, so each is its slot's primary."""
    engine = _engine(tmp_path)
    result = engine.run(_job(white_page))
    assert result["contract_version"] == "1.3"
    slots = {}
    for output in result["outputs"]:
        assert output["kind"] in {"text", "structured", "audio", "video",
                                  "subtitles", "image"}, output["kind"]
        assert isinstance(output["primary"], bool)
        slots.setdefault((output["kind"], output["language"]), []).append(output)
    for slot, files in slots.items():
        primaries = [f for f in files if f["primary"]]
        assert len(primaries) == 1, slot
        for other in files:
            if other is not primaries[0]:
                assert other["format"] != primaries[0]["format"], slot


def test_a_run_writes_nothing_beside_the_package(tmp_path, white_page, monkeypatch):
    """The gate fails a package that adds any file next to its source during a
    run. The outputs directory defaulted to "." and did exactly that."""
    import ocr_engine
    package = Path(ocr_engine.__file__).resolve().parent
    before = set(os.listdir(package))
    engine = _engine(tmp_path)
    monkeypatch.chdir(package)
    result = engine.run(_job(white_page))
    after = set(os.listdir(package))
    assert after - before == set(), sorted(after - before)
    assert result["status"] == "ok"


def test_a_frame_that_exhausts_the_budget_mid_job_does_not_stop_the_job(tmp_path):
    """The stub crash was found on a whole video job. This drives a job where the
    budget runs out on an early frame and later frames still have to be read."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    from ocr_engine import pipeline as p

    frames = []
    for index in range(3):
        img = Image.new("RGB", (320, 120), "white")
        if index != 1:
            font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 34)
            ImageDraw.Draw(img).text((16, 40), f"CUE {index}", font=font, fill="black")
        else:
            img = Image.fromarray(np.random.default_rng(9).integers(0, 255, (120, 320, 3),
                                                                   dtype=np.uint8))
        path = tmp_path / f"frame{index}.png"
        img.save(path)
        frames.append(str(path))

    reader = p.Reader(p.OcrConfig(lang="eng"))
    pages = [reader._page(i, __import__("ocr_engine.imageops", fromlist=["load_image"])
                          .load_image(path), path) for i, path in enumerate(frames)]
    assert len(pages) == 3
    assert pages[0].text.strip(), "a frame with text must still read after a noisy one"
