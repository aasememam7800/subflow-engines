"""Build small videos with burned-in subtitles and known timings.

Frames are drawn with PIL (which shapes Arabic correctly) and encoded with
ffmpeg, so the ground truth is exact and the encoder's compression is real."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from tools.make_corpus import FONTS  # noqa: E402

RTL = {"arabic"}


def _frame(t: float, cues: list[tuple[float, float, str]], script: str,
           size: tuple[int, int]) -> Image.Image:
    width, height = size
    shade = int(18 + 10 * ((t * 0.7) % 1.0))
    img = Image.new("RGB", size, (shade, shade + 4, shade + 12))
    draw = ImageDraw.Draw(img)
    # a moving band, so the video is not a still image
    x = int((t * 60) % (width + 200)) - 100
    draw.rectangle([x, 0, x + 90, height], fill=(shade + 16, shade + 18, shade + 30))
    font = ImageFont.truetype(FONTS[script], 46)
    for start, end, text in cues:
        if start <= t < end:
            if script in RTL:
                draw.text((width - 60, height - 70), text, font=font, fill=(255, 255, 255),
                          anchor="rm", direction="rtl", language="ar",
                          stroke_width=3, stroke_fill=(0, 0, 0))
            else:
                draw.text((60, height - 70), text, font=font, fill=(255, 255, 255),
                          anchor="lm", stroke_width=3, stroke_fill=(0, 0, 0))
    return img


def build(path: str | Path, cues: list[tuple[float, float, str]], *, script: str = "latin",
          duration: float = 10.0, fps: int = 10, size: tuple[int, int] = (1280, 720)) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = path.parent / (path.stem + "_frames")
    frames_dir.mkdir(exist_ok=True)
    for index in range(int(duration * fps)):
        _frame(index / fps, cues, script, size).save(frames_dir / f"f{index:04d}.png")
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(fps),
         "-i", str(frames_dir / "f%04d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-crf", "20", str(path)],
        check=True, capture_output=True,
    )
    return path


if __name__ == "__main__":
    print(build("/tmp/demo.mp4", [(0.5, 3.5, "Hello world"), (4.0, 7.0, "Second line")]))
