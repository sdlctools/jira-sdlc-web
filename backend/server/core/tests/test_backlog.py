"""JSW-35: the backlog, where findings are triaged into assigner requests (``core.backlog``)."""

import json
from datetime import timedelta
from io import StringIO

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from core import backlog, liveness, setup_runs
from core.backlog import BacklogRefused
from core.models import BacklogItem, BacklogRequest, Event, JiraIssue, Run, RunAsk
from core.tests.test_executor_runs import synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

ITEMS = "/api/v1/projects/app/backlog/items/"
REQUESTS = "/api/v1/projects/app/backlog/requests/"


def cmd(*args) -> dict:
    out = StringIO()
    call_command("backlog", *args, stdout=out)
    return json.loads(out.getvalue())


def cmd_refused(*args, capsys=None) -> str:
    err = StringIO()
    with pytest.raises(SystemExit) as exited:
        call_command("backlog", *args, stdout=StringIO(), stderr=err)
    assert exited.value.code == 1
    return err.getvalue().strip()


@pytest.fixture
def member():
    """A signed-in user who isn't staff."""
    user = User.objects.create_user("m", password="pw-long-enough-1")
    api = APIClient()
    api.force_login(user)
    return api


def types(subject) -> list[str]:
    return list(Event.objects.filter(subject_type=subject.__class__.__name__, subject_id=subject.pk)
                .order_by("id").values_list("type", flat=True))


def triaged(project, n=3) -> list[BacklogItem]:  # noqa: F811
    items = []
    for i in range(n):
        item = backlog.add(project, {"title": f"Finding {i}", "what": f"what {i}", "why": f"why {i}",
                                     "refs": [f"APP-{i}"]}, by="s")
        items.append(backlog.triage(item, by="s"))
    return items


# --- items --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_items_added_from_the_page_the_command_and_the_api_list_with_their_source_and_by(project, member, staff):  # noqa: F811
    r = member.post(ITEMS, {"title": "The filter forgets its state", "what": "On reload.", "urgency": "now",
                            "impact": "high", "refs": ["APP-3", "backlog/ui-fixes-01.md"]}, format="json")
    assert r.status_code == 201, r.json()
    assert (r.json()["source"], r.json()["by"], r.json()["added_by_user"], r.json()["status"]) == ("human", "m", "m", "new")
    made = cmd("add", "--project", "app", "--title", "P7: lost runs block the queue", "--by", "session 12",
               "--ref", "backlog/agent-run-log-parallel-01.md", "--impact", "low")
    assert (made["source"], made["by"], made["added_by_user"], made["impact"]) == ("session", "session 12", "", "low")
    r = staff.post(ITEMS, {"title": "From review", "source": "review"}, format="json")
    assert r.status_code == 201
    listed = APIClient().get(ITEMS).json()
    assert [(i["title"], i["source"], i["by"]) for i in listed["items"]] == [
        ("From review", "review", "s"), ("P7: lost runs block the queue", "session", "session 12"),
        ("The filter forgets its state", "human", "m")]
    assert listed["counts"] == {"new": 3, "triaged": 0, "in_request": 0, "planned": 0, "merged": 0, "rejected": 0}
    assert [i["title"] for i in APIClient().get(ITEMS, {"source": "session,review"}).json()["items"]] == [
        "From review", "P7: lost runs block the queue"]
    assert [i["title"] for i in APIClient().get(ITEMS, {"q": "RELOAD"}).json()["items"]] == ["The filter forgets its state"]
    assert APIClient().get(ITEMS, {"urgency": "yesterday"}).status_code == 400
    assert types(BacklogItem.objects.get(title="From review")) == ["backlog_item.added"]
    # JSW-100: who added each, as the app knows it: never from the body; the command line's by is what it was told.
    kinds = {i["title"]: i["added_by"] for i in listed["items"]}
    assert kinds == {t: {"kind": k, "session": None, "run": None} for t, k in (
        ("From review", "staff"), ("P7: lost runs block the queue", "command"), ("The filter forgets its state", "user"))}


