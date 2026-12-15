"""JSW-111: which agent session a run is for, and that session's own runs (``GET agent/runs/``, ``jsw wait --mine``).

A run is linked to the agent session whose token queued it, on every path that queues one for a request (``jsw run``,
the assigner, a backlog request's plan, a story's start), and a run queued on its behalf inherits it: a revision or a
resume of one of its runs (the user's, or one waiting for the reset), and the QA run its executor's report asked for.
A staff session's runs, and the app's own, are no session's. The list answers the calling session's runs only; a
lead's are the seat's, every lead session's (JSW-115).
"""

from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from core import backlog, qa
from core.models import Event, Run
from core.setup_runs import queue_executor, queue_resume, queue_revision
from core.tests.test_agents import client, lead_for, token_for
from core.tests.test_backlog import triaged
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

MINE = "/api/v1/agent/runs/"


def _queue(api, instance, kind="executor"):  # noqa: F811
    r = api.post(f"/api/v1/projects/app/instances/{instance.pk}/runs/", {"kind": kind, "note": ""}, format="json")
    assert r.status_code == 201, r.json()
    return Run.objects.get(pk=r.json()["id"])


def _ended(run, **fields):
    """The run ended with a session (revisable), as a worker would leave it."""
    fields = {"status": "done", "session_id": f"s-{run.pk}", "finished": timezone.now(), **fields}
    Run.objects.filter(pk=run.pk).update(**fields)
    run.refresh_from_db()
    return run


# --- the link, on every path that queues a run -------------------------------------------------------------------


@pytest.mark.django_db
def test_jsw_run_links_the_run_to_the_session_that_queued_it(instance):  # noqa: F811
    token, session = token_for(scopes=("read", "run"), label="manager-2")
    run = _queue(client(token), instance)
    assert run.agent_session_id == session.pk
    assert run.requested_by == "manager-2 for s"  # kept as it was
    shown = client(token).get(f"/api/v1/runs/{run.pk}/").json()
    assert shown["agent_session"] == {"id": session.pk, "label": "manager-2"}
    queued = Event.objects.get(type="run.queued", subject_id=run.pk).payload
    assert (queued["agent_session"], queued["by_agent_session"]) == (session.pk, session.pk)


@pytest.mark.django_db
def test_a_staff_sessions_run_is_no_sessions(instance, staff):  # noqa: F811
    run = _queue(staff, instance)
    assert run.agent_session_id is None
    assert staff.get(f"/api/v1/runs/{run.pk}/").json()["agent_session"] is None
    queued = Event.objects.get(type="run.queued", subject_id=run.pk).payload
    assert (queued["agent_session"], queued["by_agent_session"]) == (None, None)


@pytest.mark.django_db
def test_the_leads_assigner_and_a_requests_plan_are_the_leads(project):  # noqa: F811
    lead, session = lead_for()
    r = lead.post("/api/v1/projects/app/assigner/", {"request": "plan this"}, format="json")
    assert r.status_code == 201, r.json()
    assert Run.objects.get(pk=r.json()["id"]).agent_session_id == session.pk
    Run.objects.filter(pk=r.json()["id"]).update(status="done", finished=timezone.now())

    items = triaged(project)
    req = backlog.make_request(project, [i.pk for i in items], title="R", by="s")
    r = lead.post(f"/api/v1/projects/app/backlog/requests/{req.pk}/plan/", {}, format="json")
    assert r.status_code == 200, r.json()
    req.refresh_from_db()
    assert req.run.kind == "assigner" and req.run.agent_session_id == session.pk


@pytest.mark.django_db
def test_a_revision_and_a_resume_of_its_run_stay_the_sessions_whoever_asks(instance, staff):  # noqa: F811
    token, session = token_for(scopes=("read", "run"), label="manager-2")
    run = _ended(_queue(client(token), instance))
    # The user asks for changes on the session's run: still the session's.
    r = staff.post(f"/api/v1/projects/app/runs/{run.pk}/revise/", {"note": "fix it"}, format="json")
    assert r.status_code == 201, r.json()
    revision = Run.objects.get(pk=r.json()["id"])
    assert revision.agent_session_id == session.pk
    queued = Event.objects.get(type="run.queued", subject_id=revision.pk).payload
    assert (queued["agent_session"], queued["by_agent_session"]) == (session.pk, None)  # on its behalf

    # It stops on the usage limit; the user's "Resume after the reset" waits for it, and is the session's too.
    revision = _ended(revision, status="failed", outcome="limit_stopped",
                      limit_resets_at=timezone.now() + timedelta(hours=2))
    r = staff.post(f"/api/v1/projects/app/runs/{revision.pk}/resume/", {}, format="json")
    assert r.status_code == 201, r.json()
    resume = Run.objects.get(pk=r.json()["id"])
    assert resume.not_before is not None and resume.agent_session_id == session.pk


