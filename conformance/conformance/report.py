"""Rendering the report: one for a person, one for a machine.

A record a package ships may name only what is true wherever it is read, which excludes
the directory the run happened in. So the package root is written as `<package>` in every
rendering, and the absolute path is printed to the console where a reader can see it: the
rule the packages apply to their own records, applied to the instrument that writes one.
"""
from __future__ import annotations

import os

from .model import ABSENT, ERROR, FAIL, NOT_APPLICABLE, PASS, SKIP

PACKAGE = "<package>"


def package_roots(data) -> list:
    """The absolute package roots this report mentions, longest first."""
    roots = []
    for engine in data.get("engines") or []:
        source = engine.get("source")
        if isinstance(source, str) and os.path.isabs(source):
            roots.append(os.path.abspath(source))
    return sorted(set(roots), key=len, reverse=True)


def redact(node, roots):
    """Replace every package root with the constant, everywhere in the record."""
    if isinstance(node, str):
        for root in roots:
            if root and root in node:
                node = node.replace(root, PACKAGE)
        return node
    if isinstance(node, dict):
        return {key: redact(value, roots) for key, value in node.items()}
    if isinstance(node, list):
        return [redact(value, roots) for value in node]
    return node


def record(report) -> dict:
    """The report as it may be shipped: package roots replaced by a constant."""
    data = report.to_dict()
    return redact(data, package_roots(data))

MARKS = {PASS: "PASS", FAIL: "FAIL", SKIP: "SKIP", ABSENT: "ABSENT", ERROR: "ERROR",
         NOT_APPLICABLE: "N/A"}


