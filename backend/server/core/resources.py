"""The host resources every project's instances claim, side by side (docs/onboarding.md §5, §6.2; slice 5c, JSW-8).

Every project's ``stack.d/resources.conf`` (stack contract 4; a workspace's, its one member's: :func:`conf_path`) names its instances' ports and
names: ``NAME_PREFIX``, the instance ranges (``ISSUE_RANGE``, ``PLAYGROUND_RANGE``, ``JOB_RANGE``, ``TRIAL_RANGE``), the port block (``PORT_BASE``, ``PORT_COUNT``,
``PORTS_PER_INSTANCE``) and an optional ``SUBNET``. All projects' instances run on this one
machine, so no two may overlap. Whether they do is the plugin's to say, not the app's:

    stack-resources.sh check <the project's resources.conf>      (the stack plugin's, JSW-133)

with ``STACK_CONFS`` set to every other registered project's ``resources.conf``, plus
``JSW_STACK_CONFS_EXTRA`` (stacks on this machine the registry doesn't hold, e.g. ControlFreak's).
It compares the name prefix, the port block and the subnet against those, the host's listening
ports and its Docker networks, and prints statuscheck's table (``check | status | detail``); exit
1 on any FAIL, 2 on a ``resources.conf`` it can't read. The app keeps the rows and shows them.

The values are also read here (the contract's grammar: ``KEY=value`` lines and comments), only to
show them: the block, the subnet, each kind's range with the ports it covers (item 496), and each claimed N's ports
(``PORT_BASE + (N - 1) * PORTS_PER_INSTANCE``, the contract's formula, as the stack plugin's ``_stack.sh``
``stack_ports``).

``sync_project_resources`` runs with the instance sync (every 15 minutes, and on a staff
refresh) and keeps the result on ``Project.resources``; a page request only reads it.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .events import emit
from .instances import _run
from .models import Project
from .statuscheck import ROW_RE

CONF_LINE_RE = re.compile(r"^([A-Z][A-Z0-9_]*)=([^\s\"'$`\\]*)$")
CHECK_TIMEOUT_S = 60


def conf_path(project: Project) -> str:
    """The project's ``stack.d/resources.conf``; a workspace whose ``./stack`` hands its instances to a member's has
    none of its own (stack contract 4, JSW-151): the one member's, of its ``stack.d/stack.conf``'s ``MEMBERS``, that has
    one. "" when there is none, or several members have one (the contract refuses: which is a person's call)."""
    return conf_path_of(project.repo_path)


def conf_path_of(repo_path: str) -> str:
    """:func:`conf_path` for a checkout."""
    from . import stack_conf

    path = Path(repo_path) / "stack.d" / "resources.conf"
    if path.is_file():
        return str(path)
    found = [p for m in stack_conf.members_of(repo_path) if (p := Path(repo_path) / m / "stack.d" / "resources.conf").is_file()]
    return str(found[0]) if len(found) == 1 else ""


def extra_confs() -> list[str]:
    """``JSW_STACK_CONFS_EXTRA``'s files that exist (colon-separated, ``~`` expanded)."""
    paths = [os.path.expanduser(p.strip()) for p in settings.JSW_STACK_CONFS_EXTRA.split(":") if p.strip()]
    return [p for p in paths if os.path.isfile(p)]


def read_conf(path: str) -> tuple[dict[str, str], str]:
    """``(values, problem)``: the file's ``KEY=value`` lines, or the first line the contract's grammar refuses."""
    values = {}
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return {}, f"can't read {path}: {exc.strerror}"
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = CONF_LINE_RE.match(line)
        if not m:
            return {}, f"{path}:{n} is not KEY=value"
        values[m.group(1)] = m.group(2)
    return values, ""


def _int(values: dict, key: str) -> int | None:
    v = values.get(key, "")
    return int(v) if v.isdigit() else None


def summary(values: dict) -> dict:
    """What a conf claims, for the view: prefix, range, block, ports per instance, subnet, the main checkout's ports."""
    base, count, per = _int(values, "PORT_BASE"), _int(values, "PORT_COUNT"), _int(values, "PORTS_PER_INSTANCE")
    ranges = instance_ranges(values)
    lo = min((r[0] for r in ranges.values()), default=None)
    hi = max((r[1] for r in ranges.values()), default=None)
    if base is not None and count is None and None not in (per, hi):
        count = hi * per  # instance N's ports start at PORT_BASE + (N - 1) * per
    return {
        "name_prefix": values.get("NAME_PREFIX", ""),
        "instances": [lo, hi] if None not in (lo, hi) else None,  # the span of the ranges
        "ranges": ranges,
        "kinds": [{"kind": kind, "range": r, "ports": range_ports(values, r)} for kind, r in ranges.items()],
        "block": [base, base + count - 1] if base is not None and count else None,
        "ports_per_instance": per,
        "subnet": values.get("SUBNET", ""),
        # The main checkout's own fixed ports (DB_PORT, API_PORT, MAIN_WEB_PORT, …): shown, not checked.
        "main_ports": {k: int(v) for k, v in sorted(values.items())
                       if k.endswith("_PORT") and v.isdigit()},
    }


RANGE_KINDS = ("ISSUE", "PLAYGROUND", "JOB", "TRIAL")


def instance_ranges(values: dict) -> dict:
    """The stack contract's instance ranges (3), ``{"issue": [first, last], …}``, the well-formed ones only:
    whether they are aligned and disjoint is the plugin's check (``stack-resources.sh check``, its keys row)."""
    found = {}
    for kind in RANGE_KINDS:
        m = re.fullmatch(r"([1-9][0-9]{0,3})-([1-9][0-9]{0,3})", values.get(f"{kind}_RANGE", ""))
        if m:
            found[kind.lower()] = [int(m.group(1)), int(m.group(2))]
    return found


def range_ports(values: dict, r: list[int]) -> list[int] | None:
    """The ports a range's instances cover, ``[first N's first port, last N's last port]``; None without a block."""
    first, last = instance_ports(values, r[0]), instance_ports(values, r[1])
    return [first[0], last[1]] if first and last else None


def instance_ports(values: dict, n: int) -> list[int] | None:
    base, per = _int(values, "PORT_BASE"), _int(values, "PORTS_PER_INSTANCE")
    if base is None or not per:
        return None
    first = base + (n - 1) * per
    return [first, first + per - 1]


def run_check(path: str, others: list[str], cwd: str) -> dict:
    """``stack-resources.sh check <path>`` against ``others``: ``{exit_code, rows}`` or ``{exit_code, error}``.

    The plugin's contract: ``contract: stack-resources`` in the stack plugin's stack-resources.sh, its cases in
    ``skills/_shared/contracts/stack-resources.txt`` (``core/tests/test_contracts.py``).
    """
    script = settings.JSW_STACK_RESOURCES_SH
    env_others = ":".join(o for o in others if os.path.realpath(o) != os.path.realpath(path))
    code, out, err = _run(["env", f"STACK_CONFS={env_others}", "bash", str(script), "check", path], cwd,
                          CHECK_TIMEOUT_S)
    rows = []
    for line in out.splitlines():
        if m := ROW_RE.match(line.rstrip()):
            name, status, detail = m.groups()
            if name.strip() != "check":
                rows.append({"name": name.strip(), "status": status, "detail": detail.strip()})
    if code is None:
        return {"exit_code": None, "error": f"stack-resources.sh check timed out after {CHECK_TIMEOUT_S} s"}
    if not rows:
        return {"exit_code": code, "error": (err.strip() or out.strip() or f"exit {code}")[-600:]}
    return {"exit_code": code, "rows": rows}


def all_confs() -> list[str]:
    return [p for p in (conf_path(p) for p in Project.objects.order_by("slug")) if p] + extra_confs()


def sync_project_resources(project: Project) -> dict:
    """Read the project's ``resources.conf``, check it against every other stack, keep the result."""
    path = conf_path(project)
    result: dict = {"conf": path, "checked_at": timezone.now().isoformat()}
    if path:
        values, problem = read_conf(path)
        result["values"] = values
        result["summary"] = summary(values)
        result["check"] = {"exit_code": 2, "error": problem} if problem else run_check(path, all_confs(), project.repo_path)
    fails = [r["name"] for r in result.get("check", {}).get("rows", []) if r["status"] == "FAIL"]
    with transaction.atomic():
        row = Project.objects.select_for_update().get(pk=project.pk)
        before = [r["name"] for r in (row.resources or {}).get("check", {}).get("rows", []) if r["status"] == "FAIL"]
        row.resources = result
        row.save(update_fields=["resources"])
        if fails != before:
            emit("project.resources_checked", row, {"fails": fails, "before": before})
    project.resources = result
    return {"conf": bool(path), "fails": fails}


def clash_rows(project: Project) -> list[dict]:
    """The check's FAIL rows for the project as last checked."""
    return [r for r in (project.resources or {}).get("check", {}).get("rows", []) if r["status"] == "FAIL"]


def workspace_payload() -> dict:
    """Every registered project's claim and check, its claimed N's with their ports, and the extra stacks."""
    projects = []
    for p in Project.objects.order_by("slug").prefetch_related("instances"):
        res = p.resources or {}
        values = res.get("values") or {}
        projects.append({
            "slug": p.slug, "name": p.name, "jira_key": p.jira_key, "conf": res.get("conf", ""),
            # Read again from the values kept: a summary stored before a field was added (``kinds``) is complete at once.
            "checked_at": res.get("checked_at"), "summary": summary(values) if values else res.get("summary"),
            "check": res.get("check"),
            "instances": [
                {"n": i.n, "issue_key": i.issue_key, "state": i.state, "ports": instance_ports(values, i.n),
                 "conflicts": i.conflicts}
                for i in p.instances.all() if i.n is not None and not i.retired  # a kept row claims nothing (JSW-26)
            ],
        })
    extra = []
    for path in extra_confs():
        values, problem = read_conf(path)
        extra.append({"conf": path, "summary": summary(values) if not problem else None, "error": problem})
    return {"projects": projects, "extra": extra}
