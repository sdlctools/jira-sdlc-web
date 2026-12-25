"""JSW-26: a wiped or gone instance is kept, read-only: every action refused, nothing about it read again, one live
row per path beside it, and the rows deleted before JSW-26 brought back from the event log."""

import importlib
import os
from datetime import timedelta

import pytest
from django.apps import apps
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core import asks, instance_ops, instances, landing
from core.instance_ops import UI_ACTIONS as ACTIONS, OpRefused, queue_op, read_log, refusal, wipe_refusal
from core.issue_work import active_issues, issue_work
from core.landing import LandingRefused, merge_check, queue_landing
from core.models import Event, Instance, InstanceOp, JiraIssue, Landing, Project, Run, RunAsk
from core.resources import workspace_payload
from core.serializers import InstanceSerializer
from core.setup_runs import RunRefused, instance_runs, queue_executor, queue_revision

backfill_migration = importlib.import_module("core.migrations.0025_backfill_wiped_instances")

WIPED = "this instance was wiped: it is kept read-only"
GONE = "its worktree is gone (removed outside the app): this instance is kept read-only"


@pytest.fixture
def project(tmp_path):
    return Project.objects.create(slug="app", name="App", repo_path=str(tmp_path), jira_key="APP")


@pytest.fixture
def staff():
    User.objects.create_user("s", password="pw-long-enough-1", is_staff=True)
    api = APIClient(enforce_csrf_checks=True)
    api.get("/api/v1/auth/session/")
    r = api.post("/api/v1/auth/login/", {"username": "s", "password": "pw-long-enough-1"}, format="json",
                 HTTP_X_CSRFTOKEN=api.cookies[django_settings.CSRF_COOKIE_NAME].value)
    assert r.status_code == 200
    api.credentials(HTTP_X_CSRFTOKEN=api.cookies[django_settings.CSRF_COOKIE_NAME].value)
    return api


def _instance(project, key, path, state="stopped", **over):
    return Instance.objects.create(project=project, worktree_path=str(path), branch=f"feature/{key}-x", issue_key=key,
                                   n=over.pop("n", 7), state=state, checked_at=timezone.now(), **over)


def _kept(project, key, path, state="wiped", **over):
    return _instance(project, key, path, state=state, retired_at=timezone.now(), retired_by="s" if state == "wiped" else "",
                     **over)


@pytest.fixture
def no_reads(monkeypatch):
    """Nothing may read a kept row's worktree: a script, git, or the stack's files."""
    def refuse(*args, **kwargs):
        raise AssertionError(f"read for a kept row: {args}")

    monkeypatch.setattr(instances, "_run", refuse)
    monkeypatch.setattr(landing, "_run", refuse)
    monkeypatch.setattr(landing, "safe_git", refuse)
    monkeypatch.setattr(landing, "latest_tips", refuse)
    monkeypatch.setattr(instance_ops, "has_stack", refuse)
    monkeypatch.setattr(instance_ops, "checkout_for", refuse)


# --- refusals ------------------------------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("state, reason", [("wiped", WIPED), ("gone", GONE)])
def test_every_action_on_a_kept_instance_is_refused_with_its_reason(project, tmp_path, state, reason, no_reads):
    wt = tmp_path / "worktree-APP-1"
    wt.mkdir()  # even with a directory at its path: the row is what is refused
    row = _kept(project, "APP-1", wt, state)
    for action in ACTIONS:
        assert refusal(row, action) == reason
        with pytest.raises(OpRefused, match="kept read-only"):
            queue_op(row, action, by="s")
    assert wipe_refusal(row) == reason
    for kind in ("executor", "reviewer"):
        with pytest.raises(RunRefused, match="kept read-only"):
            queue_executor(row, by="s", kind=kind)
    done = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=str(wt), instance=row,
                              status="done", session_id="sess")
    with pytest.raises(RunRefused, match="kept read-only"):
        queue_revision(done, by="s", note="again")
    assert landing.refusal(row) == reason
    with pytest.raises(LandingRefused, match="kept read-only"):
        queue_landing(row, by="s")
    assert merge_check(row)["refusal"] == reason  # and no repos.sh next in its path
    running = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=str(wt),
                                 instance=row, status="running")
    ask = RunAsk.objects.create(setup_run=running, kind="question", status="pending",
                                questions=[{"id": "q1", "question": "Which?", "options": [{"label": "A"}], "multi": False}])
    with pytest.raises(asks.AskRefused, match="kept read-only"):
        asks.answer_question(ask, by="s", reply="A")
    assert not InstanceOp.objects.exists() and Run.objects.count() == 2 and not Landing.objects.exists()