@pytest.mark.django_db
def test_adding_needs_a_session_and_a_title(project, member):  # noqa: F811
    assert APIClient().post(ITEMS, {"title": "x"}, format="json").status_code == 403
    assert member.post(ITEMS, {"what": "no title"}, format="json").json() == {"error": "say the title"}
    assert member.post(ITEMS, {"title": "x", "urgency": "whenever"}, format="json").status_code == 400
    assert member.post(ITEMS, {"title": "x", "run": 999}, format="json").json() == {"error": "no run 999 for this project"}
    assert cmd_refused("add", "--project", "nope", "--title", "x", "--by", "s") == "no project nope"


@pytest.mark.django_db
def test_triage_merge_reject_and_reopen_from_the_page_show_in_the_history(project, staff):  # noqa: F811
    a, b, c = (staff.post(ITEMS, {"title": t}, format="json").json()["id"] for t in ("A", "B", "C"))
    assert staff.post(f"{ITEMS}{a}/triage/").json()["status"] == "triaged"
    assert staff.post(f"{ITEMS}{a}/triage/").status_code == 409  # once
    merged = staff.post(f"{ITEMS}{b}/merge/", {"into": a}, format="json").json()
    assert (merged["status"], merged["merged_into"], merged["merged_into_item"]["title"]) == ("merged", a, "A")
    assert [m["id"] for m in staff.get(f"{ITEMS}{a}/").json()["merged_items"]] == [b]
    # Not into itself, not into a merged or rejected item, not from a merged one.
    assert staff.post(f"{ITEMS}{c}/merge/", {"into": c}, format="json").status_code == 400
    assert "merge into an item that is not" in staff.post(f"{ITEMS}{c}/merge/", {"into": b}, format="json").json()["error"]
    assert staff.post(f"{ITEMS}{c}/reject/", {}, format="json").json() == {"error": "say the reason"}
    rejected = staff.post(f"{ITEMS}{c}/reject/", {"reason": "not ours"}, format="json").json()
    assert (rejected["status"], rejected["reject_reason"]) == ("rejected", "not ours")
    reopened = staff.post(f"{ITEMS}{c}/reopen/").json()
    assert (reopened["status"], reopened["reject_reason"]) == ("new", "")
    assert staff.post(f"{ITEMS}{c}/reopen/").status_code == 409
    again = staff.post(f"{ITEMS}{b}/reopen/").json()
    assert (again["status"], again["merged_into"]) == ("new", None)
    history = staff.get(f"{ITEMS}{c}/").json()["history"]
    assert [(h["type"], h["payload"]["by"]) for h in history] == [
        ("backlog_item.added", "s"), ("backlog_item.rejected", "s"), ("backlog_item.reopened", "s")]
    assert history[1]["payload"]["reason"] == "not ours"
    assert types(BacklogItem.objects.get(pk=b)) == ["backlog_item.added", "backlog_item.merged", "backlog_item.reopened"]


@pytest.mark.django_db
def test_triage_merge_reject_and_reopen_from_the_command(project):  # noqa: F811
    a = cmd("add", "--project", "app", "--title", "A", "--by", "lead")["id"]
    b = cmd("add", "--project", "app", "--title", "B", "--by", "lead")["id"]
    assert cmd("triage", str(a), "--by", "lead")["status"] == "triaged"
    assert cmd("merge", str(b), "--into", str(a), "--by", "lead")["merged_into"] == a
    assert [m["id"] for m in cmd("show", str(a))["merged_items"]] == [b]
    assert cmd("reopen", str(b), "--by", "lead")["status"] == "new"
    rejected = cmd("reject", str(b), "--reason", "a duplicate after all", "--by", "lead")
    assert (rejected["status"], rejected["reject_reason"]) == ("rejected", "a duplicate after all")
    assert [h["type"] for h in rejected["history"]] == [
        "backlog_item.added", "backlog_item.merged", "backlog_item.reopened", "backlog_item.rejected"]
    assert cmd_refused("triage", str(b), "--by", "lead") == f"item {b} is rejected: only a new item is triaged"
    assert cmd_refused("show", "999") == "no item 999"


