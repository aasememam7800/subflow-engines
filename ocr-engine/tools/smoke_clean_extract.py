"""The check the conformance gate cannot be: does the package actually read?

A gate asserts that an engine honours the contract. It cannot assert that the
engine does its job, and this package once passed seventeen checks while being
unable to read a picture at all, because tessdata/configs was missing and tesseract
silently wrote nothing.

So: extract the archive to a directory that did not exist, unset every environment
variable the engine could lean on, render one image and one video, read both, and
fail if the text does not come back from either. The video read is here because the
missing-configs defect survived this check while it only read a picture: the video
path had its own guard, and that guard was not called.

    python3 tools/smoke_clean_extract.py /workspace/dist/ocr-engine-1.0.0-shipped.tar.gz
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

SENTENCE = "INVOICE 4711 total"


# The smoke test draws one line of Latin text, and it used to name the Debian DejaVu
# path outright: that exists on the builder and nowhere else, so on a Windows runner
# the archive was deleted rather than shipped, after every other check had passed
# (pack job 163988687454, "cannot open resource" from ImageFont.truetype). The font is
# resolved from the same candidates the corpus builder uses.
FONT_CANDIDATES = (
    str(Path(__file__).resolve().parent.parent / "fonts" / "DejaVuSans.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    str(Path(r"C:\Windows\Fonts") / "arial.ttf"),
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)


def _font_path() -> str:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    raise SystemExit("the smoke test draws a line of text and found no font: looked "
                     "for " + ", ".join(FONT_CANDIDATES))


def _render(path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (700, 160), "white")
    font = ImageFont.truetype(_font_path(), 44)
    ImageDraw.Draw(img).text((20, 50), SENTENCE, font=font, fill="black")
    img.save(path)


def _render_video(image: Path, path: Path) -> None:
    """Two seconds of the rendered line, encoded here with ffmpeg.

    The picture is drawn by Pillow and ffmpeg only encodes it. The first version
    asked drawtext to draw the text and name the font, and a Windows font path
    needs two levels of escaping to survive the filter parser; the pack run died
    on that (job 163996120895, "No option name near
    '/Windows/Fonts/arial.ttf'"). ffmpeg does not have to know about a font to
    encode a frame, and the read being checked here is the video path, not
    drawtext."""
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-loop", "1", "-framerate", "2", "-i", str(image),
                    "-t", "2", "-r", "2", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(path)],
                   check=True, timeout=120)


def undeclared(archive_root: Path) -> list[str]:
    """Every module the package imports outside the standard library, against the
    requirements.txt that ships with it. A package that imports numpy without
    saying so cannot be imported by an app that installs it."""
    import ast
    import sys

    declared = set()
    requirements = archive_root / "requirements.txt"
    if requirements.exists():
        for line in requirements.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                declared.add(line.split(">")[0].split("=")[0].split("<")[0].strip().lower())
    if not declared:
        return ["requirements.txt is missing or lists nothing"]

    aliases = {"PIL": "pillow"}
    stdlib = set(sys.stdlib_module_names)
    missing = set()
    for path in (archive_root / "ocr_engine").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module.split(".")[0]]
            for name in names:
                if name in stdlib or name == "ocr_engine":
                    continue
                package = aliases.get(name, name).lower()
                if package not in declared:
                    missing.add(f"{name} (from {path.name})")
    return sorted(missing)


def main(archive: str) -> int:
    work = Path(tempfile.mkdtemp(prefix="smoke-"))
    target = work / "package"
    if target.exists():
        print(f"FAIL: {target} pre-existed, so this is not a clean extract")
        return 2
    target.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(target)
    missing = undeclared(target)
    if missing:
        print("FAIL: the package imports modules it does not declare: "
              + ", ".join(missing))
        return 1
    print("declared dependencies cover every third-party import")
    image = work / "smoke.png"
    _render(image)
    video = work / "smoke.mp4"
    try:
        _render_video(image, video)
    except Exception as exc:                      # ffmpeg is a declared dependency
        print(f"FAIL: could not build the smoke video: {exc}")
        return 1

    env = {key: value for key, value in os.environ.items()
           if key not in ("OCR_TESSDATA", "OCR_TESSERACT", "OCR_FFMPEG")}
    env["PYTHONPATH"] = str(target)
    script = f"""
import json, sys, tempfile
from pathlib import Path
from ocr_engine import create_engine
state = tempfile.mkdtemp()
engine = create_engine(state_path=str(Path(state) / 'state'))
def read(engine, name, kind, path, options):
    result = engine.run({{"job_id": name, "operation": "read",
                         "inputs": [{{"kind": kind, "path": path}}],
                         "options": options,
                         "outputs_dir": str(Path(state) / name)}})
    text = ""
    for output in result["outputs"]:
        if output["kind"] == "text":
            text = Path(output["path"]).read_text(encoding="utf-8")
    return {{"status": result["status"],
            "errors": [e["code"] for e in result["errors"]],
            "text": text.strip()}}

out = {{"image": read(engine, "smoke-image", "image", {str(image)!r},
                     {{"lang": "en"}}),
       "video": read(engine, "smoke-video", "video", {str(video)!r},
                     {{"lang": "en", "fps": 2}})}}
print(json.dumps(out))
"""
    proc = subprocess.run([sys.executable, "-c", script], cwd=str(target),
                          env=env, capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        print("FAIL: the engine could not be run from the archive")
        print((proc.stderr or proc.stdout)[-2000:])
        return 1
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    print(json.dumps(report))
    failed = [name for name in ("image", "video")
              if report[name]["status"] != "ok" or not report[name]["text"]]
    if failed:
        print("FAIL: the package did not read a rendered sentence from "
              + " and ".join(failed) + " with nothing but the archive and a "
              "tesseract binary on the machine")
        return 1
    print("PASS: the package reads a picture and a video with no environment "
          "variables set")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1]))
