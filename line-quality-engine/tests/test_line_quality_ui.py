import json, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from line_quality_engine.line_quality import LineCue
from line_quality_engine.line_quality_ui import (BINDING_SPEC, PanelSession,
                                       format_time, text_direction)

LONG = "هذا سطر طويل جدًا يتجاوز الحد المسموح به على الشاشة بالتأكيد نعم"

def session():
    return PanelSession([
        LineCue(0, 2, "سطر سليم", confidence=.95),
        LineCue(1.5, 3, "متداخل", confidence=.9),
        LineCue(3.2, 4.2, LONG, confidence=.9),
        LineCue(4.4, 6.4, "نفس الجملة هنا", confidence=.9),
        LineCue(6.6, 8.6, "نفس الجملة هنا", confidence=.88),
    ])

def test_panel_headline_verdict_and_rows():
    p = session().panel()
    assert p.verdict == "has_errors" and "أخطاء:" in p.headline_ar
    assert p.cues_total == 5 and p.cues_with_issues >= 3
    assert p.rows[0].worst_severity is None and p.rows[0].badge_ar is None
    assert p.rows[1].worst_severity == "error" and p.rows[1].badge_ar == "خطأ"
    assert p.rows[1].direction == "rtl" and text_direction("hello") == "ltr"
    assert format_time(65.5) == "01:05.500"

def test_clean_panel_and_empty_filter_state():
    s = PanelSession([LineCue(0, 2, "مرحبا", confidence=.95)])
    p = s.panel()
    assert p.verdict == "clean" and "سليمة" in p.headline_ar
    assert s.panel(severity="error").empty_state_ar
    assert s.next_issue_cue(0) is None

def test_file_level_issue_is_banner_not_row():
    s = PanelSession([LineCue(0, 2, "سطر مستورد"), LineCue(2, 4, "ثانٍ")])
    p = s.panel()
    assert len(p.file_issues) == 1
    assert all(not r.issues for r in p.rows) and p.cues_with_issues == 0

def test_suggestion_preview_before_after():
    p = session().panel()
    sugg = [s for r in p.rows for s in r.suggestions]
    shift = next(s for s in sugg if s.code == "shift_after_previous")
    assert shift.can_apply and shift.action == "apply"
    assert shift.before_timing != shift.after_timing and shift.after_timing
    rewrap = next(s for s in sugg if s.code == "rewrap")
    assert rewrap.before_text == LONG and "\n" in rewrap.after_text

def test_review_only_suggestion_has_no_apply_and_no_bulk():
    s = session()
    dup = next(x for x in s.report.suggestions if x.code == "review_duplicate")
    view = next(v for r in s.panel().rows for v in r.suggestions
                if v.id == dup.id)
    assert view.action == "review" and not view.can_apply
    try:
        s.decide(dup.id, "approved"); assert False
    except ValueError as e:
        assert "review_only" in str(e)
    s.approve_all_applyable()
    assert s.decisions[dup.id] == "pending"     # bulk never touches it

def test_decisions_rejected_not_applied_and_unknown_refused():
    s = session()
    sid = [x.id for x in s.report.suggestions if x.code == "shift_after_previous"][0]
    s.decide(sid, "rejected")
    cues = s.apply(s.cues)
    assert cues[1].start == 1.5                  # rejected stays
    try:
        s.decide("9:nope", "approved"); assert False
    except ValueError:
        pass
    try:
        s.decide(sid, "maybe"); assert False
    except ValueError:
        pass

def test_apply_approved_then_reanalysis_shows_remainder():
    s = session()
    s.approve_all_applyable()
    before = s.panel().counts["error"]
    cues = s.apply(s.cues)
    assert cues[1].start > cues[0].end           # overlap fixed
    assert s.panel().counts["error"] < before    # remainder is real, re-analyzed
    assert all(d == "pending" for d in s.decisions.values())

def test_stale_report_refused_after_user_edit():
    s = session()
    s.approve_all_applyable()
    edited = list(s.cues)
    edited[2] = LineCue(3.2, 4.2, "نص عدّله المستخدم", confidence=.9)
    try:
        s.apply(edited); assert False
    except ValueError as e:
        assert "stale_report" in str(e)

def test_filter_sort_search_and_navigation_wrap():
    s = session()
    errors = s.panel(severity="error")
    assert errors.rows and all(
        any(i.severity == "error" for i in r.issues) for r in errors.rows)
    by_sev = s.panel(sort="severity", only_issues=True)
    assert by_sev.rows[0].worst_severity == "error"
    assert [r.index for r in s.panel(search="متداخل").rows] == [1]
    first, last = s.issue_cue_indices()[0], s.issue_cue_indices()[-1]
    assert s.next_issue_cue(last) == first       # wraps forward
    assert s.next_issue_cue(first, direction=-1) == last
    try:
        s.panel(severity="fatal"); assert False
    except ValueError:
        pass

def test_panel_json_serializable_and_object_names_unique():
    p = session().panel()
    json.dumps(p.to_dict(), ensure_ascii=False)  # snapshot contract for Qt
    names = [r.object_name for r in p.rows] + \
            [s.object_name for r in p.rows for s in r.suggestions]
    assert len(names) == len(set(names))
    assert BINDING_SPEC["object_names"]["panel"] == "lineQualityPanel"
    assert all(r.accessibility_ar for r in p.rows)


def test_conflicting_suggestions_cannot_both_be_approved():
    # merging a flashing cue with its neighbour conflicts with extending
    # that same cue: the panel must refuse the second approval by name
    cues = [LineCue(0, 0.5, "hello", confidence=.9),
            LineCue(1.0, 4, "world today", confidence=.9)]
    s = PanelSession(cues, language="en")
    merge = [x.id for x in s.report.suggestions if x.code == "merge_cues"]
    extend = [x.id for x in s.report.suggestions if x.code == "extend_duration"]
    assert merge and extend
    s.decide(merge[0], "approved")
    try:
        s.decide(extend[0], "approved"); assert False
    except ValueError as e:
        assert "suggestion_conflict" in str(e)
    s.approve_all_applyable()  # must not approve the conflicting remainder
    assert s.decisions[extend[0]] != "approved"
    s.apply(cues)  # and applying the approved set must not raise

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn(); print("ok", name)
