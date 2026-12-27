"""Fixtures: stub engines for the misbehaviours, and the three real ones.

The real engines are found through `ENGINE_LINK_ENGINES` (a path-separated list
of engine directories) or an `engines/` directory beside the project holding
`ocr`, `tts` and `formats`. Tests that need them are skipped, not failed, when
they are not there: the layer's own behaviour is proven with the stubs.
"""

from __future__ import annotations

import importlib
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
                package: str | None = None, engine_name: str | None = None,
                **spec) -> str:
    """Build one stub engine package and return its directory.

    `manifest` is `file` (a manifest.json beside the package), `none` (no file:
    the loader has to find the way in) or `bad_entry` (a manifest naming a module
    that does not exist).
    """

    # A unique package name per engine: two stubs in one test process would
    # otherwise share an import and read each other's spec.json.
    # `name` is this package's directory; `engine_name` is the manifest's `name`,
    # which contract 1.4 makes the app's label key. Two parameters because a test
    # that wants two engines sharing a name needs two directories and one name.
    if engine_name is not None:
        spec["name"] = engine_name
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
    # A stub package is written into a directory sys.path has already scanned, and the
    # finder caches that listing, so the same test passes ten times and then fails once
    # with ModuleNotFoundError naming the stub. Measured on its own, because neither suite
    # could make it repeat at will (0 in 20 here both ways, an erratic 2 in 8, 2 in 20 and
    # 1 in 10 on the review's machine): four packages created and
    # imported in one process, ten times over, gave 28 failures without this line and none
    # with it. The comparison that stays stale is the checker's, not either disk's - on
    # Python 3.10.12 FileFinder caches the directory mtime as a float in seconds.
    # ENGINE-NOTES.md has the full account, including the same boundary at loader.py:430
    # and :454 and why the remedy there is one helper rather than one line.
    importlib.invalidate_caches()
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
        # The packages here are not packages this layer reads. That is a FAILURE when
        # engines were configured on purpose: a suite that skips its own subject reads
        # as green on every summary anyone will look at, and "not red is not ran" is
        # the defect this suite keeps finding in other people's instruments. The skip
        # stays for the case where nothing was configured at all, which is the only
        # case where there is no subject to test.
        message = ("the engine packages here declare "
                   + ", ".join(sorted({str(f.fields.get("version"))
                                       for f in instance.failures}))
                   + f" and this layer reads {', '.join(instance.supported_contract_versions)}")
        if engine_directories():
            pytest.fail(message + " - the packages were configured, so this is a "
                                  "version gap in the layer, not a reason to skip")
        pytest.skip(message)
    return instance


# The manifest field that names the files a package ships. The contract names it
# `shipped_paths`: a reader of the manifest should know what it holds without the
# contract open. It is required, because an absent declaration makes `build` a
# number the producer asserts and nobody can check.
SHIPPED_PATHS_FIELD = "shipped_paths"


def declared_shipped_paths(document: dict) -> list[str] | None:
    """The paths a package declares it ships, or None when it declares nothing."""

    raw = (document or {}).get(SHIPPED_PATHS_FIELD)
    if not isinstance(raw, list):
        return None
    return [str(entry) for entry in raw if isinstance(entry, str)]


def shipped_set_defects(directory: str, declared: list[str]) -> list[str]:
    """Everything wrong with a declaration, as sentences.

    The shape rules first (sorted, unique, POSIX, no leading `./`, no trailing `/`),
    then the two checks that are the point of the field: a declared path that does
    not exist, and a file in the package that no declared path covers. A directory
    entry covers the whole subtree under it.
    """

    defects: list[str] = []
    if declared != sorted(declared):
        defects.append("the declaration is not sorted ascending")
    if len(set(declared)) != len(declared):
        defects.append("the declaration repeats a path")
    for entry in declared:
        if entry.startswith("./") or entry.endswith("/") or "\\" in entry:
            defects.append(f"{entry!r} is not a POSIX path relative to the package root")
        if not os.path.exists(os.path.join(directory, *entry.split("/"))):
            defects.append(f"{entry!r} is declared and does not exist")

    covered: set[str] = set()
    for base, directories, files in os.walk(directory):
        # A symlinked directory is not followed by os.walk, so its contents would be
        # silently outside the check. A package whose contents depend on where it was
        # built is a finding, and the finding names the target.
        for name in sorted(directories):
            full = os.path.join(base, name)
            if os.path.islink(full):
                defects.append(
                    f"{os.path.relpath(full, directory)!r} is a symlinked directory "
                    f"pointing at {os.readlink(full)!r}, so what it holds depends on "
                    f"where the package was built")
        directories[:] = sorted(name for name in directories
                                if name not in BUILD_EXCLUDED_PARTS)
        for name in files:
            full = os.path.join(base, name)
            relative = os.path.relpath(full, directory).replace(os.sep, "/")
            if _is_covered(relative):
                covered.add(relative)
    for entry in declared:
        full = os.path.join(directory, *entry.split("/"))
        if os.path.isdir(full):
            for base, _directories, files in os.walk(full):
                for name in files:
                    relative = os.path.relpath(
                        os.path.join(base, name), directory).replace(os.sep, "/")
                    if _is_covered(relative):
                        covered.discard(relative)
        else:
            covered.discard(entry)
    for uncovered in sorted(covered):
        defects.append(f"{uncovered!r} is in the package and no declared path covers it")
    return defects


