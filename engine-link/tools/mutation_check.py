"""Break the layer on purpose and prove the tests notice.

The team's rule is that green means mutation-checked, not just passing: a test
that cannot fail is not a test. Each entry below changes one decision in the
layer and names the test that must go red. Run it after any change to the
layer's rules.

    python tools/mutation_check.py
"""

import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV = dict(os.environ)
# A mutated module and the module it replaced can differ by nothing but the
# text, and Python's cached bytecode is keyed on size and whole-second mtime: a
# restore followed by the next edit inside the same second, with the same size,
# leaves a `.pyc` from the previous mutation in place and the run then tests the
# wrong source. Clearing the caches and not writing new ones removes the guess.
ENV["PYTHONDONTWRITEBYTECODE"] = "1"


def _forget_bytecode():
    for cache in ROOT.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)

# Not listed, and why: "the contract version is compared for equality again"
# (`in SUPPORTED_CONTRACT_VERSIONS` -> `== IMPLEMENTED_CONTRACT_VERSION`). With one
# measured version in the tuple the two predicates are the same function, so no
# test can tell them apart. It becomes testable the moment a second version is
# added, and that is the point at which it belongs here.
MUTATIONS = [
    ("the engine's own verified claim is believed",
     'engine_link/run.py',
     '            size_bytes=claimed, verified=(verification == "layer"),',
     '            size_bytes=claimed, verified=engine_verified,',
     'tests/test_trust_boundary.py::test_a_convincing_dictionary_does_not_make_a_garbage_file_verified'),
    ("an output outside the workspace is accepted",
     'engine_link/run.py',
     '        elif not inside:',
     '        elif False:',
     'tests/test_trust_boundary.py::test_an_output_outside_the_working_directory_is_refused'),
    ("a result document written before the job is accepted",
     'engine_link/run.py',
     '        if info.st_mtime < started - 2.0:',
     '        if False:',
     'tests/test_trust_boundary.py::test_a_result_document_written_before_the_job_is_not_this_jobs_document'),
    ("the deadline is not enforced",
     'engine_link/worker.py',
     '            if deadline is not None and time.monotonic() > deadline:',
     '            if False:',
     'tests/test_trust_boundary.py::test_the_layer_enforces_its_own_deadline'),
    # Cancellation has two independent guards (the worker turns a result that
    # arrived after the cancel into `cancelled`, and `interpret` checks the flag
    # again). A single-line mutation cannot remove both, so it is not listed
    # here; `test_a_cancellation_the_engine_ignores_is_still_a_cancellation`
    # covers the behaviour and the pair is what makes it hold.
    ("a malformed result escapes as a traceback (both guards off)",
     ['engine_link/run.py', 'engine_link/run.py'],
     ['    except Exception as exc:                    # a malformed result is a failure',
      '    shape = _shape_problems(result)'],
     ['    except ZeroDivisionError as exc:', '    shape = []'],
     'tests/test_trust_boundary.py::test_a_malformed_result_is_a_failure_not_a_traceback'),
    ("outputs of a failed job are called results",
     'engine_link/run.py',
     '            if row.verification == "layer":\n                row.verification = "partial"',
     '            if False:\n                row.verification = "partial"',
     'tests/test_run.py::test_a_cancelled_job_is_never_a_success_however_many_files_it_left'),
    ("a cost with no samples is called current",
     'engine_link/contract.py',
     '    if samples is None:\n        return "unknown", "no_samples"',
     '    if False:\n        return "unknown", "no_samples"',
     'tests/test_trust_boundary.py::test_a_cost_without_evidence_is_not_current'),
    ("two jobs may run at once",
     'engine_link/link.py',
     '        with state.lock(self.state_root, on_wait=announce_wait, report=mechanism):',
     '        if True:',
     'tests/test_trust_boundary.py::test_two_jobs_do_not_run_at_the_same_time'),
    ("a changed engine package is run anyway",
     'engine_link/link.py',
     '        if handle.fingerprint and handle.fingerprint != loader.fingerprint(handle.directory):',
     '        if False:',
     'tests/test_trust_boundary.py::test_an_engine_that_changes_after_loading_is_refused'),
    ("a slot with no primary passes the slot rule",
     'engine_link/run.py',
     '        if not primaries:',
     '        if False:',
     'tests/test_trust_boundary.py::test_a_slot_with_no_primary_is_a_conformance_finding'),
    ("a reported finding is read as a pass",
     'engine_link/model.py',
     '        if self.status != "ok" or self.conformance is None:\n            return False\n        return not self.conformance',
     '        return True',
     'tests/test_trust_boundary.py::test_a_slot_with_no_primary_is_a_conformance_finding'),
    ("the conformance finding is never said in words",
     'engine_link/link.py',
     '            if extra and extra not in sentence:',
     '            if False:',
     'tests/test_trust_boundary.py::test_a_slot_with_no_primary_is_a_conformance_finding'),
    ("an output with no kind skips the contract check",
     'engine_link/run.py',
     '        if not output.kind:',
     '        if False:',
     'tests/test_layer_checks.py::test_a_missing_kind_is_a_contract_finding_not_a_skip'),
    ("a truthy non-boolean primary is read as a marker",
     'engine_link/run.py',
     '    return None, (f"primary is {value!r}, a {type(value).__name__}, not a JSON "\n                  f"boolean; contract 1.2 requires true or false")',
     '    return bool(value), None',
     'tests/test_layer_checks.py::test_a_primary_that_is_not_a_boolean_is_a_type_finding'),
    ("the fingerprint is by size and date again",
     'engine_link/loader.py',
     '            digest.update(_file_digest(full).encode("ascii"))',
     '            digest.update(str(os.stat(full).st_size).encode("ascii"))',
     'tests/test_layer_checks.py::test_the_fingerprint_is_over_content_not_size_and_date'),
    ("a zero deadline means no deadline",
     'engine_link/run.py',
     '    if refusal:',
     '    if False:',
     'tests/test_layer_checks.py::test_a_zero_deadline_is_refused_by_name'),
    ("cleanup deletes a directory it did not create",
     'engine_link/link.py',
     '        if not outcome.workspace_created:',
     '        if False:',
     'tests/test_layer_checks.py::test_cleanup_refuses_a_directory_the_layer_did_not_create'),
    ("the engine's job identity is used",
     'engine_link/run.py',
     '    return RunOutcome(\n        job_id=plan.job_id,\n        engine_id=plan.engine_id,',
     '    return RunOutcome(\n        job_id=str(result.get("job_id") or plan.job_id),\n        engine_id=plan.engine_id,',
     'tests/test_layer_checks.py::test_the_record_uses_the_layers_job_not_the_engines'),
    ("a malformed live capability answer escapes",
     'engine_link/loader.py',
     '            except Exception as exc:          # EngineLinkError included',
     '            except EngineLinkError as exc:',
     'tests/test_layer_checks.py::test_a_live_capability_answer_the_layer_cannot_read_falls_back'),
    ("a provider is chosen even when every one needs a key",
     'engine_link/router.py',
     '            chosen = None',
     '            chosen = providers[0].get("id")',
     'tests/test_router.py::test_a_provider_that_always_needs_a_key_is_never_chosen'),
    ("the engine's readback is shown as the layer's own finding",
     'engine_link/link.py',
     '                out.append(brand.say("job.file.layer", name=name))\n                if output.readback:\n                    out.append(brand.say("job.file.readback", name=name,\n                                         detail=output.readback))',
     '                out.append(brand.say("job.file.readback", name=name,\n                                     detail=output.readback or ""))',
     'tests/test_layer_checks.py::test_the_engines_readback_is_attributed_and_never_inside_the_layers_line'),
    ("the fingerprint is taken after the import",
     'engine_link/loader.py',
     '    digest_before = fingerprint(path)',
     '    digest_before = ""',
     'tests/test_layer_checks.py::test_an_engine_that_writes_while_it_is_being_built_is_caught'),
    ("the engine's error text is shown as the product's finding",
     'engine_link/run.py',
     '                                   str(row.get("detail") or ""), source="engine")',
     '                                   str(row.get("detail") or ""), source="layer")',
     'tests/test_layer_checks.py::test_a_failure_the_engine_described_is_attributed_to_it'),
    ("an exception the engine raised is shown as the layer's own finding",
     'engine_link/run.py',
     '                               source=("engine" if code == errors.RUN_RAISED\n                                       else "layer"))],',
     '                               source="layer")],',
     'tests/test_layer_checks.py::test_a_failure_the_engine_described_is_attributed_to_it'),
    ("a job queued behind another one says nothing while it waits",
     'engine_link/link.py',
     '        with state.lock(self.state_root, on_wait=announce_wait, report=mechanism):',
     '        with state.lock(self.state_root, report=mechanism):',
     'tests/test_layer_checks.py::test_a_job_that_waits_for_the_lock_says_so_and_reports_the_wait'),
    ("a missing file index is read as an index",
     'engine_link/run.py',
     '    return (device, inode) if device and inode else None',
     '    return (device, inode)',
     'tests/test_layer_checks.py::test_a_name_is_rechecked_by_digest_where_the_platform_reports_no_index'),
    ("a name with no file index is not rechecked at all",
     'engine_link/run.py',
     '    elif again != out["digest"]:',
     '    elif False:',
     'tests/test_layer_checks.py::test_the_digest_recheck_is_a_check_and_not_a_pass'),
    ("an output that failed to read is also a slot with no primary",
     'engine_link/run.py',
     '    showable = [row for row in outputs if row.verification != "failed"]',
     '    showable = list(outputs)',
     'tests/test_layer_checks.py::test_an_output_that_failed_to_read_is_not_also_a_slot_without_a_primary'),
    ("a file that never settles is accepted on the first read",
     'engine_link/run.py',
     '        if out["state"] not in CHANGED_STATES:',
     '        if True:',
     'tests/test_layer_checks.py::test_a_file_that_changes_on_every_read_is_never_settled'),
    ("a read is not taken again when the name moves",
     'engine_link/run.py',
     '    for attempt in range(1, attempts + 1):',
     '    for attempt in range(1, 2):',
     'tests/test_layer_checks.py::test_a_file_that_changes_once_and_settles_is_read_again'),
    ("a stat that failed is called a replacement",
     'engine_link/run.py',
     '        out.update(state="name_unchecked",',
     '        out.update(state="identity_changed",',
     'tests/test_layer_checks.py::test_a_name_that_cannot_be_statted_again_is_not_called_replaced'),
    # The verdict order: identity, then size, then digest. This mutation stops the
    # identity from deciding at all, which is the old shape where whichever check
    # ran first owned the answer.
    ("the size owns the verdict and the identity does not",
     'engine_link/run.py',
     '        if here != there:',
     '        if False and here != there:',
     'tests/test_layer_checks.py::test_a_rename_that_also_changes_the_size_is_an_identity_change'),
    ("a non-boolean availability is read as true",
     'engine_link/contract.py',
     '    return when_unreadable',
     '    return bool(value)',
     'tests/test_capability.py::test_a_boolean_the_document_gets_wrong_is_a_finding_not_a_truthiness_question'),
    ("an engine's verified claim is taken however it is written",
     'engine_link/run.py',
     '         f"engine\'s claim is not taken")\n    return False',
     '         f"engine\'s claim is not taken")\n    return bool(value)',
     'tests/test_trust_boundary.py::test_a_verified_claim_that_is_not_a_boolean_is_not_taken'),
    ("a state root inside the layer's own package is accepted",
     'engine_link/link.py',
     '        if root == package or root.startswith(package + os.sep):',
     '        if False:',
     'tests/test_state.py::test_a_state_root_inside_the_layers_own_package_is_refused'),
    ("the packer ships a directory of engine state",
     'tools/pack.py',
     '        if all(name in names for name in STATE_FILES):',
     '        if False:',
     'tests/test_packer.py::test_a_directory_holding_the_whole_state_trio_is_found'),
    ("a snapshot difference is called a disagreement",
     'engine_link/loader.py',
     '            if static:',
     '            if static or snapshot:',
     'tests/test_loader.py::test_a_file_that_differs_only_in_its_format_snapshot_is_not_a_disagreement'),
    ("a snapshot difference is not recorded",
     'engine_link/loader.py',
     '                info.manifest_snapshot_differences = list(snapshot)',
     '                info.manifest_snapshot_differences = []',
     'tests/test_loader.py::test_a_file_that_differs_only_in_its_format_snapshot_is_not_a_disagreement'),
    ("a name that cannot be read again is called a replacement",
     'engine_link/run.py',
     '    if again is None:',
     '    if False:',
     'tests/test_layer_checks.py::test_a_name_that_cannot_be_read_again_is_not_called_a_replacement'),
    ("each job gets its own thread lock",
     'engine_link/state.py',
     '        found = THREAD_LOCKS.get(key)',
     '        found = None',
     'tests/test_trust_boundary.py::test_two_threads_do_not_overlap_even_without_the_file_lock'),
    ("the lock record names the platform's lock rather than the one that ran",
     'engine_link/state.py',
     '                    mechanism = _lock_file(handle)',
     '                    mechanism = "flock"',
     'tests/test_trust_boundary.py::test_two_threads_do_not_overlap_even_without_the_file_lock'),
    ("a missing result document is hidden by a failed output",
     'engine_link/run.py',
     '    if _expects_document(handle) and not report.present and (status == "ok"\n                                                             or own_failure):',
     '    if _expects_document(handle) and not report.present and status == "ok":',
     'tests/test_layer_checks.py::test_a_missing_result_document_is_still_reported_when_an_output_failed'),
    ("a package that cannot load is dropped instead of reported",
     'engine_link/link.py',
     '                exc.fields.setdefault("directory", directory)\n                self.failures.append(exc)\n                continue',
     '                exc.fields.setdefault("directory", directory)\n                continue',
     'tests/test_interface.py::test_a_package_that_cannot_load_is_a_named_failure_not_an_absence'),
    ("the account of what loaded is complete whatever it holds",
     'engine_link/link.py',
     '            "accounted": all(row["loaded"] or row["failures"] for row in rows),',
     '            "accounted": True,',
     'tests/test_interface.py::test_a_package_the_layer_lost_is_detectable'),
    ("the module surface a checker reads is not there",
     'engine_link/link.py',
     'implemented_contract_version = contract.IMPLEMENTED_CONTRACT_VERSION',
     'implemented_contract_version = ""',
     'tests/test_interface.py::test_the_contract_numbers_are_module_attributes'),
    ("engine modules are imported by their own name",
     'engine_link/loader.py',
     '    alias = top if existing is None else (',
     '    alias = top if True else (',
     'tests/test_trust_boundary.py::test_two_packages_with_the_same_module_name_do_not_share_code'),
]

