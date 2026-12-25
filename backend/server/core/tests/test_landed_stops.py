"""A landed issue's instance stops by itself (backlog item 181, ``core.landed_stops``): a test per rule, the refusals
included, on a contract-shaped fake ``./stack`` (``test_instance_ops``) and the landing's fake ``gh`` and ``repos.sh``."""

import os
from datetime import timedelta

import pytest
from django.utils import timezone

from core import landed_stops, machine
from core.git_sync import sync_project_git
from core.instance_ops import LANDED_BY, op_payload, queue_op, run_op
from core.instances import sync_project_instances
from core.landed_stops import stop_landed
from core.models import Event, Instance, Landing, MachineAnswer, Project, Resolution, Run
from core.tests.test_instance_ops import STACK
from core.tests.test_instances import _git, home, make_repo  # noqa: F401 - fixtures
from core.tests.test_landing import _land, _pr, _prs, gh  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db
# The fake stack, whose stop fails while $HOME/fail-stop is there, and notes each verb it is asked for but status.
FAKE = STACK.replace('case $verb in', '[ "$verb" = status ] || echo "$verb" >> "$HOME/verbs"\ncase $verb in', 1).replace(
    "stop) echo 1", 'stop) [ -f "$HOME/fail-stop" ] && { echo "::step-failed::Stop the web (exit 1)"; exit 1; }; echo 1')


@pytest.fixture
def project(tmp_path, home, gh):  # noqa: F811
    p = Project.objects.create(slug="demo", name="Demo", repo_path=str(make_repo(tmp_path, stack=FAKE)), jira_key="DEM")
    sync_project_git(p)
    sync_project_instances(p)
    return p


@pytest.fixture
def one(project, gh):  # noqa: F811
    """DEM-1's instance, running, its PR open."""
    row = Instance.objects.get(project=project, issue_key="DEM-1")
    _prs(gh, "DEM-1", _pr(".", 11))
    return _start(row)


def _start(row, by="s"):
    run_op(queue_op(row, "start", by=by).pk)
    row.refresh_from_db()
    assert row.state == "running"
    return row


def refusal(row):
    """The rule's word on the row as it is now."""
    row.refresh_from_db()
    return landed_stops.refusal(row)


def _merged_by_hand(gh, key="DEM-1", n=11):  # noqa: F811
    _prs(gh, key, _pr(".", n), state="MERGED")


def _stops(row):
    """The app's own stops of it, oldest first."""
    return list(row.ops.filter(requested_by=LANDED_BY).order_by("pk"))


def _run_stop(row):
    [*_, op] = _stops(row)
    run_op(op.pk)
    op.refresh_from_db()
    row.refresh_from_db()
    return op


def _run(row, kind, status="running"):
    return Run.objects.create(project=row.project, kind=kind, status=status, checkout_path=row.worktree_path,
                              issue_key=row.issue_key, instance=row)


# --- 1: when it stops ------------------------------------------------------------------------------------------------


def test_a_landings_last_step_stops_the_issues_instance(one):
    landing = _land(one)
    assert landing.status == "done", landing.error
    [op] = _stops(one)
    assert (op.action, op.status) == ("stop", "queued")
    assert op.created >= landing.finished  # after the landing ended
    assert _run_stop(one).status == "done" and one.state == "stopped"


@pytest.mark.parametrize("read", ["instances", "machine"])
def test_one_merged_by_hand_is_stopped_at_the_next_read(one, project, gh, read):  # noqa: F811
    _merged_by_hand(gh)
    if read == "machine":  # the sync's second half learns of the merge, and stops it in the same pass
        assert machine.read_project(project)["landed_stops"] == ["DEM-1"]
    else:  # known since another read: a Refresh from the Instances tab is enough
        machine.read_next(project, "DEM-1")
        assert _stops(one) == []
        assert sync_project_instances(project)["landed_stops"] == ["DEM-1"]
    assert not Landing.objects.exists()
    assert _run_stop(one).status == "done" and one.state == "stopped"


def test_one_partly_running_is_stopped_and_one_that_doesnt_run_is_left(one, project, gh):  # noqa: F811
    _merged_by_hand(gh)
    machine.read_next(project, "DEM-1")
    Instance.objects.filter(pk=one.pk).update(
        state="stopped", status_text="instance: 16\n  api        stopped 127.0.0.1:1\n  db  exited 127.0.0.1:2")
    assert refusal(one) == "nothing of it runs"
    one.status_text += "\n  dagster    running 127.0.0.1:3  pid 12"
    one.save(update_fields=["status_text"])
    assert refusal(one) == ""


