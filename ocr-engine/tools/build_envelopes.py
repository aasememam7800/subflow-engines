"""Turn the measured artefacts into contract-shaped cost envelopes.

Every envelope names the file it came from, so a reader can open it."""
import json, statistics, sys, time
from pathlib import Path

try:  # run as a script (tools/ is sys.path[0]) or imported as tools.<name>
    from _stamp import stamp  # noqa: E402
except ImportError:  # pragma: no cover - the import path decides
    from tools._stamp import stamp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
EXPIRES = "2027-03-26T00:00:00+02:00"
SCRIPT_LANG = {"latin": "en", "arabic": "ar", "french": "fr", "german": "de",
               "turkish": "tr", "spanish": "es", "korean": "ko", "japanese": "ja",
               "chinese": "zh-Hans"}


def envelope(values, unit, source, sample, basis="measured", derived_from=None):
    values = sorted(values)
    med = statistics.median(values)
    low, high = min(values), max(values)
    spread = high - low
    return {"value": med if isinstance(med, float) else int(med), "unit": unit,
            "basis": basis, "range": {"low": low, "high": high},
            "tolerance": {"value": round(spread / 2, 4), "unit": unit, "basis": "derived",
                          "derived_from": f"{derived_from or source}#range"},
            "samples": {"value": len(values), "unit": "runs", "basis": "measured"},
            "measured_at": None, "sample": sample, "source": source,
            "derived_from": derived_from, "expires_at": EXPIRES}


def main() -> int:
    out = {}
    explicit = json.loads((ROOT / "reports" / "bench9_explicit.json").read_text())
    rows = explicit["rows"]
    out["named"] = envelope([r["ms"] for r in rows], "ms_per_image",
                            "reports/bench9_explicit.json",
                            f'{explicit["images"]} images, {len(explicit["conditions"])} conditions, {explicit["workers"]} workers')
    out["named"]["measured_at"] = explicit["measured_at"]
    per = {}
    for row in rows:
        per.setdefault(row["script"], []).append(row["ms"])
    out["languages"] = {}
    for script, values in per.items():
        lang = SCRIPT_LANG[script]
        out["languages"][lang] = envelope(values, "ms_per_image", "reports/bench9_explicit.json",
                                          f'{len(values)} images of {script} text, {explicit["workers"]} workers')
        out["languages"][lang]["measured_at"] = explicit["measured_at"]

    auto = json.loads((ROOT / "reports" / "bench9_auto.json").read_text())
    out["auto"] = envelope([r["ms"] for r in auto["rows"]], "ms_per_image", "reports/bench9_auto.json",
                           f'{auto["images"]} images, 9 languages, {auto["workers"]} worker')
    out["auto"]["measured_at"] = auto["measured_at"]

    cal = json.loads((ROOT / "reports" / "calibration.json").read_text())
    c = cal["calibration_ms"]
    out["calibration"] = {"value": c["value"], "unit": "ms", "basis": "measured",
                          "range": {"low": c["low"], "high": c["high"]},
                          "tolerance": {"value": round((c["high"] - c["low"]) / 2, 1), "unit": "ms",
                                        "basis": "derived", "derived_from": "reports/calibration.json#calibration_ms"},
                          "samples": {"value": c["samples"], "unit": "runs", "basis": "measured"},
                          "measured_at": cal["measured_at"], "sample": c["sample"],
                          "source": "reports/calibration.json", "derived_from": None, "expires_at": EXPIRES}
    v = cal["video_10s_ms"]
    minute = {"value": round(v["value"] * 6 / 1000, 1), "unit": "s_per_video_minute", "basis": "derived",
              "range": {"low": round(v["low"] * 6 / 1000, 1), "high": round(v["high"] * 6 / 1000, 1)},
              "tolerance": {"value": round((v["high"] - v["low"]) * 3 / 1000, 1),
                            "unit": "s_per_video_minute", "basis": "derived",
                            "derived_from": "reports/calibration.json#video_10s_ms"},
              "samples": {"value": v["samples"], "unit": "runs", "basis": "measured"},
              "measured_at": cal["measured_at"],
              "sample": "the ten-second clip cost scaled by six to one minute of video",
              "source": "reports/calibration.json", "derived_from": "reports/calibration.json#video_10s_ms",
              "expires_at": EXPIRES}
    out["video_minute"] = minute

    mem = json.loads((ROOT / "reports" / "memory.json").read_text())
    out["memory"] = {"value": mem["peak_rss_mb"], "unit": "mb", "basis": "measured",
                     "range": {"low": mem["single_image_mb"], "high": mem["peak_rss_mb"]},
                     "tolerance": {"value": round((mem["peak_rss_mb"] - mem["single_image_mb"]) / 2, 1),
                                   "unit": "mb", "basis": "derived", "derived_from": "reports/memory.json"},
                     "samples": {"value": 2, "unit": "runs", "basis": "measured"},
                     "measured_at": mem["measured_at"], "sample": mem["sample"],
                     "source": "reports/memory.json", "derived_from": None, "expires_at": EXPIRES}

    models = json.loads((ROOT / "reports" / "models.json").read_text())
    out["disk_core"] = {"value": models["core_total_mib"], "unit": "mib", "basis": "measured",
                        "range": {"low": models["core_total_mib"], "high": models["core_total_mib"]},
                        "tolerance": {"value": 0.0, "unit": "mib", "basis": "derived", "derived_from": "reports/models.json"},
                        "samples": {"value": len(models["core_languages"]), "unit": "models", "basis": "measured"},
                        "measured_at": models["measured_at"], "sample": "tessdata directory listing of the nine core models",
                        "source": "reports/models.json", "derived_from": None, "expires_at": EXPIRES}

    out.update(stamp())
    (ROOT / "reports" / "envelopes.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({k: (v["value"], v["range"]) for k, v in out.items() if isinstance(v, dict) and "value" in v}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
