"""No product name inside the engine: it identifies itself by its engine id.

The product is being renamed, so anything that survives the rename and carries
the old name is a defect. The engine id is `tts`, the package is `tts_engine`,
and the product name is injected by the app, never embedded here.
"""
import os

from tts_engine import contract

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BANNED = ("subflow", "sub_flow", "sub-flow", "sub flow")
SKIP_DIRS = {"out", "__pycache__", ".git", ".pytest_cache", "node_modules"}
# the guard has to name what it forbids, so it is not scanned for it
SKIP_FILES = {os.path.abspath(__file__)}
TEXT_EXT = {".py", ".md", ".json", ".txt", ".srt", ".vtt", ".cfg", ".toml", ".yml", ".yaml"}


def _files():
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in names:
            if os.path.splitext(name)[1].lower() in TEXT_EXT \
                    and os.path.abspath(os.path.join(base, name)) not in SKIP_FILES:
                yield os.path.join(base, name)


def test_no_file_carries_the_product_name():
    offenders = []
    for path in _files():
        with open(path, "r", encoding="utf-8", errors="ignore") as fh:
            text = fh.read().lower()
        for token in BANNED:
            if token in text:
                offenders.append((os.path.relpath(path, ROOT), token))
    assert not offenders, offenders


def test_no_file_or_directory_name_carries_the_product_name():
    offenders = []
    for base, dirs, names in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in list(dirs) + names:
            if any(token in name.lower() for token in BANNED):
                offenders.append(os.path.relpath(os.path.join(base, name), ROOT))
    assert not offenders, offenders


def test_the_engine_identifies_itself_by_its_id_only():
    manifest = contract.Engine(state_path="/tmp/never-written.json").manifest()
    assert manifest["id"] == "tts"
    assert manifest["kind"] == "tts"
    assert manifest["entry"]["module"].startswith("tts_engine.")
    assert manifest["contract_version"] == "1.3"
    assert contract.ID == "tts"


def test_state_is_keyed_by_the_engine_id(tmp_path):
    from tts_engine.state import StateStore
    import json
    path = str(tmp_path / "state.json")
    StateStore(path, contract.ID).update({"defaults": {}})
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    assert list(data["engines"]) == ["tts"]