# --- 2: only a stop --------------------------------------------------------------------------------------------------


def test_it_is_only_ever_a_stop(one, project, home):  # noqa: F811
    _land(one)
    _run_stop(one)
    sync_project_instances(project)
    one.refresh_from_db()
    assert (home / "verbs").read_text().split() == ["start", "stop"]
    assert set(one.ops.values_list("action", flat=True)) == {"start", "stop"}
    assert os.path.isdir(one.worktree_path) and os.path.isfile(f"{one.home}/instance.env")
    _git(project.repo_path, "rev-parse", "--verify", f"refs/heads/{one.branch}")
    assert one.n is not None and one.state == "stopped"


# --- 3: never while it is used ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["queued", "running"])
@pytest.mark.parametrize("kind", ["executor", "reviewer", "qa", "playground", "convert"])
def test_never_while_a_run_is_live_in_the_worktree_then_once_it_ended(one, project, gh, kind, status):  # noqa: F811
    run = _run(one, kind, status)
    _merged_by_hand(gh)
    machine.read_next(project, "DEM-1")
    assert stop_landed(project) == [] and f"run is {status} in this worktree" in refusal(one)
    Run.objects.filter(pk=run.pk).update(status="done", finished=timezone.now())
    assert stop_landed(project) == ["DEM-1"]


def test_never_while_a_landing_a_merge_screen_or_a_linked_subagent_holds_it(one, project, gh, monkeypatch):  # noqa: F811
    _merged_by_hand(gh)
    machine.read_next(project, "DEM-1")
    landing = Landing.objects.create(project=project, instance=one, issue_key="DEM-1", worktree_path=one.worktree_path,
                                     branch=one.branch, status="running")
    assert refusal(one) == f"landing {landing.pk} is running"
    landing.delete()
    screen = Resolution.objects.create(project=project, instance=one, issue_key="DEM-1", by="hand", status="resolving")
    assert "on the merge screen" in refusal(one)
    screen.delete()
    with monkeypatch.context() as m:
        m.setattr("core.playground_agents.refusal", lambda instance: "a subagent is working in this worktree")
        assert refusal(one) == "a subagent is working in this worktree"
    assert refusal(one) == ""


def test_a_run_that_took_the_worktree_since_the_stop_was_queued_keeps_it_running(one, project, home):  # noqa: F811
    _land(one)
    run = _run(one, "qa")
    op = _run_stop(one)
    assert op.status == "failed" and op.error.startswith("left running: a jira-task-qa run is running") and op.log_path == ""
    assert "stop" not in (home / "verbs").read_text() and one.state == "running"
    assert stop_landed(project) == []
    Run.objects.filter(pk=run.pk).update(status="done", finished=timezone.now())
    assert stop_landed(project) == ["DEM-1"]  # it never ran: it wasn't this landing's stop
    assert _run_stop(one).status == "done" and one.state == "stopped"


# --- 4: once per landing ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("by_hand", [False, True])
def test_started_again_on_purpose_it_is_kept(one, project, gh, by_hand):  # noqa: F811
    if by_hand:
        _merged_by_hand(gh)
        machine.read_project(project)
    else:
        _land(one)
    _run_stop(one)
    _start(one)
    for _ in range(2):
        machine.read_next(project, "DEM-1")  # read merged again: not another landing
        sync_project_instances(project)
    one.refresh_from_db()
    assert one.state == "running" and len(_stops(one)) == 1
    assert refusal(one) == "it was started or stopped since it landed"


def test_started_from_a_terminal_after_the_apps_stop_it_is_kept(one, project, home):  # noqa: F811
    _land(one)
    _run_stop(one)
    (home / f"status-{one.n}").write_text("0")  # ./stack start in the worktree: no op of the app's
    sync_project_instances(project)
    one.refresh_from_db()
    assert one.state == "running" and len(_stops(one)) == 1


def test_started_between_the_landing_and_its_stop_it_is_kept(one, project, gh):  # noqa: F811
    run = _run(one, "qa")
    _merged_by_hand(gh)
    machine.read_next(project, "DEM-1")
    run_op(queue_op(one, "stop", by="s").pk)
    _start(one)
    Run.objects.filter(pk=run.pk).update(status="done", finished=timezone.now())
    assert stop_landed(project) == []


def test_new_work_that_lands_is_stopped_again(one, project, gh):  # noqa: F811
    _land(one)
    _run_stop(one)
    _start(one)
    _run(one, "executor", "done")
    assert refusal(one) == "DEM-1 hasn't landed"  # the last word is from before that run
    _prs(gh, "DEM-1", _pr(".", 12))
    machine.read_next(project, "DEM-1")
    assert stop_landed(project) == []
    assert _land(one).status == "done"
    assert len(_stops(one)) == 2


