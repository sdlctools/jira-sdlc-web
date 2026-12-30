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
def test_items_added_from_the_page_the_command_and_the_api_list_with_their_source_and_by(project, staff):  # noqa: F811
    r = staff.post(ITEMS, {"title": "The filter forgets its state", "what": "On reload.", "urgency": "now",
                           "impact": "high", "refs": ["APP-3", "backlog/ui-fixes-01.md"]}, format="json")
    assert r.status_code == 201, r.json()
    assert (r.json()["source"], r.json()["by"], r.json()["added_by_user"], r.json()["status"]) == ("human", "s", "s", "new")
    made = cmd("add", "--project", "app", "--title", "P7: lost runs block the queue", "--by", "session 12",
               "--ref", "backlog/agent-run-log-parallel-01.md", "--impact", "low")
    assert (made["source"], made["by"], made["added_by_user"], made["impact"]) == ("session", "session 12", "", "low")
    r = staff.post(ITEMS, {"title": "From review", "source": "review"}, format="json")
    assert r.status_code == 201
    listed = APIClient().get(ITEMS).json()
    assert [(i["title"], i["source"], i["by"]) for i in listed["items"]] == [
        ("From review", "review", "s"), ("P7: lost runs block the queue", "session", "session 12"),
        ("The filter forgets its state", "human", "s")]
    assert listed["counts"] == {"new": 3, "triaged": 0, "in_request": 0, "planned": 0, "merged": 0, "rejected": 0}
    assert [i["title"] for i in APIClient().get(ITEMS, {"source": "session,review"}).json()["items"]] == [
        "From review", "P7: lost runs block the queue"]
    assert [i["title"] for i in APIClient().get(ITEMS, {"q": "RELOAD"}).json()["items"]] == ["The filter forgets its state"]
    assert APIClient().get(ITEMS, {"urgency": "yesterday"}).status_code == 400
    assert types(BacklogItem.objects.get(title="From review")) == ["backlog_item.added"]
    # JSW-100: who added each, as the app knows it: never from the body; the command line's by is what it was told.
    kinds = {i["title"]: i["added_by"] for i in listed["items"]}
    assert kinds == {t: {"kind": k, "session": None, "run": None} for t, k in (
        ("From review", "staff"), ("P7: lost runs block the queue", "command"), ("The filter forgets its state", "staff"))}


@pytest.mark.django_db
def test_adding_needs_a_session_and_a_title(project, staff):  # noqa: F811
    assert APIClient().post(ITEMS, {"title": "x"}, format="json").status_code == 403
    assert staff.post(ITEMS, {"what": "no title"}, format="json").json() == {"error": "say the title"}
    assert staff.post(ITEMS, {"title": "x", "urgency": "whenever"}, format="json").status_code == 400
    assert staff.post(ITEMS, {"title": "x", "run": 999}, format="json").json() == {"error": "no run 999 for this project"}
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
def test_refs_on_an_edit_replace_with_refs_add_with_add_refs_and_the_event_says_both(project, staff):  # noqa: F811
    """JSW-127 (item 427): ``refs`` replaces, ``add_refs`` adds, after ``refs``; the edited event records the refs as
    they were and as they became, in the API and the command alike."""
    item = staff.post(ITEMS, {"title": "A", "refs": ["APP-1"]}, format="json").json()["id"]
    r = staff.patch(f"{ITEMS}{item}/", {"add_refs": ["APP-2", "APP-1"]}, format="json")
    assert r.json()["refs"] == ["APP-1", "APP-2"]  # added, a ref already there once
    assert staff.patch(f"{ITEMS}{item}/", {"refs": ["x.md"]}, format="json").json()["refs"] == ["x.md"]
    both = staff.patch(f"{ITEMS}{item}/", {"refs": [], "add_refs": ["APP-9"]}, format="json").json()
    assert both["refs"] == ["APP-9"]
    edits = [h["payload"] for h in both["history"] if h["type"] == "backlog_item.edited"]
    assert [(e["fields"], e["refs"]) for e in edits] == [
        (["refs"], {"was": ["APP-1"], "now": ["APP-1", "APP-2"]}),
        (["refs"], {"was": ["APP-1", "APP-2"], "now": ["x.md"]}),
        (["refs"], {"was": ["x.md"], "now": ["APP-9"]})]
    assert "refs" not in staff.patch(f"{ITEMS}{item}/", {"title": "A2"}, format="json").json()["history"][-1]["payload"]
    assert staff.patch(f"{ITEMS}{item}/", {"add_refs": "not, a list"}, format="json").json()["refs"] == [
        "APP-9", "not", "a list"]  # text, as refs takes it: split on commas and lines
    assert staff.patch(f"{ITEMS}{item}/", {"add_refs": [1]}, format="json").status_code == 400
    # The command: --ref adds, --no-refs clears first, so --no-refs --ref X leaves exactly [X].
    made = cmd("add", "--project", "app", "--title", "B", "--ref", "APP-1", "--by", "lead")["id"]
    assert cmd("edit", str(made), "--ref", "APP-2", "--by", "lead")["refs"] == ["APP-1", "APP-2"]
    edited = cmd("edit", str(made), "--no-refs", "--ref", "APP-3", "--ref", "APP-4", "--by", "lead")
    assert edited["refs"] == ["APP-3", "APP-4"]
    assert edited["history"][-1]["payload"]["refs"] == {"was": ["APP-1", "APP-2"], "now": ["APP-3", "APP-4"]}
    assert cmd("edit", str(made), "--no-refs", "--by", "lead")["refs"] == []


