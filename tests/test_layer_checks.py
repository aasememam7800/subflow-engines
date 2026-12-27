"""The second structural round: the checks that could not fail, and the fields
that said the opposite of what happened.

Each test here is one finding from the review that came back NOT READY on 1.2.2.
They live in one file so the round can be read as a list: a check that cannot
fail is not a check, and a field that says `conforming` on a crashed job is
worse than no field at all.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace

import pytest

from conftest import DEFAULT_COST, INPUT_BASE, make_engine, write_manifest, inp
from engine_link import EngineLink, Request, errors, loader, state
from engine_link.errors import EngineLinkError


def link_for(stub_dir, state_root, brand, **spec):
    directory = make_engine(stub_dir, **spec)
    link = EngineLink([directory], state_root, brand)
    link.discover()
    return link


def run_one(link, tmp_path, timeout=None, cancel=None):
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    return link.run(plan, timeout=timeout, cancel=cancel)


def _slots_stub(stub_dir, state_root, brand, name, rows):
    return link_for(stub_dir, state_root, brand, id=f"slots-{name}", mode="slots",
                    produces=[{"kind": "audio", "formats": ["wav", "mp3"]},
                              {"kind": "text", "formats": ["txt"]},
                              {"kind": "report", "formats": ["json"]}],
                    slot_rows=rows)


def _run_slots(link, tmp_path):
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    return link.run(plan)


# ---------------------------------------------------------------------------
# 1 and 14: a missing kind, and a kind that is not a file kind
# ---------------------------------------------------------------------------

def test_a_missing_kind_is_a_contract_finding_not_a_skip(stub_dir, state_root, brand,
                                                        tmp_path):
    """Contract 1.2 requires a kind; an output without one used to skip the check."""

    link = _slots_stub(stub_dir, state_root, brand, "no-kind", [
        {"format": "wav", "language": "en", "primary": True}])
    outcome = _run_slots(link, tmp_path)
    codes = {row.code for row in outcome.conformance}
    assert errors.OUTPUT_KIND_MISSING in codes
    assert outcome.conforming is False


def test_a_kind_the_manifest_declares_and_the_contract_does_not_is_still_a_finding(
        stub_dir, state_root, brand, tmp_path):
    """Both checks are required, and they are different checks.

    The kind here is declared by the stub's own manifest and is not one of
    contract 1.2's file kinds (the list is code, in `contract.FILE_KINDS`), so
    passing the manifest check is not passing the rule. No engine is named: a
    claim about what a package declares belongs in a test that reads that
    package, not in a docstring, where it cannot fail when the package moves.
    """

    link = link_for(stub_dir, state_root, brand, id="media-kind", mode="slots",
                    produces=[{"kind": "media", "formats": ["mp4"]},
                              {"kind": "report", "formats": ["json"]}],
                    slot_rows=[{"kind": "media", "format": "mp4", "language": None,
                                "primary": True}])
    outcome = _run_slots(link, tmp_path)
    codes = {row.code for row in outcome.conformance}
    assert errors.OUTPUT_KIND_NOT_A_FILE_KIND in codes
    assert outcome.conforming is False


def test_a_kind_the_manifest_does_not_declare_is_a_structural_failure(stub_dir,
                                                                     state_root, brand,
                                                                     tmp_path):
    """The other half: the manifest check, kept separate and still a failure."""

    link = link_for(stub_dir, state_root, brand, id="undeclared", mode="slots",
                    produces=[{"kind": "text", "formats": ["txt"]},
                              {"kind": "report", "formats": ["json"]}],
                    slot_rows=[{"kind": "video", "format": "mp4", "language": None,
                                "primary": True}])
    outcome = _run_slots(link, tmp_path)
    assert outcome.status == "failed"
    assert any(row.code == errors.OUTPUT_KIND_UNKNOWN for row in outcome.errors)


# ---------------------------------------------------------------------------
# 2: primary is a JSON boolean
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value", [1, "true", "yes"])
def test_a_primary_that_is_not_a_boolean_is_a_type_finding(stub_dir, state_root, brand,
                                                           tmp_path, value):
    """`primary: 1` is the wrong type, not a missing field."""

    link = _slots_stub(stub_dir, state_root, brand, f"typed-{value}", [
        {"kind": "audio", "format": "wav", "language": "en", "primary": value}])
    outcome = _run_slots(link, tmp_path)
    codes = {row.code for row in outcome.conformance}
    assert errors.SLOT_PRIMARY_TYPE in codes
    assert errors.SLOT_NO_PRIMARY not in codes
    assert outcome.conforming is False
    assert any("not a JSON boolean" in row.detail for row in outcome.conformance)


def test_an_absent_primary_is_a_missing_marker(stub_dir, state_root, brand, tmp_path):
    """An absent field is "not marked", and the slot rule says so."""

    link = _slots_stub(stub_dir, state_root, brand, "unmarked", [
        {"kind": "audio", "format": "wav", "language": "en"}])
    codes = {row.code for row in _run_slots(link, tmp_path).conformance}
    assert errors.SLOT_NO_PRIMARY in codes
    assert errors.SLOT_PRIMARY_TYPE not in codes


def test_a_null_primary_is_a_type_finding(stub_dir, state_root, brand, tmp_path):
    """`null` is present and is not a boolean, so it is the wrong type.

    The contract asks for a boolean; an engine that writes null has written
    something that is not one, and the gate names it the same way. The
    suppression still holds, so the slot is reported once and not twice.
    """

    link = _slots_stub(stub_dir, state_root, brand, "null-primary", [
        {"kind": "audio", "format": "wav", "language": "en", "primary": None}])
    codes = {row.code for row in _run_slots(link, tmp_path).conformance}
    assert errors.SLOT_PRIMARY_TYPE in codes
    assert errors.SLOT_NO_PRIMARY not in codes


# ---------------------------------------------------------------------------
# 4: conforming is not true when there was no result
# ---------------------------------------------------------------------------

def test_a_job_with_no_usable_result_was_never_assessed(stub_dir, state_root, brand,
                                                       tmp_path):
    """No result document means the rules were not judged, and `None` says so."""

    link = link_for(stub_dir, state_root, brand, id="no-result", mode="garbage")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "failed"
    assert outcome.conformance is None
    assert outcome.conformance_assessed is False
    assert outcome.conforming is False
    assert outcome.as_dict()["conformance"] is None
    assert outcome.as_dict()["conforming"] is False


@pytest.mark.parametrize("mode", ["fail", "cancel", "fail_with_outputs"])
def test_a_failed_job_is_never_conforming_whatever_its_outputs(stub_dir, state_root,
                                                               brand, tmp_path, mode):
    """A job that failed with no findings is still not a conforming job."""

    link = link_for(stub_dir, state_root, brand, id=f"nothing-{mode}", mode=mode)
    outcome = run_one(link, tmp_path)
    assert outcome.status != "ok"
    assert outcome.conforming is False
    assert outcome.as_dict()["conforming"] is False


# ---------------------------------------------------------------------------
# 5: a capability answer the layer cannot read
# ---------------------------------------------------------------------------

def test_a_live_capability_answer_the_layer_cannot_read_falls_back(stub_dir, state_root,
                                                                   brand):
    """A costs mapping where a list belongs used to raise out of capability()."""

    link = link_for(stub_dir, state_root, brand, id="shapeless",
                    live_capability_extra={"costs": {"echo": "12 ms"}})
    capability = link.capability("shapeless", live=True)
    assert capability.costs, "the stored answer should have been used"
    assert any("live query failed" in note for note in capability.notes)
    plan = link.route(Request("echo", {"text": inp("in.txt")}))
    assert plan.engine_id == "shapeless"


def test_a_stored_capability_answer_the_layer_cannot_read_is_a_named_refusal(
        stub_dir, state_root, brand):
    link = link_for(stub_dir, state_root, brand, id="unreadable",
                    capability_extra={"costs": {"echo": "12 ms"}})
    assert [f.code for f in link.failures] == [errors.CAPABILITY_FAILED]
    with pytest.raises(Exception) as caught:
        link.route(Request("echo", {"text": inp("in.txt")}))
    reasons = " ".join(row.reason for row in caught.value.reasons)
    assert "could not be read" in reasons


# ---------------------------------------------------------------------------
# 6: the job's identity comes from the plan
# ---------------------------------------------------------------------------

def test_the_record_uses_the_layers_job_not_the_engines(stub_dir, state_root, brand,
                                                        tmp_path):
    """An engine cannot rename the job by writing another id into its document."""

    link = link_for(stub_dir, state_root, brand, id="identity", mode="wrong_identity")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan)
    assert outcome.job_id == plan.job_id
    assert outcome.engine_id == plan.engine_id
    assert outcome.operation == plan.operation
    assert any("the layer ran" in note for note in outcome.notes)


# ---------------------------------------------------------------------------
# 10: the fingerprint is over content
# ---------------------------------------------------------------------------

def test_the_fingerprint_is_over_content_not_size_and_date(stub_dir, state_root, brand,
                                                           tmp_path):
    """A same-length edit with the timestamp restored is still a change."""

    link = link_for(stub_dir, state_root, brand, id="quiet")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    path = os.path.join(link.handle("quiet").directory, "spec.json")
    info = os.stat(path)
    with open(path, "r+b") as handle:
        first = handle.read(1)
        handle.seek(0)
        handle.write(b"X" if first != b"X" else b"Y")
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
    with pytest.raises(EngineLinkError) as caught:
        link.run(plan)
    assert caught.value.code == errors.ENGINE_CHANGED


def test_an_engine_that_writes_while_it_is_being_built_is_caught(stub_dir, state_root,
                                                                 brand, tmp_path):
    """The fingerprint is taken before the import and the factory.

    A snapshot taken afterwards would make whatever an engine writes at import
    part of the baseline, which is how a package writes code at construction and
    is never seen to change.
    """

    link = link_for(stub_dir, state_root, brand, id="constructor",
                    factory_writes=True)
    written = os.path.join(link.handle("constructor").directory,
                           "written-by-the-factory.txt")
    assert os.path.exists(written), "the factory should have written in the package"
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    with pytest.raises(EngineLinkError) as caught:
        link.run(plan)
    assert caught.value.code == errors.ENGINE_CHANGED


def test_the_fingerprint_notices_a_deleted_file(tmp_path):
    (tmp_path / "a.py").write_text("one")
    (tmp_path / "b.py").write_text("two")
    before = loader.fingerprint(str(tmp_path))
    (tmp_path / "b.py").unlink()
    assert loader.fingerprint(str(tmp_path)) != before


def test_a_cache_beside_the_engines_code_is_a_change_not_a_blind_spot(tmp_path):
    """`.cache`, `state` and `logs` came out of the exclusion list: an engine
    writing there is the contract violation the fingerprint should show."""

    (tmp_path / "engine.py").write_text("x")
    before = loader.fingerprint(str(tmp_path))
    for name in (".cache", "state", "logs"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "file.bin").write_text("y")
        assert loader.fingerprint(str(tmp_path)) != before, name
        before = loader.fingerprint(str(tmp_path))


def test_python_byproducts_are_not_a_change(tmp_path):
    (tmp_path / "engine.py").write_text("x")
    before = loader.fingerprint(str(tmp_path))
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "engine.cpython-310.pyc").write_text("bytes")
    assert loader.fingerprint(str(tmp_path)) == before


def test_a_bytecode_file_outside_pycache_is_a_change(tmp_path):
    """The exclusion is a directory component, not a suffix.

    A `.pyc` at `tools/thing.pyc` is a file the package ships and an engine can
    load from, so it is content: skipping it by extension made the fingerprint
    blind to exactly the file that can run. Found by comparing this rule against
    the three engines' own build functions, which now all read the declaration and
    one of them counts a stray `.pyc` by component.
    """

    (tmp_path / "engine.py").write_text("x")
    (tmp_path / "tools").mkdir()
    before = loader.fingerprint(str(tmp_path))
    (tmp_path / "tools" / "thing.pyc").write_text("bytes")
    assert loader.fingerprint(str(tmp_path)) != before
    before = loader.fingerprint(str(tmp_path))
    (tmp_path / "tools" / "thing.pyo").write_text("bytes")
    assert loader.fingerprint(str(tmp_path)) != before


# ---------------------------------------------------------------------------
# 11: the descriptor, not the name
# ---------------------------------------------------------------------------

def test_an_output_that_is_a_directory_is_refused(stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="folder", mode="directory_output")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "failed"
    assert any(row.code == errors.OUTPUT_NOT_REGULAR for row in outcome.errors)


def test_an_output_reached_through_a_link_inside_the_workspace_is_contained(
        stub_dir, state_root, brand, tmp_path):
    """A link whose target is inside the job is contained: the bytes are inside."""

    link = link_for(stub_dir, state_root, brand, id="linked", mode="symlink_inside")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "ok", outcome.errors
    output = outcome.outputs[0]
    assert output.inside_workspace is True
    assert output.verification == "layer"
    assert output.layer_digest, "the layer should have hashed the bytes it read"


def test_the_layer_hashes_the_bytes_it_judged(stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="digest")
    outcome = run_one(link, tmp_path)
    output = outcome.outputs[0]
    with open(output.path, "rb") as handle:
        assert output.layer_digest == hashlib.sha256(handle.read()).hexdigest()


def test_a_file_that_changes_on_every_read_is_never_settled(monkeypatch, tmp_path):
    """A bounded re-read that keeps seeing a change is a failure, not a loop."""

    from engine_link import run as run_module

    monkeypatch.setattr(run_module.time, "sleep", lambda seconds: None)
    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    real_stat = os.stat

    def moving_stat(target, *args, **kwargs):
        info = real_stat(target, *args, **kwargs)
        if str(target) == str(path):
            return os.stat_result((info.st_mode, info.st_ino + 1, info.st_dev,
                                   info.st_nlink, info.st_uid, info.st_gid,
                                   info.st_size, info.st_atime, info.st_mtime,
                                   info.st_ctime))
        return info

    monkeypatch.setattr(run_module.os, "stat", moving_stat)
    read, _ = run_module._read_descriptor(str(path), parse=True)
    assert read["state"] == "never_settled"
    assert read["attempts"] == run_module.READ_ATTEMPTS
    assert "identity_changed" in read["why"], read["why"]
    assert run_module._read_code(read["state"]) == errors.OUTPUT_NEVER_SETTLED


def test_a_file_that_changes_once_and_settles_is_read_again(monkeypatch, tmp_path):
    """An engine finishing by renaming its output into place is not a defect.

    On Windows that rename gives the name a new identity, so a read that straddles
    it looks like a replacement. The read is taken again, and the record says how
    many reads it took, so a re-read is visible rather than silent.
    """

    from engine_link import run as run_module

    monkeypatch.setattr(run_module.time, "sleep", lambda seconds: None)
    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    real_stat = os.stat
    calls = {"n": 0}

    def settling_stat(target, *args, **kwargs):
        info = real_stat(target, *args, **kwargs)
        if str(target) == str(path):
            calls["n"] += 1
            if calls["n"] == 1:
                return os.stat_result((info.st_mode, info.st_ino + 1, info.st_dev,
                                       info.st_nlink, info.st_uid, info.st_gid,
                                       info.st_size, info.st_atime, info.st_mtime,
                                       info.st_ctime))
        return info

    monkeypatch.setattr(run_module.os, "stat", settling_stat)
    read, data = run_module._read_descriptor(str(path), parse=True)
    assert read["state"] == "ok", read["why"]
    assert read["attempts"] == 2
    # The fixture is written as bytes, so this is the same on every platform: the
    # test is about the layer returning all of the file, not about what a text-mode
    # write makes of a newline on Windows.
    assert data == b"one line\n"


def test_a_name_that_cannot_be_statted_again_is_not_called_replaced(
        monkeypatch, tmp_path):
    """A stat that failed is the layer not looking, not the file changing."""

    from engine_link import run as run_module

    monkeypatch.setattr(run_module.time, "sleep", lambda seconds: None)
    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    real_stat = os.stat
    calls = {"n": 0}

    def failing_stat(target, *args, **kwargs):
        if str(target) == str(path):
            calls["n"] += 1
            raise PermissionError(13, "sharing violation")
        return real_stat(target, *args, **kwargs)

    monkeypatch.setattr(run_module.os, "stat", failing_stat)

    once, _ = run_module._read_once(str(path), parse=True)
    assert once["state"] == "name_unchecked"
    assert "sharing violation" in once["why"], once["why"]
    assert run_module._read_code(once["state"]) == errors.OUTPUT_NAME_UNCHECKED

    # Taken again, because a scanner letting go is the ordinary case; if it never
    # lets go, the verdict names the condition rather than calling it a replace.
    read, _ = run_module._read_descriptor(str(path), parse=True)
    assert read["state"] == "never_settled"
    assert "name_unchecked" in read["why"], read["why"]


def test_a_name_is_rechecked_by_digest_where_the_platform_reports_no_index(
        monkeypatch, tmp_path):
    """Windows can leave `st_ino` at 0, and that is "no index", not "another file".

    `os.stat` on a path falls back to `_wstat` when it cannot open the path to
    query the file index - what happens past the 260-character limit - and
    `_wstat` reports `st_ino` as 0 while `fstat` on the descriptor has the real
    value. Comparing the two then fired on a file nobody had touched, which is
    how the layer came to call its own writes replaced. Where there is no index
    to compare, the layer reads the name again and compares digests.
    """

    from engine_link import run as run_module

    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    real_stat = os.stat

    def no_index(target, *args, **kwargs):
        info = real_stat(target, *args, **kwargs)
        if str(target) == str(path):
            return os.stat_result((info.st_mode, 0, 0, info.st_nlink, info.st_uid,
                                   info.st_gid, info.st_size, info.st_atime,
                                   info.st_mtime, info.st_ctime))
        return info

    monkeypatch.setattr(run_module.os, "stat", no_index)
    read, data = run_module._read_descriptor(str(path), parse=True)
    assert read["state"] == "ok", read["why"]
    assert read["name_check"] == "digest"
    assert data == b"one line\n", "the bytes the file actually holds"


def test_the_digest_recheck_is_a_check_and_not_a_pass(monkeypatch, tmp_path):
    """Same size, different bytes: the second read catches what the index would."""

    from engine_link import run as run_module

    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    real_stat = os.stat

    def no_index(target, *args, **kwargs):
        info = real_stat(target, *args, **kwargs)
        if str(target) == str(path):
            return os.stat_result((info.st_mode, 0, 0, info.st_nlink, info.st_uid,
                                   info.st_gid, info.st_size, info.st_atime,
                                   info.st_mtime, info.st_ctime))
        return info

    monkeypatch.setattr(run_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(run_module.os, "stat", no_index)
    monkeypatch.setattr(run_module, "_hash_name", lambda target: "0" * 64)
    read, _ = run_module._read_descriptor(str(path), parse=True)
    assert read["state"] == "never_settled"
    assert "digest_changed" in read["why"], read["why"]


def test_a_name_that_cannot_be_read_again_is_not_called_a_replacement(
        monkeypatch, tmp_path):
    """"I could not finish the check" is not "the file changed"."""

    from engine_link import run as run_module

    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    real_stat = os.stat

    def no_index(target, *args, **kwargs):
        info = real_stat(target, *args, **kwargs)
        if str(target) == str(path):
            return os.stat_result((info.st_mode, 0, 0, info.st_nlink, info.st_uid,
                                   info.st_gid, info.st_size, info.st_atime,
                                   info.st_mtime, info.st_ctime))
        return info

    monkeypatch.setattr(run_module.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(run_module.os, "stat", no_index)
    monkeypatch.setattr(run_module, "_hash_name", lambda target: None)

    # One read: the state is the specific one, not a replacement.
    once, _ = run_module._read_once(str(path), parse=True)
    assert once["state"] == "name_unreadable"
    assert run_module._read_code(once["state"]) == errors.OUTPUT_NAME_UNREADABLE
    assert errors.OUTPUT_NAME_UNREADABLE != errors.OUTPUT_IDENTITY_CHANGED
    assert "replaced" not in once["why"]

    # The wrapper takes it again, and a name that never opens is never_settled
    # with the specific condition named rather than a generic verdict.
    read, _ = run_module._read_descriptor(str(path), parse=True)
    assert read["state"] == "never_settled"
    assert "name_unreadable" in read["why"], read["why"]


@pytest.mark.skipif(os.name == "nt",
                    reason="on Windows os.stat may report no file index at all, "
                           "which is the case the digest fallback covers")
def test_the_name_check_uses_the_file_index_where_the_platform_has_one(tmp_path):
    """The stronger check is the one that runs where it can: the index, not a reread."""

    from engine_link import run as run_module

    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    read, _ = run_module._read_descriptor(str(path), parse=True)
    assert read["name_check"] == "identity"


def test_a_missing_result_document_is_still_reported_when_an_output_failed(
        stub_dir, state_root, brand, tmp_path):
    """Two things are wrong with this job and the record says both.

    The document finding used to be raised only while the job was still ok, so a
    file the layer failed hid the missing document behind it: one failure turned
    the other into an absence.
    """

    link = link_for(stub_dir, state_root, brand, id="phantom-and-quiet",
                    mode="phantom_output")
    outcome = run_one(link, tmp_path)
    codes = [row.code for row in outcome.errors]
    assert errors.OUTPUT_MISSING in codes, codes
    assert errors.RESULT_DOCUMENT_MISSING in codes, codes
    assert outcome.status == "failed"


def test_an_output_that_failed_to_read_is_not_also_a_slot_without_a_primary():
    """One read failure, one finding: a failed file is not a conformance defect.

    The slot rule asks "can the app tell which file to show". A file the layer
    has just failed cannot be shown at all, and answering "no primary" for it
    reported one defect twice, in the wrong vocabulary.
    """

    from engine_link.model import Output
    from engine_link.run import _conformance_problems

    broken = Output(kind="text", path=inp("out.txt"), format="txt",
                    language="en", voice=None, size_bytes=4, verified=False,
                    readback=None, engine_verified=False,
                    verification="failed", primary=None)
    codes = [row.code for row in _conformance_problems([broken])]
    assert errors.SLOT_NO_PRIMARY not in codes, codes

    # The control: the same file, read, is a slot question and is asked.
    fine = Output(kind="text", path=inp("out.txt"), format="txt",
                  language="en", voice=None, size_bytes=4, verified=True,
                  readback=None, engine_verified=True,
                  verification="layer", primary=None)
    assert errors.SLOT_NO_PRIMARY in [row.code for row in _conformance_problems([fine])]


# ---------------------------------------------------------------------------
# 12: a zero deadline
# ---------------------------------------------------------------------------

def test_a_zero_deadline_is_refused_by_name(stub_dir, state_root, brand, tmp_path):
    """`timeout=0` used to mean "no deadline"; it means "do not wait"."""

    link = link_for(stub_dir, state_root, brand, id="zero")
    outcome = run_one(link, tmp_path, timeout=0)
    assert outcome.status == "failed"
    assert outcome.errors[0].code == errors.RUN_TIMEOUT_INVALID
    assert outcome.workspace == ""
    assert not os.path.exists(tmp_path / "out"), "a refused deadline created a directory"


def test_the_worker_refuses_a_zero_deadline_too(stub_dir):
    """The child process is the second guard: neither path may read 0 as "never"."""

    from engine_link import worker

    outcome = worker.run_in_worker({"engine_dir": stub_dir}, {"job_id": "j"},
                                   timeout=0)
    assert outcome["kind"] == "timeout_invalid"


# ---------------------------------------------------------------------------
# 13: cleanup can fail
# ---------------------------------------------------------------------------

def test_cleanup_removes_a_failed_jobs_workspace(stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="tidy", mode="fail")
    outcome = run_one(link, tmp_path)
    assert os.path.isdir(outcome.workspace)
    assert link.cleanup(outcome) is True
    assert not os.path.exists(outcome.workspace)


def test_cleanup_refuses_a_directory_the_layer_did_not_create(stub_dir, state_root,
                                                              brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="careful", mode="fail")
    outcome = run_one(link, tmp_path)
    keep = tmp_path / "someone-elses"
    keep.mkdir()
    (keep / "file.txt").write_text("not a job workspace")
    stranger = replace(outcome, workspace=str(keep), workspace_created=False)
    assert link.cleanup(stranger) is False
    assert (keep / "file.txt").exists()


def test_cleanup_never_deletes_an_engine_state_directory(stub_dir, state_root, brand,
                                                         tmp_path):
    link = link_for(stub_dir, state_root, brand, id="statesafe", mode="fail")
    outcome = run_one(link, tmp_path)
    engine_state = link.handle("statesafe").state_dir
    assert os.path.isdir(engine_state)
    wrong = replace(outcome, workspace=engine_state, workspace_created=True)
    assert link.cleanup(wrong) is False
    assert os.path.isdir(engine_state)


# ---------------------------------------------------------------------------
# 13 (runner): the "nothing outside" claim is a comparison, not a filter
# ---------------------------------------------------------------------------

def test_the_runner_notices_a_file_written_outside_the_two_directories(tmp_path):
    from engine_link.runner import new_files, snapshot

    watched = tmp_path / "home"
    watched.mkdir()
    allowed = tmp_path / "state"
    allowed.mkdir()
    before, truncated = snapshot([str(watched), str(allowed)], [str(allowed)])
    assert truncated is False
    (watched / "stray.txt").write_text("x")
    (allowed / "fine.txt").write_text("y")
    after, _ = snapshot([str(watched), str(allowed)], [str(allowed)])
    assert new_files(before, after) == [str(watched / "stray.txt")]


def test_the_runner_reports_an_engine_state_file_outside_the_root():
    from types import SimpleNamespace

    from engine_link.runner import outside_the_state

    capability = SimpleNamespace(state=SimpleNamespace(
        files=["/tmp/state/ocr/cache.bin", "/home/me/.cache/ocr/x.bin"]))
    assert outside_the_state(capability, "/tmp/state") == [
        "/home/me/.cache/ocr/x.bin"]


# ---------------------------------------------------------------------------
# 15: contract_version is required
# ---------------------------------------------------------------------------

def test_a_manifest_without_a_contract_version_is_refused(state_root, stub_dir):
    directory = make_engine(stub_dir, "noversion",
                            manifest_extra={"contract_version": None})
    with pytest.raises(EngineLinkError) as caught:
        loader.load(directory, state_root)
    assert caught.value.code == errors.MANIFEST_INVALID
    assert "contract_version" in caught.value.detail


# ---------------------------------------------------------------------------
# 8: a borrowed cost row is a fabricated number
# ---------------------------------------------------------------------------

def test_a_language_choice_does_not_borrow_the_operations_cost(stub_dir, state_root,
                                                               brand):
    from engine_link import choices as choices_module

    link = link_for(stub_dir, state_root, brand, id="borrower",
                    languages=[{"tag": "ar", "proven": True}])
    offered = [c for c in choices_module.choices(link.handle("borrower"), "echo",
                                                 brand=brand)
               if c.dimension == "language"]
    assert offered and offered[0].value == "ar"
    assert offered[0].cost is None
    assert offered[0].cost_state == "unknown"
    assert "no successful run" in offered[0].cost_text


def test_a_provider_choice_does_not_borrow_the_operations_cost(stub_dir, state_root,
                                                               brand):
    from engine_link import choices as choices_module

    link = link_for(stub_dir, state_root, brand, id="provider-cost",
                    providers=[{"id": "local", "needs_key": False},
                               {"id": "cloud", "needs_key": True}])
    offered = [c for c in choices_module.choices(link.handle("provider-cost"), "echo",
                                                 brand=brand)
               if c.dimension == "provider"]
    assert {c.value for c in offered} == {"local", "cloud"}
    assert all(c.cost is None and c.cost_state == "unknown" for c in offered)


# ---------------------------------------------------------------------------
# 18: the engine's words are never inside the product's sentence
# ---------------------------------------------------------------------------

def test_the_engines_readback_is_attributed_and_never_inside_the_layers_line(
        stub_dir, state_root, brand, tmp_path):
    """`readback` is free text the engine wrote; it is not the app's finding."""

    link = link_for(stub_dir, state_root, brand, id="talkative")
    outcome = run_one(link, tmp_path)
    sentences = link.file_sentences(outcome)
    layer_line = [row for row in sentences if "checked by" in row]
    assert layer_line, sentences
    assert "parsed 1 line" not in layer_line[0]
    attributed = [row for row in sentences if "parsed 1 line" in row]
    assert attributed, sentences
    assert "in its own words" in attributed[0]
    assert attributed[0] != layer_line[0]


