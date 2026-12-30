"""Re-run the mutation table that says the tests can fail for their own defect.

A table that lives on the builder's disk is a claim, not evidence. This one ships
with the package, takes an extraction of the archive to compare against, and does
the whole discipline itself so nobody has to remember it:

  - every __pycache__ is cleared before every run, and PYTHONDONTWRITEBYTECODE=1 is
    set, because a stale .pyc will happily answer a size-and-mtime-preserving edit
    and the test then passes without the mutation ever being imported;
  - the file's byte size is recorded before and after the mutation, and an entry
    whose size did not change is flagged, since that is the entry a stale cache can
    lie about;
  - every restore is verified by sha256 against the extraction, never by size or
    mtime;
  - an inert control, a comment that changes no behaviour, must come out green, so
    a table cannot be all-red because the harness itself is broken.

    python3 tools/mutation_table.py /tmp/pristine-20261226T075359Z
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# name, file, exact text to replace, replacement, test selector, expected outcome
ENTRIES = [
    ("control_inert_comment", "ocr_engine/engine.py",
     '            total = int(info.get("frames_due") or len(pages))',
     '            # inert control: no behaviour change\n'
     '            total = int(info.get("frames_due") or len(pages))',
     "one_frame_shortfall", "green"),
    ("one_frame_tolerance_reaches_the_readback", "ocr_engine/engine.py",
     '                expect = {"frames": len(pages)}',
     "                pass  # MUTATION",
     "one_frame_shortfall", "red"),
    ("page_path_gets_its_own_error_code", "ocr_engine/engine.py",
     '                result["errors"] = [{"code": tesseract_error_code(exc),\n'
     '                                     "detail": str(exc)}]\n'
     "                return",
     '                result["errors"] = [{"code": "tesseract_missing",\n'
     '                                     "detail": str(exc)}]\n'
     "                return",
     "missing_configs_is_model_missing_on_a_picture", "red"),
    ("video_configs_guard_removed", "ocr_engine/engine.py",
     "            reader.tesseract.check_model_major()\n"
     "            reader.tesseract.check_output_configs()",
     "            pass  # MUTATION",
     "without_configs_is_refused_on_the_video_path", "red"),
    ("a_requested_language_is_not_checked", "ocr_engine/engine.py",
     "                reader.tesseract.check_model_major()\n"
     "                reader.tesseract.check_output_configs()\n"
     "                reader.tesseract.require_lang(config.lang)",
     "                reader.tesseract.check_model_major()\n"
     "                reader.tesseract.check_output_configs()",
     "did_not_load", "red"),
    ("the_result_stops_naming_its_models", "ocr_engine/engine.py",
     '        return {"binary": find_binary(config.binary), "tessdata": record}',
     '        return {"binary": find_binary(config.binary),\n'
     '                "tessdata": str(find_tessdata(config.tessdata))}',
     "where_its_models", "red"),
    ("staging_drops_the_configs", "ocr_engine/tesseract.py",
     "            shutil.copytree(item, target / item.name, dirs_exist_ok=True)",
     "            pass  # MUTATION: the configs do not travel",
     "staging_copies", "red"),
    ("the_binary_is_not_asked_about_the_model", "ocr_engine/tesseract.py",
     "        resolvable = self.list_langs()\n"
     "        unloadable = [part for part in str(model).split(\"+\")\n"
     "                      if part and part not in resolvable]",
     "        resolvable = set(available)\n"
     "        unloadable = []",
     "asked_whether", "red"),
    ("the_reads_stderr_is_not_read", "ocr_engine/tesseract.py",
     '            for marker in ("Failed loading language", "Error opening data file",',
     '            for marker in ():',
     "cannot_load", "red"),
    ("one_character_counts_as_a_page_of_text", "ocr_engine/engine.py",
     '                and len(text.strip()) < 2 and found in (IMAGE_FORMATS + ("pdf",)):',
     '                and not text.strip() and found in (IMAGE_FORMATS + ("pdf",)):',
     "one_character_of_noise", "red"),
    ("an_unreadable_model_escapes_as_an_oserror", "ocr_engine/tesseract.py",
     "        except OSError as exc:\n"
     "            # a model nobody can read is a named failure, not an internal error: the",
     "        except ValueError as exc:\n"
     "            # a model nobody can read is a named failure, not an internal error: the",
     "cannot_be_read", "red"),
    ("bare_number_in_the_manifest", "ocr_engine/docs.py",
     '"supported_majors": [str(m) for m in const.TESSERACT_SUPPORTED_MAJORS],',
     '"supported_majors": list(const.TESSERACT_SUPPORTED_MAJORS),',
     "bare_number", "red"),
    ("probe_uses_the_container_duration", "ocr_engine/video.py",
     '"video_duration": video_seconds if video_seconds is not None else duration',
     '"video_duration": duration',
     "audio_outlasts", "red"),
    ("a_hung_tesseract_escapes", "ocr_engine/tesseract.py",
     "            except subprocess.TimeoutExpired:",
     "            except subprocess.TimeoutExpired as exc:\n                raise exc",
     "hung_tesseract", "red"),
    ("the_digit_warning_is_keyed_to_the_language_again", "ocr_engine/engine.py",
     "    return _arabic_in(languages) and _digit_count(text) > 0",
     "    return _arabic_in(languages)",
     "digit_warning_needs_digits", "red"),
    ("the_digit_warning_is_keyed_to_the_digits_alone", "ocr_engine/engine.py",
     "    return _arabic_in(languages) and _digit_count(text) > 0",
     "    return _digit_count(text) > 0",
     "digit_warning_needs_digits", "red"),
    ("the_cancel_never_reaches_the_recogniser", "ocr_engine/pipeline.py",
     "        return self.tesseract.ocr(img, lang=lang, psm=psm, cancel=cancel)",
     "        return self.tesseract.ocr(img, lang=lang, psm=psm)",
     "cancel_reaches_a_running_recogniser", "red"),
    ("a_stopped_read_reports_a_failure", "ocr_engine/tesseract.py",
     '                raise Cancelled("the read was cancelled while tesseract was working "',
     '                raise TesseractError("the read was cancelled while tesseract was working "',
     "cancel_kills_a_running_recogniser", "red"),
    ("a_path_outside_the_work_directory_is_not_brought_in", "ocr_engine/tesseract.py",
     "                if given.resolve().parent != Path(tmpdir).resolve():",
     "                if False:",
     "path_outside_the_work_directory", "red"),
    ("a_policy_expiry_follows_the_clock", "ocr_engine/envelope.py",
     '            "expires_at": expiry(package_anchor(), days), "sample": None,',
     '            "expires_at": expiry(None, days), "sample": None,',
     "policy_expiry_does_not_move", "red"),
    ("a_not_applicable_entry_names_a_field_with_a_value", "ocr_engine/docs.py",
     "NOT_APPLICABLE_CAPABILITIES = [",
     "NOT_APPLICABLE_CAPABILITIES = [\n"
     "    {\"field\": \"costs[].codecs\",\n"
     "     \"reason\": \"codecs describes the streams a row's conversion involves\"},",
     "not_applicable_entry_names_a_field", "red"),
    ("the_pixel_cap_is_not_read_on_the_image_path", "ocr_engine/imageops.py",
     "        if opened.width * opened.height > cap:",
     "        if False:",
     "page_over_the_pixel_cap", "red"),
    ("the_frame_budget_has_no_ceiling", "ocr_engine/engine.py",
     "        if budget > const.MAX_FRAMES:",
     "        if False:",
     "frame_budget_past_the_limit", "red"),
    ("a_rate_above_the_declared_one_is_attempted", "ocr_engine/engine.py",
     "        if not 0 < fps <= const.FRAMES_PER_SECOND:",
     "        if False:",
     "rate_above_the_declared", "red"),
    ("a_version_change_expires_nothing", "ocr_engine/measurements.py",
     '    return str(rec.get("engine_version") or "") == VERSION',
     "    return True",
     "version_change_expires", "red"),
    ("the_error_code_is_chosen_by_substring", "ocr_engine/engine.py",
     '            result["errors"] = [{"code": getattr(exc, "code", "video_undecodable"),',
     '            result["errors"] = [{"code": ("video_length_unknown" if "ffprobe" in str(exc) else "video_undecodable"),',
     "error_code_does_not_depend", "red"),
    ("a_state_write_escapes_run", "ocr_engine/engine.py",
     "            except (StateUnwritableError, OSError) as exc:",
     "            except ZeroDivisionError as exc:",
     "state_store_that_cannot_be_written", "red"),
    ("a_machine_fault_is_reported_as_an_engine_fault", "ocr_engine/engine.py",
     "        except OSError as exc:\n"
     "            # a machine fault reported as an engine fault",
     "        except ZeroDivisionError as exc:\n"
     "            # a machine fault reported as an engine fault",
     "an_oserror_in_the_run", "red"),
    ("an_emitted_code_is_undeclared", "ocr_engine/docs.py",
     '                {"code": "image_too_large", "note": "an image is over the declared pixel cap"},\n',
     "",
     "every_code_the_engine_emits_is_declared", "red"),
    ("a_run_writes_beside_the_package", "ocr_engine/engine.py",
     '        self.state.record_job({"job_id": job_id, "operation": operation,',
     '        (__import__("pathlib").Path(__file__).parent / "MUT.log").write_text("x")\n'
     '        self.state.record_job({"job_id": job_id, "operation": operation,',
     "nothing_beside_the_package", "red"),
]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _clear_caches() -> int:
    """Remove every __pycache__ and return how many there were.

    A stale .pyc answers a size-and-mtime-preserving edit, so an entry can report a
    green where the mutated module was never imported. The count is printed for
    every entry, because a reader cannot otherwise tell a real green from one read
    off a cache."""
    caches = list(ROOT.rglob("__pycache__"))
    for cache in caches:
        shutil.rmtree(cache, ignore_errors=True)
    leftover = list(ROOT.rglob("__pycache__"))
    if leftover:
        raise SystemExit(f"a __pycache__ survived clearing: {leftover[:3]}")
    return len(caches)


def _env(tessdata: Path) -> dict:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONPATH"] = str(ROOT)
    # never let find_tessdata fall back to the system models: a run that reads with
    # somebody else's models can pass for a reason that has nothing to do with the
    # mutation
    env["OCR_TESSDATA"] = str(tessdata)
    return env


def _collected(selector: str, tessdata: Path) -> int:
    """How many tests the selector actually selects.

    A selector that matches nothing exits 5, and a table that read exit 5 as red
    would be a table of reds pointing at tests that no longer exist. So the count is
    checked before the run, and zero is a hard error rather than a red entry."""
    proc = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q",
                           str(ROOT / "tests"), "-k", selector,
                           "-p", "no:cacheprovider"],
                          cwd=str(ROOT), env=_env(tessdata), capture_output=True,
                          text=True, timeout=600)
    return sum(1 for line in (proc.stdout or "").splitlines() if "::" in line)


def _run(selector: str, tessdata: Path) -> bool:
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q", str(ROOT / "tests"),
                           "-k", selector, "-p", "no:cacheprovider"],
                          cwd=str(ROOT), env=_env(tessdata), capture_output=True,
                          text=True, timeout=600)
    if proc.returncode == 5:
        raise SystemExit(f"selector {selector!r} selected no tests (pytest exit 5): "
                         f"a red here would be a red pointing at nothing")
    return proc.returncode == 0


def main(pristine: str) -> int:
    reference = Path(pristine).resolve()
    if not (reference / "ocr_engine").is_dir():
        raise SystemExit(f"{reference} does not hold an extracted ocr_engine/")
    # the whole engine against the extraction, not only the entry's own file: a
    # dirty file elsewhere is cheap to catch here and expensive to explain later
    for path in sorted((ROOT / "ocr_engine").glob("*.py")):
        if _sha(path) != _sha(reference / "ocr_engine" / path.name):
            raise SystemExit(f"ocr_engine/{path.name} does not match the extraction; "
                             f"start from a clean tree")
    tessdata = ROOT / "tessdata"
    if not tessdata.is_dir():
        tessdata = reference / "tessdata"
    if not tessdata.is_dir():
        raise SystemExit("no tessdata in the tree or in the extraction: the tests "
                         "would run against the system models, so this table would "
                         "not mean what it says")

    rows = []
    for name, rel, old, new, selector, expected in ENTRIES:
        target = ROOT / rel
        before_hash = _sha(target)
        if before_hash != _sha(reference / rel):
            raise SystemExit(f"{rel} does not match the extraction before {name}; "
                             f"start from a clean tree")
        selected = _collected(selector, tessdata)
        if selected != 1:
            raise SystemExit(f"{name}: selector {selector!r} selects {selected} tests, "
                             f"not 1")
        size_before = target.stat().st_size
        text = target.read_text(encoding="utf-8")
        if text.count(old) != 1:
            raise SystemExit(f"{name}: the text to replace appears "
                             f"{text.count(old)} times in {rel}")
        target.write_text(text.replace(old, new, 1), encoding="utf-8")
        size_after = target.stat().st_size
        # the mutation is on disk, and it is what the run will import: the text is
        # read back from the file rather than trusted from the write, and no
        # bytecode survives to answer in its place
        if new not in target.read_text(encoding="utf-8"):
            raise SystemExit(f"{name}: the mutation is not in {rel} on disk")
        caches = _clear_caches()
        passed = _run(selector, tessdata)
        shutil.copy2(reference / rel, target)
        # the entry above writes a file into the package to prove the "nothing beside
        # the package" test can fail; the harness that created it removes it, so the
        # tree is left as it was found
        (ROOT / "ocr_engine" / "MUT.log").unlink(missing_ok=True)
        if _sha(target) != before_hash:
            raise SystemExit(f"{name}: the restore did not reproduce the file")
        _clear_caches()
        observed = "green" if passed else "red"
        rows.append((name, size_before, size_after, size_before == size_after,
                     observed, expected, observed == expected, caches))

    print(f"{'mutation':44s} {'bytes before':>12s} {'after':>10s} {'same':>5s} "
          f"{'caches':>6s} {'observed':>8s} {'expected':>8s} {'ok':>4s}")
    for row in rows:
        print(f"{row[0]:44s} {row[1]:12d} {row[2]:10d} {str(row[3]):>5s} "
              f"{row[7]:6d} {row[4]:>8s} {row[5]:>8s} {str(row[6]):>4s}")
    size_preserving = [row[0] for row in rows if row[3]]
    print("size-preserving entries (re-check these by hand):",
          ", ".join(size_preserving) if size_preserving else "none")
    print("bytecode: PYTHONDONTWRITEBYTECODE=1 for every run, and the 'caches' "
          "column is how many __pycache__ directories were removed before that "
          "entry ran, so no entry could have answered from a stale .pyc")
    print("all as expected:", all(row[6] for row in rows))
    return 0 if all(row[6] for row in rows) else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    raise SystemExit(main(sys.argv[1]))
