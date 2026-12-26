"""Loading: one loader, three engines, and every way a package can be wrong."""

from __future__ import annotations

import json
import os

import pytest

from conftest import make_engine, write_manifest, inp
from engine_link import EngineLink, errors
from engine_link.errors import EngineLinkError
from engine_link.loader import load


def test_a_package_with_a_manifest_file_loads(state_root, stub_dir):
    directory = make_engine(stub_dir, "a")
    handle = load(directory, state_root)
    assert handle.engine_id == "stub-a"
    assert handle.info.version == "1.0.0"
    assert handle.info.manifest_source == "file"
    assert handle.state_dir == os.path.join(state_root, "stub-a")
    assert os.path.isdir(handle.state_dir)


def test_a_package_with_no_manifest_is_discovered_and_says_so(state_root, stub_dir):
    directory = make_engine(stub_dir, "b", manifest="none")
    handle = load(directory, state_root)
    assert handle.engine_id == "stub-b"
    assert handle.info.manifest_source == "engine"
    assert any("no manifest.json" in note for note in handle.notes)


def test_a_missing_directory_is_a_named_failure(state_root, stub_dir, brand):
    link = EngineLink([os.path.join(stub_dir, "nowhere")], state_root, brand)
    assert link.discover() == {}
    assert [f.code for f in link.failures] == [errors.MISSING_DIRECTORY]


def test_a_manifest_that_names_a_module_that_does_not_exist(state_root, stub_dir):
    directory = make_engine(stub_dir, "c", manifest="bad_entry")
    with pytest.raises(EngineLinkError) as caught:
        load(directory, state_root)
    assert caught.value.code == errors.ENTRY_UNIMPORTABLE


def test_a_kind_that_is_not_a_non_empty_string_is_refused(state_root, stub_dir):
    """kind is a free string for a person, not an enum, and not a number either."""

    for position, value in enumerate(("", "   ", 5, ["formats"])):
        directory = make_engine(stub_dir, f"badkind{position}",
                                manifest_extra={"kind": value})
        with pytest.raises(EngineLinkError) as caught:
            load(directory, state_root)
        assert caught.value.code == errors.MANIFEST_INVALID, value
        assert "kind" in caught.value.detail


def test_a_manifest_with_no_kind_loads_and_says_so(state_root, stub_dir):
    """An absent kind is a note, not the invented word "unknown"."""

    directory = make_engine(stub_dir, "nokind", manifest_extra={"kind": None})
    handle = load(directory, state_root)
    assert handle.info.kind == ""
    assert any("declares no kind" in note for note in handle.info.notes), handle.info.notes


def test_a_file_that_differs_only_in_its_format_snapshot_is_not_a_disagreement(
        state_root, stub_dir):
    """The format lists are a snapshot of the toolchain the file was built on."""

    directory = make_engine(stub_dir, "snapshot")
    write_manifest(directory, accepts=[{"kind": "text", "formats": ["txt", "md"]}])
    handle = load(directory, state_root)

    assert handle.info.manifest_source == "engine", "the runtime answer is the one used"
    assert handle.info.manifest_disagreements == []
    assert handle.info.manifest_snapshot_differences == ["accepts"]
    assert not any("disagree" in note for note in handle.notes), handle.notes
    assert handle.info.accepts_kind("text").formats == ["txt"]


def test_a_file_that_differs_on_a_contract_field_is_named(state_root, stub_dir):
    """A version that moved is not a snapshot; it is two documents disagreeing."""

    directory = make_engine(stub_dir, "stale-version")
    write_manifest(directory, version="9.9.9")
    handle = load(directory, state_root)

    assert handle.info.manifest_source == "engine"
    assert handle.info.manifest_disagreements == ["version"]
    noted = [note for note in handle.notes if "disagree" in note]
    assert noted and "version" in noted[0], handle.notes


def test_a_manifest_file_that_disagrees_with_the_engine_uses_the_engines_own(state_root,
                                                                            stub_dir):
    directory = make_engine(stub_dir, "d")
    write_manifest(directory, version="9.9.9")
    handle = load(directory, state_root)
    assert handle.info.version == "1.0.0"
    assert any("disagree" in note for note in handle.notes)


def test_a_contract_version_the_layer_does_not_speak_is_loaded_and_named(state_root,
                                                                        stub_dir):
    """A newer package loads and is named, and nothing is claimed about it."""

    directory = make_engine(stub_dir, "e",
                            manifest_extra={"contract_version": "2.0"},
                            capability_extra={"contract_version": "2.0"})
    handle = load(directory, state_root)
    assert handle.contract_version == "2.0"
    assert handle.contract_unknown is True
    assert any("2.0" in note for note in handle.notes)


def test_an_engine_that_refuses_to_start_is_a_named_failure(state_root, stub_dir):
    directory = make_engine(stub_dir, "f", factory_raises=True)
    with pytest.raises(EngineLinkError) as caught:
        load(directory, state_root)
    assert caught.value.code == errors.FACTORY_FAILED
    assert "refuses to start" in caught.value.detail


def test_two_packages_with_one_id_are_reported_not_merged(state_root, stub_dir, brand):
    first = make_engine(stub_dir, "g", id="same-id")
    second = make_engine(stub_dir, "h", id="same-id")
    link = EngineLink([first, second], state_root, brand)
    loaded = link.discover()
    assert list(loaded) == ["same-id"]
    assert any(f.code == errors.MANIFEST_INVALID for f in link.failures)