@pytest.mark.django_db
def test_an_item_done_by_an_issue_is_planned_with_its_key(project, staff):  # noqa: F811
    """JSW-127 (item 436): done by an issue's work, the existing planned status with the key; its Done-ness is read
    from JiraIssue, never stored."""
    a, b, c, d = (backlog.add(project, {"title": t}, by="s") for t in "ABCD")
    backlog.triage(b, by="s")
    done = backlog.done_by_issue(a, " app-12 ", by="lead-3 for s", via="jsw")
    assert (done.status, done.issue_keys) == ("planned", ["APP-12"])
    assert backlog.done_by_issue(backlog.triage(c, by="s"), "APP-12", by="s", via="app").status == "planned"
    again = backlog.done_by_issue(a, "APP-14", by="s", via="app")  # a planned item: the key added
    assert again.issue_keys == ["APP-12", "APP-14"]
    assert backlog.done_by_issue(a, "APP-14", by="s", via="app").issue_keys == ["APP-12", "APP-14"]  # once
    assert types(a) == ["backlog_item.added", "backlog_item.planned", "backlog_item.planned"]
    payload = Event.objects.filter(type="backlog_item.planned", subject_id=a.pk).order_by("id").first().payload
    assert payload == {"by": "lead-3 for s", "status": "planned", "keys": ["APP-12"], "issue": "APP-12", "via": "jsw"}
    for bad in ("", "APP", "APP-0", "12", "APP 12", None, 12):
        with pytest.raises(BacklogRefused, match="say the issue's key") as refused:
            backlog.done_by_issue(d, bad, by="s", via="app")
        assert refused.value.status == 400
    req = backlog.make_request(project, [b.pk], title="R", by="s")
    with pytest.raises(BacklogRefused, match=f"is in request {req.pk}: its request's run plans it"):
        backlog.done_by_issue(b, "APP-1", by="s", via="app")
    backlog.reject(d, reason="no", by="s")
    with pytest.raises(BacklogRefused, match="is rejected: reopen it first"):
        backlog.done_by_issue(d, "APP-1", by="s", via="app")
    JiraIssue.objects.create(project=project, key="APP-12", summary="Filter", status="Done")
    issues = backlog.item_payload(BacklogItem.objects.get(pk=a.pk))["issues"]
    assert [(i["key"], i["status"], i["known"]) for i in issues] == [("APP-12", "Done", True), ("APP-14", "", False)]


@pytest.mark.django_db
def test_the_lead_edits_merges_rejects_reopens_and_closes_items_through_the_api(project, member, staff):  # noqa: F811
    """JSW-127: the lead's backlog writes (jsw's edit, merge, reject, reopen, done), recorded under its own name; a
    manager and a member are refused; the done route's via says jsw for an agent, app for staff."""
    from core.tests.test_agents import client, lead_for, token_for

    lead, session = lead_for(label="lead-3")
    a, b = (staff.post(ITEMS, {"title": t}, format="json").json()["id"] for t in ("A", "B"))
    edited = lead.patch(f"{ITEMS}{a}/", {"what": "More.", "add_refs": ["APP-1"]}, format="json")
    assert edited.status_code == 200, edited.json()
    by = edited.json()["history"][-1]["payload"]["by"]
    assert by.startswith("lead-3") and (edited.json()["what"], edited.json()["refs"]) == ("More.", ["APP-1"])
    assert lead.post(f"{ITEMS}{b}/merge/", {"into": a}, format="json").json()["status"] == "merged"
    assert lead.post(f"{ITEMS}{b}/reopen/", {}, format="json").json()["status"] == "new"
    rejected = lead.post(f"{ITEMS}{b}/reject/", {"reason": "not ours"}, format="json").json()
    assert (rejected["status"], rejected["reject_reason"], rejected["what"]) == ("rejected", "not ours", "")
    assert lead.post(f"{ITEMS}{b}/done/", {"issue": "APP-3"}, format="json").status_code == 409
    assert lead.post(f"{ITEMS}{b}/reopen/", {}, format="json").json()["status"] == "new"
    done = lead.post(f"{ITEMS}{b}/done/", {"issue": "APP-3"}, format="json").json()
    assert (done["status"], done["issue_keys"], done["issues"][0]["key"]) == ("planned", ["APP-3"], "APP-3")
    assert done["history"][-1]["payload"] | {"by": ""} == {"by": "", "status": "planned", "keys": ["APP-3"],
                                                          "issue": "APP-3", "via": "jsw"}
    assert all(h["payload"]["by"] == by for h in done["history"][1:])
    assert lead.post(f"{ITEMS}{a}/done/", {"issue": "nope"}, format="json").status_code == 400
    assert staff.post(f"{ITEMS}{a}/done/", {"issue": "APP-4"}, format="json").json()["history"][-1]["payload"][
        "via"] == "app"
    manager = client(token_for(scopes=("read", "run", "backlog"), label="manager-2")[0])
    c = staff.post(ITEMS, {"title": "C"}, format="json").json()["id"]
    for path, body in ((f"{ITEMS}{c}/done/", {"issue": "APP-5"}), (f"{ITEMS}{c}/merge/", {"into": a}),
                       (f"{ITEMS}{c}/reject/", {"reason": "x"}), (f"{ITEMS}{c}/reopen/", {})):
        assert manager.post(path, body, format="json").status_code == 403, path
        assert member.post(path, body, format="json").status_code == 403, path
    assert manager.patch(f"{ITEMS}{c}/", {"title": "x"}, format="json").status_code == 403
    assert types(BacklogItem.objects.get(pk=c)) == ["backlog_item.added"]


