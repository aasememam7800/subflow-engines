import hashlib
import json
import pathlib
import subprocess
import sys
import tarfile
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import pack as pack_tool  # noqa: E402
from line_quality_engine.line_quality import PROGRAM_LANGUAGES  # noqa: E402


def test_manifest_declares_all_20_and_no_pt_pt():
    manifest = json.loads((ROOT / "manifest.json").read_text("utf-8"))
    tags = [row["tag"] for row in manifest["languages"]]
    assert tags == list(PROGRAM_LANGUAGES) and len(tags) == 20
    assert "pt-PT" not in tags and "pt-BR" in tags
    assert manifest["accepts"][0]["text_languages"] == tags
    assert manifest["resources"]["network"] is False
    assert manifest["translates"] is False


def test_manifest_matches_code_and_shipped_paths_exist():
    manifest = pack_tool.check_manifest(ROOT)
    for rel in manifest["shipped_paths"]:
        assert (ROOT / rel).exists(), rel
    shipped = [p.relative_to(ROOT).as_posix()
               for p in pack_tool.shipped_files(ROOT)]
    assert not any("ai_engine" in s or s.endswith("core.py")
                   or "__pycache__" in s for s in shipped)


def test_tampered_manifest_is_refused_by_name():
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        for path in pack_tool.shipped_files(ROOT):
            dest = root / path.relative_to(ROOT)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(path.read_bytes())
        manifest = json.loads((root / "manifest.json").read_text("utf-8"))
        manifest["languages"] = manifest["languages"][:-1]  # drop ko
        (root / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False), "utf-8")
        try:
            pack_tool.check_manifest(root)
        except SystemExit as e:
            assert "languages_mismatch" in str(e)
        else:
            raise AssertionError("tampered manifest was accepted")


def test_pack_is_byte_deterministic():
    with tempfile.TemporaryDirectory() as tmp:
        a = pack_tool.pack(pathlib.Path(tmp) / "a.tar.gz", ROOT)
        b = pack_tool.pack(pathlib.Path(tmp) / "b.tar.gz", ROOT)
        assert a["sha256"] == b["sha256"] and a["build"] == b["build"]
        assert "unsigned" in a["status"]


def test_extracted_archive_runs_cli_and_refuses_pt_pt():
    with tempfile.TemporaryDirectory() as tmp:
        archive = pathlib.Path(tmp) / "pkg.tar.gz"
        pack_tool.pack(archive, ROOT)
        with tarfile.open(archive) as tar:
            tar.extractall(tmp, filter="data")
        engine = pathlib.Path(tmp) / "line-quality-engine"
        manifest = json.loads((engine / "manifest.json").read_text("utf-8"))
        assert manifest["build"].startswith("0.1.0+")
        srt = pathlib.Path(tmp) / "in.srt"
        srt.write_text(
            "1\n00:00:00,000 --> 00:00:02,000\nمرحبا بالعالم\n",
            encoding="utf-8")
        ok = subprocess.run(
            [sys.executable, "-m", "line_quality_engine", "check", str(srt),
             "--lang", "ar", "--json"],
            cwd=engine, capture_output=True, text=True)
        assert ok.returncode == 0, ok.stderr
        assert json.loads(ok.stdout)["cue_count"] == 1
        bad = subprocess.run(
            [sys.executable, "-m", "line_quality_engine", "check", str(srt),
             "--lang", "pt-PT"],
            cwd=engine, capture_output=True, text=True)
        assert bad.returncode == 2
        assert "unsupported_language" in bad.stderr
        langs = subprocess.run(
            [sys.executable, "-m", "line_quality_engine", "languages"],
            cwd=engine, capture_output=True, text=True)
        assert len(langs.stdout.strip().splitlines()) == 20
