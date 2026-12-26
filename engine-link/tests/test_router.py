"""Routing: which engine, which options, and the reason kept for both."""

from __future__ import annotations

import copy
import datetime as dt
import os

import pytest

from conftest import DEFAULT_COST, make_engine, inp
from engine_link import Brand, EngineLink, Request
from engine_link.errors import EngineLinkError
from engine_link.model import now_utc
from engine_link.router import RouteRefused

FUTURE = (now_utc() + dt.timedelta(days=30)).isoformat()
PAST = (now_utc() - dt.timedelta(days=30)).isoformat()


def row(value=12.0, unit="ms", **changes) -> dict:
    row = copy.deepcopy(DEFAULT_COST)
    row["cost"]["value"] = value
    row["cost"]["unit"] = unit
    row["cost"]["expires_at"] = FUTURE
    row["cost"]["range"] = {"low": value, "high": value}
    row.update(changes)
    return row


def build(stub_dir, state_root, brand, *specs) -> EngineLink:
    directories = [make_engine(stub_dir, **spec) for spec in specs]
    link = EngineLink(directories, state_root, brand)
    link.discover()
    return link


def echo(path=inp("in.txt"), **options) -> Request:
    return Request(operation="echo", inputs={"text": path}, options=options)


# ---------------------------------------------------------------------------
# which engine
# ---------------------------------------------------------------------------

def test_one_engine_that_can_do_the_job_says_it_is_the_only_one(stub_dir, state_root,
                                                                brand):
    link = build(stub_dir, state_root, brand, dict(name="a", id="alpha"))
    plan = link.route(echo())
    assert plan.engine_id == "alpha"
    assert "only engine" in plan.reason
    assert [a.reason for a in plan.alternatives] == []


def test_an_engine_that_cannot_do_the_job_is_recorded_with_its_reason(stub_dir, state_root,
                                                                     brand):
    link = build(stub_dir, state_root, brand,
                 dict(name="a", id="alpha"),
                 dict(name="b", id="beta", operation="paint"))
    plan = link.route(echo())
    assert plan.engine_id == "alpha"
    rejected = [a for a in plan.alternatives if a.engine_id == "beta"]
    assert rejected and "does not declare echo" in rejected[0].reason


def test_two_engines_that_can_both_do_it_are_compared_on_measured_cost(stub_dir,
                                                                      state_root, brand):
    link = build(stub_dir, state_root, brand,
                 dict(name="slow", id="slow", costs=[row(30.0)]),
                 dict(name="fast", id="fast", costs=[row(9.0)]))
    plan = link.route(echo())
    assert plan.engine_id == "fast"
    assert "lowest current measured cost" in plan.reason
    other = [a for a in plan.alternatives if a.engine_id == "slow"][0]
    assert "costlier" in other.reason


def test_a_current_cost_beats_an_unknown_one_and_the_unknown_is_not_a_number(
        stub_dir, state_root, brand):
    expired = row(1.0)
    expired["cost"]["expires_at"] = PAST
    link = build(stub_dir, state_root, brand,
                 dict(name="cheap_unknown", id="unknown", costs=[expired]),
                 dict(name="known", id="known", costs=[row(50.0)]))
    plan = link.route(echo())
    assert plan.engine_id == "known"
    other = [a for a in plan.alternatives if a.engine_id == "unknown"][0]
    assert "no current measured cost" in other.reason
    assert "expired" in other.reason
    assert "1.0" not in other.reason


def test_when_no_engine_has_a_current_cost_the_choice_is_by_capability(stub_dir,
                                                                      state_root, brand):
    first = row(1.0)
    first["cost"]["expires_at"] = PAST
    second = row(2.0)
    second["cost"]["expires_at"] = PAST
    link = build(stub_dir, state_root, brand,
                 dict(name="a", id="alpha", costs=[first]),
                 dict(name="b", id="beta", costs=[second]))
    plan = link.route(echo())
    assert "no engine has a current measured cost" in plan.reason
    assert plan.cost.state == "unknown"
    assert plan.estimate_ms is None
    assert "cost unknown" in plan.cost_reason
    assert "1.0" not in plan.cost_reason and "2.0" not in plan.cost_reason