@pytest.mark.django_db
def test_a_member_who_isnt_staff_is_refused_every_backlog_write(project, member, staff):  # noqa: F811
    """JSW-100 (the user's decision): every write needs a right, so a signed-in user who isn't staff adds and edits
    nothing (only staff sign in today; a non-staff role would get its rights on purpose)."""
    r = member.post(ITEMS, {"title": "Mine"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "staff session required"})
    assert not BacklogItem.objects.exists()
    theirs = staff.post(ITEMS, {"title": "Theirs"}, format="json").json()["id"]
    r = member.patch(f"{ITEMS}{theirs}/", {"title": "x"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "staff session required"})
    assert APIClient().patch(f"{ITEMS}{theirs}/", {"title": "x"}, format="json").status_code == 403
    for path, body in ((f"{ITEMS}{theirs}/triage/", {}), (f"{ITEMS}{theirs}/reject/", {"reason": "x"}),
                       (f"{ITEMS}{theirs}/reopen/", {})):
        r = member.post(path, body, format="json")
        assert r.status_code == 403 and r.json()["error"].startswith("only staff"), path
    r = member.post(REQUESTS, {"items": [theirs], "title": "x"}, format="json")
    assert (r.status_code, r.json()["error"]) == (403, "only staff make a request")
    assert types(BacklogItem.objects.get(pk=theirs)) == ["backlog_item.added"]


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
    assert req.status == "planning" and req.run.kind == "assigner"
    assert req.run.note == f"backlog-request={req.pk}\n{req.text}"  # it is told which request it plans (JSW-128)
    return req, items


@pytest.mark.django_db
def test_a_run_that_creates_issues_plans_the_request_and_its_items(project, fake_claude, monkeypatch, synced, staff,  # noqa: F811
                                                                    world):
    req, items = plan_one(project, monkeypatch, "assigner")
    world.keys = ["APP-12", "APP-13", "APP-14"]  # what its account created in Jira (JSW-128)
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
def test_a_question_keeps_the_request_planning_until_its_replys_run_ends(project, fake_claude, monkeypatch, synced, staff,  # noqa: F811
                                                                         world):
    req, _items = plan_one(project, monkeypatch, "assigner_asks")
    setup_runs.run_setup(req.run.pk)
    body = staff.get(f"{REQUESTS}{req.pk}/").json()
    assert (body["status"], body["waiting_for_reply"], body["current_run"]) == ("planning", True, req.run_id)
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    world.keys = ["APP-12", "APP-13", "APP-14"]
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
def test_a_report_with_no_issue_created_fails_the_request(project, fake_claude, monkeypatch, synced):  # noqa: F811
    """Its report names APP-12 to APP-14, which were there before it (it only read them): Jira says its account
    created none in its window (JSW-128), so none is the request's."""
    req, _items = plan_one(project, monkeypatch, "assigner")
    setup_runs.run_setup(req.run.pk)
    req.refresh_from_db()
    assert (req.status, req.error) == ("failed", "the assigner created no issues")
    assert Run.objects.get(pk=req.run_id).outcome == "no_issues"