@pytest.mark.django_db
def test_a_member_adds_and_edits_their_own_new_item_and_is_refused_the_rest(project, member, staff):  # noqa: F811
    mine = member.post(ITEMS, {"title": "Mine"}, format="json").json()["id"]
    theirs = staff.post(ITEMS, {"title": "Theirs"}, format="json").json()["id"]
    assert member.patch(f"{ITEMS}{mine}/", {"title": "Mine, clearer", "urgency": "now"}, format="json").json()["title"] \
        == "Mine, clearer"
    assert member.patch(f"{ITEMS}{theirs}/", {"title": "x"}, format="json").json() == {
        "error": "only staff edit an item someone else added"}
    assert APIClient().patch(f"{ITEMS}{mine}/", {"title": "x"}, format="json").status_code == 403
    for path, body in ((f"{ITEMS}{mine}/triage/", {}), (f"{ITEMS}{mine}/merge/", {"into": theirs}),
                       (f"{ITEMS}{mine}/reject/", {"reason": "x"}), (f"{ITEMS}{mine}/reopen/", {})):
        r = member.post(path, body, format="json")
        assert r.status_code == 403 and r.json()["error"].startswith("only staff"), path
    r = member.post(REQUESTS, {"items": [mine], "title": "x"}, format="json")
    assert (r.status_code, r.json()["error"]) == (403, "only staff make a request")
    staff.post(f"{ITEMS}{mine}/triage/")
    assert member.patch(f"{ITEMS}{mine}/", {"title": "x"}, format="json").json() == {
        "error": "only staff edit an item once it is triaged"}
    req = staff.post(REQUESTS, {"items": [mine], "title": "R"}, format="json").json()
    r = member.post(f"{REQUESTS}{req['id']}/plan/", {}, format="json")
    assert (r.status_code, r.json()["error"]) == (403, "only staff plan a request")
    edited = BacklogItem.objects.get(pk=mine)
    assert types(edited) == ["backlog_item.added", "backlog_item.edited", "backlog_item.triaged",
                             "backlog_item.in_request"]
    assert Event.objects.filter(type="backlog_item.edited").get().payload == {
        "by": "m", "status": "new", "fields": ["title", "urgency"]}


# --- requests -----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_three_triaged_items_make_a_request_whose_text_is_prefilled_and_editable(project, staff):  # noqa: F811
    a, b, c = triaged(project)
    new = backlog.add(project, {"title": "Not triaged"}, by="s")
    r = staff.post(REQUESTS, {"items": [new.pk], "title": "R"}, format="json")
    assert r.json()["error"] == f"item {new.pk} is new: a request takes triaged items (triage it first)"
    r = staff.post(REQUESTS, {"items": [c.pk, a.pk, b.pk], "title": "The three findings"}, format="json")
    assert r.status_code == 201
    req = r.json()
    assert req["status"] == "draft" and [i["id"] for i in req["items"]] == [c.pk, a.pk, b.pk]
    assert req["text"] == ("## Finding 2\n\nwhat 2\n\nWhy: why 2\n\nRefs: APP-2\n\n"
                           "## Finding 0\n\nwhat 0\n\nWhy: why 0\n\nRefs: APP-0\n\n"
                           "## Finding 1\n\nwhat 1\n\nWhy: why 1\n\nRefs: APP-1")
    assert req["text_max"] == setup_runs.REQUEST_MAX
    assert {i.status for i in BacklogItem.objects.filter(pk__in=[a.pk, b.pk, c.pk])} == {"in_request"}
    # In a request: not rejected, merged or put in another.
    assert staff.post(f"{ITEMS}{a.pk}/reject/", {"reason": "x"}, format="json").json()["error"] == (
        f"item {a.pk} is in request {req['id']}: take it out of the request first")
    url = f"{REQUESTS}{req['id']}/"
    too_long = staff.patch(url, {"text": "x" * (setup_runs.REQUEST_MAX + 1)}, format="json")
    assert too_long.status_code == 400 and f"longer than {setup_runs.REQUEST_MAX} characters" in too_long.json()["error"]
    edited = staff.patch(url, {"text": "Plan these.", "title": "Two findings", "items": [b.pk, c.pk]}, format="json").json()
    assert (edited["text"], edited["title"], [i["id"] for i in edited["items"]]) == ("Plan these.", "Two findings",
                                                                                     [b.pk, c.pk])
    a.refresh_from_db()
    assert (a.status, a.request_id) == ("triaged", None)  # taken out: triaged again
    assert types(a)[-1] == "backlog_item.returned"
    assert [h["type"] for h in staff.get(url).json()["history"]] == ["backlog_request.made", "backlog_request.edited"]


