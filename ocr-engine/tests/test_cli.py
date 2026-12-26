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


def test_cli_reports_environment():
    proc = _run("doctor")
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["name"] == "ocr"


def test_cli_rejects_missing_folder(tmp_path):
    proc = _run("batch", str(tmp_path / "nope"))
    assert proc.returncode != 0
    assert "not a directory" in proc.stderr
