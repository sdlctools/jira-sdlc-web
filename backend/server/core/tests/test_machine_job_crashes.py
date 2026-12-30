"""**A crash between any two steps** (``core.machine_jobs``): each path of the web research machine, with the process dying
at every place where something is saved or is about to be, and carried on from the rows.

Two ways, because playing a whole job for each place is slow:

- **every path, turn by turn**: from the rows as they are before a turn (an agent ends, a person answers, the sweep), it is
  crashed at each place in it, started again, and must come to the very rows the turn makes when nothing goes wrong, with
  the same work done. From equal rows the rest goes the same way, since nothing else is remembered;
- **two paths whole**, on transactions that really commit: the job's end, its steps, events and work, against a run that
  never crashed."""

import copy

import pytest
from django.db import transaction

from core import job_blocks, machine_jobs, xstate_script
from core.models import JobAttempt, Project
from core.tests.job_paths import PATHS
from core.tests.job_world import Crash, World, crash_at, record, remembering

ASK = remembering(xstate_script._ask)


@pytest.fixture(autouse=True)
def asked_once(monkeypatch):
    monkeypatch.setattr(xstate_script, "_ask", ASK)


def world_of(path, monkeypatch) -> World:
    world = World(path)
    monkeypatch.setattr(job_blocks, "AGENTS", world)
    return world


def project_of(n: int = 0) -> Project:
    return Project.objects.create(slug=f"p{n}", name="P", repo_path=f"/nowhere/{n}")


def seen(project: Project, world: World):
    """All there is to see: the rows, the work done, and which agents were told to stop (twice is no harm)."""
    job = project.machine_jobs.first()
    return job and record(job), list(world.worked), len(set(world.stopped))


@pytest.mark.django_db
@pytest.mark.parametrize("name", PATHS)
def test_a_crash_in_any_turn_leaves_what_the_turn_leaves(name, monkeypatch):
    project, world = project_of(), world_of(PATHS[name], monkeypatch)
    crashes = 0
    for _ in range(100):
        rows, outside = transaction.savepoint(), copy.deepcopy(world.__dict__)

        def back():
            transaction.savepoint_rollback(rows)
            world.__dict__.update(copy.deepcopy(outside))

        with crash_at() as places:
            going = world.turn(project)
        wanted = seen(project, world)
        for place in range(1, len(places) + 1):
            back()
            with pytest.raises(Crash), crash_at(place):
                world.turn(project)
            machine_jobs.advance_project(project)  # started again: the sweep first
            found = seen(project, world)
            if found != wanted:  # it crashed before the turn was saved: it is done again
                world.turn(project)
                found = seen(project, world)
            assert found == wanted, f"a crash at {place} of {len(places)}: {places[place - 1]}"
            crashes += 1
        back()
        world.turn(project)
        if not going:
            break
    job = project.machine_jobs.get()
    assert job.status == "ended" and crashes > 20
    assert len(set(world.worked)) == len(world.worked)
    left = JobAttempt.objects.filter(task__block__job=job, status="left")
    assert set(world.stopped) == set(left.values_list("pk", flat=True))


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("name", ["straight", "cancelled-searching"])
def test_a_job_that_crashed_anywhere_ends_as_one_that_never_did(name, monkeypatch):
    def played(n: int, crash: int | None = None):
        project, world = project_of(n), world_of(PATHS[name], monkeypatch)
        with crash_at(crash) as places:
            try:
                world.play(project)
            except Crash:
                pass
        machine_jobs.advance_project(project)
        job = world.play(project)
        return record(job), world.worked, len(places)

    *wanted, places = played(0)
    assert places > 40
    for place in range(1, places + 1):
        *found, _ = played(place, place)
        assert found == wanted, f"after a crash at place {place} of {places}"