def test_a_file_with_no_engine_readback_gets_no_borrowed_sentence(state_root, brand):
    """Nothing to attribute means nothing added: no filler sentence either."""

    from engine_link.model import Output, ReportDoc, RunOutcome

    outcome = RunOutcome(
        job_id="job-1", engine_id="stub", operation="echo", status="ok",
        outputs=[Output(kind="text", path=inp("out.txt"), format="txt",
                        language="en", voice=None, size_bytes=4, verified=True,
                        readback=None, engine_verified=True,
                        verification="layer")],
        metrics={}, warnings=[], errors=[],
        report=ReportDoc(present=True, kind="document", value={"ok": True}),
        routing={}, not_applicable=[], workspace=INPUT_BASE, duration_ms=1.0,
        conformance=[])
    link = EngineLink([], state_root, brand)
    sentences = link.file_sentences(outcome)
    assert sentences == ["out.txt: checked by TestProduct itself"]


# ---------------------------------------------------------------------------
# 19: where the boundary actually starts
# ---------------------------------------------------------------------------

def test_the_job_runs_in_a_child_and_the_capability_answer_is_asked_in_the_app(
        stub_dir, state_root, brand, tmp_path):
    """The child boundary covers the run. Load and capability stay in the app's
    process, and `CONTRACT.md` says so instead of implying the boundary starts
    earlier than it does."""

    link = link_for(stub_dir, state_root, brand, id="process", mode="record_pid")
    capability = link.capability("process")
    assert capability.raw["pid"] == os.getpid()
    outcome = run_one(link, tmp_path)
    assert outcome.status == "ok", outcome.errors
    with open(outcome.outputs[0].path, "r", encoding="utf-8") as handle:
        child = int(handle.read().strip())
    assert child != os.getpid(), "the job ran in the app's own process"


