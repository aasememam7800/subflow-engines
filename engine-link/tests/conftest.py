"""Fixtures: stub engines for the misbehaviours, and the three real ones.

The real engines are found through `ENGINE_LINK_ENGINES` (a path-separated list
of engine directories) or an `engines/` directory beside the project holding
`ocr`, `tts` and `formats`. Tests that need them are skipped, not failed, when
they are not there: the layer's own behaviour is proven with the stubs.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import uuid

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from engine_link import Brand, EngineLink  # noqa: E402
from engine_link.runner import make_media, subtitle_seconds  # noqa: E402

FIXTURE_PACKAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "fixtures", "stubpkg")

DEFAULT_COST = {
    "operation": "echo",
    "format": "txt",
    "intent": "one text in, one text out",
    "codecs": {"video": None, "audio": None, "subtitle": None},
    "cost": {"value": 12.0, "unit": "ms", "basis": "measured",
             "measured_at": "2026-12-26", "expires_at": "2027-03-26",
             "range": {"low": 10.0, "high": 14.0}},
    "tolerance": {"value": 2.0, "unit": "ms", "basis": "derived"},
    "samples": {"value": 3, "unit": "ok runs", "basis": "measured"},
    "expired": False, "usable": True, "cost_state": "current",
    "note": "median of 3 ok runs",
}


# The input files the tests name. They live under the system temporary directory,
# not a hardcoded `/tmp`, because the app's target platform is Windows and this
# suite is the evidence that the layer works there. `ENGINE_LINK_TEST_INPUTS`
# overrides the base for a machine that wants them elsewhere.
INPUT_BASE = os.environ.get("ENGINE_LINK_TEST_INPUTS") or os.path.join(
    tempfile.gettempdir(), "engine-link-inputs")
INPUT_NAMES = ("in.txt", "a.png", "b.png", "clip.mp4", "in.mp4", "in.ogg",
               "one.json", "two.json", "x.txt")


def inp(name: str) -> str:
    """The path of one test input file, under the portable base."""

    return os.path.join(INPUT_BASE, name)


INPUT_PATHS = tuple(inp(name) for name in INPUT_NAMES)


def pytest_runtest_logreport(report):
    """Say why a test failed, before the traceback that a log may truncate.

    A CI log that keeps the head and the tail of a long traceback can lose the
    assertion line entirely, which is how a red becomes something to infer rather
    than read. One line per failure, printed the moment it happens and again in
    the summary at the end.
    """

    if not report.failed or report.when not in ("setup", "call", "teardown"):
        return
    crash = getattr(report.longrepr, "reprcrash", None)
    message = getattr(crash, "message", None) or str(report.longrepr)
    first = message.strip().splitlines()[0][:400] if message.strip() else ""
    print(f"\nFAILED-AT-A-GLANCE {report.nodeid}\n  {first}")


def pytest_terminal_summary(terminalreporter, exitstatus, config):
    failed = list(terminalreporter.stats.get("failed") or [])
    if not failed:
        return
    terminalreporter.write_sep("=", "each failure in one line")
    for report in failed:
        crash = getattr(report.longrepr, "reprcrash", None)
        message = getattr(crash, "message", None) or str(report.longrepr)
        first = message.strip().splitlines()[0][:400] if message.strip() else ""
        terminalreporter.write_line(f"{report.nodeid}: {first}")


@pytest.fixture(scope="session", autouse=True)
def input_files():
    os.makedirs(INPUT_BASE, exist_ok=True)
    for path in INPUT_PATHS:
        if not os.path.exists(path):
            with open(path, "wb") as handle:
                handle.write(b"stub input\n")
    return INPUT_PATHS


@pytest.fixture(scope="session")
def brand() -> Brand:
    return Brand("TestProduct")


@pytest.fixture(scope="session")
def media(tmp_path_factory) -> dict:
    directory = str(tmp_path_factory.mktemp("media"))
    made = make_media(directory)
    made["subtitles_seconds"] = subtitle_seconds(made.get("subtitles", ""))
    return made


def _copy_package(directory: str, package: str) -> None:
    target = os.path.join(directory, package)
    os.makedirs(target, exist_ok=True)
    for name in ("__init__.py", "engine.py"):
        shutil.copyfile(os.path.join(FIXTURE_PACKAGE, name),
                        os.path.join(target, name))


def make_engine(directory: str, name: str = "a", manifest: str = "file",
                package: str | None = None, **spec) -> str:
    """Build one stub engine package and return its directory.

    `manifest` is `file` (a manifest.json beside the package), `none` (no file:
    the loader has to find the way in) or `bad_entry` (a manifest naming a module
    that does not exist).
    """

    # A unique package name per engine: two stubs in one test process would
    # otherwise share an import and read each other's spec.json.
    package = package or f"stubpkg_{name}_{uuid.uuid4().hex[:8]}"
    path = os.path.join(directory, name)
    os.makedirs(path, exist_ok=True)
    _copy_package(path, package)
    spec.setdefault("id", f"stub-{name}")
    spec.setdefault("package", package)
    if "costs" not in spec:
        default = json.loads(json.dumps(DEFAULT_COST))
        default["operation"] = spec.get("operation", "echo")
        spec["costs"] = [default]
    with open(os.path.join(path, "spec.json"), "w", encoding="utf-8") as handle:
        json.dump(spec, handle)
    if manifest == "file":
        engine = _load_stub(path, package)
        document = engine.manifest()
        if manifest == "file":
            with open(os.path.join(path, "manifest.json"), "w", encoding="utf-8") as handle:
                json.dump(document, handle, indent=1)
    elif manifest == "bad_entry":
        document = _load_stub(path, package).manifest()
        document["entry"] = {"module": "not_a_module_anywhere", "factory": "create_engine"}
        with open(os.path.join(path, "manifest.json"), "w", encoding="utf-8") as handle:
            json.dump(document, handle, indent=1)
    return path


def _load_stub(path: str, package: str):
    """The stub's own object, built without going through its factory.

    `make_engine` needs the manifest even for the stubs whose factory refuses to
    start, so it builds the class directly and leaves the factory alone.
    """

    if path not in sys.path:
        sys.path.insert(0, path)
    module = __import__(package)
    return module.StubEngine(state_location=os.path.join(path, ".discover"))


def write_manifest(path: str, **changes) -> None:
    """Change a stub's manifest.json after it was built (a stale or wrong file)."""

    file_path = os.path.join(path, "manifest.json")
    with open(file_path, "r", encoding="utf-8") as handle:
        document = json.load(handle)
    document.update(changes)
    with open(file_path, "w", encoding="utf-8") as handle:
        json.dump(document, handle, indent=1)


