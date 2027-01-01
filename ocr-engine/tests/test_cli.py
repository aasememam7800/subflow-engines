import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(*args):
    return subprocess.run([sys.executable, "-m", "ocr_engine", *args], cwd=ROOT,
                          capture_output=True, text=True, timeout=300)


def test_cli_reads_an_image_as_json(sample):
    proc = _run("image", sample("latin", "clean")["file"], "--lang", "eng", "--format", "json")
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert "quick" in payload["text"].lower()


def test_cli_writes_srt_file(video_en, tmp_path):
    out = tmp_path / "out.srt"
    proc = _run("video", str(video_en), "--lang", "eng", "--band", "bottom:0.3",
                "--fps", "1", "--out", str(out))
    assert proc.returncode == 0, proc.stderr
    text = out.read_text(encoding="utf-8")
    assert "-->" in text and text.strip().startswith("1")


def test_cli_lists_languages():
    from tests.helpers import require_langs
    require_langs("eng", "ara")
    proc = _run("langs")
    assert proc.returncode == 0
    assert "ara" in proc.stdout and "eng" in proc.stdout
    # Declared-but-unoffered models are not listed even when installed:
    # listing urd/hin/ind/msa here offered them by the back door.
    listed = set(proc.stdout.split())
    assert not listed & {"urd", "hin", "ind", "msa"}, proc.stdout


def test_cli_refuses_a_declared_but_unoffered_language(sample):
    """--lang urd must be refused by name, not read confidently.

    ur is declared proven false with offered_for empty because Nastaliq CER
    failed every measurement; the CLI door honours the same refusal as the
    contract class. Mutation: drop the pipeline refusal and this read runs."""
    proc = _run("image", sample("latin", "clean")["file"],
                "--lang", "urd", "--format", "json")
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "unsupported_language" in proc.stderr, proc.stderr
    assert "not offered" in proc.stderr, proc.stderr


def test_cli_reports_environment():
    proc = _run("doctor")
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["name"] == "ocr"


def test_cli_rejects_missing_folder(tmp_path):
    proc = _run("batch", str(tmp_path / "nope"))
    assert proc.returncode != 0
    assert "not a directory" in proc.stderr


def test_the_cli_writes_utf8_through_a_pipe_on_any_code_page(sample):
    """A redirected stdout is not a console.

    On Windows a console writes through WriteConsoleW as UTF-8, but a pipe uses the
    ANSI code page: with cp1252 forced, the CLI died with UnicodeEncodeError on the
    Arabic payload and wrote ZERO bytes, where the same command through a POSIX pipe
    was fine. The fix writes bytes; this test pins it by decoding the pipe as UTF-8
    under a non-UTF-8 PYTHONIOENCODING, which is the condition that broke."""
    import os

    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    proc = subprocess.run(
        [sys.executable, "-m", "ocr_engine", "image",
         sample("arabic", "clean")["file"], "--lang", "ara", "--format", "json"],
        cwd=ROOT, capture_output=True, timeout=300, env=env)
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    payload = json.loads(proc.stdout.decode("utf-8"))
    assert payload["text"].strip(), "the pipe carried no text"
    assert any("\u0600" <= ch <= "\u06ff" for ch in payload["text"]), payload["text"]