def test_the_request_may_name_the_engine(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand,
                 dict(name="a", id="alpha", costs=[row(50.0)]),
                 dict(name="b", id="beta", costs=[row(1.0)]))
    plan = link.route(Request("echo", {"text": inp("in.txt")}, engine="alpha"))
    assert plan.engine_id == "alpha"
    assert "names this engine" in plan.reason


def test_naming_an_engine_that_cannot_do_the_job_is_a_refusal(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(name="a", id="alpha"))
    with pytest.raises(RouteRefused):
        link.route(Request("echo", {"text": inp("in.txt")}, engine="beta"))


def test_no_engine_at_all_is_a_refusal_that_names_why(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(name="a", id="alpha"))
    with pytest.raises(RouteRefused) as caught:
        link.route(Request("paint", {"text": inp("in.txt")}))
    assert "cannot do this job" in caught.value.sentence
    assert caught.value.reasons


def test_an_input_format_the_engine_does_not_accept_is_refused(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(name="a", id="alpha"))
    with pytest.raises(RouteRefused) as caught:
        link.route(echo(path=inp("in.ogg")))
    assert "does not accept ogg" in caught.value.reasons[0].reason


def test_a_language_the_engine_does_not_cover_is_refused(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha", languages=[{"tag": "en", "name": "English", "proven": True}]))
    with pytest.raises(RouteRefused) as caught:
        link.route(echo(lang="ar"))
    assert "does not offer ar" in caught.value.reasons[0].reason


def test_a_language_the_engine_declares_is_accepted_even_when_unproven(stub_dir,
                                                                      state_root, brand):
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha",
        languages=[{"tag": "ko", "name": "Korean", "proven": False}]))
    plan = link.route(echo(lang="ko"))
    assert plan.engine_id == "alpha"


# ---------------------------------------------------------------------------
# which options
# ---------------------------------------------------------------------------

def test_the_output_format_is_the_cheapest_one_that_is_current(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha",
        produces=[{"kind": "text", "formats": ["txt", "md"]},
                  {"kind": "report", "formats": ["json"]}],
        costs=[row(20.0, format="txt"), row(5.0, format="md")]))
    plan = link.route(echo())
    assert plan.options["format"] == "md"
    decision = [d for d in plan.decisions if d.dimension == "format"][0]
    assert "lowest current measured cost" in decision.reason
    alternative = [a for a in plan.alternatives if a.value == "txt"][0]
    assert "20" in alternative.reason


def test_a_format_with_no_measurement_is_still_offered(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha",
        produces=[{"kind": "text", "formats": ["txt", "md"]},
                  {"kind": "report", "formats": ["json"]}],
        costs=[row(20.0, format="txt")]))
    plan = link.route(echo())
    assert plan.options["format"] == "txt"
    alternative = [a for a in plan.alternatives if a.value == "md"][0]
    assert "no successful run has measured it" in alternative.reason


def test_a_frame_region_defaults_to_the_engines_choice_and_the_cheaper_one_is_recorded(
        stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha", accepts_kind="video", accepts_formats=["mp4"],
        operation="read",
        frame_region={"default": "full", "values": [
            {"id": "full", "purpose": "the whole frame",
             "cost": {"value": 100.0, "unit": "ms per 10 s clip", "basis": "measured",
                      "expires_at": FUTURE}},
            {"id": "subtitle_band", "purpose": "the bottom quarter",
             "cost": {"value": 40.0, "unit": "ms per 10 s clip", "basis": "measured",
                      "expires_at": FUTURE}}]},
        costs=[row(100.0, unit="ms per 10 s clip", operation="read", format="video",
                   intent="full frame, one worker")]))
    plan = link.route(Request("read", {"video": inp("clip.mp4")}))
    assert plan.options["frame_region"] == "full"
    cheaper = [a for a in plan.alternatives if a.option == "frame_region"][0]
    assert cheaper.value == "subtitle_band"
    assert "missed" in cheaper.reason


