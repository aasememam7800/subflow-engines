"""Break the layer on purpose and prove the tests notice.

The team's rule is that green means mutation-checked, not just passing: a test
that cannot fail is not a test. Each entry below changes one decision in the
layer and names the test that must go red. Run it after any change to the
layer's rules.

    python tools/mutation_check.py
"""

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ENV = dict(os.environ)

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
     '        if mtime < started - 2.0:',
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
     '        with state.lock(self.state_root):',
     '        if True:',
     'tests/test_trust_boundary.py::test_two_jobs_do_not_run_at_the_same_time'),
    ("a changed engine package is run anyway",
     'engine_link/link.py',
     '        if handle.fingerprint and handle.fingerprint != loader.fingerprint(handle.directory):',
     '        if False:',
     'tests/test_trust_boundary.py::test_an_engine_that_changes_after_loading_is_refused'),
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