@pytest.mark.django_db
def test_a_discarded_draft_leaves_no_item_in_a_request(project, staff):  # noqa: F811
    items = triaged(project, 2)
    req = backlog.make_request(project, [i.pk for i in items], title="R", by="s")
    r = staff.post(f"{REQUESTS}{req.pk}/discard/")
    assert r.json()["status"] == "discarded"
    assert set(BacklogItem.objects.values_list("status", flat=True)) == {"triaged"}
    assert [i["id"] for i in r.json()["items"]] == [i.pk for i in items]  # it keeps them, read-only
    assert staff.patch(f"{REQUESTS}{req.pk}/", {"title": "x"}, format="json").status_code == 409
    # A new request takes them.
    assert backlog.make_request(project, [items[0].pk], title="R2", by="s").status == "draft"


def plan_one(project, monkeypatch, mode: str):  # noqa: F811
    monkeypatch.setenv("FAKE_CLAUDE", mode)
    items = triaged(project)
    req = backlog.make_request(project, [i.pk for i in items], title="R", by="s")
    req = backlog.plan(req, by="s")
    assert req.status == "planning" and req.run.kind == "assigner" and req.run.note == req.text
    return req, items


@pytest.mark.django_db
def test_a_run_that_creates_issues_plans_the_request_and_its_items(project, fake_claude, monkeypatch, synced, staff):  # noqa: F811
    req, items = plan_one(project, monkeypatch, "assigner")
    assert types(req) == ["backlog_request.made", "backlog_request.planning"]
    setup_runs.run_setup(req.run.pk)
    req.refresh_from_db()
    assert (req.status, req.issue_keys) == ("planned", ["APP-12", "APP-13", "APP-14"])
    for item in BacklogItem.objects.filter(pk__in=[i.pk for i in items]):
        assert (item.status, item.issue_keys, item.request_id) == ("planned", ["APP-12", "APP-13", "APP-14"], req.pk)
        assert types(item)[-1] == "backlog_item.planned"
    assert Event.objects.filter(type="backlog_request.planned").get().payload == {
        "by": "assigner", "run": req.run_id, "keys": ["APP-12", "APP-13", "APP-14"]}
    assert backlog.advance(project) == 0  # once
    assert Event.objects.filter(type="backlog_request.planned").count() == 1
    # Planned: read-only.
    assert staff.patch(f"{REQUESTS}{req.pk}/", {"title": "x"}, format="json").status_code == 409


@pytest.mark.django_db
def test_a_failed_run_puts_the_items_back_to_triaged_with_the_reason(project, fake_claude, monkeypatch, synced):  # noqa: F811
    req, items = plan_one(project, monkeypatch, "fail")
    setup_runs.run_setup(req.run.pk)
    req.refresh_from_db()
    assert req.status == "failed" and req.error.startswith("exit 3") and "boom" in req.error
    assert set(BacklogItem.objects.values_list("status", "request")) == {("triaged", None)}
    assert Event.objects.filter(type="backlog_item.returned").first().payload["why"] == req.error
    # The failed request keeps its items; they go into a new one.
    assert len(backlog.request_payload(req)["items"]) == 3
    assert backlog.make_request(project, [i.pk for i in items], title="Again", by="s").status == "draft"


@pytest.mark.django_db
def test_a_cancelled_run_fails_the_request(project, staff):  # noqa: F811
    items = triaged(project)
    req = backlog.make_request(project, [i.pk for i in items], title="R", by="s")
    planned = staff.post(f"{REQUESTS}{req.pk}/plan/", {}, format="json").json()
    assert planned["status"] == "planning" and planned["run_detail"]["status"] == "queued"
    assert staff.post(f"/api/v1/projects/app/runs/{planned['run']}/cancel/").status_code == 200
    req.refresh_from_db()
    assert (req.status, req.error) == ("failed", "cancelled by s")
    assert set(BacklogItem.objects.values_list("status", flat=True)) == {"triaged"}


