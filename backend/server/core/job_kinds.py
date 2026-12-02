"""Job kinds (JSW-63, jobs slice 2): the skills jobs run, each added on purpose with its card (``models.JobKind``).

**No scanning.** The app never looks for skills on the machine: a skill becomes a kind only when the user adds it, by
its **reference**, and the app checks that one skill (``check``):

| reference | resolved to (the first that holds a ``SKILL.md``) | invoked as |
| -- | -- | -- |
| a bare name (``architecture-review``) | the project's ``.claude/skills/<name>`` (with no project: any registered project's), then the user's ``~/.claude/skills/<name>`` | ``/<name>`` |
| ``plugin:skill`` | the plugin's ``skills/<skill>``: ``jira-sdlc`` is the app's own (``JSW_PLUGIN_ROOT``, which every run loads), another an installed plugin (``~/.claude/plugins/installed_plugins.json``) | ``/plugin:skill`` |
| a folder's absolute path (or its ``SKILL.md``'s) | that folder | ``/<its frontmatter name>`` when that name resolves to the same folder; else **followed**: its manager is told to read that ``SKILL.md`` and follow it (``jobs.manager_note``) |

The check reads the skill's frontmatter (``name``, ``description``) and whether it declares the **jsw job contract**:
``metadata: {jsw-job: "1"}`` (``CONTRACT_KEY``; ``metadata`` is the Agent Skills format's map for a tool's own keys).
A skill that declares it knows the ``jsw job`` verbs itself (plan, agents, report); one that doesn't still runs as a job
(the app's step texts tell every manager the verbs), and its card says so. The check is never a gate beyond "it
exists": a kind whose skill went missing shows so, and a job of it is refused at its start, naming where it looked.

``~/.claude`` is ``JSW_CLAUDE_DIR`` when set (the tests' scratch folder), the runs' user's home otherwise.

A kind's card holds the defaults New job fills in: team, who drives, arguments, and (JSW-101) the environment its jobs' runs
work in (``main``, ``worktree``, ``instance``; ``core.jobs``).

Writes (``create_kind``, ``update_kind``, ``remove_kind``) emit ``job_kind.created``, ``job_kind.updated``,
``job_kind.removed``. Removing one nulls its jobs' ``kind``: each job keeps what it ran (``Job.skill``, ``args``).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction

from .events import emit
from .models import JobKind, Project, Team

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,39}$")
BARE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
PLUGIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]{0,99}):([A-Za-z0-9][A-Za-z0-9._-]{0,99})$")
APP_PLUGIN = "jira-sdlc"
CONTRACT_KEY = "jsw-job"
CONTRACT_VERSION = "1"
REF_MAX, TITLE_MAX, PURPOSE_MAX, ARGS_MAX = 500, 200, 4000, 4000
FIELDS = {"skill", "name", "title", "purpose", "manager_seat", "agent_role", "team", "drive", "args", "environment"}
DRIVES = [d for d, _ in JobKind.DRIVES]


class KindRefused(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def claude_dir() -> Path:
    return Path(os.path.expanduser(os.environ.get("JSW_CLAUDE_DIR", "~/.claude")))


# --- the frontmatter ---------------------------------------------------------------------------------------------------


def _scalar(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def frontmatter(text: str) -> dict | None:
    """A ``SKILL.md``'s frontmatter as the Agent Skills format writes it: top-level ``key: value`` (a quoted scalar, a
    folded ``>`` or literal ``|`` block) and one level of map (``metadata:``). None when the file has none."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        return None
    out: dict = {}
    body = lines[1:end]
    i = 0
    while i < len(body):
        line = body[i]
        i += 1
        if not line.strip() or line.lstrip().startswith("#") or line[0] in " \t":
            continue
        key, sep, value = line.partition(":")
        if not sep:
            continue
        key, value = key.strip(), value.strip()
        taken = 0
        for b in body[i:]:
            if b.strip() == "" or b[0] in " \t":
                taken += 1
            else:
                break
        nested = body[i:i + taken]
        i += taken
        if value in (">", "|", ">-", "|-", ">+", "|+"):
            parts = [b.strip() for b in nested]
            out[key] = (" " if value.startswith(">") else "\n").join(p for p in parts if p).strip()
        elif value == "" and nested:
            mapping = {}
            for b in nested:
                k, s, v = b.strip().partition(":")
                if s and k:
                    mapping[k.strip()] = _scalar(v)
            out[key] = mapping
        else:
            out[key] = _scalar(" ".join(p for p in [value, *(b.strip() for b in nested)] if p))
    return out


