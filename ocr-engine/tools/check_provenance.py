"""Every number in the contract must name an artefact that exists.

Checks:
  1. every `source` path in reports/envelopes.json exists on disk;
  2. every envelope has a basis of measured, derived or policy;
  3. a measured envelope has a non-empty sample string and a sample count that
     the artefact can back;
  4. a derived or policy envelope names its derived_from;
  5. every `source` string quoted in DESIGN.md exists.

Exit code 0 when everything resolves, 1 otherwise."""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASES = {"measured", "derived", "policy"}


SCRIPT_LANG = {"latin": "en", "arabic": "ar", "french": "fr", "german": "de",
               "turkish": "tr", "spanish": "es", "korean": "ko", "japanese": "ja",
               "chinese": "zh-Hans"}


def _declared_members() -> set:
    """The shipped set, expanded from the manifest's declared shipped_paths over ROOT.

    This is the gate's expansion, not a filesystem search for the leaf name: an entry
    that is a file contributes itself, an entry that is a directory contributes every
    file under it, and a declared entry that is not there contributes nothing (c21 and
    the gate's own coverage leg are where a missing declaration is a finding).
    """
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    covered = set()
    for entry in manifest.get("shipped_paths") or []:
        path = ROOT / entry
        if path.is_file():
            covered.add(entry)
        elif path.is_dir():
            for child in path.rglob("*"):
                if child.is_file():
                    # POSIX separators: a sample_ref is written as
                    # `ocr_engine/measurements.json`, and on Windows
                    # str(relative_to) hands back `ocr_engine\\measurements.json`, so
                    # every declared directory member read as missing and the pack
                    # refused an archive whose refs were all correct (pack job
                    # 163984232995). The gate resolves refs by package-relative
                    # POSIX path, so this set has to be in the same form.
                    covered.add(child.relative_to(ROOT).as_posix())
    return covered


def walk(node):
    """Yield every nested dict and list element."""
    yield node
    if isinstance(node, dict):
        for value in node.values():
            yield from walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from walk(item)


def artefact_counts() -> dict:
    """How many runs each artefact can back, overall and per language."""
    counts: dict = {}
    explicit = ROOT / "reports" / "bench9_explicit.json"
    if explicit.exists():
        data = json.loads(explicit.read_text())
        rows = data.get("rows", [])
        counts["reports/bench9_explicit.json"] = len(rows)
        per: dict = {}
        for row in rows:
            lang = SCRIPT_LANG.get(row["script"])
            if lang:
                per[lang] = per.get(lang, 0) + 1
        for lang, n in per.items():
            counts[f"reports/bench9_explicit.json#{lang}"] = n
    auto = ROOT / "reports" / "bench9_auto.json"
    if auto.exists():
        counts["reports/bench9_auto.json"] = len(json.loads(auto.read_text()).get("rows", []))
    return counts


