from PIL import Image, ImageDraw, ImageFont

from tests.helpers import font as font_file

from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine


def _page(text: str) -> Image.Image:
    img = Image.new("RGB", (1240, 1754), (255, 255, 255))
    font = ImageFont.truetype(font_file("latin"), 48)
    ImageDraw.Draw(img).text((100, 200), text, font=font, fill=(0, 0, 0))
    return img


def test_pdf_pages_are_read_in_order(tmp_path):
    path = tmp_path / "two_pages.pdf"
    _page("First page heading").save(path, save_all=True,
                                     append_images=[_page("Second page heading")])
    engine = OcrEngine(OcrConfig(lang="eng"))
    result = engine.pdf(str(path), dpi=150)
    assert len(result.pages) == 2
    assert "First" in result.pages[0].text
    assert "Second" in result.pages[1].text
    assert result.text.index("First") < result.text.index("Second")


def test_pdf_page_range(tmp_path):
    path = tmp_path / "three.pdf"
    _page("Page one").save(path, save_all=True,
                           append_images=[_page("Page two"), _page("Page three")])
    engine = OcrEngine(OcrConfig(lang="eng"))
    result = engine.pdf(str(path), dpi=120, last=1)
    assert len(result.pages) == 1
    assert "one" in result.pages[0].text
