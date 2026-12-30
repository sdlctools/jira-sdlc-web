"""The subscription's usage window (JSW-47, JSW-64, JSW-65): whether it is closed now, what waits for it, and what opens
it again. One station has one window, whatever its runs are for, so this belongs to no kind of job: jobs version 1
(``core.jobs``), the runs outside any job (``core.setup_runs``) and the liveness sweep all read it here.

| | |
| -- | -- |
| ``limit_hold`` | the window is closed now, and until when |
| ``release_window_waits`` | a project's queued runs that waited for it go, once it is open, or wait no longer than the reset that holds now (the sweep, each minute) |
| ``window_open`` | the user's word that it is open ("Resume now") |
| ``queued_resume`` | a limit-stopped run's resume that is queued already |
| ``paused`` | what a job shows while one of its runs waits for the reset |
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from .events import emit
from .models import Job, Project, Run


def limit_hold(now=None):
    """``(resets_at, window)`` while the usage window is closed now; None when it is open (JSW-47, JSW-64, JSW-65).

    A limit stop is the latest evidence about the window only until newer evidence exists: it holds while its reset is
    ahead and no run of the station started after it ended (its ``finished``) and itself ended without a limit stop (a
    resume of it, or any other run), and the user hasn't said since that the window is open (a ``WindowWord``: "Resume
    now", ``resume_now``). A later limit stop is newer evidence, judged the same way, so a stop after the word brings
    the hold back. The latest reset of the stops that still hold is the hold. Every reader (``queue_job_run``,
    ``paused``, ``release_window_waits``) takes it as is.

    **Only a run that made a request is evidence** (JSW-69): its ``usage`` (read from its stream at its end,
    ``run_costs.read_usage``) has ``turns`` above 0. A run that never reached the API (failed at its claim, cancelled
    before a request, found lost by liveness: its usage empty, ``{"unread": …}``, or no turns) says nothing about the
    window, though its claim stamped ``started``."""
    from django.db.models import Exists, IntegerField, OuterRef
    from django.db.models.fields.json import KeyTextTransform
    from django.db.models.functions import Cast

    from .models import WindowWord

    now = now or timezone.now()
    # The key's text cast to a number: a missing key and a JSON null are both SQL NULL, never > 0. ``usage__turns__gt``
    # isn't: on SQLite it compares a JSON null as the text 'null', which sorts above every number.
    turns = Cast(KeyTextTransform("turns", "usage"), IntegerField())
    reopened = (Run.objects.alias(turns=turns)
                .filter(started__isnull=False, started__gt=OuterRef("finished"), finished__isnull=False, turns__gt=0)
                .exclude(outcome="limit_stopped"))
    stops = Run.objects.filter(outcome="limit_stopped", limit_resets_at__gt=now).filter(~Exists(reopened))
    word = WindowWord.objects.order_by("-at").values_list("at", flat=True).first()
    if word is not None:
        stops = stops.filter(finished__gt=word)
    return stops.order_by("-limit_resets_at").values_list("limit_resets_at", "limit_window").first()


def release_window_waits(project: Project, now=None, *, by: str = "liveness", why: str = "",
                         word: bool = False) -> list[int]:
    """The project's queued runs waiting for the usage window (``not_before`` ahead: stamped from ``limit_hold``, or
    a limit resume's own reset) released once ``limit_hold`` holds nothing (JSW-64): ``not_before`` set to now, so the
    sensor requests them on its next tick and liveness counts their queued time from the release, with
    ``run.released`` (``by``, ``why``). Called on the liveness sweep's minute, and by "Resume now" (JSW-65) once the
    user's word opened the window.

    While a limit still holds, one that waits for a later reset than that one's (an older stop's, or another window's)
    moves up to it (backlog 113): that is when the window opens, whatever stopped it. The ids moved, either way."""
    from . import instance_guard
    from .setup_runs import event

    if instance_guard.is_instance():  # an instance leaves the main app's rows as they are (JSW-126)
        return []
    now = now or timezone.now()
    waiting = list(project.runs.filter(status="queued", not_before__gt=now).values_list("pk", flat=True))
    hold = limit_hold(now) if waiting else None
    until = hold[0] if hold is not None else now
    why = why or ("a later run proved the usage window reopened" if hold is None else
                  "the usage window opens before that: the limit that holds now resets then")
    released = []
    for pk in waiting:
        with transaction.atomic():
            run = Run.objects.select_for_update(of=("self",)).filter(pk=pk, status="queued", not_before__gt=until).first()
            if run is None:  # started, cancelled or released meanwhile, or it waits for no later than that
                continue
            was = run.not_before
            run.not_before = until
            run.save(update_fields=["not_before"])
            emit(event(run, "released"), run, {"key": run.issue_key, "job": run.job_id, "was": was.isoformat(),
                                               "not_before": until.isoformat(), "resume": run.limit_resume,
                                               "by": by, "why": why, **({"now": True} if word else {})})
        released.append(pk)
    return released


def window_open(*, by: str, run: Run | None = None, job: Job | None = None, now=None) -> list[int]:
    """The user's word that the usage window is open (JSW-65): recorded (``WindowWord``, ``limit.window_open``), then
    every queued run of the station still waiting for the window released (``release_window_waits``). If the window
    is in fact still closed, the runs stop on the limit again, and that stop, newer than the word, brings the hold
    back. The ids released."""
    from .models import WindowWord

    now = now or timezone.now()
    with transaction.atomic():
        word = WindowWord.objects.create(at=now, by=by[:40], run=run, job=job)
        emit("limit.window_open", word, {"by": by, "run": run.pk if run else None, "job": job.pk if job else None,
                                         "at": now.isoformat()})
    why = f"{by} said the usage window is open (Resume now)"
    released = []
    for project in Project.objects.all():
        released += release_window_waits(project, now, by=by, why=why, word=True)
    return released


def queued_resume(run: Run) -> Run | None:
    """The limit resume of ``run`` queued now (a revision of its session waiting to start), if any."""
    return run.revisions.filter(status="queued", limit_resume=True).order_by("-pk").first()


def paused(runs: list[Run], now=None) -> dict | None:
    """``{window, resumes_at}`` while one of ``runs`` (a job's) waits for the usage limit's reset (a resume queued not before
    it, or a run queued behind it); None otherwise."""
    now = now or timezone.now()
    waiting = [r for r in runs if r.status == "queued" and r.not_before and r.not_before > now]
    if not waiting:
        return None
    at = max(r.not_before for r in waiting)
    window = next((r.revises.limit_window for r in waiting if r.revises_id and r.revises.limit_window), "")
    if not window:
        hold = limit_hold(now)
        window = hold[1] if hold else ""
    return {"window": window or "five_hour", "resumes_at": at}