def main() -> int:
    problems: list[str] = []
    checked = 0
    envelopes_path = ROOT / "reports" / "envelopes.json"
    if not envelopes_path.exists():
        print("no reports/envelopes.json", file=sys.stderr)
        return 1
    envelopes = json.loads(envelopes_path.read_text())
    counts = artefact_counts()

    def check(name: str, env: dict) -> None:
        nonlocal checked
        checked += 1
        source = env.get("source") or ""
        if not source:
            problems.append(f"{name}: no source")
        elif not (ROOT / source).exists():
            problems.append(f"{name}: source does not exist: {source}")
        basis = env.get("basis")
        if basis not in BASES:
            problems.append(f"{name}: basis {basis!r} not in {sorted(BASES)}")
        if basis == "measured":
            if not (env.get("sample") or "").strip():
                problems.append(f"{name}: measured with no sample string")
            declared = (env.get("samples") or {}).get("value")
            lang = name.split(".")[-1]
            key = f"{source}#{lang}" if f"{source}#{lang}" in counts else source
            if key in counts and declared is not None and declared != counts[key]:
                problems.append(f"{name}: claims {declared} samples, artefact has {counts[key]}")
        else:
            if not env.get("derived_from"):
                problems.append(f"{name}: {basis} without derived_from")

    for name, env in envelopes.items():
        if isinstance(env, dict) and "value" in env:
            check(name, env)
        elif isinstance(env, dict):
            for lang, sub in env.items():
                if isinstance(sub, dict) and "value" in sub:
                    check(f"{name}.{lang}", sub)

    # --- the LIVE answer, not a copy of it in a document
    #
    # This used to validate JSON blocks copied into DESIGN.md, against group names from
    # reports/measurements.json - a report nothing cited, whose numbers disagreed with the
    # published ones. A copy of an answer goes stale, and this one had: the example carried
    # contract_version 1.0, a generated_at the answer no longer has, and sample_refs that
    # resolved in nothing shipped. The answer is validated instead, and a copied block in
    # the design document that claims another contract version is a finding.
    table = json.loads((ROOT / "ocr_engine" / "measurements.json").read_text())
    groups = {row["id"]: row for row in table["records"]}
    import sys as _sys
    if str(ROOT) not in _sys.path:
        _sys.path.insert(0, str(ROOT))
    from ocr_engine import create_engine  # noqa: E402
    import tempfile
    probe_root = tempfile.mkdtemp(prefix="provenance-")
    live = create_engine(state_path=str(Path(probe_root) / "state" / "state.json")
                         ).capabilities(live=False)
    checked += 1
    if live.get("contract_version") != "1.5":
        problems.append(f"the live answer reports contract_version {live.get('contract_version')!r}, "
                        f"not \"1.5\"")
    for node in walk(live):
        if not isinstance(node, dict) or "basis" not in node:
            continue
        checked += 1
        basis = node["basis"]
        if basis not in BASES:
            problems.append(f"live answer: basis {basis!r} not in {sorted(BASES)}")
        ref = node.get("sample_ref")
        if basis == "measured" and not ref:
            problems.append(f"live answer: measured envelope without sample_ref ({node.get('unit')})")
        if basis in {"derived", "policy"} and not node.get("derived_from"):
            problems.append(f"live answer: {basis} envelope without derived_from ({node.get('unit')})")
        if isinstance(ref, str) and ref.startswith("file:"):
            # THE GATE'S RULE, NOT A BASENAME LOOKUP. A sample_ref is resolved against the
            # declared shipped set by PACKAGE-RELATIVE PATH. Resolving by basename is true
            # of the file it finds and false of the citation it is checking: it passed every
            # ref on r56 while gate 1.4.12 failed 191 of 191 of them, because the ref said
            # "measurements.json" and the shipped member is "ocr_engine/measurements.json".
            checked += 1
            named = ref[len("file:"):].split("#", 1)[0].strip().lstrip("./")
            row_id = ref.split("#", 1)[1] if "#" in ref else ""
            if named not in _declared_members():
                problems.append(
                    f"live answer: sample_ref {ref!r} names {named!r}, which is not a member "
                    f"of the declared shipped set (resolved by package-relative path, the "
                    f"same rule the gate uses)")
            elif row_id and row_id not in groups:
                problems.append(f"live answer: sample_ref points at a missing row: {ref}")
    design_path = ROOT / "DESIGN.md"
    design_text = design_path.read_text(encoding="utf-8") if design_path.exists() else ""
    blocks = re.findall(r"```json\n(.*?)```", design_text, re.S)
    parsed = 0
    for block in blocks:
        try:
            data = json.loads(block)
        except json.JSONDecodeError:
            continue
        parsed += 1
        for node in walk(data):
            if not isinstance(node, dict):
                continue
            if "contract_version" in node:
                checked += 1
                if node["contract_version"] != "1.5":
                    problems.append(f"DESIGN.md carries a copied document at contract_version "
                                    f"{node['contract_version']!r}, not the shipped \"1.5\"")
            if "licence" in node and isinstance(node["licence"], dict):
                checked += 1
                for field in ("id", "path"):
                    if not node["licence"].get(field):
                        problems.append(f"licence has no {field}")
            if "basis" in node:
                checked += 1
                basis = node["basis"]
                if basis not in BASES:
                    problems.append(f"basis {basis!r} not in {sorted(BASES)}")
                ref = node.get("sample_ref")
                if basis == "measured" and not ref:
                    problems.append(f"measured envelope without sample_ref: {node.get('unit')}")
                if basis in {"derived", "policy"} and not node.get("derived_from"):
                    problems.append(f"{basis} envelope without derived_from: {node.get('unit')}")
                if ref and ref.startswith("measurements.json#"):
                    checked += 1
                    group = ref.split("#", 1)[1].split("@")[0]
                    if group not in groups:
                        problems.append(f"sample_ref points at a missing group: {ref}")
    print(f"parsed {parsed} JSON blocks from DESIGN.md")

    design = design_text
    sources = set(re.findall(r'"source":\s*"([^"]+)"', design))
    for source in sorted(sources):
        # job inputs (C:/video.mp4) are not provenance; only relative artefact
        # paths are checked
        if ":" in source or source.startswith("/"):
            continue
        checked += 1
        # the table names itself relatively ("measurements.json"), because that is how a
        # row sitting inside it refers to the document it sits in; the file is
        # ocr_engine/measurements.json
        candidate = (ROOT / "ocr_engine" / source) if source == "measurements.json" \
            else (ROOT / source)
        if not candidate.exists():
            problems.append(f"DESIGN.md quotes a source that does not exist: {source}")

    print(f"checked {checked} provenance claims")
    if problems:
        print("PROBLEMS:")
        for problem in problems:
            print("  -", problem)
        return 1
    print("every source resolves and every measured envelope is backed by an artefact")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
