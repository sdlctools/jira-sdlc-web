"""JSW-76: the epic in the app — Jira's Epic, the app's own things linked to it, its page with done and left, the Epics
list, a new Epic made in Jira, and links that flow down from an idea to its items, from items to their request, and from
a request to its assigner.

A fake ``jira.sh`` logs its calls (``$HOME/jira-log``, one JSON list per call) and answers ``issue create`` (prints
``APP-71``), the read back (``raw GET /search/jql…`` and ``/issue/APP-71?expand=changelog``) and ``issue view`` (the
epic with a description). ``$HOME/jira-refuse`` makes every call fail with its text, exit 4.
"""

import json
from pathlib import Path

import pytest
from rest_framework.test import APIClient

from core import backlog, epics, ideas, setup_runs
from core.jira_sync import upsert
from core.models import BacklogItem, EpicLink, Event, Idea, IdeaQuestion, JiraIssue, Job, MachineAnswer, Story
from core.tests.test_agents import client, lead_for, token_for
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

EPIC, OTHER_EPIC = "APP-70", "APP-80"
LIST = "/api/v1/projects/app/epics/"
PAGE = f"/api/v1/epics/{EPIC}/"
LINKS = f"{PAGE}links/"

FAKE_JIRA = r"""#!/usr/bin/env bash
exec python3 - "$@" <<'PY'
import json, os, sys
home = os.environ["HOME"]
args = sys.argv[1:]
with open(os.path.join(home, "jira-log"), "a") as log:
    log.write(json.dumps(args) + "\n")
refuse = os.path.join(home, "jira-refuse")
if os.path.exists(refuse):
    sys.stderr.write(open(refuse).read())
    sys.exit(4)
cmd = args[2:]
if cmd[:2] == ["issue", "create"]:
    print("APP-71")
elif cmd[:2] == ["raw", "GET"] and cmd[2].startswith("/search/jql"):
    print(json.dumps({"issues": [{"key": "APP-71", "fields": {
        "summary": "Teams", "issuetype": {"name": "Epic"},
        "status": {"name": "To Do", "statusCategory": {"key": "new"}}}}]}))
elif cmd[:2] == ["raw", "GET"]:
    print(json.dumps({"key": "APP-71", "changelog": {"histories": []}}))
elif cmd[:2] == ["issue", "view"]:
    print(json.dumps({"key": cmd[2], "fields": {"summary": "Asks and decisions", "status": {"name": "In Progress"},
        "description": {"type": "doc", "version": 1, "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": "Everything about asks."}]}]}}}))
sys.exit(0)
PY
"""


