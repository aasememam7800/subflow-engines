"""The engine's result is the only truth: files on disk prove nothing."""

from __future__ import annotations

import os

import pytest

from conftest import make_engine, inp
from engine_link import EngineLink, Request
from engine_link import errors


def run_one(stub_dir, state_root, brand, out_dir, **spec) -> tuple:
    directory = make_engine(stub_dir, **spec)
    link = EngineLink([directory], state_root, brand)
    link.discover()
    plan = link.route(Request("echo", {"text": inp("in.txt")}, output_base=str(out_dir)))
    outcome = link.run(plan)
    return link, plan, outcome


def test_a_good_job_returns_verified_outputs_and_its_document(tmp_path, stub_dir,
                                                              state_root, brand):
    link, plan, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out")
    assert outcome.status == "ok"
    assert outcome.verified is True
    assert [o.kind for o in outcome.outputs] == ["text"]
    assert outcome.outputs[0].verified and outcome.outputs[0].exists
    assert outcome.report.present and outcome.report.kind == "path"
    assert os.path.isdir(outcome.workspace)
    assert "checked by" in link.outcome_sentence(outcome)
    assert link.file_sentences(outcome)[0].startswith("out.txt: checked by")


def test_two_jobs_never_share_a_working_directory(tmp_path, stub_dir, state_root, brand):
    """Even two jobs with the same id: the directory is new every time."""

    link, _, first = run_one(stub_dir, state_root, brand, tmp_path / "out", name="a")
    second = link.run(link.route(Request("echo", {"text": inp("in.txt")},
                                         job_id=first.job_id,
                                         output_base=str(tmp_path / "out"))))
    assert first.job_id == second.job_id
    assert first.workspace != second.workspace
    assert os.path.isdir(first.workspace) and os.path.isdir(second.workspace)


def test_a_failed_status_is_never_turned_into_a_success(tmp_path, stub_dir, state_root,
                                                       brand):
    """The status is the engine's; no later check may quietly overwrite it."""

    _, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                            mode="fail_with_outputs")
    # Files, a report, and the engine's own "failed": the answer is failed, and
    # the files it left are partial outputs, not results.
    assert outcome.outputs and outcome.outputs[0].verification == "partial"
    assert outcome.report.present
    assert outcome.status == "failed"
    assert outcome.verified is False
    assert outcome.errors[0].code == "unit_failed"


def test_a_failed_job_is_a_normal_outcome_with_a_code(tmp_path, stub_dir, state_root,
                                                      brand):
    link, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                               mode="fail")
    assert outcome.status == "failed"
    assert outcome.verified is False
    assert outcome.errors[0].code == "run_failed"
    assert "failed" in link.outcome_sentence(outcome)


def test_a_cancelled_job_is_never_a_success_however_many_files_it_left(tmp_path,
                                                                       stub_dir,
                                                                       state_root, brand):
    link, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                               mode="cancel")
    assert outcome.status == "cancelled"
    assert outcome.verified is False
    assert outcome.outputs and outcome.outputs[0].verified is False
    assert os.path.exists(outcome.outputs[0].path)   # the truncated file is there
    assert any("partial output" in note for note in outcome.notes)
    assert outcome.outputs[0].verification == "partial"
    assert "cancelled" in link.outcome_sentence(outcome)


def test_a_file_on_disk_does_not_make_a_failed_job_a_success(tmp_path, stub_dir,
                                                            state_root, brand):
    _, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                            mode="fail_but_writes")
    assert outcome.status == "failed"
    assert outcome.outputs == []
    assert os.path.exists(os.path.join(outcome.workspace, "out.txt"))


def test_a_missing_result_document_fails_the_job(tmp_path, stub_dir, state_root, brand):
    link, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                               mode="no_report")
    assert outcome.status == "failed"
    assert any(e.code == errors.RESULT_DOCUMENT_MISSING for e in outcome.errors)
    assert link.outcome_sentence(outcome) == link.brand.say("job.no_result_document")


def test_an_output_the_engine_listed_and_did_not_write_is_caught(tmp_path, stub_dir,
                                                                 state_root, brand):
    _, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                            mode="phantom_output")
    assert outcome.status == "failed"
    assert any(e.code == errors.OUTPUT_MISSING for e in outcome.errors)
    assert outcome.outputs[0].verified is False


def test_a_size_the_engine_got_wrong_is_caught(tmp_path, stub_dir, state_root, brand):
    _, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                            mode="size_lie")
    assert outcome.outputs[0].verified is False
    assert any(e.code == errors.OUTPUT_SIZE_MISMATCH for e in outcome.errors)
    assert outcome.verified is False


def test_an_output_the_engine_did_not_read_back_is_checked_by_the_layer_itself(
        tmp_path, stub_dir, state_root, brand):
    """The engine's claim is not the verdict: the layer reads the file itself."""

    link, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                               mode="unverified")
    assert outcome.status == "ok"
    output = outcome.outputs[0]
    assert output.engine_verified is False          # the engine's claim, kept apart
    assert output.verification == "layer"           # the layer's own check
    assert "did not read this file back" in (output.problem or "")


def test_an_engine_that_raises_is_a_failed_job_not_a_crash(tmp_path, stub_dir,
                                                           state_root, brand):
    link, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out",
                               mode="raise")
    assert outcome.status == "failed"
    assert outcome.errors[0].code == errors.RUN_RAISED
    assert "fell over" in outcome.errors[0].detail
    assert "failed" in link.outcome_sentence(outcome)


@pytest.mark.parametrize("mode", ["garbage", "no_status"])
def test_a_result_that_is_not_a_result_document_is_a_failure(tmp_path, stub_dir,
                                                             state_root, brand, mode):
    _, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out", mode=mode)
    assert outcome.status == "failed"
    assert outcome.errors[0].code == errors.RESULT_INVALID


def test_success_with_nothing_in_it_is_a_failure(tmp_path, stub_dir, state_root, brand):
    _, _, outcome = run_one(stub_dir, state_root, brand, tmp_path / "out", mode="empty",
                            produces=[{"kind": "text", "formats": ["txt"]}])
    assert outcome.status == "failed"
    assert outcome.errors[0].code == errors.EMPTY_RESULT


def test_progress_arrives_in_one_shape_from_either_kind_of_event(stub_dir, state_root,
                                                                 brand):
    from engine_link.jobs import normalize_progress

    counts = normalize_progress({"job_id": "j", "stage": "read", "done": 2,
                                 "total": 4, "fraction": 0.5, "detail": ""})
    envelopes = normalize_progress({"job_id": "j", "stage": "encode",
                                    "done": {"value": 500, "unit": "us"},
                                    "total": {"value": 2000, "unit": "us"},
                                    "fraction": {"value": 0.25}, "detail": ""})
    assert counts.done == 2 and counts.fraction == 0.5
    assert envelopes.done == 500 and envelopes.fraction == 0.25
    assert normalize_progress(None) is None