@pytest.mark.django_db
def test_the_api_refuses_a_kept_instances_actions_not_only_the_ui(project, tmp_path, staff):
    row = _kept(project, "APP-1", tmp_path / "worktree-APP-1")
    base = f"/api/v1/projects/app/instances/{row.pk}"
    for action in ACTIONS:
        r = staff.post(f"{base}/ops/", {"action": action}, format="json")
        assert (r.status_code, r.json()["error"]) == (409, WIPED)
    for kind in ("executor", "reviewer"):
        r = staff.post(f"{base}/runs/", {"kind": kind}, format="json")
        assert (r.status_code, r.json()["error"]) == (400, WIPED)
    r = staff.post(f"{base}/landings/", {}, format="json")
    assert (r.status_code, r.json()["error"]) == (409, WIPED)
    shown = staff.get(f"{base}/").json()  # its record, read when the row is opened
    assert shown["refusals"] == {action: WIPED for action in ACTIONS} and shown["landing_refusal"] == WIPED


# --- the record ----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_kept_instance_shows_its_record_and_reads_nothing(project, tmp_path, no_reads, monkeypatch):
    home = tmp_path / "home" / ".local" / "state" / "app" / "i7"
    row = _kept(project, "APP-1", tmp_path / "worktree-APP-1", home=str(home))
    wipe_log = tmp_path / "data" / "app-APP-1-wipe-20261127-100000Z.log"
    wipe_log.parent.mkdir()
    wipe_log.write_text("$ repos.sh remove-check\nsafe=yes\nwiped\n")
    start = InstanceOp.objects.create(instance=row, action="start", status="done", log_path=f"{home}/logs/jsw-start.log")
    wipe = InstanceOp.objects.create(instance=row, action="wipe", status="done", log_path=str(wipe_log),
                                     left=["the branch feature/APP-1-x: not the issue's own, kept"])
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=row.worktree_path,
                             instance=row)
    data = InstanceSerializer(row).data
    assert (data["state"], data["retired_by"], data["behind"]) == ("wiped", "s", [])
    assert [op["id"] for op in data["ops"]] == [wipe.pk, start.pk]
    assert data["ops"][0]["left"] == ["the branch feature/APP-1-x: not the issue's own, kept"]
    assert data["last_run"]["id"] == run.pk
    assert "wiped" in read_log(wipe)["text"]
    assert read_log(start) == {"text": "", "truncated": False, "error": "its log was removed with the instance home",
                               "removed": True}
    # The instance sync reads no kept row (no ./stack status: ``_run`` refuses), and leaves it as it is.
    monkeypatch.setattr("core.resources.sync_project_resources", lambda p: {"fails": 0})
    before = Event.objects.count()
    assert instances.sync_project_instances(project)["instances"] == 0
    after = Instance.objects.get(pk=row.pk)
    assert (after.state, after.retired_at, after.checked_at) == ("wiped", row.retired_at, row.checked_at)
    assert Event.objects.count() == before


def _list_queries(api) -> tuple[int, dict]:
    with CaptureQueriesContext(connection) as queries:
        r = api.get("/api/v1/projects/app/instances/")
    assert r.status_code == 200
    return len(queries), r.json()