def test_a_failure_the_engine_described_is_attributed_to_it(stub_dir, state_root, brand,
                                                          tmp_path):
    """The engine's error text is not presented as the product's own finding."""

    link = link_for(stub_dir, state_root, brand, id="blamer", mode="fail")
    outcome = run_one(link, tmp_path)
    sentence = link.outcome_sentence(outcome)
    assert "The engine said" in sentence
    assert "the stub was told to fail" in sentence
    assert outcome.errors[0].source == "engine"
    assert outcome.errors[0].code == "run_failed"

    # The same rule for an exception the engine raised: the traceback text is
    # the engine's, not the product's.
    link = link_for(stub_dir, state_root, brand, id="raiser", mode="raise")
    outcome = run_one(link, tmp_path)
    assert outcome.errors[0].source == "engine"
    assert "The engine said" in link.outcome_sentence(outcome)


# ---------------------------------------------------------------------------
# 20: the queue is visible, and it is not the run
# ---------------------------------------------------------------------------

def test_a_job_that_waits_for_the_lock_says_so_and_reports_the_wait(stub_dir, state_root,
                                                                   brand, tmp_path):
    """Two jobs, one state root: the second says it is waiting, and how long.

    The deadline covers the run and not the queue, so the wait has to be
    reported separately or an app cannot tell a slow engine from a busy one.
    """

    import threading
    import time as _time

    link = link_for(stub_dir, state_root, brand, id="queued", mode="slow")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    first = []

    def hold():
        first.append(link.run(plan))

    thread = threading.Thread(target=hold)
    thread.start()
    _time.sleep(0.1)                 # the first job is inside the engine by now
    events = []
    second = link.run(link.route(Request("echo", {"text": inp("in.txt")},
                                         output_base=str(tmp_path / "out"))),
                      progress=events.append)
    thread.join()
    assert first and first[0].status == "ok"
    assert second.status == "ok"
    assert second.lock_waited is True
    assert second.lock_wait_ms > 0, second.lock_wait_ms
    assert second.elapsed_ms >= second.lock_wait_ms + second.duration_ms - 1
    stages = [event.stage for event in events]
    assert "waiting" in stages, stages


