from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

CACHE = ROOT / ".cache"
# the dev archive carries the built pages at corpus/; a working checkout builds them
# into .cache/corpus. The fixture looks in both rather than caring which.
CORPUS = ROOT / "corpus"
if not (CORPUS / "manifest.json").exists():
    CORPUS = CACHE / "corpus"

EN_CUES = [(0.5, 3.5, "The first subtitle line."),
           (4.0, 7.0, "The second subtitle line."),
           (7.5, 9.5, "And the third one.")]
AR_CUES = [(0.5, 3.5, "مرحبا بكم في الفيديو"),
           (4.0, 7.0, "هذا هو السطر الثاني"),
           (7.5, 9.5, "وهذا هو السطر الثالث")]


@pytest.fixture(scope="session")
def corpus_dir() -> Path:
    if not (CORPUS / "manifest.json").exists():
        from tools.make_corpus import build, missing_fonts
        missing = missing_fonts()
        if missing:
            pytest.skip("cannot build the corpus here: no font for "
                        + ", ".join(missing) + ". The dev archive carries the built "
                        "pages at corpus/, so extract that rather than building; on "
                        "Windows the font directory is tried after the shipped one")
        build(CORPUS)
    return CORPUS


@pytest.fixture(scope="session")
def corpus(corpus_dir) -> list[dict]:
    return json.loads((corpus_dir / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def sample(corpus):
    def pick(script: str, condition: str, index: int = 0) -> dict:
        for item in corpus:
            if (item["script"] == script and item["condition"] == condition
                    and Path(item["file"]).stem.endswith(f"_{index}_{condition}")):
                return item
        raise LookupError((script, condition, index))
    return pick


@pytest.fixture(scope="session")
def engine():
    from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine
    return OcrEngine(OcrConfig())


@pytest.fixture(scope="session")
def engine_en():
    from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine
    return OcrEngine(OcrConfig(lang="eng"))


@pytest.fixture(scope="session")
def video_en() -> Path:
    from tools.make_video import build
    path = CACHE / "video_en.mp4"
    if not path.exists():
        build(path, EN_CUES, script="latin")
    return path


@pytest.fixture(scope="session")
def video_ar() -> Path:
    """The Arabic video, loaded from a committed asset, never drawn here.

    Drawing it needs Pillow built with libraqm, which the Windows runner does not
    have, so the fixture used to raise at setup there and the Arabic test never ran
    on the platform the product ships to. The asset was rendered once on a machine
    with raqm; tests/assets/video_ar.json records the cues, the parameters, what
    rendered it and the mp4's sha256, and this fixture checks that digest, so the
    asset's integrity rests on the package rather than on a message. No fallback to
    drawing: a fallback would put the dependency back on the machine running the test."""
    asset = Path(__file__).resolve().parent / "assets" / "video_ar.mp4"
    if not asset.exists():
        pytest.skip(f"the pre-rendered Arabic video is missing from {asset}; it is "
                    f"committed, so a checkout without it is an incomplete checkout")
    import hashlib
    import json as _json
    record = _json.loads((asset.parent / "video_ar.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(asset.read_bytes()).hexdigest()
    assert digest == record["sha256"], (
        f"tests/assets/video_ar.mp4 hashes {digest} and video_ar.json records "
        f"{record['sha256']}: the asset is not the one the record describes")
    return asset