@pytest.mark.django_db
def test_a_report_without_its_line_plans_the_request_from_jira(project, fake_claude, monkeypatch, synced, staff,  # noqa: F811
                                                               world):
    """JSW-128, request 75 / run 665: the run created its issue and ended without the Assignment report line. Its
    request is planned with the issue Jira has, never left waiting for a reply."""
    req, items = plan_one(project, monkeypatch, "assigner_asks")
    world.keys = ["APP-126"]
    setup_runs.run_setup(req.run.pk)
    req.refresh_from_db()
    assert (req.status, req.issue_keys) == ("planned", ["APP-126"])
    assert staff.get(f"{REQUESTS}{req.pk}/").json()["waiting_for_reply"] is False
    assert Run.objects.get(pk=req.run_id).outcome == "unmarked"  # said on the run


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
def test_the_request_is_planned_at_the_runs_end_before_after_runs_syncs(project, fake_claude, monkeypatch, synced,  # noqa: F811
                                                                         world):
    """JSW-144 (runs 767, 774, 781 were relinked 9 to 13 s after run.finished): the run's end reads its issues, so its
    request is planned before after_run's Jira, git and instance syncs, with no relink."""
    req, items = plan_one(project, monkeypatch, "assigner")
    world.keys = ["APP-12", "APP-14"]
    seen = []

    def sync(_project):
        seen.append(BacklogRequest.objects.get(pk=req.pk).status)
    for target in ("core.jira_sync.sync_project_jira", "core.git_sync.sync_project_git",
                   "core.instances.sync_project_instances"):
        monkeypatch.setattr(target, sync)
    setup_runs.run_setup(req.run.pk)
    assert seen == ["planned", "planned", "planned"]
    req.refresh_from_db()
    assert (req.status, req.issue_keys) == ("planned", ["APP-12", "APP-14"])
    assert Event.objects.filter(type="backlog_request.planned").count() == 1
    assert not Event.objects.filter(type="run.relinked").exists()


@pytest.mark.django_db
def test_a_read_before_after_run_keeps_the_keys_leaves_it_planning(project, fake_claude, monkeypatch, synced, staff,  # noqa: F811
                                                                   world):
    """Review of #44 (run 127): a run whose end couldn't read Jira (JSW-144) is saved done before after_run reads what it
    made (JSW-128). A read in between (the panel's poll, a list, the sweep) must neither plan the request nor read it as
    waiting for a reply."""
    req, items = plan_one(project, monkeypatch, "assigner")
    answers = iter([None, ["APP-12", "APP-14"]])  # its end: Jira down; after_run's: these (its report also names APP-13)

    def jira(_run):
        if (answer := next(answers)) is None:
            raise RuntimeError("jira.sh exited 4: timeout")
        return answer
    world.keys = jira
    seen = []

    def read_in_the_gap(_project):  # after_run's Jira sync: the run is done, its keys not read yet
        run = Run.objects.get(pk=req.run_id)
        assert (run.status, run.issue_keys, run.keys_kept_at) == ("done", [], None)
        assert backlog.waiting_for_reply([run]) is False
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
def test_a_run_whose_after_run_never_ran_has_its_keys_filtered_by_the_sweep_after_a_grace(project, world):  # noqa: F811
    items = triaged(project, 1)
    req = backlog.plan(backlog.make_request(project, [i.pk for i in items], title="R", by="s"), by="s")
    world.keys = ["APP-12"]  # what its account created in its window
    # As _run_claimed leaves it, and then the app went down: no after_run.
    Run.objects.filter(pk=req.run_id).update(
        status="done", started=timezone.now() - timedelta(minutes=3), finished=timezone.now() - timedelta(minutes=1),
        marker="Assignment report")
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
    # A late after_run (it ends after the sweep moved the request) keeps them as the sweep did (JSW-128, F5).
    world.keys = ["APP-12", "APP-99"]
    setup_runs.after_run(Run.objects.get(pk=req.run_id))
    assert Run.objects.get(pk=req.run_id).issue_keys == ["APP-12"]
    assert BacklogRequest.objects.get(pk=req.pk).issue_keys == ["APP-12"]
    # Nothing made at all: failed, past the grace too.
    world.keys = []
    items = triaged(project, 1)
    req2 = backlog.plan(backlog.make_request(project, [i.pk for i in items], title="R2", by="s"), by="s")
    Run.objects.filter(pk=req2.run_id).update(
        status="done", started=timezone.now() - timedelta(minutes=15), finished=timezone.now() - timedelta(minutes=11),
        marker="Assignment report")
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
def test_a_planned_item_shows_its_issues_jira_status_from_the_read_model(project, fake_claude, monkeypatch, synced, staff,  # noqa: F811
                                                                        world):
    req, items = plan_one(project, monkeypatch, "assigner")
    world.keys = ["APP-12", "APP-13", "APP-14"]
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
    assert r.json()["error"] == f"a stack:survey run is queued for this project (run {survey.pk})"
    assert r.json()["request"]["status"] == "draft"
    req.refresh_from_db()
    assert (req.status, req.run_id) == ("draft", None)
    assert types(req) == ["backlog_request.made"]
    # An instance never runs the assigner (JSW-126): said, and the draft stays.
    Run.objects.update(status="done")
    monkeypatch.setattr("core.instance_guard.instance", lambda: 7)
    r = staff.post(f"{REQUESTS}{req.pk}/plan/", {}, format="json")
    assert r.status_code == 403 and r.json()["error"].startswith("instance 7 on ")  # JSW-126: the station named
    assert "doesn't start an assigner run" in r.json()["error"]
    assert BacklogRequest.objects.get(pk=req.pk).status == "draft"