def test_two_workers_are_chosen_when_a_two_worker_cost_is_current(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha", accepts_kind="video", accepts_formats=["mp4"],
        operation="read",
        frame_region={"default": "full", "values": [
            {"id": "full", "purpose": "the whole frame",
             "cost": {"value": 100.0, "unit": "ms per 10 s clip", "basis": "measured",
                      "expires_at": FUTURE}}]},
        costs=[row(100.0, unit="ms per 10 s clip", operation="read", format="video",
                   intent="full frame, one worker"),
               row(60.0, unit="ms per 10 s clip", operation="read", format="video",
                   intent="full frame, two workers")]))
    plan = link.route(Request("read", {"video": inp("clip.mp4")}))
    assert plan.options["workers"] == 2
    decision = [d for d in plan.decisions if d.dimension == "workers"][0]
    assert "two workers" in decision.reason


def test_one_worker_stays_when_no_two_worker_cost_is_current(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha", accepts_kind="video", accepts_formats=["mp4"],
        operation="read",
        frame_region={"default": "full", "values": [
            {"id": "full", "purpose": "the whole frame",
             "cost": {"value": 100.0, "unit": "ms per 10 s clip", "basis": "measured",
                      "expires_at": FUTURE}}]},
        costs=[row(100.0, unit="ms per 10 s clip", operation="read", format="video",
                   intent="full frame, one worker")]))
    plan = link.route(Request("read", {"video": inp("clip.mp4")}))
    assert plan.options["workers"] == 1


def test_a_provider_is_only_a_decision_when_there_is_a_choice(stub_dir, state_root, brand):
    one = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha",
        providers=[{"id": "local", "needs_key": False}]))
    plan = one.route(echo())
    assert "provider" not in plan.options

    two = build(os.path.join(stub_dir, "second"), state_root, brand, dict(
        name="b", id="beta",
        providers=[{"id": "local", "needs_key": False},
                   {"id": "cloud", "needs_key": True}]))
    plan = two.route(echo())
    assert plan.options["provider"] == "local"
    assert any(a.option == "provider" for a in plan.alternatives)


def test_a_provider_that_always_needs_a_key_is_never_chosen(stub_dir, state_root, brand):
    """The record said "none is chosen" and then set the first one anyway."""

    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha",
        providers=[{"id": "local", "needs_key": True},
                   {"id": "cloud", "needs_key": True}]))
    plan = link.route(echo())
    assert "provider" not in plan.options
    decisions = [d for d in plan.decisions if d.dimension == "provider"]
    assert len(decisions) == 1
    assert decisions[0].chosen == ""
    assert "needs your own key" in decisions[0].reason
    offered = [a for a in plan.alternatives if a.option == "provider"]
    assert {a.value for a in offered} == {"local", "cloud"}
    assert all("needs your own key" in a.reason for a in offered)


def test_every_decision_and_every_alternative_carries_a_reason(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand,
                 dict(name="a", id="alpha", costs=[row(9.0)]),
                 dict(name="b", id="beta", costs=[row(90.0)]))
    plan = link.route(echo())
    for decision in plan.decisions:
        assert decision.reason and decision.reason.strip()
    for alternative in plan.alternatives:
        assert alternative.reason and alternative.reason.strip()


def test_the_plan_carries_a_job_id_and_the_inputs_it_was_given(stub_dir, state_root, brand):
    link = build(stub_dir, state_root, brand, dict(name="a", id="alpha"))
    plan = link.route(echo())
    assert plan.job_id.startswith("job-")
    assert plan.inputs == {"text": inp("in.txt")}
    assert plan.engine_kind == "stub"


# ---------------------------------------------------------------------------
# a cost that is not measured on this machine
# ---------------------------------------------------------------------------

ENGINE_NOTE = ("the shipped table was measured with a different ffmpeg than this "
               "machine has")


def unmeasured_row(**changes) -> dict:
    """A row that keeps its identity and has no measurement - the shape formats ships
    on a machine whose toolchain is not the one the table was measured with."""

    row_ = copy.deepcopy(DEFAULT_COST)
    row_["cost"] = None
    row_["tolerance"] = None
    row_["samples"] = None
    row_["expired"] = False
    row_["usable"] = False
    row_["cost_state"] = "unknown"
    row_["note"] = ENGINE_NOTE
    row_.update(changes)
    return row_


