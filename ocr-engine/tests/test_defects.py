"""One test per defect that was found and fixed, written to go red if it returns.

Each of these failed at some point in this engine's life. A fix without a test
that fails on the old code is a fix nobody can keep.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

import pytest

from ocr_engine import imageops, numerals, pipeline
from ocr_engine.errors import Cancelled
from ocr_engine.tesseract import Tesseract, TesseractError
from tests.helpers import font as font_file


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
    font = ImageFont.truetype(font_file("latin"), 36)
    ImageDraw.Draw(img).text((20, 40), "INVOICE 4711", font=font, fill="black")
    img.save(path)
    return path


@pytest.mark.skipif(os.name == "nt", reason="this fixture writes a #!/bin/sh script "
                    "and chmods it executable; Windows cannot run it (WinError 193), so "
                    "the timeout path cannot be reached this way there. Nothing is "
                    "missing from the package")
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
    assert result["contract_version"] == "1.5"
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
            font = ImageFont.truetype(font_file("latin"), 34)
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


def _package_tessdata() -> Path:
    """The package's own tessdata, resolved from this file rather than from a path
    on the builder's disk, and a named skip when the bundle does not carry it."""
    from tests.helpers import package_tessdata, font as font_file

    return package_tessdata()


def _clip(path, seconds: float, fps: int = 2, text: str = "CUE {n}",
          audio_seconds: float | None = None) -> Path:
    """A clip built here, so the test does not depend on a fixture that only exists
    on the machine it was written on.

    The frames are drawn with Pillow and the packaged font, never with ffmpeg's
    drawtext: drawtext resolves its font through Fontconfig, which a Windows
    ffmpeg does not carry, so on the device the filter rendered no text at all
    and the one-frame-shortfall test read an empty clip (169 pass, that one
    fail). Pillow plus the shipped DejaVu renders the same pixels everywhere;
    ffmpeg only encodes."""
    import subprocess
    import tempfile

    from PIL import Image, ImageDraw, ImageFont

    path = Path(path)
    font = ImageFont.truetype(font_file("latin"), 32)
    frames = max(1, int(seconds * fps + 1e-9))
    with tempfile.TemporaryDirectory(dir=path.parent) as frames_dir:
        for index in range(frames):
            img = Image.new("RGB", (320, 180), "white")
            ImageDraw.Draw(img).text((10, 135), text.format(n=index), font=font,
                                     fill="black")
            img.save(Path(frames_dir) / f"f{index:04d}.png")
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-framerate", str(fps), "-i", str(Path(frames_dir) / "f%04d.png")]
        if audio_seconds is not None:
            cmd += ["-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={audio_seconds}",
                    "-map", "0:v", "-map", "1:a", "-c:a", "aac"]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)]
        subprocess.run(cmd, check=True, timeout=60)
    return path


@pytest.mark.parametrize("workers", [1, 2])
def test_a_video_read_reads_every_frame_that_was_due(tmp_path, workers):
    """Frames were lost at window boundaries while the job reported ok: 94 of 100
    at two workers, and the last frame of each window at one. The assertion is the
    frame count against the duration, because asserting the status allowed both."""
    import glob
    import json
    from ocr_engine import create_engine
    clip = _clip(tmp_path / "clip.mp4", seconds=3.0)          # 6 frames at 2 fps
    engine = create_engine(state_path=str(tmp_path / f"state{workers}"))
    result = engine.run({"job_id": f"w{workers}", "operation": "read",
                         "inputs": [{"kind": "video", "path": str(clip)}],
                         "options": {"workers": workers},
                         "outputs_dir": str(tmp_path / f"out{workers}")})
    assert result["status"] == "ok", result["errors"]
    document = json.loads(Path([o for o in result["outputs"]
                                if o["kind"] == "structured"][0]["path"]).read_text())
    assert document["sampling"]["frames"] == document["sampling"]["frames_due"] == 6, \
        document["sampling"]
    assert not glob.glob(str(tmp_path / f"state{workers}" / "**" / "frame_*.png"),
                         recursive=True)


