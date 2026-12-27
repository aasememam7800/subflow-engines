"""Image preparation: polarity, scale, skew, regions.

Everything here is deterministic and independent of the recogniser, so each
step can be tested on its own."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter, ImageOps

SUPPORTED_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".gif", ".ppm"}


def _damaged(path, exc):
    """A decode failure, named as a fact about the file.

    Chosen by exception type and by whether the error carries a filename, never by
    matching text: an UnidentifiedImageError is the bytes not being an image, and an
    OSError with no filename is the decoder failing part way through. An OSError that
    DOES carry a filename is a permission or path fault, which belongs to
    input_unreadable, so it is re-raised untouched."""
    from .errors import InputDamagedError

    return InputDamagedError(
        f"{Path(path).name} cannot be decoded as an image: {exc}. The file is damaged, "
        f"incomplete, or not the format its name claims: that is a fact about the "
        f"file, not a fault in this engine")


def load_image(path: str | Path, max_pixels: int | None = None) -> Image.Image:
    from .const import MAX_IMAGE_PIXELS
    from .errors import ImageTooLargeError

    from PIL import UnidentifiedImageError

    try:
        img = Image.open(path)
        cap = max_pixels or MAX_IMAGE_PIXELS
        if img.width * img.height > cap:
            raise ImageTooLargeError(
                f"{Path(path).name} is {img.width}x{img.height} = "
                f"{img.width * img.height} pixels, over this engine's cap of {cap}: "
                f"the read would spend minutes of recogniser time on one image")
        img.load()
    except ImageTooLargeError:
        raise
    except UnidentifiedImageError as exc:
        raise _damaged(path, exc) from None
    except OSError as exc:
        if getattr(exc, "filename", None):
            raise
        raise _damaged(path, exc) from None
    # a rotated phone photo came back as gibberish with status ok
    from PIL import ImageOps
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        background = Image.new("RGBA", img.size, (255, 255, 255, 255))
        background.alpha_composite(img)
        img = background
    return img.convert("RGB")


def load_frames(path: str | Path, max_pixels: int | None = None) -> list[Image.Image]:
    """Every frame of a multi-frame image. A two-page TIFF used to return page one
    and say ok, which is the worst of both: no error and missing content.

    The pixel cap is enforced here, not only in load_image: the engine's image path
    calls this function, so the cap lived in a branch nothing on that path ran. It
    is checked at open, before a frame is decoded, so an oversized page costs a
    header read rather than a copy of every pixel."""
    from PIL import Image, ImageOps, ImageSequence

    from .const import MAX_IMAGE_PIXELS
    from .errors import ImageTooLargeError

    from PIL import UnidentifiedImageError

    cap = max_pixels or MAX_IMAGE_PIXELS
    frames: list[Image.Image] = []
    try:
        opened = Image.open(path)
    except UnidentifiedImageError as exc:
        raise _damaged(path, exc) from None
    except OSError as exc:
        if getattr(exc, "filename", None):
            raise
        raise _damaged(path, exc) from None
    try:
        with opened:
            if opened.width * opened.height > cap:
                raise ImageTooLargeError(
                    f"{Path(path).name} is {opened.width}x{opened.height} = "
                    f"{opened.width * opened.height} pixels, over this engine's cap of "
                    f"{cap}: the read would spend minutes of recogniser time on one image")
            for frame in ImageSequence.Iterator(opened):
                copy = ImageOps.exif_transpose(frame.copy())
                if copy.mode in ("RGBA", "LA", "P"):
                    copy = copy.convert("RGBA")
                    background = Image.new("RGBA", copy.size, (255, 255, 255, 255))
                    background.alpha_composite(copy)
                    copy = background
                frames.append(copy.convert("RGB"))
    except ImageTooLargeError:
        raise
    except UnidentifiedImageError as exc:
        raise _damaged(path, exc) from None
    except OSError as exc:
        # the decode happens here, inside the iterator, not at open: a half-written
        # PNG opens fine and fails on the first frame with "image file is truncated",
        # which carried no filename and landed as internal_error - "a defect in this
        # engine" told to a user whose screenshot was still downloading
        if getattr(exc, "filename", None):
            raise
        raise _damaged(path, exc) from None
    return frames


def to_gray(img: Image.Image) -> Image.Image:
    return img.convert("L")


def otsu_threshold(gray: Image.Image | np.ndarray) -> int:
    arr = np.asarray(gray if isinstance(gray, np.ndarray) else to_gray(gray), dtype=np.uint8)
    hist = np.bincount(arr.ravel(), minlength=256).astype(np.float64)
    total = arr.size
    if total == 0:
        return 127
    sum_all = float((np.arange(256) * hist).sum())
    weight_bg = 0.0
    sum_bg = 0.0
    best_t, best_var = 127, -1.0
    for t in range(256):
        weight_bg += hist[t]
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += t * hist[t]
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_all - sum_bg) / weight_fg
        var = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if var > best_var:
            best_var, best_t = var, t
    return int(best_t)


def binarize(img: Image.Image, threshold: int | None = None) -> Image.Image:
    gray = to_gray(img)
    t = otsu_threshold(gray) if threshold is None else threshold
    return gray.point(lambda p: 255 if p > t else 0, mode="L")


def is_dark(img: Image.Image, threshold: float = 110.0) -> bool:
    """True when the page is mostly dark, i.e. text is probably light."""
    gray = np.asarray(to_gray(img).resize((min(256, img.width), max(1, int(256 * img.height / max(1, img.width))))), dtype=np.uint8)
    return float(np.median(gray)) < threshold


def invert(img: Image.Image) -> Image.Image:
    return ImageOps.invert(to_gray(img)).convert("RGB")


def autocontrast(img: Image.Image, cutoff: float = 1.0) -> Image.Image:
    return ImageOps.autocontrast(img.convert("RGB"), cutoff=cutoff)


def _merge_close_bands(bands: list[tuple[int, int]], gap_tolerance: float) -> list[tuple[int, int]]:
    """Join bands separated by less than `gap_tolerance` pixels.

    A single line of text with a descender is two bands otherwise, and the
    layout guess then treats a subtitle as a paragraph."""
    if not bands:
        return []
    merged = [list(bands[0])]
    for top, bottom in bands[1:]:
        if top - merged[-1][1] <= gap_tolerance:
            merged[-1][1] = bottom
        else:
            merged.append([top, bottom])
    return [(a, b) for a, b in merged]


def _row_bands(mask: np.ndarray, min_ink_ratio: float = 0.02) -> list[tuple[int, int]]:
    rows = mask.sum(axis=1)
    threshold = max(2, int(mask.shape[1] * min_ink_ratio))
    bands: list[tuple[int, int]] = []
    start: int | None = None
    for y, value in enumerate(rows):
        if value > threshold and start is None:
            start = y
        elif value <= threshold and start is not None:
            bands.append((start, y))
            start = None
    if start is not None:
        bands.append((start, len(rows)))
    return bands


def estimate_text_height(img: Image.Image, max_side: int = 900) -> int:
    """Median height of the text bands, in pixels of the given image.

    Ink is counted in both polarities, so light text on a dark page is measured
    too. Bands taller than half the page are treated as background, not text."""
    gray = to_gray(img).copy()
    gray.thumbnail((max_side, max_side), Image.LANCZOS)
    arr = np.asarray(gray, dtype=np.uint8)
    if arr.size == 0 or arr.shape[0] < 6:
        return 0
    threshold = otsu_threshold(arr)
    heights: list[int] = []
    for mask in (arr < threshold, arr > threshold):
        for top, bottom in _row_bands(mask):
            height = bottom - top
            if 3 <= height <= arr.shape[0] * 0.5:
                heights.append(height)
    if not heights:
        return 0
    heights.sort()
    return int(heights[len(heights) // 2])


def ink_ratio(img: Image.Image, max_side: int = 600) -> float:
    """Fraction of pixels that are ink.

    A page with none is blank, and a recogniser asked to read it will invent
    something; measuring first is cheaper than trusting the result."""
    gray = to_gray(img).copy()
    gray.thumbnail((max_side, max_side), Image.LANCZOS)
    arr = np.asarray(gray, dtype=np.float32)
    if arr.size == 0:
        return 0.0
    return float(_ink_mask(arr).sum()) / float(arr.size)


def has_ink(img: Image.Image, min_ratio: float = 0.0004) -> bool:
    return ink_ratio(img) >= min_ratio


def count_text_bands(img: Image.Image, max_side: int = 900) -> int:
    """How many separate horizontal text bands the image seems to have."""
    gray = to_gray(img).copy()
    gray.thumbnail((max_side, max_side), Image.LANCZOS)
    arr = np.asarray(gray, dtype=np.uint8)
    if arr.size == 0 or arr.shape[0] < 6:
        return 0
    threshold = otsu_threshold(arr)
    best = 0
    for mask in (arr < threshold, arr > threshold):
        bands = [b for b in _row_bands(mask) if 3 <= b[1] - b[0] <= arr.shape[0] * 0.5]
        if bands:
            heights = sorted(b[1] - b[0] for b in bands)
            tolerance = max(1.0, heights[len(heights) // 2] * 0.35)
            bands = _merge_close_bands(bands, tolerance)
        best = max(best, len(bands))
    return best


def choose_psm(img: Image.Image) -> int:
    """Page segmentation mode from the measured layout.

    One band is a line (7), a few bands are a block (6), anything more is a
    page (3). Guessing wrong here is the difference between correct reading
    order and nonsense on subtitle-like images."""
    return choose_psm_for_bands(count_text_bands(img))


def choose_psm_for_bands(bands: int) -> int:
    """The mode for a measured number of text bands, so the rule is testable."""
    if bands == 1:
        return 7
    if bands <= 12:
        # a single column of lines: psm 6 reads it as one block. psm 3 lets the
        # analyser invent blocks, which on CJK pages produced eight fragments
        # where four lines exist, and Korean went from 15.6% to 2.2% error the
        # moment the mode changed.
        return 6
    return 3


def upscale_for_text(
    img: Image.Image, target_height: int = 36, max_scale: float = 4.0
) -> tuple[Image.Image, float, int]:
    """Scale so the measured text height is near the recogniser's sweet spot."""
    measured = estimate_text_height(img)
    if measured <= 0:
        return img, 1.0, measured
    scale = target_height / measured
    scale = max(1.0, min(max_scale, scale))
    if scale < 1.15:
        return img, 1.0, measured
    new_size = (max(1, int(round(img.width * scale))), max(1, int(round(img.height * scale))))
    return img.resize(new_size, Image.LANCZOS), scale, measured