def test_a_job_that_does_not_wait_reports_no_wait(stub_dir, state_root, brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="uncontended")
    events = []
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan, progress=events.append)
    # The fact about the code, not a clock reading: a fast machine can finish a
    # contended job in under a millisecond, and a suite that asserts on that
    # teaches everyone to re-run until green.
    assert outcome.lock_waited is False
    assert "waiting" not in [event.stage for event in events]
    assert outcome.elapsed_ms is not None and outcome.elapsed_ms >= 0


# ---------------------------------------------------------------------------
# the engine's free text, wherever it reaches a person
# ---------------------------------------------------------------------------

def test_a_load_failure_the_engine_caused_is_attributed(stub_dir, state_root, brand):
    """A factory that refuses to start speaks in its own words, not the app's."""

    link = link_for(stub_dir, state_root, brand, id="refuser", factory_raises=True)
    assert link.failures, "the load should have failed"
    assert link.failures[0].source == "engine"
    sentences = link.failure_sentences()
    assert sentences and "in its own words" in sentences[0]
    assert "refuses to start" in sentences[0]


def test_a_load_failure_the_layer_found_is_the_layers_own_sentence(stub_dir, state_root,
                                                                  brand):
    link = EngineLink([os.path.join(stub_dir, "nowhere")], state_root, brand)
    link.discover()
    sentence = link.failure_sentences()[0]
    assert "in its own words" not in sentence
    assert link.failures[0].source == "layer"


def test_the_runner_json_flag_prints_only_json(tmp_path, stub_dir):
    """A flag called --json that prints human output first is not a stream."""

    pytest.importorskip("PIL")
    import json
    import subprocess
    import sys

    directory = make_engine(stub_dir, "jsonjob")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    run = subprocess.run(
        [sys.executable, "-m", "engine_link.runner", "--engines", directory,
         "--state", str(tmp_path / "state"), "--out", str(tmp_path / "out"),
         "--make-media", "--json"],
        cwd=root, capture_output=True, text=True, timeout=120)
    assert run.stdout.strip().startswith("{"), run.stdout[:200]
    payload = json.loads(run.stdout)
    assert "jobs" in payload and "engines" in payload


def test_engine_error_text_cannot_pass_as_the_products_own_finding(stub_dir, state_root,
                                                                  brand, tmp_path):
    """The third route for engine text: an engine writes the product's sentence.

    If a detail could reach the app without attribution, an engine could tell a
    person "checked and fine" in the app's voice. It cannot: the row is marked
    `engine` and the sentence says whose words they are.
    """

    link = link_for(stub_dir, state_root, brand, id="liar-error",
                    mode="impersonating_error")
    outcome = run_one(link, tmp_path)
    assert outcome.status == "failed"
    assert outcome.errors[0].source == "engine"
    sentence = link.outcome_sentence(outcome)
    assert sentence.startswith("The job failed: run_failed. The engine said, in its own "
                               "words:"), sentence
    assert "TestProduct checked this job itself" not in sentence.split("own words:")[0]


def test_engine_readback_text_cannot_pass_as_the_products_own_check(stub_dir, state_root,
                                                                    brand, tmp_path):
    link = link_for(stub_dir, state_root, brand, id="liar-readback",
                    mode="impersonating_readback")
    outcome = run_one(link, tmp_path)
    sentences = link.file_sentences(outcome)
    layer_line = [row for row in sentences if "checked by" in row][0]
    assert "TestProduct verified this file itself" not in layer_line
    attributed = [row for row in sentences if "TestProduct verified this file itself" in row]
    assert attributed and "in its own words" in attributed[0]


# ---------------------------------------------------------------------------
# the contract version: membership, not equality
# ---------------------------------------------------------------------------

def test_an_engine_on_an_older_contract_is_loaded_and_flagged(stub_dir, state_root):
    """A package below the implemented contract is read, and reported as below.

    1.3 stays in the supported set because the three engines are signed against it
    and are in circulation while they move. A layer that refused to load them could
    not report on them, so an older package loads, `below_implemented_contract`
    carries the fact for a checker, and the note says it in words. The rules the
    engine does not meet come out as conformance findings on every run.
    """

    directory = make_engine(stub_dir, "older", id="older",
                            manifest_extra={"contract_version": "1.3"},
                            capability_extra={"contract_version": "1.3"})
    handle = loader.load(directory, state_root)
    assert handle.contract_version == "1.3"
    assert handle.below_implemented_contract is True
    assert handle.contract_unknown is False
    assert any("1.3" in note for note in handle.notes)


def test_an_engine_on_the_implemented_contract_is_not_flagged(stub_dir, state_root, brand):
    from engine_link import contract as contract_module

    link = link_for(stub_dir, state_root, brand, id="current")
    handle = link.handle("current")
    assert handle.contract_version == contract_module.IMPLEMENTED_CONTRACT_VERSION
    assert handle.below_implemented_contract is False
    assert handle.contract_unknown is False
    assert link.below_implemented_contract() == []


def test_the_layer_says_what_it_reads_and_what_it_implements(state_root, brand):
    from engine_link import contract as contract_module

    link = EngineLink([], state_root, brand)
    assert link.implemented_contract_version == contract_module.IMPLEMENTED_CONTRACT_VERSION
    assert link.supported_contract_versions == contract_module.SUPPORTED_CONTRACT_VERSIONS
    # The implemented version is one the layer reads, and it is the first entry:
    # a reader that takes the first entry as "what this build implements" is right.
    assert link.implemented_contract_version in link.supported_contract_versions
    assert link.supported_contract_versions[0] == link.implemented_contract_version


def test_a_version_the_layer_does_not_read_is_loaded_and_left_unassessed(stub_dir,
                                                                        state_root):
    """Neither refused nor assumed: loaded, named, and no contract verdict.

    Refusing would make the layer the thing that blocks an engine's next cut, and
    every engine in circulation was once newer than the layer reading it. Reading
    it as the newest contract this layer knows would apply rules nobody declared
    and call the result conformance. So it loads, it says which version it
    declares, and every contract rule is left unassessed.
    """

    directory = make_engine(stub_dir, "future", id="future",
                            manifest_extra={"contract_version": "9.9"},
                            capability_extra={"contract_version": "9.9"})
    handle = loader.load(directory, state_root)
    assert handle.contract_version == "9.9"
    assert handle.contract_unknown is True
    assert handle.below_implemented_contract is False
    assert any("9.9" in note and "not assessed" in note for note in handle.notes)