# --- resolving one reference ---------------------------------------------------------------------------------------------


def _has_skill(folder: Path) -> bool:
    return (folder / "SKILL.md").is_file()


def _plugin_roots(plugin: str) -> list[Path]:
    if plugin == APP_PLUGIN:
        return [Path(settings.JSW_PLUGIN_ROOT)]
    try:
        installed = json.loads((claude_dir() / "plugins" / "installed_plugins.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    roots = []
    for key, entries in (installed.get("plugins") or {}).items():
        if key.split("@", 1)[0] != plugin or not isinstance(entries, list):
            continue
        roots += [Path(e["installPath"]) for e in entries if isinstance(e, dict) and e.get("installPath")]
    return roots


def _bare_places(name: str, project: Project | None) -> list[tuple[Path, str]]:
    projects = [project] if project is not None else list(Project.objects.order_by("slug"))
    places = [(Path(p.repo_path) / ".claude" / "skills" / name, f"project {p.slug}") for p in projects if p.repo_path]
    return [*places, (claude_dir() / "skills" / name, "user")]


def locate(ref: str, project: Project | None = None) -> tuple[Path | None, str, list[str]]:
    """``(folder, where, looked)``: the folder holding the skill ``ref`` names (None: not found), where it was found
    (``project <slug>``, ``user``, ``plugin <name>``, ``path``), and every place looked."""
    if ref.startswith(("/", "~")):
        folder = Path(ref).expanduser()
        if folder.name == "SKILL.md":
            folder = folder.parent
        return (folder if _has_skill(folder) else None), "path", [str(folder)]
    if m := PLUGIN_RE.match(ref):
        plugin, skill = m.groups()
        places = [(root / "skills" / skill, f"plugin {plugin}") for root in _plugin_roots(plugin)]
    elif BARE_RE.match(ref):
        places = _bare_places(ref, project)
    else:
        return None, "", []
    for folder, where in places:
        if _has_skill(folder):
            return folder, where, [str(f) for f, _ in places]
    return None, "", [str(f) for f, _ in places]


def check(ref, project: Project | None = None) -> dict:
    """What the card shows of the skill ``ref`` names, read now: ``{skill, found, where, path, looked, name,
    description, contract, invoke, problems}``. ``invoke`` is ``/<name>`` when the run can invoke it, "" when its
    manager follows the file instead; ``problems`` the reasons it isn't a clean skill (the first, when not found)."""
    if not isinstance(ref, str) or not ref.strip():
        raise KindRefused("skill: the skill's name as Claude Code invokes it (architecture-review, plugin:skill) or "
                          "its folder's absolute path")
    ref = ref.strip()
    if len(ref) > REF_MAX:
        raise KindRefused(f"skill is longer than {REF_MAX} characters")
    if not ref.startswith(("/", "~")):
        ref = ref.lstrip("/")
        if not (BARE_RE.match(ref) or PLUGIN_RE.match(ref)):
            raise KindRefused("skill: a name as invoked (architecture-review, or plugin:skill), or a folder's absolute "
                              "path")
    folder, where, looked = locate(ref, project)
    out = {"skill": ref, "found": folder is not None, "where": where, "path": str(folder) if folder else None,
           "looked": looked, "name": "", "description": "", "contract": False, "invoke": "", "problems": []}
    if folder is None:
        out["problems"].append(f"no SKILL.md at {', '.join(looked) or 'any place a skill lives'}")
        return out
    try:
        meta = frontmatter((folder / "SKILL.md").read_text(encoding="utf-8", errors="replace"))
    except OSError as exc:
        meta = None
        out["problems"].append(f"its SKILL.md can't be read: {exc}")
    if meta is None:
        meta = {}
        out["problems"].append("its SKILL.md has no frontmatter (name, description)")
    name = meta.get("name") if isinstance(meta.get("name"), str) else ""
    description = meta.get("description") if isinstance(meta.get("description"), str) else ""
    metadata = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
    out.update(name=name, description=description, contract=str(metadata.get(CONTRACT_KEY, "")) == CONTRACT_VERSION)
    if not name:
        out["problems"].append("its frontmatter has no name")
    if not description:
        out["problems"].append("its frontmatter has no description")
    if where == "path":
        # Invoked by its name only when that name finds this same folder; else its manager follows the file.
        if name and BARE_RE.match(name):
            same, _, _ = locate(name, project)
            if same is not None and same.resolve() == folder.resolve():
                out["invoke"] = f"/{name}"
    else:
        out["invoke"] = f"/{ref}"
        if name and name != ref.split(":")[-1]:
            out["problems"].append(f"its frontmatter names it {name}, not {ref.split(':')[-1]}")
    return out


# --- reading -----------------------------------------------------------------------------------------------------------


def payload(kind: JobKind, *, checked: bool = True) -> dict:
    from .teams import brief

    return {
        "id": kind.pk, "name": kind.name, "title": kind.title, "purpose": kind.purpose, "skill": kind.skill,
        "manager_seat": kind.manager_seat, "agent_role": kind.agent_role,
        "defaults": {"team": brief(kind.team), "drive": kind.drive, "args": kind.args, "environment": kind.environment},
        "by": kind.by, "created": kind.created, "updated": kind.updated, "jobs": kind.jobs.count(),
        **({"check": check(kind.skill)} if checked else {}),
    }


def listing() -> dict:
    """``GET jobs/kinds/``: every kind with its card and its skill's check, and what a card's fields may hold."""
    from .jobs import AGENT_ROLES

    kinds = list(JobKind.objects.select_related("team").order_by("name"))
    from .jobs import ENVIRONMENTS, EXTENDED

    return {"kinds": [payload(k) for k in kinds], "seats": list(Team.ROLES), "agent_roles": list(AGENT_ROLES),
            "drives": DRIVES, "environments": list(ENVIRONMENTS), "tools": list(EXTENDED),
            "contract": {"key": CONTRACT_KEY, "version": CONTRACT_VERSION}}


def find(value) -> JobKind:
    """The kind a start names: its id, or its name."""
    if isinstance(value, bool) or value in (None, ""):
        raise KindRefused("kind: a kind's name or id")
    query = JobKind.objects.select_related("team")
    kind = query.filter(pk=value).first() if isinstance(value, int) else (
        query.filter(name=value.strip()).first() if isinstance(value, str) else None)
    if kind is None:
        raise KindRefused(f"no job kind {value} (jsw job kinds lists them; add one in Jobs → Kinds)")
    return kind


# --- writing -----------------------------------------------------------------------------------------------------------


def _text(data: dict, field: str, limit: int) -> str:
    value = data.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise KindRefused(f"{field} must be a string")
    value = value.strip()
    if len(value) > limit:
        raise KindRefused(f"{field} is longer than {limit} characters")
    return value


def _checked(data, current: JobKind | None) -> tuple[dict, dict | None]:
    """``(fields to write, the skill's check when the skill is named)``, checked: ``KindRefused`` otherwise."""
    from .jobs import AGENT_ROLES
    from .teams import TeamRefused, pick

    if not isinstance(data, dict):
        raise KindRefused("body must be an object")
    unknown = sorted(set(data) - FIELDS)
    if unknown:
        raise KindRefused(f"unknown field(s): {', '.join(unknown)}")
    fields: dict = {}
    found = None
    if "skill" in data or current is None:
        found = check(data.get("skill"))
        if not found["found"]:
            raise KindRefused(f"skill {found['skill']}: {found['problems'][0]}")
        fields["skill"] = found["skill"]
    if "name" in data or current is None:
        name = _text(data, "name", 40)
        if not name and found is not None:  # the skill's own name, else its reference's last part
            name = (found["name"] or Path(found["skill"]).name.split(":")[-1]).lower()
        if not NAME_RE.match(name):
            raise KindRefused("name: lowercase letters, digits, '.', '_' or '-', at most 40 (architecture-review)")
        if JobKind.objects.filter(name=name).exclude(pk=current.pk if current else None).exists():
            raise KindRefused(f"name: another kind is named {name}")
        fields["name"] = name
    if "title" in data or current is None:
        fields["title"] = _text(data, "title", TITLE_MAX) or fields.get("name") or current.name
    if "purpose" in data or current is None:
        fields["purpose"] = _text(data, "purpose", PURPOSE_MAX) or (found["description"][:PURPOSE_MAX]
                                                                   if found and current is None else "")
    if "manager_seat" in data:
        if data["manager_seat"] not in Team.ROLES:
            raise KindRefused(f"manager_seat must be one of {', '.join(Team.ROLES)}")
        fields["manager_seat"] = data["manager_seat"]
    if "agent_role" in data:
        if data["agent_role"] not in AGENT_ROLES:
            raise KindRefused(f"agent_role must be one of {', '.join(AGENT_ROLES)} (the manager's seat is its own)")
        fields["agent_role"] = data["agent_role"]
    if "drive" in data:
        if data["drive"] not in DRIVES:
            raise KindRefused(f"drive must be one of {', '.join(DRIVES)} (a terminal job is started from its "
                              "conversation)")
        fields["drive"] = data["drive"]
    if "args" in data:
        fields["args"] = _text(data, "args", ARGS_MAX)
    if "environment" in data:  # JSW-101: where its jobs' runs work by default
        from .jobs import ENVIRONMENTS

        if data["environment"] not in ENVIRONMENTS:
            raise KindRefused(f"environment must be one of {', '.join(ENVIRONMENTS)}")
        fields["environment"] = data["environment"]
    if "team" in data:
        try:
            fields["team"] = pick(data["team"])
        except TeamRefused as exc:
            raise KindRefused(str(exc)) from None
    return fields, found


def _event(kind: JobKind) -> dict:
    return {"name": kind.name, "skill": kind.skill, "title": kind.title}


def create_kind(data, *, by: str) -> JobKind:
    with transaction.atomic():
        fields, _ = _checked(data, None)
        kind = JobKind.objects.create(**fields, by=by[:40])
        emit("job_kind.created", kind, {"by": by, **_event(kind)})
    return kind


def update_kind(kind: JobKind, data, *, by: str) -> JobKind:
    with transaction.atomic():
        kind = JobKind.objects.select_for_update().get(pk=kind.pk)
        fields, _ = _checked(data, kind)
        changed = sorted(k for k, v in fields.items() if getattr(kind, k) != v)
        for key in changed:
            setattr(kind, key, fields[key])
        if changed:
            kind.save()
            emit("job_kind.updated", kind, {"by": by, "changed": changed, **_event(kind)})
    return kind


def remove_kind(kind: JobKind, *, by: str) -> None:
    """The kind goes; its past jobs stay readable (each keeps what it ran), their ``kind`` nulled."""
    with transaction.atomic():
        kind = JobKind.objects.select_for_update().get(pk=kind.pk)
        jobs = kind.jobs.count()
        emit("job_kind.removed", kind, {"by": by, "jobs": jobs, **_event(kind)})
        kind.delete()