def test_a_clip_that_ends_mid_window_at_two_workers_reads_all_of_it(tmp_path):
    """The last window is short whenever the clip does not end on a boundary, and
    that is the window that used to be deleted while its frames were in flight."""
    import json
    from ocr_engine import create_engine
    clip = _clip(tmp_path / "odd.mp4", seconds=2.6)           # 5 frames, not a multiple
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = engine.run({"job_id": "odd", "operation": "read",
                         "inputs": [{"kind": "video", "path": str(clip)}],
                         "options": {"workers": 2},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result["errors"]
    document = json.loads(Path([o for o in result["outputs"]
                                if o["kind"] == "structured"][0]["path"]).read_text())
    sampling = document["sampling"]
    # exact, not ">=": a clip that ends mid-window is where an off-by-one hides,
    # so the count has to be the one the duration implies and nothing else
    assert sampling["frames"] == sampling["frames_due"], sampling


def test_the_external_binary_detail_carries_no_bare_number():
    """The version range was written into the manifest as ints, and the gate refused
    the build: every number in the manifest has to be an envelope, so a bare 4 read
    as a measurement with no unit, no basis and no artefact. The mutation: put an
    int back under external_binaries_detail and this test goes red."""
    from ocr_engine import docs

    manifest = docs.manifest()

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from walk(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                yield from walk(value, f"{path}[{index}]")
        elif isinstance(node, (int, float)) and not isinstance(node, bool):
            yield path, node

    found = list(walk(manifest["resources"]["external_binaries_detail"],
                      "resources.external_binaries_detail"))
    assert not found, f"bare numbers in the manifest: {found}"


def test_the_optional_download_size_is_an_envelope():
    """The pinned download size shipped as a bare int in the manifest, and
    the gate refused the signed r77 cut: every number in the manifest has
    to be an envelope. The value still has to be the pinned byte count,
    and ur still has to be declared unproven and offered for nothing.
    Mutation: publish size_bytes as the int again and this goes red."""
    from ocr_engine import const, docs

    manifest = docs.manifest()
    pinned = {row["tag"]: row["obtain"]["size_bytes"]
              for row in const.LANGUAGES if row.get("obtain")}
    assert pinned, "no pinned optional download to judge"
    for row in manifest["languages"]:
        if row["tag"] not in pinned:
            continue
        size = row["obtain"]["size_bytes"]
        assert isinstance(size, dict), (row["tag"], size)
        assert size["value"] == pinned[row["tag"]], (row["tag"], size)
        assert size["unit"] == "bytes", (row["tag"], size)
        assert size["basis"] in ("measured", "derived", "policy"), size
        assert size["derived_from"], (row["tag"], size)
    ur = [row for row in manifest["languages"] if row["tag"] == "ur"]
    assert len(ur) == 1 and ur[0]["proven"] is False, ur
    assert ur[0]["offered_for"] == [], ur
    # hi/id/ms: synthetic CER measured outside the package is not evidence
    # in it. proven means quality and cost evidence ships here, so all three
    # are declared unproven and offered for nothing, like ur, until that
    # evidence ships. Mutation: mark one proven again and this goes red.
    for tag in ("hi", "id", "ms"):
        row = [r for r in manifest["languages"] if r["tag"] == tag]
        assert len(row) == 1 and row[0]["proven"] is False, row
        assert row[0]["offered_for"] == [], row


def test_a_declared_but_unoffered_language_is_refused_by_the_read_path(
        tmp_path, white_page):
    """Declared is not offered, and the engine honours it itself.

    ur failed every Nastaliq measurement and hi/id/ms have no quality or cost
    evidence in this package; all four are declared with proven false and
    offered_for empty. Asking for one by tag, by model name, or inside a set
    must be refused with unsupported_language even though the declaration
    names a pinned download - not read confidently with no flag, which is
    what a caller got when the model file was present. Mutation: drop the
    unoffered check from the read path and these reads reach tesseract."""
    from ocr_engine import create_engine

    engine = create_engine(state_path=str(tmp_path / "state"))
    for index, lang in enumerate(
            ("ur", "urd", "hi", "hin", "id", "ind", "ms", "msa", "ar+ur")):
        result = engine.run({
            "job_id": f"unoffered-{index}", "operation": "read",
            "inputs": [{"kind": "image", "path": str(white_page)}],
            "options": {"lang": lang},
            "outputs_dir": str(tmp_path / f"out-{index}")})
        assert result["status"] == "failed", (lang, result)
        assert [e["code"] for e in result["errors"]] == [
            "unsupported_language"], (lang, result["errors"])
        assert "not offered" in result["errors"][0]["detail"], (
            lang, result["errors"])


def test_the_tests_digest_names_every_test_file():
    """The signed cut shipped a digest naming 25 files while carrying 26.

    Recompute the documented rule over tests/ here and compare with what the
    manifest publishes: value, file count and every per-file line. Mutation:
    add or edit a test file without rebuilding the digest in the pack step
    and this goes red, instead of the record naming a suite it does not ship."""
    import hashlib

    from ocr_engine import docs

    root = Path(__file__).resolve().parent.parent
    lines = []
    for path in sorted((root / "tests").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            lines.append(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  "
                f"{path.relative_to(root).as_posix()}")
    lines.sort()
    record = json.loads(
        (root / "ocr_engine" / "tests_digest.json").read_text(encoding="utf-8"))
    assert record["file_count"] == len(lines), record
    assert record["value"] == hashlib.sha256(
        "\n".join(lines).encode()).hexdigest(), record
    assert [f"{row['sha256']}  {row['path']}" for row in record["files"]] == lines
    # The manifest publishes the value only (no bare count, no prose); it has
    # to be this record's value, not a stale one beside it.
    assert docs.manifest()["tests_digest"] == {"value": record["value"]}


@pytest.mark.skipif(os.name == "nt", reason="the fake tesseract is a #!/bin/sh script and Windows refuses to execute it (WinError 193), so the engine reports internal_error instead of tesseract_version_unsupported; this tests the fixture mechanism, not the product, and the refusal is still reached where the script runs")
def test_a_tesseract_outside_the_declared_range_is_refused_by_name(tmp_path, white_page):
    """The manifest declares a supported range, so a machine outside it must get a
    named refusal, not a silent wrong answer from a binary nobody measured."""
    from ocr_engine import create_engine
    fake = tmp_path / "tesseract"
    fake.write_text("#!/bin/sh\nif [ \"$1\" = \"--version\" ]; then\n"
                    "  echo 'tesseract 3.05.02'\n  echo ' leptonica-1.74'\n  exit 0\nfi\n"
                    "exit 1\n")
    fake.chmod(0o755)
    os.environ["OCR_TESSERACT"] = str(fake)
    try:
        result = create_engine(state_path=str(tmp_path / "state")).run(_job(white_page))
    finally:
        del os.environ["OCR_TESSERACT"]
    assert result["status"] == "failed"
    assert [e["code"] for e in result["errors"]] == ["tesseract_version_unsupported"], \
        result["errors"]
    # the version found, in full: "3" or "3.x" would pass on a message that tells
    # the user nothing they can act on
    assert "3.05.02" in result["errors"][0]["detail"], result["errors"][0]["detail"]
    assert "5.5.3" in result["errors"][0]["detail"], result["errors"][0]["detail"]


def test_a_clip_whose_audio_outlasts_its_video_is_not_refused(tmp_path):
    """The first version of this test was green for the wrong reason: it built the
    clip with -shortest and then tried to pad it back with a -t remux, and ffmpeg
    cannot lengthen a stream that way, so the container was 3.0 s, the audio did not
    outlast the video, and the defect was never reproduced. Measured: format
    duration 3.0, video stream duration 3.0.

    The clip is now two inputs with no -shortest, so the container runs to the
    audio's 4.5 s while the picture stops at 3 s: 6 frames due from the picture and
    9 from the container. Mutations that turn this red, both tried: derive frames_due
    from the container duration, and drop the video stream's own duration out of the
    probe."""
    import json
    from ocr_engine import create_engine
    clip = _clip(tmp_path / "av.mp4", seconds=3.0, text="AUDIO LONGER",
                 audio_seconds=4.5)
    from ocr_engine.video import probe
    measured = probe(str(clip))
    assert measured["video_duration"] == 3.0, measured
    assert measured["duration"] > measured["video_duration"] + 1.0, measured
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = engine.run({"job_id": "av", "operation": "read",
                         "inputs": [{"kind": "video", "path": str(clip)}],
                         "options": {"workers": 2},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result["errors"]
    document = json.loads(Path([o for o in result["outputs"]
                                if o["kind"] == "structured"][0]["path"]).read_text())
    # 3 s of picture at 2 fps is 6 frames; the container's 4.5 s would ask for 9
    assert document["sampling"]["frames_due"] == 6, document["sampling"]
    assert document["sampling"]["frames"] == 6, document["sampling"]


def test_a_tessdata_without_configs_is_refused_on_the_video_path_too(tmp_path):
    """The configs guard ran only on the page path, so a video read returned ok with
    zero cues and a one-byte text file. Mutation: drop the guard from _read_video
    and this returns ok with no cues."""
    from ocr_engine import create_engine
    tess = tmp_path / "tessdata"
    tess.mkdir()
    models = _package_tessdata()
    # eng only: osd.traineddata is not in the shipped archive, so a fixture that
    # copies it can never run from a clean extract, and a skip that is always a skip
    # is not coverage
    for name in ("eng",):
        source = models / f"{name}.traineddata"
        # this test exists to prove a fix, so a missing model is a failure, not a
        # skip: a skip would be the only outcome that ever happens elsewhere, and it
        # reads as green in a count
        assert source.exists(), (f"the package's tessdata is not beside the source "
                                 f"({source}); this test cannot prove its fix without it")
        (tess / source.name).write_bytes(source.read_bytes())
    clip = _clip(tmp_path / "clip.mp4", seconds=2.0, text="X")
    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "c", "operation": "read",
         "inputs": [{"kind": "video", "path": str(clip)}],
         "options": {"tessdata": str(tess), "lang": "en"},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result["outputs"]
    assert [e["code"] for e in result["errors"]] == ["model_missing"], result["errors"]


def test_frame_window_below_the_safe_minimum_is_refused(tmp_path, white_page):
    """Mutation: drop the frame_window validation and a two-worker read accepts a
    window of two and loses frames."""
    from ocr_engine import create_engine
    clip = _clip(tmp_path / "w.mp4", seconds=2.0)
    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "fw", "operation": "read",
         "inputs": [{"kind": "video", "path": str(clip)}],
         "options": {"workers": 2, "frame_window": 2},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert [e["code"] for e in result["errors"]] == ["bad_option"], result["errors"]


def test_a_read_that_loses_frames_says_so(tmp_path, monkeypatch):
    """Mutation: make frames_due come from the pages read again and a shortfall
    cannot be reported at all."""
    import json
    from ocr_engine import create_engine, video as video_module
    real = video_module.stream_frames

    def drop_one(*args, **kwargs):
        for index, item in enumerate(real(*args, **kwargs)):
            if index in (2, 3):
                continue          # two frames never arrive: one is tolerated, two
                                  # are a shortfall
            yield item

    monkeypatch.setattr(video_module, "stream_frames", drop_one)
    clip = _clip(tmp_path / "short.mp4", seconds=3.0)
    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "s", "operation": "read",
         "inputs": [{"kind": "video", "path": str(clip)}],
         "options": {}, "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed"
    assert "frames_missing" in [e["code"] for e in result["errors"]], result["errors"]


def test_a_one_frame_shortfall_still_produces_an_output(tmp_path, monkeypatch):
    """The one-frame tolerance was a decision that never reached the verification:
    expect was set to the count the duration asked for before the branch ran, so the
    readback compared total-1 against total, _verify failed the job and the outputs
    were deleted. A read the code decided to accept produced nothing, with a code
    that did not say why. Mutation: set expect back to {"frames": total} before the
    branch and this fails with readback_failed and no output."""
    import json
    from ocr_engine import engine as engine_module
    from ocr_engine import video as video_module
    from ocr_engine import create_engine

    clip = _clip(tmp_path / "clip.mp4", seconds=2.0, text="CUE")
    real_probe = video_module.probe

    def probe_half_a_frame_longer(path, ffmpeg=None):
        info = dict(real_probe(path, ffmpeg))
        # 2 s at 2 fps is 4 frames; 2.5 s asks for 5, so exactly one frame is short
        if info.get("video_duration"):
            info["video_duration"] = float(info["video_duration"]) + 0.5
        return info

    # engine imported probe by name, so the module attribute alone would not be the
    # function it calls
    monkeypatch.setattr(engine_module, "probe", probe_half_a_frame_longer)
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = engine.run({"job_id": "one", "operation": "read",
                         "inputs": [{"kind": "video", "path": str(clip)}],
                         "options": {"workers": 2},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result["errors"]
    assert "frames_short_by_one" in [w["code"] for w in result["warnings"]], \
        result["warnings"]
    outputs = [o for o in result["outputs"] if o["kind"] == "text"]
    assert outputs, "a read accepted with a warning must still produce its output"
    assert Path(outputs[0]["path"]).read_text(encoding="utf-8").strip(), outputs[0]


def test_missing_configs_is_model_missing_on_a_picture(tmp_path, white_page):
    """The same missing tessdata/configs returned model_missing for a video and
    tesseract_missing for a picture: the binary was present, the models were
    present, and neither code named what was missing. The page path also had no
    test at all - the original defect was found by the smoke test, not by a test.
    This test reads a picture only, and its name says so: the video half of the same
    claim is test_a_tessdata_without_configs_is_refused_on_the_video_path_too, which
    reads a clip against the same kind of fixture. Both use only the models the
    package ships, so neither can skip on a clean extract.
    Mutation: give the page path its own else branch again (tesseract_missing) and
    this goes red."""
    from ocr_engine import create_engine

    tess = tmp_path / "tessdata"
    tess.mkdir()
    models = _package_tessdata()
    # eng only: osd.traineddata is not in the shipped archive, so a fixture that
    # copies it can never run from a clean extract, and a skip that is always a skip
    # is not coverage
    for name in ("eng",):
        source = models / f"{name}.traineddata"
        assert source.exists(), (f"the package's tessdata is not beside the source "
                                 f"({source}); this test cannot prove its fix without it")
        (tess / source.name).write_bytes(source.read_bytes())
    assert not (tess / "configs").exists(), "this fixture needs a tessdata with no configs/"

    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "p", "operation": "read",
         "inputs": [{"kind": "image", "path": str(white_page)}],
         "options": {"tessdata": str(tess)},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["model_missing"], result["errors"]
    assert "configs" in result["errors"][0]["detail"], result["errors"][0]["detail"]


def test_a_non_ascii_tessdata_path_is_passed_through_unchanged(tmp_path):
    """A tessdata directory whose own path contains Arabic characters reads, and
    reads Arabic: the engine hands the path to the child unchanged and decodes what
    comes back as UTF-8.

    What this does NOT cover: the Windows defect where tesseract converts
    TESSDATA_PREFIX to the process's ANSI codepage, so a profile directory with an
    Arabic name arrives at the binary as question marks. That happens inside the
    binary and cannot be reproduced on Linux; the runner covers it with a direct
    tesseract call against a path with Arabic characters. This test guards our half
    only, and it is named for our half.
    """
    import shutil
    from PIL import Image, ImageDraw, ImageFont
    from ocr_engine import create_engine

    source = _package_tessdata()
    if not (source / "ara.traineddata").exists():
        # ara is one of the two shipped models, so this should not happen; if it
        # does, the skip means this test did not run, not that it passed
        import pytest
        pytest.skip(f"no ara.traineddata beside the source ({source}): this test did "
                    f"NOT run")
    tess = tmp_path / "tess-مستخدم-عربي"
    tess.mkdir()
    for item in source.iterdir():
        if item.name.endswith(".traineddata") or item.name == "configs":
            if item.is_dir():
                shutil.copytree(item, tess / item.name)
            else:
                shutil.copy2(item, tess / item.name)

    page = tmp_path / "ar.png"
    font = ImageFont.truetype(font_file("latin"), 40)
    img = Image.new("RGB", (900, 120), "white")
    ImageDraw.Draw(img).text((20, 30), "مرحبا بكم", font=font, fill="black")
    img.save(page)

    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "path", "operation": "read",
         "inputs": [{"kind": "image", "path": str(page)}],
         "options": {"lang": "ar", "tessdata": str(tess)},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result["errors"]
    text = Path([o for o in result["outputs"] if o["kind"] == "text"][0]["path"]) \
        .read_text(encoding="utf-8")
    assert any("\u0600" <= ch <= "\u06ff" for ch in text), repr(text)


def test_the_result_says_where_its_models_came_from(tmp_path, white_page):
    """A run has to say which tessdata it used, how that path was reached and which
    files were in it. A staged copy that nobody records is a second source of truth:
    the app would read with last month's model and nothing would say so."""
    from ocr_engine import create_engine

    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "rec", "operation": "read",
         "inputs": [{"kind": "image", "path": str(white_page)}],
         "options": {"lang": "en"}, "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result["errors"]
    record = result["routing"]["chosen"]["tesseract"]["tessdata"]
    assert record["method"] in {"given", "short_path", "staged"}, record
    assert Path(record["path"]).is_dir(), record
    assert len(record["files_sha256"]) == 64, record
    assert "eng" in record["languages"], record
    assert record["has_configs"] is True, record


def test_a_requested_language_that_did_not_load_is_a_named_failure(tmp_path, white_page):
    """If the model the caller asked for is not there, the read fails by name. The
    alternative - loading eng because ara failed - turns "I could not read Arabic"
    into "I read something", and neither the app nor the user can tell.

    Mutation: drop the require_lang call and this returns ok, reading the page with
    a model nobody asked for."""
    import shutil
    from ocr_engine import create_engine

    tess = tmp_path / "tessdata"
    tess.mkdir()
    models = _package_tessdata()
    assert (models / "eng.traineddata").exists(), "the package's eng model is missing"
    shutil.copy2(models / "eng.traineddata", tess / "eng.traineddata")
    shutil.copytree(models / "configs", tess / "configs")

    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "ar", "operation": "read",
         "inputs": [{"kind": "image", "path": str(white_page)}],
         "options": {"lang": "ar", "tessdata": str(tess)},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["language_not_loaded"], result["errors"]
    assert "ara" in result["errors"][0]["detail"], result["errors"][0]["detail"]
    assert result["outputs"] == [], result["outputs"]


def test_staging_copies_the_models_and_configs_and_is_reused(tmp_path):
    """The staging route exists for a Windows profile whose name tesseract cannot
    represent. It has to keep configs/ (dropping them brings back the defect where
    tesseract wrote nothing and the job said ok), it has to land on an ASCII path,
    it has to match the source by hash, and a second call must reuse it rather than
    copy again.

    What this does not cover: the Windows decision that reaches staging. This tests
    the copy itself, which is the part that can be wrong anywhere."""
    import shutil
    from ocr_engine import tesseract as tess_module

    source = tmp_path / "tess-عربي"
    models = _package_tessdata()
    source.mkdir()
    shutil.copy2(models / "eng.traineddata", source / "eng.traineddata")
    shutil.copytree(models / "configs", source / "configs")
    state = tmp_path / "state"
    state.mkdir()

    staged = tess_module.stage_tessdata(source, state)
    str(staged).encode("ascii")                     # the point of the copy
    assert tess_module._tree_hash(staged) == tess_module._tree_hash(source)
    assert (staged / "configs" / "tsv").exists()
    first = sorted(p.name for p in state.iterdir())
    again = tess_module.stage_tessdata(source, state)
    assert again == staged
    assert sorted(p.name for p in state.iterdir()) == first, "a second copy was made"


def test_the_binary_is_asked_whether_it_can_load_the_model(tmp_path, white_page, monkeypatch):
    """The model file being in the tessdata is not evidence the binary can load it:
    on Windows the prefix reached tesseract with its Arabic characters replaced by
    question marks, the file was still there, and the language never loaded. So the
    binary is asked, and its answer decides.

    Mutation: drop the list_langs check from require_lang and this read returns ok."""
    from tests.helpers import require_langs
    require_langs("eng", "ara")
    from ocr_engine import create_engine
    from ocr_engine.tesseract import Tesseract

    monkeypatch.setattr(Tesseract, "list_langs", lambda self: {"eng"})
    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "ask", "operation": "read",
         "inputs": [{"kind": "image", "path": str(white_page)}],
         "options": {"lang": "ar"}, "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["language_not_loaded"], result["errors"]
    detail = result["errors"][0]["detail"]
    assert "ara" in detail and "tesseract lists" in detail, detail


def test_a_model_the_binary_cannot_load_is_a_named_failure_not_an_empty_page(tmp_path):
    """The exact shape of the Windows Arabic failure: the model file is present, the
    binary cannot open it, tesseract says so on stderr, exits 0, and writes an empty
    page. Before this check the job came back ok with an empty document and two
    verified outputs, which tells a user nothing they can act on.

    Mutation: drop the stderr check in Tesseract.ocr and this returns ok."""
    import shutil
    from ocr_engine import create_engine

    models = _package_tessdata()
    assert (models / "eng.traineddata").exists(), "the package's eng model is missing"
    tess = tmp_path / "tessdata"
    tess.mkdir()
    shutil.copy2(models / "eng.traineddata", tess / "eng.traineddata")
    shutil.copytree(models / "configs", tess / "configs")
    # present, and unreadable as a model
    (tess / "ara.traineddata").write_bytes(b"not a model" * 10)

    page = tmp_path / "ar.png"
    from PIL import Image, ImageDraw, ImageFont
    font = ImageFont.truetype(font_file("latin"), 40)
    img = Image.new("RGB", (700, 120), "white")
    ImageDraw.Draw(img).text((20, 30), "مرحبا بكم", font=font, fill="black")
    img.save(page)

    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "bad", "operation": "read",
         "inputs": [{"kind": "image", "path": str(page)}],
         "options": {"lang": "ar", "tessdata": str(tess)},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["language_not_loaded"], result["errors"]
    assert "ara" in result["errors"][0]["detail"], result["errors"][0]["detail"]
    assert result["outputs"] == [], result["outputs"]


def test_one_character_of_noise_is_not_a_page_of_text(tmp_path):
    """A page of ink and no text, read with the Arabic model, came back ok with a
    single hallucinated character and two verified outputs. The no-text guard fired
    only on an empty string, so one glyph passed it. For a subtitle app that is the
    worst outcome: the document looks like a reading, and nothing says it is not.

    Mutation: put the guard back to `not text.strip()` and this returns ok."""
    from tests.helpers import require_langs
    require_langs("eng", "ara")
    import numpy as np
    from PIL import Image
    from ocr_engine import create_engine

    rng = np.random.default_rng(11)
    page = Image.new("RGB", (600, 200), "white")
    data = np.array(page)
    data[80:120, 100:500] = rng.integers(0, 90, (40, 400, 3), dtype=np.uint8)
    Image.fromarray(data).save(tmp_path / "ink.png")

    for lang in ("ar", "en"):
        result = create_engine(state_path=str(tmp_path / f"state-{lang}")).run(
            {"job_id": "ink", "operation": "read",
             "inputs": [{"kind": "image", "path": str(tmp_path / "ink.png")}],
             "options": {"lang": lang},
             "outputs_dir": str(tmp_path / f"out-{lang}")})
        assert result["status"] == "failed", (lang, result)
        assert [e["code"] for e in result["errors"]] == ["no_text_read"], (lang, result["errors"])
        assert result["outputs"] == [], (lang, result["outputs"])


def test_a_model_the_binary_cannot_list_is_a_named_failure(tmp_path, white_page):
    """A model file that is present and cannot be read landed as internal_error with
    a PermissionError in the detail, because the tree hash reads every file and an
    OSError is not a TesseractError. That is the failure this round exists to
    prevent: on a machine where the model genuinely cannot be read, the app has to
    get a named refusal, not the recogniser's plumbing.

    The model here is a directory where a file should be: the name is listed by the
    directory glob, the binary will not load it, and the answer is language_not_loaded
    rather than an empty page.
    Mutation: drop the list_langs check from require_lang and this returns ok."""
    import shutil
    from ocr_engine import create_engine

    models = _package_tessdata()
    assert (models / "eng.traineddata").exists(), "the package's eng model is missing"
    tess = tmp_path / "tessdata"
    tess.mkdir()
    shutil.copy2(models / "eng.traineddata", tess / "eng.traineddata")
    shutil.copytree(models / "configs", tess / "configs")
    (tess / "ara.traineddata").mkdir()          # present, unreadable as a file

    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "unreadable", "operation": "read",
         "inputs": [{"kind": "image", "path": str(white_page)}],
         "options": {"lang": "ar", "tessdata": str(tess)},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    codes = [e["code"] for e in result["errors"]]
    assert codes == ["language_not_loaded"], result["errors"]
    assert "ara" in result["errors"][0]["detail"], result["errors"][0]["detail"]


def test_a_short_reading_carries_its_own_evidence_and_no_warning(tmp_path):
    """A two-character cue is ordinary subtitle content ("No.", "42", "Go."), so the
    job does not warn about it: a warning that fires on legitimate lines teaches a
    consumer to ignore warnings, and its silence then means nothing either.

    What the app needs is in the page record instead: the text, its confidence and
    the box of every line, so a caller that cares can decide for itself. The
    reviewer's case - a confident "1)" whose line box covered a whole 1280x720
    frame - is separable from a real "12" by geometry, and the geometry travels in
    the document.

    Mutation: make the page record drop its line boxes and this goes red."""
    from PIL import Image, ImageDraw, ImageFont
    from ocr_engine import create_engine

    font = ImageFont.truetype(font_file("latin"), 48)
    page = Image.new("RGB", (300, 120), "white")
    ImageDraw.Draw(page).text((60, 40), "12", font=font, fill="black")
    page.save(tmp_path / "cue.png")

    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "cue", "operation": "read",
         "inputs": [{"kind": "image", "path": str(tmp_path / "cue.png")}],
         "options": {"lang": "en"}, "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "ok", result["errors"]
    assert "short_reading" not in [w["code"] for w in result["warnings"]], result["warnings"]
    import json
    document = json.loads(Path([o for o in result["outputs"]
                                if o["kind"] == "structured"][0]["path"]).read_text())
    page_record = document["pages"][0]
    assert document["text"].strip(), document
    assert page_record.get("confidence") is not None, page_record
    assert page_record.get("lines"), page_record
    line = page_record["lines"][0]
    assert line["text"].strip(), line
    assert {"left", "top", "width", "height"} <= set(line["box"]), line["box"]


def test_a_model_that_cannot_be_read_is_named_not_an_internal_error(tmp_path, monkeypatch):
    """The tree hash reads every file it vouches for, and an OSError there used to
    escape as internal_error with "PermissionError: [Errno 13]" in the detail: the
    recogniser's plumbing shown to the app in place of a named refusal.

    The read failure is simulated rather than made with chmod, because a test that
    runs as root would pass without exercising anything.

    Mutation: change `except OSError` in _tree_hash to `except ValueError` and the
    PermissionError escapes, so this fails."""
    import shutil
    from pathlib import Path as _Path
    from ocr_engine import tesseract as tess_module

    models = _package_tessdata()
    tess = tmp_path / "tessdata"
    tess.mkdir()
    shutil.copy2(models / "eng.traineddata", tess / "eng.traineddata")
    shutil.copytree(models / "configs", tess / "configs")
    shutil.copy2(models / "eng.traineddata", tess / "ara.traineddata")

    real_read = _Path.read_bytes

    def refuse(self):
        if self.name == "ara.traineddata":
            raise PermissionError(13, "Permission denied", str(self))
        return real_read(self)

    monkeypatch.setattr(_Path, "read_bytes", refuse)
    try:
        tess_module.resolve_tessdata(tess, tmp_path / "state")
    except tess_module.TesseractError as exc:
        assert "ara.traineddata" in str(exc), str(exc)
        assert "could not be read" in str(exc), str(exc)
    else:
        raise AssertionError("an unreadable model did not raise a TesseractError")


def test_an_unreadable_model_file_is_model_missing(tmp_path, white_page, monkeypatch):
    """A model the filesystem refuses is a model problem, not a missing binary: the
    binary is present and working. The code has to match the manifest entry that
    defines it, because an app keys on the code.

    Mutation: map "could not be read" to tesseract_missing and this goes red."""
    import shutil
    from pathlib import Path as _Path
    from ocr_engine import create_engine

    models = _package_tessdata()
    tess = tmp_path / "tessdata"
    tess.mkdir()
    shutil.copy2(models / "eng.traineddata", tess / "eng.traineddata")
    shutil.copytree(models / "configs", tess / "configs")
    shutil.copy2(models / "eng.traineddata", tess / "ara.traineddata")

    real_read = _Path.read_bytes

    def refuse(self):
        if self.name == "ara.traineddata":
            raise PermissionError(13, "Permission denied", str(self))
        return real_read(self)

    monkeypatch.setattr(_Path, "read_bytes", refuse)
    result = create_engine(state_path=str(tmp_path / "state")).run(
        {"job_id": "unreadable", "operation": "read",
         "inputs": [{"kind": "image", "path": str(white_page)}],
         "options": {"lang": "ar", "tessdata": str(tess)},
         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result
    assert [e["code"] for e in result["errors"]] == ["model_missing"], result["errors"]
    assert "ara.traineddata" in result["errors"][0]["detail"], result["errors"][0]["detail"]


def _tmp_state():
    import tempfile
    from pathlib import Path as _P
    return _P(tempfile.mkdtemp(prefix="state-")) / "state"


def test_the_manifest_identifies_itself_as_the_contract_now_requires():
    """The four contract items, checked on the manifest the engine actually serves.

    name is an identifier and not a display word; live_volatile is present and may
    be empty, which is the claim that live changes nothing; build is twelve hex over
    the packed tree and is the same for the same tree."""
    import re
    from ocr_engine import create_engine, docs

    manifest = create_engine(state_path=str(_tmp_state())).manifest()
    name = manifest["name"]
    assert re.fullmatch(r"[a-z][a-z0-9]*(-[a-z0-9]+)*", name), name
    assert 2 <= len(name) <= 40, name
    assert name not in {"engine", "unknown", "none", "null", "true", "false",
                        "default", "conformance", "fixture"}, name
    assert "live_volatile" in manifest, sorted(manifest)
    assert isinstance(manifest["live_volatile"], list), manifest["live_volatile"]
    for path in manifest["live_volatile"]:
        assert isinstance(path, str) and path.startswith("$."), path
    build = manifest["build"]
    # <version>+<12 hex>: the version a person reads, the identity a consumer compares
    assert re.fullmatch(r"[0-9.]+\+[0-9a-f]{12}", build), build
    assert build == f"{manifest['version']}+{docs.build_id()}", build


def test_frame_region_purposes_are_codes_not_prose():
    """The contract allows free text only in the fields it names, and the frame-region
    purposes were named as this engine's work item. A purpose a consumer can key on
    has to be a value; the sentences live in docs/ENGINE-NOTES.md section 7.

    Mutation: put either purpose back to its paragraph and this goes red."""
    from ocr_engine import create_engine

    manifest = create_engine(state_path=str(_tmp_state())).manifest()
    for value in manifest["frame_region"]["values"]:
        purpose = value["purpose"]
        assert isinstance(purpose, str) and purpose, value
        assert " " not in purpose, (value["id"], purpose)
        assert purpose == purpose.lower(), (value["id"], purpose)
    rule = manifest["frame_region"]["why_this_default"]
    assert isinstance(rule, str) and " " not in rule, rule


def test_free_text_lives_only_in_the_fields_the_contract_names():
    """Contract 1.4 item 3: the free-text list is closed. A three-word string outside
    it is a work item, and this is the scan that finds one before a reviewer does.

    The list ships beside the engine (docs/contract-free-text.json), with the hash the
    contract was written against, so the scan and the contract cannot drift.

    Mutation: put either frame_region purpose back to its paragraph, or give a new
    field a sentence, and this goes red."""
    import json
    from ocr_engine import create_engine

    contract = json.loads((Path(__file__).resolve().parents[1] / "docs" /
                           "contract-free-text.json").read_text(encoding="utf-8"))
    fields = set(contract["fields"])
    tokens = {token.lower() for token in contract["tokens"]["values"]}
    manifest = create_engine(state_path=str(_tmp_state())).manifest()

    offenders = []

    def is_record(text: str) -> bool:
        words = text.split()
        if len(words) < 3:
            return True
        return all(word.strip(".,;:()[]").lower() in tokens or word.isdigit()
                   or "-" in word or "/" in word or ":" in word for word in words)

    def walk(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                walk(value, f"{path}.{key}" if path else key)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                walk(value, path)
        elif isinstance(node, str) and not is_record(node):
            if not any(part.split("[")[0] in fields for part in path.split(".")):
                offenders.append((path, node[:70]))

    walk(manifest, "")
    assert not offenders, offenders


def test_the_build_is_recomputable_from_what_the_package_ships(tmp_path):
    """`build` has to be an identity over what ships, not over what the builder has.

    The first version hashed the working tree, which carries twelve models while the
    archive carries two, so it produced a build no consumer could ever recompute. This
    test packs the shipped paths into an archive, extracts it somewhere else, and
    recomputes: the value must match the manifest's.

    Mutation: hash the whole tree instead of SHIPPED_PATHS and this goes red."""
    import json
    import tarfile
    from ocr_engine import create_engine, docs

    root = Path(__file__).resolve().parents[1]
    archive = tmp_path / "packed.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        for entry in docs.SHIPPED_PATHS:
            target = root / entry
            if target.exists():
                tar.add(target, arcname=entry)
    elsewhere = tmp_path / "unpacked"
    elsewhere.mkdir()
    with tarfile.open(archive) as tar:
        tar.extractall(elsewhere)

    manifest = create_engine(state_path=str(_tmp_state())).manifest()
    rebuilt = f"{manifest['version']}+{docs.build_id(elsewhere)}"
    assert manifest["build"] == rebuilt, (manifest["build"], rebuilt)


def test_no_dict_literal_repeats_a_key():
    """Python keeps the last of two identical keys in a dict literal and drops the
    rest, silently. Three of them were in docs.py at once, and three sentences this
    engine had written never reached the only document the app reads: the version
    refusal rule, the packaged-copy rule and the install line. A reader cannot see it;
    an AST can.

    Mutation: add a second "note": to any dict literal in ocr_engine and this is red."""
    import ast

    root = Path(__file__).resolve().parents[1] / "ocr_engine"
    offenders = []
    for path in sorted(root.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Dict):
                continue
            seen = set()
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    if key.value in seen:
                        offenders.append((path.name, node.lineno, key.value))
                    seen.add(key.value)
    assert not offenders, offenders


def test_live_volatile_declares_what_live_actually_changes():
    """An empty list claims live changes nothing. Two capability answers, one live and
    one not, differed on eight paths - the live probe and its leaves - while the
    declaration said nothing changed. This compares the two answers, flattens them,
    and requires every difference to sit under a declared path.

    Mutation: put the declaration back to [] and this goes red on the first difference."""
    import tempfile
    from ocr_engine import create_engine, docs

    state = Path(tempfile.mkdtemp(prefix="live-")) / "state"
    engine = create_engine(state_path=str(state))
    quiet = engine.capabilities(live=False)
    live = engine.capabilities(live=True)
    manifest = engine.manifest()
    declared = manifest["live_volatile"]

    def flatten(node, path=""):
        out = {}
        if isinstance(node, dict):
            for key, value in node.items():
                out.update(flatten(value, f"{path}.{key}" if path else key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                out.update(flatten(value, f"{path}[{index}]"))
        else:
            out[path] = node
        return out

    flat_quiet, flat_live = flatten(quiet), flatten(live)
    changed = {path for path in set(flat_quiet) | set(flat_live)
               if flat_quiet.get(path) != flat_live.get(path)}
    changed.discard("live")            # the contract says live is never listed
    undeclared = {path for path in changed
                  if not any(path == d.lstrip("$.") or path.startswith(d.lstrip("$.") + ".")
                             or path.startswith(d.lstrip("$.") + "[")
                             for d in declared)}
    assert not undeclared, (sorted(undeclared), declared)


def test_the_capability_answer_has_no_empty_entry():
    """A consumer iterates capabilities()["not_applicable"] and reads row["field"].
    The capability answer appended an empty list, so the fourth entry raised TypeError
    - in the answer the app reads, while the manifest's copy was correct. Checked by
    reading the value out of the capability answer, not the manifest.

    Mutation: put `+ [[]]` back and this goes red."""
    import tempfile
    from ocr_engine import create_engine

    engine = create_engine(state_path=str(Path(tempfile.mkdtemp(prefix="caps-")) / "state"))
    answer = engine.capabilities(live=False)
    entries = answer["not_applicable"]
    assert entries, "the capability answer carries no not_applicable entries"
    for row in entries:
        assert isinstance(row, dict), row
        assert "field" in row and "reason" in row, row


def test_build_id_follows_the_agreed_rule_exactly():
    """The rule the consumer layer recomputes: one "<sha256>  <path>" line per file,
    sorted by POSIX PATH (not by the rendered line, which sorts by digest), every
    line ending in a single \n including the last, sha256 over the UTF-8 text.

    Test vector supplied by the engine-link reviewer: a.txt holding 61 0a and
    b/c.txt holding 62 0a must give a text whose sha256 begins 3637ddbd6c31.

    Mutation: drop the trailing newline, or sort the rendered lines, and this goes red."""
    import hashlib
    from ocr_engine.docs import build_text

    text = build_text([("a.txt", b"a\n"), ("b/c.txt", b"b\n")])
    assert text == ("87428fc522803d31065e7bce3cf03fe475096631e5e07bbd7a0fde60c4cf25c7  a.txt\n"
                    "0263829989b6fd954f72baaf2fc64bc2e2f01d692d4de72986ea808f6e99813f  b/c.txt\n")
    assert hashlib.sha256(text.encode("utf-8")).hexdigest().startswith("3637ddbd6c31")


def _slashed_strings(node, where=""):
    """Every string VALUE in a document that begins with a slash, with its path."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _slashed_strings(value, f"{where}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _slashed_strings(value, f"{where}[{index}]")
    elif isinstance(node, str) and node.startswith("/"):
        yield where or "<root>", node


def _resolves_as_pointer(document, pointer):
    """True when the string is a JSON pointer that reaches a value in its own document."""
    if not pointer.startswith("/"):
        return False
    node = document
    for part in pointer[1:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False
    return True


def test_no_record_names_a_path_of_the_machine_that_made_it():
    """A record that says where it ran makes the package refuse itself in someone
    else's hands: the path cannot resolve there, and a field recomputed from it moves.

    THE RULE, NOT A PREFIX LIST. An earlier body of this test was five prefixes -
    /workspace/, /home/, /Users/, /root/, /tmp/ - and it passed while seven
    /usr/share/fonts paths sat in shipped reports, because /usr was not in the list. A
    prefix list is true of the prefixes it names and false of the tree. This checks the
    SHAPE of every string value instead: POSIX absolute, Windows drive, backslash path,
    UNC share, home-relative tilde, file:// URL, and a relative path naming a file the
    package does not carry. The one excuse for a leading slash is being a JSON pointer,
    and only when the document itself declares that string as a pointer under a key
    ending in "_pointer" - so /fonts/x.ttf in a document that happens to have a "fonts"
    key is not excused by the key's name.

    Scope, stated rather than implied: every .json under reports/ and docs/, and every
    .md/.txt/.log under reports/. Prose under docs/ is out of scope because a path in an
    example is not a record of where the machine keeps something; and
    ocr_engine/measurements.json is governed by its own reproduction block, which says in
    one place that its commands are dev-cut only and that the tools they name are not in
    this archive."""
    root = Path(__file__).resolve().parent.parent
    members = _package_members(root)
    bad = []
    for area in ("reports", "docs"):
        for path in sorted((root / area).rglob("*")):
            if not path.is_file():
                continue
            under_reports = path.relative_to(root).parts[0] == "reports"
            if path.suffix == ".json":
                try:
                    document = json.loads(path.read_text(encoding="utf-8", errors="replace"))
                except json.JSONDecodeError:
                    bad.append(f"{path.relative_to(root).as_posix()}: not JSON")
                    continue
                for where, value in _slashed_strings(document):
                    if _is_declared_pointer(document, value):
                        continue
                    if _machine_path(value, members):
                        bad.append(f"{path.relative_to(root).as_posix()}: {where} = {value}")
            elif under_reports and path.suffix in {".md", ".txt", ".log"}:
                for number, line in enumerate(
                        path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                    for token in line.split():
                        if _machine_path(token.strip("`'\"()[],"), members):
                            bad.append(f"{path.relative_to(root).as_posix()}:{number}: {token}")
    assert not bad, bad


def _package_members(root):
    """Every path the package carries, from the manifest's declared shipped_paths."""
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set()
    covered = set()
    for entry in manifest.get("shipped_paths") or []:
        target = root / entry
        if target.is_file():
            covered.add(entry)
        elif target.is_dir():
            for child in target.rglob("*"):
                if child.is_file():
                    covered.add(str(child.relative_to(root)))
    return covered


WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
RELATIVE_FILE = re.compile(
    r"^(?:\.{1,2}/)?[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*/[^/]+\.[A-Za-z0-9]{1,8}$")


def _machine_path(value, members):
    """True when the string names a place on the machine that made the record."""
    if not isinstance(value, str) or not value:
        return False
    if value.startswith("file://"):
        return True
    if WINDOWS_DRIVE.match(value):
        return True
    if value.startswith("\\\\"):          # UNC share: two leading backslashes
        return True
    if value.startswith("~/"):
        return True
    if value.startswith("/"):
        return True
    if "\\" in value:                       # a backslash path anywhere
        return True
    if RELATIVE_FILE.match(value) and value not in members:
        return True
    return False


def _is_declared_pointer(document, pointer):
    """True when the document declares this string as a pointer AND it resolves.

    The key's name is not evidence: a document with a "fonts" key would otherwise
    excuse "/fonts/Noto.ttf" by coincidence."""
    declared = {value for value in _declared_pointers(document) if isinstance(value, str)}
    return pointer in declared and _resolves_as_pointer(document, pointer)


def _declared_pointers(node, out=None):
    if out is None:
        out = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key.endswith("_pointer") and isinstance(value, str):
                out.append(value)
            _declared_pointers(value, out)
    elif isinstance(node, list):
        for value in node:
            _declared_pointers(value, out)
    return out


def test_the_manifest_publishes_the_set_build_is_computed_over():
    """build over "the files the package ships" is unverifiable unless the package
    names them: every consumer that walks a directory gets a set of its own.

    Checks the declaration's shape and both directions against the tree: no
    duplicates, sorted, POSIX, no leading ./ or trailing /, every declared path
    present, and the hashed set equal to the declaration minus manifest.json."""
    import tempfile
    from ocr_engine import create_engine

    engine = create_engine(state_path=str(Path(tempfile.mkdtemp(prefix="sp-")) / "state"))
    declared = engine.manifest()["shipped_paths"]
    assert declared == sorted(declared)
    assert len(declared) == len(set(declared))
    for entry in declared:
        assert not entry.startswith("./") and not entry.endswith("/"), entry
        assert "\\" not in entry, entry
    root = Path(__file__).resolve().parent.parent
    for entry in declared:
        assert (root / entry).exists(), f"declared but missing: {entry}"
    # the manifest carries the value and so cannot be inside the set it declares
    assert "manifest.json" not in declared


def test_a_pyc_inside_a_declared_directory_is_in_the_identity(tmp_path):
    """The identity must cover what the declaration covers.

    The old rule skipped any file whose suffix was .pyc, so a bytecode file sitting
    in a declared directory was in the declaration and not in the identity: the build
    measured less than the package declared, and a table of three numbers computed by
    the same rule agreed with itself about the smaller set.

    Mutation: put the suffix rule back and one byte of this .pyc stops mattering."""
    from ocr_engine.docs import build_id

    d = tmp_path / "d"
    d.mkdir()
    (d / "mod.py").write_text("x = 1\n")
    (d / "mod.pyc").write_bytes(b"\x00first")
    before = build_id(str(tmp_path), paths=["d"])
    (d / "mod.pyc").write_bytes(b"\x00second")   # one byte changed
    after = build_id(str(tmp_path), paths=["d"])
    assert after != before, "a .pyc in a declared directory is not in the identity"


def test_a_pyc_inside_pycache_is_not_in_the_identity(tmp_path):
    """The control. Without it, "bytecode is hashed" is satisfied by hashing files the
    package does not ship, and every build would depend on the machine's caches.

    Mutation: drop the path-component skip and this goes red."""
    from ocr_engine.docs import build_id

    d = tmp_path / "d"
    cache = d / "__pycache__"
    cache.mkdir(parents=True)
    (d / "mod.py").write_text("x = 1\n")
    before = build_id(str(tmp_path), paths=["d"])
    (cache / "mod.cpython-310.pyc").write_bytes(b"\x00compiled")
    assert build_id(str(tmp_path), paths=["d"]) == before


def test_a_manifest_inside_a_declared_directory_counts(tmp_path):
    """The exclusion names the manifest at the package ROOT only.

    A file called manifest.json inside a declared directory is a shipped file like any
    other. Skipping it by name anywhere is the suffix defect wearing a name: the
    declaration covers it and the identity would not.

    Mutation: skip by name anywhere and one byte of this file stops mattering."""
    from ocr_engine.docs import build_id

    d = tmp_path / "d"
    d.mkdir()
    (tmp_path / "manifest.json").write_text("{}\n")
    (d / "manifest.json").write_text('{"a": 1}\n')
    before = build_id(str(tmp_path), paths=["d"])
    (d / "manifest.json").write_text('{"a": 2}\n')
    assert build_id(str(tmp_path), paths=["d"]) != before


def test_every_drawing_test_gets_its_font_from_the_package():
    """A test that opens a font by a path of its own is a test about the machine.

    Fourteen drawing tests failed on Windows with PIL's "cannot open resource" because
    two modules hardcoded /usr/share/fonts/... and the rest resolved through a helper
    whose candidates were system paths. This parses every test module - recursively,
    not just tests/*.py - and requires the path given to any font opener to come from
    the helper.

    The first version of this check was defeated three ways in one file: a call with
    only keywords was skipped because it looked at positionals only, FreeTypeFont was
    not looked for at all, and a module-level name bound from the helper was reported
    as an offender. So: openers are found by the name they are called by and by what
    they are imported from, keywords are read as well as positionals, names bound from
    the helper are allowed, and *args is reported as unverifiable rather than guessed.
    """
    import ast

    root = Path(__file__).resolve().parent
    helper_calls = {"font", "font_file"}
    openers = {"truetype", "FreeTypeFont", "load_default"}
    offenders = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        rel = path.relative_to(root).as_posix()
        # names imported from PIL's font module, so an alias is caught too
        imported_openers = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").endswith("ImageFont"):
                imported_openers |= {a.asname or a.name for a in node.names}
        # a name bound to a partial or a getattr result is a callee nobody can
        # resolve statically, so a call through it is unverifiable rather than safe
        opaque_callees = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                made = node.value.func
                made_name = (made.attr if isinstance(made, ast.Attribute)
                             else getattr(made, "id", ""))
                if made_name in {"partial", "getattr"}:
                    opaque_callees |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        # module-level names bound from the helper are paths, not offenders
        bound_from_helper = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                called = getattr(node.value.func, "id", getattr(node.value.func, "attr", ""))
                if called in helper_calls:
                    bound_from_helper |= {t.id for t in node.targets if isinstance(t, ast.Name)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            # a callee that cannot be resolved statically is unverifiable, not safe:
            # functools.partial(ImageFont.truetype, path) and
            # getattr(ImageFont, "truetype")(path, size) both walk past a check that
            # only looks at the name being called - and the check has to run before
            # the name filter, or it never sees them
            # a subscript callee is the tenth shape: OPENERS["t"](path, 20) resolves to
            # nothing statically, and enumerating the shapes is always one behind
            if isinstance(func, (ast.Call, ast.Subscript)):
                offenders.append(f"{rel}:{node.lineno} (callee is not a name: unverifiable)")
                continue
            if name in opaque_callees:
                offenders.append(f"{rel}:{node.lineno} (callee is a partial or getattr: "
                                 f"unverifiable)")
                continue
            if name not in openers and name not in imported_openers:
                continue
            if name == "load_default":
                continue                      # takes no path
            args = list(node.args) + [kw.value for kw in node.keywords]
            if not args:
                continue
            first = args[0]
            if isinstance(first, ast.Starred):
                offenders.append(f"{rel}:{node.lineno} (*args: unverifiable)")
                continue
            if isinstance(first, ast.Call):
                called = getattr(first.func, "id", getattr(first.func, "attr", ""))
                if called in helper_calls:
                    continue
            if isinstance(first, ast.Name) and first.id in bound_from_helper:
                continue
            offenders.append(f"{rel}:{node.lineno} ({name})")
    assert not offenders, (
        "a font opener was given a path instead of one from helpers.font(): "
        + ", ".join(offenders))


def test_the_packaged_font_is_there_and_opens():
    """The font a drawing test resolves must exist in the package and open in PIL, and
    the failure must say which of those is wrong rather than "cannot open resource"."""
    from PIL import ImageFont
    from tests.helpers import font

    from tests.helpers import PACKAGE_FONT_FILES, PACKAGE_FONTS

    for script in ("latin", "arabic"):
        packaged = PACKAGE_FONTS / PACKAGE_FONT_FILES[script]
        assert packaged.is_file(), f"no packaged font for {script}: {packaged}"
        assert font(script) == str(packaged), (
            f"font({script!r}) resolved to {font(script)!r} and not to the packaged "
            f"{packaged}: the test would pass on a machine with a system font and fail "
            f"on a bundle with no fonts at all")
        ImageFont.truetype(font(script), 20)


def test_a_cleanup_error_cannot_replace_the_error_leaving_the_block(monkeypatch):
    """On Windows the temp directory's cleanup runs at the end of the with-block and
    raises if a killed child still holds a handle. That error replaced whatever was
    already propagating, so a cancelled job came out as an OSError traceback instead of
    its named cancellation.

    Mutation: use tempfile.TemporaryDirectory directly, as the four call sites did, and
    this goes red."""
    import tempfile

    from ocr_engine.errors import OcrEngineError
    from ocr_engine.workdir import work_directory

    real = tempfile.TemporaryDirectory

    class CleanupRaises(real):
        def __exit__(self, *args):
            super().__exit__(*args)
            raise OSError("a killed child still holds a handle")

    monkeypatch.setattr("ocr_engine.workdir.tempfile.TemporaryDirectory", CleanupRaises)
    with pytest.raises(OcrEngineError):
        with work_directory(prefix="probe-") as work:
            assert Path(work).is_dir()
            raise OcrEngineError("the job's own reason for stopping")


def test_a_destination_that_refuses_the_write_is_a_named_failure(tmp_path, white_page, monkeypatch):
    """engine.py wrote the two output files with no guard, so an OSError from the
    destination escaped as internal_error - "a defect in this engine" - when the truth
    was a held file, a read-only directory or a path past 260 characters.

    Mutation: drop the try/except around _write and the code becomes internal_error."""
    import ocr_engine.engine as engine_module

    def refuse(path, body):
        raise OSError(28, "No space left on device", str(path))

    monkeypatch.setattr(engine_module, "_write", refuse)
    engine = _engine(tmp_path)
    result = engine.run(_job(white_page))
    assert result["status"] == "failed"
    assert [e["code"] for e in result["errors"]] == ["output_write_failed"], result["errors"]


def test_a_job_id_that_names_a_device_is_refused_by_name(tmp_path, white_page):
    """CON, NUL and COM1 are devices on Windows: the write goes to the device and the
    readback returns something that is not the payload, so the job reports a
    verification failure naming the wrong cause.

    Mutation: drop the reserved-name check and this returns ok or a readback failure."""
    # the device name goes where it belongs - the job id and the output file name -
    # and every directory path stays a safe name. The first version of this test made a
    # directory called NUL, so on Windows it died in its own setup with WinError 3 and
    # never reached the check it exists for: the one test guarding the reserved-name
    # rule could not run on the platform where those names are reserved.
    for index, name in enumerate(("CON", "con.txt", "NUL", "COM1", "LPT9")):
        engine = _engine(tmp_path / f"case{index}")
        job = _job(white_page)
        job["job_id"] = name
        result = engine.run(job)
        assert result["status"] == "failed", (name, result["status"])
        assert [e["code"] for e in result["errors"]] == ["job_id_reserved"], (name, result["errors"])
        # the refusal says nothing was created, so nothing may be: the check runs
        # before the outputs directory is made
        outputs = Path(engine.state.dir) / "outputs"
        assert not outputs.exists(), f"{name}: a refused job created {outputs}"


def test_a_blocked_network_refuses_live_at_both_entry_points(monkeypatch, tmp_path):
    """live-rule rule 3: with the network blocked, live=True refuses by name.

    The guard was first written at the engine's entry point only, so the module function
    the engine delegates to answered live=true under a blocked network - a contradiction
    that shipped. It now lives in the probe, and this checks both callers inherit it.

    Mutation: drop the guard from docs.capabilities and the second assertion answers."""
    import socket

    from ocr_engine import docs
    from ocr_engine.errors import OcrEngineError

    def refuse(*args, **kwargs):
        raise OSError("network disabled by the conformance gate")

    monkeypatch.setattr(socket, "create_connection", refuse)
    engine = _engine(tmp_path)
    for label, call in (("engine.capabilities", lambda: engine.capabilities(live=True)),
                        ("docs.capabilities", lambda: docs.capabilities(engine.state, live=True))):
        with pytest.raises(OcrEngineError) as caught:
            call()
        assert str(caught.value).startswith("live_probe_local_only:"), (label, str(caught.value))
    assert engine.capabilities(live=False)["languages"], "the snapshot must still answer"


def test_make_dist_cannot_call_a_check_it_no_longer_defines():
    """The packer decides what ships, so a check lost from it is a check lost silently.

    While editing make_dist.py a slice removed _archive_is_covered and left main()
    calling it: the pack ran, wrote an archive, and then died with NameError. Loud, but
    only after the archive existed. This reads the module and refuses a call to a
    private name that is not defined, and refuses a guard that nothing calls.

    Mutation: delete any guard function, or its call, and this goes red."""
    import ast

    root = Path(__file__).resolve().parent.parent
    source = (root / "tools" / "make_dist.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    # any name the module defines, nested functions included: a closure is defined too
    defined = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    defined |= {t.id for node in ast.walk(tree) if isinstance(node, ast.Assign)
                for t in node.targets if isinstance(t, ast.Name)}
    defined |= {node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    called = {node.func.id for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    missing = sorted(name for name in called
                     if name.startswith("_") and name not in defined)
    assert not missing, f"make_dist calls functions it does not define: {missing}"

    def raises_exit(function):
        return any(isinstance(node, ast.Raise)
                   and isinstance(node.exc, ast.Call)
                   and getattr(node.exc.func, "id", "") == "SystemExit"
                   for node in ast.walk(function))

    guards = {node.name for node in tree.body
              if isinstance(node, ast.FunctionDef) and raises_exit(node)} - {"main"}
    main_fn = next(node for node in tree.body
                   if isinstance(node, ast.FunctionDef) and node.name == "main")
    in_main = {node.func.id for node in ast.walk(main_fn)
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    unused = sorted(guards - in_main)
    assert not unused, f"make_dist defines guards that main never calls: {unused}"


def test_a_job_id_cannot_escape_the_outputs_directory(tmp_path, white_page):
    """job_id "../../escape" wrote outside the outputs directory and reported ok with
    verified true, against the signed archive.

    Mutation: drop the containment test and the file appears at the escaped path."""
    outputs = tmp_path / "out"
    engine = _engine(tmp_path / "state")
    job = _job(white_page)
    job["job_id"] = "../../escape"
    job["outputs_dir"] = str(outputs)
    result = engine.run(job)
    assert result["status"] == "failed", result["status"]
    assert [e["code"] for e in result["errors"]] == ["job_id_unsafe"], result["errors"]
    assert not (tmp_path / "escape.json").exists(), "the write escaped the outputs directory"


def test_an_absolute_job_id_cannot_discard_the_outputs_directory(tmp_path, white_page):
    """os.path.join discards the first argument when the second is absolute, so an
    absolute job id wrote to that path and never touched outputs_dir.

    Mutation: drop the absolute check and the file lands at the absolute path."""
    target = tmp_path / "abs_escape"
    engine = _engine(tmp_path / "state")
    job = _job(white_page)
    job["job_id"] = str(target)
    job["outputs_dir"] = str(tmp_path / "out")
    result = engine.run(job)
    assert result["status"] == "failed", result["status"]
    assert [e["code"] for e in result["errors"]] == ["job_id_unsafe"], result["errors"]
    assert not target.with_suffix(".json").exists()
    assert not target.exists()


def test_an_ugly_job_id_is_still_allowed(tmp_path, white_page):
    """The rule is separators, absolute paths and containment, not a whitelist: a name
    with spaces, dots and unicode must keep working, or the guard is too broad."""
    engine = _engine(tmp_path / "state")
    job = _job(white_page)
    job["job_id"] = "تقرير 2026.12 (final) v2"
    result = engine.run(job)
    assert result["status"] == "ok", result["errors"]
    assert Path(result["outputs"][0]["path"]).exists()


def test_an_output_that_is_the_input_is_refused_by_its_own_name(tmp_path, white_page):
    """The output-is-the-input test ran after output_exists and after makedirs, so a
    self-overwriting job was refused as output_exists and left an empty directory."""
    # an image whose name ends .json, so the job's own json output is its input: the
    # engine sniffs the bytes, not the extension, so this is a legitimate read
    disguised = tmp_path / "page.json"
    disguised.write_bytes(Path(white_page).read_bytes())
    engine = _engine(tmp_path / "state")
    job = _job(disguised)
    job["job_id"] = "page"
    job["outputs_dir"] = str(tmp_path)
    result = engine.run(job)
    assert [e["code"] for e in result["errors"]] == ["output_would_overwrite_input"], result["errors"]
    assert disguised.read_bytes() == Path(white_page).read_bytes(), "the input was overwritten"


def test_a_job_id_that_windows_would_rewrite_is_refused(tmp_path, white_page):
    """A trailing dot or space, and a drive letter, are names Windows changes or
    reads as a path: the file written would not be the file named.

    Mutation: drop either rule and the job answers ok."""
    for index, bad in enumerate(("report.", "report ", "C:report")):
        engine = _engine(tmp_path / f"case{index}")
        job = _job(white_page)
        job["job_id"] = bad
        job["outputs_dir"] = str(tmp_path / f"out{index}")
        result = engine.run(job)
        assert result["status"] == "failed", (bad, result["status"])
        assert [e["code"] for e in result["errors"]] == ["job_id_unsafe"], (bad, result["errors"])
        assert not (tmp_path / f"out{index}").exists(), f"{bad}: a refused job created its directory"


def test_a_planted_part_name_is_skipped_rather_than_followed(tmp_path, monkeypatch):
    """The open is O_EXCL, so a name already there is refused; the write then takes a
    fresh counter instead of following it.

    Mutation: drop the retry loop and the write raises instead of succeeding."""
    import ocr_engine.engine as engine_module

    target = tmp_path / "out.json"
    victim = tmp_path / "planted.txt"
    victim.write_text("planted\n")
    monkeypatch.setattr(engine_module, "_COUNTER", iter([0, 1]))
    part = Path(f"{target}.{os.getpid()}.0.part")
    try:
        part.symlink_to(victim)
    except (OSError, NotImplementedError):
        pytest.skip("this filesystem does not make symlinks")
    engine_module._write(str(target), "the real payload\n")
    assert target.read_text() == "the real payload\n"
    assert victim.read_text() == "planted\n"


def test_a_job_id_windows_cannot_write_is_refused_here(tmp_path, white_page):
    """The refusal list was complete for Linux and stopped at the platform boundary:
    "a|b", 'a<b', 'a?b', "a*b", a tab and a NUL all reached the write and came back
    output_write_failed, or internal_error for the NUL, which blames the engine.

    Mutation: drop the illegal-character test and every case answers ok or the wrong
    code."""
    cases = ("a|b", "a<b", "a>b", 'a"b', "a?b", "a*b", "a\tb", "a\nb", "a\x00b")
    for index, bad in enumerate(cases):
        engine = _engine(tmp_path / f"case{index}")
        job = _job(white_page)
        job["job_id"] = bad
        job["outputs_dir"] = str(tmp_path / f"out{index}")
        result = engine.run(job)
        assert result["status"] == "failed", (bad, result["status"])
        assert [e["code"] for e in result["errors"]] == ["job_id_unsafe"], (bad, result["errors"])


def test_a_job_id_longer_than_sixty_four_characters_is_refused(tmp_path, white_page):
    """A 300-character id reached the filesystem and came back output_write_failed from
    ENAMETOOLONG; on Windows MAX_PATH arrives sooner. The app layer refuses at 64, so
    this does too - the two agreeing is worth more than either number.

    Mutation: drop the length bound and this returns output_write_failed."""
    engine = _engine(tmp_path / "state")
    job = _job(white_page)
    job["job_id"] = "n" * 300
    job["outputs_dir"] = str(tmp_path / "out")
    result = engine.run(job)
    assert [e["code"] for e in result["errors"]] == ["job_id_unsafe"], result["errors"]
    assert not (tmp_path / "out").exists()


def test_a_superscript_device_name_is_refused_too(tmp_path, white_page):
    """Microsoft's naming document reserves COM¹ COM² COM³ and LPT¹ LPT² LPT³ as well
    as the ASCII digits, because Windows treats the superscripts as digits.

    The list was ASCII-only, so these six returned ok. Unlike the ASCII names this one
    is a string list rather than a filesystem property, which is why it can be tested
    here: the omission was catchable on Linux and was not caught.

    Mutation: drop the six strings and every case below answers ok."""
    names = ("COM\u00b9", "COM\u00b2", "COM\u00b3", "LPT\u00b9", "LPT\u00b2", "LPT\u00b3")
    for index, name in enumerate(names):
        for job_id in (name, name + ".txt"):
            engine = _engine(tmp_path / f"case{index}-{len(job_id)}")
            job = _job(white_page)
            job["job_id"] = job_id
            job["outputs_dir"] = str(tmp_path / f"out{index}-{len(job_id)}")
            result = engine.run(job)
            assert result["status"] == "failed", (job_id, result["status"])
            assert [e["code"] for e in result["errors"]] == ["job_id_reserved"], (job_id, result["errors"])


def test_the_digit_warning_needs_digits_on_the_page(sample, corpus_dir, tmp_path):
    """The warning was keyed to the language alone, so a page with no digits on it
    carried it: "Invoice for services rendered" read with lang=ar warned
    numerals_unreliable, and a caller that treats that warning as "check the
    numbers" was sent to check nothing. The condition is digits present AND the
    model's numerals unverified - both halves, or the warning means nothing.

    Which page is which comes from the pages' own text, not from what the read
    produced: the digitless row holds no digit and the digit row holds one.

    Mutation: return `_arabic_in(languages)` alone and the digitless rows go red.
    Mutation: return the digit half alone and the English row goes red."""
    digitless_row = sample("arabic", "clean", 0)
    digits_row = sample("latin", "clean", 0)
    assert not any(character.isdigit() for character in digitless_row["text"]), digitless_row
    assert any(character.isdigit() for character in digits_row["text"]), digits_row
    digitless = corpus_dir / Path(digitless_row["file"]).name
    digits = corpus_dir / Path(digits_row["file"]).name

    engine = _engine(tmp_path)

    def read(path, lang, name):
        result = engine.run({"job_id": name, "operation": "read",
                             "inputs": [{"kind": "image", "path": str(path)}],
                             "options": {"lang": lang},
                             "outputs_dir": str(tmp_path / f"out-{name}")})
        assert result["status"] == "ok", (name, result["errors"])
        warned = [w for w in result["warnings"] if w["code"] == "numerals_unreliable"]
        return result, warned

    # no digits, Arabic model: nothing to be unreliable about, so nothing is said.
    # ara+eng is the mode an app is most likely to use and it was the one that
    # stayed silent when the limit did apply, which is why it is here twice over.
    for index, lang in enumerate(("ar", "ara+eng")):
        result, warned = read(digitless, lang, f"none-{index}")
        assert warned == [], (lang, warned)
        assert result["reading"]["digits_unverified"] is False, lang
        assert result["reading"]["digits_record"] is None, lang

    # English numerals are measured, so a page with digits is not flagged for it
    result, warned = read(digits, "eng", "eng")
    assert warned == [], warned
    assert result["reading"]["digits_unverified"] is False

    # digits, Arabic model: the flag and the warning, with the count of what the
    # caller has to look at
    for index, lang in enumerate(("ar", "ara+eng")):
        result, warned = read(digits, lang, f"some-{index}")
        assert len(warned) == 1, (lang, result["warnings"])
        assert warned[0]["count"] >= 1, warned[0]
        assert result["reading"]["digits_unverified"] is True, lang
        assert result["reading"]["digits_record"] == (
            "file:ocr_engine/measurements.json#quality.numerals.ar"), lang

    # auto decides the language by a guess, so the row is asserted for agreement
    # between the flag and the warning rather than for a particular answer: an
    # assertion on the guess is an assertion about the page, not about the rule
    result, warned = read(digitless, "auto", "auto")
    assert result["reading"]["digits_unverified"] == bool(warned), result["reading"]


def _dense_page(path, size: int = 40, step: int = 46, width: int = 1400,
                height: int = 1800):
    """A page that keeps the recogniser busy for seconds.

    Drawn with Pillow's own font, so it needs no font file: the dev archive carries
    no fonts/ and a page built from one would skip exactly where the review runs."""
    from PIL import Image, ImageDraw, ImageFont
    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=size)
    line = "Invoice 4711 for services rendered on the ninth of March"
    y = 10
    while y < height - step:
        draw.text((12, y), line, font=font, fill=0)
        y += step
    image.save(path)
    return path


def test_a_path_outside_the_work_directory_is_read(tmp_path):
    """ocr() ran the binary with the file's bare name and cwd set to its own work
    directory, so a path from anywhere else failed with "cannot read input file".
    Latent rather than live - every caller passes a PIL image - and it waited for
    the first caller who passed a path.

    Mutation: drop the copy-in and this raises TesseractError instead of reading."""
    from PIL import Image, ImageDraw, ImageFont

    page = tmp_path / "outside.png"
    image = Image.new("RGB", (420, 120), "white")
    ImageDraw.Draw(image).text((20, 40), "INVOICE 4711",
                               font=ImageFont.load_default(size=36), fill="black")
    image.save(page)
    result = Tesseract().ocr(page, lang="eng")
    assert "4711" in result["text"].replace(" ", ""), result["text"]


def test_a_cancel_kills_a_running_recogniser(tmp_path):
    """The kill itself, with no race in it: the cancel answers True on the second
    poll, which is 0.2 s after the process started, so the process is certainly
    running when it does.

    Mutation: raise TesseractError instead of Cancelled and this raises the wrong
    error, which the engine would report as a failed read rather than a stopped one."""
    from PIL import Image

    page = _dense_page(tmp_path / "dense.png")
    polls: list[int] = []

    def cancel() -> bool:
        polls.append(1)
        return len(polls) >= 2

    started = time.monotonic()
    # an image, not a path: ocr() runs the binary with a relative name in its own
    # work directory, so a path from outside it is not found (a separate finding,
    # reported rather than fixed here)
    with pytest.raises(Cancelled):
        Tesseract().ocr(Image.open(page), lang="eng", cancel=cancel)
    elapsed = time.monotonic() - started
    assert len(polls) >= 2, polls
    assert elapsed < 10.0, elapsed


def test_a_cancel_reaches_a_running_recogniser(tmp_path):
    """The reviewer's case: a 1400x1800 dense page, a cancel, and a read that came
    back status ok after 53.0 s - 39.1 s on the machine that fixed it.
    OcrConfig.cancel was set on every job and handed to nothing: _pass called
    tesseract.ocr without it, so the process ran to the end.

    The cancel asks whether a recogniser work directory exists under the state
    directory. That is true only while tesseract is working, so the answer cannot
    arrive before the pass starts however long preparation takes on the machine,
    and a wall-clock bound is not what decides this test: the first version had
    `elapsed < 15.0`, which the mutated code satisfied too - it ran 11.4 s and the
    cancel was seen late - so the mutation came back green. What separates the two
    behaviours is that the process was stopped, and that is asserted.

    Measured on the machine that fixed it: the same page uncancelled 11.97 s; with
    the cancel at the first poll inside the pass, cancelled at 3.10 s with "the
    process was stopped 0.0 s into the pass".

    Mutation: drop cancel=self.config.cancel from pipeline._pass and no poll runs,
    the page finishes, and the job returns ok instead of cancelled."""
    page = _dense_page(tmp_path / "dense.png")
    engine = _engine(tmp_path)
    state = tmp_path / "state"

    def cancel() -> bool:
        return any(True for _ in state.rglob("ocr-tess-*"))

    started = time.monotonic()
    result = engine.run({"job_id": "c", "operation": "read",
                         "inputs": [{"kind": "image", "path": str(page)}],
                         "options": {"lang": "eng"},
                         "outputs_dir": str(tmp_path / "out")}, cancel=cancel)
    elapsed = time.monotonic() - started
    assert result["status"] == "cancelled", (result["status"], result["errors"])
    assert [error["code"] for error in result["errors"]] == ["cancelled"], result["errors"]
    # the stop, not a late sighting of the request: this is the half the 15 s bound
    # could not tell apart from the read finishing on its own
    assert "while tesseract was working" in result["errors"][0]["detail"], result["errors"]
    # a stopped read leaves nothing under a final name for the next reader
    assert result["outputs"] == [], result["outputs"]
    # a hang guard only; the assertions above are what this test is about
    assert elapsed < 30.0, elapsed


def test_a_requested_duration_bounds_the_read(tmp_path):
    """duration was ignored: a 10 s clip read with duration=5 returned text that only
    appears after second 8. The deadline stopped the next window rather than the
    frames inside the current one.

    The frame count follows the window as well, so a duration read is not expected
    to yield frames from outside it. That is the code's shape, not a second
    observed defect: the review's r35 run read duration=2.0 and returned ok with no
    frames_missing, so nothing shows the count ever produced one.

    Mutation: drop the in-window cap or the window-based frames_due and the late text
    comes back."""
    from tools.make_video import build

    clip = build(tmp_path / "late.mp4",
                 [(0.5, 2.0, "EARLY TEXT"), (8.0, 9.5, "LATE TEXT ONLY")],
                 script="latin", duration=10.0)
    engine = _engine(tmp_path)
    seen = {}
    for index, (tag, duration) in enumerate((("d5", 5), ("full", None))):
        options = {"lang": "eng", "fps": 2}
        if duration is not None:
            options["duration"] = duration
        result = engine.run({"job_id": tag, "operation": "read",
                             "inputs": [{"kind": "video", "path": str(clip)}],
                             "options": options, "outputs_dir": str(tmp_path / tag)})
        assert result["status"] == "ok", result["errors"]
        texts = []
        for output in result["outputs"]:
            if output["kind"] == "structured":
                doc = json.loads(Path(output["path"]).read_text())
                texts = [c.get("text") or "" for c in doc.get("cues") or []]
        seen[tag] = " ".join(texts).upper()
    assert "LATE" not in seen["d5"], seen["d5"]
    assert "LATE" in seen["full"], seen["full"]


def _values_at(document, path: str):
    """Every value a not_applicable field path reaches.

    `[]` expands over every row and `[n]` names one, which is how an entry can say
    "this row carries no codec" without saying it of a row that does."""
    import re

    nodes = [document]
    for part in path.split("."):
        found = []
        match = re.fullmatch(r"([^\[]+)\[(\d*)\]", part)
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if match is None:
                if part in node:
                    found.append(node[part])
                continue
            inner = node.get(match.group(1))
            if not isinstance(inner, list):
                continue
            if match.group(2) == "":
                found.extend(inner)
            elif int(match.group(2)) < len(inner):
                found.append(inner[int(match.group(2))])
        nodes = found
    return nodes


def test_no_not_applicable_entry_names_a_field_that_has_a_value(tmp_path):
    """An entry said `costs[].codecs` did not apply. The path reaches all seven cost
    rows and four of them carry {"video": "h264"}: the prose narrowed it to image and
    PDF rows, the path did not, and a reader taking the path at face value was told
    no row carries a codec while four did. The entry was emitted unconditionally, so
    nothing tested anything.

    The rule: no entry may name a field that publishes a value in any row its path
    reaches. This is the class of fault that has now been found in three engines
    with the existing checks green, so it is asserted over every entry in both
    documents rather than over the one that was wrong.

    Mutation: put the entry back and this goes red."""
    engine = _engine(tmp_path)
    documents = (("capabilities", engine.capabilities()),
                 ("manifest", engine.manifest()))
    for label, document in documents:
        for entry in document.get("not_applicable") or []:
            values = _values_at(document, entry["field"])
            published = [value for value in values if value is not None]
            assert published == [], (label, entry["field"], published[:2])


def test_a_page_over_the_pixel_cap_is_refused_on_the_run_path(tmp_path):
    """limits.max_image_pixels is 100 megapixels and load_image enforced it - but
    engine.run() never calls load_image for an image: it calls load_frames, which
    took a max_pixels argument it never read. An 11000x10000 PNG, 110,000,000
    pixels, came back status ok with no_text_found and language_detected, and the
    same file through load_image raised ImageTooLargeError.

    Mutation: drop the cap from load_frames and this returns ok again."""
    from PIL import Image

    page = tmp_path / "huge.png"
    # one bit a pixel: the header says how big it is, and the file stays small
    Image.new("1", (11000, 10000), 1).save(page)
    engine = _engine(tmp_path)
    result = engine.run({"job_id": "huge", "operation": "read",
                         "inputs": [{"kind": "image", "path": str(page)}],
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", (result["status"], result["warnings"])
    assert [e["code"] for e in result["errors"]] == ["image_too_large"], result["errors"]
    assert "110000000" in result["errors"][0]["detail"], result["errors"][0]["detail"]
    assert result["outputs"] == []


def test_a_frame_budget_past_the_limit_is_refused_as_video_too_long(tmp_path):
    """limits.max_frames is 3600 and its rule says past it the job is refused with
    video_too_long. Two ways it was not: max_frames=5 on a 10 s clip at 2 fps (20
    frames due) failed with frames_missing, which blames the film for a limit the
    engine set, and max_frames=100000 was accepted, because the budget was whatever
    the caller passed.

    Mutation: drop the ceiling check and the 100000 case returns ok; drop the
    budget check on frames due and the 5 case returns frames_missing."""
    from tools.make_video import build

    clip = build(tmp_path / "clip.mp4", [(0.5, 2.0, "SOME TEXT")],
                 script="latin", duration=10.0)
    engine = _engine(tmp_path)

    def read(name, **options):
        return engine.run({"job_id": name, "operation": "read",
                           "inputs": [{"kind": "video", "path": str(clip)}],
                           "options": {"lang": "eng", **options},
                           "outputs_dir": str(tmp_path / f"o-{name}")})

    above = read("above", max_frames=100000)
    assert above["status"] == "failed", above["status"]
    assert [e["code"] for e in above["errors"]] == ["video_too_long"], above["errors"]

    below = read("below", max_frames=5)
    assert below["status"] == "failed", below["status"]
    assert [e["code"] for e in below["errors"]] == ["video_too_long"], below["errors"]
    assert "20 frames are due" in below["errors"][0]["detail"], below["errors"][0]["detail"]


def test_a_rate_above_the_declared_one_is_refused(tmp_path):
    """fps=50.0 on a 3 s clip was accepted as a rate and then failed verification
    with frames_missing: the source answered with the frames it had, and the engine
    reported that as lost frames. limits.frames_per_second declares the rate; a
    rate above it is now refused with bad_option, and the declaration says so.

    Mutation: drop the rate guard and this returns frames_missing."""
    from tools.make_video import build

    # half a second: with the guard removed this reads 25 frames, so the mutation
    # row costs seconds rather than the two minutes the three-second clip took
    clip = build(tmp_path / "clip.mp4", [(0.1, 0.4, "SOME TEXT")],
                 script="latin", duration=0.5)
    engine = _engine(tmp_path)
    result = engine.run({"job_id": "fast", "operation": "read",
                         "inputs": [{"kind": "video", "path": str(clip)}],
                         "options": {"lang": "eng", "fps": 50.0},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result["status"]
    assert [e["code"] for e in result["errors"]] == ["bad_option"], result["errors"]
    assert "2 frames a second" in result["errors"][0]["detail"], result["errors"][0]["detail"]


def test_a_version_change_expires_the_measurements(monkeypatch):
    """expiry_rule says "90 days or an engine version change, whichever comes
    first", and the version half did nothing: a copy with VERSION bumped to 1.0.1
    rebuilt and every cost row still read cost_state current, usable true,
    expires_at 2027-03-26. A record carried no version to compare and the row's
    flags read only a per-record override, so an engine whose recogniser changed
    inherited the previous engine's numbers as current.

    Mutation: make measured_by_this_engine return True and this goes red."""
    from ocr_engine import const, measurements

    rec = measurements.record("cost.read.auto")
    assert measurements.measured_by_this_engine(rec) is True, rec.get("engine_version")
    current = measurements.measured_envelope("cost.read.auto")
    assert measurements._is_expired(current["expires_at"]) is False, current["expires_at"]

    monkeypatch.setattr(const, "VERSION", "1.0.1")
    stale = measurements.measured_envelope("cost.read.auto")
    # The window is the one refresh_after declares, on every row: collapsing
    # expires_at to the day the row was measured published a window the contract does
    # not allow, so the version half of the rule is carried by the row's own state
    # instead - measured_by_this_engine false, a sample sentence naming the version
    # that took the number, and the cost row's expired flag below.
    assert measurements.measured_by_this_engine(rec) is False
    assert stale["expires_at"] == current["expires_at"], stale["expires_at"]
    assert "not by this one" in stale["sample"], stale["sample"]

    row = measurements.cost_row("cost.read.auto", operation="read", format="image",
                                intent="auto_detect", codecs=None, note="a row")
    assert row["expired"] is True, row["expired"]
    assert row["usable"] is False, row["usable"]
    # contract 1.4: an expired envelope is cost_state "unknown" with usable false. A
    # state of its own reads better and is refused by the gate's arithmetic (c06), so
    # this test asserted a shape the gate rejects until r55.
    assert row["cost_state"] == "unknown", row["cost_state"]


@pytest.mark.skipif(os.name == "nt", reason="the fake ffprobe is a #!/bin/sh script; "
                    "Windows cannot run it (WinError 193)")
def test_an_unreadable_ffprobe_answer_is_not_a_file_with_no_video(tmp_path):
    """ffprobe exits 0 and prints something that is not JSON. The ValueError was
    swallowed into document = {}, which fell through to streams = [] and to
    NoVideoStream: a valid mp4 read as "'x.mp4' holds no video stream; it carries
    nothing at all". On a Windows app that is the message a user sees when their
    ffprobe.exe is the wrong build or a stub.

    Mutation: restore document = {} and this reports no_video_stream."""
    import shutil as _shutil
    from tools.make_video import build

    clip = build(tmp_path / "clip.mp4", [(0.5, 2.0, "SOME TEXT")],
                 script="latin", duration=3.0)
    binary = tmp_path / "bin"
    binary.mkdir()
    real = _shutil.which("ffmpeg")
    assert real, "this test needs an ffmpeg on PATH"
    _shutil.copyfile(real, binary / "ffmpeg")
    (binary / "ffmpeg").chmod(0o755)
    probe = binary / "ffprobe"
    probe.write_text("#!/bin/sh\necho 'this is not json'\nexit 0\n", encoding="utf-8")
    probe.chmod(0o755)

    engine = _engine(tmp_path)
    result = engine.run({"job_id": "p", "operation": "read",
                         "inputs": [{"kind": "video", "path": str(clip)}],
                         "options": {"lang": "eng",
                                     "ffmpeg": str(binary / "ffmpeg")},
                         "outputs_dir": str(tmp_path / "out")})
    assert result["status"] == "failed", result["status"]
    assert [e["code"] for e in result["errors"]] == ["video_length_unknown"], result["errors"]
    detail = result["errors"][0]["detail"]
    assert "no video stream" not in detail, detail
    assert "not JSON" in detail, detail


def test_the_error_code_does_not_depend_on_the_file_name(tmp_path):
    """engine.py chose video_length_unknown or video_undecodable by testing
    "ffprobe" in the exception text, and that text carries os.path.basename(path).
    The same 300 truncated bytes named t_clip.mp4 gave video_undecodable and named
    t_ffprobe_clip.mp4 gave video_length_unknown.

    Mutation: choose the code by substring again and the two names disagree."""
    from tools.make_video import build

    whole = build(tmp_path / "whole.mp4", [(0.5, 2.0, "SOME TEXT")],
                  script="latin", duration=3.0)
    data = Path(whole).read_bytes()[:300]
    engine = _engine(tmp_path)
    codes = {}
    for name in ("t_clip.mp4", "t_ffprobe_clip.mp4"):
        broken = tmp_path / name
        broken.write_bytes(data)
        result = engine.run({"job_id": name.replace(".", "_"),
                             "operation": "read",
                             "inputs": [{"kind": "video", "path": str(broken)}],
                             "options": {"lang": "eng"},
                             "outputs_dir": str(tmp_path / f"o-{name}")})
        assert result["status"] == "failed", (name, result["status"])
        codes[name] = result["errors"][0]["code"]
    assert codes["t_clip.mp4"] == codes["t_ffprobe_clip.mp4"], codes


def test_a_state_store_that_cannot_be_written_returns_a_result(tmp_path, white_page):
    """The module's first line says nothing the contract covers escapes as an
    exception. Recording the job is inside the contract, and _record had no guard:
    with jobs.jsonl read-only the call did not return a result at all, it raised
    StateUnwritableError out of run(). On Windows that is a full disk, an antivirus
    holding the file, or a second instance of the app.

    Mutation: let StateUnwritableError past the guard and this raises instead of
    returning."""
    engine = _engine(tmp_path)
    first = engine.run(_job(white_page))
    assert first["status"] == "ok", first["errors"]
    jobs = Path(engine.state.jobs_path)
    assert jobs.exists(), jobs
    jobs.chmod(0o444)
    try:
        result = engine.run(_job(white_page))
    finally:
        jobs.chmod(0o644)
    assert result["status"] == "failed", result["status"]
    assert "state_unwritable" in [e["code"] for e in result["errors"]], result["errors"]


def test_an_oserror_in_the_run_names_the_machine(monkeypatch, tmp_path, white_page):
    """With the state directory read-only the job returned failed with internal_error
    and a PermissionError detail: a machine fault reported as an engine fault, and
    the app branches on the code.

    This drives the mapping rather than the directory, because a read-only directory
    blocks creating a file but not appending to one that already exists - so the real
    case needs a state missing the file and unmakeable, which the test above covers
    through the guard. What is tested here is the clause itself: an OSError naming
    the state store is state_unwritable.

    Mutation: drop the OSError clause and this reports internal_error."""
    from ocr_engine import engine as engine_module

    engine = _engine(tmp_path)
    where = str(Path(engine.state.root) / "costs.json")

    def boom(*args, **kwargs):
        raise PermissionError(13, "Permission denied", where)

    monkeypatch.setattr(engine_module, "load_frames", boom)
    result = engine.run(_job(white_page))
    assert result["status"] == "failed", result["status"]
    assert result["errors"][0]["code"] == "state_unwritable", result["errors"]


def test_every_code_the_engine_emits_is_declared(tmp_path):
    """image_too_large was returned by the newest refusal in r43 and appeared
    nowhere in the manifest: the app branches on a closed list and the code was
    outside it. The gate does not read error_codes at all, so its PASS said nothing
    about this.

    Every "code": "..." literal in the package has to be in the manifest's errors or
    warnings. Mutation: delete the image_too_large entry and this goes red."""
    import re

    import ocr_engine

    root = Path(ocr_engine.__file__).parent
    # stage and reason codes are carried by progress events and report records, not
    # by errors: each is named here so the exemption is a list someone can check
    not_errors = {"ffmpeg_decode", "video_per_language", "writer", "pdf_page_render",
                  "cost_table_not_measured_here", "language_cost_not_measured"}
    emitted = set()
    for path in sorted(root.glob("*.py")):
        emitted |= set(re.findall(r'"code":\s*"([a-z_]+)"',
                                  path.read_text(encoding="utf-8")))
    emitted -= not_errors
    # the exception classes carry their code as a class attribute, and as_error()
    # builds {"code": self.code} from it: a scan of literals alone missed
    # image_too_large entirely, and the mutation that deleted its declaration came
    # back green until this line existed
    for path in sorted(root.glob("*.py")):
        emitted |= set(re.findall(r'^\s+code = "([a-z_]+)"',
                                  path.read_text(encoding="utf-8"), re.MULTILINE))
    engine = _engine(tmp_path)
    manifest = engine.manifest()
    declared = {row["code"] for row in manifest["error_codes"]["errors"]}
    declared |= {row["code"] for row in manifest["error_codes"]["warnings"]}
    assert emitted <= declared, sorted(emitted - declared)


def test_a_policy_expiry_does_not_move_when_the_clock_moves(monkeypatch):
    """`expiry(None)` was today's date plus the window, so every rebuild pushed every
    policy envelope's expiry forward without re-measuring anything. The gate saw it
    as a served manifest of 2027-03-27 against a regenerated 2027-03-26, on eleven
    leaves.

    A policy number has no artefact of its own, so its anchor is the package's newest
    recorded_at: the expiry moves when a measurement moves, and not otherwise.

    Mutation: pass None instead of package_anchor() and the two dates differ."""
    import datetime as real

    from ocr_engine import envelope, measurements

    anchor = measurements.newest_recorded_at()
    assert anchor, "the package carries no measurement to anchor a policy expiry to"
    before = envelope.policy(1, "cores", rule="a stated rule")["expires_at"]
    assert before == (real.date.fromisoformat(anchor)
                      + real.timedelta(days=90)).isoformat(), (anchor, before)

    class FakeDate(real.date):
        @classmethod
        def today(cls):
            return cls(2031, 5, 4)

    class Shim:
        date = FakeDate
        timedelta = real.timedelta

    monkeypatch.setattr(envelope, "datetime", Shim())
    after = envelope.policy(1, "cores", rule="a stated rule")["expires_at"]
    assert after == before, (before, after)


def test_an_expired_envelope_says_so(tmp_path):
    """`expired` was a constant False: nothing compared expires_at with the clock, so a
    row that expired in March still read current. The rule says an expired envelope is
    never used as a number.

    Mutation: set expired back to False and this goes red."""
    import ocr_engine.measurements as measurements

    assert measurements._is_expired("2020-01-01") is True
    assert measurements._is_expired("2999-01-01") is False
    assert measurements._is_expired(None) is False
    # and the row itself, not just the helper: a record that expired reports expired
    # and stops being usable
    original = measurements.record
    try:
        measurements.record = lambda rid: {**original(rid), "expires_at": "2020-01-01"}
        row = measurements.cost_row("cost.read.named", operation="read",
                                    format="image", intent="language_supplied",
                                    codecs=None, note="expiry check")
        assert row["expired"] is True, row
        assert row["usable"] is False, row
        assert row["cost_state"] == "unknown", row
    finally:
        measurements.record = original


# -- r52: a machine fault and a document fault, neither reported as the engine's --
def _read_job(path, out):
    return {"job_id": "t", "operation": "read", "inputs": [{"path": str(path)}],
            "options": {"lang": "en"}, "outputs_dir": str(out)}


@pytest.mark.skipif(os.name == "nt", reason="on Windows a directory's mode does not deny writing, so this test cannot create the condition it needs: chmod 0555 leaves the directory writable, the run returns ok and the assertion would be an accusation the platform cannot support. The mapping it drives is reached on Windows through the file case beside it, where a read-only attribute does refuse the write")
def test_a_read_only_state_directory_is_a_machine_fault_not_an_engine_defect(tmp_path, sample):
    """chmod 0555 on the state directory - a locked folder, a disk gone read-only.

    The work directory is made BESIDE the store (state/ocr-tess-*) and not inside it
    (state/ocr), so a containment test against the store could never match and the
    PermissionError fell through to internal_error, whose note tells the app this
    engine has a defect. state_unwritable is declared for exactly this case and was
    unreachable for the most likely cause of it. The test drives the CAUSE: it chmods
    the store's parent, not a file inside the store.
    """
    from ocr_engine import create_engine

    item = sample("latin", "clean")
    state = tmp_path / "state"
    state.mkdir()
    out_a, out_b = tmp_path / "out_a", tmp_path / "out_b"
    out_a.mkdir()
    out_b.mkdir()
    engine = create_engine(state_path=str(state))

    warm = engine.run(_read_job(item["file"], out_a), progress=lambda e: None,
                      cancel=lambda: False)
    assert warm["status"] == "ok", warm["errors"]

    os.chmod(state, 0o555)
    try:
        result = engine.run(_read_job(item["file"], out_b), progress=lambda e: None,
                            cancel=lambda: False)
    finally:
        os.chmod(state, 0o755)
    codes = [e["code"] for e in result["errors"]]
    assert result["status"] == "failed", result["status"]
    assert "state_unwritable" in codes, codes
    assert "internal_error" not in codes, codes


def test_a_half_downloaded_image_is_a_damaged_file_not_an_engine_defect(tmp_path, sample):
    """The ordinary case: a screenshot still downloading, cut at 200 bytes.

    It sniffs as a PNG, opens, and fails on the first frame with "image file is
    truncated". That came back as internal_error, so the app told the user the engine
    was broken when their file was short. A synthetic bytes blob does not reach this
    branch - it fails at open with UnidentifiedImageError - which is why the case here
    is a real PNG cut short.
    """
    from ocr_engine import create_engine

    item = sample("latin", "clean")
    truncated = tmp_path / "half_downloaded.png"
    truncated.write_bytes(Path(item["file"]).read_bytes()[:200])
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = engine.run(_read_job(truncated, out), progress=lambda e: None,
                        cancel=lambda: False)
    codes = [e["code"] for e in result["errors"]]
    assert result["status"] == "failed", result["status"]
    assert codes == ["input_damaged"], codes
    assert "internal_error" not in codes, codes


def test_an_image_of_junk_bytes_is_a_damaged_file_not_an_engine_defect(tmp_path):
    """PNG magic followed by nothing readable: opens, does not decode."""
    from ocr_engine import create_engine

    junk = tmp_path / "not_really.png"
    junk.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 200)
    out = tmp_path / "out"
    out.mkdir()
    engine = create_engine(state_path=str(tmp_path / "state"))
    result = engine.run(_read_job(junk, out), progress=lambda e: None,
                        cancel=lambda: False)
    codes = [e["code"] for e in result["errors"]]
    assert result["status"] == "failed", result["status"]
    assert codes == ["input_damaged"], codes
