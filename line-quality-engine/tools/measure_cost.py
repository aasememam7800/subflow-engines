"""Measure ميزان السطور check cost: median of 5 runs over 1,000 cues.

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
from mizan_lines.line_quality import LineCue, analyze  # noqa: E402

TEXTS = {
    "ar": "مرحبا بالعالم هذا سطر ترجمة",
    "en": "Hello world this is a subtitle line",
    "zh": "你好世界这是一行字幕",
    "ja": "こんにちは世界これは字幕です",
}


def main() -> int:
    rows = {}
    for lang, text in TEXTS.items():
        cues = [LineCue(i * 2.2, i * 2.2 + 2, text, confidence=0.9)
                for i in range(1000)]
        runs = []
        for _ in range(5):
            start = time.perf_counter()
            analyze(cues, language=lang)
            runs.append((time.perf_counter() - start) * 1000)
        rows[lang] = {
            "median_ms_per_1000_cues": round(statistics.median(runs), 1),
            "min_ms": round(min(runs), 1),
            "max_ms": round(max(runs), 1),
            "runs": 5,
            "cues": 1000,
        }
    out = {
        "engine": "line-quality-engine",
        "operation": "check",
        "measured_at": "2027-01-02",
        "basis": "measured",
        "sample": "median of 5 ok runs, 1,000 synthetic cues per language, "
                  "representative scripts ar/en/zh/ja; other languages use "
                  "the same code path and are not separately costed",
        "rows": rows,
        "expires_at": "2027-04-02",
        "note": "cost on the measuring machine only; an expired or "
                "off-machine figure is unknown, never a promise",
    }
    path = ROOT / "cost-measurement.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n",
                    encoding="utf-8")
    print(json.dumps(rows, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