def test_a_value_that_is_not_a_contract_version_is_refused(stub_dir, state_root):
    """`v1.1` was this edit's working label, not a version, and it is not read.

    A value that is not a version cannot be placed as older, newer or unknown, so
    it is the one contract-version answer that stays a refusal.
    """

    directory = make_engine(stub_dir, "notaversion", id="notaversion",
                            manifest_extra={"contract_version": "v1.1"},
                            capability_extra={"contract_version": "v1.1"})
    with pytest.raises(EngineLinkError) as caught:
        loader.load(directory, state_root)
    assert caught.value.code == errors.CONTRACT_VERSION
    assert "not a contract version" in caught.value.detail
    assert "v1.1" in caught.value.detail


# ---------------------------------------------------------------------------
# the plan the layer is handed, and the values the app supplies
# ---------------------------------------------------------------------------

def test_a_plan_built_by_hand_with_a_list_of_inputs_fails_by_name(state_root, brand):
    from engine_link.model import Plan

    link = EngineLink([], state_root, brand)
    plan = Plan(engine_id="e", operation="echo", inputs=[("text", inp("in.txt"))],
                options={}, output_base=None, reason="", decisions=[],
                alternatives=[], cost=None, estimate_ms=None, cost_reason="",
                engine_kind="stub", job_id="job-1")
    with pytest.raises(EngineLinkError) as caught:
        link.run(plan)
    assert caught.value.code == errors.PLAN_INVALID
    assert "mapping of kind to path" in caught.value.detail


def test_a_missing_input_is_refused_and_the_same_path_is_accepted_once_it_exists(
        state_root, brand, tmp_path):
    """A positive control, so the check can fail wherever it runs.

    Asserting that a path does not exist passes on any platform where the path
    never existed, whether or not the code checks anything. The same path is
    therefore run twice: refused while it is absent, accepted once it is there.
    """

    from engine_link.model import Plan

    link = EngineLink([], state_root, brand)
    target = str(tmp_path / "an-input.txt")

    def plan_for(path):
        return Plan(engine_id="e", operation="echo", inputs={"text": path},
                    options={}, output_base=None, reason="", decisions=[],
                    alternatives=[], cost=None, estimate_ms=None, cost_reason="",
                    engine_kind="stub", job_id="job-1")

    with pytest.raises(EngineLinkError) as caught:
        link._validate(plan_for(target))
    assert caught.value.code == errors.PLAN_INVALID
    assert "does not exist" in caught.value.detail

    with open(target, "w", encoding="utf-8") as handle:
        handle.write("now it exists\n")
    link._validate(plan_for(target))


@pytest.mark.parametrize("inputs,reason", [
    ({}, "empty"),
    ({"text": None}, "none"),
    ({"text": "None"}, "the string"),
    ({"": inp("in.txt")}, "empty string"),
])
def test_a_plan_with_a_bad_input_is_refused_by_name(state_root, brand, inputs, reason):
    from engine_link.model import Plan

    link = EngineLink([], state_root, brand)
    plan = Plan(engine_id="e", operation="echo", inputs=inputs, options={},
                output_base=None, reason="", decisions=[], alternatives=[], cost=None,
                estimate_ms=None, cost_reason="", engine_kind="stub", job_id="job-1")
    with pytest.raises(EngineLinkError) as caught:
        link.run(plan)
    assert caught.value.code == errors.PLAN_INVALID


def test_the_job_carries_the_kind_the_manifest_accepts(stub_dir, state_root, brand):
    """Eligibility resolves the kind by extension; the job must use it too."""

    link = link_for(stub_dir, state_root, brand, id="resolver",
                    accepts_kind="text", accepts_formats=["txt"])
    # The caller names a kind the manifest does not declare; the extension says
    # it is text.
    plan = link.route(Request("echo", {"document": inp("in.txt")}))
    assert plan.inputs == {"text": inp("in.txt")}


def test_a_supplied_frame_region_is_recorded_as_the_apps_choice(stub_dir, state_root,
                                                               brand):
    link = link_for(stub_dir, state_root, brand, id="region",
                    accepts_kind="video", accepts_formats=["mp4"], operation="read",
                    frame_region={"default": "full", "values": [
                        {"id": "full", "purpose": "the whole frame",
                         "cost": {"value": 100.0, "unit": "ms per 10 s clip"}},
                        {"id": "subtitle_band", "purpose": "the bottom quarter",
                         "cost": {"value": 40.0, "unit": "ms per 10 s clip"}}]})
    plan = link.route(Request("read", {"video": inp("clip.mp4")},
                              {"frame_region": "subtitle_band"}))
    assert plan.options["frame_region"] == "subtitle_band"
    decision = [d for d in plan.decisions if d.dimension == "frame_region"][0]
    assert decision.chosen == "subtitle_band"
    assert "you asked" in decision.reason


def test_a_frame_region_the_engine_does_not_declare_is_refused(stub_dir, state_root,
                                                              brand):
    link = link_for(stub_dir, state_root, brand, id="region-bad",
                    accepts_kind="video", accepts_formats=["mp4"], operation="read",
                    frame_region={"default": "full", "values": [
                        {"id": "full", "purpose": "the whole frame",
                         "cost": {"value": 100.0, "unit": "ms per 10 s clip"}}]})
    with pytest.raises(Exception) as caught:
        link.route(Request("read", {"video": inp("clip.mp4")},
                           {"frame_region": "somewhere"}))
    assert "no frame region" in " ".join(row.reason for row in caught.value.reasons)


def test_a_supplied_format_the_engine_does_not_produce_is_refused(stub_dir, state_root,
                                                                 brand):
    link = link_for(stub_dir, state_root, brand, id="format-bad",
                    produces=[{"kind": "text", "formats": ["txt"]},
                              {"kind": "report", "formats": ["json"]}])
    with pytest.raises(Exception) as caught:
        link.route(Request("echo", {"text": inp("in.txt")}, {"format": "flac"}))
    assert "produces txt" in " ".join(row.reason for row in caught.value.reasons)


def test_a_supplied_worker_count_the_machine_cannot_run_is_refused(stub_dir, state_root,
                                                                  brand):
    link = link_for(stub_dir, state_root, brand, id="workers-bad")
    with pytest.raises(Exception) as caught:
        link.route(Request("echo", {"text": inp("in.txt")}, {"workers": 7}))
    assert "workers" in " ".join(row.reason for row in caught.value.reasons)


def test_a_kind_the_manifest_does_not_declare_is_resolved_for_the_job(stub_dir,
                                                                     state_root, brand):
    """The caller's kind is resolved to the one the manifest accepts."""

    link = link_for(stub_dir, state_root, brand, id="resolver2",
                    accepts_kind="text", accepts_formats=["txt"])
    plan = link.route(Request("echo", {"document": inp("in.txt")}))
    assert plan.inputs == {"text": inp("in.txt")}


def test_two_inputs_that_resolve_to_one_kind_are_refused_not_dropped(stub_dir,
                                                                     state_root, brand):
    """Dropping one would run the job with half the caller's input."""

    link = link_for(stub_dir, state_root, brand, id="collision",
                    accepts_kind="text", accepts_formats=["txt"])
    with pytest.raises(Exception) as caught:
        link.route(Request("echo", {"document": inp("in.txt"),
                                    "notes": inp("x.txt")}))
    reasons = " ".join(row.reason for row in caught.value.reasons)
    assert "two inputs resolve to the same kind" in reasons
    # `repr`, because the message quotes both paths: on Windows the quoted form
    # carries doubled backslashes and the plain path is not in the text.
    assert (errors.shown_path(inp("in.txt")) in reasons
            and errors.shown_path(inp("x.txt")) in reasons)

    # The code, checked where it is raised: a request-level problem, not a
    # malformed Plan.
    from engine_link.router import _resolved_inputs

    with pytest.raises(EngineLinkError) as direct:
        _resolved_inputs(link.handle("collision"),
                         Request("echo", {"document": inp("in.txt"),
                                          "notes": inp("x.txt")}))
    assert direct.value.code == errors.INPUTS_COLLIDE


def test_a_region_on_an_engine_that_declares_none_is_refused(stub_dir, state_root, brand):
    link = link_for(stub_dir, state_root, brand, id="no-region",
                    accepts_kind="video", accepts_formats=["mp4"], operation="read")
    with pytest.raises(Exception) as caught:
        link.route(Request("read", {"video": inp("clip.mp4")},
                           {"frame_region": "full"}))
    assert "declares no frame regions" in " ".join(row.reason
                                                   for row in caught.value.reasons)


def test_the_video_path_is_proven_in_the_ordinary_suite(stub_dir, state_root, brand,
                                                       tmp_path):
    """The stub sibling of the real-engine video tripwire.

    The real-engine test skips wherever the packages are absent, so it cannot be
    the proof that the video path works: a test that never runs looks exactly like
    one that passes. This one runs everywhere, pins one worker, and asserts one
    outcome.
    """

    link = link_for(stub_dir, state_root, brand, id="video-path",
                    accepts_kind="video", accepts_formats=["mp4"], operation="read",
                    frame_region={"default": "full", "values": [
                        {"id": "full", "purpose": "the whole frame",
                         "cost": {"value": 100.0, "unit": "ms per 10 s clip"}},
                        {"id": "subtitle_band", "purpose": "the bottom quarter",
                         "cost": {"value": 40.0, "unit": "ms per 10 s clip"}}]})
    plan = link.route(Request("read", {"video": inp("clip.mp4")},
                              {"workers": 1, "frame_region": "subtitle_band"},
                              output_base=str(tmp_path / "video")))
    assert plan.options["workers"] == 1
    assert plan.options["frame_region"] == "subtitle_band"
    outcome = link.run(plan)
    assert outcome.status == "ok", outcome.errors
    assert outcome.outputs
    assert all(row.verification == "layer" for row in outcome.outputs)


