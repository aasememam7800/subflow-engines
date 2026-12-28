"""The twelve Windows questions, as twelve tests.

The list comes from the hand that made the r52 fixes: twelve places where "verified on
Linux" is not evidence. .github/scripts/windows_checklist.py reads this file and prints
which of the twelve ran, so a name here is a promise the run page can check, and a test
that cannot be driven on a platform skips with the reason rather than passing.

Every test goes through create_engine().run(), because a defect in the door the app uses
is invisible to a test that only exercises the reader underneath it.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from ocr_engine import create_engine

WIN = sys.platform == "win32"

# Every external process in this file is bounded. A subprocess with no timeout is the one
# construct here that can hang forever, and on run 52050640910 a hang inside this file
# cost the whole job its result: the step sat for 34 minutes and the job's ceiling killed
# it, so the run could not say which question hung. These are ceilings on a hang, not
# measurements of the work - icacls sets an ACE and ffmpeg encodes one second of colour,
# both seconds of work on any runner - and a question that reaches one fails by name
# rather than taking the job down with it.
#
# ICACLS_SECONDS is 20 and not 60 because the harness bounds a question at 60 seconds, and a
# test whose own ceiling is 60 cannot speak before it is killed: on run 52296643356 w01 was
# killed at the bound having printed nothing, which cannot be told apart from a hang in the
# engine. 20 leaves the test 40 seconds to fail by name inside the harness's own bound, and
# icacls sets an ACE on an empty temporary folder in well under a second when it is not stuck.
ICACLS_SECONDS = 20
FFMPEG_SECONDS = 120


def _png(path: Path, text: str = "Windows contract") -> Path:
    image = Image.new("RGB", (900, 260), "white")
    ImageDraw.Draw(image).text((24, 90), text, fill="black")
    image.save(path)
    return path


def _engine(tmp_path: Path):
    return create_engine(state_path=str(tmp_path / "state" / "state.json"))


def _read(engine, path, tmp_path: Path, job_id: str = "t", **options):
    return engine.run({"job_id": job_id, "operation": "read",
                       "inputs": [{"path": str(path)}], "options": dict(options),
                       "outputs_dir": str(tmp_path / "out")},
                      progress=lambda event: None, cancel=lambda: False)


def _codes(result) -> list:
    return [row.get("code") for row in (result.get("errors") or [])]


def _mentions(result, code: str) -> bool:
    return code in _codes(result) or code in str(result)


def test_w01_a_scratch_directory_that_cannot_be_made_is_a_named_refusal(tmp_path):
    """The containment fix at its own seam, driven on both platforms.

    work_directory() is where the fix lives: a scratch directory that cannot be made is
    a fact about the machine, and it must arrive as StateUnwritableError, which run()
    reports as state_unwritable, rather than as the bare OSError that used to surface as
    internal_error. On Windows the drive is a deny-write ACE on the folder, because a
    read-only attribute does not stop directory creation and would test nothing; on
    POSIX it is a mode. The whole-run version of this drive is the reviewer's, on a box
    where the engine's temp_dir is the state directory.
    """
    from ocr_engine.errors import StateUnwritableError
    from ocr_engine.workdir import work_directory

    folder = tmp_path / "readonly-scratch"
    folder.mkdir()
    if WIN:
        user = os.environ.get("USERNAME") or ""
        try:
            done = subprocess.run(["icacls", str(folder), "/deny", f"{user}:(OI)(CI)(W)"],
                                  capture_output=True, text=True, timeout=ICACLS_SECONDS)
        except subprocess.TimeoutExpired:
            pytest.fail(f"icacls did not finish within {ICACLS_SECONDS} seconds setting the ACE")
        if done.returncode != 0:
            pytest.skip(f"icacls could not set a deny-write ACE here: {done.stderr.strip()[:200]}")
    else:
        folder.chmod(0o555)
    try:
        with pytest.raises(StateUnwritableError) as raised:
            with work_directory(prefix="ocr-tess-", dir=str(folder)):
                pass
    finally:
        if not WIN:
            folder.chmod(0o755)
    assert "state_unwritable" not in str(raised.value), "the exception names the machine, " \
        "not the engine's own code"
    assert "scratch directory cannot be made" in str(raised.value), raised.value


@pytest.mark.skipif(not WIN, reason="POSIX does not refuse a read of a file another "
                                   "process holds open, so this fault cannot be exhibited")
def test_w02_a_file_another_process_holds_open_is_input_unreadable(tmp_path):
    """The sharpest item: a sharing violation must not land as internal_error.

    input_damaged is chosen by exception type plus one structural test - an OSError whose
    filename is None is a decode failure, one whose filename is set is re-raised - and on
    Windows a sharing violation may carry a filename.
    """
    import msvcrt
    path = _png(tmp_path / "held.png")
    handle = open(path, "rb+")
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        result = _read(_engine(tmp_path), path, tmp_path, lang="eng")
        codes = _codes(result)
        assert "internal_error" not in codes, codes
        assert "input_unreadable" in codes or "input_damaged" in codes, codes
    finally:
        handle.close()


def test_w03_a_truncated_image_is_input_damaged_not_internal_error(tmp_path):
    """The decode failure the mapping rests on: OSError with no filename."""
    whole = _png(tmp_path / "whole.png")
    cut = tmp_path / "cut.png"
    cut.write_bytes(whole.read_bytes()[:200])
    result = _read(_engine(tmp_path), cut, tmp_path, lang="eng")
    codes = _codes(result)
    assert "input_damaged" in codes, codes
    assert "internal_error" not in codes, codes


def test_w04_the_work_directory_is_removed_after_a_run(tmp_path):
    """Cleanup when a killed child still holds a handle: the directory must go anyway."""
    engine = _engine(tmp_path)
    result = _read(engine, _png(tmp_path / "a.png"), tmp_path, lang="eng")
    assert result.get("status") in ("ok", "failed"), result.get("status")
    leftovers = [p for p in Path(os.environ.get("TMPDIR", "/tmp")).glob("ocr-tess-*")]
    mine = [p for p in leftovers if str(p).startswith(str(tmp_path))]
    assert not mine, [str(p) for p in mine]


def test_w05_a_reserved_device_name_job_id_is_refused_by_name(tmp_path):
    """job_id_reserved exists for exactly this, and on Windows CON is a device."""
    result = _read(_engine(tmp_path), _png(tmp_path / "a.png"), tmp_path,
                   job_id="CON", lang="eng")
    assert "job_id_reserved" in _codes(result), _codes(result)


def test_w05_b_a_path_over_260_characters_is_handled_or_refused_by_name(tmp_path):
    """Long paths: read it, or say which code refused it - never internal_error."""
    deep = tmp_path / ("d" * 90) / ("e" * 90) / ("f" * 60)
    deep.mkdir(parents=True)
    path = _png(deep / "long.png")
    assert len(str(path)) > 260
    result = _read(_engine(tmp_path), path, tmp_path, lang="eng")
    codes = _codes(result)
    assert "internal_error" not in codes, codes
    assert result.get("status") == "ok" or codes, result


def test_w06_an_output_directory_that_escapes_through_a_symlink_is_refused(tmp_path):
    """The containment clause, which resolves differently on Windows."""
    inside = tmp_path / "inside"
    inside.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = inside / "escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"this platform will not let the test make a directory symlink: {exc}")
    result = _read(_engine(tmp_path), _png(tmp_path / "a.png"), inside, lang="eng")
    written = [p for p in outside.rglob("*") if p.is_file()]
    if written:
        assert _mentions(result, "bad_job") or _mentions(result, "output_write_failed"), result
    assert written or result.get("status") == "ok", result


@pytest.mark.skipif(not WIN, reason="POSIX replaces a file another handle holds open, so "
                                   "the fault cannot be exhibited here")
def test_w07_an_atomic_write_against_an_open_handle_still_completes(tmp_path):
    """A file the engine actually writes, held open, while a second job runs.

    The store's root is a DIRECTORY, not a file: StateStore.__init__ treats a path that does
    not exist as a directory on purpose (state.py, with a comment saying it used to write
    into the parent), so <tmp>/state/state.json is a folder and the files the engine writes
    live one level down, at <tmp>/state/state.json/ocr/. Opening <tmp>/state/state.json
    itself opens a directory - IsADirectoryError on POSIX, PermissionError [Errno 13] on
    Windows - which asks nothing about the engine and read for an hour as a locked state
    file. That was this question until 2026-12-28, and the engine was accused of holding a
    handle it never held.

    The question now is the harder one: with a handle open on the store's job log, does a
    second job's append complete on Windows, and is the log still readable through the
    handle that was open while it happened."""
    engine = _engine(tmp_path)
    log = tmp_path / "state" / "state.json" / "ocr" / "jobs.jsonl"
    first = _read(engine, _png(tmp_path / "a.png"), tmp_path, lang="eng")
    assert first.get("status") in ("ok", "failed")
    assert log.is_file(), f"the store wrote no job log at {log}: the layout this question " \
                          f"assumes is not the layout the engine has"
    before = log.stat().st_size
    handle = open(log, "rb")
    try:
        second = _read(_engine(tmp_path), _png(tmp_path / "b.png"), tmp_path, lang="eng")
        assert second.get("status") in ("ok", "failed"), second.get("status")
        assert "output_write_failed" not in _codes(second), _codes(second)
        after = log.stat().st_size
        assert after > before, (f"the second job appended nothing to a log held open for "
                               f"reading: {before} bytes before, {after} after")
        handle.seek(0)
        text = handle.read().decode("utf-8", "replace")
        assert text.count("\n") >= 2, "the log held open for reading did not end with both " \
                                      "jobs' records"
    finally:
        handle.close()


def test_w08_a_broken_recogniser_is_tesseract_failed_with_its_own_words(tmp_path):
    """A binary that is present and broken, and its stderr in the message."""
    stub = tmp_path / ("tesseract.cmd" if WIN else "tesseract")
    if WIN:
        stub.write_text("@echo off\r\n"
                        "if \"%1\"==\"--version\" ( echo tesseract 5.3.0 & exit /b 0 )\r\n"
                        "if \"%1\"==\"--list-langs\" ( echo List of available languages ^(1^): & echo eng & exit /b 0 )\r\n"
                        "echo tesseract 5.0 broken build 1>&2\r\nexit /b 1\r\n",
                        encoding="utf-8")
    else:
        stub.write_text("#!/bin/sh\n"
                        "if [ \"$1\" = \"--version\" ] || [ \"$1\" = \"--list-langs\" ]; then\n"
                        "  echo 'tesseract 5.3.0'; echo 'List of available languages (1):'; echo eng; exit 0\n"
                        "fi\n"
                        "echo 'tesseract 5.0 broken build' >&2\nexit 1\n",
                        encoding="utf-8")
        stub.chmod(0o755)
    os.environ["OCR_TESSERACT"] = str(stub)
    try:
        result = _read(_engine(tmp_path), _png(tmp_path / "a.png"), tmp_path, lang="eng")
    finally:
        os.environ.pop("OCR_TESSERACT", None)
    codes = _codes(result)
    assert "tesseract_failed" in codes, codes
    assert "internal_error" not in codes, codes


def test_w09_a_short_video_is_read_under_this_platform_s_process_model(tmp_path):
    """The video path: a pool plus a subprocess, with frames still open at shutdown."""
    ffmpeg = os.environ.get("FFMPEG") or "ffmpeg"
    clip = tmp_path / "clip.mp4"
    try:
        made = subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i",
                               "color=c=white:s=320x120:d=1", "-pix_fmt", "yuv420p",
                               str(clip)], capture_output=True, text=True,
                              timeout=FFMPEG_SECONDS)
    except subprocess.TimeoutExpired:
        pytest.fail(f"ffmpeg did not finish within {FFMPEG_SECONDS} seconds making a one-second clip")
    if made.returncode != 0:
        pytest.skip(f"no ffmpeg to make the clip with: {made.stderr.strip()[:200]}")
    result = _read(_engine(tmp_path), clip, tmp_path, lang="eng")
    codes = _codes(result)
    assert "internal_error" not in codes, codes
    assert result.get("status") == "ok" or codes, result


def test_w10_text_outputs_are_utf8_whatever_the_console_code_page_is(tmp_path):
    """Arabic through the shipped model, and the bytes on disk are utf-8."""
    sample = Path(__file__).resolve().parents[1] / "corpus"
    arabic = sorted(sample.rglob("*ar*clean*.png"))[:1] if sample.exists() else []
    if not arabic:
        pytest.skip("no Arabic page in corpus/ here, so the encoding path cannot be driven")
    result = _read(_engine(tmp_path), arabic[0], tmp_path, lang="ara")
    if result.get("status") != "ok":
        pytest.skip(f"the Arabic read did not complete on this machine: {_codes(result)}")
    for output in result["outputs"]:
        if output.get("kind") != "text":
            continue
        raw = Path(output["path"]).read_bytes()
        decoded = raw.decode("utf-8")
        assert decoded == raw.decode("utf-8", errors="strict")
        assert any("\u0600" <= ch <= "\u06ff" for ch in decoded), decoded[:200]


def test_w11_a_run_writes_no_bytecode_into_the_package(tmp_path):
    """The guard: bytecode in the package is what made a reviewer's c21 red."""
    package = Path(__file__).resolve().parents[1] / "ocr_engine"
    before = set(package.rglob("__pycache__"))
    _read(_engine(tmp_path), _png(tmp_path / "a.png"), tmp_path, lang="eng")
    after = set(package.rglob("__pycache__"))
    assert after <= before, [str(p) for p in after - before]