results = []
def _edits(file, old, new):
    """One entry may remove several guards: (file, old, new) or a list of them."""

    if isinstance(file, (list, tuple)):
        return list(zip(file, old, new))
    return [(file, old, new)]


for name, file, old, new, test in MUTATIONS:
    edits = _edits(file, old, new)
    originals = {}
    missing = False
    for one, before, after in edits:
        path = ROOT / one
        if path not in originals:
            originals[path] = path.read_text()
        if before not in originals[path]:
            missing = True
            break
        path.write_text(path.read_text().replace(before, after, 1))
    if missing:
        for path, text in originals.items():
            path.write_text(text)
        results.append((name, "PATTERN NOT FOUND", ""))
        continue
    _forget_bytecode()
    try:
        run = subprocess.run([sys.executable, '-m', 'pytest', test, '-q', '--no-header', '-x'],
                             cwd=ROOT, env=ENV, capture_output=True, text=True)
        ok = run.returncode != 0
        tail = [line for line in run.stdout.splitlines() if line.strip()][-1] if run.stdout.strip() else ''
        results.append((name, "caught" if ok else "NOT CAUGHT", tail))
    finally:
        for path, text in originals.items():
            path.write_text(text)
for name, verdict, tail in results:
    print(f"{verdict:14s} {name}   | {tail}")
print("survived:", sum(1 for r in results if r[1] != 'caught'))
