import numpy as np
import pytest

from tests.helpers import font as font_file
from PIL import Image, ImageDraw, ImageFont

from ocr_engine import imageops


def _text_image(text="The quick brown fox", size=40, fill=(0, 0, 0), bg=(255, 255, 255),
                width=900, height=160) -> Image.Image:
    img = Image.new("RGB", (width, height), bg)
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", size)
    ImageDraw.Draw(img).text((30, height // 2), text, font=font, fill=fill, anchor="lm")
    return img


def test_otsu_separates_bimodal_image():
    img = _text_image()
    threshold = imageops.otsu_threshold(img)
    assert 10 < threshold < 245


def test_is_dark_reads_the_page_not_the_text():
    assert imageops.is_dark(_text_image(bg=(10, 10, 10), fill=(250, 250, 250)))
    assert not imageops.is_dark(_text_image())


def test_invert_flips_luminance():
    img = _text_image(bg=(10, 10, 10), fill=(250, 250, 250))
    inverted = imageops.invert(img)
    assert np.median(np.asarray(inverted.convert("L"))) > 128


def test_estimate_text_height_tracks_font_size():
    small = imageops.estimate_text_height(_text_image(size=20))
    large = imageops.estimate_text_height(_text_image(size=48))
    assert 8 <= small <= 30
    assert large > small


def test_upscale_for_text_scales_small_text():
    img = _text_image(size=14, height=60)
    scaled, factor, measured = imageops.upscale_for_text(img, target_height=36)
    assert measured < 20
    assert factor > 1.5
    assert scaled.width > img.width


def test_upscale_leaves_readable_text_alone():
    img = _text_image(size=48)
    scaled, factor, _ = imageops.upscale_for_text(img, target_height=36)
    assert factor == 1.0
    assert scaled.size == img.size


def test_ink_mask_ignores_dark_background():
    arr = np.full((100, 100), 12, dtype=np.uint8)
    arr[40:50, 20:80] = 250
    mask = imageops._ink_mask(arr.astype(np.float32))
    assert mask.sum() < arr.size * 0.2
    assert mask[45, 50]


def test_skew_is_not_invented_on_a_straight_line():
    assert abs(imageops.estimate_skew(_text_image())) <= 1.0


def test_deskew_corrects_rotation():
    img = _text_image()
    rotated = img.rotate(5.0, resample=Image.BICUBIC, fillcolor=(255, 255, 255), expand=True)
    angle = imageops.estimate_skew(rotated)
    assert -6.5 < angle < -3.0, angle
    fixed, applied = imageops.deskew(rotated)
    assert applied != 0.0


def test_deskew_leaves_a_straight_image_untouched():
    img = _text_image()
    fixed, applied = imageops.deskew(img)
    assert applied == 0.0
    assert fixed.size == img.size


def test_crop_band_positions():
    img = Image.new("RGB", (200, 100), (255, 255, 255))
    bottom = imageops.crop_band(img, 0.25, "bottom")
    top = imageops.crop_band(img, 0.25, "top")
    assert bottom.size == (200, 25) and top.size == (200, 25)


def test_crop_region_rejects_empty():
    img = Image.new("RGB", (100, 100))
    with pytest.raises(ValueError):
        imageops.crop_region(img, (0.5, 0.5, 0.5, 0.7))


def test_count_text_bands_one_line_vs_two():
    one = _text_image()
    two = Image.new("RGB", (900, 220), (255, 255, 255))
    font = ImageFont.truetype(font_file("latin"), 40)
    draw = ImageDraw.Draw(two)
    draw.text((30, 50), "First line here", font=font, fill=(0, 0, 0), anchor="lm")
    draw.text((30, 140), "Second line here", font=font, fill=(0, 0, 0), anchor="lm")
    assert imageops.count_text_bands(one) == 1
    assert imageops.count_text_bands(two) >= 2


def test_choose_psm_follows_layout():
    one = _text_image()
    assert imageops.choose_psm(one) == 7


def test_prepare_records_steps_and_crops_band():
    img = Image.new("RGB", (1200, 800), (20, 20, 20))
    prepared = imageops.prepare(img, band=("bottom", 0.25))
    assert prepared.image.height < 400
    assert any(step.startswith("band:") for step in prepared.meta["steps"])


def test_load_image_flattens_alpha(tmp_path):
    from PIL import Image as PILImage
    path = tmp_path / "alpha.png"
    img = PILImage.new("RGBA", (40, 40), (0, 0, 0, 0))
    img.save(path)
    loaded = imageops.load_image(path)
    assert loaded.mode == "RGB"
    assert np.asarray(loaded).min() == 255
