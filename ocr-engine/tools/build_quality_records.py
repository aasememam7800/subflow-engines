"""Rebuild ocr_engine/measurements.json from the reports.

Every row this tool writes comes from an artefact under reports/, and the two facts a
row must not invent come from that artefact: when the numbers were taken (the report's
own measured_at) and which installation took them (the report's measured_on, written by
the bench tool that ran). The rebuild reads const.VERSION for nothing: a row stamped
with the rebuilder's version claims the rebuilder measured it.

The whole table is rebuilt here, cost rows included, so that "the table is rebuilt from
reports/" is a fact about every row and not a sentence about the quality rows.

Rebuild the quality records in ocr_engine/measurements.json from the reports.

Every number the manifest publishes about page reading comes from here, and
here reads only files that tools/bench_pages.py and tools/check_digits.py
wrote. Nothing is typed in by hand.

    python3 tools/build_pages_corpus.py  (once, builds .cache/pages)
    python3 tools/bench_pages.py --reads 2
    python3 tools/check_digits.py
    python3 tools/build_quality_records.py
"""
from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ocr_engine import const  # noqa: E402

TARGET = ROOT / "ocr_engine" / "measurements.json"


def _page_record(tag: str) -> dict | None:
    path = ROOT / "reports" / f"bench_pages_{tag}.json"
    if not path.exists():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    rows = [row for row in report["rows"] if row.get("status") == "ok"]
    if not rows:
        return None
    conditions = {name: max(block["cer_values"]) for name, block in
                  report["conditions"].items()}
    raw_conditions = {name: max(block["raw_values"]) for name, block in
                      report["conditions"].items()}
    return {
        "id": f"quality.read.named.{tag}",
        # the date is the ARTEFACT's, never the rebuild's clock: a record stamped with
        # the run clock claims today measured yesterday's pages, and that is the defect
        # this tool shipped for a night. A report with no date keeps the date the record
        # already carries, and says so rather than inventing one.
        "recorded_at": report.get("measured_at")
                       or _existing_recorded_at(f"quality.read.named.{tag}"),
        "engine_version": report.get("engine_version")
                          or _existing_field(f"quality.read.named.{tag}", "engine_version"),
        "measured_on": _stamp(report),
        "unit": "cer",
        "values": sorted(row["cer"] for row in rows),
        "raw_values": sorted(row["raw_cer"] for row in rows),
        "n": len(rows),
        "conditions": conditions,
        "raw_conditions": raw_conditions,
        # numerals by value: a repair of ١٥٠٠ to 1500 moves this, a repair to other
        # digits does not, so the two rates together can tell the cases apart
        "by_value_conditions": {name: max(block.get("cer_by_value_values") or [0.0])
                                for name, block in report["conditions"].items()},
        "reads_per_condition": report["reads_per_condition"],
        "evidence": f"{len(rows)} reads of two {tag} pages, "
                    f"{report['reads_per_condition']} per condition, raw and "
                    f"normalised character error against the known text, rows in "
                    f"reports/bench_pages_{tag}.json",
        "how_to_reproduce": f"python3 tools/bench_pages.py --langs {tag} --reads 2",
    }


def _repair_summary() -> dict | None:
    """What the repair pass actually changed, from its own report."""
    path = ROOT / "reports" / "numerals_repair.json"
    if not path.exists():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    return {
        "cases": [{"expected": row["expected"], "first": row["first"],
                   "after_repair": row["after_repair"],
                   "repairs": len(row["repairs"])} for row in report["cases"]],
        "arabic_page_changed": any(row.get("repairs") for row in report.get("page") or []),
        "what_it_fixes": "a run of Latin digits the Arabic model misread, where the "
                         "second read agrees on length and is more confident; it does "
                         "not recover Arabic-Indic digits",
    }