def test_a_capability_answer_that_contradicts_the_manifest_stops_the_engine(
        state_root, stub_dir, brand):
    directory = make_engine(stub_dir, "i", capability_version="7.7.7")
    link = EngineLink([directory], state_root, brand)
    link.discover()
    assert [f.code for f in link.failures] == [errors.CAPABILITY_MISMATCH]
    with pytest.raises(EngineLinkError) as caught:
        link.route(_request())
    assert "7.7.7" in caught.value.sentence


def test_a_capability_answer_that_names_another_engine_is_caught(state_root, stub_dir,
                                                                 brand):
    directory = make_engine(stub_dir, "j", capability_id="someone-else")
    link = EngineLink([directory], state_root, brand)
    link.discover()
    assert [f.code for f in link.failures] == [errors.CAPABILITY_MISMATCH]


def test_state_may_not_live_inside_the_engine_package(stub_dir, brand, tmp_path):
    directory = make_engine(stub_dir, "k")
    with pytest.raises(EngineLinkError) as caught:
        EngineLink([directory], os.path.join(directory, "state"), brand)
    assert caught.value.code == errors.STATE_INSIDE_ENGINE
    # The error's own fields, not a substring of its rendered message: a message is
    # prose that may be reworded, and a test that reads it is testing the wording.
    assert caught.value.fields.get("path") == os.path.join(directory, "state")
    assert caught.value.fields.get("engine") == os.path.realpath(directory)
    assert not os.path.exists(os.path.join(directory, "state"))


def test_a_live_capability_failure_falls_back_to_the_stored_answer(state_root, stub_dir):
    directory = make_engine(stub_dir, "l", mode="live_raises")
    handle = load(directory, state_root)
    capability = handle.capability(live=True)
    assert capability.live is False
    assert any("live query failed" in note for note in capability.notes)


def test_a_named_live_refusal_is_not_a_failure(state_root, stub_dir, brand):
    """Contract 1.4 lets an engine refuse a live refresh by name, and that is not a fault.

    OCR's live probe is entirely local, so on a machine with no network it cannot tell a
    live answer from a snapshot and refuses with `live_probe_local_only`. The layer hands
    back the snapshot and says it was refused. Calling that a failure would send someone to
    debug a healthy engine on the one machine nobody tests on, and the app would learn to
    distrust a refusal that is correct.
    """

    directory = make_engine(stub_dir, "m", mode="live_refuses")
    handle = load(directory, state_root)
    capability = handle.capability(live=True)
    assert capability.live is False
    assert capability.live_refusal == "live_probe_local_only"
    assert any("refused the live refresh (live_probe_local_only)" in note
               for note in capability.notes), capability.notes
    assert not any("live query failed" in note for note in capability.notes)
    # What may be stale is the engine's own declaration, named in the same note, so a
    # reader offline knows which part of the snapshot to distrust rather than all of it.
    if handle.info.live_volatile:
        note = next(note for note in capability.notes if "refused the live refresh" in note)
        assert "Distrust only" in note, note
        assert "everything else in this snapshot is current" in note, note

    # A plain failure keeps its own wording and is not dressed up as a refusal.
    failing = load(make_engine(stub_dir, "n", mode="live_raises"), state_root)
    failed = failing.capability(live=True)
    assert failed.live is False
    assert failed.live_refusal is None
    assert any("live query failed" in note for note in failed.notes), failed.notes

    # And the app never has to catch it: the public call returns the snapshot.
    link = EngineLink([directory], os.path.join(state_root, "link-state"), brand)
    link.discover()
    assert link.capability(handle.info.engine_id).live is False


def _request():
    from engine_link import Request

    return Request(operation="echo", inputs={"text": inp("x.txt")})


def test_every_load_failure_has_one_sentence_with_the_product_in_it(stub_dir, state_root,
                                                                   brand):
    first = make_engine(stub_dir, "g", id="same-id")
    second = make_engine(stub_dir, "h", id="same-id")
    link = EngineLink([first, second, os.path.join(stub_dir, "nowhere")], state_root,
                      brand)
    link.discover()
    sentences = link.failure_sentences()
    assert len(sentences) == 2
    for sentence in sentences:
        assert sentence.startswith(brand.product)
        assert "two packages" in sentence or "no engine package" in sentence


def test_a_package_that_ships_bytecode_outside_pycache_is_a_finding(state_root, stub_dir):
    """The identity measures a shipped `.pyc`; the loader makes it visible.

    Python writes bytecode only into `__pycache__`, so a `.pyc` anywhere else is a file
    somebody put there, it ships with the package, and it is part of what the package
    is. A build that skipped it by suffix would cover less than the package ships, and
    a loader that said nothing would leave the file to be found by whoever reads the
    archive. Both halves are checked here: the file is named, and bytecode the import
    wrote is not.
    """

    import pathlib

    from engine_link.loader import compiled_files

    directory = make_engine(stub_dir, "c")
    tools = pathlib.Path(directory, "tools")
    tools.mkdir()
    (tools / "thing.pyc").write_text("bytecode somebody shipped")
    handle = load(directory, state_root)
    assert handle.info.shipped_bytecode == ("tools/thing.pyc",)
    assert any("ships 1 compiled file" in note for note in handle.notes), handle.notes

    cache = pathlib.Path(directory, "__pycache__")
    cache.mkdir()
    (cache / "thing.cpython-310.pyc").write_text("bytecode the import wrote")
    assert compiled_files(directory) == ("tools/thing.pyc",)

    (tools / "thing.pyc").unlink()
    assert compiled_files(directory) == ()