@pytest.mark.django_db
def test_the_instances_list_sends_kept_rows_light_and_its_cost_does_not_grow_with_them(project, tmp_path):
    api = APIClient()
    _instance(project, "APP-0", tmp_path / "worktree-APP-0")
    first = _kept(project, "APP-1", tmp_path / "worktree-APP-1")
    InstanceOp.objects.create(instance=first, action="start", status="done")
    InstanceOp.objects.create(instance=first, action="wipe", status="done", left=["the home /h: in use"],
                              finished=timezone.now())
    Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=first.worktree_path,
                       instance=first)
    JiraIssue.objects.create(project=project, key="APP-1", status="Done")
    one, data = _list_queries(api)
    assert [i["issue_key"] for i in data["instances"]] == ["APP-0"]
    assert data["kept"] == [{
        "id": first.pk, "kind": "issue", "worktree_path": first.worktree_path, "branch": "feature/APP-1-x",
        "issue_key": "APP-1", "n": 7, "state": "wiped", "home": "", "created": data["kept"][0]["created"],
        "retired_at": data["kept"][0]["retired_at"], "retired_by": "s", "left": ["the home /h: in use"]}]
    for i in range(2, 12):  # ten more, each with ops, a run and a landing: the list asks no more for them
        row = _kept(project, f"APP-{i}", tmp_path / f"worktree-APP-{i}", "gone" if i % 2 else "wiped")
        InstanceOp.objects.create(instance=row, action="stop", status="done")
        InstanceOp.objects.create(instance=row, action="wipe", status="done", finished=timezone.now())
        Run.objects.create(project=project, kind="reviewer", issue_key=row.issue_key, checkout_path=row.worktree_path,
                           instance=row)
        Landing.objects.create(project=project, instance=row, issue_key=row.issue_key, worktree_path=row.worktree_path,
                               branch=row.branch, status="done")
    eleven, data = _list_queries(api)
    assert len(data["kept"]) == 11 and eleven == one
    assert next(k for k in data["kept"] if k["issue_key"] == "APP-3")["left"] == []


@pytest.mark.django_db
def test_a_kept_rows_record_is_read_for_that_instance_when_it_is_opened(project, tmp_path, no_reads):
    row = _kept(project, "APP-1", tmp_path / "worktree-APP-1")
    wipe = InstanceOp.objects.create(instance=row, action="wipe", status="done", left=[])
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=row.worktree_path,
                             instance=row)
    landed = Landing.objects.create(project=project, instance=row, issue_key="APP-1", worktree_path=row.worktree_path,
                                    branch=row.branch, status="done")
    data = APIClient().get(f"/api/v1/projects/app/instances/{row.pk}/").json()
    assert [op["id"] for op in data["ops"]] == [wipe.pk]
    assert (data["last_run"]["id"], data["last_landing"]["id"], data["state"]) == (run.pk, landed.pk, "wiped")
    assert APIClient().get("/api/v1/projects/app/instances/999/").status_code == 404


# --- an op ending on a row the sync retired meanwhile ----------------------------------------------


@pytest.fixture
def quiet(monkeypatch):
    """The instance sync with nothing seen and no resource check; no git sync asked for after a wipe."""
    monkeypatch.setattr(instances, "read_project_instances", lambda p: [])
    monkeypatch.setattr("core.resources.sync_project_resources", lambda p: {"fails": 0})
    monkeypatch.setattr(instance_ops, "request_refresh", lambda *a, **k: False)


def _op_during(monkeypatch, row, action, during, fields=None, error=""):
    """``run_op`` of a queued ``action`` on ``row`` whose commands run ``during`` (the race), then end."""
    op = InstanceOp.objects.create(instance=row, action=action, status="queued", requested_by="s")

    def execute(_op):
        during()
        if error:
            raise instance_ops.OpError(error)
        return fields or {}

    monkeypatch.setattr(instance_ops, "execute", execute)
    monkeypatch.setattr(instance_ops, "read_instance", lambda *a: instances.Seen(
        worktree_path=row.worktree_path, branch=row.branch, issue_key=row.issue_key, n=row.n, state="error"))
    return op, instance_ops.run_op(op.pk)