def _numerals_record() -> dict | None:
    path = ROOT / "reports" / "digits_ar.json"
    if not path.exists():
        return None
    report = json.loads(path.read_text(encoding="utf-8"))
    cases = report["cases"]
    exact = [1.0 if row["exact"] else 0.0 for row in cases]
    return {
        "id": "quality.numerals.ar",
        # the artefact's own date, or the date the record already carries - never the
        # rebuild's clock. This was the third site stamping the run time, after the page
        # records and the memory records.
        "recorded_at": report.get("measured_at")
                       or _existing_recorded_at("quality.numerals.ar"),
        "engine_version": report.get("engine_version")
                          or _existing_field("quality.numerals.ar", "engine_version"),
        "measured_on": _stamp(report),
        "unit": "case",
        "values": exact,
        "n": len(cases),
        "exact_cases": int(sum(exact)),
        "psms_tried": sorted({row["psm"] for row in cases}),
        "cases": [{"expected": row["expected"], "observed": row["observed"],
                   "psm": row["psm"], "confidence": row["confidence"]}
                  for row in cases],
        "evidence": "clean single lines rendered from NotoSansArabic at 48 px, read "
                    "with lang=ara at psm 3, 6 and 7; a line the model cannot read "
                    "at any segmentation mode is a model limit, not a segmentation one",
        "tried": [
            "digits-only character whitelist (Latin and Arabic-Indic, with separators)",
            "classify_bln_numeric_mode=1 (numeric classification)",
            "ara+eng and eng with the whitelist",
            "per-glyph reads at psm 10 after column segmentation",
            "a second read of the digit region with the repair pass in "
            "ocr_engine/numerals.py",
        ],
        "repair": _repair_summary(),
        "how_to_reproduce": "python3 tools/check_digits.py && python3 tools/bench_numerals.py",
    }


def _existing_field(record_id: str, field: str) -> str:
    """A field the record already carries, for an artefact that names none.

    The test for every assignment in this file: does the value describe the MEASUREMENT?
    If it does, it comes from the artefact that made it, or from the record that already
    holds it - never from the tool doing the rebuilding."""
    document = json.loads(TARGET.read_text(encoding="utf-8"))
    for row in document["records"]:
        if str(row.get("id") or "") == record_id:
            return str(row.get(field) or "")
    return ""


def _existing_recorded_at(record_id: str) -> str:
    """The date the record already carries, for an artefact that names none."""
    document = json.loads(TARGET.read_text(encoding="utf-8"))
    for row in document["records"]:
        if str(row.get("id") or "") == record_id:
            return str(row.get("recorded_at") or "")
    return ""


def _upsert(rows: list, rec: dict) -> None:
    """Replace the row with this id, or append it. The table is a list of rows."""
    for index, row in enumerate(rows):
        if str(row.get("id") or "") == str(rec.get("id") or ""):
            rows[index] = rec
            return
    rows.append(rec)


def _refresh_memory(records: list) -> list[str]:
    """Rebuild the memory records from reports/memory.json.

    The published figures were the ones written when the file was first made, and
    the measurement had moved on: peak 95.7 -> 97.2 MB and the single image read
    43.7 -> 64.6 MB, which is the unsafe direction, since a router reading a memory
    cost too low starts a job the machine cannot hold."""
    path = ROOT / "reports" / "memory.json"
    if not path.exists():
        return []
    memory = json.loads(path.read_text(encoding="utf-8"))
    written = []
    # THE FIRST PASS IS THE MEASUREMENT, and the record says so rather than carrying three
    # readings that look like three runs. VmHWM never falls, so passes 2 and 3 in the same
    # process re-read the mark pass 1 left (the artefact keeps all three, and the marks each
    # pass started from, as evidence of that). Publishing the median of them was a median of
    # a growing process, which overstates the requirement and is the same defect as a
    # measurement of one wearing a median's name, one layer down.
    published = memory.get("peak_rss_mb")
    if published is None:
        return []
    evidence = ("one 1280x200 image read, then a 10 s 1280x720 video at 2 fps with 2 "
                "workers, in one process; the FIRST pass is published, because VmHWM is a "
                "process high-water mark and does not fall")
    rows = [("cost.memory", evidence),
            ("cost.memory.peak",
             "the peak of the run above, which is the larger of the image and video passes, "
             "from the same first pass")]
    for rid, why in rows:
        row = next((r for r in records if str(r.get("id") or "") == rid), None)
        if row is None:
            continue
        _upsert(records, {**row, "recorded_at": memory.get("measured_at") or row.get("recorded_at", ""),
                          "values": [float(published)], "n": 1,
                          "evidence": why,
                          "sample": f"one pass ({float(published):g} MB): " + why,
                          "note": str(memory.get("why_one_pass_and_not_three")
                                      or "one pass published; the artefact carries every pass"),
                          "n_note": ("n is 1 because one pass is one independent measurement; "
                                     "a child process per figure would earn a median and is a "
                                     "separate measurement, not a rewrite"),
                          "engine_version": memory.get("engine_version")
                                            or row.get("engine_version", ""),
                          "measured_on": _stamp(memory),
                          "how_to_reproduce": "python3 tools/measure_memory.py"})
        written.append(rid)
    return written