@pytest.mark.django_db
def test_a_text_over_the_assigners_limit_is_refused_when_planned_too(project):  # noqa: F811
    items = triaged(project, 1)
    req = backlog.make_request(project, [i.pk for i in items], title="R", by="s")
    BacklogRequest.objects.filter(pk=req.pk).update(text="x" * (setup_runs.REQUEST_MAX + 1))  # a prefill can be that long
    with pytest.raises(BacklogRefused, match=f"longer than {setup_runs.REQUEST_MAX}"):
        backlog.plan(req, by="s")
    assert BacklogRequest.objects.get(pk=req.pk).status == "draft"


# --- a request from a prompt: the project page's New issue (JSW-145) -----------------------------

PROMPT = f"{REQUESTS}prompt/"


def epics_of(project):  # noqa: F811
    for key, kind in (("APP-50", "Epic"), ("APP-51", "Task")):
        JiraIssue.objects.create(project=project, key=key, type=kind, status="To Do", status_category="new",
                                 summary=f"{kind} {key}")


@pytest.mark.django_db
def test_a_prompt_makes_a_request_of_its_text_alone_and_plans_it_on_its_epic_with_its_team(project, staff):  # noqa: F811
    from core.tests.test_teams import seeded, team

    team("station", default=True, assigner="fable-high")
    other = team("other", assigner="opus-high")
    epics_of(project)
    text = "Add a dark mode to the settings\n\nThe toggle sits in Appearance."
    r = staff.post(PROMPT, {"text": f"  {text}\n", "epic": "APP-50", "team": other.pk}, format="json")
    assert r.status_code == 201, r.json()
    got = r.json()
    assert list(got) == [*REQUEST_KEYS, "run_detail", "history"]  # a request's payload, as the others
    assert (got["title"], got["text"], got["items"], got["status"]) == (
        "Add a dark mode to the settings", text, [], "planning")
    assert got["epic"] == {"key": "APP-50", "summary": "Epic APP-50"}
    assert got["team"] == {"id": other.pk, "name": "other"}
    run = Run.objects.get(pk=got["run"])
    assert run.kind == "assigner" and (run.profile, run.team) == (seeded("opus-high"), "other")
    assert run.note == f"backlog-request={got['id']}\nEpic: APP-50\n\n{text}"  # the epic's line first, as Plan it's
    req = BacklogRequest.objects.get(pk=got["id"])
    assert types(req) == ["backlog_request.made", "backlog_request.planning"]
    made = Event.objects.get(type="backlog_request.made").payload
    assert made == {"by": "s", "items": [], "title": "Add a dark mode to the settings", "via": "prompt"}
    assert Event.objects.get(type="epic.linked").payload | {"target": ""} == {
        "key": "APP-50", "kind": "request", "target": "", "by": "s", "via": "prompt"}
    # None named: the station's default team; no epic: on none, and the text as it is.
    Run.objects.all().delete()
    got = staff.post(PROMPT, {"text": "Fix the login"}, format="json").json()
    assert (got["team"]["name"], got["epic"], got["title"]) == ("station", None, "Fix the login")
    assert Run.objects.get(pk=got["run"]).note == f"backlog-request={got['id']}\nFix the login"
    # Both are requests like any other: listed with the rest.
    assert [r["id"] for r in staff.get(REQUESTS).json()["requests"]] == [got["id"], req.pk]


@pytest.mark.django_db
def test_a_prompts_title_is_its_first_line_cut_to_the_title_limit(project):  # noqa: F811
    assert backlog.title_of("\n\n  First line  \nsecond") == "First line"
    long = "x" * (backlog.TITLE_MAX + 50)
    req = backlog.plan_prompt(project, f"{long}\nmore", by="s")
    assert req.title == "x" * backlog.TITLE_MAX and req.text == f"{long}\nmore"


@pytest.mark.django_db
def test_a_refused_prompt_leaves_no_request_behind(project, staff, monkeypatch):  # noqa: F811
    epics_of(project)

    def refused(body, status, says):
        r = staff.post(PROMPT, body, format="json")
        assert r.status_code == status, (body, r.json())
        assert says in r.json()["error"], r.json()
        assert not BacklogRequest.objects.exists() and not Event.objects.filter(type__startswith="backlog_request")
        assert not Run.objects.filter(kind="assigner").exists()

    refused({"text": "   "}, 400, "say the prompt")
    refused({}, 400, "say the prompt")
    refused({"text": "x" * (setup_runs.REQUEST_MAX + 1)}, 400, f"longer than {setup_runs.REQUEST_MAX} characters")
    refused({"text": "T", "epic": "APP-51"}, 400, "APP-51 isn't an Epic of this project")  # a task, not an epic
    refused({"text": "T", "epic": "NOPE-1"}, 400, "isn't an Epic of this project")
    refused({"text": "T", "epic": 50}, 400, "epic must be an epic's key")
    refused({"text": "T", "team": 999}, 400, "no team 999")
    refused({"text": "T", "profile": 999}, 400, "no profile 999")
    survey = setup_runs.queue_run(project, "survey", by="s")  # another main-checkout run, live
    refused({"text": "T", "epic": "APP-50"}, 409, f"a stack:survey run is queued for this project (run {survey.pk})")
    assert not Event.objects.filter(type="epic.linked").exists()  # the epic's link went with it
    Run.objects.update(status="done")
    monkeypatch.setattr("core.instance_guard.instance", lambda: 7)  # an instance never plans (JSW-126)
    refused({"text": "T"}, 403, "doesn't start an assigner run")


