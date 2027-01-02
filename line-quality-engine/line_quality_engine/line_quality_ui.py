"""ربط واجهة «Line Quality Engine» — طبقة عرض مستقلة عن Qt، بلا دمج في أي تطبيق مضيف.

تحوّل QualityReport إلى بنية جاهزة للعرض (صفوف سطور، شارات خطورة، بطاقات
اقتراح قبل/بعد، قرارات موافقة/رفض) تستطيع واجهة التطبيق المضيف ربطها لاحقًا دون أن
تعرف تفاصيل المحرك. قواعد السلامة هنا:

- الاقتراح بلا تغيير مقترح (مراجعة فقط) لا يظهر له زر تطبيق، ولا يدخل
  الموافقة الجماعية؛ تطبيقه كان سيكون زرًا لا يفعل شيئًا.
- بصمة السطور تُحسب عند التحليل؛ لو عدّل المستخدم سطرًا واللوحة مفتوحة،
  التطبيق يُرفض (stale_report) بدل تطبيق اقتراح بمعرّف فهرسي على سطر آخر.
- بعد التطبيق يُعاد التحليل فورًا وتُصفَّر القرارات، فاللوحة تعرض الباقي
  الحقيقي لا حالة قديمة.
- أسماء الأتمتة (objectName) عقد منفصل عن أسماء التنسيق، فريدة لكل عنصر،
  لاختبارات pytest-qt لاحقًا دون إعادة تسمية أنماط موجودة.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import re
import unicodedata

from .line_quality import (ENGINE_DISPLAY_NAME, LineCue, QualityConfig,
                           QualityReport, analyze, apply_approved,
                           visible_text)

SEVERITY_AR = {"error": "خطأ", "warning": "تنبيه", "info": "ملاحظة"}
SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}
# رموز لون دلالية لا قيم لون: الواجهة الداكنة تربطها بثيمها
SEVERITY_TOKEN = {"error": "danger", "warning": "warning", "info": "muted"}

# عقد ربط الواجهة: إشارات تصدرها اللوحة وفتحات تستقبلها، وأسماء أتمتة ثابتة.
BINDING_SPEC = {
    "signals": ["cue_selected(index)", "suggestion_decided(id, decision)",
                "apply_requested(approved_ids)", "refresh_requested()"],
    "slots": ["set_panel(panel_dict)", "set_filter(severity_or_none)",
              "set_decision(id, decision)"],
    "object_names": {
        "panel": "lineQualityPanel", "summary": "lineQualitySummary",
        "file_banner": "lineQualityFileBanner", "issue_list": "lineQualityIssueList",
        "filter": "lineQualitySeverityFilter", "approve_all": "lineQualityApproveAllButton",
        "apply": "lineQualityApplyButton", "refresh": "lineQualityRefreshButton",
        "empty_state": "lineQualityEmptyState",
        "cue_row_pattern": "lineQualityCueRow_{index}",
        "suggestion_pattern": "lineQualitySuggestion_{slug}",
    },
    "note_ar": "اسم الأتمتة خاصية منفصلة عن اسم التنسيق؛ لا يُعاد تسمية أنماط قائمة.",
}


def format_time(seconds: float) -> str:
    """mm:ss.mmm by total milliseconds: 59.9999 rounds to 01:00.000, never
    00:60.000; non-finite timing (an invalid_timing cue) shows a named
    placeholder instead of crashing the panel or lying as 00:00.000."""
    if not isinstance(seconds, (int, float)) \
            or isinstance(seconds, bool) or not math.isfinite(seconds):
        return "--:--.---"
    sign = "-" if seconds < 0 else ""
    # Split before scaling: abs(seconds) * 1000 overflows to inf for a
    # huge finite timing (1e308) and int(inf) crashes the panel.
    whole = int(abs(seconds) // 1)
    ms = int(round((abs(seconds) - whole) * 1000))
    if ms == 1000:
        whole, ms = whole + 1, 0
    m, sec = divmod(whole, 60)
    return f"{sign}{m:02d}:{sec:02d}.{ms:03d}"


def text_direction(text: str) -> str:
    """First strong directional character of the visible text decides:
    an English line quoting Arabic is ltr, digits/tags do not decide."""
    for ch in visible_text(text or ""):
        bidi = unicodedata.bidirectional(ch)
        if bidi in ("R", "AL"):
            return "rtl"
        if bidi == "L":
            return "ltr"
    return "ltr"


def _slug(suggestion_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", suggestion_id).strip("_")


def cues_fingerprint(cues: list[LineCue]) -> str:
    raw = repr([(c.start, c.end, c.text, c.source_text, c.confidence,
                 c.speaker, c.language) for c in cues]).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class IssueView:
    cue_index: int
    code: str
    severity: str
    severity_ar: str
    color_token: str
    detail_ar: str
    measured_label: str | None

    def to_dict(self) -> dict:
        return vars(self).copy()


@dataclass(frozen=True)
class SuggestionView:
    id: str
    cue_index: int
    code: str
    description_ar: str
    action: str                    # apply | review
    can_apply: bool
    decision: str                  # pending | approved | rejected
    before_text: str
    after_text: str | None
    before_timing: str
    after_timing: str | None
    object_name: str
    accessibility_ar: str
    # temporal split preview: [{start, end, text}, ...], else empty
    after_cues: tuple = ()

    def to_dict(self) -> dict:
        d = vars(self).copy()
        d["after_cues"] = [dict(c) for c in self.after_cues]
        return d


@dataclass(frozen=True)
class CueRowView:
    index: int
    time_label: str
    text: str
    direction: str
    worst_severity: str | None
    badge_ar: str | None
    issues: tuple
    suggestions: tuple
    metrics: dict
    object_name: str
    accessibility_ar: str

    def to_dict(self) -> dict:
        d = vars(self).copy()
        d["metrics"] = dict(self.metrics)
        d["issues"] = [i.to_dict() for i in self.issues]
        d["suggestions"] = [s.to_dict() for s in self.suggestions]
        return d


@dataclass(frozen=True)
class PanelView:
    engine_name: str
    headline_ar: str
    verdict: str                   # clean | needs_review | has_errors
    score: float
    counts: dict
    cues_total: int
    cues_with_issues: int
    file_issues: tuple             # cue_index == -1: شريط علوي لا صف سطر
    rows: tuple
    pending_suggestions: int
    approved_suggestions: int
    empty_state_ar: str | None

    def to_dict(self) -> dict:
        d = vars(self).copy()
        d["counts"] = dict(self.counts)
        d["file_issues"] = [i.to_dict() for i in self.file_issues]
        d["rows"] = [r.to_dict() for r in self.rows]
        return d


def _issue_view(issue) -> IssueView:
    label = None
    if issue.measured is not None and issue.limit is not None:
        label = f"{issue.measured} / حد {issue.limit}"
    elif issue.measured is not None:
        label = str(issue.measured)
    return IssueView(issue.cue_index, issue.code, issue.severity,
                     SEVERITY_AR[issue.severity], SEVERITY_TOKEN[issue.severity],
                     issue.detail, label)


class PanelSession:
    """جلسة لوحة واحدة: تحليل + قرارات + تطبيق محروس + إعادة تحليل."""

    def __init__(self, cues: list[LineCue],
                 config: QualityConfig | None = None,
                 language: str | None = None):
        # config=None: per-language profile limits apply (all 20 program
        # languages); an explicit config overrides them for every cue
        self._config = config
        self._language = language
        self._load(cues)

    def _load(self, cues: list[LineCue]) -> None:
        self.cues = list(cues)
        self.report: QualityReport = analyze(
            self.cues, self._config, language=self._language)
        self.fingerprint = cues_fingerprint(self.cues)
        self.decisions: dict[str, str] = {s.id: "pending"
                                           for s in self.report.suggestions}

    # --- قرارات ---
    def _suggestion(self, sid: str):
        for s in self.report.suggestions:
            if s.id == sid:
                return s
        raise ValueError(f"unknown_suggestion_id:{sid}")

    @staticmethod
    def _can_apply(s) -> bool:
        return any(v is not None for v in
                   (s.proposed_text, s.proposed_start, s.proposed_end,
                    s.proposed_cues))

    def decide(self, sid: str, decision: str) -> None:
        if decision not in ("pending", "approved", "rejected"):
            raise ValueError(f"bad_decision:{decision}")
        s = self._suggestion(sid)
        if decision == "approved" and not self._can_apply(s):
            raise ValueError(f"review_only_not_applyable:{sid}")
        if decision == "approved":
            for other in self.report.suggestions:
                if other.id == sid or self.decisions[other.id] != "approved":
                    continue
                # a replacement (split of one cue, merge of two) conflicts
                # with any other approved write/replacement touching its span
                def span(x):
                    last = x.consumed_cue_index \
                        if x.consumed_cue_index is not None else x.cue_index
                    return set(range(x.cue_index, last + 1))
                if (s.proposed_cues is not None
                        or other.proposed_cues is not None) \
                        and span(s) & span(other):
                    raise ValueError(f"suggestion_conflict:{sid}:{other.id}")
                if other.cue_index != s.cue_index:
                    continue
                for a, b in ((s.proposed_text, other.proposed_text),
                             (s.proposed_start, other.proposed_start),
                             (s.proposed_end, other.proposed_end)):
                    if a is not None and b is not None and a != b:
                        raise ValueError(f"suggestion_conflict:{sid}:{other.id}")
        self.decisions[sid] = decision

    def approve_all_applyable(self) -> int:
        """موافقة جماعية على القابل للتطبيق فقط؛ المراجعة فقط تبقى معلقة."""
        n = 0
        for s in self.report.suggestions:
            if self._can_apply(s) and self.decisions[s.id] == "pending":
                try:
                    self.decide(s.id, "approved")
                except ValueError:
                    continue  # conflicts with an approved write: stays pending
                n += 1
        return n

    def apply(self, current_cues: list[LineCue]) -> list[LineCue]:
        """يطبق الموافق عليه فقط، ويرفض لو السطور تغيرت بعد التحليل."""
        if cues_fingerprint(current_cues) != self.fingerprint:
            raise ValueError("stale_report:cues_changed_since_analysis")
        approved = {sid for sid, d in self.decisions.items()
                    if d == "approved"}
        if not approved:
            return list(self.cues)   # nothing approved: decisions survive
        new_cues = apply_approved(self.cues, self.report, approved)
        self._load(new_cues)      # إعادة تحليل فورية وقرارات جديدة
        return new_cues

    # --- تنقل ---
    def issue_cue_indices(self) -> list[int]:
        return sorted({i.cue_index for i in self.report.issues
                       if i.cue_index >= 0})

    def next_issue_cue(self, current: int, direction: int = 1) -> int | None:
        idx = self.issue_cue_indices()
        if not idx:
            return None
        if direction >= 0:
            later = [i for i in idx if i > current]
            return later[0] if later else idx[0]      # التفاف
        earlier = [i for i in idx if i < current]
        return earlier[-1] if earlier else idx[-1]

    # --- عرض ---
    def panel(self, severity: str | None = None, only_issues: bool = False,
              sort: str = "timeline", search: str = "") -> PanelView:
        if severity is not None and severity not in SEVERITY_AR:
            raise ValueError(f"bad_severity:{severity}")
        if sort not in ("timeline", "severity"):
            raise ValueError(f"bad_sort:{sort}")
        issues_by_cue: dict[int, list] = {}
        file_issues = []
        for issue in self.report.issues:
            if issue.cue_index < 0:
                file_issues.append(_issue_view(issue))
            else:
                issues_by_cue.setdefault(issue.cue_index, []).append(
                    _issue_view(issue))
        sugg_by_cue: dict[int, list] = {}
        for s in self.report.suggestions:
            cue = self.cues[s.cue_index]
            can = self._can_apply(s)
            after_timing = None
            after_text = s.proposed_text
            after_cues: tuple = ()
            if s.proposed_cues:
                after_cues = tuple(
                    {"start": p.start, "end": p.end, "text": p.text,
                     "timing_label": f"{format_time(p.start)} ← {format_time(p.end)}"}
                    for p in s.proposed_cues)
                after_text = "\n---\n".join(p.text for p in s.proposed_cues)
                after_timing = (f"{format_time(s.proposed_cues[0].start)}"
                                f" ← {format_time(s.proposed_cues[-1].end)}"
                                f" ({len(s.proposed_cues)} أجزاء)")
            elif s.proposed_start is not None or s.proposed_end is not None:
                after_timing = (f"{format_time(s.proposed_start if s.proposed_start is not None else cue.start)}"
                                f" ← {format_time(s.proposed_end if s.proposed_end is not None else cue.end)}")
            sugg_by_cue.setdefault(s.cue_index, []).append(SuggestionView(
                id=s.id, cue_index=s.cue_index, code=s.code,
                description_ar=s.description_ar,
                action="apply" if can else "review", can_apply=can,
                decision=self.decisions[s.id],
                before_text=(cue.text if s.consumed_cue_index is None else
                             cue.text + "\n---\n"
                             + self.cues[s.consumed_cue_index].text),
                after_text=after_text,
                before_timing=(
                    f"{format_time(cue.start)} ← {format_time(cue.end)}"
                    if s.consumed_cue_index is None else
                    f"{format_time(cue.start)} ← "
                    f"{format_time(self.cues[s.consumed_cue_index].end)}"
                    f" (سطران)"),
                after_timing=after_timing,
                object_name=f"lineQualitySuggestion_{_slug(s.id)}",
                accessibility_ar=(f"اقتراح للسطر {s.cue_index + 1}: "
                                  f"{s.description_ar}"),
                after_cues=after_cues))

        rows = []
        for i, cue in enumerate(self.cues):
            cue_issues = tuple(sorted(
                issues_by_cue.get(i, []),
                key=lambda v: SEVERITY_RANK[v.severity]))
            worst = cue_issues[0].severity if cue_issues else None
            if only_issues and not cue_issues:
                continue
            if severity and not any(v.severity == severity
                                    for v in cue_issues):
                continue
            if search and search.casefold() not in cue.text.casefold():
                continue
            rows.append(CueRowView(
                index=i,
                time_label=f"{format_time(cue.start)} ← {format_time(cue.end)}",
                text=cue.text, direction=text_direction(cue.text),
                worst_severity=worst,
                badge_ar=SEVERITY_AR[worst] if worst else None,
                issues=cue_issues,
                suggestions=tuple(sugg_by_cue.get(i, [])),
                metrics=dict(self.report.metrics[i]) if i < len(self.report.metrics) else {},
                object_name=f"lineQualityCueRow_{i}",
                accessibility_ar=(f"سطر {i + 1}، {len(cue_issues)} ملاحظة"
                                  if cue_issues else f"سطر {i + 1}، سليم")))
        if sort == "severity":
            rows.sort(key=lambda r: (SEVERITY_RANK.get(r.worst_severity, 3),
                                     r.index))

        counts = self.report.counts
        cues_with = len(issues_by_cue)
        if not self.cues:
            verdict = "clean"
            headline = "لا سطور للفحص"
        elif counts["error"]:
            verdict = "has_errors"
            headline = (f"أخطاء: {counts['error']} · تنبيهات: {counts['warning']}"
                        f" · ملاحظات: {counts['info']} — في {cues_with} سطر")
        elif counts["warning"]:
            verdict = "needs_review"
            headline = (f"تنبيهات: {counts['warning']} · ملاحظات: {counts['info']}"
                        f" — في {cues_with} سطر")
        else:
            verdict = "clean"
            headline = "السطور سليمة — لا أخطاء ولا تنبيهات"
        return PanelView(
            engine_name=ENGINE_DISPLAY_NAME, headline_ar=headline, verdict=verdict,
            score=self.report.score, counts=dict(counts),
            cues_total=len(self.cues), cues_with_issues=cues_with,
            file_issues=tuple(file_issues), rows=tuple(rows),
            pending_suggestions=sum(1 for d in self.decisions.values()
                                    if d == "pending"),
            approved_suggestions=sum(1 for d in self.decisions.values()
                                     if d == "approved"),
            empty_state_ar=(None if rows else
                            "لا سطور في الملف" if not self.cues else
                            "لا سطور مطابقة للفلتر الحالي"))
