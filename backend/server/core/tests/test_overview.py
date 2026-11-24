from core.overview import build_overview, fill_days


def _project(slug, *, collects=True, commits=(), issues=(), conversations=()):
    return {"slug": slug, "name": slug.upper(), "key": slug[:3].upper(), "commit_count": None,
            "collects": collects, "commits": list(commits), "tags": [], "issues": list(issues),
            "conversations": list(conversations)}


def test_empty_workspace_renders_zeros_and_no_window():
    o = build_overview([])
    assert o["totals"] == {"projects": 0, "commits": 0, "issues": 0, "conversations": None, "tokens": None}
    assert o["window"] is None


def test_unmeasured_is_not_zero():
    # a project that never collects sessions gives no conversation figures at all
    o = build_overview([_project("a", collects=False, commits=["2026-11-01T10:00:00+02:00"])])
    assert o["totals"]["conversations"] is None and o["totals"]["tokens"] is None
    # an unmeasured record counts as a conversation but adds no tokens
    o = build_overview([_project("a", conversations=[("2026-11-01T10:00:00Z", None), ("2026-11-02T10:00:00Z", 5)])])
    assert o["totals"]["conversations"] == 2 and o["totals"]["tokens"] == 5


def test_window_anchored_on_the_data_and_change_pct():
    commits = ["2026-10-01T09:00:00+03:00"] * 2 + ["2026-10-31T09:00:00+03:00"] * 3
    o = build_overview([_project("a", commits=commits)])
    assert o["window"] == {"from": "2026-10-02", "to": "2026-10-31"}
    t = o["trends"]["commits"]
    assert t["total"] == 5 and sum(t["values"]) == 3
    assert t["change_pct"] == 50.0  # 3 in the window against 2 in the 30 days before it


def test_day_is_as_written_never_rezoned():
    o = build_overview([_project("a", commits=["2026-11-01T23:30:00-05:00"])])
    assert o["commits_by_day"]["days"] == ["2026-11-01"]


def test_pie_needs_two_nonzero_slices():
    one = build_overview([_project("a", issues=[("2026-11-01", "Done")])])
    assert one["issues_by_status"]["slices"] is None
    two = build_overview([_project("a", issues=[("2026-11-01", "Done"), ("2026-11-02", "To Do")])])
    assert len(two["issues_by_status"]["slices"]) == 2


def test_fill_days_fills_short_spans_only():
    assert fill_days(["2026-01-01", "2026-01-03"]) == ["2026-01-01", "2026-01-02", "2026-01-03"]
    assert fill_days(["2025-01-01", "2026-01-01"]) == ["2025-01-01", "2026-01-01"]