@pytest.mark.django_db
def test_a_question_keeps_the_request_planning_until_its_replys_run_ends(project, fake_claude, monkeypatch, synced, staff):  # noqa: F811
    req, _items = plan_one(project, monkeypatch, "assigner_asks")
    setup_runs.run_setup(req.run.pk)
    body = staff.get(f"{REQUESTS}{req.pk}/").json()
    assert (body["status"], body["waiting_for_reply"], body["current_run"]) == ("planning", True, req.run_id)
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    reply = setup_runs.queue_revision(Run.objects.get(pk=req.run_id), by="s", note="The analysis board.")
    body = staff.get(f"{REQUESTS}{req.pk}/").json()
    assert (body["status"], body["waiting_for_reply"], body["current_run"]) == ("planning", False, reply.pk)
    setup_runs.run_setup(reply.pk)
    req.refresh_from_db()
    assert (req.status, req.issue_keys) == ("planned", ["APP-12", "APP-13", "APP-14"])


@pytest.mark.django_db
def test_a_waiting_request_can_be_stopped(project, fake_claude, monkeypatch, synced, staff):  # noqa: F811
    req, _items = plan_one(project, monkeypatch, "assigner_asks")
    with pytest.raises(BacklogRefused, match="still going"):
        backlog.stop(req, by="s")
    setup_runs.run_setup(req.run.pk)
    question = Run.objects.get(pk=req.run_id)
    assert setup_runs.payload(question)["revisable"] is True
    pending = RunAsk.objects.create(setup_run=question, kind="question", status="pending")
    stopped = staff.post(f"{REQUESTS}{req.pk}/stop/").json()
    assert (stopped["status"], stopped["error"]) == ("failed", "stopped by s while the assigner waited for a reply")
    assert set(BacklogItem.objects.values_list("status", flat=True)) == {"triaged"}
    # Its question is closed: no reply from the Setup tab, the Instances tab or anywhere else.
    question.refresh_from_db()
    assert question.reply_closed == f"backlog request {req.pk} stopped waiting for this reply (s)"
    assert (setup_runs.payload(question)["revisable"], setup_runs.payload(question)["reply_closed"]) == (
        False, question.reply_closed)
    assert setup_runs.assigner_runs(project)["latest"]["revisable"] is False
    with pytest.raises(setup_runs.RunRefused, match="stopped waiting for this reply"):
        setup_runs.queue_revision(question, by="s", note="The analysis board.")
    r = staff.post(f"/api/v1/projects/app/runs/{question.pk}/revise/", {"note": "The analysis board."}, format="json")
    assert (r.status_code, r.json()["error"]) == (400, question.reply_closed)
    pending.refresh_from_db()
    assert pending.status == "expired"
    assert Run.objects.filter(revises=question).count() == 0


@pytest.mark.django_db
def test_a_reply_checks_the_closed_question_under_the_projects_lock(project, fake_claude, monkeypatch, synced):  # noqa: F811
    """A Stop that commits between a reply's first check and its queue_run still wins: queue_run reads it again."""
    req, _items = plan_one(project, monkeypatch, "assigner_asks")
    setup_runs.run_setup(req.run.pk)
    question = Run.objects.get(pk=req.run_id)  # read before the Stop: reply_closed still empty
    backlog.stop(req, by="s")
    with pytest.raises(setup_runs.RunRefused, match="stopped waiting for this reply"):
        setup_runs.queue_run(project, "assigner", by="s", note="late reply", revises=question)


@pytest.mark.django_db
def test_a_report_with_no_kept_keys_fails_the_request(project, fake_claude, monkeypatch, synced):  # noqa: F811
    req, _items = plan_one(project, monkeypatch, "assigner")
    # Every key it names was there before the run (it only read them): made_by keeps none.
    old = (timezone.now() - timedelta(days=1)).isoformat(timespec="milliseconds")
    for key in ("APP-12", "APP-13", "APP-14"):
        JiraIssue.objects.create(project=project, key=key, created=old)
    setup_runs.run_setup(req.run.pk)
    req.refresh_from_db()
    assert (req.status, req.error) == ("failed", "the assigner created no issues")


