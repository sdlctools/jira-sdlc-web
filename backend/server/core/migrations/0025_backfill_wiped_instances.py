"""Bring back the instances that were deleted before JSW-26 kept them, from the event log.

Every wipe and every worktree found gone left an ``instance.gone`` event (its key, n, path, ``wiped_by`` when the app
wiped it, the event's time, the old row's id); each app wipe also left ``instance_op.queued`` (by),
``instance_op.started`` and ``instance_op.finished`` (left, error) events. For each ``instance.gone``:

- the row again, ``wiped`` or ``gone``, under its old id when that id is free, its branch from a landing that names it;
- a wipe's op row from its events, its log linked when ``<JSW_DATA_ROOT>/instance-ops/<slug>-<KEY>-wipe-<stamp>.log``
  is still on disk (the one stamped nearest the op's start);
- the runs and landings of that worktree and issue left with no instance (``SET_NULL``) linked to it again, those
  since the previous row at the same path went.

Idempotent (a row already there for the event is left alone, and so are runs and landings linked to one). The reverse
drops every wiped and gone row, as the schema before JSW-26 had none: the ones this backfill made, and the ones wiped
or found gone after JSW-26 too, with all their ops (``CASCADE``; their runs and landings stay, with no instance). A
forward run again rebuilds a row from its ``instance.gone`` and only a wipe's op from its events: a later row's start,
stop and teardown ops are lost.
"""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import migrations

RETIRED = ("wiped", "gone")
STAMP_RE = re.compile(r"-wipe-(\d{8}-\d{6})Z?(?:-\d+)?\.log$")
# A log stamped further than this from its op's start isn't its (the oldest logs' stamps carry no zone).
LOG_SLACK = timedelta(hours=15)
WORKTREE_KINDS = ("executor", "reviewer")


def _free(model, pk):
    return pk if pk and not model.objects.filter(pk=pk).exists() else None


def _log_for(slug: str, key: str, at: datetime) -> str:
    folder = Path(settings.JSW_DATA_ROOT) / "instance-ops"
    best, distance = "", LOG_SLACK
    try:
        candidates = list(folder.glob(f"{slug}-{key}-wipe-*.log"))
    except OSError:
        return ""
    for path in candidates:
        m = STAMP_RE.search(path.name)
        if not m or not path.is_file():
            continue
        stamp = datetime.strptime(m.group(1), "%Y%m%d-%H%M%S").replace(tzinfo=UTC)
        if abs(stamp - at) <= distance:
            best, distance = str(path), abs(stamp - at)
    return best


def backfill(apps, schema_editor):
    Event = apps.get_model("core", "Event")
    Instance = apps.get_model("core", "Instance")
    InstanceOp = apps.get_model("core", "InstanceOp")
    Project = apps.get_model("core", "Project")
    Run = apps.get_model("core", "Run")
    Landing = apps.get_model("core", "Landing")

    since: dict[tuple[int, str], datetime] = {}  # the previous row at a path went then
    for gone in Event.objects.filter(type="instance.gone").order_by("id"):
        payload = gone.payload or {}
        path, key = str(payload.get("path") or ""), str(payload.get("key") or "")
        project = Project.objects.filter(pk=gone.project_id).first()
        if project is None or not path:
            continue
        after = since.get((project.pk, path))
        since[(project.pk, path)] = gone.created
        wiped = "wiped_by" in payload
        row = (Instance.objects.filter(project=project, worktree_path=path, retired_at=gone.created).first()
               or Instance.objects.filter(pk=gone.subject_id, worktree_path=path, state__in=RETIRED).first())
        if row is None:
            landing = (Landing.objects.filter(project=project, worktree_path=path, issue_key=key).exclude(branch="")
                       .order_by("-created").first())
            first_seen = (Event.objects.filter(type="instance.state", subject_type="Instance", subject_id=gone.subject_id,
                                               created__lte=gone.created).order_by("id").first())
            n = payload.get("n")
            row = Instance.objects.create(
                pk=_free(Instance, gone.subject_id), project=project, kind="issue", worktree_path=path,
                branch=landing.branch if landing is not None else "", issue_key=key[:40],
                n=n if isinstance(n, int) and n >= 0 else None, state="wiped" if wiped else "gone",
                checked_at=gone.created, retired_at=gone.created, retired_by=str(payload.get("wiped_by") or "")[:40])
            Instance.objects.filter(pk=row.pk).update(created=first_seen.created if first_seen else gone.created)
            if wiped:
                _wipe_op(Event, InstanceOp, project, row, key, gone)

        runs = Run.objects.filter(project=project, instance__isnull=True, kind__in=WORKTREE_KINDS, checkout_path=path,
                                  issue_key=key, created__lte=gone.created)
        landings = Landing.objects.filter(project=project, instance__isnull=True, worktree_path=path, issue_key=key,
                                          created__lte=gone.created)
        if after is not None:
            runs, landings = runs.filter(created__gt=after), landings.filter(created__gt=after)
        runs.update(instance=row)
        landings.update(instance=row)


def _wipe_op(Event, InstanceOp, project, row, key, gone):
    """The wipe's op row from its events: the latest wipe of ``key`` queued before the instance went."""
    queued = [e for e in Event.objects.filter(type="instance_op.queued", project=project, subject_type="InstanceOp",
                                              created__lte=gone.created).order_by("-id")
              if (e.payload or {}).get("action") == "wipe" and (e.payload or {}).get("key") == key]
    if not queued or InstanceOp.objects.filter(instance=row, action="wipe").exists():
        return
    asked = queued[0]
    events = {e.type: e for e in Event.objects.filter(subject_type="InstanceOp", subject_id=asked.subject_id,
                                                      id__gte=asked.id, id__lte=gone.id).order_by("id")}
    started, finished = events.get("instance_op.started"), events.get("instance_op.finished")
    said = (finished.payload or {}) if finished is not None else {}
    op = InstanceOp.objects.create(
        pk=_free(InstanceOp, asked.subject_id), instance=row, action="wipe",
        status=said.get("status") if said.get("status") in ("done", "failed") else "done",
        requested_by=str((asked.payload or {}).get("by") or "")[:40],
        started=started.created if started else None, finished=finished.created if finished else gone.created,
        error=str(said.get("error") or ""), left=[str(x) for x in said.get("left") or []],
        log_path=_log_for(project.slug, key, started.created if started else asked.created))
    InstanceOp.objects.filter(pk=op.pk).update(created=asked.created)


def drop(apps, schema_editor):
    apps.get_model("core", "Instance").objects.filter(state__in=RETIRED).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0024_keep_wiped_instances"),
    ]

    operations = [
        migrations.RunPython(backfill, drop),
    ]