# The vocabulary a row is joined to its published cost on, declared once and written
# into every row. format and intent are the pair a gate joins on; status says what the
# numbers are evidence OF:
#   verified    this row backs a cost row the manifest publishes
#   supporting  a verified measurement that backs something else, and no cost row
# A row with no entry here is refused rather than defaulted: a table row that cannot be
# joined to anything is a number nobody can trace.
ROW_SHAPE = {
    "cost.read.named": ("image", "language_supplied", "verified"),
    "cost.read.auto": ("image", "auto_detect", "verified"),
    "cost.read.pdf_page": ("pdf", "auto_detect", "verified"),
    "cost.read.video_10s": ("video", "language_supplied", "verified"),
    "cost.read.video_10s_band": ("video", "language_supplied_band", "verified"),
    "cost.read.video_10s_full_parallel": ("video", "language_supplied_parallel", "verified"),
    "cost.read.video_10s_band_parallel": ("video", "language_supplied_band_parallel", "verified"),
    "cost.calibrate": ("image", "calibration", "supporting"),
    "cost.memory": ("video", "memory_of_a_run", "supporting"),
    "cost.memory.peak": ("video", "memory_peak", "supporting"),
    "size.models.core": ("model", "installed_size", "supporting"),
    "quality.numerals.ar": ("image", "numeral_quality", "supporting"),
}
for _tag in (row["tag"] for row in const.LANGUAGES):
    ROW_SHAPE[f"cost.read.named.{_tag}"] = ("image", "language_supplied", "verified")
    ROW_SHAPE[f"quality.read.named.{_tag}"] = ("image", "read_quality", "supporting")


def _report(path) -> dict | None:
    path = ROOT / "reports" / path
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _stamp(report: dict) -> str:
    """The installation a report names, translated through the identity's own rename rule.

    A stamp is evidence, so it is not invented here: it comes from the artefact, and the only
    change made to it is the translation of a previous naming rule into the current one."""
    from ocr_engine.identity import migrate
    return migrate(str(report.get("measured_on") or ""))


def _cost_from(rid: str, report_name: str, *, values_of, unit: str, evidence: str,
               reproduce: str) -> dict | None:
    """One cost row, rebuilt from the report that measured it."""
    report = _report(report_name)
    if not report:
        return None
    values = values_of(report)
    if not values:
        return None
    return {
        "id": rid,
        "recorded_at": report.get("measured_at") or _existing_recorded_at(rid),
        "engine_version": report.get("engine_version")
                          or _existing_field(rid, "engine_version"),
        "measured_on": _stamp(report),
        "unit": unit,
        "values": values,
        "n": len(values),
        "evidence": evidence,
        "how_to_reproduce": reproduce,
    }


def _values_of(rid: str):
    """Where this report keeps its per-run numbers. One function per shape, chosen by
    the row, so a wrong reader fails loudly on the report it was pointed at."""
    if rid == "cost.read.auto":
        return lambda rep: [row["ms"] for row in rep["rows"]]
    if rid == "cost.calibrate":
        return lambda rep: list(rep["calibration_ms"]["values"])
    return lambda rep: list(rep["values"])


