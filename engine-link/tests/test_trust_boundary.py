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

from conftest import DEFAULT_COST, make_engine, inp
from engine_link import EngineLink, Request, errors, state
from engine_link.errors import EngineLinkError
from engine_link.model import now_utc


def link_for(stub_dir, state_root, brand, **spec):
    directory = make_engine(stub_dir, **spec)
    link = EngineLink([directory], state_root, brand)
    link.discover()
    return link


def run_one(link, tmp_path, timeout=None, cancel=None):
    plan = link.route(Request("echo", {"text": inp("in.txt")},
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
    plan = link.route(Request("echo", {"text": inp("in.txt")}))
    assert plan.estimate_ms is None
    assert "cost unknown" in plan.cost_reason


def test_a_verified_claim_that_is_not_a_boolean_is_not_taken():
    """An engine's "verified" has to be a JSON boolean, or it is not a claim."""

    from engine_link import run as run_module

    problems = []

    def fail(code, detail):
        problems.append((code, detail))

    assert run_module._declared_verified("true", fail) is False
    assert problems and problems[0][0] == errors.OUTPUT_VERIFIED_NOT_BOOLEAN
    assert run_module._declared_verified(True, fail) is True
    assert run_module._declared_verified(False, fail) is False
    assert run_module._declared_verified(None, fail) is False
    assert len(problems) == 1, "only the string was a finding"


# 9 -------------------------------------------------------------------------
def test_two_jobs_do_not_run_at_the_same_time(stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="slow", mode="slow")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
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


def test_two_threads_do_not_overlap_even_without_the_file_lock(
        monkeypatch, stub_dir, state_root, brand, tmp_path):
    """The process lock is the guarantee; the file lock is the one across processes.

    On POSIX the OS file lock already makes two threads wait, which is exactly
    why this needed its own proof: on Windows the file lock is taken by the
    process, so the thread lock is the only thing standing between two jobs in
    one app. With the file lock made a no-op, two threads still must not overlap.
    """

    monkeypatch.setattr(state, "_lock_file", lambda handle: None)
    monkeypatch.setattr(state, "_unlock_file", lambda handle: None)
    link = link_for(stub_dir, state_root, brand, id="slow-without-file-lock",
                    mode="slow")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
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
    assert any(r.lock_waited for r in results), "the second job must say it waited"
    # The record says which mechanism ran, not which one the platform has: the
    # file lock here was a no-op, and that is what it has to say.
    assert all(r.lock_mechanism["file"] == "none" for r in results), \
        results[0].lock_mechanism


def test_the_record_names_the_lock_that_held_the_state(stub_dir, state_root, brand,
                                                      tmp_path):
    """A green run has to say which lock branch executed, or it proves nothing.

    On Windows the file lock is `msvcrt.locking` and nothing else in the record
    shows whether that branch ran. The name comes from the function that took
    the lock, so a run that skipped it cannot claim it.
    """

    link = link_for(stub_dir, state_root, brand, id="lock-record")
    outcome = run_one(link, tmp_path)
    expected = "msvcrt.locking" if os.name == "nt" else "flock"
    assert outcome.lock_mechanism == {"file": expected, "thread": "threading.Lock",
                                      "platform": os.name}
    assert outcome.as_dict()["lock_mechanism"] == outcome.lock_mechanism


# 10 ------------------------------------------------------------------------
def test_an_engine_that_changes_after_loading_is_refused(stub_dir, state_root, brand,
                                                         tmp_path):
    link = link_for(stub_dir, state_root, brand, id="moving")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    with open(os.path.join(link.handle("moving").directory, "spec.json"), "a",
              encoding="utf-8") as handle:
        handle.write("\n")
    with pytest.raises(EngineLinkError) as caught:
        link.run(plan)
    assert caught.value.code == errors.ENGINE_CHANGED


# 11 ------------------------------------------------------------------------
def _slots_stub(stub_dir, state_root, brand, mode, rows):
    return link_for(stub_dir, state_root, brand, id=f"slots-{mode}", mode="slots",
                    produces=[{"kind": "audio", "formats": ["wav", "mp3"]},
                              {"kind": "text", "formats": ["txt"]},
                              {"kind": "report", "formats": ["json"]}],
                    slot_rows=rows)


def _run_slots(link, tmp_path):
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    return link.run(plan)


def test_a_slot_with_no_primary_is_a_conformance_finding(stub_dir, state_root, brand,
                                                         tmp_path):
    link = _slots_stub(stub_dir, state_root, brand, "none", [
        {"kind": "audio", "format": "wav", "language": "en"},
        {"kind": "audio", "format": "mp3", "language": "en"}])
    outcome = _run_slots(link, tmp_path)
    codes = {row.code for row in outcome.conformance}
    assert errors.SLOT_NO_PRIMARY in codes
    assert outcome.status == "ok"          # reported, not enforced, until 1.2 lands
    assert outcome.conforming is False     # a finding is never a pass
    assert "do not meet the contract" in link.outcome_sentence(outcome)
    assert link.conformance_sentences(outcome)


def test_enforcing_the_slot_rule_fails_the_job(stub_dir, state_root, brand, tmp_path):
    directory = make_engine(stub_dir, "strict", id="strict", mode="slots",
                            produces=[{"kind": "audio", "formats": ["wav", "mp3"]},
                                      {"kind": "report", "formats": ["json"]}],
                            slot_rows=[{"kind": "audio", "format": "wav",
                                        "language": "en"},
                                       {"kind": "audio", "format": "mp3",
                                        "language": "en"}])
    link = EngineLink([directory], state_root, brand, slot_rule="enforce")
    link.discover()
    outcome = _run_slots(link, tmp_path)
    assert outcome.status == "failed"
    assert any(row.code == errors.SLOT_NO_PRIMARY for row in outcome.errors)


def test_two_primaries_in_one_slot_and_two_alternates_of_one_format(stub_dir, state_root,
                                                                   brand, tmp_path):
    link = _slots_stub(stub_dir, state_root, brand, "double", [
        {"kind": "audio", "format": "wav", "language": "en", "primary": True},
        {"kind": "audio", "format": "mp3", "language": "en", "primary": True}])
    codes = {row.code for row in _run_slots(link, tmp_path).conformance}
    assert errors.SLOT_TWO_PRIMARIES in codes

    link = _slots_stub(stub_dir, state_root, brand, "dup", [
        {"kind": "audio", "format": "wav", "language": "en", "primary": True},
        {"kind": "audio", "format": "mp3", "language": "en"},
        {"kind": "audio", "format": "mp3", "language": "en"}])
    codes = {row.code for row in _run_slots(link, tmp_path).conformance}
    assert errors.SLOT_DUPLICATE_FORMAT in codes


def test_two_languages_in_one_kind_are_two_slots(stub_dir, state_root, brand, tmp_path):
    link = _slots_stub(stub_dir, state_root, brand, "two-languages", [
        {"kind": "audio", "format": "wav", "language": "en", "primary": True},
        {"kind": "audio", "format": "wav", "language": "ar", "primary": True}])
    assert _run_slots(link, tmp_path).conformance == []


def test_a_report_as_a_file_kind_is_off_contract(stub_dir, state_root, brand, tmp_path):
    link = _slots_stub(stub_dir, state_root, brand, "report-file", [
        {"kind": "report", "format": "json", "language": None, "primary": True}])
    codes = {row.code for row in _run_slots(link, tmp_path).conformance}
    assert errors.REPORT_AS_FILE in codes


def test_a_relative_output_path_is_joined_onto_the_workspace(stub_dir, state_root, brand,
                                                             tmp_path):
    """Relative means relative to the job's outputs_dir, not to the app's cwd."""

    link = link_for(stub_dir, state_root, brand, id="relative", mode="relative_output")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "ok", outcome.errors
    assert outcome.outputs[0].verification == "layer"
    assert outcome.outputs[0].inside_workspace is True


def test_a_relative_output_that_climbs_out_is_refused(stub_dir, state_root, brand,
                                                      tmp_path):
    link = link_for(stub_dir, state_root, brand, id="climber", mode="climbing_output")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "failed"
    assert any(row.code == errors.OUTPUT_OUTSIDE_WORKSPACE for row in outcome.errors)
