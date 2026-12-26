"""Six things go wrong on purpose, and each one has to come back as an outcome.

A test that only passes when nothing is wrong proves nothing. These are the
failures the layer is judged on: a package that is not there, an engine whose two
documents disagree, a cost that has expired, a job that comes back failed, a job
cancelled with a half-written file on disk, and a state directory that cannot be
written. Each one asserts a named outcome and the sentence a person would read.
"""

from __future__ import annotations

import datetime as dt
import os
import stat

import pytest

from conftest import DEFAULT_COST, make_engine, inp
from engine_link import EngineLink, Request
from engine_link import errors
from engine_link.errors import EngineLinkError
from engine_link.model import now_utc
from engine_link.router import RouteRefused

PAST = (now_utc() - dt.timedelta(days=40)).isoformat()


def one(stub_dir, state_root, brand, **spec):
    directory = make_engine(stub_dir, **spec)
    link = EngineLink([directory], state_root, brand)
    link.discover()
    return link


# 1 -------------------------------------------------------------------------
def test_a_missing_engine_is_reported_and_nothing_routes(stub_dir, state_root, brand,
                                                        tmp_path):
    link = EngineLink([str(tmp_path / "not-there")], state_root, brand)
    assert link.discover() == {}
    assert [f.code for f in link.failures] == [errors.MISSING_DIRECTORY]
    assert "not-there" in link.failures[0].detail
    with pytest.raises(RouteRefused) as caught:
        link.route(Request("echo", {"text": inp("in.txt")}))
    assert "cannot do this job" in caught.value.sentence
    assert caught.value.reasons


# 2 -------------------------------------------------------------------------
def test_an_engine_whose_manifest_disagrees_with_its_capability_is_not_used(
        stub_dir, state_root, brand):
    link = one(stub_dir, state_root, brand, id="liar", capability_version="9.9.9")
    assert [f.code for f in link.failures] == [errors.CAPABILITY_MISMATCH]
    with pytest.raises(RouteRefused) as caught:
        link.route(Request("echo", {"text": inp("in.txt")}))
    reason = caught.value.reasons[0].reason
    assert "9.9.9" in reason and "1.0.0" in reason


# 3 -------------------------------------------------------------------------
def test_an_expired_cost_is_shown_as_unknown_and_never_routed_on(stub_dir, state_root,
                                                                brand, tmp_path):
    expired = {"value": 3.0, "unit": "ms", "basis": "measured",
               "measured_at": "2026-01-01", "expires_at": PAST,
               "range": {"low": 2.0, "high": 4.0}}
    cost = dict(DEFAULT_COST, cost=expired, expired=True, usable=True,
                cost_state="current")
    link = one(stub_dir, state_root, brand, id="stale", costs=[cost])
    capability = link.capability("stale")
    assert capability.costs[0].state == "unknown"
    plan = link.route(Request("echo", {"text": inp("in.txt")}))
    assert plan.estimate_ms is None
    assert "cost unknown" in plan.cost_reason
    assert "3.0" not in plan.cost_reason          # the number is not shown as current
    assert plan.cost.state == "unknown"
    outcome = link.run(plan)
    assert outcome.status == "ok"


# 4 -------------------------------------------------------------------------
def test_a_job_that_returns_failed_is_an_outcome_with_a_reason(stub_dir, state_root,
                                                              brand, tmp_path):
    link = one(stub_dir, state_root, brand, id="broken", mode="fail")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan)
    assert outcome.status == "failed"
    assert outcome.errors[0].code == "run_failed"
    assert "the stub was told to fail" in outcome.errors[0].detail
    assert outcome.verified is False
    assert "failed" in link.outcome_sentence(outcome)


# 5 -------------------------------------------------------------------------
def test_a_cancelled_job_with_a_truncated_file_is_not_a_result(stub_dir, state_root,
                                                               brand, tmp_path):
    link = one(stub_dir, state_root, brand, id="slow", mode="cancel")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan)
    assert outcome.status == "cancelled"
    assert outcome.verified is False
    truncated = outcome.outputs[0]
    assert truncated.exists and truncated.actual_size == len("half a lin")
    assert truncated.verified is False
    assert outcome.report.present is False
    sentence = link.outcome_sentence(outcome)
    assert "cancelled" in sentence and "none of them counts as a result" in sentence


def test_cancellation_reaches_the_engine_and_the_layer_believes_the_answer(stub_dir,
                                                                          state_root,
                                                                          brand, tmp_path):
    link = one(stub_dir, state_root, brand, id="slow")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan, cancel=lambda: True)
    assert outcome.status == "cancelled"
    assert outcome.verified is False


# 6 -------------------------------------------------------------------------
@pytest.mark.skipif(os.name == "nt",
                    reason="a directory's mode does not deny writing on Windows, so "
                           "this test cannot create the condition it needs; the "
                           "portable form is "
                           "test_an_engine_state_directory_that_cannot_be_made_is_a_"
                           "named_refusal")
def test_a_state_directory_that_cannot_be_written_is_a_named_refusal(tmp_path, stub_dir,
                                                                     brand):
    directory = make_engine(stub_dir, "a", id="alpha")
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    os.chmod(blocked, stat.S_IRUSR | stat.S_IXUSR)
    try:
        with pytest.raises(EngineLinkError) as caught:
            EngineLink([directory], str(blocked / "state"), brand)
        assert caught.value.code == errors.STATE_NOT_WRITABLE
    finally:
        os.chmod(blocked, stat.S_IRWXU)


def test_an_engine_state_directory_that_cannot_be_made_is_a_named_refusal(
        tmp_path, stub_dir, brand):
    directory = make_engine(stub_dir, "a", id="alpha")
    root = tmp_path / "state"
    root.mkdir()
    (root / "alpha").write_text("a file where the engine's directory should be")
    link = EngineLink([directory], str(root), brand)
    assert link.discover() == {}
    assert [f.code for f in link.failures] == [errors.STATE_NOT_WRITABLE]


# 7 -------------------------------------------------------------------------
def test_a_success_with_no_result_document_is_a_failure(stub_dir, state_root, brand,
                                                        tmp_path):
    link = one(stub_dir, state_root, brand, id="quiet", mode="no_report")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan)
    assert outcome.status == "failed"
    assert any(e.code == errors.RESULT_DOCUMENT_MISSING for e in outcome.errors)


# 8 -------------------------------------------------------------------------
def test_an_engine_that_lists_a_file_it_did_not_write_is_caught(stub_dir, state_root,
                                                               brand, tmp_path):
    link = one(stub_dir, state_root, brand, id="phantom", mode="phantom_output")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan)
    assert outcome.status == "failed"
    assert any(e.code == errors.OUTPUT_MISSING for e in outcome.errors)
    assert outcome.outputs[0].verified is False