@pytest.mark.django_db
def test_a_run_that_ended_while_the_app_was_down_moves_its_request_once(project):  # noqa: F811
    items = triaged(project)
    req = backlog.plan(backlog.make_request(project, [i.pk for i in items], title="R", by="s"), by="s")
    # The run ended and nothing told the backlog (the app was down): found on the sweep.
    # (after_run filtered its keys; the backlog's own move is what didn't happen)
    Run.objects.filter(pk=req.run_id).update(status="done", finished=timezone.now(), marker="Assignment report",
                                             issue_keys=["APP-40"], keys_kept_at=timezone.now())
    liveness.sweep(project)
    liveness.sweep(project)
    req.refresh_from_db()
    assert (req.status, req.issue_keys) == ("planned", ["APP-40"])
    assert Event.objects.filter(type="backlog_request.planned").count() == 1
    assert Event.objects.filter(type="backlog_item.planned").count() == 3


@pytest.mark.django_db
def test_reads_leave_a_planning_request_whose_run_ended_unseen_and_the_sweep_moves_it(project, staff):  # noqa: F811
    """JSW-68 (review 02, S-8): a GET only reads. The page's lists, a request's detail and the command's reads show it
    planning; the liveness sweep moves it within its minute."""
    items = triaged(project, 1)
    req = backlog.plan(backlog.make_request(project, [i.pk for i in items], title="R", by="s"), by="s")
    Run.objects.filter(pk=req.run_id).update(status="failed", finished=timezone.now(), error="lost: no heartbeat")
    assert staff.get(ITEMS).json()["items"][0]["status"] == "in_request"
    assert staff.get(REQUESTS).json()["requests"][0]["status"] == "planning"
    assert staff.get(f"{REQUESTS}{req.pk}/").json()["status"] == "planning"
    assert cmd("list", "--project", "app")["counts"]["in_request"] == 1
    assert cmd("request", "show", str(req.pk))["status"] == "planning"
    assert BacklogRequest.objects.get(pk=req.pk).status == "planning"
    assert not Event.objects.filter(type="backlog_request.failed").exists()
    liveness.sweep(project)
    shown = staff.get(f"{REQUESTS}{req.pk}/").json()
    assert (shown["status"], shown["error"]) == ("failed", "lost: no heartbeat")
    assert staff.get(ITEMS).json()["items"][0]["status"] == "triaged"
    assert Event.objects.filter(type="backlog_request.failed").count() == 1


@pytest.mark.django_db
def test_a_read_before_after_run_keeps_the_keys_leaves_it_planning(project, fake_claude, monkeypatch, synced, staff):  # noqa: F811
    """Review of #44 (run 127): the run is saved done with every key its report names; only after_run keeps the ones
    it made. A read in between (the panel's poll, a list, the sweep) must not plan the request with the rest."""
    req, items = plan_one(project, monkeypatch, "assigner")
    old = (timezone.now() - timedelta(days=1)).isoformat(timespec="milliseconds")
    JiraIssue.objects.create(project=project, key="APP-13", created=old)  # named by its report, made before the run
    seen = []

    def read_in_the_gap(_project):  # after_run's Jira sync: the run is done, its keys not filtered yet
        run = Run.objects.get(pk=req.run_id)
        assert (run.status, run.issue_keys, run.keys_kept_at) == ("done", ["APP-12", "APP-13", "APP-14"], None)
        seen.append(staff.get(f"{REQUESTS}{req.pk}/").json()["status"])
        seen.append(backlog.list_items(project)["counts"]["planned"])
        liveness.sweep(project)
        seen.append(BacklogRequest.objects.get(pk=req.pk).status)

    monkeypatch.setattr("core.jira_sync.sync_project_jira", read_in_the_gap)
    setup_runs.run_setup(req.run.pk)
    assert seen == ["planning", 0, "planning"]
    req.refresh_from_db()
    assert (req.status, req.issue_keys) == ("planned", ["APP-12", "APP-14"])
    assert {tuple(i.issue_keys) for i in BacklogItem.objects.filter(pk__in=[i.pk for i in items])} == {("APP-12", "APP-14")}
    assert Event.objects.filter(type="backlog_request.planned").get().payload["keys"] == ["APP-12", "APP-14"]