@pytest.mark.django_db
def test_a_prompt_is_the_plan_right_staff_and_the_lead_never_a_member_or_a_manager(project, member):  # noqa: F811
    from core.tests.test_agents import client, lead_for, token_for

    assert APIClient().post(PROMPT, {"text": "T"}, format="json").status_code == 403
    assert member.post(PROMPT, {"text": "T"}, format="json").status_code == 403
    manager = client(token_for(scopes=("read", "run", "backlog"), label="manager-2")[0])
    assert manager.post(PROMPT, {"text": "T"}, format="json").status_code == 403
    assert not BacklogRequest.objects.exists()
    lead, session = lead_for(label="lead-3")
    got = lead.post(PROMPT, {"text": "From the lead"}, format="json")
    assert got.status_code == 201, got.json()
    assert got.json()["by"].startswith("lead-3")
    assert Run.objects.get(pk=got.json()["run"]).agent_session == session  # the lead's run (JSW-111)


@pytest.mark.django_db
def test_a_prompts_request_is_planned_or_failed_by_its_run_with_no_items(project, fake_claude, monkeypatch, synced,  # noqa: F811
                                                                         world):
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    req = backlog.plan_prompt(project, "Plan this", by="s")
    world.keys = ["APP-12"]
    setup_runs.run_setup(req.run.pk)
    req.refresh_from_db()
    assert (req.status, req.issue_keys, req.entries.count()) == ("planned", ["APP-12"], 0)
    assert Event.objects.filter(type="backlog_request.planned").get().payload["keys"] == ["APP-12"]
    monkeypatch.setenv("FAKE_CLAUDE", "fail")
    failed = backlog.plan_prompt(project, "And this", by="s")
    setup_runs.run_setup(failed.run.pk)
    failed.refresh_from_db()
    assert failed.status == "failed" and "boom" in failed.error
    assert not Event.objects.filter(type="backlog_item.returned").exists()  # nothing to return
    assert {r["status"] for r in backlog.list_requests(project)["requests"]} == {"planned", "failed"}


@pytest.mark.django_db
def test_a_prompts_request_is_planned_at_its_runs_end_before_after_runs_syncs(project, fake_claude, monkeypatch,  # noqa: F811
                                                                              synced, world):  # noqa: F811
    """JSW-144 with JSW-145: a request made by plan_prompt (no items) moves on at its run's end, as plan's does, before
    after_run's Jira, git and instance syncs."""
    monkeypatch.setenv("FAKE_CLAUDE", "assigner")
    req = backlog.plan_prompt(project, "Plan this", by="s")
    world.keys = ["APP-12"]
    seen = []

    def sync(_project):
        seen.append(BacklogRequest.objects.get(pk=req.pk).status)
    for target in ("core.jira_sync.sync_project_jira", "core.git_sync.sync_project_git",
                   "core.instances.sync_project_instances"):
        monkeypatch.setattr(target, sync)
    setup_runs.run_setup(req.run.pk)
    assert seen == ["planned", "planned", "planned"]
    req.refresh_from_db()
    assert (req.status, req.issue_keys, req.entries.count()) == ("planned", ["APP-12"], 0)
    assert Event.objects.get(type="run.finished").payload["outcome"] == "planned"


# --- a planning run that stopped and goes on (JSW-177) ------------------------------------------------------------------------


STOPPED = {
    "limit": {"status": "failed", "outcome": "limit_stopped", "error": "stopped on the usage limit"},
    "cancelled": {"status": "cancelled", "outcome": "", "error": "cancelled by ada"},
    "failed": {"status": "failed", "outcome": "", "error": "exit 3: boom"},
}


def ends(run: Run, how: str | None, world, keys=()) -> Run:
    """``run`` made ``keys`` and ended: ``how`` it stopped, or by itself. Its end reads what it made, however it ended."""
    world.keys = list(keys)
    with pytest.MonkeyPatch.context() as patch:
        real = backlog.run_ended
        if how is not None:  # what its process did is the fake CLI's; how it stopped is put on the row before its request hears
            def heard(one):
                Run.objects.filter(pk=one.pk).update(**STOPPED[how])
                real(Run.objects.get(pk=one.pk))
            patch.setattr(backlog, "run_ended", heard)
        setup_runs.run_setup(run.pk)
    return Run.objects.get(pk=run.pk)