@pytest.mark.django_db
def test_the_chain_stays_the_sessions_even_when_another_session_carries_it_on(instance):  # noqa: F811
    token, session = token_for(scopes=("read", "run"), label="manager-2")
    run = _ended(_queue(client(token), instance))
    _, other = token_for(scopes=("read", "run"), label="manager-3")
    revision = queue_revision(run, by="manager-3 for s", note="more", agent=other)
    assert revision.agent_session_id == session.pk
    resumed = queue_resume(_ended(revision, status="failed", outcome="limit_stopped"), by="s")
    assert resumed.agent_session_id == session.pk and resumed.not_before is None


@pytest.mark.django_db
def test_a_session_revising_a_users_run_takes_the_chain_on(instance, staff):  # noqa: F811
    run = _ended(_queue(staff, instance))
    token, session = token_for(scopes=("read", "run"), label="manager-2")
    r = client(token).post(f"/api/v1/projects/app/runs/{run.pk}/revise/", {"note": "fix it"}, format="json")
    assert r.status_code == 201, r.json()
    assert Run.objects.get(pk=r.json()["id"]).agent_session_id == session.pk


@pytest.mark.django_db
def test_the_qa_run_an_executors_report_asks_for_is_its_sessions(instance, monkeypatch):  # noqa: F811
    _, session = token_for(scopes=("read", "run"), label="manager-2")
    run = queue_executor(instance, by="manager-2 for s", agent=session)
    run = _ended(run, report="done.\nQA plan: docs/qa/APP-7.md")
    plan = Path(instance.worktree_path) / "docs" / "qa" / "APP-7.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# QA plan: APP-7\n")
    monkeypatch.setattr(qa, "mode", lambda _project, _key: ("on", "project"))
    monkeypatch.setattr(qa, "station_setting", lambda: type("S", (), {"enabled": True})())
    qa_run = qa.executor_ended(run)
    assert qa_run is not None, Run.objects.get(pk=run.pk).qa
    assert qa_run is not None and qa_run.kind == "qa" and qa_run.agent_session_id == session.pk


# --- the session's own runs -----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_list_answers_the_callers_live_runs_only(instance, tmp_path, staff):  # noqa: F811
    token, session = token_for(scopes=("read", "run"), label="manager-2")
    other_token, _ = token_for(scopes=("read", "run"), label="manager-3")
    mine = _queue(client(token), instance)
    other_wt = tmp_path / "worktree-APP-8"
    other_wt.mkdir()
    other_instance = type(instance).objects.create(
        project=instance.project, worktree_path=str(other_wt), branch="feature/APP-8-b", issue_key="APP-8", n=13,
        state="absent", checked_at=timezone.now())
    theirs = _queue(client(other_token), other_instance)

    r = client(token).get(MINE, {"live": 1})
    assert r.status_code == 200, r.json()
    body = r.json()
    assert body["session"] == {"id": session.pk, "label": "manager-2"}
    assert [row["id"] for row in body["runs"]] == [mine.pk]
    assert body["runs"][0]["status"] == "queued" and body["runs"][0]["issue_key"] == "APP-7"
    assert [row["id"] for row in client(other_token).get(MINE, {"live": 1}).json()["runs"]] == [theirs.pk]

    # Ended: no longer live, unless it has an event after the caller's cursor (a wait's --after).
    cursor = Event.objects.order_by("-id").first().pk
    Run.objects.filter(pk=mine.pk).update(status="done", finished=timezone.now())
    from core.events import emit

    emit("run.finished", Run.objects.get(pk=mine.pk), {"status": "done"})
    assert client(token).get(MINE, {"live": 1}).json()["runs"] == []
    since = client(token).get(MINE, {"live": 1, "after": cursor}).json()["runs"]
    assert [row["id"] for row in since] == [mine.pk]
    assert client(token).get(MINE, {"live": 1, "after": Event.objects.order_by("-id").first().pk}).json()["runs"] == []
    # Without live: every run of its own, newest first.
    assert [row["id"] for row in client(token).get(MINE).json()["runs"]] == [mine.pk]
    assert client(token).get(MINE, {"after": "x"}).status_code == 400