@pytest.fixture
def stub_dir(tmp_path) -> str:
    directory = tmp_path / "engines"
    directory.mkdir()
    return str(directory)


@pytest.fixture
def state_root(tmp_path) -> str:
    return str(tmp_path / "state")


@pytest.fixture
def link(stub_dir, state_root, brand) -> EngineLink:
    instance = EngineLink(engine_dirs=[], state_root=state_root, brand=brand)
    return instance


# ---------------------------------------------------------------------------
# the three real engines
# ---------------------------------------------------------------------------

def engine_directories() -> list[str]:
    configured = os.environ.get("ENGINE_LINK_ENGINES", "")
    if configured:
        return [part for part in configured.split(os.pathsep) if part]
    default = os.path.join(ROOT, "engines")
    if os.path.isdir(default):
        return [os.path.join(default, name) for name in sorted(os.listdir(default))
                if os.path.isdir(os.path.join(default, name))]
    return []


@pytest.fixture(scope="session")
def real_dirs() -> list[str]:
    directories = engine_directories()
    if not directories:
        pytest.skip("no real engine packages: set ENGINE_LINK_ENGINES or add engines/")
    return directories


@pytest.fixture(scope="session")
def real_link(real_dirs, brand, tmp_path_factory) -> EngineLink:
    state = str(tmp_path_factory.mktemp("real-state"))
    instance = EngineLink(engine_dirs=real_dirs, state_root=state, brand=brand)
    instance.discover()
    if not instance.handles and instance.failures and all(
            failure.code == "contract_version_unsupported" for failure in instance.failures):
        # The packages on this machine are not the packages the layer reads. A
        # skip with the reason, not a pass: the refusal is the correct behaviour
        # and this is the evidence of it.
        pytest.skip("the engine packages here declare "
                    + ", ".join(sorted({str(f.fields.get("version"))
                                        for f in instance.failures}))
                    + f" and this layer reads {', '.join(instance.supported_contract_versions)}")
    return instance
