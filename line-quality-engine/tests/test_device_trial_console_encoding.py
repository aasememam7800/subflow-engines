"""Device-trial regression: Arabic CLI output on a legacy console.

Found 2027-01-02 on Aasem's Windows 11 PC (SSH session, cp1252
console): ``languages`` and ``check`` crashed with
``'charmap' codec can't encode`` and exit 2, printing nothing.
PYTHONIOENCODING=cp1252 reproduces that console here; the CLI must
force UTF-8 stdio itself instead of depending on the code page.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SAMPLE = """1
00:00:01,000 --> 00:00:01,300
قصير

2
00:00:02,000 --> 00:00:05,000
سطر عربي عادي للفحص
"""


def _run_cp1252(*args):
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    env.pop("PYTHONUTF8", None)
    return subprocess.run(
        [sys.executable, "-m", "line_quality_engine", *args],
        cwd=ROOT, env=env, capture_output=True, timeout=60)


def test_languages_survives_cp1252_console():
    proc = _run_cp1252("languages")
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    out = proc.stdout.decode("utf-8")
    assert "ar\tالعربية" in out
    assert out.count("\n") >= 20


def test_check_arabic_survives_cp1252_console(tmp_path):
    sample = tmp_path / "sample-ar.srt"
    sample.write_text(SAMPLE, encoding="utf-8")
    proc = _run_cp1252("check", str(sample), "--lang", "ar")
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
    assert "سطرًا" in proc.stdout.decode("utf-8")
