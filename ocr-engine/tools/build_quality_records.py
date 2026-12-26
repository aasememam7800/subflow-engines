"""Rebuild the quality records in ocr_engine/measurements.json from the reports.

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
        "recorded_at": datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"),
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
        "recorded_at": datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z"),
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


def _refresh_memory(records: dict) -> list[str]:
    """Rebuild the memory records from reports/memory.json.

    The published figures were the ones written when the file was first made, and
    the measurement had moved on: peak 95.7 -> 109.9 MB and the single image read
    43.7 -> 64.6 MB, which is the unsafe direction, since a router reading a memory
    cost too low starts a job the machine cannot hold."""
    path = ROOT / "reports" / "memory.json"
    if not path.exists():
        return []
    memory = json.loads(path.read_text(encoding="utf-8"))
    written = []
    pairs = (("cost.memory", memory.get("peak_rss_mb"),
              "one 1280x200 image read, then a 10 s 1280x720 video at 2 fps with 2 "
              "workers, one process"),
             ("cost.memory.peak", memory.get("peak_rss_mb"),
              "the peak of the run above, which is the larger of the image and video "
              "passes"))
    for rid, value, evidence in pairs:
        if value is None or rid not in records:
            continue
        records[rid] = {**records[rid], "recorded_at": memory.get("measured_at", ""),
                        "values": [value], "n": 1, "evidence": evidence,
                        "how_to_reproduce": "python3 tools/measure_memory.py"}
        written.append(rid)
    return written


def main() -> int:
    document = json.loads(TARGET.read_text(encoding="utf-8"))
    records = document["records"]
    written = []
    for row in const.LANGUAGES:
        rec = _page_record(row["tag"])
        if rec:
            records[rec["id"]] = rec
            written.append(rec["id"])
    numerals = _numerals_record()
    if numerals:
        records[numerals["id"]] = numerals
        written.append(numerals["id"])
    # the memory records are regenerated from the measurement, not left at whatever
    # they said the first time: they were 95.7 and 43.7 while the fresh measurement
    # said 109.9 and 64.6, and nothing noticed because nothing rebuilt them
    for rid in _refresh_memory(records):
        written.append(rid)
    # the instrument's own clock is a run time, and a run time in a shipped record
    # makes the record irreproducible: contract 1.4 section 5 sends it to the console.
    # The per-number recorded_at / measured_at timestamps are provenance and stay.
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
