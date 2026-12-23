from rest_framework import serializers

from .models import Branch, Commit, Conversation, Event, Instance, JiraIssue, JiraStatusChange, Project, Worktree


def done_status(project, cache: dict) -> str:
    """The project's Done (``STATUS_DONE`` in its team config, else "Done"), read once per ``cache``."""
    from .jst_config import read_team_config

    if project.pk not in cache:
        cache[project.pk] = (read_team_config(project.repo_path) or {}).get("STATUS_DONE") or "Done"
    return cache[project.pk]


class ProjectSerializer(serializers.ModelSerializer):
    counts = serializers.SerializerMethodField()

    class Meta:
        model = Project
        fields = [
            "id", "slug", "name", "repo_path", "jira_key", "jira_url", "statuses", "kind", "members", "remote",
            "default_base_branch", "production_branch", "current_branch", "tip_sha", "commit_count",
            "collects_conversations", "imported_at", "synced_at", "jira_synced_at", "jira_full_synced_at",
            "conversations_synced_at", "counts",
        ]

    def get_counts(self, obj):
        return {
            "commits": obj.commit_count if obj.commit_count is not None else obj.commits.count(),
            "issues": obj.issues.count(),
            "conversations": obj.conversations.count() if obj.collects_conversations else None,
            "branches": obj.branches.count(),
            "worktrees": obj.worktrees.count(),
        }


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = ["name"]


class WorktreeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Worktree
        fields = ["path", "head", "branch", "locked", "prunable"]


