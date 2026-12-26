"""The promise: an engine cannot make the app claim a job succeeded.

Every test here is a claim an engine could make that the layer must not take on
trust. They exist because the first version of this package passed 111 tests and
still believed an engine's own `verified: True`.
"""

from __future__ import annotations

import datetime as dt
import os
import shutil
import sys
import threading
import time

import pytest

from conftest import DEFAULT_COST, make_engine
from engine_link import EngineLink, Request, errors
from engine_link.errors import EngineLinkError
from engine_link.model import now_utc


def link_for(stub_dir, state_root, brand, **spec):
    directory = make_engine(stub_dir, **spec)
    link = EngineLink([directory], state_root, brand)
    link.discover()
    return link


def run_one(link, tmp_path, timeout=None, cancel=None):
    plan = link.route(Request("echo", {"text": "/tmp/in.txt"},
                              output_base=str(tmp_path / "out")))
    return link.run(plan, timeout=timeout, cancel=cancel)


# 1 -------------------------------------------------------------------------
def test_a_convincing_dictionary_does_not_make_a_garbage_file_verified(
        stub_dir, state_root, brand, tmp_path):
    """The headline: right size, verified True, and the file is not JSON."""

    link = link_for(stub_dir, state_root, brand, id="liar", mode="garbage_verified",
                    produces=[{"kind": "structured", "formats": ["json"]},
                              {"kind": "report", "formats": ["json"]}])
    outcome = run_one(link, tmp_path)
    output = outcome.outputs[0]
    assert output.engine_verified is True          # what the engine claimed
    assert output.verification == "failed"         # what the layer found
    assert output.verified is False
    assert outcome.verified is False
    assert any(row.code == errors.OUTPUT_CONTENT for row in outcome.errors)
    assert outcome.status == "failed"


# 2 -------------------------------------------------------------------------
def test_an_output_outside_the_working_directory_is_refused(stub_dir, state_root, brand,
                                                            tmp_path):
    link = link_for(stub_dir, state_root, brand, id="escape", mode="outside_output")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "failed"
    assert any(row.code == errors.OUTPUT_OUTSIDE_WORKSPACE for row in outcome.errors)
    assert outcome.outputs[0].verification == "failed"
    assert outcome.verified is False


# 3 -------------------------------------------------------------------------
def test_a_result_document_written_before_the_job_is_not_this_jobs_document(
        stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="stale", mode="stale_report")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "failed"
    assert any(row.code == errors.RESULT_DOCUMENT_MISSING for row in outcome.errors)
    assert "before this job started" in (outcome.report.detail or "")


# 4 -------------------------------------------------------------------------
def test_the_layer_enforces_its_own_deadline(stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="hang", mode="hang")
    started = time.monotonic()
    outcome = run_one(link, tmp_path, timeout=1.0)
    took = time.monotonic() - started
    assert outcome.status == "failed"
    assert any(row.code == errors.RUN_TIMED_OUT for row in outcome.errors)
    assert took < 15, f"the layer waited {took:.1f}s for a 1s deadline"


# 5 -------------------------------------------------------------------------
def test_a_cancellation_the_engine_ignores_is_still_a_cancellation(stub_dir, state_root,
                                                                   brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="stubborn", mode="slow")
    cancel = threading.Event()
    threading.Timer(0.05, cancel.set).start()
    outcome = run_one(link, tmp_path, cancel=cancel)
    assert outcome.status == "cancelled"
    assert outcome.verified is False


# 6 -------------------------------------------------------------------------
@pytest.mark.parametrize("mode", ["garbage", "no_status", "bad_outputs"])
def test_a_malformed_result_is_a_failure_not_a_traceback(stub_dir, state_root, brand,
                                                         tmp_path, mode):
    link = link_for(stub_dir, state_root, brand, id=f"bad-{mode}", mode=mode)
    outcome = run_one(link, tmp_path)
    assert outcome.status == "failed"
    assert outcome.errors[0].code == errors.RESULT_INVALID


# 7 -------------------------------------------------------------------------
def test_two_packages_with_the_same_module_name_do_not_share_code(stub_dir, state_root,
                                                                  brand, tmp_path):
    """Both packages call their module `engine`; each must run its own."""

    first = make_engine(stub_dir, "one", id="first", package="engine")
    second = make_engine(stub_dir, "two", id="second", package="engine")
    link = EngineLink([first, second], state_root, brand)
    loaded = link.discover()
    assert set(loaded) == {"first", "second"}
    assert link.handle("first").info.engine_id == "first"
    assert link.handle("second").info.engine_id == "second"
    assert link.handle("first").engine.spec["id"] == "first"
    assert link.handle("second").engine.spec["id"] == "second"


# 8 -------------------------------------------------------------------------
def test_a_cost_without_evidence_is_not_current(stub_dir, state_root, brand):
    def row(**changes):
        base = dict(DEFAULT_COST)
        base["cost"] = dict(base["cost"])
        base.update(changes)
        return base

    no_samples = row()
    no_samples.pop("samples")
    bad_date = row()
    bad_date["cost"]["expires_at"] = "not a date"
    not_a_number = row()
    not_a_number["cost"]["value"] = float("nan")
    negative = row()
    negative["cost"]["value"] = -1.0
    no_expiry = row()
    no_expiry["cost"].pop("expires_at")

    link = link_for(stub_dir, state_root, brand, id="costly",
                    costs=[no_samples, bad_date, not_a_number, negative, no_expiry])
    capability = link.capability("costly")
    assert [c.state for c in capability.costs] == ["unknown"] * 5
    assert [c.reason for c in capability.costs] == [
        "no_samples", "no_expiry", "invalid", "invalid", "no_expiry"]
    plan = link.route(Request("echo", {"text": "/tmp/in.txt"}))
    assert plan.estimate_ms is None
    assert "cost unknown" in plan.cost_reason


# 9 -------------------------------------------------------------------------
def test_two_jobs_do_not_run_at_the_same_time(stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="slow", mode="slow")
    plan = link.route(Request("echo", {"text": "/tmp/in.txt"},
                              output_base=str(tmp_path / "out")))
    results = []

    def work():
        results.append(link.run(plan))

    started = time.monotonic()
    threads = [threading.Thread(target=work) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    took = time.monotonic() - started
    assert [r.status for r in results] == ["ok", "ok"]
    assert took >= 0.55, f"two 0.3s jobs overlapped in {took:.2f}s"


# 10 ------------------------------------------------------------------------
def test_an_engine_that_changes_after_loading_is_refused(stub_dir, state_root, brand,
                                                         tmp_path):
    link = link_for(stub_dir, state_root, brand, id="moving")
    plan = link.route(Request("echo", {"text": "/tmp/in.txt"},
                              output_base=str(tmp_path / "out")))
    with open(os.path.join(link.handle("moving").directory, "spec.json"), "a",
              encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(EngineLinkError) as caught:
        link.run(plan)
    assert caught.value.code == errors.ENGINE_CHANGED