@pytest.mark.django_db
def test_the_list_is_an_agent_sessions_a_staff_session_and_nobody_are_refused(staff):  # noqa: F811
    r = staff.get(MINE, {"live": 1})
    assert r.status_code == 403 and "agent session" in r.json()["error"]
    r = APIClient().get(MINE, {"live": 1})
    assert r.status_code == 401 and "agent session" in r.json()["error"]
    r = client("not-a-token").get(MINE, {"live": 1})
    assert r.status_code == 401


# --- round 2: a handover, and the gap before a run its call causes is queued ----------------------------------------


@pytest.mark.django_db
def test_after_a_handover_the_new_leads_revision_and_resume_are_its_own(instance, staff):  # noqa: F811
    lead1, session1 = lead_for("conv-1", label="lead-1")
    run = _ended(_queue(lead1, instance))
    assert run.agent_session_id == session1.pk
    lead2, session2 = lead_for("conv-2", label="lead-2")  # binding lead-2 ends lead-1 (the handover)
    session1.refresh_from_db()
    assert session1.revoked_at is not None
    r = lead2.post(f"/api/v1/projects/app/runs/{run.pk}/revise/", {"note": "carry on"}, format="json")
    assert r.status_code == 201, r.json()
    revision = Run.objects.get(pk=r.json()["id"])
    assert revision.agent_session_id == session2.pk  # the ended lead's chain is the asker's now
    assert [row["id"] for row in lead2.get(MINE, {"live": 1}).json()["runs"]] == [revision.pk]
    queued = Event.objects.get(type="run.queued", subject_id=revision.pk).payload
    assert (queued["agent_session"], queued["by_agent_session"]) == (session2.pk, session2.pk)

    # Stopped on the limit: a resume nobody's session asks for (the user's) keeps the chain where it is now.
    revision = _ended(revision, status="failed", outcome="limit_stopped")
    r = staff.post(f"/api/v1/projects/app/runs/{revision.pk}/resume/", {}, format="json")
    assert r.status_code == 201, r.json()
    assert Run.objects.get(pk=r.json()["id"]).agent_session_id == session2.pk


@pytest.mark.django_db
def test_a_resume_with_no_asker_keeps_an_ended_sessions_run(instance):  # noqa: F811
    lead1, session1 = lead_for("conv-1", label="lead-1")
    run = _ended(_queue(lead1, instance), status="failed", outcome="limit_stopped")
    lead_for("conv-2", label="lead-2")
    assert queue_resume(run, by="s").agent_session_id == session1.pk  # no asker: the original's, ended or not


@pytest.mark.django_db
def test_a_story_start_not_run_yet_and_a_qa_not_read_yet_are_pending(instance, project):  # noqa: F811
    from core.models import StoryAction

    token, session = token_for(scopes=("read", "run"), label="manager-2")
    mine = client(token)
    assert mine.get(MINE, {"live": 1}).json() == {"session": {"id": session.pk, "label": "manager-2"}, "runs": [],
                                                    "landings": [], "pending": []}
    # A story's Start is queued; its executor run comes once the step cuts the feature.
    action = StoryAction.objects.create(project=project, issue_key="APP-1", kind="start", target="APP-2",
                                        requested_by="manager-2 for s", agent_session=session)
    assert mine.get(MINE, {"live": 1}).json()["pending"] == [
        {"kind": "story_start", "id": action.pk, "issue_key": "APP-2"}]
    StoryAction.objects.filter(pk=action.pk).update(status="done")
    assert mine.get(MINE, {"live": 1}).json()["pending"] == []

    # An executor run of its own ended done: its QA run is queued after the read back, until then pending.
    run = _ended(queue_executor(instance, by="manager-2 for s", agent=session))
    assert mine.get(MINE, {"live": 1}).json()["pending"] == [{"kind": "qa", "id": run.pk, "issue_key": "APP-7"}]
    Run.objects.filter(pk=run.pk).update(qa={"state": "none", "reason": "no UI"})
    assert mine.get(MINE, {"live": 1}).json()["pending"] == []
    # One whose read back never came (the app went down) stops being pending after the grace.
    Run.objects.filter(pk=run.pk).update(qa={}, finished=timezone.now() - timedelta(hours=1))
    assert mine.get(MINE, {"live": 1}).json()["pending"] == []
    # A resolver's run never gets a QA run (qa.executor_ended skips resolve mode): it is never pending.
    from core.resolutions import MODE_LINE

    resolver = _ended(queue_executor(instance, by="manager-2 for s", note=f"{MODE_LINE}\nresolve it", agent=session))
    assert mine.get(MINE, {"live": 1}).json()["pending"] == []
    assert resolver.qa == {}
    # Without live: no pending (a list of runs, not a watch).
    assert "pending" not in mine.get(MINE).json()


