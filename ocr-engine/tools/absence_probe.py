"""The absence sweep: every failure mode this engine's job has, driven once.

Not a test of the happy path. Each block asks "what happens when this goes
wrong" and records the status and the error code the engine returned. A mode
that raises, or that answers with internal_error, is a finding.

    python3 tools/absence_probe.py
"""
import json, os, shutil, sys, tempfile, threading
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from ocr_engine import create_engine
from ocr_engine.const import LANGUAGES

PAGE = str(ROOT / ".cache" / "pages" / "en_0_clean.png")

def mkstate(tag):
    d = tempfile.mkdtemp(prefix=f"probe-{tag}-")
    return d, str(Path(d) / "state" / "state.json")

def job(kind, path, out=None, **opts):
    return {"job_id": "probe", "operation": "read",
            "inputs": [{"kind": kind, "path": path}],
            "options": opts}

FINDINGS = []


def show(name, result):
    codes = [e.get("code") for e in result.get("errors") or []]
    entry = {"mode": name, "status": result.get("status"), "codes": codes,
             "warnings": [w.get("code") for w in result.get("warnings") or []]}
    FINDINGS.append(entry)
    print(f"{name:34s} status={result.get('status'):8s} codes={codes} "
          f"warnings={entry['warnings']}")

def main():
    # 1. tesseract binary missing
    os.environ["OCR_TESSERACT"]="/tmp/fakedir"; import ocr_engine.tesseract as T; d, s = mkstate("bin"); e = create_engine(state_path=s)
    try: show("tesseract binary missing", e.run(job("image", PAGE)))
    except Exception as exc: print("tesseract binary missing RAISED", type(exc).__name__, exc)

    del os.environ["OCR_TESSERACT"]; T._x=0
    # 2. model missing for a language
    d, s = mkstate("lang"); e = create_engine(state_path=s)
    try: show("model missing (lang=xyz)", e.run(job("image", PAGE, lang="xyz")))
    except Exception as exc: print("model missing RAISED", type(exc).__name__, exc)

    # 3. PDF that will not render
    bad = "/tmp/broken.pdf"; Path(bad).write_bytes(b"%PDF-1.4 not really a pdf")
    d, s = mkstate("pdf"); e = create_engine(state_path=s)
    try: show("pdf will not render", e.run(job("pdf", bad)))
    except Exception as exc: print("pdf will not render RAISED", type(exc).__name__, exc)

    # 4. video that will not decode
    badv = "/tmp/broken.mp4"; Path(badv).write_bytes(b"not a video at all")
    d, s = mkstate("vid"); e = create_engine(state_path=s)
    try: show("video will not decode", e.run(job("video", badv)))
    except Exception as exc: print("video will not decode RAISED", type(exc).__name__, exc)

    # 5. state directory removed after construction
    d, s = mkstate("gone"); e = create_engine(state_path=s)
    shutil.rmtree(d)
    try: show("state dir removed", e.run(job("image", PAGE)))
    except Exception as exc: print("state dir removed RAISED", type(exc).__name__, exc)

    # 6. oversized image
    from PIL import Image
    big = "/tmp/big.png"
    Image.new("RGB", (12000, 12000), (255, 255, 255)).save(big)
    d, s = mkstate("big"); e = create_engine(state_path=s)
    try: show("oversized image 12000^2", e.run(job("image", big)))
    except Exception as exc: print("oversized image RAISED", type(exc).__name__, exc)

    # 7. identity probe: identical input twice, concurrently, separate states
    out = []
    def run_once(tag):
        d, s = mkstate(tag); e = create_engine(state_path=s)
        r = e.run(job("image", PAGE))
        out.append(json.dumps(r, sort_keys=True))
    ts = [threading.Thread(target=run_once, args=(f"p{i}",)) for i in range(2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    same = out[0] == out[1]
    print("identical input x2 concurrently    identical_bytes=", same)
    FINDINGS.append({"mode": "identical input twice, concurrently",
                     "status": "ok" if same else "differs", "codes": [],
                     "identical_bytes": same})
    (ROOT / "reports" / "absence_probe.json").write_text(
        json.dumps({"page": PAGE, "findings": FINDINGS}, indent=1) + "\n")
    if not same:
        a, b = out[0], out[1]
        i = next(i for i in range(min(len(a), len(b))) if a[i] != b[i])
        print("   first difference at", i, a[max(0,i-60):i+60], "||", b[max(0,i-60):i+60])

main()
