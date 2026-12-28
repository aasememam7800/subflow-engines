"""Measure the engine on the labelled corpus and write a report.

Reported numbers are what the engine actually produced on this machine, not
targets. Both raw and normalised CER are shown: normalised ignores Unicode
form, tatweel, diacritics and punctuation, which are not recognition errors."""
from __future__ import annotations

import sys
from pathlib import Path as _Path
sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))

import argparse
import json
import statistics
import time
from collections import defaultdict
from pathlib import Path

from ocr_engine.pipeline import OcrConfig, Reader as OcrEngine
from ocr_engine.text import normalized_cer, normalized_wer, cer

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402


SCRIPT_LANG = {
    "latin": "eng", "arabic": "ara", "japanese": "jpn", "korean": "kor",
    "french": "fra", "german": "deu", "turkish": "tur", "spanish": "spa",
    "chinese": "chi_sim",
}


def _described_without_machine_paths(described: dict) -> dict:
    """The engine's own description, with this machine's directories taken out.

    `tessdata` is a path on the box that ran the bench. The models are identified by
    their digests in the measurement table, so the directory adds nothing a reader can
    use and names a machine they do not have."""
    out = dict(described)
    tessdata = out.get("tessdata")
    if isinstance(tessdata, str) and tessdata:
        out["tessdata"] = Path(tessdata).name
    return out


def run(corpus_dir: str | Path, *, lang: str = "auto", out_json: str | None = None,
        out_md: str | None = None, scripts: list[str] | None = None,
        conditions: list[str] | None = None, workers: int = 2) -> dict:
    corpus_dir = Path(corpus_dir)
    manifest = json.loads((corpus_dir / "manifest.json").read_text(encoding="utf-8"))
    engines: dict[str, OcrEngine] = {}

    def engine_for(item: dict) -> OcrEngine:
        key = SCRIPT_LANG.get(item["script"], "eng") if lang == "per-script" else lang
        if key not in engines:
            engines[key] = OcrEngine(OcrConfig(lang=key))
        return engines[key]
    selected = [item for item in manifest
                if (not scripts or item["script"] in scripts)
                and (not conditions or item["condition"] in conditions)]
    rows = []
    started = time.time()

    def one(item: dict) -> dict:
        result = engine_for(item).image(item["file"])
        return {
            "name": item["name"],
            "script": item["script"],
            "condition": item["condition"],
            "lang_used": result.lang,
            "conf": round(result.conf, 1),
            "cer": round(normalized_cer(item["text"], result.text), 4),
            "cer_raw": round(cer(item["text"], result.text), 4),
            "wer": round(normalized_wer(item["text"], result.text), 4),
            "hypothesis": result.text,
            "reference": item["text"],
            "ms": result.elapsed_ms,
        }

    if workers > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(one, selected))
    else:
        rows = [one(item) for item in selected]

    by_condition: dict[str, dict] = defaultdict(lambda: {"cer": [], "wer": [], "conf": []})
    by_script: dict[str, dict] = defaultdict(lambda: {"cer": [], "wer": [], "conf": []})
    for row in rows:
        for bucket in (by_condition[row["condition"]], by_script[row["script"]]):
            bucket["cer"].append(row["cer"])
            bucket["wer"].append(row["wer"])
            bucket["conf"].append(row["conf"])

    def summarise(bucket: dict) -> dict:
        return {
            "n": len(bucket["cer"]),
            "cer_mean": round(statistics.fmean(bucket["cer"]), 4),
            "cer_max": round(max(bucket["cer"]), 4),
            "wer_mean": round(statistics.fmean(bucket["wer"]), 4),
            "conf_mean": round(statistics.fmean(bucket["conf"]), 1),
        }

    summary = {
        # the models are named by what they are, not by where this machine keeps them:
        # a report that records /tmp/<tree>/tessdata names a path that exists on one
        # machine and nowhere else, and the record is read by people who do not have it
        "engine": _described_without_machine_paths(
            (next(iter(engines.values())) if engines else OcrEngine(OcrConfig(lang=lang))).describe()),
        "lang": lang,
        "workers": workers,
        "conditions": sorted({r["condition"] for r in rows}),
        "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "images": len(rows),
        "elapsed_s": round(time.time() - started, 1),
        "ms_per_image": int(statistics.fmean(r["ms"] for r in rows)) if rows else 0,
        "overall": summarise({
            "cer": [r["cer"] for r in rows], "wer": [r["wer"] for r in rows],
            "conf": [r["conf"] for r in rows],
        }) if rows else {},
        "by_condition": {k: summarise(v) for k, v in sorted(by_condition.items())},
        "by_script": {k: summarise(v) for k, v in sorted(by_script.items())},
        "rows": rows,
    }
    summary.update(stamp())
    if out_json:
        Path(out_json).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    if out_md:
        Path(out_md).write_text(to_markdown(summary), encoding="utf-8")
    return summary


def to_markdown(summary: dict) -> str:
    lines = [
        "# OCR engine accuracy",
        "",
        f"- Engine: {summary['engine']['name']} {summary['engine']['version']}, "
        f"{summary['engine']['tesseract']}, models from {summary['engine']['tessdata']}",
        f"- Language mode: `{summary['lang']}`",
        f"- Images: {summary['images']} in {summary['elapsed_s']}s "
        f"({summary['ms_per_image']} ms/image)",
        "",
        "## By condition",
        "",
        "| condition | n | CER mean | CER max | WER mean | conf |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for name, s in summary["by_condition"].items():
        lines.append(f"| {name} | {s['n']} | {s['cer_mean']:.3f} | {s['cer_max']:.3f} | {s['wer_mean']:.3f} | {s['conf_mean']} |")
    lines += ["", "## By script", "", "| script | n | CER mean | CER max | WER mean | conf |",
              "| --- | --- | --- | --- | --- | --- |"]
    for name, s in summary["by_script"].items():
        lines.append(f"| {name} | {s['n']} | {s['cer_mean']:.3f} | {s['cer_max']:.3f} | {s['wer_mean']:.3f} | {s['conf_mean']} |")
    lines += ["", "## Worst five", "", "| image | CER | reference | hypothesis |", "| --- | --- | --- | --- |"]
    for row in sorted(summary["rows"], key=lambda r: -r["cer"])[:5]:
        ref = row["reference"].replace("|", "\\|")
        hyp = row["hypothesis"].replace("\n", " / ").replace("|", "\\|")
        lines.append(f"| {row['name']} | {row['cer']:.3f} | {ref} | {hyp} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("corpus")
    parser.add_argument("--lang", default="auto")
    parser.add_argument("--json", dest="out_json", default=None)
    parser.add_argument("--md", dest="out_md", default=None)
    parser.add_argument("--scripts", default=None, help="comma separated subset")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--conditions", default=None, help="comma separated subset")
    args = parser.parse_args()
    summary = run(args.corpus, lang=args.lang, out_json=args.out_json, out_md=args.out_md,
                  scripts=args.scripts.split(",") if args.scripts else None,
                  conditions=args.conditions.split(",") if args.conditions else None,
                  workers=args.workers)
    print(json.dumps({k: summary[k] for k in ("images", "overall", "by_condition", "by_script")},
                     indent=2, ensure_ascii=False))