def _gone_now(row):
    Instance.objects.filter(pk=row.pk).update(state="gone", retired_at=timezone.now(), urls={}, conflicts=[])


def _types(row):
    return list(Event.objects.filter(subject_type="Instance", subject_id=row.pk).values_list("type", flat=True))


@pytest.mark.django_db
def test_the_sync_leaves_a_row_alone_while_its_wipe_is_queued_or_running(project, tmp_path, quiet):
    rows = {}
    for status in ("queued", "running", "done", "failed"):
        rows[status] = _instance(project, f"APP-{len(rows) + 1}", tmp_path / f"worktree-{status}")  # no directory: gone
        InstanceOp.objects.create(instance=rows[status], action="wipe", status=status)
    instances.sync_project_instances(project)
    states = {status: Instance.objects.get(pk=row.pk).state for status, row in rows.items()}
    assert states == {"queued": "stopped", "running": "stopped", "done": "gone", "failed": "gone"}
    assert [_types(rows[s]) for s in ("queued", "running")] == [[], []]


@pytest.mark.django_db
def test_a_wipe_ending_on_a_row_the_sync_found_gone_makes_it_wiped_and_says_gone_once(project, tmp_path, quiet,
                                                                                      monkeypatch):
    row = _instance(project, "APP-1", tmp_path / "worktree-APP-1")  # no directory: the wipe removed it
    op, summary = _op_during(monkeypatch, row, "wipe", lambda: _gone_now(row), fields={"left": []})
    after = Instance.objects.get(pk=row.pk)
    assert (summary["status"], after.state, after.retired_by) == ("done", "wiped", "s")
    assert after.retired_at == InstanceOp.objects.get(pk=op.pk).finished
    assert _types(row) == ["instance.state"]  # gone → wiped; the sync's instance.gone (emitted there) is the one
    assert Event.objects.filter(subject_type="Instance", subject_id=row.pk).get().payload["to"] == "wiped"


@pytest.mark.django_db
def test_a_wipe_racing_the_sync_itself_says_gone_once_with_its_wiper(project, tmp_path, quiet, monkeypatch):
    row = _instance(project, "APP-1", tmp_path / "worktree-APP-1")
    _op_during(monkeypatch, row, "wipe", lambda: instances.sync_project_instances(project), fields={"left": []})
    after = Instance.objects.get(pk=row.pk)
    assert (after.state, after.retired_by) == ("wiped", "s")
    gone = Event.objects.filter(type="instance.gone", subject_id=row.pk)
    assert [e.payload.get("wiped_by") for e in gone] == ["s"]


@pytest.mark.django_db
def test_a_wipe_finishing_while_the_sync_reads_the_worktrees_leaves_one_kept_row(project, tmp_path, monkeypatch):
    """JSW-27 (the race JSW-26's review found): the sync reads the worktrees, the wipe finishes, then the sync
    writes. What it read of the path was the worktree before the wipe, so it makes no second row for it, which the
    next sync would have found gone (a second ``instance.gone``)."""
    path = tmp_path / "worktree-APP-1"  # no directory: the wipe removed it
    row = _instance(project, "APP-1", path)
    monkeypatch.setattr("core.resources.sync_project_resources", lambda p: {"fails": 0})
    monkeypatch.setattr(instance_ops, "request_refresh", lambda *a, **k: False)
    op = InstanceOp.objects.create(instance=row, action="wipe", status="queued", requested_by="s")
    monkeypatch.setattr(instance_ops, "execute", lambda _op: {"left": []})

    def read_then_the_wipe_finishes(p):
        seen = [instances.Seen(worktree_path=str(path), branch=row.branch, issue_key="APP-1", n=7, state="stopped")]
        assert instance_ops.run_op(op.pk)["status"] == "done"  # 1. read  2. the wipe finishes  3. (below) the write
        return seen

    monkeypatch.setattr(instances, "read_project_instances", read_then_the_wipe_finishes)
    instances.sync_project_instances(project)
    monkeypatch.setattr(instances, "read_project_instances", lambda p: [])  # the next sync: the worktree is gone
    instances.sync_project_instances(project)
    rows = list(Instance.objects.filter(project=project, worktree_path=str(path)))
    assert [(r.pk, r.state, r.retired_by) for r in rows] == [(row.pk, "wiped", "s")]
    assert Event.objects.filter(type="instance.gone").count() == 1
    # A new worktree at the path afterwards still gets its own row.
    monkeypatch.setattr(instances, "read_project_instances", lambda p: [
        instances.Seen(worktree_path=str(path), branch="feature/APP-1-y", issue_key="APP-1", n=7, state="absent")])
    instances.sync_project_instances(project)
    assert sorted(Instance.objects.filter(worktree_path=str(path)).values_list("state", flat=True)) == ["absent", "wiped"]