class InstanceSerializer(serializers.ModelSerializer):
    """An instance, its latest op, and why each action can't be asked for now ("" = it can; slice 5b). A wiped or gone
    row (JSW-26) reads no git and no worktree: ``behind`` is empty, every refusal its ``retired_refusal``, and ``ops``
    its whole record."""

    last_op = serializers.SerializerMethodField()
    refusals = serializers.SerializerMethodField()
    last_run = serializers.SerializerMethodField()
    last_review = serializers.SerializerMethodField()
    last_qa = serializers.SerializerMethodField()
    issue = serializers.SerializerMethodField()
    last_landing = serializers.SerializerMethodField()
    landing_refusal = serializers.SerializerMethodField()
    behind = serializers.SerializerMethodField()
    machine = serializers.SerializerMethodField()
    merge = serializers.SerializerMethodField()
    ops = serializers.SerializerMethodField()
    read_only = serializers.SerializerMethodField()
    job = serializers.SerializerMethodField()
    playground = serializers.SerializerMethodField()
    chat_turns = serializers.SerializerMethodField()
    linked_agents = serializers.SerializerMethodField()
    services = serializers.SerializerMethodField()

    class Meta:
        model = Instance
        fields = ["id", "kind", "worktree_path", "branch", "issue_key", "n", "state", "owner", "home", "status_exit",
                  "status_text", "conflicts", "urls", "checked_at", "last_op", "refusals", "last_run", "last_review", "last_qa",
                  "issue", "last_landing", "landing_refusal", "behind", "machine", "merge", "created", "retired_at", "retired_by",
                  "ops", "read_only", "job", "playground", "chat_turns", "linked_agents", "services"]

    def get_services(self, obj):
        """Its services, read from ``./stack status``'s report and its URLs (``core.instances.services``): the
        playground page's Services block. Empty for a retired row."""
        from .instances import services

        return [] if obj.retired else services(obj.status_text, obj.urls, obj.state == "running")

    def _light(self, obj) -> bool:
        """The issue view's read (JSW-23) gives the costly fields to the instance it shows only (``full_ids``)."""
        full = self.context.get("full_ids")
        return full is not None and obj.pk not in full

    def get_last_landing(self, obj):
        """Its issue's latest landing (JSW-21): queued behind others, merging, landed or stopped."""
        from .landing import landing_payload

        return landing_payload(obj.own_landings().order_by("-created").first())

    def get_landing_refusal(self, obj):
        """Why Merge can't be asked for now ("" = it can); null when this read doesn't show it (``_light``)."""
        from .landing import refusal

        return None if self._light(obj) else refusal(obj)

    def get_machine(self, obj):
        """The story machine's kept answer for the worktree's issue (``machine_payload``), null when never read."""
        return machine_payload(obj)

    def get_merge(self, obj):
        """Merge conflicts (JSW-32): the pause (the machine's ``conflict``), the base rows that conflict, the pairwise
        warnings (another live issue's branch, by its key), as ``repos.sh conflicts`` last read them. No git runs here."""
        from .conflicts import summary

        return summary(obj)

    def get_behind(self, obj):
        """The landed base tips its branch doesn't contain (JSW-21), read locally: ``[{repo, base, key, sha}]``."""
        from .landing import behind, latest_tips

        if self._light(obj):
            return None
        if obj.retired:  # its worktree is gone: no git to read (JSW-26)
            return []
        cache = self.context.setdefault("_landed", {})
        if obj.project_id not in cache:
            cache[obj.project_id] = (latest_tips(obj.project), set(
                obj.project.landings.filter(status="done").values_list("issue_key", flat=True)))
        tips, landed = cache[obj.project_id]
        return behind(obj, tips, landed) if tips else []

    def get_job(self, obj):
        """A job's environment (``kind`` ``job``, JSW-101): its job, ``{id, title, state}``; null for an issue's row."""
        if obj.kind != "job":
            return None
        from .models import Job

        job = Job.objects.filter(env=obj).values("id", "title", "state").first()
        return dict(job) if job else None

    def get_playground(self, obj):
        """A playground (``kind`` ``playground``, JSW-122): ``{name, made}`` (``made``: its make said where its worktree
        is); null for any other row."""
        if obj.kind != "playground":
            return None
        from .playgrounds import made, name_of

        return {"name": name_of(obj), "made": made(obj)}

    def get_chat_turns(self, obj):
        """How many turns its playground chat has (JSW-124, ``core.playground_chat``): a converted playground's issue
        view shows the chat when it has any."""
        return obj.runs.filter(kind="playground").count()

    def get_linked_agents(self, obj):
        """How many leads' subagents were linked to it as a playground (``core.playground_agents``): its issue view shows
        them after Convert, with or without a chat."""
        return obj.agent_links.count()

    def get_issue(self, obj):
        """The issue's Jira status as last synced, and whether it is the project's Done (``STATUS_DONE``):
        a wipe's confirm warns when it isn't (JSW-14). ``status`` is "" when the sync hasn't seen the issue."""
        from .models import JiraIssue

        if not obj.issue_key:
            return None
        done = done_status(obj.project, self.context.setdefault("_done_status", {}))
        status = JiraIssue.objects.filter(key=obj.issue_key).values_list("status", flat=True).first() or ""
        return {"status": status, "done": status != "" and status == done}

    def get_last_op(self, obj):
        from .instance_ops import op_payload

        return op_payload(obj.ops.order_by("-created").first())

    def get_last_run(self, obj):
        """Its worktree's latest executor run (slice 6a)."""
        from .setup_runs import payload

        return payload(obj.own_runs().filter(kind="executor").order_by("-created").first())

    def get_last_review(self, obj):
        """Its worktree's latest reviewer run (slice 6c)."""
        from .setup_runs import payload

        return payload(obj.own_runs().filter(kind="reviewer").order_by("-created").first())

    def get_last_qa(self, obj):
        """Its worktree's latest QA run (JSW-51)."""
        from .setup_runs import payload

        return payload(obj.own_runs().filter(kind="qa").order_by("-created").first())

    def get_ops(self, obj):
        """A kept (wiped or gone) row's ops, newest first: its record (JSW-26); null for a live row, whose ``last_op``
        is what it shows."""
        from .instance_ops import ops_payload

        return ops_payload(obj) if obj.retired else None

    def get_refusals(self, obj):
        from .instance_ops import UI_ACTIONS, refusal

        return {action: refusal(obj, action) for action in UI_ACTIONS}

    def get_read_only(self, obj):
        """Why this app doesn't act on the row ("" = it does): on an instance, never (JSW-126). The UI shows such a
        row's actions disabled, with the hint, rather than hiding them."""
        from .instance_guard import is_instance, refusal

        if not is_instance():  # the main app: no query for the path below
            return ""
        return refusal("act on a worktree", key=obj.issue_key, path=f"/projects/{obj.project.slug}/instances")