def downscale(img: Image.Image, max_width: int) -> tuple[Image.Image, float]:
    if img.width <= max_width:
        return img, 1.0
    scale = max_width / img.width
    return img.resize((max_width, max(1, int(round(img.height * scale)))), Image.LANCZOS), scale


def _ink_mask(arr: np.ndarray, threshold: int | None = None) -> np.ndarray:
    """The minority side of an Otsu split is the ink.

    Using the mean instead would count a dark page as one big ink blob, and a
    rotation would then look better than the truth."""
    t = otsu_threshold(arr) if threshold is None else threshold
    dark = arr < t
    light = arr > t
    if dark.sum() == 0 and light.sum() == 0:
        return np.zeros_like(dark)
    if dark.sum() == 0:
        # light text on a dark page: the ink is the minority side, and a page that
        # is one uniform tone has none. Returning the whole page as ink here is how
        # a blank page gets "read" as a number nobody wrote.
        return light if light.sum() < arr.size else np.zeros_like(dark)
    if light.sum() == 0:
        return dark if dark.sum() < arr.size else np.zeros_like(dark)
    return dark if dark.sum() <= light.sum() else light


def estimate_skew(img: Image.Image, max_angle: float = 8.0, step: float = 1.0) -> float:
    """Projection-profile skew estimate: the angle with the sharpest row profile."""
    small = to_gray(img).copy()
    small.thumbnail((900, 900), Image.LANCZOS)
    if small.width < 20 or small.height < 20:
        return 0.0
    small = _center(small)
    base = np.asarray(small, dtype=np.float32)
    ink = _ink_mask(base)
    if ink.sum() < 20:
        return 0.0
    threshold = otsu_threshold(base)
    fill = fill_color(small)
    best_angle, best_score = 0.0, -1.0
    angle = -max_angle
    while angle <= max_angle + 1e-9:
        rotated = small.rotate(angle, resample=Image.BILINEAR, fillcolor=fill, expand=False)
        arr = np.asarray(rotated, dtype=np.float32)
        mask = _ink_mask(arr, threshold)
        profile = mask.sum(axis=1).astype(np.float32)
        score = float(profile.var())
        if score > best_score:
            best_score, best_angle = score, angle
        angle += step
    return best_angle