# What the build never covers. The exclusion is about a *directory component*, not
# about a suffix: a `.pyc` outside `__pycache__` is a file the package ships and the
# build covers, so excluding it by extension would record a build that covers less
# than what ships - the same defect as OCR's first build id, one file at a time.
BUILD_EXCLUDED_PARTS = {"__pycache__", ".git"}
# The manifest is excluded at the root only: it is the document that declares the
# set and the build is written into it. A manifest in a subdirectory is a file like
# any other and is covered.
BUILD_EXCLUDED_ROOT_FILES = {"manifest.json"}


def _is_covered(relative: str) -> bool:
    """Whether the build covers this path, given where it sits in the package."""

    parts = relative.split("/")
    if any(part in BUILD_EXCLUDED_PARTS for part in parts[:-1]):
        return False
    if relative in BUILD_EXCLUDED_ROOT_FILES:
        return False
    return True


def _shipped_files(directory: str, declared: list[str]) -> list[str]:
    """Every file the declaration covers, as POSIX paths, sorted.

    A directory entry covers the subtree under it, minus the directories the build
    never covers. Without that, the identity is only stable if nobody ever imports
    the package, which for a Python package is impossible: the first `import` writes
    `__pycache__` inside a declared directory and the value moves. Found on OCR,
    whose declaration names `ocr_engine` as a directory; TTS declares files only and
    could not have shown it.
    """

    files: list[str] = []
    for entry in declared:
        full = os.path.join(directory, *entry.split("/"))
        if os.path.isdir(full):
            for base, directories, names in os.walk(full):
                directories[:] = sorted(name for name in directories
                                        if name not in BUILD_EXCLUDED_PARTS)
                for name in names:
                    relative = os.path.relpath(os.path.join(base, name),
                                               directory).replace(os.sep, "/")
                    if _is_covered(relative):
                        files.append(relative)
        else:
            files.append(entry)
    return sorted(set(files))


def build_from_a_shipped_set(directory: str, declared: list[str]) -> str:
    """Contract 1.4's build identity over exactly the paths the package declares.

    The set is the package's declaration, not a walk: a walk over an installed
    directory picks up whatever else is there, and then the value the packer
    computed and the value a checker computes can never be guaranteed to agree -
    which is how the layer's recompute and OCR's build id disagreed.
    One line per file, sorted by POSIX path, `<sha256>  <path>`, each line ending in
    a newline. A test vector pins the bytes, the sort and the newlines, because the
    other implementation sorted the rendered lines - which sorts by digest - and
    joined without a trailing newline.
    """

    defects = shipped_set_defects(directory, declared)
    assert not defects, defects
    return _declared_digest(directory, declared)


def _declared_digest(directory: str, declared: list[str]) -> str:
    """The same digest without the defect assertion, for a deliberately dirty tree.

    A test that plants a file has to be able to ask what the declaration says about
    the tree it planted into; refusing to compute because the tree is dirty would
    make the instrument unusable exactly where it is needed.
    """

    import hashlib

    lines = []
    for relative in _shipped_files(directory, declared):
        with open(os.path.join(directory, *relative.split("/")), "rb") as handle:
            lines.append((relative, hashlib.sha256(handle.read()).hexdigest()))
    digest = hashlib.sha256()
    for relative, file_digest in sorted(lines):
        digest.update(f"{file_digest}  {relative}\n".encode("utf-8"))
    return digest.hexdigest()[:12]


@pytest.fixture
def declared_digest():
    """What the declaration says the build is, on a tree a test has dirtied."""

    return _declared_digest