@pytest.mark.django_db
@pytest.mark.parametrize("action, error", [("start", ""), ("stop", ""), ("teardown", ""), ("start", "boom"),
                                           ("wipe", "repos.sh remove-check: not safe")])
def test_an_op_ending_on_a_row_the_sync_found_gone_leaves_it_kept(project, tmp_path, quiet, monkeypatch, action,
                                                                   error):
    path = tmp_path / "worktree-APP-1"
    path.mkdir()  # still there for a failed wipe: only the sync's word makes it gone
    row = _instance(project, "APP-1", path, state="running", urls={"web": "http://x"})
    op, summary = _op_during(monkeypatch, row, action, lambda: _gone_now(row),
                             fields={"urls": {"web": "http://y"}} if action == "start" else {}, error=error)
    after = Instance.objects.get(pk=row.pk)
    assert (after.state, after.urls, after.retired_by) == ("gone", {}, "")
    assert after.retired_at is not None and after.retired
    assert InstanceOp.objects.get(pk=op.pk).status == ("failed" if error else "done")
    assert summary["status"] == ("failed" if error else "done") and _types(row) == []
    assert refusal(after, "start") == GONE


@pytest.mark.django_db
def test_an_op_ending_on_a_gone_row_with_a_new_worktree_at_its_path_finishes(project, tmp_path, quiet, monkeypatch):
    path = tmp_path / "worktree-APP-1"
    path.mkdir()
    row = _instance(project, "APP-1", path)

    def replanned():
        _gone_now(row)
        _instance(project, "APP-1", path, state="absent")  # the new worktree's row, the path's one live row

    op, summary = _op_during(monkeypatch, row, "stop", replanned)
    assert summary["status"] == "done" and InstanceOp.objects.get(pk=op.pk).status == "done"
    assert sorted(Instance.objects.filter(worktree_path=str(path)).values_list("state", flat=True)) == ["absent", "gone"]


@pytest.mark.django_db
def test_kept_rows_claim_no_n_and_are_not_in_flight(project, tmp_path):
    live = _instance(project, "APP-2", tmp_path / "worktree-APP-2", n=7)
    _kept(project, "APP-1", tmp_path / "worktree-APP-1", n=7)
    _kept(project, "APP-3", tmp_path / "worktree-APP-3", "gone", n=9)
    JiraIssue.objects.create(project=project, key="APP-1", status="In Review")
    JiraIssue.objects.create(project=project, key="APP-2", status="In Review")
    # The Resources page lists the live N only.
    listed = next(p for p in workspace_payload()["projects"] if p["slug"] == "app")["instances"]
    assert [(i["issue_key"], i["n"]) for i in listed] == [("APP-2", 7)]
    # The Active page: a wiped issue isn't in flight by its kept row.
    assert [r["key"] for r in active_issues()["rows"]] == ["APP-2"]
    # The conflicts are the live rows' only: a kept row on the same N isn't a shares_n.
    seen = [instances.Seen(worktree_path=live.worktree_path, issue_key="APP-2", n=7)]
    instances.add_conflicts(seen)
    assert seen[0].conflicts == []


# --- one live row per path -----------------------------------------------------------------------


