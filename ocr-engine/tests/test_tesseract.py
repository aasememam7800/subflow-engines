import pytest
from PIL import Image, ImageDraw, ImageFont

from tests.helpers import font as font_file

from ocr_engine.tesseract import Tesseract, TesseractError


@pytest.fixture(scope="module")
def tess():
    return Tesseract()


def _image(text="Hello world", size=44) -> Image.Image:
    img = Image.new("RGB", (800, 140), (255, 255, 255))
    font = ImageFont.truetype(font_file("latin"), size)
    ImageDraw.Draw(img).text((30, 70), text, font=font, fill=(0, 0, 0), anchor="lm")
    return img


def test_reports_its_version(tess):
    assert tess.version.lower().startswith("tesseract")


def test_the_shipped_models_are_installed(tess):
    """eng and ara are what the package ships; the other seven are optional
    downloads. This used to require jpn and kor as well, which is true of a
    developer checkout with every model and false of the archive, so it failed on
    the shipped package for asserting something the product does not promise."""
    from tests.helpers import require_langs
    require_langs("eng", "ara")
    installed = tess.available_langs()
    assert {"eng", "ara"} <= installed, sorted(installed)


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