@pytest.mark.django_db
def test_a_run_whose_after_run_never_ran_has_its_keys_filtered_by_the_sweep_after_a_grace(project):  # noqa: F811
    items = triaged(project, 1)
    req = backlog.plan(backlog.make_request(project, [i.pk for i in items], title="R", by="s"), by="s")
    old = (timezone.now() - timedelta(days=1)).isoformat(timespec="milliseconds")
    JiraIssue.objects.create(project=project, key="APP-40", created=old)
    # As _run_claimed leaves it, and then the app went down: no after_run.
    Run.objects.filter(pk=req.run_id).update(
        status="done", started=timezone.now() - timedelta(minutes=3), finished=timezone.now() - timedelta(minutes=1),
        marker="Assignment report", issue_keys=["APP-12", "APP-40"])
    liveness.sweep(project)
    req.refresh_from_db()
    assert req.status == "planning"  # within the grace: after_run may still be reading Jira back
    Run.objects.filter(pk=req.run_id).update(started=timezone.now() - timedelta(minutes=15),
                                             finished=timezone.now() - backlog.KEYS_GRACE - timedelta(minutes=1))
    liveness.sweep(project)
    req.refresh_from_db()
    run = Run.objects.get(pk=req.run_id)
    assert (req.status, req.issue_keys, run.issue_keys) == ("planned", ["APP-12"], ["APP-12"])
    assert run.keys_kept_at is not None
    # Nothing made at all: failed, past the grace too.
    items = triaged(project, 1)
    req2 = backlog.plan(backlog.make_request(project, [i.pk for i in items], title="R2", by="s"), by="s")
    Run.objects.filter(pk=req2.run_id).update(
        status="done", started=timezone.now() - timedelta(minutes=15), finished=timezone.now() - timedelta(minutes=11),
        marker="Assignment report", issue_keys=["APP-40"])
    assert backlog.advance(project) == 1
    req2.refresh_from_db()
    assert (req2.status, req2.error) == ("failed", "the assigner created no issues")


@pytest.mark.django_db
def test_a_lost_run_found_by_the_sweep_fails_its_request(project):  # noqa: F811
    items = triaged(project, 1)
    req = backlog.plan(backlog.make_request(project, [i.pk for i in items], title="R", by="s"), by="s")
    Run.objects.filter(pk=req.run_id).update(created=timezone.now() - timedelta(hours=1))  # Dagster never took it
    liveness.sweep(project)
    req.refresh_from_db()
    assert req.status == "failed" and req.error.startswith("never started")


@pytest.mark.django_db
def test_a_planned_item_shows_its_issues_jira_status_from_the_read_model(project, fake_claude, monkeypatch, synced, staff):  # noqa: F811
    req, items = plan_one(project, monkeypatch, "assigner")
    setup_runs.run_setup(req.run.pk)
    JiraIssue.objects.create(project=project, key="APP-12", summary="Blunder filter", status="In Progress")
    shown = staff.get(f"{ITEMS}{items[0].pk}/").json()
    assert shown["issues"][0] == {"key": "APP-12", "summary": "Blunder filter", "status": "In Progress", "known": True,
                                  "story": False}
    assert shown["issues"][1] == {"key": "APP-13", "summary": "", "status": "", "known": False, "story": False}
    JiraIssue.objects.filter(key="APP-12").update(status="Done")
    assert staff.get(f"{ITEMS}{items[0].pk}/").json()["issues"][0]["status"] == "Done"
    assert "Done" not in json.dumps(list(BacklogItem.objects.values()), default=str)  # nothing on the item stores it


@pytest.mark.django_db
def test_plan_while_another_main_checkout_run_is_live_says_so_and_stays_a_draft(project, staff, monkeypatch):  # noqa: F811
    items = triaged(project, 1)
    req = backlog.make_request(project, [i.pk for i in items], title="R", by="s")
    survey = setup_runs.queue_run(project, "survey", by="s")
    r = staff.post(f"{REQUESTS}{req.pk}/plan/", {}, format="json")
    assert r.status_code == 409
    assert r.json()["error"] == f"a jst-survey run is queued for this project (run {survey.pk})"
    assert r.json()["request"]["status"] == "draft"
    req.refresh_from_db()
    assert (req.status, req.run_id) == ("draft", None)
    assert types(req) == ["backlog_request.made"]
    # An instance never runs the assigner (JSW-29): said, and the draft stays.
    Run.objects.update(status="done")
    monkeypatch.setattr("core.instance_guard.instance", lambda: 7)
    r = staff.post(f"{REQUESTS}{req.pk}/plan/", {}, format="json")
    assert r.status_code == 403 and r.json()["error"].startswith("instance 7 doesn't run the assigner")
    assert BacklogRequest.objects.get(pk=req.pk).status == "draft"