def test_the_plan_sentence_says_the_time_is_unknown_and_whose_words_it_is(
        stub_dir, state_root, brand):
    """Silence about an unknown time is the one thing a person cannot act on.

    The identity of the job is known and the engine gave a reason, so the sentence can
    be specific - and the reason is the engine's, attributed to it, because a reader
    should be able to tell the engine's fact from the app's guess.
    """

    link = build(stub_dir, state_root, brand,
                 dict(name="a", id="alpha", costs=[unmeasured_row()]))
    sentence = link.plan_sentence(link.route(echo()))
    assert "How long it takes is not measured on this machine" in sentence
    assert f"the engine reports: {ENGINE_NOTE}" in sentence


def test_a_measured_plan_carries_no_caveat_at_all(stub_dir, state_root, brand):
    """A caveat on every sentence is a caveat nobody reads."""

    link = build(stub_dir, state_root, brand,
                 dict(name="a", id="alpha", costs=[row(12.0)]))
    sentence = link.plan_sentence(link.route(echo()))
    assert "not measured" not in sentence
    assert "engine reports" not in sentence


def test_a_row_with_no_reason_of_its_own_falls_back_to_the_layers_words(
        stub_dir, state_root, brand):
    """No words put in the engine's mouth: without a note, the layer says it itself."""

    link = build(stub_dir, state_root, brand,
                 dict(name="a", id="alpha", costs=[unmeasured_row(note=None)]))
    sentence = link.plan_sentence(link.route(echo()))
    assert "How long it takes is not measured on this machine" in sentence
    assert "engine reports" not in sentence


def test_each_format_choice_carries_its_own_rows_reason(stub_dir, state_root, brand):
    """Per row, not per engine: one generic sentence would attach one format's reason
    to every format the engine measures."""

    other = "the shipped table was measured with a different pdfium than this machine has"
    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha",
        produces=[{"kind": "text", "formats": ["txt", "pdf"]}],
        costs=[unmeasured_row(format="txt"),
               unmeasured_row(format="pdf", intent="pdf in, text out", note=other)]))
    choices = link.choices("echo")
    by_format = {}
    for choice in choices:
        if choice.dimension == "format":
            by_format[choice.value] = choice.detail or ""
    assert ENGINE_NOTE in by_format.get("txt", ""), by_format
    assert other in by_format.get("pdf", ""), by_format
    assert ENGINE_NOTE not in by_format.get("pdf", ""), by_format


def test_several_unusable_rows_are_not_collapsed_into_one(stub_dir, state_root, brand):
    """No single row describes a job the options do not identify.

    Taking the first of 129 unusable rows would attach one format's identity and one
    format's reason to all of them, which is the same defect as inventing a row.
    """

    from engine_link import router as router_module

    link = build(stub_dir, state_root, brand, dict(
        name="a", id="alpha",
        costs=[unmeasured_row(format="txt"), unmeasured_row(format="pdf")]))
    capability = link.capability("alpha")
    cost, reason = router_module.match_cost(capability, "echo", {})
    assert cost is None, cost
    assert reason == "none"


def test_a_row_that_is_usable_but_carries_no_number_is_never_the_cheapest(
        stub_dir, state_root, brand):
    """The guard that makes the silent zero impossible, and the test that keeps it.

    `or 0` would sort a missing number as the cheapest option, which is the worst
    failure a router can have. The second condition cannot fire today - `usable` means
    the state is current, and current needs a finite value - and that is why it is
    written: a guard that only holds because another guard holds is not a guard.
    """

    from engine_link import router as router_module
    from engine_link.model import Cost, Unit

    def cost_for(operation, fmt, **rest):
        return Cost(operation=operation, format=fmt, intent=None, codecs={},
                    unit=Unit(raw="", value_ms=None, per=None, per_amount=1.0),
                    basis=None, measured_at=None, expires_at=None, low=None, high=None,
                    samples=3, needed=3, state="current", reason="measured",
                    engine_state="current", engine_note=None, raw={})

    class Capability:
        def cost_for(self, *args, **kwargs):
            return cost_for(*args, **kwargs)

    fmt, decision = router_module._choose_format(Capability(), "echo",
                                                 ["mp4", "mkv"], brand)
    assert fmt == "mp4"
    assert "cheapest" not in decision.reason, decision.reason