def fill_color(img: Image.Image) -> int:
    """Median of the border pixels: the page's own background.

    Rotating with a white fill puts bright wedges on a dark page, and those
    wedges then look like text to any projection profile."""
    gray = np.asarray(to_gray(img), dtype=np.uint8)
    if gray.size == 0:
        return 255
    border = np.concatenate([gray[0, :], gray[-1, :], gray[:, 0], gray[:, -1]])
    return int(np.median(border))


def _center(img: Image.Image, keep: float = 0.76) -> Image.Image:
    """Central crop: rotation pads the corners, and those pads would dominate
    the projection profile."""
    w, h = img.width, img.height
    dx, dy = int(w * (1 - keep) / 2), int(h * (1 - keep) / 2)
    return img.crop((dx, dy, w - dx, h - dy))


def _projection_score(img: Image.Image, angle: float = 0.0) -> float:
    gray = to_gray(img).copy()
    gray.thumbnail((900, 900), Image.LANCZOS)
    gray = _center(gray)
    if angle:
        gray = gray.rotate(angle, resample=Image.BILINEAR, fillcolor=fill_color(gray), expand=False)
    arr = np.asarray(gray, dtype=np.float32)
    if arr.size == 0:
        return 0.0
    mask = _ink_mask(arr)
    return float(mask.sum(axis=1).astype(np.float32).var())


