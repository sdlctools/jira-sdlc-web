"""JSW-17: review, edit and approve the issues an assigner run created, through the plugin's jira.sh."""

import json

import pytest
from rest_framework.test import APIClient

from core.adf_markdown import to_adf
from core.issue_review import approval_of
from core.models import Event, JiraIssue, Run
from core.setup_runs import queue_executor
from core.tests.test_agents import away, client, lead_for, token_for
from core.tests.test_executor_runs import instance  # noqa: F401 - fixture
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

DESCRIPTION = {"type": "doc", "version": 1, "content": [
    {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Goal"}]},
    {"type": "paragraph", "content": [{"type": "text", "text": "Filter "}, {"type": "text", "text": "blunders", "marks": [{"type": "strong"}]}]},
    {"type": "table", "content": []},
]}
MARKDOWN = '## Goal\n\nFilter **blunders**\n\n```adf\n{"type": "table", "content": []}\n```'
URL = "/api/v1/projects/app/issues/APP-12/review/"


@pytest.fixture
def jira(tmp_path, settings):
    """A jira.sh stand-in over a state file (the issue and its comments): it logs each call (cwd, role,
    args, and the --adf-file / --body-file it was given); ``fail`` makes a verb exit with a code."""
    state = tmp_path / "jira-state.json"
    state.write_text(json.dumps({"summary": "Blunder filter", "description": DESCRIPTION, "comments": [], "fail": {}}))
    log = tmp_path / "jira-calls.jsonl"
    script = tmp_path / "jira.sh"
    script.write_text(f"""#!/usr/bin/env bash
exec python3 - "$@" <<'PY'
import json, os, sys
state_path, log_path = {str(state)!r}, {str(log)!r}
s = json.load(open(state_path))
args = sys.argv[1:]
role, rest = args[1], args[2:]
entry = {{"cwd": os.getcwd(), "role": role, "args": rest}}
for flag in ("--adf-file", "--body-file"):
    if flag in rest:
        entry[flag] = open(rest[rest.index(flag) + 1]).read()
open(log_path, "a").write(json.dumps(entry) + "\\n")
verb = " ".join(rest[:2]) if rest[1] != "comment" else " ".join(rest[:3])
if verb in s["fail"]:
    print("jira: HTTP 400 — validation — bad body: " + verb, file=sys.stderr)
    sys.exit(s["fail"][verb])
key = rest[2] if rest[1] != "comment" else rest[3]
if verb == "issue view":
    print(json.dumps({{"key": key, "fields": {{"summary": s["summary"], "description": s["description"],
        "status": {{"name": "To Do"}}, "issuetype": {{"name": "Story"}}, "updated": "2026-11-26T20:00:00.000+0200"}}}}))
elif verb == "issue comment list":
    print(json.dumps({{"comments": s["comments"]}}))
elif verb == "issue edit":
    if "--summary" in rest:
        s["summary"] = rest[rest.index("--summary") + 1]
    if "--adf-file" in rest:
        s["description"] = json.load(open(rest[rest.index("--adf-file") + 1]))
elif verb == "issue comment add":
    text = open(rest[rest.index("--body-file") + 1]).read()
    s["comments"].append({{"id": str(len(s["comments"]) + 1), "author": {{"displayName": "Assigner"}},
        "created": "2026-11-26T21:00:00.000+0200",
        "body": {{"type": "doc", "version": 1, "content": [{{"type": "paragraph", "content": [{{"type": "text", "text": ln}}]}}
                 for ln in text.splitlines() if ln]}}}})
json.dump(s, open(state_path, "w"))
PY
""")
    settings.JSW_JIRA_SH = script
    settings.JSW_JIRA_ROLE = "executor"
    settings.JSW_REVIEW_ROLE = "assigner"

    class Fake:
        def calls(self):
            return [json.loads(ln) for ln in log.read_text().splitlines()] if log.exists() else []

        def state(self):
            return json.loads(state.read_text())

        def set(self, **values):
            s = self.state()
            s.update(values)
            state.write_text(json.dumps(s))

    return Fake()


@pytest.fixture
def assigned(project):  # noqa: F811
    return Run.objects.create(project=project, kind="assigner", status="done", requested_by="s", note="Plan it.",
                              issue_keys=["APP-12", "APP-13"])


@pytest.mark.django_db
def test_an_issue_an_assigner_run_created_is_read_from_jira_with_its_description_as_markdown(project, jira, assigned):  # noqa: F811
    project.jira_url = "app.atlassian.net"
    project.save()
    got = APIClient().get(URL)
    assert got.status_code == 200
    assert got.json() == {
        "key": "APP-12", "url": "https://app.atlassian.net/browse/APP-12", "summary": "Blunder filter",
        "description": MARKDOWN, "kept": ["table"], "status": "To Do", "type": "Story",
        "updated": "2026-11-26T20:00:00.000+0200", "approval": None, "roles": {"read": "executor", "write": "assigner"},
        "read_only": "",  # the main app (JSW-29)
    }
    calls = jira.calls()
    assert [c["args"][:2] + c["args"][2:3] for c in calls] == [["issue", "view", "APP-12"], ["issue", "comment", "list"]]
    assert {(c["cwd"], c["role"]) for c in calls} == {(project.repo_path, "executor")}
    # The instances tab knows which issues have a review screen.
    assert APIClient().get("/api/v1/projects/app/instances/").json()["reviewable"] == ["APP-12", "APP-13"]


@pytest.mark.django_db
def test_only_the_issues_an_assigner_run_created_can_be_reviewed(project, jira, assigned):  # noqa: F811
    got = APIClient().get("/api/v1/projects/app/issues/APP-99/review/")
    assert (got.status_code, got.json()["reason"]) == (404, "not_reviewable")
    assert "wasn't created by an assigner run" in got.json()["error"]
    assert APIClient().get("/api/v1/projects/app/issues/not-a-key/review/").status_code == 400
    assert jira.calls() == []


@pytest.mark.django_db
def test_an_issue_a_convert_run_made_is_reviewed_and_approved_as_an_assigners(project, jira, staff):  # noqa: F811
    """A playground converted to its issue (JSW-123): its convert run is the run that made it, so the review screen
    reads it, the Description tab shows, and it can be approved (review run 646: 404, "wasn't created by an assigner
    run"). A convert run that converted nothing makes nothing reviewable."""
    Run.objects.create(project=project, kind="convert", status="done", outcome="not_converted", requested_by="s")
    assert APIClient().get(URL).status_code == 404
    Run.objects.create(project=project, kind="convert", status="done", outcome="converted", requested_by="s",
                       issue_key="APP-12", issue_keys=["APP-12"])
    assert APIClient().get(URL).status_code == 200
    assert APIClient().get("/api/v1/projects/app/instances/").json()["reviewable"] == ["APP-12"]
    got = staff.post(URL + "approve/")
    assert got.status_code == 201 and got.json()["approval"]["by"] == "s"
    assert Event.objects.get(type="issue.approved").payload["key"] == "APP-12"


@pytest.mark.django_db
def test_staff_edit_the_summary_only_what_changed_goes_to_jira_as_the_assigner(project, jira, assigned, staff):  # noqa: F811
    assert APIClient().patch(URL, {"summary": "x", "base": {}}, format="json").status_code == 403
    base = {"summary": "Blunder filter", "description": MARKDOWN}
    got = staff.patch(URL, {"summary": "  Blunder and mistake filter ", "description": MARKDOWN, "base": base}, format="json")
    assert got.status_code == 200
    assert got.json()["summary"] == "Blunder and mistake filter"  # read back from Jira
    edit = [c for c in jira.calls() if c["args"][1] == "edit"]
    assert len(edit) == 1
    assert (edit[0]["role"], edit[0]["args"]) == ("assigner", ["issue", "edit", "APP-12", "--summary", "Blunder and mistake filter"])
    assert jira.state()["description"] == DESCRIPTION  # unchanged: not sent
    event = Event.objects.get(type="issue.edited")
    assert event.payload == {"key": "APP-12", "fields": ["summary"], "by": "s"}


@pytest.mark.django_db
def test_an_edited_description_goes_to_jira_as_adf_and_its_kept_blocks_survive(project, jira, assigned, staff):  # noqa: F811
    edited = MARKDOWN.replace("Filter **blunders**", "Filter *blunders* and [mistakes](https://x.test)\n\n- one\n- two")
    got = staff.patch(URL, {"description": edited, "base": {"summary": "Blunder filter", "description": MARKDOWN}}, format="json")
    assert got.status_code == 200
    edit = [c for c in jira.calls() if c["args"][1] == "edit"][0]
    assert "--summary" not in edit["args"]
    assert json.loads(edit["--adf-file"]) == to_adf(edited)
    saved = jira.state()["description"]["content"]
    assert saved[-1] == {"type": "table", "content": []}  # the table, as it was
    assert saved[1]["content"][-1] == {"type": "text", "text": "mistakes", "marks": [{"type": "link", "attrs": {"href": "https://x.test"}}]}
    assert got.json()["description"] == edited


@pytest.mark.django_db
def test_nothing_changed_sends_nothing(project, jira, assigned, staff):  # noqa: F811
    base = {"summary": "Blunder filter", "description": MARKDOWN}
    got = staff.patch(URL, {"summary": "Blunder filter", "description": MARKDOWN + "\n\n", "base": base}, format="json")
    assert got.status_code == 200
    assert [c for c in jira.calls() if c["args"][1] == "edit"] == []
    assert not Event.objects.filter(type="issue.edited").exists()


@pytest.mark.django_db
def test_an_edit_jira_changed_under_is_refused_not_overwritten(project, jira, assigned, staff):  # noqa: F811
    jira.set(summary="Renamed in Jira")
    got = staff.patch(URL, {"summary": "Mine", "base": {"summary": "Blunder filter", "description": MARKDOWN}}, format="json")
    assert (got.status_code, got.json()["reason"]) == (409, "changed")
    assert "summary changed in Jira" in got.json()["error"]
    assert jira.state()["summary"] == "Renamed in Jira"
    # The description is untouched there, so an edit of it alone goes through.
    ok = staff.patch(URL, {"description": "New", "base": {"summary": "Blunder filter", "description": MARKDOWN}}, format="json")
    assert ok.status_code == 200


@pytest.mark.django_db
@pytest.mark.parametrize("body, reason, words", [
    ({"summary": "  ", "base": {}}, "invalid", "can't be empty"),
    ({"summary": "a\nb", "base": {}}, "invalid", "one line"),
    ({"summary": "x" * 256, "base": {}}, "invalid", "longer than 255"),
    ({"description": "```adf\n{oops\n```", "base": {}}, "markdown", "line 1: the ```adf block isn't valid JSON"),
    ({"base": {}}, "invalid", "say what to change"),
    ({"summary": "ok"}, "invalid", "base must be"),
])
def test_an_edit_that_cant_be_saved_says_why(project, jira, assigned, staff, body, reason, words):  # noqa: F811
    got = staff.patch(URL, body, format="json")
    assert (got.status_code, got.json()["reason"]) == (400, reason)
    assert words in got.json()["error"]
    assert [c for c in jira.calls() if c["args"][1] == "edit"] == []


@pytest.mark.django_db
@pytest.mark.parametrize("verb, code, status, reason", [
    ("issue view", 4, 404, "not_found"), ("issue view", 3, 502, "auth"), ("issue edit", 5, 400, "validation"),
    ("issue edit", 6, 403, "forbidden"), ("issue edit", 7, 502, "jira"),
])
def test_jiras_refusals_come_back_with_their_reason(project, jira, assigned, staff, verb, code, status, reason):  # noqa: F811
    jira.set(fail={verb: code})
    got = staff.patch(URL, {"summary": "New", "base": {"summary": "Blunder filter", "description": MARKDOWN}}, format="json")
    assert (got.status_code, got.json()["reason"]) == (status, reason)
    assert f"jira.sh {verb} as" in got.json()["error"] and "validation — bad body" in got.json()["error"]


@pytest.mark.django_db
def test_approving_posts_the_marker_comment_once_and_reads_it_back(project, jira, assigned, staff):  # noqa: F811
    assert APIClient().post(URL + "approve/").status_code == 403
    got = staff.post(URL + "approve/")
    assert got.status_code == 201
    approval = got.json()["approval"]
    assert (approval["by"], approval["author"], approval["comment_id"]) == ("s", "Assigner", "1")
    assert approval["at"].endswith("Z")
    posted = [c for c in jira.calls() if c["args"][:3] == ["issue", "comment", "add"]]
    assert len(posted) == 1 and posted[0]["role"] == "assigner"
    first, second = posted[0]["--body-file"].splitlines()
    assert first == f"Issue approved by s at {approval['at']} (jira-sdlc-web)."
    assert "information only" in second
    assert Event.objects.get(type="issue.approved").payload == {"key": "APP-12", "by": "s", "at": approval["at"]}
    # Approved already: nothing more is posted.
    again = staff.post(URL + "approve/")
    assert again.status_code == 200 and again.json()["approval"] == approval
    assert len([c for c in jira.calls() if c["args"][:3] == ["issue", "comment", "add"]]) == 1


@pytest.mark.django_db
def test_an_epic_is_never_approved(project, jira, assigned, staff):  # noqa: F811
    """JSW-96: an Epic groups work and has no branch: approving one is refused before Jira is asked."""
    JiraIssue.objects.create(project=project, key="APP-12", summary="A topic", type="Epic")
    got = staff.post(URL + "approve/")
    assert (got.status_code, got.json()["reason"]) == (409, "epic")
    assert "APP-12 is an Epic" in got.json()["error"]
    assert [c for c in jira.calls() if c["args"][:3] == ["issue", "comment", "add"]] == []
    assert not Event.objects.filter(type="issue.approved").exists()


@pytest.mark.django_db
def test_a_leads_approval_under_its_away_box_is_read_back_under_the_leads_name(project, jira, assigned, staff):  # noqa: F811
    """JSW-55: the lead's name has spaces (``lead-1 for s``). The marker must read it back whole, not fall back to
    the comment's Jira author (the review role's account): the review screen and the Instances row both show
    ``approval.by`` from this read."""
    lead, _ = lead_for(label="lead-1")
    refused = lead.post(URL + "approve/")
    assert refused.status_code == 403 and '"Approve an issue" box' in refused.json()["error"]
    assert [c for c in jira.calls() if c["args"][:3] == ["issue", "comment", "add"]] == []
    away(True, ["approve"])
    got = lead.post(URL + "approve/")
    assert got.status_code == 201, got.json()
    approval = got.json()["approval"]
    assert (approval["by"], approval["author"]) == ("lead-1 for s", "Assigner")
    posted = [c for c in jira.calls() if c["args"][:3] == ["issue", "comment", "add"]]
    assert posted[0]["--body-file"].splitlines()[0] == f"Issue approved by lead-1 for s at {approval['at']} (jira-sdlc-web)."
    # What the review screen and the Instances row read (GET …/review/), by anyone: the lead, never the Jira author.
    for reader in (staff, APIClient(), lead):
        assert reader.get(URL).json()["approval"] == approval
    assert Event.objects.get(type="issue.approved").payload == {"key": "APP-12", "by": "lead-1 for s", "at": approval["at"]}
    used = Event.objects.get(type="agent.away_used")
    assert (used.payload["box"], used.payload["key"], used.payload["by"]) == ("approve", "APP-12", "lead-1 for s")
    # Approved already: the lead's second ask posts nothing, and a manager's is refused as ever.
    assert lead.post(URL + "approve/").status_code == 200
    assert len([c for c in jira.calls() if c["args"][:3] == ["issue", "comment", "add"]]) == 1
    manager, _ = token_for(label="mgr")
    assert client(manager).post(URL + "approve/").json() == {"error": "mgr can't approve an issue: that is the user's"}


def test_a_hand_written_approval_counts_and_the_latest_wins():
    def comment(cid, text, who="Val"):
        return {"id": cid, "author": {"displayName": who}, "created": f"2026-11-2{cid}T10:00:00.000+0200",
                "body": {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}}

    assert approval_of([comment("1", "Assignment report"), comment("2", "Not approved: Issue approved later")]) is None
    assert approval_of([comment("1", "Issue approved, looks good")]) == {
        "by": "Val", "at": "2026-11-21T10:00:00.000+0200", "author": "Val", "comment_id": "1"}
    assert approval_of([comment("1", "Issue approved by a at 2026-11-20T10:00:00Z"),
                        comment("2", "Issue approved by b at 2026-11-22T09:30:00Z (jira-sdlc-web).", who="Assigner")]) == {
        "by": "b", "at": "2026-11-22T09:30:00Z", "author": "Assigner", "comment_id": "2"}
    # A name is everything up to " at <UTC time>": an agent's has spaces (JSW-55), and may hold " at " itself.
    for name in ("lead-3 for admin", "manager-2 for admin", "Val K", "val at home"):
        for tail in ("", " (jira-sdlc-web)."):
            assert approval_of([comment("1", f"Issue approved by {name} at 2026-11-22T09:30Z{tail}", who="Assigner")]) == {
                "by": name, "at": "2026-11-22T09:30Z", "author": "Assigner", "comment_id": "1"}, (name, tail)
    # Not the marker's form (no time): the comment's author and time, as before.
    assert approval_of([comment("1", "Issue approved by lead-3 for admin, I think", who="Assigner")])["by"] == "Assigner"


@pytest.mark.django_db
def test_approval_gates_nothing_the_executor_runs_on_an_unapproved_issue(project, instance, jira, staff):  # noqa: F811
    Run.objects.create(project=project, kind="assigner", status="done", issue_keys=["APP-7"])
    assert approval_of(jira.state()["comments"]) is None
    run = queue_executor(instance, by="s")
    assert (run.kind, run.issue_key) == ("executor", "APP-7")
    assert jira.calls() == []  # nobody asked Jira whether it was approved