def standing(req: BacklogRequest) -> tuple:
    req.refresh_from_db()
    return req.status, req.issue_keys, sorted({i.status for i in BacklogItem.objects.filter(entries__request=req)})


@pytest.mark.django_db
@pytest.mark.parametrize("how", ["limit", "cancelled", "failed"])
def test_a_request_has_the_issues_of_its_whole_plan(project, fake_claude, monkeypatch, synced, world, how):  # noqa: F811
    """Backlog 451: two made, stopped, went on, a third: three. Each run's own, whichever way it stopped."""
    req, _items = plan_one(project, monkeypatch, "assigner")
    first = ends(req.run, how, world, ["APP-12", "APP-13"])
    if how == "limit":
        assert standing(req) == ("planning", [], ["in_request"])
    else:  # it ended with its run, naming what was made already
        assert standing(req) == ("failed", ["APP-12", "APP-13"], ["triaged"])
        assert req.error == f"{STOPPED[how]['error']} (issues it made already: APP-12, APP-13)"
        [event] = Event.objects.filter(type="backlog_request.failed")
        assert (event.payload["keys"], event.payload["error"]) == (["APP-12", "APP-13"], req.error)
    on = setup_runs.queue_resume(first, by="s")
    assert standing(req) == ("planning", [], ["in_request"]) and req.error == ""
    ends(on, None, world, ["APP-14"])
    assert standing(req) == ("planned", ["APP-12", "APP-13", "APP-14"], ["planned"])
    assert {tuple(i.issue_keys) for i in BacklogItem.objects.all()} == {("APP-12", "APP-13", "APP-14")}
    assert Event.objects.filter(type="backlog_request.planned").get().payload["keys"] == ["APP-12", "APP-13", "APP-14"]


@pytest.mark.django_db
@pytest.mark.parametrize("mode", ["assigner", "assigner_asks"])
def test_a_continuation_that_made_none_keeps_those_from_before(project, fake_claude, monkeypatch, synced, world, mode):  # noqa: F811
    """Its report, or a last word that isn't one: neither "created no issues" nor a question, judged on the whole plan."""
    req, _items = plan_one(project, monkeypatch, mode)
    first = ends(req.run, "limit", world, ["APP-12", "APP-13"])
    ends(setup_runs.queue_resume(first, by="s"), None, world)
    assert standing(req) == ("planned", ["APP-12", "APP-13"], ["planned"])


@pytest.mark.django_db
def test_a_plan_of_two_runs_that_made_none_is_judged_as_one(project, fake_claude, monkeypatch, synced, world):  # noqa: F811
    req, _items = plan_one(project, monkeypatch, "assigner")
    ends(setup_runs.queue_resume(ends(req.run, "limit", world), by="s"), None, world)
    assert standing(req)[0] == "failed" and req.error == "the assigner created no issues"


@pytest.mark.django_db
@pytest.mark.parametrize(("how", "stood"), [("limit", "planning"), ("cancelled", "failed")])
@pytest.mark.parametrize("never", ["cancelled", "failed"])
def test_a_continuation_that_never_started_leaves_the_request_where_it_stood(
        project, fake_claude, monkeypatch, synced, world, staff, how, stood, never):  # noqa: F811 - fixtures
    req, _items = plan_one(project, monkeypatch, "assigner")
    first = ends(req.run, how, world, ["APP-12"])
    before = standing(req)
    assert before[0] == stood
    on = setup_runs.queue_resume(first, by="s")
    if never == "cancelled":
        setup_runs.cancel_run(on, by="ben")
    else:
        setup_runs.never_started(on.pk, starts=3, why="no space left on device")
    liveness.sweep(project)
    assert standing(req) == before
    shown = staff.get(f"{REQUESTS}{req.pk}/").json()
    assert (shown["current_run"], shown["can_stop"]) == (on.pk, how == "limit")
    assert shown["run_detail"]["go_on"] == {"from": first.pk, "how": "resume" if how == "limit" else "continue", "refused": ""}


@pytest.mark.django_db
def test_issues_not_read_yet_are_read_first(project, fake_claude, monkeypatch, synced, world):  # noqa: F811
    """A run the app lost: nobody read what it made. Its request waits for Jira, then ends with them; and a run that broke
    before Claude said a word made nothing, so nothing is waited for."""
    req, _items = plan_one(project, monkeypatch, "assigner")
    with monkeypatch.context() as patch:
        patch.setattr(setup_runs, "_end", lambda *a, **kw: {})
        setup_runs.run_setup(req.run_id)
    down = {"now": True}

    def jira(run):
        if down["now"]:
            raise RuntimeError("timeout")
        return ["APP-12"]

    world.keys = jira
    Run.objects.filter(pk=req.run_id).update(status="failed", error="lost: its process is gone", finished=timezone.now())
    liveness.sweep(project)
    assert standing(req)[0] == "planning"
    down["now"] = False
    liveness.sweep(project)
    assert standing(req) == ("failed", ["APP-12"], ["triaged"]) and "issues it made already: APP-12" in req.error

    other = backlog.plan(backlog.make_request(project, [i.pk for i in _items], title="Again", by="s"), by="s")
    down["now"] = True
    with monkeypatch.context() as patch:
        patch.setattr(setup_runs, "command", lambda *a: 1 / 0)
        setup_runs.run_setup(other.run_id)
    assert standing(other)[0] == "failed"


