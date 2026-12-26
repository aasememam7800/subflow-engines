"""Reading what an engine says it can do, in one shape, without trusting a number."""

from __future__ import annotations

import copy
import datetime as dt

import pytest

from conftest import DEFAULT_COST, make_engine, inp
from engine_link.contract import (normalize_capability, normalize_cost,
                                  normalize_not_applicable, normalize_unmeasured)
from engine_link.loader import load
from engine_link.model import Quantity, Unit, now_utc

FUTURE = (now_utc() + dt.timedelta(days=30)).isoformat()
PAST = (now_utc() - dt.timedelta(days=30)).isoformat()


def cost_row(**changes) -> dict:
    row = copy.deepcopy(DEFAULT_COST)
    row.update(changes)
    return row


def test_a_boolean_the_document_gets_wrong_is_a_finding_not_a_truthiness_question():
    """`bool("false")` is True: coercing a declared boolean inverts the meaning."""

    from engine_link import contract
    from engine_link.model import EngineInfo

    info = EngineInfo(engine_id="x", version="1", name="x", kind="formats",
                      contract_version="1.3", operations=[], accepts=[], produces=[],
                      languages=None, providers=None, resources={}, licence={},
                      limits={}, cancellation=None, streaming=None, translates=None,
                      entry={}, directory="/tmp", manifest_source="file")

    notes = []
    state = contract.declared_boolean("false", when_absent=True, when_unreadable=False,
                                     what="available", notes=notes)
    assert state is False, "a document that says no must not be read as yes"
    assert notes and "not a JSON boolean" in notes[0]

    notes = []
    assert contract.declared_boolean(None, when_absent=True, when_unreadable=False,
                                    what="available", notes=notes) is True
    assert notes and "was not declared" in notes[0], "a default is not an assertion"

    capability = contract.normalize_capability(
        {"operations": [{"id": "convert", "available": "false"}], "costs": []}, info)
    assert capability.operation("convert").available is False
    assert any("not a JSON boolean" in note for note in capability.notes)


def test_a_current_cost_is_current():
    cost = normalize_cost(cost_row(), needed=3)
    assert cost.state == "current"
    assert cost.usable
    assert cost.unit.value_ms == 12.0


def test_an_expired_envelope_is_unknown_even_when_the_engine_calls_it_current():
    row = cost_row()
    row["cost"]["expires_at"] = PAST
    row["expired"] = False
    row["usable"] = True
    row["cost_state"] = "current"
    cost = normalize_cost(row, needed=3)
    assert cost.state == "unknown"
    assert cost.reason == "expired"
    assert cost.estimate_ms(Quantity()) is None


def test_a_cost_with_too_few_runs_is_unknown():
    row = cost_row(samples={"value": 1, "unit": "ok runs", "basis": "measured"})
    cost = normalize_cost(row, needed=3)
    assert cost.state == "unknown"
    assert cost.reason == "undersampled"


def test_a_withheld_value_is_unknown_not_zero():
    row = cost_row()
    row["cost"]["value"] = None
    cost = normalize_cost(row, needed=3)
    assert cost.state == "unknown"
    assert cost.reason == "none"
    assert cost.unit.value_ms is None


def test_the_engine_marking_a_cost_unknown_wins_over_a_healthy_envelope():
    row = cost_row()
    row["cost"]["expires_at"] = FUTURE
    row["cost_state"] = "unknown"
    row["usable"] = False
    cost = normalize_cost(row, needed=3)
    assert cost.state == "unknown"
    assert cost.reason == "engine"


@pytest.mark.parametrize("unit,value,expected_ms,per,amount", [
    ("s", 0.25, 250.0, "job", 1.0),
    ("ms", 40, 40.0, "job", 1.0),
    ("ms per audio second", 131.5, 131.5, "audio second", 1.0),
    ("ms_per_image", 370.5, 370.5, "image", 1.0),
    ("ms per 10 s clip", 9831.8, 9831.8, "media second", 10.0),
    ("ms per page", 1353, 1353.0, "page", 1.0),
    ("KB per audio second", 19.7, None, None, 1.0),
])
def test_units_are_read_as_they_are_written(unit, value, expected_ms, per, amount):
    parsed = Unit.parse(unit, value)
    assert parsed.value_ms == expected_ms
    assert parsed.per == per
    assert parsed.per_amount == amount


def test_an_estimate_needs_both_a_rate_and_a_quantity():
    cost = normalize_cost(cost_row(cost={"value": 9831.8, "unit": "ms per 10 s clip",
                                         "basis": "measured", "expires_at": FUTURE,
                                         "range": {"low": 9600, "high": 9900}}), needed=3)
    assert cost.estimate_ms(Quantity()) is None
    assert cost.estimate_ms(Quantity(media_seconds=4.0)) == pytest.approx(3932.72)
    assert "10 s" in cost.estimate_basis(Quantity(media_seconds=4.0))


def test_not_applicable_is_one_shape_whichever_way_it_arrives():
    as_mapping = normalize_not_applicable({"pages": "not pages", "images": "not images"})
    as_list = normalize_not_applicable([{"field": "pages", "reason": "not pages"},
                                        {"field": "images", "reason": "not images"}])
    assert as_mapping == as_list


def test_costs_not_measured_is_one_shape_whichever_way_it_arrives():
    as_list = normalize_unmeasured([
        {"kind": "format", "operation": "dub", "format": "wav", "reason": "none yet"}])
    as_mapping = normalize_unmeasured({"pdf_page_render": "never timed on its own"})
    assert as_list[0].kind == "format" and as_list[0].member == "wav"
    assert as_mapping[0].kind == "named"
    assert as_mapping[0].member == "pdf_page_render"


def test_a_capability_answer_from_a_stub_comes_out_in_the_app_shape(state_root, stub_dir):
    directory = make_engine(stub_dir, "a", languages=[
        {"tag": "en", "name": "English", "proven": True},
        {"tag": "ko", "name": "Korean", "proven": False}],
        not_applicable={"pages": "this stub reads no pages"},
        state_files=[inp("one.json"), inp("two.json")],
        costs_not_measured={"render": "not timed on its own"})
    handle = load(directory, state_root)
    capability = handle.capability()
    assert capability.not_applicable == [("pages", "this stub reads no pages")]
    assert [row.tag for row in capability.languages] == ["en", "ko"]
    assert capability.unproven_languages() == ["ko"]
    assert capability.unmeasured[0].member == "render"
    assert capability.state.files == [inp("one.json"), inp("two.json")]
    assert capability.operation("echo").available is True


def test_named_and_automatic_detection_are_offered_with_their_own_costs(state_root,
                                                                        stub_dir, brand):
    from engine_link import choices as choices_module
    from engine_link.loader import load

    rows = [
        dict(cost_row(), operation="read", format="image", intent="language supplied"),
        dict(cost_row(), operation="read", format="image",
             intent="auto detect (nine models)"),
    ]
    rows[0]["cost"] = dict(rows[0]["cost"], value=10.0)
    rows[1]["cost"] = dict(rows[1]["cost"], value=90.0)
    directory = make_engine(stub_dir, "a", id="reader", operation="read",
                            accepts_kind="image", accepts_formats=["png"],
                            costs=rows,
                            languages=[{"tag": "en", "name": "English", "proven": True}])
    handle = load(directory, state_root)
    offered = {c.value: c for c in choices_module.choices(handle, "read", brand=brand)
               if c.dimension == "detection"}
    assert set(offered) == {"named", "auto"}
    assert "10" in offered["named"].cost_text
    assert "90" in offered["auto"].cost_text
    assert "automatically" in offered["auto"].label