@pytest.mark.django_db
def test_a_text_over_the_assigners_limit_is_refused_when_planned_too(project):  # noqa: F811
    items = triaged(project, 1)
    req = backlog.make_request(project, [i.pk for i in items], title="R", by="s")
    BacklogRequest.objects.filter(pk=req.pk).update(text="x" * (setup_runs.REQUEST_MAX + 1))  # a prefill can be that long
    with pytest.raises(BacklogRefused, match=f"longer than {setup_runs.REQUEST_MAX}"):
        backlog.plan(req, by="s")
    assert BacklogRequest.objects.get(pk=req.pk).status == "draft"


# --- the command's output, which sessions parse -------------------------------------------------

ITEM_KEYS = ["id", "project", "title", "what", "why", "urgency", "impact", "source", "by", "added_by_user", "run",
             "refs", "status", "merged_into", "request", "issue_keys", "issues", "reject_reason", "idea", "created",
             "updated", "epic", "added_by"]
ITEM_DETAIL_KEYS = [*ITEM_KEYS, "merged_into_item", "merged_items", "requests", "history"]
REQUEST_KEYS = ["id", "project", "title", "text", "text_max", "status", "items", "run", "current_run",
                "waiting_for_reply", "issue_keys", "issues", "error", "by", "created", "updated", "team", "team_changes",
                "epic"]


@pytest.mark.django_db
def test_the_commands_json_is_stable(project, tmp_path):  # noqa: F811
    what = tmp_path / "what.md"
    what.write_text("Long\n\ntext.", encoding="utf-8")
    item = cmd("add", "--project", "app", "--title", "T", "--what-file", str(what), "--why", "W", "--urgency", "now",
               "--ref", "APP-1", "--ref", "https://github.com/o/r/pull/2", "--by", "session 3")
    assert list(item) == ITEM_DETAIL_KEYS
    assert (item["what"], item["refs"], item["status"], item["project"]) == (
        "Long\n\ntext.", ["APP-1", "https://github.com/o/r/pull/2"], "new", "app")
    assert list(item["history"][0]) == ["id", "type", "payload", "created"]
    listed = cmd("list", "--project", "app", "--status", "new")
    assert list(listed) == ["items", "counts"] and list(listed["items"][0]) == ITEM_KEYS
    assert list(listed["counts"]) == ["new", "triaged", "in_request", "planned", "merged", "rejected"]
    edited = cmd("edit", str(item["id"]), "--title", "T2", "--no-refs", "--by", "session 3")
    assert (edited["title"], edited["refs"]) == ("T2", [])
    cmd("triage", str(item["id"]), "--by", "session 3")
    req = cmd("request", "make", str(item["id"]), "--title", "R", "--by", "session 3")
    assert list(req) == [*REQUEST_KEYS, "run_detail", "history"]
    assert list(req["items"][0]) == ["id", "title", "status", "position"]
    assert cmd("request", "show", str(req["id"]))["status"] == "draft"
    assert cmd_refused("request", "make", str(item["id"]), "--title", "R", "--by", "s") == (
        f"item {item['id']} is in request: a request takes triaged items")


@pytest.mark.django_db
def test_the_backlog_is_in_the_openapi_schema(project):  # noqa: F811
    paths = APIClient().get("/api/schema/", {"format": "json"}).json()["paths"]
    for path in ("backlog/items/", "backlog/items/{item_id}/", "backlog/items/{item_id}/triage/",
                 "backlog/items/{item_id}/merge/", "backlog/items/{item_id}/reject/", "backlog/items/{item_id}/reopen/",
                 "backlog/requests/", "backlog/requests/{request_id}/", "backlog/requests/{request_id}/plan/",
                 "backlog/requests/{request_id}/discard/", "backlog/requests/{request_id}/stop/"):
        assert f"/api/v1/projects/{{slug}}/{path}" in paths, path
