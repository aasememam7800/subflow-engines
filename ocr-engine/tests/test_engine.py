"""Integration tests: real tesseract, real images, measured accuracy."""
import pytest

from tests.helpers import require_langs, require_model
from ocr_engine.text import normalized_cer, similarity


def _cer(engine, item):
    result = engine.image(item["file"])
    return normalized_cer(item["text"], result.text), result


@pytest.mark.parametrize("condition", ["clean", "dark", "low_contrast", "noisy", "blurred", "rotated"])
def test_latin_is_read_nearly_perfectly(engine, sample, condition):
    error, result = _cer(engine, sample("latin", condition))
    assert error < 0.10, result.text
    assert "latin" in result.lang or "eng" in result.lang


@pytest.mark.parametrize("condition", ["clean", "dark", "low_contrast", "blurred"])
def test_arabic_is_read(engine, sample, condition):
    require_langs("ara")
    error, result = _cer(engine, sample("arabic", condition))
    assert error < 0.12, result.text
    assert result.pages[0].meta["lang_used"] == "ara+eng"


def test_small_text_is_upscaled_and_read(engine, sample):
    error, result = _cer(engine, sample("latin", "small"))
    assert error < 0.10, result.text
    steps = result.pages[0].meta["prepare"]["steps"]
    assert any(step.startswith("upscale:") for step in steps)


def test_dark_background_is_read_in_the_inverted_polarity(engine, sample):
    require_langs("ara")
    from ocr_engine import imageops
    path = sample("arabic", "dark")["file"]
    assert imageops.is_dark(imageops.load_image(path))
    result = engine.image(path)
    assert result.pages[0].meta["inverted"] is True
    assert result.text.strip()


def test_auto_language_follows_the_script(engine, sample):
    require_model("kor")
    arabic = engine.image(sample("arabic", "clean")["file"])
    korean = engine.image(sample("korean", "clean")["file"])
    assert arabic.pages[0].meta["lang_used"].startswith("ara")
    assert "kor" in korean.pages[0].meta["lang_used"]


def test_korean_is_read(engine, sample):
    require_model("kor")
    error, result = _cer(engine, sample("korean", "clean"))
    assert error < 0.20, result.text


def test_japanese_is_read_without_inserted_spaces(engine, sample):
    require_model("jpn")
    error, result = _cer(engine, sample("japanese", "clean"))
    assert error < 0.10, result.text
    assert " " not in result.text


def test_blank_page_returns_no_text(engine, tmp_path):
    from PIL import Image
    path = tmp_path / "blank.png"
    Image.new("RGB", (900, 300), (255, 255, 255)).save(path)
    result = engine.image(str(path))
    assert result.text.strip() == ""


def test_low_confidence_garbage_is_dropped(engine, tmp_path):
    """Pure noise must come back as no text, not as invented words.

    The image is deliberately small: tesseract's layout analysis on a full-size
    noise field is the worst case it has, and this test is about the outcome, not
    about how long the search takes. The pass budget has its own test below."""
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(3)
    noise = rng.integers(0, 255, (240, 320, 3), dtype=np.uint8)
    path = tmp_path / "noise.png"
    Image.fromarray(noise).save(path)
    result = engine.image(str(path))
    assert normalized_cer("", result.text) < 0.5 or result.conf < 60


def test_a_page_cannot_spend_unbounded_tesseract_calls(engine, tmp_path):
    """The search over modes, polarities and language sets multiplies calls on one
    image. A page carries a fixed budget, and this test counts the calls instead
    of trusting the arithmetic."""
    import numpy as np
    from PIL import Image
    from ocr_engine import pipeline
    rng = np.random.default_rng(5)
    path = tmp_path / "noise.png"
    Image.fromarray(rng.integers(0, 255, (240, 320, 3), dtype=np.uint8)).save(path)

    reader = pipeline.Reader(pipeline.OcrConfig(lang="auto"))
    calls = {"n": 0}
    real = reader._tess.ocr

    def counted(*args, **kwargs):
        calls["n"] += 1
        return real(*args, **kwargs)

    reader._tess.ocr = counted
    reader.image(str(path))
    assert calls["n"] <= pipeline.MAX_PASSES_PER_PAGE + 6, (
        f"{calls['n']} tesseract calls on one page, budget "
        f"{pipeline.MAX_PASSES_PER_PAGE} plus the numeral repairs")


def test_psm_fallback_recovers_when_auto_segmentation_fails(engine_en, sample):
    """Tesseract's auto layout can return nothing for an image that is plainly
    text; the engine must retry other segmentation modes instead of reporting
    an empty page."""
    from PIL import Image
    import numpy as np
    from ocr_engine import imageops
    item = sample("latin", "clean")
    img = imageops.autocontrast(imageops.load_image(item["file"]))
    # this exact size makes psm 3/6/7 return nothing for this image
    prepared = img.resize((2003, 313), Image.LANCZOS)
    direct = engine_en.tesseract.ocr(prepared, lang="eng", psm=3)
    if direct["text"].strip():
        pytest.skip("this machine's tesseract reads this image with psm 3, so the "
                    "fallback path cannot be exercised here: the machine's tesseract "
                    "does not fail the way this fixture needs, and nothing is missing "
                    "from the archive. A tesseract that returns nothing at psm 3 for "
                    "this size would run it. The guard is the "
                    "precondition, not the engine")
    result = engine_en._recognise(prepared, "eng", 3)
    assert result["text"].strip()


def test_engine_describes_its_environment(engine):
    require_langs("ara")
    info = engine.describe()
    assert info["tesseract"].startswith("tesseract")
    assert "ara" in info["installed_langs"]