def deskew(
    img: Image.Image, max_angle: float = 8.0, step: float = 1.0, min_gain: float = 1.08
) -> tuple[Image.Image, float]:
    """Rotate only when the row profile clearly improves.

    On a single straight text line the projection is nearly flat, so a small
    rotation can score marginally better by accident. Requiring a real gain
    keeps straight images untouched."""
    angle = estimate_skew(img, max_angle=max_angle, step=step)
    if abs(angle) < step * 0.5:
        return img, 0.0
    base = _projection_score(img, 0.0)
    improved = _projection_score(img, angle)
    if base <= 0 or improved < base * min_gain:
        return img, 0.0
    fill = fill_color(img)
    return img.rotate(angle, resample=Image.BICUBIC, fillcolor=(fill, fill, fill), expand=True), angle


def crop_band(img: Image.Image, fraction: float, position: str = "bottom") -> Image.Image:
    fraction = max(0.02, min(1.0, fraction))
    height = int(round(img.height * fraction))
    if position == "top":
        return img.crop((0, 0, img.width, height))
    if position == "middle":
        top = (img.height - height) // 2
        return img.crop((0, top, img.width, top + height))
    return img.crop((0, img.height - height, img.width, img.height))


def crop_region(img: Image.Image, region: tuple[float, float, float, float]) -> Image.Image:
    """Crop by relative (left, top, right, bottom) in 0..1 coordinates."""
    l, t, r, b = region
    l = max(0.0, min(1.0, l)); r = max(0.0, min(1.0, r))
    t = max(0.0, min(1.0, t)); b = max(0.0, min(1.0, b))
    if r <= l or b <= t:
        raise ValueError(f"empty region {region}")
    return img.crop((int(img.width * l), int(img.height * t), int(img.width * r), int(img.height * b)))


