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


def test_a_manifest_file_that_disagrees_with_the_engine_uses_the_engines_own(state_root,
                                                                            stub_dir):
    directory = make_engine(stub_dir, "d")
    write_manifest(directory, version="9.9.9")
    handle = load(directory, state_root)
    assert handle.info.version == "1.0.0"
    assert any("disagree" in note for note in handle.notes)


def test_a_contract_version_the_layer_does_not_speak_is_refused(state_root, stub_dir):
    directory = make_engine(stub_dir, "e",
                            manifest_extra={"contract_version": "2.0"})
    with pytest.raises(EngineLinkError) as caught:
        load(directory, state_root)
    assert caught.value.code == errors.CONTRACT_VERSION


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
    assert not os.path.exists(os.path.join(directory, "state"))


def test_a_live_capability_failure_falls_back_to_the_stored_answer(state_root, stub_dir):
    directory = make_engine(stub_dir, "l", mode="live_raises")
    handle = load(directory, state_root)
    capability = handle.capability(live=True)
    assert capability.live is False
    assert any("live query failed" in note for note in capability.notes)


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