# --- round 3: the two reads' order ----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_qa_run_queued_between_the_two_reads_is_never_in_neither(instance, monkeypatch):  # noqa: F811
    """The view reads ``pending`` before ``runs``: a pending QA run queued between the reads then shows in ``runs``.
    Read the other way, it is in neither list, and ``jsw wait --mine`` answers idle while a run is queued."""
    from core import agent_views

    token, session = token_for(scopes=("read", "run"), label="manager-2")
    run = _ended(queue_executor(instance, by="manager-2 for s", agent=session), report="done.\nQA plan: docs/qa/APP-7.md")
    plan = Path(instance.worktree_path) / "docs" / "qa" / "APP-7.md"
    plan.parent.mkdir(parents=True)
    plan.write_text("# QA plan: APP-7\n")
    monkeypatch.setattr(qa, "mode", lambda _project, _key: ("on", "project"))
    monkeypatch.setattr(qa, "station_setting", lambda: type("S", (), {"enabled": True})())
    queued = []

    def then_queue_the_qa_run(read):  # the read, then the app queues the QA run, before the view's next read
        def wrapped(*args, **kwargs):
            answer = read(*args, **kwargs)
            if not queued:
                queued.append(qa.executor_ended(Run.objects.get(pk=run.pk)))
            return answer
        return wrapped

    monkeypatch.setattr(agent_views, "agent_runs", then_queue_the_qa_run(agent_views.agent_runs))
    monkeypatch.setattr(agent_views, "agent_pending", then_queue_the_qa_run(agent_views.agent_pending))
    body = client(token).get(MINE, {"live": 1}).json()
    assert queued and queued[0] is not None and queued[0].kind == "qa"
    assert body["pending"] == [{"kind": "qa", "id": run.pk, "issue_key": "APP-7"}]  # read first, before the queue
    assert [row["id"] for row in body["runs"]] == [queued[0].pk]  # read after it: the queued QA run


# --- JSW-115: the lead's watch is the seat's ------------------------------------------------------------------------


def _other_instance(instance, tmp_path, key="APP-8"):  # noqa: F811
    wt = tmp_path / f"worktree-{key}"
    wt.mkdir()
    return type(instance).objects.create(
        project=instance.project, worktree_path=str(wt), branch=f"feature/{key}-b", issue_key=key, n=13,
        state="absent", checked_at=timezone.now())


@pytest.mark.django_db
def test_a_new_lead_watches_the_live_runs_an_earlier_lead_started(instance, project, tmp_path):  # noqa: F811
    """A lead's ``--mine`` is the seat's: every live run any lead session started, its limit-resumes the app queues
    for an ended lead included, and what any lead caused that queues a run. Nothing is written at the handover."""
    from core.models import StoryAction

    lead1, session1 = lead_for("conv-1", label="lead-1")
    live = _queue(lead1, instance)
    stopped = _ended(_queue(lead1, _other_instance(instance, tmp_path)), status="failed", outcome="limit_stopped")
    start = StoryAction.objects.create(project=project, issue_key="APP-1", kind="start", target="APP-2",
                                       requested_by="lead-1 for s", agent_session=session1)
    lead2, session2 = lead_for("conv-2", label="lead-2")  # the handover ends lead-1, with no brief
    session1.refresh_from_db()
    assert session1.revoked_at is not None
    resumed = queue_resume(stopped, by="s")  # the app's resume after the reset: no asker, so lead-1's
    assert resumed.agent_session_id == session1.pk

    body = lead2.get(MINE, {"live": 1}).json()
    assert body["session"] == {"id": session2.pk, "label": "lead-2"}
    assert [row["id"] for row in body["runs"]] == [resumed.pk, live.pk]
    assert body["pending"] == [{"kind": "story_start", "id": start.pk, "issue_key": "APP-2"}]


