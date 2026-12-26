"""The surface a checker binds to, and the account of what the layer could see.

Two rounds of this package failed at the interface and one at the diagnosis, for
the same reason: a name, a form and an attribute each had two answers and nobody
wrote down which one was the contract. These tests hold the answers.
"""

from __future__ import annotations

import importlib

from conftest import make_engine
from engine_link import EngineLink, contract, errors


# ---------------------------------------------------------------------------
# the two numbers, on the module
# ---------------------------------------------------------------------------

def test_the_contract_numbers_are_module_attributes():
    """The interface is the module, so a checker reads them without building one."""

    layer = importlib.import_module("engine_link.link")
    assert layer.supported_contract_versions == contract.SUPPORTED_CONTRACT_VERSIONS
    assert layer.implemented_contract_version == contract.IMPLEMENTED_CONTRACT_VERSION
    assert isinstance(layer.supported_contract_versions, tuple)
    assert isinstance(layer.implemented_contract_version, str)


def test_the_module_answers_the_two_questions_a_gate_asks():
    layer = importlib.import_module("engine_link.link")
    assert layer.implemented_contract_version in layer.supported_contract_versions
    assert layer.supported_contract_versions[0] == layer.implemented_contract_version


def test_the_instance_properties_are_the_same_numbers(state_root, brand):
    """The instance is a convenience, not a second source of the numbers."""

    link = EngineLink([], state_root, brand)
    assert link.supported_contract_versions == contract.SUPPORTED_CONTRACT_VERSIONS
    assert link.implemented_contract_version == contract.IMPLEMENTED_CONTRACT_VERSION
    assert link.supported_contract_versions is contract.SUPPORTED_CONTRACT_VERSIONS


# ---------------------------------------------------------------------------
# what the layer could see, and what it could not
# ---------------------------------------------------------------------------

def test_a_package_that_cannot_load_is_a_named_failure_not_an_absence(
        stub_dir, state_root, brand):
    """One broken package does not shorten the list without saying why."""

    first = make_engine(stub_dir, "a", id="alpha")
    broken = make_engine(stub_dir, "b", id="beta", manifest="bad_entry")
    third = make_engine(stub_dir, "c", id="gamma")
    link = EngineLink([first, broken, third], state_root, brand)
    assert set(link.discover()) == {"alpha", "gamma"}

    assert [row.fields.get("directory") for row in link.failures] == [broken]
    assert link.failures[0].code == errors.ENTRY_UNIMPORTABLE
    assert link.failures[0].source == "engine", "an import error is the engine's text"

    account = link.discovery_account()
    assert (account["configured"], account["loaded"], account["failed"]) == (3, 2, 1)
    assert account["accounted"] is True
    row = [one for one in account["packages"] if one["directory"] == broken][0]
    assert row["loaded"] is False and row["engine"] is None
    assert row["failures"] and row["failures"][0]["detail"]


def test_no_engines_and_no_loaded_engines_are_different_answers(stub_dir, state_root,
                                                               brand):
    """An empty handle list is not an answer; the account is."""

    empty = EngineLink([], state_root, brand)
    assert empty.discover() == {}
    quiet = empty.discovery_account()
    assert (quiet["configured"], quiet["loaded"], quiet["failed"]) == (0, 0, 0)

    broken = make_engine(stub_dir, "a", manifest="bad_entry")
    link = EngineLink([broken], state_root, brand)
    assert link.discover() == {}
    loud = link.discovery_account()
    assert (loud["configured"], loud["loaded"], loud["failed"]) == (1, 0, 1)
    assert loud["accounted"] is True
    assert link.failure_sentences(), "a refused package is said in words"


def test_a_package_the_layer_lost_is_detectable(monkeypatch, stub_dir, state_root, brand):
    """The account is a check on the layer, not only a report about the engines."""

    first = make_engine(stub_dir, "a", id="alpha")
    second = make_engine(stub_dir, "b", id="beta")
    link = EngineLink([first, second], state_root, brand)

    def lost():
        link.handles = []
        link.failures = []
        return {}

    monkeypatch.setattr(link, "discover", lost)
    link.discover()
    account = link.discovery_account()
    assert account["configured"] == 2
    assert account["loaded"] == 0
    assert account["accounted"] is False, "a package in neither column is the defect"
