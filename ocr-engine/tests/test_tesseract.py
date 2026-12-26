import pytest
from PIL import Image, ImageDraw, ImageFont

from ocr_engine.tesseract import Tesseract, TesseractError


@pytest.fixture(scope="module")
def tess():
    return Tesseract()


def _image(text="Hello world", size=44) -> Image.Image:
    img = Image.new("RGB", (800, 140), (255, 255, 255))
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
    ImageDraw.Draw(img).text((30, 70), text, font=font, fill=(0, 0, 0), anchor="lm")
    return img


def test_reports_its_version(tess):
    assert tess.version.lower().startswith("tesseract")


def test_required_languages_are_installed(tess):
    assert {"eng", "ara", "jpn", "kor"} <= tess.available_langs()


def test_unknown_language_fails_loudly(tess):
    with pytest.raises(TesseractError) as excinfo:
        tess.ocr(_image(), lang="klingon")
    assert "klingon" in str(excinfo.value)


def test_missing_image_fails_loudly(tess):
    with pytest.raises(TesseractError):
        tess.ocr("/nonexistent/image.png", lang="eng")


def test_reads_simple_text_and_returns_word_rows(tess):
    result = tess.ocr(_image(), lang="eng", psm=7)
    assert "Hello" in result["text"]
    assert result["conf"] > 70
    assert all({"text", "conf", "left", "top", "width", "height"} <= set(row) for row in result["rows"])


def test_mean_conf_is_length_weighted(tess):
    rows = [{"text": "a", "conf": 0.0}, {"text": "abcdefghij", "conf": 100.0}]
    assert tess.mean_conf(rows) > 80
    assert Tesseract.mean_conf([]) == 0.0


def test_psm_changes_layout_mode(tess):
    result = tess.ocr(_image(), lang="eng", psm=6)
    assert result["psm"] == 6
    assert result["text"].strip()