@pytest.mark.django_db
def test_a_non_lead_session_watches_its_own_runs_only_never_the_seats(instance, tmp_path):  # noqa: F811
    lead, _ = lead_for("conv-1", label="lead-1")
    leads = _queue(lead, instance)
    token, _ = token_for(scopes=("read", "run"), label="manager-2")
    mine = _queue(client(token), _other_instance(instance, tmp_path))
    assert [row["id"] for row in client(token).get(MINE, {"live": 1}).json()["runs"]] == [mine.pk]
    assert [row["id"] for row in lead.get(MINE, {"live": 1}).json()["runs"]] == [leads.pk]  # the seat's, not a manager's


# --- JSW-116: the landings a session watches ------------------------------------------------------------------------


def _landing(instance, key, *, by="s", session=None, project=None, status="queued"):  # noqa: F811
    from core.models import Landing

    return Landing.objects.create(project=project or instance.project, instance=instance, issue_key=key,
                                  worktree_path=instance.worktree_path, branch=instance.branch, requested_by=by,
                                  agent_session=session, status=status)


@pytest.mark.django_db
def test_the_list_carries_the_landings_it_asked_for_and_the_users_on_its_issues(instance, tmp_path):  # noqa: F811
    from core.events import emit
    from core.models import Landing, Project

    token, session = token_for(scopes=("read", "run", "merge"), label="manager-2")
    _, other = token_for(scopes=("read", "run", "merge"), label="manager-3")
    _queue(client(token), instance)  # it watches APP-7: a run of its own worked it
    asked = _landing(instance, "APP-9", by="manager-2 for s", session=session)  # its jsw merge
    users = _landing(instance, "APP-7")  # the user's Merge on an issue it watches
    _landing(instance, "APP-8")  # the user's, on an issue it doesn't watch
    _landing(instance, "APP-10", by="manager-3 for s", session=other)  # another session's
    elsewhere = Project.objects.create(slug="web", name="Web", repo_path=str(tmp_path), jira_key="APP")
    _landing(instance, "APP-7", project=elsewhere)  # the same key in another project

    body = client(token).get(MINE, {"live": 1}).json()
    assert [(row["id"], row["asked"]) for row in body["landings"]] == [(users.pk, False), (asked.pk, True)]
    assert body["landings"][0]["issue_key"] == "APP-7" and body["landings"][0]["project"] == "app"

    # Ended: no longer live, unless it has an event after the cursor (a wait's --after), as a run.
    cursor = Event.objects.order_by("-id").first().pk if Event.objects.exists() else 0
    Landing.objects.filter(pk=users.pk).update(status="done")
    emit("landing.finished", Landing.objects.get(pk=users.pk), {"key": "APP-7", "status": "done", "error": ""})
    assert [row["id"] for row in client(token).get(MINE, {"live": 1}).json()["landings"]] == [asked.pk]
    since = client(token).get(MINE, {"live": 1, "after": cursor}).json()["landings"]
    assert [(row["id"], row["status"]) for row in since] == [(users.pk, "done"), (asked.pk, "queued")]


@pytest.mark.django_db
def test_a_leads_landings_are_the_seats(instance):  # noqa: F811
    _, session1 = lead_for("conv-1", label="lead-1")
    asked = _landing(instance, "APP-9", by="lead-1 for s", session=session1)
    lead2, _ = lead_for("conv-2", label="lead-2")  # the handover: lead-1's landing is lead-2's to watch
    assert [row["id"] for row in lead2.get(MINE, {"live": 1}).json()["landings"]] == [asked.pk]


@pytest.mark.django_db
def test_a_landing_reads_by_its_id(instance, staff):  # noqa: F811
    token, session = token_for(scopes=("read",), label="manager-2")
    row = _landing(instance, "APP-7", by="manager-2 for s", session=session, status="failed")
    answer = client(token).get(f"/api/v1/landings/{row.pk}/").json()
    assert (answer["id"], answer["issue_key"], answer["status"], answer["project"]) == (row.pk, "APP-7", "failed", "app")
    assert answer["agent_session"] == {"id": session.pk, "label": "manager-2"} and "error" in answer
    assert staff.get(f"/api/v1/landings/{row.pk}/").json()["id"] == row.pk
    r = client(token).get("/api/v1/landings/999999/")
    assert r.status_code == 404 and "no landing" in r.json()["error"]