@pytest.mark.django_db
def test_a_cancelled_plan_that_goes_on_has_its_items_again_or_says_who_has_one(
        project, fake_claude, monkeypatch, synced, world, staff):  # noqa: F811 - fixtures
    req, items = plan_one(project, monkeypatch, "assigner")
    run = ends(req.run, "cancelled", world)
    assert standing(req) == ("failed", [], ["triaged"])
    other = backlog.make_request(project, [items[1].pk], title="Other", by="s")
    held = f"item {items[1].pk} (Finding 1) of its backlog request {req.pk} is in request {other.pk} by now: "
    said = f"{held}take it out of that one first, or plan a new request without it"
    assert setup_runs.payload(run)["go_on"]["refused"] == said  # beforehand, on the page and in jsw
    BacklogRequest.objects.filter(pk=other.pk).update(status="planning")  # only a draft can be changed
    assert setup_runs.payload(run)["go_on"]["refused"] == f"{held}plan a new request without it"
    BacklogRequest.objects.filter(pk=other.pk).update(status="draft")
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/resume/", {}, format="json")
    assert (r.status_code, r.json()["error"]) == (400, said)
    assert standing(req)[0] == "failed" and Run.objects.count() == 1
    assert BacklogItem.objects.get(pk=items[0].pk).status == "triaged"

    backlog.discard_request(other, by="s")
    backlog.reject(BacklogItem.objects.get(pk=items[1].pk), reason="no", by="s")
    assert f"item {items[1].pk} (Finding 1) of its backlog request {req.pk} is rejected by now" in \
        setup_runs.payload(run)["go_on"]["refused"]
    BacklogItem.objects.filter(pk=items[1].pk).update(status="triaged")
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/resume/", {}, format="json")
    assert r.status_code == 201
    assert standing(req) == ("planning", [], ["in_request"])
    again = Event.objects.filter(type="backlog_request.planning", subject_id=req.pk).order_by("-id").first()
    assert (again.payload["run"], again.payload["again"], again.payload["by"]) == (r.json()["id"], True, "s")
    assert [i.pk for i in BacklogItem.objects.filter(request=req).order_by("pk")] == [i.pk for i in items]


@pytest.mark.django_db
def test_a_request_whose_run_stopped_on_the_limit_can_be_stopped(project, fake_claude, monkeypatch, synced, world, staff):  # noqa: F811
    req, _items = plan_one(project, monkeypatch, "assigner")
    run = ends(req.run, "limit", world, ["APP-12"])
    shown = staff.get(f"{REQUESTS}{req.pk}/").json()
    assert (shown["can_stop"], shown["waiting_for_reply"]) == (True, False)
    resumed = setup_runs.queue_resume(run, by="s")
    assert f"assigner run {resumed.pk} is still going: cancel the run instead" in staff.post(f"{REQUESTS}{req.pk}/stop/").json()["error"]
    setup_runs.cancel_run(resumed, by="s")
    stopped = staff.post(f"{REQUESTS}{req.pk}/stop/").json()
    assert (stopped["status"], stopped["issue_keys"]) == ("failed", ["APP-12"])
    assert stopped["error"] == ("stopped by s after its planning run had stopped on the usage limit (issues it made already: "
                                "APP-12)")
    assert standing(req)[2] == ["triaged"]
    assert setup_runs.payload(Run.objects.get(pk=run.pk))["go_on"]["refused"] == \
        f"backlog request {req.pk}, which it planned, was stopped (s)"


# --- the command's output, which sessions parse -------------------------------------------------

ITEM_KEYS = ["id", "project", "title", "what", "why", "urgency", "impact", "source", "by", "added_by_user", "run",
             "refs", "status", "merged_into", "request", "issue_keys", "issues", "reject_reason", "idea", "created",
             "updated", "epic", "added_by", "tags"]
ITEM_DETAIL_KEYS = [*ITEM_KEYS, "merged_into_item", "merged_items", "requests", "history"]
REQUEST_KEYS = ["id", "project", "title", "text", "text_max", "status", "items", "run", "current_run",
                "waiting_for_reply", "can_stop", "issue_keys", "issues", "error", "by", "created", "updated", "team", "team_changes",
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
                 "backlog/items/{item_id}/done/", "backlog/tags/", "backlog/tags/{name}/", "backlog/tags/{name}/merge/",
                 "backlog/requests/", "backlog/requests/prompt/", "backlog/requests/{request_id}/", "backlog/requests/{request_id}/plan/",
                 "backlog/requests/{request_id}/discard/", "backlog/requests/{request_id}/stop/"):
        assert f"/api/v1/projects/{{slug}}/{path}" in paths, path