@pytest.mark.django_db
def test_one_live_row_per_path_beside_any_number_of_kept_ones(project, tmp_path):
    path = tmp_path / "worktree-APP-1"
    _kept(project, "APP-1", path)
    _kept(project, "APP-1", path, "gone")
    _instance(project, "APP-1", path)
    with pytest.raises(IntegrityError), transaction.atomic():
        _instance(project, "APP-1", path)


@pytest.mark.django_db
def test_a_wiped_issue_planned_again_gets_a_second_row_shown_first(project, tmp_path):
    path = tmp_path / "worktree-APP-1"
    old = _kept(project, "APP-1", path)
    old_run = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=str(path), instance=old)
    old_landing = Landing.objects.create(project=project, instance=old, issue_key="APP-1", worktree_path=str(path),
                                         branch="feature/APP-1-x", status="done")
    new = _instance(project, "APP-1", path, state="absent")
    Instance.objects.filter(pk=old.pk).update(created=timezone.now() + timedelta(minutes=1))  # even newer: live first
    new_run = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=str(path), instance=new)
    # Each row's runs and landings are its own, though they share the path.
    assert instance_runs(old)["latest"]["id"] == old_run.pk and instance_runs(new)["latest"]["id"] == new_run.pk
    assert list(old.own_landings()) == [old_landing] and list(new.own_landings()) == []
    work = issue_work("APP-1")
    assert work["shown"] == new.pk and [i["id"] for i in work["instances"]] == [new.pk, old.pk]
    assert work["instances"][1]["state"] == "wiped"


@pytest.mark.django_db
def test_the_sync_makes_a_new_row_for_a_new_worktree_at_a_kept_rows_path(project, tmp_path, monkeypatch):
    path = tmp_path / "worktree-APP-1"
    old = _kept(project, "APP-1", path)
    seen = instances.Seen(worktree_path=str(path), branch="feature/APP-1-y", issue_key="APP-1", n=7, state="absent")
    monkeypatch.setattr(instances, "read_project_instances", lambda p: [seen])
    monkeypatch.setattr("core.resources.sync_project_resources", lambda p: {"fails": 0})
    instances.sync_project_instances(project)
    rows = list(Instance.objects.filter(project=project, worktree_path=str(path)).order_by("pk"))
    assert [(r.pk == old.pk, r.state, r.branch) for r in rows] == [(True, "wiped", "feature/APP-1-x"),
                                                                     (False, "absent", "feature/APP-1-y")]


# --- the backfill --------------------------------------------------------------------------------


def _event(project, type_, subject_type, subject_id, payload, at):
    e = Event.objects.create(type=type_, project=project, subject_type=subject_type, subject_id=subject_id, payload=payload)
    Event.objects.filter(pk=e.pk).update(created=at)
    return e


