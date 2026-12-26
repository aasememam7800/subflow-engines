"""Break each fix on purpose and prove its test goes red.

    python3 tools/mutation_check.py [/path/to/formats-engine]

Every fix in this engine is supposed to ship with a mutation behind it: change
the line, watch the test fail, put the line back. This is that, as one command,
so a reviewer does not have to take the claim on trust.

Two things it does deliberately:

* It deletes every __pycache__ directory before each run. Python will happily
  import a stale .pyc when a source file's size and mtime have not moved, and a
  size-preserving mutation is exactly the case that produces a false green. The
  byte sizes before and after each edit are printed, and a mutation that keeps
  the file's size is flagged STALE-PYC RISK so a reader knows to distrust a
  green there even if one appears.
* It restores the file byte for byte and checks the restore by digest before
  moving on, so a failed run never leaves a mutated tree behind.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys

TREE = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")

# (name, file, find, replace, test target)
MUTATIONS = [
    ("live_claims_a_refresh",
     "formats_engine/contract.py",
     '''        "live": False,''',
     '''        "live": True,''',
     "tests.test_engine.LiveFlagTests tests.test_engine.Contract14Tests"),
    ("codec_null_unexplained",
     "formats_engine/contract.py",
     '''    ) if value}''',
     '''    )}''',
     "tests.test_engine.NullCoverageTests"),
    ("failed_measurement_not_named",
     "formats_engine/api.py",
     '''                    decision["refusal"] = "audit_failed"''',
     '''                    decision["refusal"] = "no_measurement"''',
     "tests.test_engine.FailedOnDemandTests"),
    ("negative_result_not_kept",
     "formats_engine/api.py",
     '''        if (muxer, intent) in self.unusable:''',
     '''        if False:''',
     "tests.test_engine.FailedOnDemandTests"),
    ("row_wall_clock_missing",
     "formats_engine/audit.py",
     '''            "wall_s": round(self.wall_s, 3),''',
     '''            "wall_s": 0.0,''',
     "tests.test_engine.RowWallClockTests"),
    ("sample_names_the_work",
     "formats_engine/api.py",
     '''                "audit row %s/%s, measured on demand by this job"''',
     '''                "one on-demand row measured because the target was not in "
                "the advertised set"''',
     "tests.test_engine.SampleProvenanceTests"),
    ("table_write_not_retried",
     "formats_engine/audit.py",
     '''        _replace_with_retry(handle_path, path)''',
     '''        os.replace(handle_path, path)''',
     "tests.test_engine.ConcurrentTableWriteTests"),
    ("declared_pairs_dropped_after_a_run",
     "formats_engine/contract.py",
     '''    published = costs + declared_rows''',
     '''    published = costs or declared_rows''',
     "tests.test_engine.ForeignTableShapeTests"),
    ("declared_variants_dropped",
     "formats_engine/contract.py",
     '''                tuple(sorted((row.get("codecs") or {}).items())))''',
     '''                ())''',
     "tests.test_engine.ForeignTableShapeTests"),
    ("pass_count_not_recorded",
     "formats_engine/report.py",
     '''            "passes": len(passes),''',
     '''            "passes": 1,''',
     "tests.test_engine.PassCountTests"),
    ("unmeasured_row_keeps_a_measurement",
     "formats_engine/contract.py",
     '''            "cost": None,
            "secondary_costs": [],''',
     '''            "cost": _cost(row, None)["cost"],
            "secondary_costs": [],''',
     "tests.test_engine.ForeignTableShapeTests"),
    ("split_keeps_every_row",
     "formats_engine/api.py",
     '''        if measured_on == local:
            keep.append(row)''',
     '''        if True:
            keep.append(row)''',
     "tests.test_engine.LaunderingTests tests.test_engine.BuildIdentityTests "
     "tests.test_engine.OperationAvailabilityTests"),
    ("dropped_streams_silent",
     "formats_engine/api.py",
     '''        for line in _dropped_streams(source_info, written):
            result["warnings"].append(line)''',
     "",
     "tests.test_engine.DroppedStreamTests"),
    ("atomic_write_is_plain",
     "formats_engine/audit.py",
     '''    handle_path = os.path.join(directory,
                               f".{os.path.basename(path)}.tmp-{os.getpid()}")''',
     "    handle_path = path",
     "tests.test_engine.TableRecoveryTests"),
    ("corrupt_table_raises",
     "formats_engine/api.py",
     '''            except json.JSONDecodeError:
                # A half-written audit table must not brick the engine: it is
                # treated as absent, and the identity check below re-measures
                # this build because there is no stored identity to match.
                audit_payload = {}''',
     '''            except json.JSONDecodeError:
                raise''',
     "tests.test_engine.TableRecoveryTests"),
    ("codec_alias_removed",
     "formats_engine/catalog.py",
     '''        for alias in AUDIO_CODEC_ALIASES.get(codec_name, ()):
            if alias in decoders:
                return True''',
     "",
     "tests.test_engine.CodecAliasTests"),
    ("identity_ignores_content",
     "formats_engine/ffmpeg.py",
     '''        parts.append(f"{name}:{_content_digest(path)}")''',
     '''        parts.append(f"{name}:{os.path.getsize(path)}")''',
     "tests.test_engine.IdentityContentTests"),
    ("unmeasurable_tail_is_damaged",
     "formats_engine/probe.py",
     '''            **{**decoded.__dict__, "reason": "tail_unverified",''',
     '''            **{**decoded.__dict__, "status": DAMAGED, "reason": "truncated",''',
     "tests.test_engine.TailCheckTests"),
    ("unmeasured_format_refused",
     "formats_engine/api.py",
     '''        if (request["operation"] == "convert" and not decision["ok"]
                and decision.get("refusal") == "no_measurement" and target):''',
     "        if False:",
     "tests.test_engine.BuildIdentityTests"),
]


def digest(path):
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


def clear_caches(root):
    for base, directories, _ in os.walk(root):
        for name in list(directories):
            if name == "__pycache__":
                shutil.rmtree(os.path.join(base, name), ignore_errors=True)
                directories.remove(name)


def main():
    rows = []
    failures = 0
    for name, relative, find, replace, target in MUTATIONS:
        path = os.path.join(TREE, relative)
        with open(path, "r", encoding="utf-8") as handle:
            original = handle.read()
        before_digest = hashlib.sha256(original.encode("utf-8")).hexdigest()
        before_size = os.path.getsize(path)
        if find not in original:
            rows.append((name, before_size, None, "-", "MUTATION NOT APPLIED", "?"))
            failures += 1
            continue
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(original.replace(find, replace, 1))
        after_size = os.path.getsize(path)
        clear_caches(TREE)
        completed = subprocess.run(
            [sys.executable, "-m", "unittest", *target.split()],
            cwd=TREE, capture_output=True, text=True)
        red = completed.returncode != 0
        broke = len(re.findall(r"^(?:FAIL|ERROR): ", completed.stderr,
                               flags=re.MULTILINE))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(original)
        restored = digest(path) == before_digest
        clear_caches(TREE)
        if not red or not restored:
            failures += 1
        rows.append((name, before_size, after_size,
                     "same size" if before_size == after_size else "size moved",
                     ("red (%d tests)" % broke) if red else "STILL GREEN",
                     "restored" if restored else "NOT RESTORED"))

    print("%-28s %10s %10s %12s %-12s %s" % ("mutation", "bytes", "bytes", "size",
                                             "test", "restore"))
    for name, before, after, size_note, result, restored in rows:
        print("%-28s %10s %10s %12s %-12s %s"
              % (name, before, after if after is not None else "-", size_note,
                 result, restored))
    flagged = [row[0] for row in rows if row[3] == "same size"]
    if flagged:
        print()
        print("STALE-PYC RISK (size-preserving, so a green here would be suspect "
              "without the cache clear): " + ", ".join(flagged))
    print()
    print("CLEAN" if not failures else "FAIL")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
