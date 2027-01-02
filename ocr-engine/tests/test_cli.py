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


# --- device-trial defects, 2027-01-01 -------------------------------------
# 1. Common options written before the subcommand were swallowed: the
#    subcommand parser carried the same defaults as the parent, so its
#    defaults overwrote whatever the user wrote before the command word
#    (an unoffered --lang before `image` read text instead of refusing).
# 2. A missing numpy/Pillow/ffmpeg, and named engine failures generally,
#    left the CLI as a traceback instead of `code: detail` with exit 2.
# Every test below fails on that code and passes on the fix. — سراج


def _run_env(args, env_extra):
    import os

    env = dict(os.environ, **env_extra)
    return subprocess.run([sys.executable, "-m", "ocr_engine", *args], cwd=ROOT,
                          capture_output=True, text=True, timeout=300, env=env)


def test_common_options_before_the_subcommand_are_kept():
    from ocr_engine.cli import build_parser

    args = build_parser().parse_args([
        "--lang", "ara+eng", "--psm", "6", "--min-conf", "55",
        "--band", "bottom:0.25", "--region", "0.1,0.2,0.9,0.95",
        "--no-deskew", "--no-upscale", "--fast",
        "--tessdata", "td", "--tesseract", "tb",
        "--format", "json", "--out", "o.txt",
        "image", "x.png",
    ])
    assert args.lang == "ara+eng"
    assert args.psm == 6
    assert args.min_conf == 55.0
    assert args.band == ("bottom", 0.25)
    assert args.region == (0.1, 0.2, 0.9, 0.95)
    assert args.no_deskew is True
    assert args.no_upscale is True
    assert args.fast is True
    assert args.tessdata == "td"
    assert args.tesseract == "tb"
    assert args.format == "json"
    assert args.out == "o.txt"


def test_options_after_the_subcommand_overwrite_those_before_it():
    from ocr_engine.cli import build_parser

    args = build_parser().parse_args([
        "--lang", "ara", "--psm", "6", "--format", "txt",
        "image", "x.png", "--lang", "eng", "--format", "json",
    ])
    assert args.lang == "eng"
    assert args.format == "json"
    assert args.psm == 6  # written once, before the command: still kept


def test_common_option_defaults_survive_when_nothing_is_written():
    from ocr_engine.cli import build_parser

    args = build_parser().parse_args(["image", "x.png"])
    assert args.lang == "auto"
    assert args.psm == 0
    assert args.min_conf == 40.0
    assert args.band is None and args.region is None
    assert args.no_deskew is False and args.no_upscale is False
    assert args.fast is False
    assert args.tessdata is None and args.tesseract is None
    assert args.format is None and args.out is None


def test_cli_refuses_an_unoffered_language_written_before_the_command(sample):
    proc = _run("--lang", "urd", "image", sample("latin", "clean")["file"],
                "--format", "json")
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "unsupported_language" in proc.stderr, proc.stderr
    assert "not offered" in proc.stderr, proc.stderr
    assert not proc.stdout.strip(), proc.stdout


def test_cli_honours_lang_and_format_written_before_the_command(sample):
    proc = _run("--lang", "eng", "--format", "json",
                "image", sample("latin", "clean")["file"])
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert "quick" in payload["text"].lower()


def _blocked_dependency(tmp_path, module, package):
    """A directory whose `module` raises as if the package were absent."""
    if module == "PIL":
        pkg = tmp_path / "PIL"
        pkg.mkdir()
        (pkg / "__init__.py").write_text(
            "raise ModuleNotFoundError(\"No module named 'PIL'\", name='PIL')\n",
            encoding="utf-8")
    else:
        (tmp_path / f"{module}.py").write_text(
            f"raise ModuleNotFoundError(\"No module named '{module}'\", "
            f"name='{module}')\n", encoding="utf-8")
    return {"PYTHONPATH": str(tmp_path)}


def test_cli_names_a_missing_numpy_instead_of_a_traceback(sample, tmp_path):
    env = _blocked_dependency(tmp_path, "numpy", "numpy")
    proc = _run_env(["image", sample("latin", "clean")["file"], "--lang", "eng"], env)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "dependency_missing" in proc.stderr, proc.stderr
    assert "numpy" in proc.stderr, proc.stderr
    assert "pip install" in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr
    assert not proc.stdout.strip(), proc.stdout


def test_cli_names_a_missing_pillow_instead_of_a_traceback(sample, tmp_path):
    env = _blocked_dependency(tmp_path, "PIL", "Pillow")
    proc = _run_env(["image", sample("latin", "clean")["file"], "--lang", "eng"], env)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "dependency_missing" in proc.stderr, proc.stderr
    assert "Pillow" in proc.stderr, proc.stderr
    assert "pip install" in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr
    assert not proc.stdout.strip(), proc.stdout


def test_dependency_missing_is_declared_in_the_manifest():
    import ocr_engine

    declared = {row["code"] for row in
                ocr_engine.docs.manifest()["error_codes"]["errors"]}
    assert "dependency_missing" in declared


def test_cli_names_a_missing_ffmpeg_instead_of_a_traceback(video_en, tmp_path):
    env = {"OCR_FFMPEG": str(tmp_path / "no-such-ffmpeg")}
    proc = _run_env(["video", str(video_en), "--lang", "eng"], env)
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "ffmpeg_missing" in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr
    assert not proc.stdout.strip(), proc.stdout


def test_cli_names_a_damaged_image_instead_of_a_traceback(tmp_path):
    bad = tmp_path / "tiny.png"
    bad.write_bytes(b"\x89PNG not really a png")
    proc = _run("image", str(bad), "--lang", "eng")
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "input_damaged" in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_cli_refuses_an_empty_region_without_a_traceback(sample):
    proc = _run("image", sample("latin", "clean")["file"], "--lang", "eng",
                "--region", "0.5,0.5,0.5,0.9")
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "region" in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_cli_refuses_a_zero_fps_without_a_traceback(video_en):
    proc = _run("video", str(video_en), "--lang", "eng", "--fps", "0")
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "fps" in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_cli_names_a_missing_tesseract_instead_of_a_traceback(sample, tmp_path):
    proc = _run("image", sample("latin", "clean")["file"], "--lang", "eng",
                "--tesseract", str(tmp_path / "no-such-tesseract"))
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert "tesseract" in proc.stderr, proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_cli_names_an_unreadable_pdf_instead_of_a_traceback(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF- not really a pdf")
    proc = _run("pdf", str(bad), "--lang", "eng")
    assert proc.returncode == 2, (proc.returncode, proc.stdout, proc.stderr)
    assert ("pdf_unreadable" in proc.stderr
            or "pdf_renderer_missing" in proc.stderr), proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr
