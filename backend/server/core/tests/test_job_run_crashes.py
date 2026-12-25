"""**A crash between any two saves, with real runs behind the job** (``core.job_runs``): the small machine's job (two agents,
one after the other), played whole, its process dying at every place where something is saved or is about to be: queueing a
run, claiming it, its heartbeat, its end, the job's step after it. Started again by the sweep, it must come to the job that
never crashed: the same steps, tasks and answers, whatever it took in runs. The other crashes: test_machine_job_crashes.py."""

import shutil

import pytest
from django.db import transaction
from django.utils import timezone

from core import machine_jobs
from core.models import MachineJob, Project, Run
from core.tests.job_world import Crash, crash_at, record
from core.tests.test_job_runs import RESET, project, runs_of, small, station  # noqa: F401 (fixtures)
from core.tests.test_machine_jobs import machines  # noqa: F401 (a fixture)

PARTS = 4
PLANS = {
    "straight": {},
    "told once": {"worker": {"none": "words"}, "worker#told": {}},
    "the usage limit": {"worker#1": {"limit": RESET}, "worker#2": {}},
}


def turn(station, project: Project) -> bool:  # noqa: F811
    """One thing happens. False once the job has ended."""
    job = project.machine_jobs.first()
    if job is None:
        machine_jobs.start_job(project, "small", by="s")
    elif job.status == "ended":
        return False
    elif not station.run_due():
        assert job.status == "running", f"{job.at}: {job.error}"
        Run.objects.filter(status="queued").update(not_before=timezone.now())  # the window's reset came
        station.sweep(project)
    return True


def play(station, project: Project) -> MachineJob:  # noqa: F811
    for _ in range(40):
        if not turn(station, project):
            return project.machine_jobs.get()
    raise AssertionError("the job never ends")


@pytest.mark.django_db
@pytest.mark.parametrize("part", range(PARTS))
@pytest.mark.parametrize("name", PLANS)
def test_a_job_that_crashed_anywhere_ends_as_one_that_never_did(name, part, project, station, small, tmp_path):  # noqa: F811
    station.plan = PLANS[name]
    machine_jobs.load_machine("small")
    files, kept = [tmp_path / "data", station.store], tmp_path / "kept"
    files[0].mkdir()

    def keep():
        """The rows and the files (a rolled back run's number is given again, and its folder with it)."""
        for folder in files:
            shutil.rmtree(kept / folder.name, ignore_errors=True)
            shutil.copytree(folder, kept / folder.name)
        return transaction.savepoint()

    def back(rows) -> None:
        transaction.savepoint_rollback(rows)
        for folder in files:
            shutil.rmtree(folder)
            shutil.copytree(kept / folder.name, folder)

    start = keep()
    job = play(station, project)
    wanted, runs, passed = record(job), len(runs_of(job)), 0
    assert job.at == "end"
    back(start)
    going = True
    while going:
        rows = keep()
        with crash_at() as places:
            going = turn(station, project)
        for place in range(1, len(places) + 1):
            passed += 1
            if passed % PARTS != part:
                continue
            back(rows)
            with pytest.raises(Crash), crash_at(place):
                turn(station, project)
            job = play(station, project)
            assert record(job) == wanted, f"after a crash at {place} of {len(places)}: {places[place - 1]}"
            assert len(runs_of(job)) <= runs + 1  # at most the run it was in goes on once more
            assert not Run.objects.filter(finished=None).exists()
        back(rows)
        turn(station, project)
    assert passed > 40
