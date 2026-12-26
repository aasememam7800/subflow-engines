"""Read the four containment runs and check c16 said what it should.

The gate's c16 judges an output path against the job's outputs_dir after
realpath and case fold. On Windows that fold is live, so the rule can finally
be exercised instead of merely present:

  fold      a path that differs from the job's directory only by letter case is
            the same file, so it is inside and c16 must pass it
  junction  a junction whose name is inside and whose target is outside must be
            refused
  symlink   the same through a symlink
  prefix    an output under "job-10" beside a workspace called "job-1" must be
            refused: a prefix that is not closed by a separator is not inside
  caseprefix  the same prefix escape spelled in a different letter case, which
            only a case fold followed by a separator-closed prefix refuses

Usage: c16_expectations.py OUTDIR
"""
import json
import os
import sys

EXPECTED = {"fold": "pass", "junction": "fail", "symlink": "fail",
            "prefix": "fail", "caseprefix": "fail"}


def main(argv):
    outdir = argv[1] if len(argv) > 1 else "out"
    wrong = 0
    for mode, want in EXPECTED.items():
        path = os.path.join(outdir, f"c16-{mode}.json")
        if not os.path.exists(path):
            print(f"c16 {mode}: NO REPORT at {path}")
            wrong += 1
            continue
        with open(path, encoding="utf-8") as handle:
            report = json.load(handle)
        status, findings, notes = None, [], []
        for engine in report.get("engines", []):
            for check in engine.get("checks", []):
                if check.get("id") == "c16_output_slots":
                    status, findings = check.get("status"), check.get("findings", [])
                    notes = check.get("notes", [])
        ok = status == want
        print(f"c16 {mode}: expected {want}, got {status}")
        for finding in findings[:6]:
            print(f"    field={finding.get('field')}")
            print(f"    path={finding.get('path')!r}")
            print(f"    expected={finding.get('expected')!r}")
            print(f"    found={finding.get('found')!r}")
        for note in notes[:2]:
            print(f"    note: {note}")
        # a case that must fail has to fail for the right reason: the reason is
        # the refusal code the check writes, not merely that something was red
        if want == "fail" and status == "fail":
            reasons = [f.get("found") or "" for f in findings]
            if not any(str(reason).startswith("output_outside_workspace")
                       for reason in reasons):
                print(f"    WRONG REASON: failed, but no finding names "
                      f"output_outside_workspace: {reasons!r}")
                ok = False
        if not ok:
            wrong += 1
    print("containment: every case answered as expected" if not wrong
          else f"containment: {wrong} case(s) did not answer as expected")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