# --- 5: never these --------------------------------------------------------------------------------------------------


def test_never_one_that_hasnt_landed(one, project, gh):  # noqa: F811
    machine.read_next(project, "DEM-1")  # approved
    assert stop_landed(project) == [] and refusal(one) == "DEM-1 hasn't landed"
    (gh / "unknown-DEM-1").touch()
    machine.read_next(project, "DEM-1")
    assert stop_landed(project) == []


def test_never_a_playground_a_job_or_the_main_checkout(one, project, gh):  # noqa: F811
    _merged_by_hand(gh)
    machine.read_next(project, "DEM-1")
    assert refusal(one) == ""
    for kind in ("playground", "job"):
        Instance.objects.filter(pk=one.pk).update(kind=kind)
        assert refusal(one) == "not an issue's instance" and stop_landed(project) == []
    Instance.objects.filter(pk=one.pk).update(kind="issue")  # a playground once converted is its issue's
    assert stop_landed(project) == ["DEM-1"]
    one.ops.filter(requested_by=LANDED_BY).delete()
    Instance.objects.filter(pk=one.pk).update(worktree_path=project.repo_path)
    assert refusal(one) == "this is the main checkout" and stop_landed(project) == []


def test_a_feature_landed_into_its_story_is_stopped_and_the_story_isnt(one, project, gh):  # noqa: F811
    story = _start(Instance.objects.get(project=project, issue_key="DEM-2"))
    MachineAnswer.objects.create(project=project, issue_key="DEM-1", kind="feature", story="DEM-2", state="merged",
                                 known="merged", read_at=timezone.now())
    of_story = MachineAnswer.objects.create(project=project, issue_key="DEM-2", kind="story", state="collecting",
                                            known="collecting", read_at=timezone.now())
    Instance.objects.filter(pk=one.pk).update(merged_outside_at=timezone.now())
    assert stop_landed(project) == ["DEM-1"] and refusal(story) == "DEM-2 hasn't landed"
    MachineAnswer.objects.filter(pk=of_story.pk).update(state="merged", known="merged")
    Instance.objects.filter(pk=story.pk).update(merged_outside_at=timezone.now())
    assert stop_landed(project) == ["DEM-2"]


def test_an_instances_app_stops_nothing(one, project, gh, settings):  # noqa: F811
    _merged_by_hand(gh)
    machine.read_next(project, "DEM-1")
    settings.JSW_INSTANCE = "9"
    assert stop_landed(project) == [] and "never writes to the real world" in refusal(one)


# --- 6: the record ---------------------------------------------------------------------------------------------------


def test_the_op_says_the_app_asked_and_why(one):
    _land(one)
    [op] = _stops(one)
    assert op_payload(op)["reason"] == "landed" and op_payload(op)["requested_by"] == LANDED_BY
    queued = Event.objects.filter(type="instance_op.queued").order_by("-pk").first()
    assert queued.payload["reason"] == "landed" and queued.payload["by"] == LANDED_BY
    assert op_payload(one.ops.get(action="start"))["reason"] == ""


# --- 7: a stop that fails --------------------------------------------------------------------------------------------


def test_a_failed_stop_is_shown_and_the_landing_stays_done(one, project, home):  # noqa: F811
    (home / "fail-stop").touch()
    landing = _land(one)
    op = _run_stop(one)
    assert op.status == "failed" and op.error == "./stack stop exited 1 at “Stop the web”" and op.log_path
    landing.refresh_from_db()
    assert (landing.status, landing.error) == ("done", "")
    sync_project_instances(project)
    assert len(_stops(one)) == 1  # shown, never asked for again every 15 minutes


def test_a_stop_that_cant_even_be_asked_for_fails_no_landing(one, project, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("the database is away")

    with monkeypatch.context() as m:
        m.setattr(landed_stops.instance_ops, "queue_op", broken)
        assert _land(one).status == "done" and _stops(one) == []
    assert sync_project_instances(project)["landed_stops"] == ["DEM-1"]


def test_a_lost_stop_is_asked_for_again(one, project):
    _land(one)
    one.ops.filter(requested_by=LANDED_BY).update(created=timezone.now() - timedelta(minutes=11))
    from core.liveness import expire

    expire(one.ops.all())
    assert _stops(one)[0].status == "failed"
    assert stop_landed(project) == ["DEM-1"]
