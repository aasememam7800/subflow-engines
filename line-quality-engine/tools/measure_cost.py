"""Measure Line Quality Engine check cost: median of 5 runs over 1,000 cues.

Representative scripts only (arabic/latin/cjk); the per-cue figure is the
published cost, not a promise for other machines. Writes
cost-measurement.json beside the engine. — سراج
"""
import json
import pathlib
import statistics
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from line_quality_engine.line_quality import (  # noqa: E402
    LineCue, analyze, apply_approved, supported_languages)

TEXTS = {
    "ar": "مرحبا بالعالم هذا سطر ترجمة",
    "en": "Hello world this is a subtitle line",
    "zh": "你好世界这是一行字幕",
    "ja": "こんにちは世界これは字幕です",
}


LONG_TEXTS = {
    "ar": "مرحبا بالعالم هذا سطر ترجمة طويل يحتاج إعادة تقسيم متوازنة على سطرين كاملين",
    "en": "Hello world this is a long subtitle line that needs a balanced rewrap here",
    "zh": "你好世界这是一行很长的字幕需要重新平衡地分成两行来显示才比较舒服一些啊",
    "ja": "こんにちは世界これは長い字幕の行でバランスよく二行に分ける必要がありますね",
}


def _rows(texts, apply_ids=False):
    rows = {}
    for lang, text in texts.items():
        cues = [LineCue(i * 9, i * 9 + 8, text, confidence=0.9)
                for i in range(1000)] if apply_ids else \
            [LineCue(i * 2.2, i * 2.2 + 2, text, confidence=0.9)
             for i in range(1000)]
        ids = {s.id for s in analyze(cues, language=lang).suggestions
               if s.code == "rewrap"} if apply_ids else set()
        runs = []
        for _ in range(5):
            start = time.perf_counter()
            report = analyze(cues, language=lang)
            if apply_ids:
                fixed = apply_approved(cues, report, ids)
                # The shipped apply path (contract run and CLI) re-analyzes
                # the output so its report describes the result, not the
                # input; the measured cost must include that second pass.
                analyze(fixed, language=lang)
            runs.append((time.perf_counter() - start) * 1000)
        rows[lang] = {
            "median_ms_per_1000_cues": round(statistics.median(runs), 1),
            "min_ms": round(min(runs), 1),
            "max_ms": round(max(runs), 1),
            "runs": 5,
            "cues": 1000,
        }
    return rows


def main() -> int:
    rows = _rows(TEXTS)
    apply_rows = _rows(LONG_TEXTS, apply_ids=True)
    lang_runs = []
    for _ in range(5):
        start = time.perf_counter()
        for _ in range(1000):
            supported_languages()
        lang_runs.append(round((time.perf_counter() - start) * 1000, 1))
    lang_sample = ("5 ok runs, each 1,000 catalogue listings of the "
                   "20 languages; values are run medians in ms per "
                   "1000 listings")
    repro = ("python3 tools/measure_cost.py (median of 5 ok runs on "
             "the measuring machine)")
    out = {
        "engine": "line-quality-engine",
        "operation": "check",
        "measured_at": "2027-01-02",
        "basis": "measured",
        "sample": "median of 5 ok runs, 1,000 synthetic cues per language, "
                  "representative scripts ar/en/zh/ja; other languages use "
                  "the same code path and are not separately costed",
        "rows": rows,
        "check": {"recorded_at": "2027-01-02",
                  "evidence": "median of 5 ok runs, 1,000 synthetic cues "
                              "per language, representative scripts "
                              "ar/en/zh/ja",
                  "how_to_reproduce": repro,
                  "sample": "median of 5 ok runs, 1,000 synthetic cues "
                            "per language, representative scripts "
                            "ar/en/zh/ja; other languages use the same "
                            "code path and are not separately costed",
                  "rows": rows},
        "apply": {
            "recorded_at": "2027-01-02",
            "evidence": "median of 5 ok runs, 1,000 long cues per "
                        "language needing rewrap, analyze + apply + "
                        "re-analyze the output, ar/en/zh/ja",
            "how_to_reproduce": repro,
            "sample": "median of 5 ok runs, 1,000 long cues per language "
                      "needing rewrap, analyze + apply approved rewrap "
                      "ids + re-analyze the output (the shipped apply "
                      "path), representative scripts ar/en/zh/ja",
            "rows": apply_rows,
        },
        "languages": {
            "recorded_at": "2027-01-02", "evidence": lang_sample,
            "how_to_reproduce": repro, "sample": lang_sample,
            "rows": {"all": {
                "median_ms_per_1000_listings":
                    round(statistics.median(lang_runs), 1),
                "min_ms": min(lang_runs), "max_ms": max(lang_runs),
                "runs": 5, "listings": 1000, "values_ms": lang_runs}},
        },
        "expires_at": "2027-04-02",
        "note": "cost on the measuring machine only; an expired or "
                "off-machine figure is unknown, never a promise",
    }
    path = ROOT / "cost-measurement.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")
    print(json.dumps({"check": rows, "apply": apply_rows},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
