"""Print each engine package's build identity as the gate computes it, on this machine.

The gate's own run step is the thing that judges a package, but it only runs after
the gate's selftest passes, and the selftest is blocked on Windows by a fixture
defect in the frozen 1.4.5 cut. That leaves the one question this platform exists
to answer - does a package's build identity recompute to the value its manifest
declares, on a filesystem that is not POSIX - unmeasured by the job that would
normally answer it.

So this step answers that one question and nothing else. It does not judge, it does
not fail the build, and it uses the gate's own arithmetic (conformance.checks:
expand_shipped and tree_build) rather than a second implementation, because a copy
of the rule would agree with itself and prove nothing. What it prints, per engine:

  declared     the manifest's own build value
  recomputed   the gate's tree_build over the declared shipped_paths, on this machine
  match        whether the two agree
  paths        declared entries, files they expand to, entries not present
  uncovered    files in the tree no declared entry covers (and the count)
  windows      path findings: characters or names Windows treats specially, entries
               longer than 200 characters, entries that differ only by case, and
               whether the POSIX sort order differs from a case-insensitive one
  console      what this process can encode, since the engines print Unicode

Usage, from a job that has the gate unpacked:

    python .github/scripts/package_identity.py --gate-root "$env:CONFORMANCE_GATE_ROOT" \
        --engine formats=formats-engine --engine tts=tts-engine --engine ocr=ocr-engine
"""
from __future__ import annotations

import argparse
import json
import os
import sys

RESERVED = {"CON", "PRN", "AUX", "NUL",
            *(f"COM{i}" for i in range(1, 10)),
            *(f"LPT{i}" for i in range(1, 10))}
ILLEGAL = set('<>:"|?*\\')


def _path_findings(entries: list[str]) -> list[str]:
    """Everything about these paths that a POSIX machine cannot tell you."""
    findings = []
    for entry in entries:
        for part in entry.split("/"):
            stem = part.split(".")[0].upper()
            if stem in RESERVED:
                findings.append(f"reserved name on Windows: {entry!r} (component {part!r})")
            if part.rstrip(" .") != part:
                findings.append(f"trailing space or dot in a component: {entry!r}")
        bad = sorted(ILLEGAL & set(entry))
        if bad:
            findings.append(f"characters Windows refuses: {''.join(bad)!r} in {entry!r}")
        if len(entry) > 200:
            findings.append(f"long path: {len(entry)} characters: {entry!r}")
    lowered: dict[str, list[str]] = {}
    for entry in entries:
        lowered.setdefault(entry.lower(), []).append(entry)
    for same in lowered.values():
        if len(same) > 1:
            findings.append("these differ only by case, which is one file on Windows: "
                            + ", ".join(repr(s) for s in same))
    posix = sorted(entries)
    folded = sorted(entries, key=lambda s: (s.lower(), s))
    if posix != folded:
        first = next((i for i, (a, b) in enumerate(zip(posix, folded)) if a != b), None)
        pair = ("" if first is None else
                f"; first difference at position {first}: POSIX has {posix[first]!r}, "
                f"a case-insensitive sort has {folded[first]!r}")
        findings.append("note: the POSIX sort order differs from a case-insensitive one, "
                        "so a package that walked the tree without sorting would digest a "
                        "different order; the gate sorts by POSIX path itself, so its own "
                        "digest is unaffected" + pair)
    return findings


def _row(engine: str, path: str, checks) -> list[str]:
    out = [f"== {engine}  ({path})"]
    manifest_path = os.path.join(path, "manifest.json")
    if not os.path.isfile(manifest_path):
        out.append(f"   no manifest.json at {manifest_path}")
        return out
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    version = manifest.get("version")
    declared_build = manifest.get("build")
    entries = manifest.get("shipped_paths")
    out.append(f"   manifest version   {version!r}")
    out.append(f"   declared build     {declared_build!r}")
    if not isinstance(entries, list):
        entries = []
        out.append("   shipped_paths      absent: falling back to every file in the tree")
        paths = checks.package_files(path)
        out.append(f"   paths              {len(paths)} file(s) walked from the tree")
    else:
        covered, missing = checks.expand_shipped(entries, path)
        present = set(checks.package_files(path))
        paths = sorted(covered & present)
        out.append(f"   shipped_paths      {len(entries)} declared entr(ies), "
                   f"{len(paths)} file(s) after expansion")
        if missing:
            out.append(f"   not present        {len(missing)}: "
                       + ", ".join(missing[:6]) + (" ..." if len(missing) > 6 else ""))
        uncovered = sorted(present - covered)
        out.append(f"   uncovered          {len(uncovered)} file(s) in the tree that no "
                   f"declared entry names"
                   + (": " + ", ".join(uncovered[:6]) + (" ..." if len(uncovered) > 6 else "")
                      if uncovered else ""))
    try:
        recomputed = checks.tree_build(str(version), path, paths)
    except OSError as exc:
        out.append(f"   recomputed         FAILED: {type(exc).__name__}: {exc}")
        return out
    out.append(f"   recomputed         {recomputed!r} (gate arithmetic, this machine)")
    out.append("   MATCH" if recomputed == declared_build else "   MISMATCH")
    findings = _path_findings(list(entries) + paths)
    if findings:
        out.append(f"   windows path findings ({len(findings)}):")
        out.extend("     - " + line for line in findings)
    else:
        out.append("   windows path findings: none in the declared set")
    return out


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gate-root", required=True)
    parser.add_argument("--engine", action="append", default=[])
    args = parser.parse_args(argv)

    sys.path.insert(0, args.gate_root)
    from conformance import checks  # the gate's own arithmetic, not a second copy

    print(f"package identity on this machine: {os.name}, "
          f"python {sys.version.split()[0]}")
    print(f"stdout encoding {sys.stdout.encoding!r}, "
          f"filesystem encoding {sys.getfilesystemencoding()!r}")
    sample = "Arabic: تحويل النص إلى كلام. Emoji: 🎬. Greek: ήχος."
    try:
        sample.encode(sys.stdout.encoding or "ascii")
        print(f"console can encode the sample the engines print: {sample}")
    except (UnicodeEncodeError, LookupError) as exc:
        print(f"CONSOLE CANNOT ENCODE THE SAMPLE: {type(exc).__name__}: {exc}")
    for spec in args.engine:
        engine, _, path = spec.partition("=")
        if not path:
            print(f"== {engine}: no path given ({spec!r})")
            continue
        try:
            for line in _row(engine, path, checks):
                print(line, flush=True)
        except Exception as exc:  # a measurement that crashes must not look like a pass
            print(f"== {engine} ({path}) FAILED: {type(exc).__name__}: {exc}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
