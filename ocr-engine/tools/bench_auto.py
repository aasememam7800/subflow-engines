"""Measure the automatic-detection path the engine actually ships.

Auto mode is a broad pass over the four models in OcrConfig.candidate_langs, then
a focused pass on the script that won. This script uses that default, not a wider
list, so the row it produces describes the shipped path.
"""
import json, statistics, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine  # noqa: E402
from ocr_engine.text import normalized_cer  # noqa: E402

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SHIPPED = OcrConfig().candidate_langs
WORKERS = 1


def main() -> int:
    manifest = json.loads((ROOT / ".cache" / "corpus9" / "manifest.json").read_text(encoding="utf-8"))
    items = [i for i in manifest if i["condition"] == "clean"]
    engine = OcrEngine(OcrConfig())

    def one(item):
        started = time.time()
        result = engine.image(item["file"])
        return {"script": item["script"], "ms": int((time.time() - started) * 1000),
                "conf": result.conf, "lang": result.pages[0].meta["lang_used"],
                "cer": round(normalized_cer(item["text"], result.text), 4), "text": result.text}

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows = list(pool.map(one, items))
    ms = [r["ms"] for r in rows]
    out = {"mode": "auto", "languages": list(SHIPPED), "images": len(rows), "workers": WORKERS,
           "conditions": ["clean"], "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
           "value_ms": int(statistics.median(ms)), "range_ms": {"low": min(ms), "high": max(ms)},
           "samples": len(ms),
           "cer_mean": round(statistics.fmean(r["cer"] for r in rows), 4),
           "cer_median": round(statistics.median([r["cer"] for r in rows]), 4), "rows": rows}
    out.update(stamp())
    (ROOT / "reports" / "bench_auto.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("value_ms", "range_ms", "samples", "cer_median", "workers")}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