def _cost_records() -> list:
    """Every cost row, from the report that measured it. None where no report exists."""
    out = []
    named = _cost_from(
        "cost.read.named", "bench9_explicit.json",
        values_of=lambda rep: [row["ms"] for row in rep["rows"]],
        unit="ms/image",
        evidence="80 timed reads in per-script mode over 9 languages and 4 conditions, "
                 "every row in reports/bench9_explicit.json",
        reproduce="python3 tools/bench.py .cache/corpus9 --lang per-script --workers 2 "
                  "--json reports/bench9_explicit.json")
    if named:
        out.append(named)
    for row in const.LANGUAGES:
        tag = row["tag"]
        rec = _cost_from(
            f"cost.read.named.{tag}", f"bench_lang_{tag}.json",
            values_of=lambda rep: list(rep["cost"]["values"]),
            unit="ms/image",
            evidence=f"3 timed reads through run() of the clean {tag} line, rows in "
                     f"reports/bench_lang_{tag}.json",
            reproduce="python3 tools/bench_languages.py")
        if rec:
            out.append(rec)
    for rid, name, unit, evidence, reproduce in (
        ("cost.read.auto", "bench_auto.json", "ms/image",
         "20 timed reads in auto mode, the shipped four-model broad pass then a focused "
         "pass, clean line per script, rows in reports/bench_auto.json",
         "python3 tools/bench_auto.py"),
        ("cost.read.pdf_page", "bench_pdf.json", "ms_per_page",
         "5 timed PDF reads of a one-page Helvetica 12 pt PDF at 200 dpi, page render "
         "and OCR included, every row in reports/bench_pdf.json",
         "python3 tools/bench_pdf.py"),
        ("cost.read.video_10s", "bench_video_full_w1.json", "ms",
         "3 timed video reads of a 10 s 1280x720 clip at 2 fps, whole frame, one "
         "worker, every row in reports/bench_video_full_w1.json",
         "python3 tools/bench_video.py --region full --workers 1"),
        ("cost.read.video_10s_band", "bench_video_subtitle_band_w1.json", "ms",
         "3 timed video reads of the same clip, subtitle_band, one worker, every row in "
         "reports/bench_video_subtitle_band_w1.json",
         "python3 tools/bench_video.py --region subtitle_band --workers 1"),
        ("cost.read.video_10s_full_parallel", "bench_video_full_w2.json", "ms",
         "3 timed video reads of the same clip, whole frame, two workers, every row in "
         "reports/bench_video_full_w2.json",
         "python3 tools/bench_video.py --region full --workers 2"),
        ("cost.read.video_10s_band_parallel", "bench_video_subtitle_band_w2.json", "ms",
         "3 timed video reads of the same clip, subtitle_band, two workers, every row "
         "in reports/bench_video_subtitle_band_w2.json",
         "python3 tools/bench_video.py --region subtitle_band --workers 2"),
        ("cost.calibrate", "calibration.json", "ms",
         "3 timed calibration passes: one clean image per language, nine languages, one "
         "worker, rows in reports/calibration.json",
         "python3 tools/calibrate.py"),
    ):
        rec = _cost_from(
            rid, name, values_of=_values_of(rid), unit=unit, evidence=evidence,
            reproduce=reproduce)
        if rec:
            out.append(rec)
    return out


def _models_record() -> dict | None:
    """The size row, rebuilt from the listing report that took it."""
    report = _report("models.json")
    if not report:
        return None
    core = [report["models"][name]["mib"] for name in report.get("core_languages") or []
            if name in report.get("models") or {}]
    if not core:
        return None
    return {
        "id": "size.models.core",
        "recorded_at": report.get("measured_at") or _existing_recorded_at("size.models.core"),
        "engine_version": report.get("engine_version")
                          or _existing_field("size.models.core", "engine_version"),
        "measured_on": _stamp(report),
        "unit": "mib",
        "values": core,
        "n": len(core),
        "evidence": "tessdata directory listing, one value per model the manifest "
                    "declares, every file sized and digested in reports/models.json",
        "how_to_reproduce": "python3 tools/measure_models.py",
    }


def _apply_shape(records: list) -> list:
    """Write format, intent and status into every row, and refuse an unshaped row."""
    unknown = []
    for row in records:
        rid = str(row.get("id") or "")
        shape = ROW_SHAPE.get(rid)
        if shape is None:
            unknown.append(rid)
            continue
        row["format"], row["intent"], row["status"] = shape
    if unknown:
        raise SystemExit("these rows have no declared shape, so no cost row can be "
                         "joined to them: " + ", ".join(sorted(unknown)))
    return records


