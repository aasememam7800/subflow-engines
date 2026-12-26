"""What the OCR engine does on a real Windows machine, by case.

Every case prints one line, and a failure prints the exception's own text
rather than a summary of it. The cases, in the order they are asked for:

  discovery     which tesseract it found, its version, and which models it can
                see, with OCR_TESSDATA unset so the resolution order decides
  plain         one image read lang=en and one lang=ar, from the checkout path
  arabic-user   the same lang=ar read from a package copied under a user name
                that is Arabic, which is the path the first user of this
                product actually has
  video         a video job with default options, one with
                frame_region=subtitle_band, and one with workers=2
  beside        no file appears beside the package when the working directory
                is inside it, and the text output carries no CRLF

Run from the ocr-engine directory on Windows.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import traceback

PACKAGE_ROOT = os.getcwd()   # run from the ocr-engine directory
PROBE_ROOT = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(PROBE_ROOT, "ocr-probe-fixtures")
ARABIC_USER = "عاصم"

sys.path.insert(0, PACKAGE_ROOT)


def manifest_stamp() -> str:
    """Which manifest this reading came from: the path and its own hash."""
    import hashlib
    path = os.path.join(PACKAGE_ROOT, "manifest.json")
    try:
        with open(path, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
    except OSError as exc:
        return f"manifest.json could not be read: {exc}"
    return f"manifest {path!r} sha256 {digest}"


def line(case: str, outcome: str) -> None:
    print(f"{case}: {outcome}", flush=True)


def fail(case: str, exc: BaseException) -> None:
    line(case, f"FAILED {type(exc).__name__}: {exc}")
    traceback.print_exc()


def engine_for(state_dir: str):
    """A state directory that exists: the engine treats a missing path as one."""
    from ocr_engine.engine import create_engine
    os.makedirs(state_dir, exist_ok=True)
    return create_engine(state_path=state_dir, store=state_dir)


def read(job_id: str, source: str, options: dict, state_dir: str) -> dict:
    engine = engine_for(state_dir)
    out_dir = os.path.join(state_dir, "out", job_id)
    os.makedirs(out_dir, exist_ok=True)
    kind = "video" if source.lower().endswith((".mp4", ".mov", ".mkv")) else "image"
    job = {"job_id": job_id, "operation": "read",
           "inputs": [{"kind": kind, "path": source}],
           "options": options, "outputs_dir": out_dir}
    return engine.run(job)


def document_text(result: dict) -> str:
    """The text the job wrote, read back from the file it declared."""
    for entry in result.get("outputs") or []:
        path = entry.get("path") if isinstance(entry, dict) else None
        if isinstance(path, str) and path.lower().endswith(".json") and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as handle:
                    document = json.load(handle)
            except (OSError, ValueError):
                continue
            if isinstance(document, dict) and isinstance(document.get("text"), str):
                return document["text"]
    reading = result.get("reading") or {}
    return reading.get("text") if isinstance(reading.get("text"), str) else ""


def describe_result(case: str, result: dict, want_text: bool = True) -> str:
    status = result.get("status")
    errors = result.get("errors") or []
    text = document_text(result)
    line(case, f"status={status} errors={json.dumps(errors, ensure_ascii=False)}")
    if want_text:
        shown = text.replace("\n", "\\n")
        line(case, f"text={shown[:160]!r} chars={len(text)} crlf={chr(13) in text}")
    return text


def case_import() -> None:
    """Step zero: does the package import, and what does it drag in with it?

    A probe that reaches its first case and dies there tells less than one that
    says at the top that the package cannot be imported at all.
    """
    code = (
        "import sys, json, os\n"
        "before = set(sys.modules)\n"
        "import ocr_engine\n"
        "third = sorted({name.split('.')[0] for name in set(sys.modules) - before\n"
        "                if not name.startswith('ocr_engine')})\n"
        "outside = [n for n in third if n not in sys.stdlib_module_names]\n"
        "print(json.dumps({'imported': True, 'version': getattr(ocr_engine, '__version__', None),\n"
        "                  'third_party': outside}))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=PACKAGE_ROOT,
                          capture_output=True, text=True, errors="replace")
    if done.returncode == 0:
        line("import", done.stdout.strip() or "imported")
    else:
        tail = [row for row in (done.stderr or "").strip().splitlines() if row.strip()]
        line("import", "FAILED to import the package: " + (tail[-1] if tail else "no output"))
        for row in tail[-6:]:
            line("import", "  " + row)


def case_discovery() -> None:
    from ocr_engine.tesseract import find_binary, TesseractError
    binary = find_binary()
    line("discovery", f"tesseract at {binary!r}")
    try:
        done = subprocess.run([binary, "--version"], capture_output=True, text=True,
                              errors="replace")
        first = (done.stdout or done.stderr).splitlines()
        line("discovery", f"version line {first[0]!r}" if first else "version line absent")
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("discovery", exc)
    try:
        done = subprocess.run([sys.executable, "-m", "ocr_engine", "doctor"],
                              cwd=PACKAGE_ROOT, capture_output=True, text=True,
                              errors="replace")
        line("discovery", f"doctor exit {done.returncode}")
        for row in (done.stdout or "").splitlines():
            if any(key in row for key in ("tessdata", "languages", "binary", "version",
                                          "error", "model")):
                line("discovery", "doctor " + row.strip())
        if done.stderr.strip():
            line("discovery", "doctor stderr " + done.stderr.strip()[:400])
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("discovery", exc)
    models = sorted(name for name in os.listdir(os.path.join(PACKAGE_ROOT, "tessdata"))
                    if name.endswith(".traineddata"))
    line("discovery", "models in the package: " + json.dumps(models))


def case_plain() -> None:
    state = tempfile.mkdtemp(prefix="ocr-plain-")
    try:
        en = read("plain-en", os.path.join(FIXTURES, "en.png"), {"lang": "en"}, state)
        describe_result("plain/eng", en)
        ar = read("plain-ar", os.path.join(FIXTURES, "ar.png"), {"lang": "ar"}, state)
        describe_result("plain/ara", ar)
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("plain", exc)
    finally:
        shutil.rmtree(state, ignore_errors=True)


def case_pdf() -> None:
    """A PDF read: the renderer is a second dependency and its own failure mode."""
    state = tempfile.mkdtemp(prefix="ocr-pdf-")
    try:
        result = read("pdf", os.path.join(FIXTURES, "page.pdf"), {"lang": "en"}, state)
        describe_result("pdf/eng", result)
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("pdf", exc)
    finally:
        shutil.rmtree(state, ignore_errors=True)


def case_binaries() -> None:
    """What the manifest declares, what is on PATH, and what happens without it."""
    import json as _json
    manifest = {}
    try:
        with open(os.path.join(PACKAGE_ROOT, "manifest.json"), encoding="utf-8") as fh:
            manifest = _json.load(fh)
    except (OSError, ValueError) as exc:
        line("binaries", f"the manifest could not be read: {exc}")
    declared = ((manifest.get("resources") or {}).get("external_binaries"))
    line("binaries", "declared in resources.external_binaries: "
         + _json.dumps(declared, ensure_ascii=False))
    for name in ("tesseract", "ffmpeg", "ffprobe"):
        found = shutil.which(name)
        line("binaries", f"{name} on PATH: {found!r}")
        if found:
            try:
                done = subprocess.run([found, "--version"], capture_output=True,
                                      text=True, errors="replace")
                first = (done.stdout or done.stderr).splitlines()[:1]
                line("binaries", f"{name} version: {first[0]!r}" if first else
                     f"{name} version: absent")
            except Exception as exc:              # noqa: BLE001 - evidence
                fail(f"binaries/{name}", exc)
    state = tempfile.mkdtemp(prefix="ocr-nobin-")
    try:
        result = read("no-tesseract", os.path.join(FIXTURES, "en.png"),
                      {"lang": "en", "tesseract": os.path.join(PACKAGE_ROOT,
                                                               "no-such-tesseract.exe")},
                      state)
        line("binaries", f"with a tesseract path that does not exist: "
                         f"status={result.get('status')} "
                         f"errors={_json.dumps(result.get('errors'), ensure_ascii=False)[:300]}")
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("binaries/no-tesseract", exc)
    finally:
        shutil.rmtree(state, ignore_errors=True)


def case_arabic_user() -> None:
    """The package copied under a user name that is Arabic, and read there."""
    if os.name == "nt":
        home = os.path.join(os.environ.get("SystemDrive", "C:") + os.sep, "Users",
                            ARABIC_USER)
    else:
        home = os.path.join(tempfile.gettempdir(), ARABIC_USER)
    target = os.path.join(home, "AppData", "Local", "Temp", "ocr-probe", "ocr-engine")
    try:
        os.makedirs(home, exist_ok=True)
        if os.path.isdir(target):
            shutil.rmtree(target)
        shutil.copytree(PACKAGE_ROOT, target,
                        ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
        line("arabic-user", f"package copied to {target!r}")
        state = tempfile.mkdtemp(prefix="ocr-arabic-")
        try:
            engine = create_under(target, state)
            out_dir = os.path.join(state, "out")
            os.makedirs(out_dir, exist_ok=True)
            job = {"job_id": "arabic-user", "operation": "read",
                   "inputs": [{"kind": "image",
                               "path": os.path.join(FIXTURES, "ar.png")}],
                   "options": {"lang": "ar"}, "outputs_dir": out_dir}
            describe_result("arabic-user/ara", engine.run(job))
        finally:
            shutil.rmtree(state, ignore_errors=True)
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("arabic-user", exc)
    finally:
        shutil.rmtree(os.path.join(home, "AppData", "Local", "Temp", "ocr-probe"),
                      ignore_errors=True)


def create_under(root: str, state_dir: str):
    """Load the engine from a copy that is not this package, as the app would."""
    saved = list(sys.path)
    sys.path.insert(0, root)
    try:
        for name in [n for n in sys.modules if n == "ocr_engine"
                     or n.startswith("ocr_engine.")]:
            del sys.modules[name]
        from ocr_engine.engine import create_engine
        os.makedirs(state_dir, exist_ok=True)
        return create_engine(state_path=state_dir, store=state_dir)
    finally:
        sys.path[:] = saved


def case_video() -> None:
    source = os.path.join(FIXTURES, "video.mp4")
    ffmpeg = shutil.which("ffmpeg")
    line("video", f"ffmpeg {ffmpeg!r}")
    state = tempfile.mkdtemp(prefix="ocr-video-")
    try:
        base = {"lang": "en", "ffmpeg": ffmpeg}
        full = read("video-default", source, dict(base), state)
        full_text = describe_result("video/default", full)
        band = read("video-band", source, dict(base, frame_region="subtitle_band"), state)
        band_text = describe_result("video/subtitle_band", band)
        one = read("video-w1", source, dict(base, workers=1), state)
        one_text = describe_result("video/workers1", one)
        two = read("video-w2", source, dict(base, workers=2), state)
        two_text = describe_result("video/workers2", two)
        line("video", "band read the top line too: "
             + str("TOP LINE" in band_text.upper()))
        line("video", "full read the bottom line: "
             + str("SUBTITLE LINE" in full_text.upper()))
        line("video", "workers 1 and 2 agree: " + str(one_text == two_text))
        line("video", "workers 1 empty: " + str(not one_text.strip())
             + " workers 2 empty: " + str(not two_text.strip()))
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("video", exc)
    finally:
        shutil.rmtree(state, ignore_errors=True)


def case_beside() -> None:
    """Nothing may appear beside the package, and no text output may carry CRLF."""
    before = set(os.listdir(PACKAGE_ROOT))
    cwd = os.getcwd()
    state = tempfile.mkdtemp(prefix="ocr-beside-")
    try:
        os.chdir(PACKAGE_ROOT)
        result = read("beside", os.path.join(FIXTURES, "en.png"), {"lang": "en"}, state)
        text = document_text(result)
        line("beside", f"status={result.get('status')}")
        line("beside", f"text carries CRLF: {chr(13) in text}")
        for entry in result.get("outputs") or []:
            path = entry.get("path")
            if isinstance(path, str) and os.path.isfile(path):
                with open(path, "rb") as handle:
                    payload = handle.read()
                line("beside", f"output {os.path.basename(path)} bytes={len(payload)} "
                               f"carries CRLF={chr(13).encode() in payload}")
    except Exception as exc:                      # noqa: BLE001 - evidence
        fail("beside", exc)
    finally:
        os.chdir(cwd)
        shutil.rmtree(state, ignore_errors=True)
    after = set(os.listdir(PACKAGE_ROOT))
    appeared = sorted(after - before)
    line("beside", "files that appeared beside the package: "
         + json.dumps(appeared, ensure_ascii=False))


def main() -> int:
    os.environ.pop("OCR_TESSDATA", None)
    line("probe", f"package root {PACKAGE_ROOT!r}")
    line("probe", f"python {sys.version.split()[0]} on {sys.platform}")
    line("probe", "OCR_TESSDATA set: " + str("OCR_TESSDATA" in os.environ))
    line("probe", "package root has a space: " + str(" " in PACKAGE_ROOT))
    line("probe", manifest_stamp())
    case_import()
    case_discovery()
    case_plain()
    case_pdf()
    case_binaries()
    case_arabic_user()
    case_video()
    case_beside()
    line("probe", "done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
