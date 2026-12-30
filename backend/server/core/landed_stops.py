"""A landed issue's instance stops by itself (backlog item 181): once the issue's work is merged and landed, nobody needs
its services, and each instance left running holds memory and CPU.

One rule, ``refusal`` ("" when the app stops it now), and one caller of it, ``stop_landed``, run:

- as a landing's last step (``landing.run_landing``, for its issue), after the landing has ended: nothing here changes how
  it ended;
- at each read of the instances (``instances.sync_project_instances``) and after the machine's read that follows it
  (``machine.read_project``), for the project: a merge done by hand, on GitHub or from a terminal, and an instance that
  was busy when its issue landed.

**Only ever a stop** (``queue_op(…, "stop")``): the data, the worktree and the branch stay, and Start brings it back. A
wipe or a teardown is asked for by a person, never from here.

| never | because |
| -- | -- |
| a playground, a job's environment, the main checkout | only an ``issue`` row in a worktree of its own |
| an issue that hasn't landed | the machine's own word for this key (``landing.merged_by_machine``), or its landing's (``landing.landed``): a feature merged into its story's branch has landed, its story hasn't until its own landing |
| while the worktree is in use | ``busy``: a run live or queued there (a QA run, a chat's turn), a landing, an open merge screen, a linked subagent at work. The next read asks again; ``instance_ops.execute`` asks once more just before it stops |
| twice for one landing | ``settled``: a start or a stop asked for in the app since it landed. Somebody who starts it again keeps it |
| in an instance's app | ``instance_guard``, as every op |

The op is the record: asked for by ``instance_ops.LANDED_BY``, its ``reason`` ``landed`` in the API. A stop that fails is
shown as any op's failure and not asked for again; one that never ran ``./stack`` (no log: the worktree got busy, its
worker was lost) doesn't count, and the next read asks again. A start made in a terminal leaves no record here: made
after the landing and before the app ever stopped it, it is stopped, once.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime

from . import instance_ops, landing, liveness
from .instances import services
from .models import Instance

log = logging.getLogger(__name__)


def runs(instance: Instance) -> bool:
    """Whether something of it runs: all of it, or (``stopped``: ``./stack status`` found a service down) some of it."""
    if instance.n is None:
        return False
    return instance.state == "running" or instance.state == "stopped" and any(
        s["state"] in ("running", "answering") for s in services(instance.status_text, {}, True))


def landed_at(instance: Instance) -> datetime | None:
    """Since when its issue's work has landed, as far as the app knows; None while it hasn't. The latest of what can
    only be before or at it: a landing that merged, the merge found outside the app, the worktree's latest run."""
    project, key = instance.project, instance.issue_key
    if not landing.merged_by_machine(instance) and landing.landed(project, key) is None:
        return None
    known = [instance.created, instance.merged_outside_at]
    known += [finished for finished, status, merged in project.landings.filter(issue_key=key)
              .values_list("finished", "status", "merged") if status == "done" or merged]
    if (run := landing.latest_worktree_run(instance)) is not None:
        known.append(run.created)
    return max(at for at in known if at is not None)


def settled(instance: Instance, since: datetime) -> bool:
    """A start, or a stop that ran, was asked for in the app since it landed: the app has nothing more to say."""
    return any(action == "start" or log_path or status == "done" for action, status, log_path in
               instance.ops.filter(action__in=("start", "stop"), created__gte=since)
               .values_list("action", "status", "log_path"))


def busy(instance: Instance) -> str:
    """What uses the worktree now ("" for nothing): its instance is left running meanwhile."""
    from .merge_screen import open_session_refusal
    from .playground_agents import refusal as agents_refusal
    from .setup_runs import HOLDS_WORKTREE, JOB_KINDS

    run = instance.project.runs.filter(liveness.BUSY, kind__in=(*HOLDS_WORKTREE, *JOB_KINDS),
                                       checkout_path=instance.worktree_path).first()
    if run is not None:
        return f"a {run.get_kind_display()} run is {liveness.standing(run)} in this worktree (run {run.pk})"
    if (live := landing.live_landing(instance.project, instance.worktree_path)) is not None:
        return f"landing {live.pk} is {live.status}"
    return open_session_refusal(instance) or agents_refusal(instance)


def refusal(instance: Instance) -> str:
    """Why the app doesn't stop ``instance`` now ("" when it does): the module's table."""
    if instance.kind != "issue" or not instance.issue_key:
        return "not an issue's instance"
    if os.path.realpath(instance.worktree_path) == os.path.realpath(instance.project.repo_path):
        return "this is the main checkout"
    if instance.retired:
        return instance.retired_refusal
    if not runs(instance):
        return "nothing of it runs"
    since = landed_at(instance)
    if since is None:
        return f"{instance.issue_key} hasn't landed"
    if (op := instance_ops.live_op(instance)) is not None:
        return f"a {op.action} is {op.status}"
    if settled(instance, since):
        return "it was started or stopped since it landed"
    return busy(instance) or instance_ops.refusal(instance, "stop")


def stop_landed(project, key: str = "") -> list[str]:
    """Ask for the stop of each landed issue's instance of ``project`` (of ``key``'s only, when given) that the rule
    says to; the keys asked for. Never raises: what called it has done its own work, and the next read asks again."""
    asked = []
    rows = project.instances.filter(kind="issue").exclude(state__in=Instance.RETIRED).select_related("project")
    for instance in rows.filter(issue_key=key) if key else rows:
        try:
            if refusal(instance):
                continue
            instance_ops.queue_op(instance, "stop", by=instance_ops.LANDED_BY)
            asked.append(instance.issue_key)
        except instance_ops.OpRefused as exc:  # another op, asked for meanwhile
            log.info("%s landed, its instance isn't stopped now: %s", instance.issue_key, exc)
        except Exception:  # noqa: BLE001
            log.exception("%s landed: stop its instance", instance.issue_key)
    return asked