@pytest.mark.django_db
def test_the_backfill_brings_back_the_deleted_rows_from_the_event_log(project, tmp_path, settings):
    settings.JSW_DATA_ROOT = tmp_path / "data"
    logs = tmp_path / "data" / "instance-ops"
    logs.mkdir(parents=True)
    (logs / "app-APP-1-wipe-20261126-100000Z.log").write_text("wiped\n")
    (logs / "app-APP-1-wipe-20261120-100000Z.log").write_text("an older wipe's\n")  # too far from this op's start
    t0 = timezone.datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.UTC)
    wt1, wt2, wt3 = (str(tmp_path / f"worktree-APP-{i}") for i in (1, 2, 3))
    live = _instance(project, "APP-9", tmp_path / "worktree-APP-9")
    # APP-1: wiped by the app, its log on disk; APP-2: wiped, its log gone; APP-3: gone outside the app.
    _event(project, "instance.state", "Instance", 501, {"key": "APP-1", "n": 11, "from": None, "to": "absent"},
           t0 - timedelta(days=1))
    for key, op_id, at in (("APP-1", 41, t0), ("APP-2", 42, t0 + timedelta(hours=1))):
        _event(project, "instance_op.queued", "InstanceOp", op_id, {"action": "wipe", "key": key, "n": 1, "by": "admin"},
               at - timedelta(seconds=10))
        _event(project, "instance_op.started", "InstanceOp", op_id, {"action": "wipe"}, at - timedelta(seconds=2))
        _event(project, "instance_op.finished", "InstanceOp", op_id,
               {"action": "wipe", "status": "done", "error": "", "left": ["the home /h: could not be removed"]
                if key == "APP-2" else []}, at)
    _event(project, "instance.gone", "Instance", 501, {"key": "APP-1", "n": 11, "path": wt1, "wiped_by": "admin"},
           t0 + timedelta(seconds=1))
    _event(project, "instance.gone", "Instance", 502, {"key": "APP-2", "n": 12, "path": wt2, "wiped_by": "admin"},
           t0 + timedelta(hours=1, seconds=1))
    _event(project, "instance.gone", "Instance", 503, {"key": "APP-3", "n": 13, "path": wt3}, t0 + timedelta(hours=2))
    # Their runs and landings lost their instance; one run already linked (to a live row) is left alone.
    lost = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=wt1)
    linked = Run.objects.create(project=project, kind="reviewer", issue_key="APP-1", checkout_path=wt1, instance=live)
    Run.objects.filter(pk__in=[lost.pk, linked.pk]).update(created=t0 - timedelta(hours=3))
    landed = Landing.objects.create(project=project, issue_key="APP-1", worktree_path=wt1, branch="feature/APP-1-a",
                                    status="done")
    Landing.objects.filter(pk=landed.pk).update(created=t0 - timedelta(hours=1))
    after = Run.objects.create(project=project, kind="executor", issue_key="APP-1", checkout_path=wt1)  # since: not its

    backfill_migration.backfill(apps, None)
    backfill_migration.backfill(apps, None)  # idempotent

    one, two, three = (Instance.objects.get(project=project, worktree_path=p) for p in (wt1, wt2, wt3))
    assert (one.pk, one.state, one.retired_by, one.n, one.branch) == (501, "wiped", "admin", 11, "feature/APP-1-a")
    assert one.retired_at == t0 + timedelta(seconds=1) and one.created == t0 - timedelta(days=1)
    assert (two.state, two.branch, three.state, three.retired_by) == ("wiped", "", "gone", "")
    op1, op2 = one.ops.get(), two.ops.get()
    assert (op1.pk, op1.action, op1.status, op1.requested_by) == (41, "wipe", "done", "admin")
    assert op1.created == t0 - timedelta(seconds=10) and op1.finished == t0
    assert op1.log_path == str(logs / "app-APP-1-wipe-20261126-100000Z.log") and read_log(op1)["text"] == "wiped\n"
    assert (op2.log_path, op2.left) == ("", ["the home /h: could not be removed"])
    assert not three.ops.exists()
    lost.refresh_from_db(), linked.refresh_from_db(), landed.refresh_from_db(), after.refresh_from_db()
    assert (lost.instance_id, linked.instance_id, landed.instance_id, after.instance_id) == (one.pk, live.pk, one.pk, None)
    assert Instance.objects.count() == 4 and InstanceOp.objects.count() == 2

    backfill_migration.drop(apps, None)
    assert list(Instance.objects.values_list("pk", flat=True)) == [live.pk] and not InstanceOp.objects.exists()
    lost.refresh_from_db()
    assert lost.instance_id is None and Run.objects.filter(pk=linked.pk, instance=live).exists()


@pytest.mark.django_db
def test_the_backfill_takes_a_new_id_when_the_old_one_is_taken(project, tmp_path):
    taken = _instance(project, "APP-5", tmp_path / "worktree-APP-5")
    _event(project, "instance.gone", "Instance", taken.pk, {"key": "APP-4", "n": 4, "path": str(tmp_path / "wt-4")},
           timezone.now())
    backfill_migration.backfill(apps, None)
    back = Instance.objects.get(worktree_path=str(tmp_path / "wt-4"))
    assert back.pk != taken.pk and back.state == "gone" and os.path.basename(back.worktree_path) == "wt-4"