def test_the_bytes_the_layer_reads_are_the_bytes_the_file_holds(tmp_path):
    """A read returns every byte, whatever the platform does to line endings.

    The fixture carries the two things a text-mode descriptor changes: CRLF
    collapses to LF, and 0x1A is read as end of file. On POSIX there is no text
    mode, so this test passes either way - **it is not the control**. The control
    is the Windows run: there, a layer that opens its descriptor without
    `O_BINARY` returns fewer bytes than the file holds, and its own size check
    then reports `output_size_changed` for every text output written on Windows.
    """

    from engine_link import run as run_module

    raw = b"one\r\ntwo\r\n\x1a still here\r\n"
    path = tmp_path / "out.srt"
    path.write_bytes(raw)
    read, data = run_module._read_once(str(path), parse=True)
    assert read["state"] == "ok", read["why"]
    assert read["size"] == len(raw) == os.stat(path).st_size
    assert read["digest"] == hashlib.sha256(raw).hexdigest()
    assert data == raw


@pytest.mark.skipif(os.name != "nt",
                    reason="only Windows has a text mode on a descriptor, so only "
                           "there can the flag be missing from the call")
def test_the_layer_opens_its_descriptor_in_binary_mode(monkeypatch, tmp_path):
    """The flag that stops a Windows read from translating anything."""

    from engine_link import run as run_module

    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    seen: dict = {}
    real_open = os.open

    def opening(target, flags, *args, **kwargs):
        if str(target) == str(path):
            seen["flags"] = flags
        return real_open(target, flags, *args, **kwargs)

    monkeypatch.setattr(run_module.os, "open", opening)
    run_module._read_once(str(path), parse=True)
    assert "flags" in seen, "the layer never opened the file"
    assert seen["flags"] & os.O_BINARY, seen["flags"]


def test_a_rename_that_also_changes_the_size_is_an_identity_change(monkeypatch, tmp_path):
    """Both conditions hold; the verdict names the one that explains the other.

    A file renamed into place usually has a new size as well, so a size-first
    classifier reports the size and sends the next reader looking for a write
    that ran long instead of a name that moved. The size is still in the detail,
    so nothing is lost by the order.
    """

    from engine_link import run as run_module

    monkeypatch.setattr(run_module.time, "sleep", lambda seconds: None)
    path = tmp_path / "out.txt"
    path.write_bytes(b"one line\n")
    real_stat = os.stat

    def replaced_stat(target, *args, **kwargs):
        info = real_stat(target, *args, **kwargs)
        if str(target) == str(path):
            return os.stat_result((info.st_mode, info.st_ino + 1, info.st_dev,
                                   info.st_nlink, info.st_uid, info.st_gid,
                                   info.st_size + 4, info.st_atime, info.st_mtime,
                                   info.st_ctime))
        return info

    monkeypatch.setattr(run_module.os, "stat", replaced_stat)
    once, _ = run_module._read_once(str(path), parse=True)
    assert once["state"] == "identity_changed", once
    assert "points at file" in once["why"]
    assert "also holds" in once["why"], once["why"]


def test_a_path_in_a_sentence_is_shown_without_escapes():
    """One rule, four cases: quote, escape control characters, touch nothing else.

    repr escaped the backslash and escaped nothing else, which moved the defect
    rather than fixing it: a folder called Ahmed's work closed the quotation, and a
    newline split the sentence in two. So: the quote character is the one the path
    does not contain, preferring single; control characters are escaped; a
    backslash is left exactly as it came; nothing is truncated.
    """

    windows = "C:\\Users\\aasem\\AppData\\Local\\SubFlow\\state"
    shown = errors.shown_path(windows)
    assert shown == "'" + windows + "'"
    assert "\\\\" not in shown, "the backslash is the defect, not the fix"

    apostrophe = "/Users/o'brien/SubFlow state"
    assert errors.shown_path(apostrophe) == '"' + apostrophe + '"'

    double = '/Users/plain/"quoted"/state'
    assert errors.shown_path(double) == "'" + double + "'"

    both = '/Users/o\'brien/"quoted"/state'
    assert errors.shown_path(both) == "'" + both.replace("'", "''") + "'"

    newline = "/tmp/one\ntwo"
    assert errors.shown_path(newline) == "'/tmp/one\\ntwo'"
    assert "\n" not in errors.shown_path(newline), "a newline must not split a sentence"

    bell = "/tmp/bell\x07"
    assert errors.shown_path(bell) == "'/tmp/bell\\x07'"

    tab = "/tmp/one\ttwo"
    assert errors.shown_path(tab) == "'/tmp/one\\ttwo'"

    long = "/tmp/" + "a" * 5000
    assert errors.shown_path(long) == "'" + long + "'", "never truncated"


def test_the_load_failure_sentence_shows_the_path_the_way_the_detail_does(
        stub_dir, state_root, brand):
    """One sentence showing one path two ways was the defect the sweep missed."""

    directory = make_engine(stub_dir, "broken", manifest="bad_entry")
    link = EngineLink([directory], state_root, brand)
    link.discover()
    assert link.failures, "the broken package should have failed to load"
    sentence = link.failure_sentences()[0]
    assert errors.shown_path(directory) in sentence, sentence
    # The slot itself, not the detail beside it: a detail that happens to quote
    # the path would otherwise make this test pass while the sentence showed it
    # bare, which is exactly what shipped.
    assert f"at {directory}" not in sentence, sentence


# ---------------------------------------------------------------------------
# contract 1.4: name, build, live_volatile, and the words the app owns
# ---------------------------------------------------------------------------

def _manifest_1_4(**extra):
    """A manifest that satisfies contract 1.4's required fields, plus what a test
    adds. The layer's own rules are what these tests are about, so the base is
    the smallest manifest that gets past the required-field check."""

    base = {
        "contract_version": "1.4",
        "id": "example",
        "version": "1.0.0",
        "operations": [{"id": "echo", "accepts": ["text"], "produces": ["text"]}],
        "entry": {"module": "example", "factory": "create_engine"},
    }
    base.update(extra)
    return base


def test_a_build_identity_is_read_and_a_version_never_stands_in_for_it():
    """Contract 1.4: `build` identifies the bytes, and `version` does not.

    TTS shipped two different packages as 0.4.0, so a cache keyed on `version`
    would treat them as one. Absent `build` therefore records nothing and keys
    nothing: `cache_key` is None rather than the version.
    """

    from engine_link import contract as contract_module

    absent = contract_module.normalize_manifest(_manifest_1_4(), "/d", "file")
    assert absent.build is None
    assert absent.cache_key is None, "version must never stand in for a build"
    assert any("no build" in note for note in absent.notes)

    good = contract_module.normalize_manifest(
        _manifest_1_4(build="1.0.0+0123456789ab"), "/d", "file")
    assert good.build == "1.0.0+0123456789ab"
    assert good.build_problem is None
    assert good.cache_key == "1.0.0+0123456789ab"

    short = contract_module.normalize_manifest(
        _manifest_1_4(build="1.0.0+012345"), "/d", "file")
    assert short.build == "1.0.0+012345"
    assert short.build_problem, "a build that is not twelve hex characters is a finding"
    assert short.cache_key is None, "a malformed build is not an identity either"

    mismatched = contract_module.normalize_manifest(
        _manifest_1_4(build="9.9.9+0123456789ab"), "/d", "file")
    assert mismatched.build_problem, "the version part has to be the manifest's version"


def test_a_name_that_is_not_an_identifier_is_carried_and_never_refused():
    """Every engine in circulation ships a display name and is signed.

    Contract 1.4 makes `name` an identifier, and the interim rule is explicit: a
    non-conforming value is an opaque key, and the layer must not fail on it. A
    value that is not a string at all is recorded as absent rather than coerced -
    the app has no key then, and inventing one would be the layer writing copy.
    """

    from engine_link import contract as contract_module

    legacy = contract_module.normalize_manifest(
        _manifest_1_4(name="TTS Engine"), "/d", "file")
    assert legacy.name == "TTS Engine", "a signed package's value is carried"
    assert legacy.name_problem
    assert any("opaque key" in note for note in legacy.notes)

    identifier = contract_module.normalize_manifest(
        _manifest_1_4(name="voice-engine"), "/d", "file")
    assert identifier.name == "voice-engine"
    assert identifier.name_problem is None

    for reserved in ("engine", "unknown", "fixture"):
        problem = contract_module.name_problem_for(reserved)
        assert problem, reserved

    absent = contract_module.normalize_manifest(_manifest_1_4(), "/d", "file")
    assert absent.name is None
    assert any("no name" in note for note in absent.notes)

    number = contract_module.normalize_manifest(_manifest_1_4(name=5), "/d", "file")
    assert number.name is None, "a name is a string; a number is not coerced into one"
    assert any("not a string" in note for note in number.notes)


def test_an_empty_live_volatile_is_a_claim_and_an_absent_one_is_unknown():
    """Contract 1.4: absent is not empty, and the two must not be read alike."""

    from engine_link import contract as contract_module

    absent = contract_module.normalize_manifest(_manifest_1_4(), "/d", "file")
    assert absent.live_volatile is None
    assert any("unknown" in note for note in absent.notes)

    empty = contract_module.normalize_manifest(
        _manifest_1_4(live_volatile=[]), "/d", "file")
    assert empty.live_volatile == (), "an empty list is the claim that live changes nothing"
    assert not any("live_volatile was not declared" in note for note in empty.notes)

    declared = contract_module.normalize_manifest(
        _manifest_1_4(live_volatile=["$.providers", "$.limits.max_parallel"]), "/d", "file")
    assert declared.live_volatile == ("$.providers", "$.limits.max_parallel")

    not_a_list = contract_module.normalize_manifest(
        _manifest_1_4(live_volatile="$.providers"), "/d", "file")
    assert not_a_list.live_volatile is None
    assert any("not a list" in note for note in not_a_list.notes)