class KeptInstanceSerializer(serializers.ModelSerializer):
    """A wiped or gone row in the Instances list (JSW-26): its own fields only, and what its wipe left, so the tab's
    poll costs the same however many rows are kept. Its record (ops, runs, landing) is read when the row is opened
    (``instances/<id>/``). ``left``: null when no wipe of it finished; needs the ``done_wipes`` prefetch
    (``kept_instances``)."""

    left = serializers.SerializerMethodField()

    class Meta:
        model = Instance
        fields = ["id", "kind", "worktree_path", "branch", "issue_key", "n", "state", "home", "created", "retired_at",
                  "retired_by", "left"]

    def get_left(self, obj):
        wipes = obj.done_wipes
        return wipes[0].left if wipes else None


def machine_payload(instance: Instance) -> dict | None:
    """The story machine's last answer for the instance's issue (``repos.sh next``, kept on its ``MachineAnswer``;
    JSW-93: it replaced ``repos.sh gate``'s ``gate``), null when never read: ``state`` as read (``unknown`` included),
    ``known`` the last complete one, its ``reason``, ``read_at``, ``error`` (why the latest read failed: the answer is
    the one before); ``merged``: it reads merged after the worktree's latest run, so its PRs landed (by the app or by
    hand) and Merge isn't offered; ``outside_at``: when the app found it merged with no landing of its own behind it
    (JSW-44), else null."""
    from .landing import merged_by_machine
    from .machine import answer_of

    answer = answer_of(instance.project, instance.issue_key) if instance.issue_key else None
    if answer is None:
        return None
    merged = merged_by_machine(instance)
    # JSW-44: no landing of the app's merged it (by hand on GitHub, a session's own gh): the card says so.
    return {"state": answer.state, "known": answer.known, "reason": (answer.answer or {}).get("reason", ""),
            "read_at": answer.read_at, "error": answer.error, "merged": merged,
            "outside_at": instance.merged_outside_at if merged else None}


def kept_instances(project):
    """The project's kept rows for ``KeptInstanceSerializer``, in two queries whatever their number."""
    from django.db.models import Prefetch

    from .models import InstanceOp

    wipes = InstanceOp.objects.filter(action="wipe", status="done").order_by("-finished", "-pk")
    return (project.instances.filter(state__in=Instance.RETIRED)
            .prefetch_related(Prefetch("ops", queryset=wipes, to_attr="done_wipes")))


class CommitSerializer(serializers.ModelSerializer):
    class Meta:
        model = Commit
        fields = ["sha", "author", "date", "subject", "parents", "refs"]


class StatusChangeSerializer(serializers.ModelSerializer):
    class Meta:
        model = JiraStatusChange
        fields = ["at", "from_status", "to_status"]


class JiraIssueSerializer(serializers.ModelSerializer):
    project = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    status_changes = StatusChangeSerializer(many=True, read_only=True)
    # JSW-96: "epic", "story" or "issue" (``stories.kinds_of``): the page its links open. A list passes the page's
    # kinds in ``context["kinds"]`` (one read per project); one issue reads its own.
    kind = serializers.SerializerMethodField()

    class Meta:
        model = JiraIssue
        fields = [
            "key", "project", "summary", "type", "status", "assignee", "priority", "parent_key",
            "created", "updated", "status_changes", "kind",
        ]

    def get_kind(self, obj) -> str:
        from .stories import kinds_of

        kinds = self.context.get("kinds")
        return kinds[obj.pk] if kinds is not None and obj.pk in kinds else kinds_of([obj])[obj.pk]


class ConversationSerializer(serializers.ModelSerializer):
    """The figures every assistant has, and under ``assistant`` its own (``ASSISTANT_FIELDS``)."""

    project = serializers.SlugRelatedField(slug_field="slug", read_only=True)
    token_total = serializers.IntegerField(read_only=True, allow_null=True)
    assistant = serializers.SerializerMethodField()

    class Meta:
        model = Conversation
        # ``id`` too: the viewer opens a conversation by it (``conversations/<id>/transcript/``, slice 4c).
        fields = "__all__"

    def get_assistant(self, obj) -> dict:
        return obj.assistant_fields()


class EventSerializer(serializers.ModelSerializer):
    """An event as ``docs/events.md`` gives it: ``project`` its id, ``project_slug`` its slug (null for none)."""

    project_slug = serializers.SerializerMethodField()

    class Meta:
        model = Event
        fields = ["id", "type", "project", "project_slug", "issue_key", "subject_type", "subject_id", "payload", "created"]

    def get_project_slug(self, event) -> str | None:
        return event.project.slug if event.project_id else None
