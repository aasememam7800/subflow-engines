"""Findings, checks and reports: the shapes everything else fills in."""
from __future__ import annotations

import dataclasses
import datetime
import typing

PASS, FAIL, SKIP, ABSENT, ERROR = "pass", "fail", "skip", "absent", "error"
# a check that had nothing to judge: its subject was absent from the package, so it did
# not judge anything. That is not a pass - a pass says the check looked and the package
# was right - and it is not a skip either, which says the check could not run on this
# machine. The distinction is the whole point of the status: it is the one word that
# says "this check does not speak about this package", and it is counted as its own row.
NOT_APPLICABLE = "not_applicable"
# a package that could not be imported on this machine: nothing about it was
# judged, which is not the same as judging it and finding it wanting
UNJUDGED = "unjudged"


@dataclasses.dataclass
class Finding:
    engine: str
    field: str
    expected: str
    found: str
    path: str = ""
    check: str = ""

    def line(self) -> str:
        where = f"{self.engine or '-'} field={self.field or '-'}"
        if self.path:
            where += f" at={self.path}"
        return f"{where}: expected {self.expected}; found {self.found}"


@dataclasses.dataclass
class Check:
    id: str
    title: str
    status: str = PASS
    findings: typing.List[Finding] = dataclasses.field(default_factory=list)
    notes: typing.List[str] = dataclasses.field(default_factory=list)
    suppressed: int = 0
    limit: int = 12
    applicable: bool = True
    # an advisory check reports a finding on every run and never changes the
    # verdict: it is how a rule that the contract has not written down yet is
    # made visible without turning a run red for something nobody can act on
    advisory: bool = False

    def fail(self, engine: str, field: str, expected: str, found: str,
             path: str = "") -> None:
        self.status = FAIL
        if len(self.findings) >= self.limit:
            self.suppressed += 1
            return
        self.findings.append(Finding(engine, field, expected, found, path, self.id))

    def note(self, text: str) -> None:
        self.notes.append(text)

    def not_applicable(self, text: str) -> None:
        """This check had nothing to judge, and the reason is a fact about the fleet.

        The status moves with the flag. Until 1.4.14 this set `applicable = False` and
        left `status` at its default `pass`, so the report printed N/A from the flag while
        the record carried "pass" - two statements about one check, and the one a reader
        or a tool took was whichever it happened to look at. A check that judged nothing
        does not carry the word for a check that judged and found nothing wrong.
        """
        self.applicable = False
        if self.status == PASS:
            self.status = NOT_APPLICABLE
        self.notes.append("not applicable: " + text)

    def skip(self, text: str) -> None:
        if self.status != FAIL:
            self.status = SKIP
        self.notes.append("not exercised: " + text)

    def to_dict(self) -> dict:
        return {
            "id": self.id, "title": self.title, "status": self.status,
            "applicable": self.applicable, "advisory": self.advisory,
            "findings": [dataclasses.asdict(f) for f in self.findings],
            "suppressed_findings": self.suppressed,
            "notes": self.notes,
        }


@dataclasses.dataclass
class EngineReport:
    id: str
    status: str
    source: str = ""
    version: str = ""
    checks: typing.List[Check] = dataclasses.field(default_factory=list)
    absent_reason: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "status": self.status, "source": self.source,
                "version": self.version, "absent_reason": self.absent_reason,
                "checks": [c.to_dict() for c in self.checks]}


@dataclasses.dataclass
class Report:
    engines: typing.List[EngineReport] = dataclasses.field(default_factory=list)
    absent: typing.List[dict] = dataclasses.field(default_factory=list)
    generated_at: str = dataclasses.field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc)
        .replace(microsecond=0).isoformat())
    gate_version: str = ""
    contract: dict = dataclasses.field(default_factory=dict)
    gate_error: str = ""

    def to_dict(self) -> dict:
        counts = {PASS: 0, FAIL: 0, SKIP: 0, ABSENT: 0, ERROR: 0, NOT_APPLICABLE: 0}
        not_applicable = 0
        suppressed = 0
        unjudged = 0
        advisory = 0
        for engine in self.engines:
            if engine.status == UNJUDGED:
                # nothing about this package was judged: its one finding says why, and
                # counting it as a failure would report the machine as the package's fault
                unjudged += 1
                continue
            for check in engine.checks:
                suppressed += check.suppressed
                if check.status == NOT_APPLICABLE or (check.status == PASS
                                                      and not check.applicable):
                    # the second leg reads records written before 1.4.14, whose status
                    # said pass while the flag said the check judged nothing; a record is
                    # counted by what it says, and both say the same thing
                    not_applicable += 1
                    continue
                if check.advisory and check.status == FAIL:
                    advisory += 1
                    continue      # reported, and not counted in the verdict
                counts[check.status] = counts.get(check.status, 0) + 1
            if engine.status == ABSENT:
                counts[ABSENT] += 1
        counts[ABSENT] += len(self.absent)
        return {
            "gate_version": self.gate_version,
            "contract": self.contract,
            "gate_error": self.gate_error,
            "generated_at": self.generated_at,
            "summary": {
                "engines": len(self.engines) + len(self.absent),
                "pass": counts[PASS], "fail": counts[FAIL],
                "skip": counts[SKIP], "absent": counts[ABSENT],
                "not_applicable": not_applicable,
                "engine_checks": counts[PASS] + counts[FAIL] + counts[SKIP] + advisory,
                "advisory_failures": advisory,
                "suppressed_findings": suppressed,
                "unjudged": unjudged,
                "gate_errors": counts[ERROR],
                "verdict": ("unjudged" if unjudged and not counts[FAIL]
                            and not counts[ERROR] and not self.gate_error
                            else "fail" if counts[FAIL] or counts[ERROR] or self.gate_error
                            else "pass"),
            },
            "engines": [e.to_dict() for e in self.engines],
            "absent": self.absent,
        }