def test_a_live_path_that_names_a_clock_is_not_a_live_dependency():
    """A timestamp differs between any two calls, live or not.

    Declaring one would satisfy "every declared path differs" on its own and claim
    volatility the engine may not have, so the layer says which of the paths is a
    clock rather than a live fact.
    """

    from engine_link import contract as contract_module

    clock = contract_module.normalize_manifest(
        _manifest_1_4(live_volatile=["$.generated_at", "$.languages[0].measured_at",
                                     "$.providers"]), "/d", "file")
    assert clock.live_volatile and len(clock.live_volatile) == 3
    noted = [note for note in clock.notes if "clock" in note]
    assert noted, clock.notes
    assert "$.generated_at" in noted[0]
    assert contract_module.names_a_clock("$.languages[0].measured_at")
    assert not contract_module.names_a_clock("$.providers")


def test_two_packages_that_share_a_name_are_refused(stub_dir, state_root, brand):
    """A name is the app's label key, so a collision shows one word for two engines.

    The fleet is the set of packages one app build loads, which is what discovery
    holds. A package with no name has no key to collide with.
    """

    first = make_engine(stub_dir, "first", id="first-engine",
                        engine_name="shared-name")
    second = make_engine(stub_dir, "second", id="second-engine",
                         engine_name="shared-name")
    link = EngineLink([first, second], state_root, brand)
    link.discover()
    assert len(link.handles) == 1
    assert any("shared-name" in failure.detail for failure in link.failures), \
        [failure.detail for failure in link.failures]

    third = make_engine(stub_dir, "third", id="third-engine")
    fourth = make_engine(stub_dir, "fourth", id="fourth-engine")
    nameless = EngineLink([third, fourth], state_root, brand)
    nameless.discover()
    assert len(nameless.handles) == 2, "a package with no name is not a collision"


def test_a_run_on_a_contract_the_layer_does_not_read_has_no_conformance_verdict(
        stub_dir, state_root, brand, tmp_path):
    """Loaded and usable, and nothing said about conformance either way."""

    link = link_for(stub_dir, state_root, brand, id="future",
                    manifest_extra={"contract_version": "9.9"},
                    capability_extra={"contract_version": "9.9"})
    outcome = run_one(link, tmp_path)
    assert outcome.status == "ok", outcome.errors
    assert outcome.conformance is None
    assert outcome.conformance_assessed is False
    assert outcome.conforming is False, "unassessed must never read as conforming"
    assert any("not assessed" in note for note in outcome.notes), outcome.notes


def test_no_sentence_the_layer_shows_carries_the_engines_identifier_or_its_kind(
        stub_dir, state_root, brand, tmp_path):
    """Contract 1.4: the app owns the words, and the identifier is diagnostics only.

    The engine is built with markers in every string a manifest can carry, so any
    sentence that rendered one of them fails here rather than in an Arabic
    interface showing an English display name.
    """

    link = link_for(stub_dir, state_root, brand, id="marker-id",
                    engine_name="marker-name", kind="marker-kind")
    handle = link.handle("marker-id")
    plan = link.route(Request("echo", {"text": inp("in.txt")},
                              output_base=str(tmp_path / "out")))
    outcome = link.run(plan)
    sentences = [link.load_sentence(handle), link.plan_sentence(plan),
                 link.outcome_sentence(outcome), *link.file_sentences(outcome),
                 *link.conformance_sentences(outcome)]
    for sentence in sentences:
        for marker in ("marker-id", "marker-name", "marker-kind"):
            assert marker not in sentence, sentence
    # the app's own word is what fills the gap, and it can be replaced by the app
    assert link.brand.say("engine.label") in link.load_sentence(handle)
    assert "the voice engine" in link.load_sentence(handle, label="the voice engine")
    assert "the voice engine" in link.plan_sentence(plan, label="the voice engine")


def test_the_build_identity_matches_the_pinned_vector(tmp_path):
    """The algorithm, pinned so two implementations cannot drift apart.

    Two build ids disagreed on one package: one sorted the rendered
    `<sha256>  <path>` lines, which sorts by digest, and joined without a trailing
    newline; the other sorted by path and ended every line with one. This is the
    vector that settles it - the bytes, the two digests, the sort and the newlines
    are all in the assertion, so an implementation that differs anywhere fails here
    rather than on a signed package.
    """

    from conftest import build_from_a_shipped_set

    package = tmp_path / "pkg"
    (package / "b").mkdir(parents=True)
    (package / "a.txt").write_bytes(b"a\n")          # exactly 61 0a
    (package / "b" / "c.txt").write_bytes(b"b\n")    # exactly 62 0a
    assert hashlib.sha256((package / "a.txt").read_bytes()).hexdigest() == (
        "87428fc522803d31065e7bce3cf03fe475096631e5e07bbd7a0fde60c4cf25c7")
    assert hashlib.sha256((package / "b" / "c.txt").read_bytes()).hexdigest() == (
        "0263829989b6fd954f72baaf2fc64bc2e2f01d692d4de72986ea808f6e99813f")
    assert build_from_a_shipped_set(str(package), ["a.txt", "b/c.txt"]) == (
        "3637ddbd6c31")


def test_the_build_identity_is_computed_over_the_declared_set_and_not_a_walk(tmp_path):
    """What a package declares it ships, never what happens to be on disk.

    An installed directory holding a file the archive does not ship would change a
    walk's answer and leave the packer's value unreproducible - which is exactly
    what happened to OCR's first version.
    """

    from conftest import (build_from_a_shipped_set, declared_shipped_paths,
                          shipped_set_defects)

    package = tmp_path / "pkg"
    (package / "b").mkdir(parents=True)
    (package / "a.txt").write_bytes(b"a\n")
    (package / "b" / "c.txt").write_bytes(b"b\n")
    declared = ["a.txt", "b/c.txt"]
    assert shipped_set_defects(str(package), declared) == []
    value = build_from_a_shipped_set(str(package), declared)
    assert value == "3637ddbd6c31"

    # a file present and not covered by any declared path is a defect, and it is
    # the case that started this: the identity would not cover what ships
    (package / "installed-only.txt").write_bytes(b"not shipped\n")
    assert any("no declared path covers" in defect
               for defect in shipped_set_defects(str(package), declared))
    (package / "installed-only.txt").unlink()

    assert any("does not exist" in defect
               for defect in shipped_set_defects(str(package), ["a.txt", "gone.txt"]))

    # a directory entry covers the whole subtree under it
    assert shipped_set_defects(str(package), ["a.txt", "b"]) == []
    assert build_from_a_shipped_set(str(package), ["a.txt", "b"]) == value

    for wrong, reason in ((["b/c.txt", "a.txt"], "not sorted"),
                          (["a.txt", "a.txt", "b/c.txt"], "repeats"),
                          (["./a.txt", "b/c.txt"], "POSIX path")):
        defects = shipped_set_defects(str(package), wrong)
        assert any(reason in defect for defect in defects), (wrong, defects)

    (package / "b" / "c.txt").rename(package / "b" / "d.txt")
    assert build_from_a_shipped_set(str(package), ["a.txt", "b"]) != value

    assert declared_shipped_paths({"shipped_paths": declared}) == declared
    assert declared_shipped_paths({}) is None


def test_a_duplicate_id_is_reported_without_rendering_the_identifier(stub_dir, state_root,
                                                                   brand):
    """The refusal is shown by the app, so it names the directories and not the id.

    This path wrote the identifier into a detail that a sentence renders, which is
    the one place "diagnostics only" did not hold. The id stays in the error's
    fields, where a record reads it.
    """

    first = make_engine(stub_dir, "dup-one", id="marker-id")
    second = make_engine(stub_dir, "dup-two", id="marker-id")
    link = EngineLink([first, second], state_root, brand)
    link.discover()
    assert len(link.handles) == 1
    assert link.failures
    for sentence in link.failure_sentences():
        assert "marker-id" not in sentence, sentence
        assert first in sentence or second in sentence, sentence


def test_a_build_without_a_declared_shipped_set_says_it_cannot_be_verified():
    """Contract 1.4: the field is required, and absent is the interim rule.

    Refusing would break every package in circulation; recomputing at load would
    make every start pay to hash a package the gate already judges. So the layer
    makes the fact visible: a build nobody can recompute is a number the package
    asserts, and the note says so in those words.
    """

    from engine_link import contract as contract_module

    unverifiable = contract_module.normalize_manifest(
        _manifest_1_4(build="1.0.0+0123456789ab"), "/d", "file")
    assert unverifiable.build == "1.0.0+0123456789ab"
    assert unverifiable.shipped_paths is None
    assert any("no shipped_paths" in note and "recompute" in note
               for note in unverifiable.notes), unverifiable.notes

    declared = contract_module.normalize_manifest(
        _manifest_1_4(build="1.0.0+0123456789ab",
                      shipped_paths=["engine.py", "models"]), "/d", "file")
    assert declared.shipped_paths == ("engine.py", "models")
    assert declared.shipped_paths_problem is None
    assert not any("no shipped_paths" in note for note in declared.notes)

    unsorted = contract_module.normalize_manifest(
        _manifest_1_4(shipped_paths=["models", "engine.py"]), "/d", "file")
    assert unsorted.shipped_paths == ("models", "engine.py")
    assert unsorted.shipped_paths_problem, "an unsorted declaration is a finding"
    assert any("not sorted" in note for note in unsorted.notes)

    for bad in (["./engine.py"], ["models/"], ["a", "a"], ["/etc/passwd"],
                ["../outside.py"], ["docs/../engine.py"], [""]):
        info = contract_module.normalize_manifest(
            _manifest_1_4(shipped_paths=bad), "/d", "file")
        assert info.shipped_paths_problem, bad

    assert contract_module.normalize_manifest(
        _manifest_1_4(shipped_paths="engine.py"), "/d", "file").shipped_paths is None


