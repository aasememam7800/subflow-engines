"""What the engine does when nobody tells it where its state lives.

Runs in its own process with HOME pointed at an empty directory, so a default
of "somewhere in the user's home" is visible as a file that appeared there.
An engine that refuses with a named error passes; one that quietly invents a
location does not.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import traceback

from . import jobs, loader


def listing(root: str) -> list:
    out = []
    for base, dirs, files in os.walk(root):
        for name in sorted(dirs):
            out.append(os.path.relpath(os.path.join(base, name), root) + "/")
        for name in sorted(files):
            out.append(os.path.relpath(os.path.join(base, name), root))
    return sorted(out)


def gather(path: str, engine_id: str, home: str) -> dict:
    os.environ["HOME"] = home
    for name in ("INSTINCT_ENGINE_STATE", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                 "XDG_CACHE_HOME", "APPDATA", "LOCALAPPDATA"):
        os.environ.pop(name, None)
    evidence = {"engine_id": engine_id, "home": home, "constructed": False,
                "refused": False, "error": "", "error_type": "",
                "ran": False, "status": "", "home_created": []}
    try:
        engine = loader.Engine(path, engine_id, no_state_kwargs=True)
    except Exception as exc:
        evidence.update({"refused": True, "error_type": type(exc).__name__,
                         "error": f"{type(exc).__name__}: {exc}"})
        evidence["home_created"] = listing(home)
        return evidence
    if engine.object is None:
        error = engine.load_error or "no working factory"
        evidence.update({"refused": True, "error_type": "LoadError", "error": error,
                         "constructed": False})
        evidence["home_created"] = listing(home)
        return evidence
    evidence["constructed"] = True
    workdir = tempfile.mkdtemp(prefix="gate-nostate-")
    try:
        manifest = engine.manifest()
        engine.capabilities(False)
    except Exception as exc:
        evidence.update({"error_type": type(exc).__name__,
                         "error": f"{type(exc).__name__}: {exc}"})
        evidence["home_created"] = listing(home)
        return evidence
    for job in jobs.candidate_jobs(manifest, workdir):
        os.makedirs(job["outputs_dir"], exist_ok=True)
        try:
            result = engine.run(job, progress=lambda event: None,
                                cancel=lambda: False)
        except Exception as exc:
            evidence.update({"error_type": type(exc).__name__,
                             "error": f"{type(exc).__name__}: {exc}",
                             "trace": traceback.format_exc(limit=4)})
            break
        evidence["ran"] = True
        evidence["status"] = (result or {}).get("status")
        errors = (result or {}).get("errors") or []
        evidence["run_errors"] = [error if isinstance(error, str) else
                                  f"{error.get('code')}: {error.get('detail')}"
                                  for error in errors]
        break
    evidence["home_created"] = listing(home)
    return evidence


def main(argv=None):
    parser = argparse.ArgumentParser(prog="conformance.probe_home")
    parser.add_argument("--path", required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--home", required=True)
    args = parser.parse_args(argv)
    evidence = gather(args.path, args.id, args.home)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(evidence, handle, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
