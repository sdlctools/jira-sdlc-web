"""Jobs version 2's API (``core.machine_job_views``): its shapes, who may do what, a card's answer relayed by the lead."""

from core import machine_jobs
from core.models import Event, MachineJob, Run
from core.tests import fake_claude
from core.tests.test_agents import client, lead_for, token_for
from core.tests.test_job_runs import RESET, project, runs_of, station  # noqa: F401 (fixtures)
from core.tests.test_machine_jobs import machines  # noqa: F401 (a fixture)
from core.tests.test_setup_runs import staff  # noqa: F401 (a fixture)

V1 = "/api/v1/"
JOBS = f"{V1}projects/app/machine-jobs/"


def test_a_whole_job_over_the_api(project, station, staff):  # noqa: F811
    [machine] = staff.get(f"{V1}machines/").json()["machines"]
    assert (machine["name"], machine["title"], machine["error"]) == ("web-research", "Web research (a job, draft 1)", "")
    assert machine["starts_as"]["roles"]["researcher"] == {"model": "sonnet", "effort": "high", "tools": ["web"]}
    tools = machine["input"]["properties"]["roles"]["properties"]["writer"]["properties"]["tools"]
    assert tools["items"]["enum"] == ["web", "project"] and "hidden instructions" in tools["description"]
    made = staff.post(JOBS, {"machine": "web-research", "input": {"topic": "Tea"}}, format="json")
    assert made.status_code == 201
    job = MachineJob.objects.get(pk=made.json()["id"])
    assert (made.json()["topic"], made.json()["at"], made.json()["by"], made.json()["card"]) == ("Tea", "planning", "s", None)
    assert staff.get(f"{V1}machine-jobs/?waiting=1").json() == {"jobs": []}
    station.run_due()
    [waiting] = staff.get(f"{V1}machine-jobs/?waiting=1").json()["jobs"]
    card = waiting["card"]
    assert (waiting["id"], waiting["project_name"]) == (job.pk, "App")
    assert {k: card[k] for k in ("title", "answers", "takes_data")} == {
        "title": "Research these questions?", "answers": ["approve", "change"], "takes_data": True}
    url = f"{V1}machine-jobs/cards/{card['id']}/answer/"
    wrong = staff.post(url, {"answer": "maybe"}, format="json")
    assert (wrong.status_code, wrong.json()) == (400, {"error": "the answers are approve, change, not 'maybe'"})
    for sent in ({"data": "prose"}, {"note": ["a list"]}):  # what was sent is wrong, and the card still waits
        assert staff.post(url, {"answer": "approve", **sent}, format="json").status_code == 400
    after = staff.post(url, {"answer": "approve", "data": [{"id": "q9", "text": "Who?"}]}, format="json").json()
    assert (after["at"], [t["task_id"] for t in after["blocks"][-1]["tasks"]]) == ("searching", ["q9"])
    for late in ("approve", "maybe"):  # answered: the card's state, whatever is sent
        assert staff.post(url, {"answer": late}, format="json").status_code == 409
    station.play(job)
    done = staff.get(f"{V1}machine-jobs/{job.pk}/").json()
    assert (done["status"], done["output"]["report"], done["cost_usd"], done["paused"]) == ("ended", "# Report", 0.04, None)
    assert [step["at"] for step in done["steps"]][-1] == "done"
    asked, answered = done["blocks"][0], done["blocks"][1]
    run = runs_of(job)[0]
    assert asked["tasks"][0]["attempts"][0]["runs"][0]["id"] == run.pk
    assert (answered["show"], answered["by"], answered["answer"]["answer"]) == (fake_claude.QUESTIONS, "s", "approve")
    assert [row["id"] for row in staff.get(JOBS).json()["jobs"]] == [job.pk]


def test_a_bad_body_is_refused_with_its_reason(project, station, staff):  # noqa: F811
    def post(body):
        answer = staff.post(JOBS, body, format="json")
        return answer.status_code, answer.json()["error"]

    assert post({}) == (400, "machine: which one (GET machines/ lists them)")
    assert post({"machine": "../x"})[0] == 400 and post({"machine": "nope"})[0] == 400
    assert post({"machine": "web-research", "input": []}) == (400, "the input must be an object")
    tools = {"model": "opus", "effort": "high", "tools": ["Bash"]}
    code, why = post({"machine": "web-research", "input": {"roles": {n: tools for n in ("planner", "researcher", "checker", "writer")}}})
    assert code == 400 and "tools" in why
    assert not MachineJob.objects.exists()
    assert staff.get(f"{V1}machine-jobs/99/").status_code == 404