def denoise(img: Image.Image, size: int = 3) -> Image.Image:
    return to_gray(img).filter(ImageFilter.MedianFilter(size=size)).convert("RGB")


def pad(img: Image.Image, pixels: int = 12, fill: tuple[int, int, int] = (255, 255, 255)) -> Image.Image:
    return ImageOps.expand(img, border=pixels, fill=fill)


@dataclass
class Prepared:
    image: Image.Image
    meta: dict


def prepare(
    img: Image.Image,
    *,
    band: tuple[str, float] | None = None,
    region: tuple[float, float, float, float] | None = None,
    do_deskew: bool = True,
    do_upscale: bool = True,
    target_text_height: int = 36,
    max_scale: float = 4.0,
    max_width: int = 2400,
    do_denoise: bool = False,
) -> Prepared:
    meta: dict = {"input_size": [img.width, img.height], "steps": []}
    offset = [0, 0]
    if region:
        l, t, r, b = region
        offset = [offset[0] + int(img.width * max(0.0, min(1.0, l))),
                  offset[1] + int(img.height * max(0.0, min(1.0, t)))]
        img = crop_region(img, region)
        meta["steps"].append(f"region{region}")
    if band:
        fraction = max(0.02, min(1.0, band[1]))
        height = int(round(img.height * fraction))
        if band[0] == "middle":
            offset[1] += (img.height - height) // 2
        elif band[0] != "top":
            offset[1] += img.height - height
        img = crop_band(img, band[1], band[0])
        meta["steps"].append(f"band:{band[0]}:{band[1]}")
    # what maps a box in the prepared image back to the picture that arrived: a
    # crop offset and a scale, so two frames are never mixed in one document
    meta["crop_offset"] = offset
    cropped_size = [img.width, img.height]
    img, scale = downscale(img, max_width)
    if scale != 1.0:
        meta["steps"].append(f"downscale:{scale:.2f}")
    img = autocontrast(img)
    if do_denoise:
        img = denoise(img)
        meta["steps"].append("denoise")
    if do_upscale:
        img, up, measured = upscale_for_text(img, target_height=target_text_height, max_scale=max_scale)
        meta["text_height_px"] = measured
        if up != 1.0:
            meta["steps"].append(f"upscale:{up:.2f}")
    angle = 0.0
    if do_deskew:
        img, angle = deskew(img)
        if angle:
            meta["steps"].append(f"deskew:{angle:+.0f}")
    meta["skew_angle"] = angle
    meta["prepared_size"] = [img.width, img.height]
    prepared_w, prepared_h = img.width, img.height
    source = meta["input_size"]
    # the prepared image is the crop: the divisor is the cropped width, not the
    # input width, or a region read lands its boxes outside the page
    scale = ((prepared_w / float(cropped_size[0])) if cropped_size[0] else 1.0)
    meta["coordinate_space"] = {
        "boxes_are_in": "input_image",
        "input_size": source,
        "prepared_size": [prepared_w, prepared_h],
        "cropped_size": cropped_size,
        "crop_offset": list(meta.get("crop_offset") or [0, 0]),
        "prepared_to_input": (f"input_x = crop_offset[0] + x / {scale:.6f}, "
                              f"input_y = crop_offset[1] + y / {scale:.6f}"),
    }
    return Prepared(image=img, meta=meta)