def text(report) -> str:
    data = record(report)
    lines = [f"conformance gate {data['gate_version']}   {data['generated_at']}"]
    contract = data.get("contract") or {}
    implemented = contract.get("implemented")
    implemented_text = (f"{implemented[0]}.{implemented[1]}"
                        if isinstance(implemented, (list, tuple)) else "unknown")
    lines.append("contract set: " + (", ".join(contract.get("declared") or []) or "none")
                 + "   implemented: " + implemented_text
                 + "   source: " + str(contract.get("source") or "not told"))
    if contract.get("older_than_the_gate"):
        lines.append("note: " + str(contract["older_than_the_gate"]))
    if data.get("gate_error"):
        lines.append("GATE ERROR: " + str(data["gate_error"]))
    engines = ", ".join(
        f"{e['id']} {e['version'] or ''}".strip() for e in data["engines"]) or "none"
    absent = ", ".join(f"{a['id']} (absent)" for a in data["absent"])
    lines.append(f"engines: {engines}{', ' + absent if absent else ''}")
    summary = data["summary"]
    if summary.get("suppressed_findings"):
        lines.append(f"suppressed findings: {summary['suppressed_findings']} beyond the "
                     f"twelve printed per check")
    lines.append(f"verdict: {summary['verdict'].upper()}   "
                 f"pass {summary['pass']}  fail {summary['fail']}  "
                 f"skip {summary['skip']}  absent {summary['absent']}  "
                 f"not applicable {summary.get('not_applicable', 0)}   "
                 + (f"unjudged {summary['unjudged']}   " if summary.get("unjudged") else "")
                 + (f"advisory {summary['advisory_failures']}   "
                    if summary.get("advisory_failures") else "")
                 + f"({summary.get('engine_checks', summary['pass'])} checks against the "
                 f"engine, {summary.get('not_applicable', 0)} not applicable)")
    lines.append("")
    for engine in data["engines"]:
        if engine.get("status") == "unjudged":
            reasons = [note for check in engine.get("checks") or []
                       for note in check.get("notes") or []
                       if note.startswith("not judged:")]
            lines.append(f"{engine['id']}  COULD NOT JUDGE: "
                         + (reasons[0] if reasons else "the package could not be imported"))
            continue
        lines.append(f"{engine['id']}  {engine['version']}  "
                     f"[{engine['status'].upper()}]  {engine['source']}")
        for check in engine["checks"]:
            mark = ("N/A" if check["status"] == NOT_APPLICABLE
                    or (check["status"] == PASS and not check.get("applicable", True))
                    else MARKS[check["status"]])
            label = f"  {check['id']:<24} {mark:<6} {check['title']}"
            if check.get("advisory"):
                label += "   [advisory]"
            lines.append(label)
            for finding in check["findings"]:
                lines.append(f"      {finding['engine']} field={finding['field']}"
                             f"{' at=' + finding['path'] if finding['path'] else ''}: "
                             f"expected {finding['expected']}; found {finding['found']}")
            if check.get("suppressed_findings"):
                lines.append(f"      ... and {check['suppressed_findings']} more "
                             f"findings of the same kind, not printed")
            for note in check["notes"]:
                lines.append(f"      note: {note}")
            if check.get("advisory"):
                # An advisory check that prints no line is indistinguishable from one that
                # does not exist, which is the defect the silent-check half of this motion
                # exists to fix. So it says it ran and what it found, every run, and says
                # in the same breath that its verdict does not move the outcome.
                said = ("it judged this package and found nothing to report"
                        if not check["findings"] else
                        f"it reported {len(check['findings'])} finding(s)")
                lines.append(f"      note: advisory check, {said}; its verdict does not "
                             "move the gate's outcome")
        lines.append("")
    for entry in data["absent"]:
        lines.append(f"{entry['id']}  ABSENT  {entry['reason']}")
    if data["absent"]:
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def markdown(report) -> str:
    data = record(report)
    summary = data["summary"]
    out = [f"# Conformance report", "",
           f"Gate {data['gate_version']} run at {data['generated_at']}.",
           f"Verdict: **{summary['verdict'].upper()}** "
           f"({summary['pass']} pass, {summary['fail']} fail, "
           f"{summary['skip']} skip, {summary['absent']} absent, "
           f"{summary.get('not_applicable', 0)} not applicable: "
           f"{summary.get('engine_checks', summary['pass'])} checks against the engine, "
           f"{summary.get('not_applicable', 0)} not applicable"
           + (f", {summary['advisory_failures']} advisory"
              if summary.get("advisory_failures") else "") + ")."]
    contract = data.get("contract") or {}
    implemented = contract.get("implemented")
    implemented_text = (f"{implemented[0]}.{implemented[1]}"
                        if isinstance(implemented, (list, tuple)) else "unknown")
    out.append(f"Contract set: {', '.join(contract.get('declared') or []) or 'none'} "
               f"(implemented {implemented_text}) — source: "
               f"{contract.get('source') or 'not told'}.")
    if contract.get("older_than_the_gate"):
        out.append(f"**Note:** {contract['older_than_the_gate']}.")
    if data.get("gate_error"):
        out.append(f"**GATE ERROR:** {data['gate_error']}")
    if summary.get("suppressed_findings"):
        out.append(f"{summary['suppressed_findings']} findings were suppressed beyond "
                   f"the twelve printed per check.")
    out.append("")
    for engine in data["engines"]:
        out.append(f"## {engine['id']} {engine['version']}")
        out.append("")
        out.append("| check | status | what it asks |")
        out.append("| --- | --- | --- |")
        for check in engine["checks"]:
            mark = ("N/A" if check["status"] == NOT_APPLICABLE
                    or (check["status"] == PASS and not check.get("applicable", True))
                    else MARKS[check["status"]])
            out.append(f"| {check['id']} | {mark} | {check['title']} |")
        out.append("")
        for check in engine["checks"]:
            if check["findings"]:
                out.append(f"**{check['id']}**")
                out.append("")
                if check.get("suppressed_findings"):
                    out.append(f"- ... and {check['suppressed_findings']} more "
                               f"findings of the same kind")
                for finding in check["findings"]:
                    out.append(f"- `{finding['engine']}` field `{finding['field']}`"
                               f"{(' at `' + finding['path'] + '`') if finding['path'] else ''}: "
                               f"expected {finding['expected']}; found {finding['found']}")
                out.append("")
            for note in check["notes"]:
                out.append(f"- note ({check['id']}): {note}")
        out.append("")
    for entry in data["absent"]:
        out.append(f"## {entry['id']} — ABSENT")
        out.append("")
        out.append(entry["reason"])
        out.append("")
    return "\n".join(out).rstrip() + "\n"