@pytest.fixture
def jira(tmp_path, settings, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    script = tmp_path / "fake-jira.sh"
    script.write_text(FAKE_JIRA)
    script.chmod(0o755)
    settings.JSW_JIRA_SH = script
    return home


def _calls(home: Path) -> list[list[str]]:
    log = home / "jira-log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _issue(proj, key, *, type="Task", status="To Do", category="new", parent="", summary=""):
    return JiraIssue.objects.create(project=proj, key=key, type=type, status=status, status_category=category,
                                    parent_key=parent, summary=summary or key)


@pytest.fixture
def epic(project):  # noqa: F811
    _issue(project, EPIC, type="Epic", status="In Progress", category="indeterminate", summary="Asks and decisions")
    _issue(project, OTHER_EPIC, type="Epic", summary="Teams")
    return project


def _types() -> list[str]:
    return list(Event.objects.filter(type__startswith="epic.").order_by("id").values_list("type", flat=True))


# --- the read model -----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_jira_sync_keeps_each_issues_status_category(project):  # noqa: F811
    for key, cat in (("APP-1", "done"), ("APP-2", "indeterminate")):
        upsert(project, {"key": key, "fields": {"status": {"name": "Shipped", "statusCategory": {"key": cat}}}}, [])
    upsert(project, {"key": "APP-3", "fields": {"status": {"name": "Odd"}}}, [])
    assert dict(JiraIssue.objects.values_list("key", "status_category")) == {
        "APP-1": "done", "APP-2": "indeterminate", "APP-3": ""}


# --- the page: done and left --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_page_has_every_kind_with_its_progress_and_the_epics_done_and_left(epic, staff):  # noqa: F811
    proj = epic
    _issue(proj, "APP-1", parent=EPIC, status="Done", category="done")
    _issue(proj, "APP-2", parent=EPIC, status="In Progress", category="indeterminate")
    _issue(proj, "APP-3", parent=EPIC, category="")  # not read since its category came in
    _issue(proj, "APP-4", type="Story", parent=EPIC, status="In Progress", category="indeterminate")
    _issue(proj, "APP-5", type="Sub-task", parent="APP-4", status="Done", category="done")
    _issue(proj, "APP-6", type="Sub-task", parent="APP-4")
    MachineAnswer.objects.create(project=proj, issue_key="APP-4", kind="story", state="collecting")  # JSW-92: the machine's
    Story.objects.create(project=proj, issue_key="APP-4", plan={"state": "collecting", "features": [
        {"key": "APP-5", "state": "merged"}, {"key": "APP-6", "state": "ready"}]})
    _issue(proj, "APP-9", parent=OTHER_EPIC)  # another epic's
    # Ideas: promoted (done), parked (left), dropped (done); questions open (left) and answered (done).
    shaped = ideas.add(proj, {"title": "Shaped"}, by="s")
    parked = ideas.set_status(ideas.add(proj, {"title": "Parked"}, by="s"), "parked", by="s")
    dropped = ideas.set_status(ideas.add(proj, {"title": "Dropped"}, by="s"), "dropped", by="s", reason="no")
    q1 = ideas.add_question(shaped, text="Which board?", by="s")
    ideas.add_question(shaped, text="Who answers?", by="s")
    ideas.answer(q1, answer="The analysis board", by="s")
    ideas.withdraw(ideas.add_question(parked, text="Gone", by="s"), by="s")
    # Items: rejected (done), planned with its issue done (done), planned with one left (left), new (left).
    rejected = backlog.reject(backlog.add(proj, {"title": "Rejected"}, by="s"), reason="dup", by="s")
    done_item = backlog.add(proj, {"title": "Planned, done"}, by="s")
    BacklogItem.objects.filter(pk=done_item.pk).update(status="planned", issue_keys=["APP-1"])
    left_item = backlog.add(proj, {"title": "Planned, left"}, by="s")
    BacklogItem.objects.filter(pk=left_item.pk).update(status="planned", issue_keys=["APP-1", "APP-2"])
    new_item = backlog.add(proj, {"title": "New"}, by="s")
    # A request: draft (left); a job: cancelled (done), running (left).
    req = backlog.make_request(proj, [backlog.triage(backlog.add(proj, {"title": "T"}, by="s"), by="s").pk],
                               title="Request", by="s")
    cancelled = Job.objects.create(project=proj, title="Review 02", drive="fresh", state="cancelled", by="s")
    running = Job.objects.create(project=proj, title="Audit", drive="fresh", state="running", by="s")
    for kind, target in [("idea", shaped.pk), ("idea", parked.pk), ("idea", dropped.pk), ("item", rejected.pk),
                         ("item", done_item.pk), ("item", left_item.pk), ("item", new_item.pk),
                         ("request", req.pk), ("job", cancelled.pk), ("job", running.pk),
                         ("ref", "backlog/investigations/decisions-view/01-design.md")]:
        assert staff.post(LINKS, {"kind": kind, "target": target}, format="json").status_code == 201

    page = APIClient().get(PAGE).json()  # anyone reads it
    assert (page["key"], page["summary"], page["status"], page["progress"]) == (
        EPIC, "Asks and decisions", "In Progress", "left")
    assert [(r["key"], r["progress"], r["story"]) for r in page["issues"]] == [
        ("APP-1", "done", False), ("APP-2", "left", False), ("APP-3", "unknown", False), ("APP-4", "left", True)]
    story = page["issues"][3]
    assert story["story_state"] == "collecting"
    assert [(f["key"], f["progress"], f["state"]) for f in story["features"]] == [
        ("APP-5", "done", "merged"), ("APP-6", "left", "ready")]
    assert [(r["title"], r["status"], r["progress"]) for r in page["ideas"]] == [
        ("Shaped", "seed", "left"), ("Parked", "parked", "left"), ("Dropped", "dropped", "done")]
    assert page["ideas"][0]["open_questions"] == [{"number": 2, "text": "Who answers?"}]
    assert page["ideas"][0]["answered_questions"] == 1
    assert [(r["title"], r["progress"]) for r in page["items"]] == [
        ("Rejected", "done"), ("Planned, done", "done"), ("Planned, left", "left"), ("New", "left")]
    assert page["items"][2]["issues"][1]["key"] == "APP-2"
    assert [(r["title"], r["progress"]) for r in page["requests"]] == [("Request", "left")]
    assert [(r["title"], r["state"], r["progress"]) for r in page["jobs"]] == [
        ("Review 02", "cancelled", "done"), ("Audit", "running", "left")]
    assert [r["ref"] for r in page["refs"]] == ["backlog/investigations/decisions-view/01-design.md"]
    z = {"done": 0, "left": 0, "unknown": 0}
    assert page["counts"] == {
        "issues": {**z, "done": 1, "left": 2, "unknown": 1}, "ideas": {**z, "done": 1, "left": 2},
        "decisions": {**z, "done": 1, "left": 1}, "items": {**z, "done": 2, "left": 2},
        "requests": {**z, "left": 1}, "jobs": {**z, "done": 1, "left": 1}}
    assert page["total"] == {"done": 6, "left": 9, "unknown": 1}

    # The list: every Epic of the project, newest first, with its done and left.
    listed = APIClient().get(LIST).json()
    assert listed["count"] == 2
    row = next(r for r in listed["epics"] if r["key"] == EPIC)
    assert (row["total"], row["issues"], row["links"]) == ({"done": 6, "left": 9, "unknown": 0 + 1}, 4, 11)
    assert next(r for r in listed["epics"] if r["key"] == OTHER_EPIC)["total"] == {"done": 0, "left": 1, "unknown": 0}


@pytest.mark.django_db
def test_a_request_is_done_planned_with_its_issues_done_or_failed_or_discarded(epic):
    proj = epic
    _issue(proj, "APP-1", status="Done", category="done")
    _issue(proj, "APP-2", category="")
    req = backlog.BacklogRequest.objects.create(project=proj, title="R", by="s", status="planned",
                                                issue_keys=["APP-1"])
    assert epics.request_progress(req, {"APP-1": "done"}) == "done"
    req.issue_keys = ["APP-1", "APP-2"]
    assert epics.request_progress(req, {"APP-1": "done", "APP-2": ""}) == "unknown"
    req.issue_keys = []
    assert epics.request_progress(req, {}) == "left"  # planned, nothing planned: nothing is done
    for status in ("failed", "discarded"):
        req.status = status
        assert epics.request_progress(req, {}) == "done"
    req.status = "planning"
    assert epics.request_progress(req, {}) == "left"


# --- links ----------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_link_and_an_unlink_are_events_a_thing_moves_and_a_ref_may_be_on_several(epic, staff):  # noqa: F811
    idea = ideas.add(epic, {"title": "An idea"}, by="s")
    r = staff.post(LINKS, {"kind": "idea", "target": idea.pk}, format="json")
    assert r.status_code == 201 and [i["id"] for i in r.json()["ideas"]] == [idea.pk]
    assert ideas.idea_payload(idea)["epic"] == {"key": EPIC, "summary": "Asks and decisions"}
    linked = Event.objects.get(type="epic.linked")
    assert linked.payload == {"key": EPIC, "kind": "idea", "target": str(idea.pk), "by": "s"}
    assert (linked.issue_key, linked.project_id, linked.subject_type) == (EPIC, epic.pk, "EpicLink")
    # Twice on one epic: refused; on another: it moves.
    r = staff.post(LINKS, {"kind": "idea", "target": str(idea.pk)}, format="json")
    assert (r.status_code, r.json()) == (409, {"error": f"idea {idea.pk} is on {EPIC} already"})
    assert staff.post(f"/api/v1/epics/{OTHER_EPIC}/links/", {"kind": "idea", "target": idea.pk},
                      format="json").status_code == 201
    assert Event.objects.filter(type="epic.linked").last().payload["moved_from"] == EPIC
    assert list(EpicLink.objects.values_list("epic_key", "kind")) == [(OTHER_EPIC, "idea")]
    # A ref may be on both.
    for key in (EPIC, OTHER_EPIC):
        assert staff.post(f"/api/v1/epics/{key}/links/", {"kind": "ref", "target": "https://example.com/doc"},
                          format="json").status_code == 201
    # Unlink: 200 and the page; again: 404.
    r = staff.post(LINKS, {"kind": "ref", "target": "https://example.com/doc", "op": "remove"}, format="json")
    assert r.status_code == 200 and r.json()["refs"] == []
    assert Event.objects.filter(type="epic.unlinked").get().payload["target"] == "https://example.com/doc"
    r = staff.post(LINKS, {"kind": "ref", "target": "https://example.com/doc", "op": "remove"}, format="json")
    assert r.status_code == 404
    assert _types() == ["epic.linked", "epic.linked", "epic.linked", "epic.linked", "epic.unlinked"]


@pytest.mark.django_db
def test_a_bad_link_is_refused_and_emits_nothing(epic, staff, tmp_path):  # noqa: F811
    from core.models import Project

    other = Project.objects.create(slug="other", name="Other", repo_path=str(tmp_path), jira_key="OTH")
    elsewhere = backlog.add(other, {"title": "Not ours"}, by="s")
    _issue(epic, "APP-1")
    cases = [
        (LINKS, {"kind": "doc", "target": "x"}, 400, "kind must be one of idea, item, request, job, ref"),
        (LINKS, {"kind": "item", "target": elsewhere.pk}, 400, f"no item {elsewhere.pk} in this project"),
        (LINKS, {"kind": "item", "target": "one"}, 400, "a item's link names its id"),
        (LINKS, {"kind": "ref", "target": " "}, 400, "say the ref"),
        (LINKS, {"kind": "ref", "target": "x", "op": "move"}, 400, "body: {kind, target, op: add|remove}"),
        ("/api/v1/epics/APP-1/links/", {"kind": "ref", "target": "x"}, 404, epics.not_an_epic("APP-1")),
    ]
    for url, body, status, error in cases:
        r = staff.post(url, body, format="json")
        assert (r.status_code, r.json()) == (status, {"error": error}), body
    assert APIClient().get("/api/v1/epics/APP-1/").status_code == 404
    assert _types() == []


@pytest.mark.django_db
def test_links_are_the_users_and_the_leads_never_a_managers_or_nobodys(epic, staff):  # noqa: F811
    body = {"kind": "ref", "target": "docs/x.md"}
    assert APIClient().post(LINKS, body, format="json").status_code == 403
    manager, _ = token_for("manager", scopes=("read", "run", "answer"))
    assert client(manager).post(LINKS, body, format="json").status_code == 403
    lead, session = lead_for()
    assert lead.post(LINKS, body, format="json").status_code == 201
    assert Event.objects.get(type="epic.linked").payload["by"].startswith(f"{session.label} for ")
    assert APIClient().post(LIST, {"summary": "x"}, format="json").status_code == 403


# --- links flow down ------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_epics_idea_promotes_into_its_items_and_their_request_takes_the_epic_to_the_assigner(epic, staff):  # noqa: F811
    idea = ideas.add(epic, {"title": "Asks"}, by="s")
    epics.link(epic, EPIC, "idea", idea.pk, by="s")
    _, made = ideas.promote(idea, [{"title": "One"}, {"title": "Two"}], by="s")
    assert [epics.epic_key_of(epic.pk, "item", i.pk) for i in made] == [EPIC, EPIC]
    assert Event.objects.filter(type="epic.linked").last().payload["via"] == f"idea:{idea.pk}"
    assert backlog.item_payload(made[0])["epic"] == {"key": EPIC, "summary": "Asks and decisions"}
    # A request of items that share the epic is on it; its assigner reads "Epic: <KEY>" first.
    req = backlog.make_request(epic, [backlog.triage(i, by="s").pk for i in made], title="R", by="s")
    assert backlog.request_payload(req)["epic"]["key"] == EPIC
    planned = staff.post(f"/api/v1/projects/app/backlog/requests/{req.pk}/plan/", {}, format="json").json()
    run = setup_runs.Run.objects.get(pk=planned["run"])
    assert run.note.startswith(f"backlog-request={req.pk}\nEpic: {EPIC}\n\n## One")  # the request named first (JSW-128)
    assert req.text.startswith("## One")  # the request's own text is unchanged


@pytest.mark.django_db
def test_items_on_two_epics_make_a_request_on_none_and_a_thing_on_an_epic_keeps_it(epic):
    a, b, c = (backlog.triage(backlog.add(epic, {"title": t}, by="s"), by="s") for t in "abc")
    epics.link(epic, EPIC, "item", a.pk, by="s")
    epics.link(epic, OTHER_EPIC, "item", b.pk, by="s")
    req = backlog.make_request(epic, [a.pk, b.pk], title="R", by="s")
    assert backlog.request_payload(req)["epic"] is None
    req2 = backlog.make_request(epic, [c.pk], title="R2", by="s")  # none has one: none
    assert backlog.request_payload(req2)["epic"] is None
    # An idea's promotion doesn't move an item already on an epic: follow leaves it.
    idea = ideas.add(epic, {"title": "I"}, by="s")
    epics.link(epic, EPIC, "idea", idea.pk, by="s")
    assert epics.follow(epic, "item", b.pk, EPIC, by="s", via="test") is None
    assert epics.epic_key_of(epic.pk, "item", b.pk) == OTHER_EPIC


# --- a new epic, the epic as Jira holds it ---------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_new_epic_is_made_in_jira_as_the_assigner_and_read_back(epic, staff, jira):  # noqa: F811
    r = staff.post(LIST, {"summary": "Teams", "description": "The **teams** topic."}, format="json")
    assert r.status_code == 201, r.json()
    assert (r.json()["key"], r.json()["read"], r.json()["epic"]["summary"]) == ("APP-71", True, "Teams")
    create = _calls(jira)[0]
    assert create[:2] == ["--role", "assigner"]
    assert create[2:10] == ["issue", "create", "--project", "APP", "--type", "Epic", "--summary", "Teams"]
    assert create[10] == "--adf-file"
    assert JiraIssue.objects.get(key="APP-71").type == "Epic"
    made = Event.objects.get(type="epic.created")
    assert made.payload == {"key": "APP-71", "summary": "Teams", "by": "s", "read": True}
    assert made.issue_key == "APP-71"
    # Refusals: no summary; Jira's failure, with its reason.
    assert staff.post(LIST, {"summary": ""}, format="json").json() == {"error": "say the summary"}
    (jira / "jira-refuse").write_text("jira: HTTP 400 — validation\n")
    r = staff.post(LIST, {"summary": "Jobs"}, format="json")
    assert r.status_code == 404 and "HTTP 400" in r.json()["error"]


@pytest.mark.django_db
def test_an_instance_makes_no_epic(epic, staff, jira, monkeypatch):  # noqa: F811
    monkeypatch.setattr("core.instance_guard.instance", lambda: 7)
    r = staff.post(LIST, {"summary": "Teams"}, format="json")
    assert r.status_code == 403 and _calls(jira) == []


@pytest.mark.django_db
def test_the_epic_as_jira_holds_it_is_read_live_with_its_description(epic, jira):
    r = APIClient().get(f"{PAGE}jira/")
    assert r.status_code == 200
    assert r.json()["description"] == "Everything about asks."
    assert _calls(jira)[0][2:5] == ["issue", "view", EPIC]


# --- the shapes -----------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_item_idea_request_and_job_say_their_epic(epic):
    item = backlog.add(epic, {"title": "I"}, by="s")
    idea = ideas.add(epic, {"title": "D"}, by="s")
    job = Job.objects.create(project=epic, title="J", drive="fresh", by="s")
    for kind, pk in (("item", item.pk), ("idea", idea.pk), ("job", job.pk)):
        epics.link(epic, EPIC, kind, pk, by="s")
    from core import jobs

    brief = {"key": EPIC, "summary": "Asks and decisions"}
    assert backlog.item_payload(item)["epic"] == brief
    assert ideas.row(Idea.objects.get(pk=idea.pk))["epic"] == brief
    assert jobs.payload(job)["epic"] == brief
    assert IdeaQuestion.objects.count() == 0


@pytest.mark.django_db
def test_the_epics_are_in_the_openapi_schema(epic):
    paths = APIClient().get("/api/schema/?format=json").json()["paths"]
    for path in ("/api/v1/projects/{slug}/epics/", "/api/v1/epics/{key}/", "/api/v1/epics/{key}/jira/",
                 "/api/v1/epics/{key}/links/"):
        assert path in paths, path
