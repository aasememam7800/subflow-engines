"""Break the layer on purpose and prove the tests notice.

The team's rule is that green means mutation-checked, not just passing: a test
that cannot fail is not a test. Each entry below changes one decision in the
layer and names the test that must go red. Run it after any change to the
layer's rules.

    python tools/mutation_check.py
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(pathlib.Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
ENV = dict(os.environ)
# A mutated module and the module it replaced can differ by nothing but the
# text, and Python's cached bytecode is keyed on size and whole-second mtime: a
# restore followed by the next edit inside the same second, with the same size,
# leaves a `.pyc` from the previous mutation in place and the run then tests the
# wrong source. Clearing the caches and not writing new ones removes the guess.
ENV["PYTHONDONTWRITEBYTECODE"] = "1"
# Where a run records the files it has changed, so an interrupted run can be undone.
# The module lives beside this one and keeps the marker outside the package: a marker inside
# the tree would ship in the next archive.
from mutation_marker import (forget as _forget_marker, record as _record,
                             refusal as _lock_refusal,
                             release_lock as _release_lock, restore as _restore,
                             take_lock as _take_lock)


def _restore_stale():
    """Put back whatever an interrupted run left changed, and say what it would not touch."""

    return _restore()


def _forget_bytecode():
    for cache in ROOT.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)

# The packer's two guards around a mutation run used to be unlisted, and for two different
# reasons worth keeping: a test that asked for the harness's lock failed whatever the mutation
# did (the subprocess could not take a lock the harness held), and a test that let the packer
# reach its marker passed whatever the mutation did (the packer refused on the lock first).
# Giving each test its own lock and marker, for its own process and for the children it starts,
# removed both reasons, so both are entries now.
#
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
    ("a path is shown with repr's escapes",
     'engine_link/errors.py',
     '    text = "".join(_escape_control(character) for character in str(value))',
     '    text = repr(str(value))',
     'tests/test_layer_checks.py::test_a_path_in_a_sentence_is_shown_without_escapes'),
    ("a cache key falls back to the release label",
     'engine_link/model.py',
     '        return self.build',
     '        return self.build or self.version',
     'tests/test_layer_checks.py::test_a_build_identity_is_read_and_a_version_never_stands_in_for_it'),
    ("an empty live_volatile is read as an unknown one",
     'engine_link/contract.py',
     '        live_volatile = tuple(declared)',
     '        live_volatile = tuple(declared) or None',
     'tests/test_layer_checks.py::test_an_empty_live_volatile_is_a_claim_and_an_absent_one_is_unknown'),
    ("a reserved word is a name like any other",
     'engine_link/contract.py',
     '    if value in RESERVED_NAMES:',
     '    if False:',
     'tests/test_layer_checks.py::test_a_name_that_is_not_an_identifier_is_carried_and_never_refused'),
    ("two engines sharing a name are both loaded",
     'engine_link/link.py',
     '                if other is not None:',
     '                if False:',
     'tests/test_layer_checks.py::test_two_packages_that_share_a_name_are_refused'),
    ("a package on a contract this layer does not read is judged by the one it knows",
     'engine_link/run.py',
     '    if getattr(handle, "contract_unknown", False):',
     '    if False:',
     'tests/test_layer_checks.py::test_a_run_on_a_contract_the_layer_does_not_read_has_no_conformance_verdict'),
    ("the load failure sentence shows the path raw",
     'engine_link/link.py',
     '                directory=(errors.shown_path(directory) if directory else "")))',
     '                directory=(directory or "")))',
     'tests/test_layer_checks.py::test_the_load_failure_sentence_shows_the_path_the_way_the_detail_does'),
    ("a path is always quoted with the single quote",
     'engine_link/errors.py',
     '''    if "'" not in text:''',
     '    if True:',
     'tests/test_layer_checks.py::test_a_path_in_a_sentence_is_shown_without_escapes'),
    ("a control character is shown raw",
     'engine_link/errors.py',
     '    if character in CONTROL_ESCAPES:',
     '    if False:',
     'tests/test_layer_checks.py::test_a_path_in_a_sentence_is_shown_without_escapes'),
    ("a clock is accepted as a live dependency",
     'engine_link/contract.py',
     '    if clocks:',
     '    if False:',
     'tests/test_layer_checks.py::test_a_live_path_that_names_a_clock_is_not_a_live_dependency'),
    ("the name grammar is not checked at all",
     'engine_link/contract.py',
     '    if len(value) < 2 or len(value) > 40:',
     '    return None\n    if len(value) < 2 or len(value) > 40:',
     'tests/test_layer_checks.py::test_a_name_that_is_not_an_identifier_is_carried_and_never_refused'),
    ("a malformed build is still an identity",
     'engine_link/model.py',
     '        if self.build_problem:\n            return None\n        return self.build',
     '        return self.build',
     'tests/test_layer_checks.py::test_a_build_identity_is_read_and_a_version_never_stands_in_for_it'),
    ("a file in the package that no declared path covers is not a defect",
     'tests/conftest.py',
     '    for uncovered in sorted(covered):',
     '    for uncovered in []:',
     'tests/test_layer_checks.py::test_the_build_identity_is_computed_over_the_declared_set_and_not_a_walk'),
    ("the declaration may be unsorted",
     'tests/conftest.py',
     '    if declared != sorted(declared):',
     '    if False:',
     'tests/test_layer_checks.py::test_the_build_identity_is_computed_over_the_declared_set_and_not_a_walk'),
    ("a build with no shipped_paths is reported as verifiable",
     'engine_link/contract.py',
     '        if build_text is not None:',
     '        if False:',
     'tests/test_layer_checks.py::test_a_build_without_a_declared_shipped_set_says_it_cannot_be_verified'),
    ("the root manifest counts as a shipped file",
     'tests/conftest.py',
     '    if relative in BUILD_EXCLUDED_ROOT_FILES:',
     '    if False:',
     'tests/test_layer_checks.py::test_the_build_excludes_by_directory_and_covers_everything_else'),
    ("the exclusion is by suffix rather than by directory",
     'tests/conftest.py',
     '    if any(part in BUILD_EXCLUDED_PARTS for part in parts[:-1]):',
     '    if relative.endswith(".pyc"):',
     'tests/test_layer_checks.py::test_the_build_excludes_by_directory_and_covers_everything_else'),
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
    # The 1.3.31 and 1.3.32 rules. The cost-row rule lives in the harness rather than
    # in the layer, so its mutation is in the harness too: a rule that only exists in a
    # test is only breakable there.
    ("a caller's job id is passed to the engine unsanitised",
     'engine_link/router.py',
     '        job_id=(check_job_id(request.job_id) if request.job_id else _job_id()),',
     '        job_id=(request.job_id or _job_id()),',
     'tests/test_router.py::test_a_caller_supplied_job_id_that_is_not_a_plain_name_is_refused'),
    ("a format with no row of its own borrows a neighbour's number",
     'engine_link/router.py',
     '        elif any(row.format for row in rows):',
     '        elif False:',
     'tests/test_router.py::test_a_format_with_no_row_of_its_own_borrows_no_other_rows_number'),
    ("the coverage check judges a package that arrived with nothing in it",
     'engine_link/loader.py',
     '    files_before = files_at_load(path)',
     '    files_before = ()',
     'tests/test_real_engines.py::test_a_package_that_ships_under_the_harness_cache_name_is_still_a_finding'),
    ("the fingerprint skips the harness's cache name again",
     'engine_link/loader.py',
     'IGNORED_NAMES = {"__pycache__", ".git"}',
     'IGNORED_NAMES = {"__pycache__", ".git", ".pytest_cache"}',
     'tests/test_real_engines.py::test_a_package_that_ships_under_the_harness_cache_name_is_still_a_finding'),
    ("a cost row that is not usable may carry a number",
     'tests/test_real_engines.py',
     '            if cost.unit.value_ms is not None:',
     '            if False:',
     'tests/test_real_engines.py::test_the_cost_row_rule_rejects_a_measurement_it_does_not_have'),
    # The unit a row states beside a null cost is the whole of the 1.3.46 fix: without this
    # entry the fallback can go back to reading only the envelope and the suite stays green
    # on every machine whose engines publish one.
    ("a unit published beside a null cost is invisible again",
     'engine_link/contract.py',
     '    unit = Unit.parse(envelope.get("unit") or row.get("unit"), value)',
     '    unit = Unit.parse(envelope.get("unit"), value)',
     'tests/test_capability.py::test_a_row_that_publishes_its_unit_beside_a_null_cost_keeps_the_unit'),
    ("a unit stated at row level is preferred to the envelope's",
     'engine_link/contract.py',
     '    unit = Unit.parse(envelope.get("unit") or row.get("unit"), value)',
     '    unit = Unit.parse(row.get("unit") or envelope.get("unit"), value)',
     'tests/test_capability.py::test_a_row_that_states_one_unit_and_an_envelope_that_states_another_obeys_the_envelope'),
    ("a row measured on another build is called never measured",
     'engine_link/choices.py',
     '    if cost.engine_state == "not_measured_here":',
     '    if False:',
     'tests/test_router.py::test_an_unknown_cost_says_whether_another_build_measured_it'),
    ("a foreign row's choice line says never measured",
     'engine_link/choices.py',
     '                if not cost.usable and cost.engine_state == "not_measured_here" else',
     '                if False else',
     'tests/test_router.py::test_every_consumer_of_a_cost_sentence_says_which_unknown_it_is'),
    ("a two-worker row measured elsewhere is called never measured",
     'engine_link/router.py',
     '    if getattr(row, "engine_state", None) == "not_measured_here":',
     '    if False:',
     'tests/test_router.py::test_the_worker_choice_says_which_kind_of_unmeasured_it_is'),
    ("a two-worker row that expired is called never measured",
     'engine_link/router.py',
     '    if reason == "expired":',
     '    if False:',
     'tests/test_router.py::test_the_worker_choice_says_which_kind_of_unmeasured_it_is'),
    ("an exported name the contract never mentions",
     'engine_link/__init__.py',
     '    "Quantity", "Decision", "Alternative",',
     '    "Quantity", "Decision", "Alternative", "NotInTheContract",',
     'tests/test_contract_names.py::test_the_contract_promises_every_type_the_package_exports'),
    ("the contract dots into a type that does not exist",
     'CONTRACT.md',
     '## The types the app holds',
     'See `GhostType.value` for details.\n\n## The types the app holds',
     'tests/test_contract_names.py::test_every_type_the_contract_dots_into_is_importable'),
    ("the contract dots into a type that does not exist, in the preamble",
     'CONTRACT.md',
     '## The trust model, first',
     'See `PreambleGhost.thing` first.\n\n## The trust model, first',
     'tests/test_contract_names.py::test_every_type_the_contract_dots_into_is_importable'),
    ("the packer runs while a table is mid-entry",
     'tools/pack.py',
     '    if not take_run_lock():',
     '    if False:',
     'tests/test_mutation_marker.py::test_the_packer_refuses_while_a_mutation_run_holds_the_lock'),
    ("a refused marker is destroyed",
     'tools/mutation_marker.py',
     '    if not left_alone:\n        forget()',
     '    forget()',
     'tests/test_mutation_marker.py::test_a_refused_marker_is_kept_and_clears_once_the_tree_matches'),
    ("a lock left by a dead run blocks every later table",
     'tools/mutation_marker.py',
     '            fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o600)',
     '            fd = os.open(LOCK, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)',
     'tests/test_mutation_marker.py::test_a_lock_left_by_a_dead_run_is_taken_over'),
    ("the lock is taken without asking the operating system",
     'tools/mutation_marker.py',
     '            mechanism = _lock_fd(fd)',
     '            mechanism = "none"',
     'tests/test_mutation_marker.py::test_a_second_process_cannot_take_the_lock'),
]

def _collection_pass(targets):
    """Every selector has to name a test that exists, checked one at a time.

    One combined `--collect-only` call stops at the first bad selector, so every
    other selector is then absent from the output and the check reports all of them
    as missing - inverted, and it sends a maintainer to sixty files that are fine.
    Sixty small calls cost about three seconds and cannot invert.
    """

    missing = []
    for test in sorted(set(targets)):
        run = subprocess.run(
            [sys.executable, "-m", "pytest", "--collect-only", "-q", test],
            cwd=ROOT, env=ENV, capture_output=True, text=True)
        if run.returncode != 0 or test not in run.stdout:
            tail = (run.stdout or run.stderr).strip().splitlines()
            missing.append((test, tail[-1] if tail else ""))
    return missing


def _edits(file, old, new):
    """One entry may remove several guards: (file, old, new) or a list of them."""

    if isinstance(file, (list, tuple)):
        return list(zip(file, old, new))
    return [(file, old, new)]


def _run_one(name, file, old, new, test):
    """Apply one mutation, run its test, restore, and say what happened."""

    edits = _edits(file, old, new)
    originals = {}
    for one, before, after in edits:
        path = ROOT / one
        if path not in originals:
            originals[path] = path.read_text()
        if before not in originals[path]:
            for restore, text in originals.items():
                restore.write_text(text)
            _forget_marker()
            return (name, "PATTERN NOT FOUND", "")
        # The record lands before the write: a kill between the two leaves a file nobody
        # has described, which is the window this ordering exists to close.
        _record(originals)
        path.write_text(path.read_text().replace(before, after, 1))
    _record(originals, {str(p): p.read_text() for p in originals})
    _forget_bytecode()
    try:
        run = subprocess.run(
            [sys.executable, "-m", "pytest", test, "-q", "--no-header", "-x"],
            cwd=ROOT, env=ENV, capture_output=True, text=True)
        caught = run.returncode != 0
        tail = [line for line in run.stdout.splitlines() if line.strip()]
        return (name, "caught" if caught else "NOT CAUGHT", tail[-1] if tail else "")
    finally:
        for restore, text in originals.items():
            restore.write_text(text)
        _forget_marker()


def main(argv=None) -> int:
    """Run the table, print what it did, and fail unless every entry was caught.

    The summary line carries the evidence of work - entries, caught, survived - and
    the exit code is non-zero unless the number of results equals the number of
    entries and the table is not empty. A table that is empty, truncated or never
    ran cannot print a clean line. That is why this function exists: a table that
    could not be parsed reported "survived: 0" from a file that never executed.
    """

    global ROOT
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--root" in argv:
        ROOT = pathlib.Path(argv[argv.index("--root") + 1]).resolve()

    if not _take_lock():
        print(f"{_lock_refusal()}: one table at a time, or a second run's "
              f"restore undoes the first run's mutation")
        return 4
    restored, left_alone = _restore_stale()
    for path in restored:
        print(f"restored {path}, left changed by an interrupted run")
    if left_alone:
        for path, why in left_alone:
            print(f"LEFT ALONE {path}: {why}")
        print("the table did not run: a file it would measure is not the file it expects")
        return 3

    if not MUTATIONS:
        # No summary line at all: "entries: 0, caught: 0, survived: 0" reads as a
        # clean run to anything that greps stdout instead of reading the exit code.
        print("the table is empty: nothing was run, so nothing is caught")
        return 1

    missing = _collection_pass([test for _n, _f, _o, _ne, test in MUTATIONS])
    if missing:
        for test, tail in missing:
            print(f"MISSING SELECTOR {test}   | {tail}")
        print(f"the table did not run: {len(missing)} selector(s) name no test")
        return 2

    try:
        results = [_run_one(*entry) for entry in MUTATIONS]
    finally:
        _release_lock()
    for name, verdict, tail in results:
        print(f"{verdict:14s} {name}   | {tail}")
    caught = sum(1 for result in results if result[1] == "caught")
    survived = sum(1 for result in results if result[1] != "caught")
    print(f"entries: {len(MUTATIONS)}, caught: {caught}, survived: {survived}")
    if len(results) != len(MUTATIONS) or caught != len(MUTATIONS) or not MUTATIONS:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