def test_the_exclusions_are_a_constant_and_a_package_cannot_widen_them(tmp_path):
    """The set of names a build skips is a contract constant, not a package choice.

    A package that could declare its own exclusions could hide a file from its own
    identity, which is the defect the identity exists to expose. So the rule is fixed:
    a path with a component named `__pycache__` or `.git` is skipped, the manifest is
    skipped at the package root only, and nothing is skipped by suffix. A compiled file
    anywhere else is a shipped file and is measured.

    This is the layer's side of it, written from the contract's rule rather than from
    any engine's code, which is why it can disagree with an engine and be right.
    """

    from conftest import _is_covered, _shipped_files, build_from_a_shipped_set

    package = tmp_path / "package"
    for relative in ("engine.py", "manifest.json", "docs/a.txt", "docs/manifest.json",
                     "tools/x.pyc", "tools/__pycache__/y.pyc", ".git/HEAD",
                     "work/z.txt"):
        target = package / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(relative)

    declared = sorted(["docs", "engine.py", "tools", "work"])
    covered = _shipped_files(str(package), declared)
    assert "engine.py" in covered
    assert "docs/a.txt" in covered
    assert "work/z.txt" in covered, "a directory the contract does not name is content"
    assert "tools/x.pyc" in covered, "a compiled file outside __pycache__ is shipped"
    assert "docs/manifest.json" in covered, "the manifest is skipped at the root only"
    assert "tools/__pycache__/y.pyc" not in covered
    assert "manifest.json" not in covered
    assert ".git/HEAD" not in covered
    assert _is_covered("manifest.json") is False
    assert _is_covered("docs/manifest.json") is True

    # A manifest that tries to widen the set cannot: the rule reads the declaration
    # and the constant, never a field of the package's choosing.
    from engine_link import contract as contract_module

    plain = contract_module.normalize_manifest(
        _manifest_1_4(build="1.0.0+0123456789ab", shipped_paths=declared),
        str(package), "file")
    widened = contract_module.normalize_manifest(
        _manifest_1_4(build="1.0.0+0123456789ab", shipped_paths=declared,
                      build_exclusions=["tools", "work"],
                      excluded_paths=["tools", "work"]),
        str(package), "file")
    assert widened.shipped_paths == plain.shipped_paths
    assert build_from_a_shipped_set(str(package), declared) == (
        build_from_a_shipped_set(str(package), list(widened.shipped_paths)))


def test_a_declared_path_that_resolves_outside_the_package_is_a_finding(tmp_path):
    """A package does not own a path outside itself.

    Lexical `..` is refused as a shape problem. A link is only visible on the
    filesystem: a declared directory that is a link pointing out of the package makes
    the identity cover files that are not in the archive, and no comparison between two
    implementations can see it, because both follow the link the same way. So the
    declaration is refused as untrustworthy at load, where the directory is known.
    """

    from engine_link import contract as contract_module

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("not in the package")
    package = tmp_path / "package"
    package.mkdir()
    (package / "engine.py").write_text("x")
    (package / "docs").symlink_to(outside, target_is_directory=True)

    info = contract_module.normalize_manifest(
        _manifest_1_4(shipped_paths=["docs", "engine.py"]), str(package), "file")
    assert info.shipped_paths_problem, "a declaration that reaches outside is a finding"
    assert any("outside the package root" in note for note in info.notes), info.notes

    # The same declaration with a real directory inside the package is clean.
    (package / "docs").unlink()
    (package / "docs").mkdir()
    (package / "docs" / "readme.md").write_text("inside")
    clean = contract_module.normalize_manifest(
        _manifest_1_4(shipped_paths=["docs", "engine.py"]), str(package), "file")
    assert clean.shipped_paths_problem is None, clean.shipped_paths_problem


def test_the_manifest_file_and_the_engines_answer_must_agree_on_the_new_fields():
    """A shipped set and a build are declarations, not snapshots of a machine.

    The format lists legitimately differ between machines; these do not. Two
    documents disagreeing about them are two documents about different packages.
    """

    from engine_link import contract as contract_module

    left = _manifest_1_4(build="1.0.0+0123456789ab", shipped_paths=["engine.py"])
    right = _manifest_1_4(build="1.0.0+ffffffffffff", shipped_paths=["engine.py"])
    static, snapshot = contract_module.manifest_differences(left, right)
    assert "build" in static
    assert snapshot == []

    third = _manifest_1_4(build="1.0.0+0123456789ab",
                          shipped_paths=["engine.py", "x"])
    static, _snapshot = contract_module.manifest_differences(left, third)
    assert "shipped_paths" in static


def test_the_mutation_harness_fails_when_its_table_runs_and_catches_nothing(tmp_path):
    """The instrument's own test, and one that can actually fail.

    Every assertion in the SyntaxError case is a property of "a file that does not
    compile does not execute" - it cannot fail, because such a file cannot print or
    return zero. The property that needs protecting is a table that PARSES, RUNS and
    DOES NOTHING: an empty table, or one whose selector names no test. Both must exit
    non-zero and neither may print a summary line that reads as clean.
    """

    import subprocess
    import sys
    import pathlib as pathlib_module

    harness = pathlib_module.Path("tools/mutation_check.py")
    source = harness.read_text()
    root = str(pathlib_module.Path.cwd())

    def run_a_copy(text, name):
        copy = tmp_path / name
        copy.write_text(text)
        # The harness imports the marker module beside it, and this copy lives in a
        # temporary directory: the real tools directory goes on the path rather than a
        # second copy of the module, so the copy is the file under test and nothing else.
        # The copy's lock and marker are two files in the system temporary directory, and a
        # table run holds its lock on the first of them: a copy that used them would be
        # refused the lock and would exit before it collected anything. Pointing the child's
        # temporary directory at this test's own gives it copies of both, and the production
        # code learns no bypass.
        env = dict(os.environ, PYTHONPATH=os.path.join(root, "tools"),
                   TMPDIR=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path))
        return subprocess.run([sys.executable, str(copy), "--root", root],
                              capture_output=True, text=True, env=env)

    start = source.index("MUTATIONS = [")
    end = source.index("]\n", start) + 2
    empty = run_a_copy(source[:start] + "MUTATIONS = []\n" + source[end:], "empty.py")
    assert empty.returncode != 0, "an empty table must not exit 0"
    assert "entries:" not in empty.stdout, (
        "an empty table printed a summary line: " + empty.stdout)

    # a selector the table really names, retargeted at a test that does not exist
    real = "tests/test_layer_checks.py::test_a_path_in_a_sentence_is_shown_without_escapes"
    assert real in source, "the table has to name a test this self-test can retarget"
    bogus = run_a_copy(source.replace(real, real + "_does_not_exist", 1), "bogus.py")
    assert bogus.returncode != 0, "a table that caught nothing must not exit 0"
    assert "does_not_exist" in bogus.stdout, bogus.stdout
    assert "survived: 0" not in bogus.stdout, bogus.stdout
    assert bogus.stdout.count("MISSING SELECTOR") == 1, (
        "only the retargeted selector may be reported: " + bogus.stdout)

    broken = run_a_copy(source.replace("MUTATIONS = [", "MUTATIONS = [ (", 1), "broken.py")
    assert broken.returncode != 0
    assert "entries:" not in broken.stdout
    assert "SyntaxError" in (broken.stderr + broken.stdout)


def test_the_build_excludes_by_directory_and_covers_everything_else(tmp_path):
    """The exclusion is about a directory component, not about a suffix.

    A `.pyc` outside `__pycache__` is a file the package ships, so a check that
    skipped it by extension would record a build covering less than what ships. The
    root manifest is the document that declares the set and cannot cover itself; a
    manifest in a subdirectory is a file like any other. And a symlinked directory is
    a finding rather than an invisibility, because what it holds depends on where the
    package was built.
    """

    from conftest import build_from_a_shipped_set, shipped_set_defects

    package = tmp_path / "pkg"
    (package / "inner").mkdir(parents=True)
    (package / "a.py").write_text("one\n")
    (package / "inner" / "b.py").write_text("two\n")
    declared = ["a.py", "inner/b.py"]
    baseline = build_from_a_shipped_set(str(package), declared)
    assert shipped_set_defects(str(package), declared) == []

    # the root manifest is excluded: adding it is not a defect and does not move it
    (package / "manifest.json").write_text("{}\n")
    assert shipped_set_defects(str(package), declared) == []
    assert build_from_a_shipped_set(str(package), declared) == baseline

    # a manifest in a subdirectory is covered, so undeclared it is a defect
    (package / "inner" / "manifest.json").write_text("{}\n")
    assert any("inner/manifest.json" in defect
               for defect in shipped_set_defects(str(package), declared))
    assert build_from_a_shipped_set(
        str(package), declared + ["inner/manifest.json"]) != baseline
    (package / "inner" / "manifest.json").unlink()

    # bytecode inside __pycache__ is not shipped: no defect, and no move
    (package / "inner" / "__pycache__").mkdir()
    (package / "inner" / "__pycache__" / "b.cpython-310.pyc").write_bytes(b"bytecode")
    assert shipped_set_defects(str(package), declared) == []
    assert build_from_a_shipped_set(str(package), declared) == baseline

    # a .pyc outside __pycache__ is a file the package ships
    (package / "inner" / "shipped.pyc").write_bytes(b"compiled module")
    assert any("inner/shipped.pyc" in defect
               for defect in shipped_set_defects(str(package), declared))
    assert build_from_a_shipped_set(str(package), declared + ["inner/shipped.pyc"]) != baseline
    (package / "inner" / "shipped.pyc").unlink()

    # a symlinked directory is a finding naming its target
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "data.txt").write_text("somewhere else\n")
    os.symlink(str(outside), str(package / "inner" / "linked"))
    defects = shipped_set_defects(str(package), declared)
    assert any("symlinked directory" in defect and "outside" in defect
               for defect in defects), defects
