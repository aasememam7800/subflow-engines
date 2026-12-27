"""Does this package's suite fail when the code it describes is broken?

One mutation per claim, each a small revert of the code that makes the claim true.
Every entry names the test that must go red, and the table records WHAT failed, not
just that something did. An inert control - a comment inside the same function, which
changes no behaviour - must come out green, or the table cannot be told apart from a
harness that is red on every edit.

Discipline, because a mutation count is worthless without it:

  * a baseline of every source file's sha256 lives in records/mutation-baseline.json.
    It is written from a clean tree and checked on every run: a tree that does not
    match it is refused by name rather than measured, so a leftover mutation from a
    killed run cannot be mistaken for a stale table. Restores are verified against the
    baseline, not against this run's own copy.
  * a journal file marks the entry in flight. If a run dies mid-entry, the next run
    refuses and names the file to restore instead of mutating on top of a dirty tree.
  * every __pycache__ is cleared before each run and PYTHONDONTWRITEBYTECODE is set,
    so a run cannot import the previous source and report a mutation as caught.
  * the byte size before and after each mutation is recorded, and an entry whose size
    did not change is flagged - that is the case where cached bytecode could hide it.
  * the table records no absolute path: it is meant to be read and re-run by someone
    holding the archive, from a fresh extraction of it.

Usage:
  python3 tools/mutation_check.py --write-baseline   # from a clean tree, once
  python3 tools/mutation_check.py                    # run the table
  python3 tools/mutation_check.py --only M01,M11     # a subset
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(ROOT, "records", "mutation-baseline.json")
JOURNAL = os.path.join(ROOT, ".mutation-in-progress.json")

LOCK_TEST = "tests/test_r3.py::test_the_windows_liveness_probe_asks_whether_the_process_is_running"
REUSE_TEST = "tests/test_r3.py::test_a_lock_whose_pid_was_reused_is_stale"
DENIED_TEST = ("tests/test_r3.py::"
               "test_a_state_write_waits_for_the_refusals_that_clear_and_names_the_one_that_does_not")
MEM_TEST = "tests/test_r3.py::test_the_memory_call_is_found_under_either_export"
MEASURE_TEST = "tests/test_r3.py::test_the_windows_measurement_returns_the_number_it_measured"
UNIT_TEST = "tests/test_r3.py::test_the_memory_reading_is_kilobytes_not_bytes"
CRLF_TEST = "tests/test_r3.py::test_subtitle_and_report_bytes_carry_no_platform_line_ending"
STAGE_TEST = "tests/test_r2.py::test_an_unknown_stage_is_refused_by_name"
DISK_TEST = "tests/test_r3.py::test_the_disk_cost_is_published_as_a_basis_with_its_conditions"
TOL_TEST = "tests/test_contract.py::test_a_tolerance_is_exactly_half_the_published_range"
VTT_TEST = "tests/test_r3.py::test_a_vtt_whose_word_timings_moved_is_caught"
VIDEO_TEST = "tests/test_r3.py::test_the_delivered_video_is_checked_by_the_verifier_itself"
REF_TEST = "tests/test_r3.py::test_the_verifier_has_the_subtitle_timeline_as_a_second_reference"
CANCEL_TEST = "tests/test_r3.py::test_the_return_figure_says_it_is_the_maximum_of_its_cases"
EARLY_TEST = "tests/test_r3.py::test_an_unreadable_store_is_reported_even_when_the_run_fails_first"

TABLE = [
    # --- the Windows fixes, exercised through injected kernel namespaces
    {"id": "M01", "claim": "the lock asks whether the process is RUNNING, not whether a handle opens",
     "file": "tts_engine/dub.py", "test": LOCK_TEST, "expect": "red",
     "old": "        return code == STILL_ACTIVE",
     "new": "        return True"},
    {"id": "M02", "claim": "ERROR_INVALID_PARAMETER means gone, not cannot-be-told",
     "file": "tts_engine/dub.py", "test": LOCK_TEST, "expect": "red",
     "old": "        return False if api.last_error() == ERROR_INVALID_PARAMETER else None",
     "new": "        return None"},
    {"id": "M03", "claim": "a pid reused by a later process is not the lock's holder",
     "file": "tts_engine/dub.py", "test": REUSE_TEST, "expect": "red",
     "old": "            if started is not None and written is not None and started > written + 1.0:",
     "new": "            if False:"},
    {"id": "M04", "claim": "a refusal is waited out, bounded, and named when it never clears",
     "file": "tts_engine/state.py", "test": DENIED_TEST, "expect": "red",
     "old": '                        if (getattr(exc, "winerror", None) not in (5, 32, 33)\n                                or attempt == READ_ATTEMPTS - 1):',
     "new": "                        if False:"},
    {"id": "M05", "claim": "the memory call is found under either export, and named when neither exists",
     "file": "tts_engine/mem.py", "test": MEM_TEST, "expect": "red",
     "old": '                  ("kernel32", "K32GetProcessMemoryInfo"))',
     "new": "                  )"},
    {"id": "M06", "claim": "the memory reading is kilobytes, not bytes",
     "file": "tts_engine/mem.py", "test": UNIT_TEST, "expect": "red",
     "old": "    return int(value) // 1024",
     "new": "    return int(value)"},
    {"id": "M18", "claim": "the Windows measurement returns what it measured",
     "file": "tts_engine/mem.py", "test": MEASURE_TEST, "expect": "red",
     "old": "    return bytes_to_kb(counters.PeakWorkingSetSize)",
     "new": "    return 0"},
    # --- platform-independent guarantees
    {"id": "M07", "claim": "subtitle bytes do not depend on the platform's line ending",
     "file": "tts_engine/dub.py", "test": CRLF_TEST, "expect": "gap",
     "gap": ("cannot go red on Linux: text mode only translates a newline on Windows, so "
             "removing newline=\"\\n\" changes nothing here. The Windows run is the proof, "
             "and the byte assertion is the same test that proved it on r4b."),
     "old": '    with open(srt_out, "w", encoding="utf-8", newline="\\n") as fh:',
     "new": '    with open(srt_out, "w", encoding="utf-8") as fh:'},
    {"id": "M08", "claim": "a progress stage the tuple does not name is refused by name",
     "file": "tts_engine/dub.py", "test": STAGE_TEST, "expect": "red",
     "old": "    if stage not in PROGRESS_STAGES:",
     "new": "    if False:"},
    {"id": "M09", "claim": "the clip cost is published per second of speech, not per cue only",
     "file": "tts_engine/contract.py", "test": DISK_TEST, "expect": "red",
     "old": '            measured(clip_per_second, "KB/s",',
     "new": '            measured(clip_per_second, "KB",'},
    {"id": "M10", "claim": "each unit carries exactly the keys the manifest declares",
     "file": "tts_engine/contract.py", "test": DISK_TEST, "expect": "red",
     "old": '        "with_clips_mb_per_minute": dict(',
     "new": '        "with_clips_mb_per_min": dict('},
    {"id": "M11", "claim": "the published tolerance is the exact half of the published range",
     "file": "tts_engine/contract.py", "test": TOL_TEST, "expect": "red",
     "old": '    return policy(round(spread * fraction, 2), envelope["unit"],',
     "new": '    return policy(round(spread * fraction, 1), envelope["unit"],'},
    {"id": "M12", "claim": "every inline word timing is checked against its own cue",
     "file": "tts_engine/verify.py", "test": VTT_TEST, "expect": "red",
     "old": "                       and stray == 0 and total_words > 0),",
     "new": "                       and total_words > 0),"},
    {"id": "M13", "claim": "the verifier re-fingerprints a delivered video's audio",
     "file": "tts_engine/verify.py", "test": VIDEO_TEST, "expect": "red",
     "old": '                "ok": bool(match["match"]),',
     "new": '                "ok": True,'},
    {"id": "M14", "claim": "the subtitle timeline is a second reference for the track's length",
     "file": "tts_engine/verify.py", "test": REF_TEST, "expect": "red",
     "old": '            "ok": measured_total + frame_ms >= srt_last_end,',
     "new": '            "ok": True,'},
    {"id": "M15", "claim": "the return figure says it is the maximum of its cases",
     "file": "tts_engine/contract.py", "test": CANCEL_TEST, "expect": "red",
     "old": '            f"the run returning; this is the maximum of the two case figures below "',
     "new": '            f"the run returning; "'},
    {"id": "M16", "claim": "the published-files figure has one name, at the contract's level",
     "file": "tts_engine/contract.py", "test": DISK_TEST, "expect": "red",
     "old": '        published_disk = disk.pop("published_mb_per_minute")',
     "new": '        published_disk = disk["published_mb_per_minute"]'},
    {"id": "M17", "claim": "an unreadable store is reported on every run, not only runs that write",
     "file": "tts_engine/contract.py", "test": EARLY_TEST, "expect": "red",
     "old": ("        self.state.get()\n"
             "        note = self.state.take_quarantine_note()\n"
             "        if note:\n"
             "            warnings.append(note)"),
     "new": "        pass"},
    {"id": "M19", "claim": "the pseudo-handle is declared pointer-sized before the call",
     "file": "tts_engine/mem.py", "test": MEASURE_TEST, "expect": "red",
     "old": "    kernel32.GetCurrentProcess.restype = ctypes.c_void_p\n",
     "new": ""},
    {"id": "M20", "claim": "the memory call declares its argument types",
     "file": "tts_engine/mem.py", "test": MEASURE_TEST, "expect": "red",
     "old": "    call.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), wintypes.DWORD]\n",
     "new": ""},
    {"id": "M21", "claim": "a budget has a floor: zero is no measurement, not a small one",
     "file": "tts_engine/mem.py",
     "test": "tests/test_regressions.py::test_ten_minute_dub_stays_inside_a_small_memory_budget",
     "expect": "red",
     "old": "                    return int(line.split()[1])          # already in kB",
     "new": "                    return 0"},
    {"id": "M22", "claim": "the allowlist refuses a shell script outside tools/ - a claim about "
                            "the shipped policy the packer calls, not about the archive; M23 is the "
                            "mutation that proves the packer applies it",
     "file": "tools/archive_policy.py",
     "test": "tests/test_review3.py::test_a_shell_script_is_allowed_only_under_tools",
     "expect": "red",
     "old": '        if rel.startswith("tools/"):',
     "new": "        if True:"},
    {"id": "M23", "claim": "the packer refuses a script from a directory the tests skip",
     "file": "tools/archive_policy.py",
     "test": "tests/test_review3.py::test_the_packer_refuses_a_script_from_a_directory_the_walker_skips",
     "expect": "red",
     "old": "        if reason:\n            found.append((posix(path), reason))",
     "new": "        if False:\n            found.append((posix(path), reason))"},
    {"id": "M24", "claim": "the memory measurement is about this process, not its parent",
     "file": "tts_engine/mem.py",
     "test": "tests/test_regressions.py::test_the_memory_measurement_is_about_this_process_not_its_parent",
     "expect": "red",
     "old": '        with open("/proc/self/status", "r", encoding="ascii") as fh:\n'
            '            for line in fh:\n'
            '                if line.startswith("VmHWM:"):\n'
            '                    return int(line.split()[1])          # already in kB',
     "new": '        pass'},
    {"id": "M25", "claim": "the shipped mutation record names no path of this machine, so the build\n                      value still recomputes from a fresh extraction",
     "file": "tools/mutation_check.py",
     "test": "tests/test_records.py::test_the_mutation_record_names_no_path_of_this_machine",
     "expect": "red",
     "old": '        json.dump({"ran_in": "<package root>", "summary": summary, "rows": rows}, fh,\n'
            '                  indent=2)',
     "new": '        json.dump({"ran_in": ROOT, "summary": summary, "rows": rows}, fh,\n'
            '                  indent=2)'},
    {"id": "M26", "claim": "the build identity is sorted by path, not by digest, so a consumer"
                           " recomputes the value the package names",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_build_identity_matches_the_published_vector",
     "expect": "red",
     "old": '    for rel in sorted(paths if paths is not None else shipped_paths(root)):',
     "new": '    for rel in (paths if paths is not None else shipped_paths(root)):'},
    {"id": "M27", "claim": "the manifest declares every file the build counts, and only those",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_manifest_declares_the_files_the_build_counts",
     "expect": "red",
     "old": '            "shipped_paths": shipped_paths(),',
     "new": '            "shipped_paths": shipped_paths()[:-1],'},
    {"id": "M28", "claim": "no shipped file carries the retired engine display name",
     "file": "tts_engine/cli.py",
     "test": "tests/test_contract_v11.py::test_the_retired_display_name_is_not_in_anything_a_person_is_shown",
     "expect": "red",
     "old": '        description="reads a subtitle file and writes the spoken track, subtitles and video")',
     "new": '        description="Voices and subtitle synchronisation")'},
    {"id": "M29", "claim": "a shipped record carries no run time",
     "file": "tts_engine/contract.py",
     "test": "tests/test_contract_v11.py::test_a_shipped_record_carries_no_run_time",
     "expect": "red",
     "old": '        return {"engine": ID, "version": VERSION,',
     "new": '        return {"engine": ID, "version": VERSION, "generated_at": today,'},
    {"id": "M30", "claim": "the build names the declared set, not the directory it sits in",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_build_does_not_move_when_a_file_is_added_beside_the_package",
     "expect": "red",
     "old": '    return list(SHIPPED_PATHS)',
     "new": '    import os as _os\n'
            '    root = root or "."\n'
            '    return sorted(list(SHIPPED_PATHS) + [n for n in _os.listdir(root)\n'
            '                    if _os.path.isfile(_os.path.join(root, n))\n'
            '                    and n not in SHIPPED_PATHS])'},
    {"id": "M31", "claim": "an explicit TTS_FFMPEG beats an ambient PATH",
     "file": "tts_engine/audio.py",
     "test": "tests/test_regressions.py::test_the_explicit_override_beats_the_path",
     "expect": "red",
     "old": '    env = os.environ.get(env_var)\n'
            '    if env:',
     "new": '    found_first = shutil.which(name)\n'
            '    if found_first:\n'
            '        return found_first\n'
            '    env = os.environ.get(env_var)\n'
            '    if env:'},
    {"id": "M32", "claim": "a finding names its path in one spelling, whatever the platform",
     "file": "tools/archive_policy.py",
     "test": "tests/test_review3.py::test_a_finding_names_its_path_in_one_spelling_on_every_platform",
     "expect": "red",
     "old": '            found.append((posix(path), reason))',
     "new": '            found.append((path.replace("/", chr(92)), reason))'},
    {"id": "M33", "claim": "the baseline comparison answers the same for both separators",
     "file": "tools/archive_policy.py",
     "test": "tests/test_review3.py::test_the_baseline_comparison_answers_the_same_for_both_separators",
     "expect": "red",
     "old": '    sources = python_sources(root) if sources is None else [posix(x) for x in sources]',
     "new": '    sources = python_sources(root) if sources is None else list(sources)'},
    {"id": "M34", "claim": "a file prefix that cannot be a file name is refused",
     "file": "tts_engine/dub.py",
     "test": "tests/test_review3.py::test_a_file_prefix_that_cannot_be_a_file_name_is_refused",
     "expect": "red",
     "old": '        validate_file_prefix(self.file_prefix)',
     "new": '        pass'},
    {"id": "M35", "claim": "a Windows device name is not accepted as a file prefix",
     "file": "tts_engine/dub.py",
     "test": "tests/test_review3.py::test_a_file_prefix_that_cannot_be_a_file_name_is_refused",
     "expect": "red",
     "old": '    if stem in WINDOWS_DEVICES:',
     "new": '    if False:'},
    {"id": "M36", "claim": "the manifest write retries a sharing violation",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_manifest_write_retries_a_sharing_violation",
     "expect": "red",
     "old": '                    if attempt == 4:\n                        raise',
     "new": '                    raise'},
    {"id": "M37", "claim": "no text-mode open() in the package omits its encoding",
     "file": "tests/test_languages.py",
     "test": "tests/test_review3.py::test_no_text_mode_open_in_the_package_omits_its_encoding",
     "expect": "red",
     "old": '        with open(out.report, encoding="utf-8") as fh:',
     "new": '        with open(out.report) as fh:'},
    {"id": "M38", "claim": "a shipped record carries no path of the machine that wrote it",
     "file": "tools/record_claims.py",
     "test": "tests/test_review3.py::test_the_shipped_records_make_no_claim_the_package_cannot_back",
     "expect": "red",
     "old": '    for chunk in strings:',
     "new": '    for chunk in []:'},
    {"id": "M39", "claim": "a gap in the machine-readable list is named in the prose",
     "file": "tools/record_claims.py",
     "test": "tests/test_review3.py::test_the_shipped_records_make_no_claim_the_package_cannot_back",
     "expect": "red",
     "old": '            if gap.get("id", "") not in audit:',
     "new": '            if False:'},
    {"id": "M40", "claim": "the live answer keeps the shape and meaning of the offline one",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_live_answer_keeps_the_shape_and_the_meaning_of_the_offline_one",
     "expect": "red",
     "old": '        voice_catalogue = None if not grouped else [',
     "new": "        languages += [{'tag': t, 'name': t, 'needs_key': False, 'proven': False, 'voices': [], 'note': None} for t in sorted(grouped) if t not in {x for x, _ in PROVEN_LANGUAGES}]\n        voice_catalogue = None if not grouped else ["},
    {"id": "M41", "claim": "a record naming a foreign build while claiming this contract is refused",
     "file": "tools/record_claims.py",
     "test": "tests/test_review3.py::test_the_shipped_records_make_no_claim_the_package_cannot_back",
     "expect": "red",
     "old": '        elif stated != tree_build:',
     "new": '        elif False:'},
    {"id": "M42", "claim": "a record must carry a build line",
     "file": "tools/record_claims.py",
     "test": "tests/test_review3.py::test_the_shipped_records_make_no_claim_the_package_cannot_back",
     "expect": "red",
     "old": '    if not build:\n        findings.append(f"{RECORDS}/{name}: no \'build\' line")\n        return findings',
     "new": '    if not build:\n        return findings'},
    {"id": "M43", "claim": "the archive hash is anchored to its labelled line and to its file name",
     "file": "tools/record_claims.py",
     "test": "tests/test_review3.py::test_the_shipped_records_make_no_claim_the_package_cannot_back",
     "expect": "red",
     "old": '        if not against or digest[:8] not in against.group(1):',
     "new": '        if False:'},
    {"id": "M44", "claim": "this tree's build cannot be pasted into a record about another build",
     "file": "tools/record_claims.py",
     "test": "tests/test_review3.py::test_the_shipped_records_make_no_claim_the_package_cannot_back",
     "expect": "red",
     "old": '        elif not same_contract:',
     "new": '        elif False:'},
    {"id": "M45", "claim": "a record claiming this package says whose archive it names",
     "file": "tools/record_claims.py",
     "test": "tests/test_review3.py::test_the_shipped_records_make_no_claim_the_package_cannot_back",
     "expect": "red",
     "old": '        elif "not the archive that carries" not in text.lower():',
     "new": '        elif False:'},
    {"id": "M46", "claim": "the refusal does not also claim there is no limit",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_published_limit_is_the_one_the_engine_enforces",
     "expect": "red",
     "old": '    entries = {}',
     "new": '    entries = {"limits.max_minutes": "not-enforced"}'},
    {"id": "M47", "claim": "a cancelled run does not call a file it never read verified",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_a_cancelled_run_does_not_call_a_file_it_never_read_verified",
     "expect": "red",
     "old": '                                "verified": False,',
     "new": '                                "verified": True,'},
    {"id": "M48", "claim": "the publish path retries a sharing violation",
     "file": "tts_engine/dub.py",
     "test": "tests/test_review3.py::test_the_publish_path_retries_a_sharing_violation",
     "expect": "red",
     "old": '            if attempt == attempts - 1:\n                raise',
     "new": '            raise'},
    {"id": "M49", "claim": "a capability question does not raise when the network is gone",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_a_live_capability_question_never_raises_and_reports_that_it_is_not_live",
     "expect": "red",
     "old": '                except Exception:\n                    # Widened deliberately',
     "new": '                except ZeroDivisionError:\n                    # Widened deliberately'},
    {"id": "M50", "claim": "a capability answer survives a store it cannot write",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_a_capability_answer_survives_an_unwritable_store",
     "expect": "red",
     "old": '                    except Exception:\n                        pass',
     "new": '                    except ZeroDivisionError:\n                        pass'},
    {"id": "M51", "claim": "an access denial from a reader is waited out, not called permanent",
     "file": "tts_engine/state.py",
     "test": "tests/test_r2.py::test_a_state_write_retries_the_access_denied_a_reader_causes",
     "expect": "red",
     "old": '                        if (getattr(exc, "winerror", None) not in (5, 32, 33)\n                                or attempt == READ_ATTEMPTS - 1):',
     "new": '                        if getattr(exc, "winerror", None) not in (32, 33):'},
    {"id": "M52", "claim": "any failure to answer a capability question becomes a record",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_capabilities_answers_when_the_provider_cannot_be_resolved",
     "expect": "red",
     "old": '        except Exception:\n            # Nothing about the failure is hidden by the record',
     "new": '        except ZeroDivisionError:\n            # Nothing about the failure is hidden by the record'},
    {"id": "M53", "claim": "the published limit covers total_ms and the picture, not only the subtitles",
     "file": "tts_engine/dub.py",
     "test": "tests/test_review3.py::test_a_track_longer_than_the_published_limit_is_refused_whatever_sets_the_length",
     "expect": "red",
     "old": '    if total_ms is not None and total_ms > max_track_ms:',
     "new": '    if False:'},
    {"id": "M54", "claim": "the manifest carries the measurements' date, not today's",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_manifest_regenerates_the_same_bytes_on_another_day",
     "expect": "red",
     "old": '    if dates:\n        return max(dates)',
     "new": '    if dates:\n        return _dt.date.today().isoformat()'},
    {"id": "M55", "claim": "a measured envelope is dated by the artefact it cites",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_an_artefact_recorded_after_the_measurements_file_still_dates_its_own_envelope",
     "expect": "red",
     "old": '    today = at or _recorded_at(ref) or _manifest_date()',
     "new": '    today = at or _manifest_date()'},
    {"id": "M56", "claim": "the note says probed only when a probe answered",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_the_note_never_says_probed_when_nothing_probed",
     "expect": "red",
     "old": '        if probed and grouped:',
     "new": '        if grouped:'},
    {"id": "M57", "claim": "refresh_after is the envelope window, not the catalogue interval",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_refresh_after_is_how_long_a_published_number_stays_usable",
     "expect": "red",
     "old": '            "refresh_after": policy(ENVELOPE_DAYS, "days",',
     "new": '            "refresh_after": policy(24, "hours",'},
    {"id": "M58", "claim": "every check name the source emits is declared",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_every_check_name_the_source_emits_is_declared",
     "expect": "red",
     "old": '    "decoded", "samples_present", "duration_matches_report_within_<tol>ms", "audible",',
     "new": '    "decoded", "samples_present", "duration_matches_report_within_<tol>ms",'},
    {"id": "M59", "claim": "every error code the source emits is declared",
     "file": "tts_engine/contract.py",
     "test": "tests/test_review3.py::test_every_error_code_the_source_emits_is_declared",
     "expect": "red",
     "old": '    "bad_encoding", "bad_timestamp", "binary_missing", "cancelled", "catalogue_unavailable",',
     "new": '    "bad_encoding", "bad_timestamp", "binary_missing", "cancelled",'},
    {"id": "M61", "claim": "the declaration that a run needs ffmpeg and ffprobe is enforced before any work",
     "file": "tts_engine/contract.py",
     "old": '        if missing:\n            return failed([error("binary_missing", m) for m in missing])',
     "new": '        if False:\n            return failed([error("binary_missing", m) for m in missing])',
     "test": "tests/test_declarations.py::test_declares_the_binaries_it_needs_and_their_minimum_version",
     "expect": "red"},
    {"id": "M65", "claim": "the declaration that the named encoding is used is enforced",
     "file": "tts_engine/dub.py",
     "old": "        srt_path, opts.encoding or None)",
     "new": "        srt_path, None)",
     "test": "tests/test_declarations.py::test_declares_the_encodings_it_accepts",
     "expect": "red"},
    {"id": "M70", "claim": "the declaration that synthesis runs in the pool its limit publishes is enforced",
     "file": "tts_engine/contract.py",
     "old": 'max_parallel=int(options.get("max_parallel", 4))',
     "new": 'max_parallel=int(options.get("max_parallel", 8))',
     "test": "tests/test_declarations.py::test_declares_the_concurrency_its_own_limit_publishes",
     "expect": "red"},
    {"id": "M67", "claim": "the declaration that a track past 240 minutes is refused is enforced",
     "file": "tts_engine/dub.py",
     "old": "MAX_TRACK_MS = 4 * 3600 * 1000",
     "new": "MAX_TRACK_MS = 5 * 3600 * 1000",
     "test": "tests/test_declarations.py::test_declares_a_track_longer_than_240_minutes_is_refused_before_work",
     "expect": "red"},
    {"id": "M68", "claim": "the declaration that the engine does not stream is enforced",
     "file": "tts_engine/contract.py",
     "old": '            "live": live_answered,\n            "translates": False,\n            "streaming": False,',
     "new": '            "live": live_answered,\n            "translates": False,\n            "streaming": True,',
     "test": "tests/test_declarations.py::test_declares_no_streaming",
     "expect": "red"},
    {"id": "M69", "claim": "the declaration that a text language no voice covers is refused is enforced",
     "file": "tts_engine/contract.py",
     "old": "            if not any(_covers(v.locale, text_language) for v in voices_for_text):",
     "new": "            if False:",
     "test": "tests/test_declarations.py::test_declares_the_text_languages_it_covers",
     "expect": "red"},
    {"id": "M71", "claim": "the cpu_cores sentence names the limit synthesis actually honours",
     "file": "tts_engine/contract.py",
     "old": "                                    \"issues up to max_parallel concurrent provider requests\"),",
     "new": "                                    \"issues up to many concurrent provider requests\"),",
     "test": "tests/test_declarations.py::test_declares_the_concurrency_its_own_limit_publishes",
     "expect": "red"},
    {"id": "M72", "claim": "a cancel interrupts the provider request in flight instead of waiting for the next boundary",
     "file": "tts_engine/dub.py",
     "old": "            if cancel():\n                stopped_by_caller[\"value\"] = True\n                for task in workers:\n                    task.cancel()\n                return",
     "new": "            if cancel():\n                stopped_by_caller[\"value\"] = True\n                return",
     "test": "tests/test_declarations.py::test_a_cancel_interrupts_an_in_flight_request_and_publishes_nothing",
     "expect": "red"},
    {"id": "M73", "claim": "a subtitle file with no parseable cues is refused rather than run on nothing",
     "file": "tts_engine/dub.py",
     "old": "        raise ValueError(f\"no cues parsed from {srt_path}\")",
     "new": "        pass",
     "test": "tests/test_declarations.py::test_declares_the_subtitle_formats_it_accepts",
     "expect": "red"},
    {"id": "M74", "claim": "a dub produces the markdown report its produces list declares",
     "file": "tts_engine/dub.py",
     "old": "    for key in (\"wav\", \"mp3\", \"srt\", \"words_vtt\", \"report_json\", \"report_md\"):",
     "new": "    for key in (\"wav\", \"mp3\", \"srt\", \"words_vtt\", \"report_json\"):",
     "test": "tests/test_declarations.py::test_declares_the_output_kinds_a_dub_produces",
     "expect": "red"},
    {"id": "M75", "claim": "the cancel poll interval the detection bound is built on is the one the code uses",
     "file": "tts_engine/dub.py",
     "old": "CANCEL_POLL_S = 0.05",
     "new": "CANCEL_POLL_S = 2.0",
     "test": "tests/test_declarations.py::test_declares_a_cancel_is_noticed_within_the_detection_bound",
     "expect": "red"},
    {"id": "M76", "claim": "the machine identity is the digest of the binaries that ran, not the digest of the tree that shipped",
     "file": "tts_engine/contract.py",
     "old": "    text = \"\".join(f\"{b['name']} {b['sha256']}\\n\" for b in known)",
     "new": "    text = build_identity()",
     "test": "tests/test_records.py::test_the_machine_identity_is_the_bytes_not_the_tree",
     "expect": "red"},
    {"id": "M77", "claim": "the aggregate duration tolerance the sentence quotes is the one verify.py compares",
     "file": "tts_engine/contract.py",
     "old": "AGGREGATE_DURATION_ERROR_MS = 250",
     "new": "AGGREGATE_DURATION_ERROR_MS = 500",
     "test": "tests/test_records.py::test_the_verification_sentence_quotes_the_tolerances_the_code_compares",
     "expect": "red"},
    {"id": "M60", "claim": "a hyphenated error code is documented too",
     "file": "tts_engine/contract.py",
     "test": "tests/test_r3.py::test_every_emitted_error_code_is_documented",
     "expect": "red",
     "old": 'error("mux"',
     "new": 'error("brand-new-code"'},
# --- the control: a comment changes no behaviour and must stay green
    {"id": "C00", "claim": "inert control: a comment inside the same function changes nothing",
     "file": "tts_engine/dub.py", "test": LOCK_TEST, "expect": "green",
     "old": "    handle = api.open_process(pid)",
     "new": "    # inert control: this comment changes no behaviour\n    handle = api.open_process(pid)"},
]


def _sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


# A record ships, so it may not carry a path from the machine that produced it. A
# failing assertion can quote one (a pytest tmp_path, an interpreter path), so the
# recorded text is scrubbed here rather than trusted to be tidy at every test.
_PATHISH = re.compile(r"(/[A-Za-z0-9_.-]+)+/?")


def _scrub(text: str) -> str:
    return _PATHISH.sub("<path>", text)


def _sources() -> list:
    """Every shipped .py, from the policy, in the one spelling it uses.

    This used to walk the same three directories itself. Two lists that agree today
    are two lists that will disagree later, and the symptom would be a baseline that
    fails every entry at once, which is the defect the separator fix was for.
    """
    import archive_policy

    return archive_policy.python_sources(ROOT)


def write_baseline() -> int:
    data = {rel: _sha(os.path.join(ROOT, rel)) for rel in _sources()}
    os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
    with open(BASELINE, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
    print(f"baseline written for {len(data)} source files")
    return 0


def check_clean(targets) -> list:
    """Every file this run will touch must match the baseline, or nothing runs."""
    problems = []
    if os.path.exists(JOURNAL):
        try:
            with open(JOURNAL, encoding="utf-8") as fh:
                left = json.load(fh)
            problems.append(
                f"a previous run died with a mutation in flight: {left.get('id')} left "
                f"{left.get('file')} mutated; restore it from the archive before running again")
        except (OSError, ValueError):
            problems.append("a journal from a previous run exists and cannot be read")
    if not os.path.exists(BASELINE):
        problems.append(f"no baseline at {os.path.relpath(BASELINE, ROOT)}; write one from a "
                        f"clean tree with --write-baseline")
        return problems
    with open(BASELINE, encoding="utf-8") as fh:
        baseline = json.load(fh)
    for rel in targets:
        want = baseline.get(rel)
        if want is None:
            problems.append(f"{rel} is not in the baseline")
        elif _sha(os.path.join(ROOT, rel)) != want:
            problems.append(f"{rel} does not match the baseline: the tree is not the archive")
    return problems


def _clear_caches() -> None:
    for base, dirs, _files in os.walk(ROOT):
        for name in list(dirs):
            if name == "__pycache__":
                shutil.rmtree(os.path.join(base, name), ignore_errors=True)
                dirs.remove(name)


def _run(test: str) -> tuple:
    _clear_caches()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                           test], cwd=ROOT, capture_output=True, text=True, env=env, timeout=600)
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _observed(output: str) -> str:
    """What the table says the mutation produced.

    A message after the exception name says the most. An assertion whose message
    is a multi-line tuple leaves the first line as a bare "AssertionError:", which
    tells a reader nothing, so in that case fall back to pytest's own assertion
    line - it names the values that disagreed, which is the fact the entry exists
    to record.
    """
    e_lines = []
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("E ") and len(stripped) > 3:
            e_lines.append(stripped[2:].strip())
    for text in e_lines:
        named = re.match(r"^\w*(Error|Exception|Failed)\b:?\s*(.*)$", text)
        if named and named.group(2).strip():
            return text[:240]
    for text in e_lines:
        if re.match(r"^assert\b.*[=<>!]", text):
            return text[:240]
    for text in e_lines:
        if text:
            return text[:240]
    for line in output.splitlines():
        if line.startswith("FAILED"):
            return line.strip()[:240]
    tail = output.strip().splitlines()
    return tail[-1][:240] if tail else "no output"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(ROOT, "records", "mutation-table.json"))
    ap.add_argument("--md", default=os.path.join(ROOT, "records", "mutation-table.md"))
    ap.add_argument("--only", default="")
    ap.add_argument("--partial-record", action="store_true",
                    help="run a subset and write its rows to a scratch file, never to the record")
    ap.add_argument("--write-baseline", action="store_true")
    args = ap.parse_args()
    if args.write_baseline:
        return write_baseline()

    wanted = {i.strip() for i in args.only.split(",") if i.strip()}
    entries = [e for e in TABLE if not wanted or e["id"] in wanted]
    problems = check_clean({e["file"] for e in entries})
    if problems:
        for problem in problems:
            print("REFUSED:", problem)
        return 2

    with open(BASELINE, encoding="utf-8") as fh:
        baseline = json.load(fh)

    rows, ok = [], True
    for entry in entries:
        path = os.path.join(ROOT, entry["file"])
        original = open(path, encoding="utf-8").read()
        before_size = len(original.encode("utf-8"))
        if original.count(entry["old"]) != 1:
            rows.append(dict(entry, verdict="HARNESS",
                             observed=(f"the snippet appears {original.count(entry['old'])} "
                                       f"times, not once"),
                             size_before=before_size, size_after=None, size_equal=None))
            ok = False
            continue
        with open(JOURNAL, "w", encoding="utf-8") as fh:
            json.dump({"id": entry["id"], "file": entry["file"]}, fh)
        try:
            mutated = original.replace(entry["old"], entry["new"])
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(mutated)
            after_size = len(mutated.encode("utf-8"))
            code, output = _run(entry["test"])
        finally:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(original)
            os.remove(JOURNAL)
        restored = _sha(path) == baseline[entry["file"]]
        verdict = "red" if code != 0 else "green"
        if not restored:
            verdict = "RESTORE-FAILED"
            ok = False
        elif entry["expect"] == "gap":
            verdict = "GAP" if verdict == "green" else "UNEXPECTED-RED"
            if verdict != "GAP":
                ok = False
        elif verdict != entry["expect"]:
            ok = False
        observed = entry.get("gap") if entry["expect"] == "gap" else (
            _observed(output) if code else "passed")
        rows.append(dict(entry, verdict=verdict, observed=_scrub(observed), size_before=before_size,
                         size_after=after_size, size_equal=after_size == before_size))

    reds = sum(1 for r in rows if r["verdict"] == "red")
    gaps = sum(1 for r in rows if r["verdict"] == "GAP")
    greens = sum(1 for r in rows if r["verdict"] == "green")
    summary = (f"{len(rows)} entries: {reds} red, {gaps} declared gap"
               f"{'' if gaps == 1 else 's'}, {greens} control green")
    os.makedirs(os.path.dirname(args.json), exist_ok=True)
    # A partial run must not write the shipped record. It used to: one `--only` run rewrote
    # records/mutation-table.json with two rows, and the next pack was 11 KB short of the
    # table it claimed. The record is written to a temporary path and moved into place only
    # when every entry in the table ran, and a partial run refuses unless it says so.
    if wanted and not args.partial_record:
        print("REFUSED: --only writes no record. The shipped record must describe the whole "
              "table; pass --partial-record to run a subset and leave the record alone.")
        return 3
    if wanted and args.partial_record:
        print("note: a partial run, and the record is untouched: %d of %d entries ran"
              % (len(rows), len(TABLE)))
    record_path = args.json if not wanted else os.path.join(
        os.path.dirname(args.json), ".mutation-table.partial.json")
    tmp_record = record_path + ".tmp"
    with open(tmp_record, "w", encoding="utf-8") as fh:
        # The record is shipped, so it must not carry this machine's path: the manifest
        # build value recomputes from the archive, and a path baked into a shipped file
        # would make it recompute only in the tree that wrote it. The run prints the
        # absolute path instead, where a reader of the console can see it.
        json.dump({"ran_in": "<package root>", "summary": summary, "rows": rows}, fh,
                  indent=2)
    if len(rows) != len(TABLE) and not wanted:
        print("REFUSED: the record would carry %d rows and the table has %d"
              % (len(rows), len(TABLE)))
        os.remove(tmp_record)
        return 3
    os.replace(tmp_record, record_path)
    lines = ["# Mutation table", "",
             "One mutation per claim, each naming the test that must go red. Every entry was",
             "run from a fresh extraction of the archive, with `__pycache__` cleared and",
             "`PYTHONDONTWRITEBYTECODE=1`, and every restore was verified by sha256 against",
             "`records/mutation-baseline.json` rather than against this run's own copy.",
             "`size same` marks an entry whose byte count did not change - the case where",
             "cached bytecode could hide a mutation. Reproduce with",
             "`python3 tools/mutation_check.py`; it refuses to run on a tree that does not",
             "match the baseline.", "",
             "| id | claim | file | expected | observed | bytes before -> after | size same |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for row in rows:
        lines.append("| {id} | {claim} | `{file}` | {expect} | **{verdict}** - {observed} | "
                     "{size_before} -> {size_after} | {same} |".format(
                         same="YES" if row.get("size_equal") else "no", **row))
    lines += ["", f"**{summary}**", ""]
    with open(args.md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))
    for row in rows:
        # "no-bytecode" is printed per entry, not only promised in the docstring: a reader
        # must be able to tell a real green from one that could have been read off a .pyc.
        print(f"{row['id']}  {row['verdict']:<8} no-bytecode "
              f"size {row['size_before']}->{row['size_after']}"
              f"{' SAME' if row.get('size_equal') else ''}  {row['observed'][:100]}")
    print("\nroot:", ROOT)
    print(summary)
    print("verdict:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
