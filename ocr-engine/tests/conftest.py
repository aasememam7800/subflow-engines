from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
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


# Every code any test sees come out of run(), collected for one assertion at the end
# of the session. A static scan of literals misses the next shape - a code returned
# from a helper, chosen by an if on message text, or looked up in a table - and this
# does not care how the string was made, only that it came out.
CODES_SEEN: set[str] = set()
# the union is kept on disk so a suite run in several sessions still ends with one
# accumulated set: a session here is capped at about two minutes of tests, and a
# check that only ever saw one chunk would be checking a slice of the engine
def _codes_file() -> Path:
    """Where the cross-session union lives: NOT beside the tree.

    From r69 the suite ships inside the package, so a run in place would grow a .cache
    inside the archive - and the gate is losing the exclusion that used to excuse one.
    The default is the temp directory, keyed by the tree's own path so one tree's chunks
    share a union and two trees never do; OCR_CODES_SEEN overrides it for a caller that
    wants it somewhere specific. The state directory the engine declares is not a home
    for it: several tests here deliberately make that directory unwritable, and a test
    artefact in the app's state store is the app reading a number a test run produced."""
    override = os.environ.get("OCR_CODES_SEEN")
    if override:
        return Path(override)
    key = hashlib.sha256(str(Path(__file__).resolve().parent.parent).encode("utf-8")).hexdigest()[:12]
    return Path(tempfile.gettempdir()) / f"ocr-suite-codes-{key}.json"


CODES_FILE = _codes_file()


def _load_codes() -> set:
    try:
        return set(json.loads(CODES_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _save_codes(seen: set) -> None:
    try:
        CODES_FILE.parent.mkdir(parents=True, exist_ok=True)
        CODES_FILE.write_text(json.dumps(sorted(seen)), encoding="utf-8")
    except OSError:
        pass


@pytest.fixture(scope="session", autouse=True)
def record_codes():
    from ocr_engine import engine as engine_module

    original = engine_module.OcrEngine.run

    def run(self, job, progress=None, cancel=None):
        result = original(self, job, progress=progress, cancel=cancel)
        if isinstance(result, dict):
            for row in list(result.get("errors") or []) + list(result.get("warnings") or []):
                if isinstance(row, dict) and row.get("code"):
                    CODES_SEEN.add(str(row["code"]))
        return result

    CODES_SEEN.update(_load_codes())
    engine_module.OcrEngine.run = run
    yield
    engine_module.OcrEngine.run = original
    _save_codes(CODES_SEEN)


def pytest_sessionfinish(session, exitstatus):
    """One assertion, at the end: every code a test saw is in the manifest."""
    if not CODES_SEEN:
        return
    import ocr_engine

    manifest = ocr_engine.docs.manifest()
    declared = {row["code"] for row in manifest["error_codes"]["errors"]}
    declared |= {row["code"] for row in manifest["error_codes"]["warnings"]}
    seen = CODES_SEEN | _load_codes()
    undeclared = sorted(seen - declared)
    print(f"\ncodes seen in results so far (all sessions): {len(seen)}, "
          f"declared in the manifest: {len(declared)}")
    if undeclared:
        print("UNDECLARED CODES SEEN: " + ", ".join(undeclared))
        session.exitstatus = 1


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
def video_en(tmp_path_factory) -> Path:
    """The English clip, built in a directory this run owns.

    It used to be built at ROOT/.cache/video_en.mp4. From r69 the suite ships inside
    the package, so a fixture that draws there leaves its frames and its mp4 in the
    archive a reader holds - 101 files per run, which is issue #3. A run-owned
    directory is the same shape the union already takes: what the run writes, the run
    keeps, and the tree it was handed comes back unchanged."""
    from tools.make_video import build
    path = tmp_path_factory.mktemp("video_en") / "video_en.mp4"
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
