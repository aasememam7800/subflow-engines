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


def _info_for(engine_id: str):
    """The least an engine info has to say for a capability document to be read."""

    from engine_link.model import EngineInfo

    return EngineInfo(engine_id=engine_id, version="1.0.0", name=engine_id,
                      kind="formats", contract_version="1.4", operations=[],
                      accepts=[], produces=[], languages=None, providers=None,
                      resources={}, licence={}, limits={}, cancellation=None,
                      streaming=None, translates=None, entry={}, directory="/tmp",
                      manifest_source="file")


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


def _declared_row_with_its_unit_beside_it(**changes) -> dict:
    """A row of the shape an engine publishes when it has no number for the pair.

    Built here rather than taken from an engine, because the machine that reads it is
    the one whose table was measured elsewhere: a test that needs a runner whose FFmpeg
    differs from the measuring machine's is not a test. The shape is the one the formats
    engine has to publish - `cost: null` with `"unit": "s"` beside it at row level,
    because gate 1.4.10 refuses an envelope carrying a null value and reads a `cost` that
    is a dict as "this row carries a cost".
    """

    row = {
        "operation": "convert",
        "format": "mp3",
        "intent": "audio conversion",
        "codecs": {"video": None, "audio": "libmp3lame", "subtitle": None},
        "cost": None,
        "unit": "s",
        "tolerance": None,
        "samples": None,
        "expired": False,
        "usable": False,
        "cost_state": "not_measured_here",
        "note": "not measured on this machine",
    }
    row.update(changes)
    return row


def test_a_row_that_publishes_its_unit_beside_a_null_cost_keeps_the_unit():
    """The unit is a fact about the pair whether or not there is a number beside it.

    The layer read the unit out of the `cost` envelope alone, so a row publishing a state
    instead of a number arrived with an empty unit - and a row that claims a measurement
    without a unit is a failure the real-engine suite reports on every run. The unit here
    is the row's, and reading it must not make the row routable: a null value is still
    unknown, with `reason: "none"` and no rate.
    """

    cost = normalize_cost(_declared_row_with_its_unit_beside_it(), needed=3)
    assert cost.unit.raw == "s"
    assert cost.unit.value_ms is None
    assert cost.state == "unknown" and cost.reason == "none"
    assert not cost.usable


def test_a_row_level_unit_reaches_a_capability_the_way_the_real_engine_suite_reads_it():
    """The same row, through the document rather than the function alone.

    The real-engine suite asserts over `capability.costs`, so the proof that matters is
    that the unit survives the whole read: a hand-built capability document in the
    formats engine's shape, one declared row and one measured row, and every row carries
    the unit it states.
    """

    document = {
        "engine": "formats-engine",
        "version": "1.0.0",
        "contract_version": "1.4",
        "operations": [{"id": "convert", "available": True}],
        "costs": [
            _declared_row_with_its_unit_beside_it(),
            _declared_row_with_its_unit_beside_it(
                format="wav", cost={"value": 0.25, "unit": "s", "basis": "measured",
                                    "expires_at": FUTURE, "range": {"low": 0.2,
                                                                    "high": 0.3}},
                samples={"value": 3, "unit": "ok runs", "basis": "measured"},
                usable=True, cost_state="current", unit="s"),
        ],
        "costs_not_measured": [],
        "min_samples": {"value": 3, "unit": "ok runs", "basis": "policy"},
    }
    capability = normalize_capability(document, _info_for("formats-engine"))
    assert all(cost.unit.raw for cost in capability.costs), \
        [(cost.format, cost.unit.raw) for cost in capability.costs]
    assert [cost.unit.raw for cost in capability.costs] == ["s", "s"]
    assert capability.costs[1].unit.value_ms == 250.0


def test_a_unit_inside_the_envelope_is_read_before_one_beside_it():
    """The regression guard for every engine that already works.

    An engine that publishes the envelope states the unit there, and that is the unit the
    row means: a row-level `s` beside it must not override `ms per audio second`, and the
    measured row's parse is exactly what it was before the fallback existed.
    """

    inside = cost_row()
    inside["unit"] = "s"
    cost = normalize_cost(inside, needed=3)
    assert cost.unit.raw == "ms"
    assert cost.unit.value_ms == 12.0 and cost.unit.per == "job"

    audio = cost_row(cost={"value": 131.5, "unit": "ms per audio second",
                           "basis": "measured", "expires_at": FUTURE,
                           "range": {"low": 120.0, "high": 140.0}}, unit="s")
    parsed = normalize_cost(audio, needed=3)
    assert parsed.unit.raw == "ms per audio second"
    assert parsed.unit.per == "audio second" and parsed.unit.value_ms == 131.5

    # An envelope that states no unit at all is the one case the row is consulted for:
    # absent, null and empty are the same absence, and none of them is a unit.
    for absent in (None, ""):
        envelope = {"value": None, "unit": absent, "basis": None}
        row = _declared_row_with_its_unit_beside_it(cost=envelope)
        assert normalize_cost(row, needed=3).unit.raw == "s", absent


def test_a_row_that_states_one_unit_and_an_envelope_that_states_another_obeys_the_envelope():
    """The only input where the fallback could quietly disagree with the document.

    A row may state a unit in both places, and they need not agree: the envelope is the
    measurement's own statement about itself, the row-level unit is what the row says when
    it has no envelope to say it in. The envelope wins, and both units are asserted here
    with the number they would each produce, so a fallback that preferred the row cannot
    pass by accident: `ms per page` is 1353 ms for a page, and the row's `s` would make the
    same 1353 a twenty-two minute job.
    """

    row = cost_row(cost={"value": 1353, "unit": "ms per page", "basis": "measured",
                         "expires_at": FUTURE, "range": {"low": 1200, "high": 1400}},
                   unit="s")
    cost = normalize_cost(row, needed=3)
    assert row["unit"] == "s" and row["cost"]["unit"] == "ms per page"
    assert cost.unit.raw == "ms per page"
    assert cost.unit.per == "page" and cost.unit.value_ms == 1353.0
    assert cost.unit.value_ms != 1353.0 * 1000.0, "the row's unit must not be applied"
    assert cost.estimate_ms(Quantity(pages=1)) == 1353.0
    assert cost.state == "current"


def test_a_row_with_no_unit_anywhere_is_an_empty_unit_and_not_an_exception():
    """A missing field is not an error: the layer must not turn one into a raise.

    The layer reports what the engine said, and an engine that says nothing about the unit
    is a row with an empty unit - the same value it produced before the fallback existed,
    for a row that has no envelope at all as for one whose envelope is empty.
    """

    without_a_unit = _declared_row_with_its_unit_beside_it()
    del without_a_unit["unit"]
    without_a_cost_key = _declared_row_with_its_unit_beside_it()
    del without_a_cost_key["unit"], without_a_cost_key["cost"]

    for row in (
        _declared_row_with_its_unit_beside_it(unit=None),
        _declared_row_with_its_unit_beside_it(unit=""),
        without_a_unit,
        without_a_cost_key,
        dict(without_a_unit, cost={}),
        dict(without_a_unit, cost={"value": None}),
    ):
        cost = normalize_cost(row, needed=3)
        assert cost.unit.raw == "", row
        assert cost.unit.value_ms is None and cost.unit.per is None
        assert cost.state == "unknown" and cost.reason == "none"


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