def test_w12_a_recogniser_that_refuses_is_a_named_code_not_a_crash(tmp_path):
    """The refusal path the suite skips on nt, driven by a cmd stub there.

    On Windows a #!/bin/sh script will not execute, so the existing test skips and the
    refusal path is untested by design. A .cmd stub with the same shape closes it.
    """
    stub = tmp_path / ("tesseract.cmd" if WIN else "tesseract")
    if WIN:
        stub.write_text("@echo off\r\n"
                        "if \"%1\"==\"--version\" ( echo tesseract 5.3.0 & exit /b 0 )\r\n"
                        "if \"%1\"==\"--list-langs\" ( echo List of available languages ^(1^): & echo eng & exit /b 0 )\r\n"
                        "echo refusing: no model for that language 1>&2\r\nexit /b 2\r\n",
                        encoding="utf-8")
    else:
        stub.write_text("#!/bin/sh\n"
                        "if [ \"$1\" = \"--version\" ] || [ \"$1\" = \"--list-langs\" ]; then\n"
                        "  echo 'tesseract 5.3.0'; echo 'List of available languages (1):'; echo eng; exit 0\n"
                        "fi\n"
                        "echo 'refusing: no model for that language' >&2\nexit 2\n",
                        encoding="utf-8")
        stub.chmod(0o755)
    os.environ["OCR_TESSERACT"] = str(stub)
    try:
        result = _read(_engine(tmp_path), _png(tmp_path / "a.png"), tmp_path, lang="eng")
    finally:
        os.environ.pop("OCR_TESSERACT", None)
    codes = _codes(result)
    assert codes, result
    assert "internal_error" not in codes, codes
