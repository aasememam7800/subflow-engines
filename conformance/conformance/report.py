"""Rendering the report: one for a person, one for a machine."""
from __future__ import annotations

from .model import ABSENT, ERROR, FAIL, PASS, SKIP

MARKS = {PASS: "PASS", FAIL: "FAIL", SKIP: "SKIP", ABSENT: "ABSENT", ERROR: "ERROR"}


def text(report) -> str:
    data = report.to_dict()
    lines = [f"conformance gate {data['gate_version']}   {data['generated_at']}"]
    engines = ", ".join(
        f"{e['id']} {e['version'] or ''}".strip() for e in data["engines"]) or "none"
    absent = ", ".join(f"{a['id']} (absent)" for a in data["absent"])
    lines.append(f"engines: {engines}{', ' + absent if absent else ''}")
    summary = data["summary"]
    lines.append(f"verdict: {summary['verdict'].upper()}   "
                 f"pass {summary['pass']}  fail {summary['fail']}  "
                 f"skip {summary['skip']}  absent {summary['absent']}")
    lines.append("")
    for engine in data["engines"]:
        lines.append(f"{engine['id']}  {engine['version']}  "
                     f"[{engine['status'].upper()}]  {engine['source']}")
        for check in engine["checks"]:
            lines.append(f"  {check['id']:<24} {MARKS[check['status']]:<6} {check['title']}")
            for finding in check["findings"]:
                lines.append(f"      {finding['engine']} field={finding['field']}"
                             f"{' at=' + finding['path'] if finding['path'] else ''}: "
                             f"expected {finding['expected']}; found {finding['found']}")
            if check.get("suppressed_findings"):
                lines.append(f"      ... and {check['suppressed_findings']} more "
                             f"findings of the same kind, not printed")
            for note in check["notes"]:
                lines.append(f"      note: {note}")
        lines.append("")
    for entry in data["absent"]:
        lines.append(f"{entry['id']}  ABSENT  {entry['reason']}")
    if data["absent"]:
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def markdown(report) -> str:
    data = report.to_dict()
    out = [f"# Conformance report", "",
           f"Gate {data['gate_version']} run at {data['generated_at']}.",
           f"Verdict: **{data['summary']['verdict'].upper()}** "
           f"({data['summary']['pass']} pass, {data['summary']['fail']} fail, "
           f"{data['summary']['skip']} skip, {data['summary']['absent']} absent).", ""]
    for engine in data["engines"]:
        out.append(f"## {engine['id']} {engine['version']}")
        out.append("")
        out.append("| check | status | what it asks |")
        out.append("| --- | --- | --- |")
        for check in engine["checks"]:
            out.append(f"| {check['id']} | {MARKS[check['status']]} | {check['title']} |")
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