def main() -> int:
    document = json.loads(TARGET.read_text(encoding="utf-8"))
    records = document["records"]
    written = []
    for row in const.LANGUAGES:
        rec = _page_record(row["tag"])
        if rec:
            _upsert(records, rec)
            written.append(rec["id"])
    for rec in _cost_records():
        _upsert(records, rec)
        written.append(rec["id"])
    models_row = _models_record()
    if models_row:
        _upsert(records, models_row)
        written.append(models_row["id"])
    numerals = _numerals_record()
    if numerals:
        _upsert(records, numerals)
        written.append(numerals["id"])
    # the memory records are regenerated from the measurement, not left at whatever
    # they said the first time: they were 95.7 and 43.7 while the fresh measurement
    # said 97.2 and 64.8, and nothing noticed because nothing rebuilt them
    for rid in _refresh_memory(records):
        written.append(rid)
    # the instrument's own clock is a run time, and a run time in a shipped record
    # makes the record irreproducible: contract 1.4 section 5 sends it to the console.
    # The per-number recorded_at / measured_at timestamps are provenance and stay.
    # the table names the installation its rows were measured on, in the form a reader
    # recomputes: the build block is a mapping with an identity inside it, and the
    # pointer a gate rewrites is /build/identity
    from ocr_engine.identity import build_block
    document["build"] = build_block()
    # WHERE A READER MEETS THE ROW: 30 rows are stamped with the current identity and were
    # MEASURED under a previous one. A reader who finds a row stamped ce8495 and a report
    # dated before this cut cannot tell a re-measurement from a re-stamp, and those are
    # different claims. So the record says which it was, names the identity the numbers were
    # taken under, and points at the code that decides the translation.
    from ocr_engine import identity as _identity
    document["re_stamped"] = {
        "rows": sum(1 for row in records if row.get("measured_on") == _identity.identity()),
        "measured_under": sorted(_identity.PREVIOUS_IDENTITIES),
        "re_measured": False,
        "why": ("the identity rule changed: the binary's path left the digested body, so the "
                "same installation has a new name. These rows were measured under the "
                "identity named here and re-stamped by ocr_engine/identity.py migrate(), "
                "which translates only a previous name of THIS installation. No measurement "
                "was re-taken, and the numbers are the ones the reports carry."),
        "one_installation_two_names": True,
        "answer": ("one installation under two names, not two machines: the name in "
                   "measured_under is this installation under the earlier naming rule, and the "
                   "stamp the rows carry is the same installation under the current one, so a "
                   "row stamped with either names the machine that measured it"),
        "rule": "ocr_engine/identity.py PREVIOUS_IDENTITIES and migrate()",
    }
    # WHERE A READER MEETS THE COMMAND: every row carries how_to_reproduce and every one of
    # them names a tool in tools/, which the shipped archive does not carry. The field cannot
    # be renamed yet - gate 1.4.13's conformance/provenance.py requires that exact name in
    # RECORD_REQUIRED before it will resolve a sample_ref at all - so the record says what the
    # name is, what the field means, and that neither is a recipe a holder of this archive can
    # follow. A field whose name promises reproducibility and whose content cannot be followed
    # is the defect; this block is the honest statement until the gate stops requiring a name
    # it never validates.
    document["reproduction"] = {
        "field": "how_to_reproduce",
        "field_is_required_by": ("the conformance gate's provenance check, which will not "
                                 "resolve a sample_ref to a row without it (gate 1.4.13, "
                                 "conformance/provenance.py, RECORD_REQUIRED)"),
        "means": "a dev-cut command, not a recipe for a reader of this archive",
        "tools_shipped_here": False,
        "corpus_shipped_here": False,
        "executable_from_this_archive": False,
        "where_the_tools_and_corpus_are": ("the dev cut, which carries tools/ and .cache/ and "
                                           "whose archive digest PROOF.md records"),
        "rename": ("scheduled for the 1.4.14 motion, together with a gate that checks the "
                   "command can be followed instead of checking that the field is named"),
    }
    # A ROW THE REBUILD CANNOT BUILD IS NOT CARRIED. Until this, the upsert only wrote the
    # rows it could build and left every other row exactly as it found it, so a table that
    # came in stamped by another machine went out with those rows still claiming it. That is
    # how the ocr archive published fourteen rows measured here under a runner's name (gate
    # 1.4.5's c06_cost_arithmetic, run 52614142586). A row is now kept only when its stamp is
    # this installation's, and the ones dropped are printed by name and reason.
    own = _identity.identity()
    carried = [row.get("id") for row in records
               if row.get("measured_on") and row.get("measured_on") != own]
    if carried:
        print("dropped, measured by another installation and not rebuilt from a report here: "
              + ", ".join(sorted(carried)))
        records[:] = [row for row in records if row.get("measured_on") == own]
    _apply_shape(records)
    document.pop("generated_at", None)
    print("generated_at (console only, not written): "
          + datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"))
    TARGET.write_text(json.dumps(document, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    print(f"wrote {len(written)} records into {TARGET.relative_to(ROOT)}")
    for rid in written:
        print(" ", rid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