def test_a_machine_that_cannot_run_is_listed_with_its_reason(project, station, staff, machines):  # noqa: F811
    (machines / "small" / "prompts.ts").write_text("export const prompts = { worker: 7 };\n")
    found = {m["name"]: m["error"] for m in staff.get(f"{V1}machines/").json()["machines"]}
    assert found["web-research"] == "" and "prompts.ts" in found["small"]


def test_who_may_do_what_is_as_version_1s(project, station, staff):  # noqa: F811
    from rest_framework.test import APIClient

    lead, session = lead_for()
    manager, nobody = client(token_for()[0]), APIClient()
    body = {"machine": "web-research"}
    assert [who.post(JOBS, body, format="json").status_code for who in (nobody, manager)] == [403, 403]
    made = lead.post(JOBS, body, format="json")
    assert made.status_code == 201 and made.json()["by"] == f"{session.label} for {session.user.get_username()}"
    job = MachineJob.objects.get()
    [run] = runs_of(job)
    for who in (nobody, manager):
        assert who.get(f"{V1}machine-jobs/{job.pk}/").status_code == 200  # reading is anyone's
        for act in (f"machine-jobs/{job.pk}/cancel/", f"machine-jobs/{job.pk}/retry/", f"projects/app/runs/{run.pk}/cancel/",
                    f"projects/app/runs/{run.pk}/resume/"):
            assert who.post(V1 + act, {}, format="json").status_code == 403, act
    stopped = lead.post(f"{V1}projects/app/runs/{run.pk}/cancel/", {}, format="json")
    job.refresh_from_db()
    assert (stopped.status_code, job.at) == (200, "needsYou")
    assert lead.post(f"{V1}machine-jobs/{job.pk}/retry/", {}, format="json").status_code == 409
    assert lead.post(f"{V1}machine-jobs/{job.pk}/cancel/", {}, format="json").json()["at"] == "cancelled"


def test_the_lead_relays_the_users_answer_and_never_gives_its_own(project, station, staff):  # noqa: F811
    lead, session = lead_for()
    job = station.play(machine_jobs.start_job(project, "web-research", by="s"), "searching")
    machine_jobs.cancel(job, by="s")
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    job.refresh_from_db()
    card = job.blocks.get(status="working")
    url = f"{V1}machine-jobs/cards/{card.pk}/answer/"
    given = {"answer": "change", "note": "Leave out the paid tools"}
    own = lead.post(url, given, format="json")
    assert own.status_code == 403 and "the user's to answer" in own.json()["error"]
    assert client(token_for()[0]).post(url, {**given, "relayed": True}, format="json").status_code == 403
    assert lead.post(url, {**given, "relayed": "yes"}, format="json").status_code == 400
    assert lead.post(url, {**given, "relayed": True}, format="json").status_code == 200
    card.refresh_from_db()
    by = f"{session.user.get_username()} (relayed by {session.label})"
    assert (card.by, card.answer) == (by, {"answer": "change", "note": "Leave out the paid tools"})
    told = Event.objects.filter(type="machine_card.answered").last().payload
    assert (told["by"], told["relayed"]) == (by, True)


def test_an_instance_only_shows_them(project, station, staff, settings):  # noqa: F811
    job = machine_jobs.start_job(project, "web-research", by="s")
    settings.JSW_INSTANCE = "9"
    assert staff.get(f"{V1}machine-jobs/{job.pk}/").status_code == 200
    for url, body in ((JOBS, {"machine": "web-research"}), (f"{V1}machine-jobs/{job.pk}/cancel/", {})):
        refused = staff.post(url, body, format="json")
        assert refused.status_code == 403 and refused.json()["reason"] == "instance"
    assert Run.objects.count() == 1


def test_a_job_waiting_for_the_usage_window_says_until_when(project, station, staff):  # noqa: F811
    station.plan = {"planner#1": {"limit": RESET}}
    job = machine_jobs.start_job(project, "web-research", by="s")
    station.run_due()
    shown = staff.get(f"{V1}machine-jobs/{job.pk}/").json()
    first, held = shown["blocks"][0]["tasks"][0]["attempts"][0]["runs"]
    assert (first["outcome"], held["resumes"], shown["paused"]["window"]) == ("limit_stopped", first["id"], "five_hour")
    assert held["not_before"] and shown["status"] == "running"
