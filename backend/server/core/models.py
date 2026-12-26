"""jira-sdlc-web's entities (docs/architecture.md §5).

Two kinds of rows:

- **The read model** (``Project``'s git and Jira facts, ``Branch``, ``Worktree``,
  ``Commit``, ``JiraIssue``, ``JiraStatusChange``, ``Conversation``,
  ``SessionCost``): what Jira, git and the assistants' transcripts say. Written
  only by the import and the sync jobs; Jira and git stay the system of record.
- **The app's own rows** (``Event``, ``StatusCheck``, ``SetupAction``, later instances and runs): the
  system of record for what the app itself does.

Unmeasured is not zero: a conversation metric the profiler could not read is
null, never 0 (the GitHub Web Viewer's rule, kept).
"""

import contextlib
import contextvars

from django.db import models
from django.utils import timezone


class Project(models.Model):
    """One repository managed with the jira-sdlc plugin.

    Its config fields (``jira_key``, ``statuses``, ``members``) mirror the project's
    ``.jst/jira-sdlc-tools.env``: refreshed from that file on registration, after the app writes
    it, and on every git sync (``core.jst_config.config_fields``). Its two branch fields are a display
    copy of what its ``stack.d/stack.conf`` records (JSW-148, ``core.stack_branches.cache_fields``), refreshed
    at the same moments, "" when it records none; nothing that acts reads them: it reads the document.
    """

    KINDS = [("single", "single repository"), ("submodules", "submodules (stack.d/stack.conf's MEMBERS)")]

    slug = models.SlugField(max_length=80, unique=True)
    name = models.CharField(max_length=200)
    repo_path = models.CharField(max_length=500, help_text="the main checkout on this machine")
    # Jira (from the project's .jst/jira-sdlc-tools.env, never its .local.env)
    jira_key = models.CharField(max_length=20, blank=True)
    jira_url = models.CharField(max_length=300, blank=True, help_text="the site's browse host")
    statuses = models.JSONField(default=list, blank=True, help_text="the board's workflow statuses")
    kind = models.CharField(max_length=20, choices=KINDS, default="single")
    members = models.JSONField(default=list, blank=True, help_text="stack.d/stack.conf's MEMBERS (JSW-151): the member submodules' paths, a display copy")
    # git
    remote = models.CharField(max_length=500, blank=True)
    # A display copy of stack.d/stack.conf's branches (JSW-148, JSW-151): shown, never acted on.
    default_base_branch = models.CharField(max_length=200, blank=True)
    production_branch = models.CharField(max_length=200, blank=True)
    current_branch = models.CharField(max_length=200, blank=True)
    tip_sha = models.CharField(max_length=40, blank=True)
    commit_count = models.PositiveIntegerField(null=True, blank=True)
    # Whether the project's sessions are collected at all: False means "never swept", which is
    # not the same as "swept and found nothing".
    collects_conversations = models.BooleanField(default=False)
    imported_at = models.DateTimeField(null=True, blank=True, help_text="the GitHub Web Viewer import")
    synced_at = models.DateTimeField(null=True, blank=True)
    jira_synced_at = models.DateTimeField(null=True, blank=True)
    jira_full_synced_at = models.DateTimeField(null=True, blank=True)
    conversations_synced_at = models.DateTimeField(null=True, blank=True)
    instances_synced_at = models.DateTimeField(null=True, blank=True)
    resources = models.JSONField(
        default=dict, blank=True, help_text="its stack.d/resources.conf and the plugin's check of it (slice 5c)")
    instances_requested_at = models.DateTimeField(
        null=True, blank=True, help_text="a human asked for the instances to be read again (slice 5a)")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return self.slug


class Branch(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="branches")
    name = models.CharField(max_length=300)

    class Meta:
        ordering = ["project", "name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="uniq_branch")]

    def __str__(self):
        return f"{self.project.slug}:{self.name}"


class Worktree(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="worktrees")
    path = models.CharField(max_length=500)
    head = models.CharField(max_length=40, blank=True)
    branch = models.CharField(max_length=300, blank=True)
    locked = models.BooleanField(default=False)
    prunable = models.BooleanField(default=False)

    class Meta:
        ordering = ["project", "path"]
        constraints = [models.UniqueConstraint(fields=["project", "path"], name="uniq_worktree")]

    def __str__(self):
        return self.path


class Instance(models.Model):
    """An issue worktree's instance of the project's stack (docs/onboarding.md §5, §6.2; slice 5a).

    A read model like ``Worktree``: ``core.instances`` writes it from the synced worktrees and
    ``./stack status --instance auto`` (stack contract 4, JSW-133: its first line ``n`` and ``owner``, the N ./stack
    handed the worktree, none before one; its exit code, its output kept in ``status_text``), ``home`` the contract's
    home of N, and the stale numbers from the owner files.
    ``state`` is what was seen, not a lifecycle the app drives:

    - ``running``: ``status`` exited 0 (every service answers);
    - ``stopped``: it didn't, and the instance home holds more than logs;
    - ``absent``: it didn't, and nothing of the instance is left (never started, or torn down), or the worktree has
      no instance yet (``status`` said ``instance: none``: ``n`` is null);
    - ``stale``: an N whose owner worktree is gone (D10: reported, never removed);
    - ``no_stack``: the worktree has no ``./stack`` under the stack contract 4 (its branch predates the stack);
    - ``error``: ``status`` refused (exit 2: the worktree holds several Ns, a bad conf), or timed out.

    Two more are kept for the record once the worktree is gone (JSW-26), both observed, never driven:

    - ``wiped``: the app's Wipe finished done (``retired_by`` asked for it, ``retired_at`` when); its wipe op, with
      what the wipe ``left``, stays among ``ops``;
    - ``gone``: the sync found the worktree missing, removed outside the app (``retired_at`` when).

    A row in either (``retired``) is never deleted and never read again: no ``./stack status`` or
    git for it, and every action on it is refused (``retired_refusal``). It keeps ``n``, the branch,
    its runs and landings (by ``instance``); a new worktree at the same path gets a new row beside it.

    ``conflicts`` are ``{"kind": "held", "with": path}`` (N's owner is another checkout). Two worktrees never share an
    N: each row's is its own claim (JSW-31; until then a hash of the key, which two keys could share).

    The issue's phase, merged state and merge-conflict pause are the story machine's (``repos.sh next``), kept per
    issue on ``MachineAnswer`` (``core.machine.read_next``), never here (JSW-93 deleted the ``repos.sh gate`` copy).

    ``merge_*`` is the plugin's ``repos.sh conflicts`` as last read here (``core.conflicts``): its rows against the base
    and against the project's other live issue branches, or why it couldn't be read. Not ``conflicts``, which are
    instance-number claims.
    """

    KINDS = [("issue", "issue worktree"), ("playground", "playground"), ("job", "a job's dedicated environment")]
    STATES = [("running", "running"), ("stopped", "stopped"), ("absent", "absent"), ("stale", "stale"),
              ("no_stack", "no stack"), ("error", "error"), ("wiped", "wiped"), ("gone", "gone")]
    RETIRED = ("wiped", "gone")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="instances")
    kind = models.CharField(max_length=20, choices=KINDS, default="issue")
    worktree_path = models.CharField(max_length=500)
    branch = models.CharField(max_length=300, blank=True)
    issue_key = models.CharField(max_length=40, blank=True)
    n = models.PositiveIntegerField(null=True, blank=True)
    state = models.CharField(max_length=20, choices=STATES)
    owner = models.CharField(max_length=500, blank=True, help_text="the checkout N's owner file names (./stack's record)")
    home = models.CharField(max_length=500, blank=True)
    status_exit = models.IntegerField(null=True, blank=True)
    status_text = models.TextField(blank=True)
    conflicts = models.JSONField(default=list, blank=True)
    urls = models.JSONField(default=dict, blank=True, help_text="from ./stack start's last line (slice 5b)")
    checked_at = models.DateTimeField()
    created = models.DateTimeField(auto_now_add=True)
    # The machine (``repos.sh next``) started reading ``merged`` with no landing of the app's behind it (JSW-44): a PR
    # merged by hand on GitHub, or by a session's own ``gh``, outside the landing queue. Cleared once it reads another
    # complete state (``core.machine._followups``).
    merged_outside_at = models.DateTimeField(null=True, blank=True,
                                             help_text="the machine read merged and no landing merged it")
    # ``repos.sh conflicts``'s last answer here (JSW-32): ``[{repo, against, result, files, reason, base, key}]``.
    merge_conflicts = models.JSONField(default=list, blank=True, help_text="repos.sh conflicts' rows when last read")
    merge_error = models.CharField(max_length=500, blank=True, help_text="why repos.sh conflicts couldn't be read")
    merge_checked_at = models.DateTimeField(null=True, blank=True)
    retired_at = models.DateTimeField(null=True, blank=True, help_text="wiped or gone: when (JSW-26)")
    retired_by = models.CharField(max_length=40, blank=True, help_text="wiped: who asked for the wipe")

    class Meta:
        ordering = ["project", "n", "worktree_path"]
        # One live row per worktree path; the wiped and gone ones beside it are its history (JSW-26).
        constraints = [models.UniqueConstraint(fields=["project", "worktree_path"], name="uniq_instance_worktree",
                                               condition=~models.Q(state__in=("wiped", "gone")))]

    def __str__(self):
        return f"{self.project.slug} i{self.n} {self.issue_key} {self.state}"

    @property
    def retired(self) -> bool:
        return self.state in self.RETIRED

    @property
    def retired_refusal(self) -> str:
        """Why nothing can be done with a wiped or gone instance ("" when it is live): it is kept read-only."""
        if self.state == "wiped":
            return "this instance was wiped: it is kept read-only"
        if self.state == "gone":
            return "its worktree is gone (removed outside the app): this instance is kept read-only"
        return ""

    def own_runs(self):
        """The project's runs in this instance's worktree: a kept row's by its ``instance`` only, a live row's by its
        path, without those of the kept rows before it at the same path (a re-planned issue, JSW-26)."""
        if self.retired:
            return self.project.runs.filter(instance=self)
        return self.project.runs.filter(checkout_path=self.worktree_path).exclude(instance__state__in=self.RETIRED)

    def own_landings(self):
        """The project's landings of this instance's worktree, as ``own_runs``."""
        if self.retired:
            return self.project.landings.filter(instance=self)
        return self.project.landings.filter(worktree_path=self.worktree_path).exclude(instance__state__in=self.RETIRED)


class PlaygroundAgent(models.Model):
    """A lead conversation's subagent linked to the playground it worked in (``core.playground_agents``). What it did,
    cost and is doing is read from its files (``core.subagents``), never kept here; the row keeps what they can't say
    (whose it is, who linked it) and what is left when they are gone: its description, and the person's message in the
    lead's conversation that led to it (``asked``)."""

    instance = models.ForeignKey(Instance, on_delete=models.CASCADE, related_name="agent_links")
    agent_session = models.ForeignKey("AgentSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                      help_text="the lead that started it")
    lead = models.CharField(max_length=20, blank=True, help_text="that lead's label then")
    session_id = models.CharField(max_length=80, help_text="the lead's Claude Code conversation")
    agent_id = models.CharField(max_length=80, help_text="the subagent's id, as the Agent tool gave it")
    description = models.CharField(max_length=300, blank=True)
    asked = models.CharField(max_length=300, blank=True, help_text="the message that led to it, on one line")
    asked_at = models.DateTimeField(null=True, blank=True)
    asked_id = models.CharField(max_length=80, blank=True, help_text="that message's uuid: one batch's have the same")
    linked_by = models.CharField(max_length=40)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created", "pk"]
        constraints = [models.UniqueConstraint(fields=["session_id", "agent_id"], name="uniq_playground_agent")]

    def __str__(self):
        return f"{self.lead}/{self.agent_id} in {self.instance_id}"


class InstanceOp(models.Model):
    """Start, stop, tear down or wipe an instance, asked for from the Instances tab (onboarding slice 5b, JSW-7;
    wipe JSW-14: see ``core.instance_ops``).

    Run by Dagster (``core.instance_ops.run_op``): ``./stack <action> --instance N`` in the
    instance's worktree (a stale instance's teardown in the main checkout), a start's ``--instance auto --kind
    issue|job`` letting ./stack take N (stack contract 4). ``log_path`` is the op's own log in the instance home's ``logs/``
    (``0600``, secret-named values scrubbed); ``failed_step`` is the stack's ``::step-failed::``
    marker; ``urls`` are a start's last line. ``prior_state`` is the instance's state when asked. ``left`` is what a
    wipe couldn't remove once the worktree went (the branch, the home: JSW-26). A wipe's log is in the app's data dir,
    and outlives the home; the others' go with the home when it is wiped.
    """

    ACTIONS = [("make", "make"), ("start", "start"), ("stop", "stop"), ("teardown", "teardown"), ("wipe", "wipe")]
    STATUSES = [("queued", "queued"), ("running", "running"), ("done", "done"), ("failed", "failed")]

    instance = models.ForeignKey(Instance, on_delete=models.CASCADE, related_name="ops")
    action = models.CharField(max_length=20, choices=ACTIONS)
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    requested_by = models.CharField(max_length=40, blank=True)
    prior_state = models.CharField(max_length=20, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    dagster_seen_at = models.DateTimeField(
        null=True, blank=True, help_text="queued: when the sensor last found Dagster holding its run (JSW-18)")
    exit_code = models.IntegerField(null=True, blank=True)
    failed_step = models.CharField(max_length=300, blank=True)
    log_path = models.CharField(max_length=500, blank=True)
    urls = models.JSONField(default=dict, blank=True)
    left = models.JSONField(default=list, blank=True, help_text="a wipe: what it couldn't remove (JSW-26)")
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["instance", "-created"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"{self.instance} {self.action} {self.pk} {self.status}"

    @property
    def project_id(self):
        return self.instance.project_id


class Commit(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="commits")
    sha = models.CharField(max_length=40)
    author = models.CharField(max_length=200, blank=True)
    # As git wrote it (with its own offset): a commit's day is the day its author saw.
    date = models.CharField(max_length=40)
    subject = models.TextField(blank=True)
    parents = models.JSONField(default=list, blank=True)
    refs = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["project", "-date"]
        constraints = [models.UniqueConstraint(fields=["project", "sha"], name="uniq_commit")]
        indexes = [models.Index(fields=["project", "date"])]

    def __str__(self):
        return self.sha[:7]


class JiraIssue(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="issues")
    key = models.CharField(max_length=40, unique=True)
    summary = models.TextField(blank=True)
    type = models.CharField(max_length=60, blank=True)
    status = models.CharField(max_length=80, blank=True)
    # Jira's category of the status (JSW-76): ``new``, ``indeterminate`` or ``done``; "" before the sync read it. What
    # "done" means for an epic's issues, whatever the project names its statuses.
    status_category = models.CharField(max_length=20, blank=True)
    assignee = models.CharField(max_length=200, blank=True)
    # Who created it in Jira (JSW-128): its display name and account id, "" before the sync read them. What an
    # assigner run made is read by its account (``setup_runs.world_keys``), never from its report.
    creator = models.CharField(max_length=200, blank=True)
    creator_account = models.CharField(max_length=128, blank=True)
    priority = models.CharField(max_length=60, blank=True)
    parent_key = models.CharField(max_length=40, blank=True)
    # Jira's "Blocks" links (JSW-73): a story's "depends on" edges between its features. ``blocks``: the issues that
    # depend on this one; ``blocked_by``: the ones it depends on. Sorted keys, as the sync (or an edge edited in the
    # app) last read them.
    blocks = models.JSONField(default=list, blank=True)
    blocked_by = models.JSONField(default=list, blank=True)
    # As Jira wrote them.
    created = models.CharField(max_length=40, blank=True)
    updated = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["project", "-created"]

    def __str__(self):
        return self.key


class JiraStatusChange(models.Model):
    issue = models.ForeignKey(JiraIssue, on_delete=models.CASCADE, related_name="status_changes")
    at = models.CharField(max_length=40)
    from_status = models.CharField(max_length=80, blank=True)
    to_status = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["issue", "at"]


class Conversation(models.Model):
    """One assistant session's share for one skill (a session can run more than one skill).

    A **concrete parent** with the figures every assistant has (ControlFreak's structure,
    CFR-1): ``ClaudeConversation`` and ``MuseConversation`` add each assistant's own
    (``ASSISTANT_FIELDS``); ``specific()`` gives the subclass row, ``class_for(provider)`` its
    class. The figures are the profilers'; each one is null when it could not be measured.

    **Input is uncached input on every row**, so totals compare across assistants: Claude
    reports it that way; Muse's ``input_tokens`` is the whole prompt, cached tokens included, so
    its profiler subtracts them (``muse_profile``).
    """

    PROVIDERS = [("claude-code", "Claude Code"), ("muse-code", "Muse Code")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="conversations")
    provider = models.CharField(max_length=30, choices=PROVIDERS)
    session_id = models.CharField(max_length=80)
    skill = models.CharField(max_length=80, blank=True)
    # Not always a key: an `unexpected` record can hold whatever the run named (80 chars seen).
    issue_key = models.CharField(max_length=200, blank=True)
    # expected | given | unexpected | stub | no-skill: how the issue key was found
    key_status = models.CharField(max_length=20, blank=True)
    # main-checkout | worktree | unknown
    provenance = models.CharField(max_length=20, blank=True)
    source_path = models.CharField(max_length=600, blank=True)
    source_mtime = models.CharField(max_length=40, blank=True)
    # relative to JSW_DATA_ROOT
    copy_path = models.CharField(max_length=600, blank=True)
    models_used = models.JSONField(null=True, blank=True)
    tokens_in = models.BigIntegerField(null=True, blank=True, help_text="uncached input")
    tokens_out = models.BigIntegerField(null=True, blank=True)
    tokens_cache_read = models.BigIntegerField(null=True, blank=True)
    tokens_cache_write = models.BigIntegerField(null=True, blank=True)
    skill_turns = models.IntegerField(null=True, blank=True)
    tool_calls = models.IntegerField(null=True, blank=True)
    tool_errors = models.IntegerField(null=True, blank=True)
    tools = models.JSONField(null=True, blank=True)
    first_ts = models.CharField(max_length=40, blank=True)
    last_ts = models.CharField(max_length=40, blank=True)
    wall_clock_s = models.IntegerField(null=True, blank=True)
    last_turn_tokens = models.BigIntegerField(null=True, blank=True)
    client_version = models.CharField(max_length=40, blank=True)
    size_bytes = models.BigIntegerField(null=True, blank=True)

    ASSISTANT_FIELDS: tuple[str, ...] = ()

    class Meta:
        ordering = ["project", "-first_ts"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "provider", "session_id", "skill"], name="uniq_conversation"
            )
        ]
        indexes = [models.Index(fields=["issue_key"])]

    def __str__(self):
        return f"{self.provider}:{self.session_id[:8]} {self.skill}"

    @staticmethod
    def class_for(provider: str) -> type["Conversation"]:
        classes = {"claude-code": ClaudeConversation, "muse-code": MuseConversation}
        try:
            return classes[provider]
        except (KeyError, TypeError):
            raise ValueError(f"unknown provider: {provider!r}") from None

    def specific(self) -> "Conversation":
        """The subclass row (``ClaudeConversation`` / ``MuseConversation``), else this one."""
        if type(self) is not Conversation:
            return self
        try:
            cls = Conversation.class_for(self.provider)
        except ValueError:
            return self
        return getattr(self, cls._meta.model_name, None) or self

    def assistant_fields(self) -> dict:
        obj = self.specific()
        return {name: getattr(obj, name) for name in type(obj).ASSISTANT_FIELDS}

    @property
    def measured(self) -> bool:
        return self.skill_turns is not None

    @property
    def token_total(self):
        if not self.measured:
            return None
        return sum(v or 0 for v in (self.tokens_in, self.tokens_out, self.tokens_cache_read, self.tokens_cache_write))


class ClaudeConversation(Conversation):
    """A Claude Code session's share: subagent (sidechain) turns are counted apart from the main ones."""

    sidechain_turns = models.IntegerField(null=True, blank=True)

    ASSISTANT_FIELDS = ("sidechain_turns",)


class MuseConversation(Conversation):
    """A Muse Code session's share: its reasoning tokens (part of its output), and, for a subagent's
    own session, the session that spawned it."""

    tokens_reasoning = models.BigIntegerField(null=True, blank=True)
    parent_session_id = models.CharField(max_length=80, blank=True)
    is_subagent = models.BooleanField(default=False)

    ASSISTANT_FIELDS = ("tokens_reasoning", "parent_session_id", "is_subagent")


class MuseSessionFile(models.Model):
    """Where a Muse session file belongs, remembered so an unchanged file is never read again.

    The Muse store holds every workspace's sessions in one tree; a session's workspace is inside
    the file. ``project`` is null for a workspace no project owns.
    """

    path = models.CharField(max_length=600, unique=True)
    size_bytes = models.BigIntegerField()
    mtime = models.CharField(max_length=40)
    workspace = models.CharField(max_length=600, blank=True)
    branch = models.CharField(max_length=300, blank=True)
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    provenance = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return self.path


class SessionCost(models.Model):
    """Claude Code's own cost-state totals for one session."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="session_costs")
    session_id = models.CharField(max_length=80)
    total_cost_usd = models.DecimalField(max_digits=12, decimal_places=6, null=True, blank=True)
    total_api_duration_ms = models.BigIntegerField(null=True, blank=True)
    total_duration_ms = models.BigIntegerField(null=True, blank=True)
    total_lines_added = models.IntegerField(null=True, blank=True)
    total_lines_removed = models.IntegerField(null=True, blank=True)
    start_time_ms = models.BigIntegerField(null=True, blank=True)
    has_unknown_model_cost = models.BooleanField(default=False)
    model_usage = models.JSONField(default=list, blank=True)
    raw = models.JSONField(default=dict, blank=True, help_text="the record as collected")

    class Meta:
        ordering = ["project", "session_id"]
        constraints = [models.UniqueConstraint(fields=["project", "session_id"], name="uniq_session_cost")]


class ImportRun(models.Model):
    source = models.CharField(max_length=600)
    started = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)
    counts = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-started"]


class StatusCheck(models.Model):
    """One run of the plugin's ``statuscheck.sh`` in a project's main checkout, once per role.

    The Setup tab's checklist (docs/architecture.md §8): the app shows statuscheck's own rows and
    remedies, it never decides a check itself. Queued by a human or by registration, run by
    Dagster (``pipeline/setup.py``) through ``core.statuscheck.run_check``.

    ``results`` holds, per role, the script's exit code, its rows (``name``, ``status``,
    ``detail``, ``remedy``) and its title. A role whose run failed to produce a table carries an
    ``error`` instead. ``status`` is ``failed`` only when no role produced a table; FAIL rows are
    a finished check's worklist, not a failure of the check.
    """

    STATUSES = [("queued", "queued"), ("running", "running"), ("done", "done"), ("failed", "failed")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="status_checks")
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    requested_by = models.CharField(max_length=40, blank=True, help_text="registration, or the staff user's name")
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True, help_text="running: its last heartbeat (JSW-19)")
    dagster_seen_at = models.DateTimeField(
        null=True, blank=True, help_text="queued: when the sensor last found Dagster holding its run (JSW-19)")
    plugin_root = models.CharField(max_length=500, blank=True)
    plugin_sha = models.CharField(max_length=40, blank=True, help_text="the plugin checkout's HEAD, when it is one")
    results = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["project", "-created"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"{self.project.slug} statuscheck {self.pk} {self.status}"


class SetupAction(models.Model):
    """A setup step the app does for a human who confirmed it (docs/architecture.md §8), run by Dagster.

    - ``base_branch`` (jst-install 2b): create the base branch from the production branch, both as the project's
      ``stack.d/stack.conf`` records them (JSW-148, JSW-151), in the main checkout (never switching it) and push it to origin.
    - ``workflow_trial`` (jst-install 3d): one scratch issue on the board, walked through the four
      configured statuses, then deleted and the deletion verified.

    ``params`` is what the human confirmed (the branch names, the key and statuses), so the run does
    exactly that even if the team config changes meanwhile; ``results`` is what happened, step by
    step. ``failed`` means it could not finish (and says what it left behind); a transition the
    workflow doesn't offer is a finding, not a failure.
    """

    KINDS = [("base_branch", "create the base branch"), ("workflow_trial", "workflow trial")]
    STATUSES = StatusCheck.STATUSES

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="setup_actions")
    kind = models.CharField(max_length=30, choices=KINDS)
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    requested_by = models.CharField(max_length=40, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True, help_text="running: its last heartbeat (JSW-19)")
    dagster_seen_at = models.DateTimeField(
        null=True, blank=True, help_text="queued: when the sensor last found Dagster holding its run (JSW-19)")
    params = models.JSONField(default=dict, blank=True)
    results = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["project", "-created"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"{self.project.slug} {self.kind} {self.pk} {self.status}"


class WorkerProfile(models.Model):
    """A name for a model and an effort that runs are given, never a model name (JSW-20; ``core.profiles``).

    Workspace level: every project's runs and role defaults pick from the same profiles. Staff create, edit and
    retire them; a profile is never deleted, so the runs that ran with it keep pointing at it. A retired profile
    can't be picked for a new run. ``model`` is what ``claude --model`` takes (a full name or an alias), ``effort``
    what ``--effort`` takes; an empty one leaves the CLI's own default.
    """

    EFFORTS = [("", "the CLI's default"), ("low", "low"), ("medium", "medium"), ("high", "high"), ("xhigh", "xhigh"),
               ("max", "max")]

    name = models.CharField(max_length=40, unique=True)
    model = models.CharField(max_length=100)
    effort = models.CharField(max_length=10, choices=EFFORTS, blank=True)
    note = models.CharField(max_length=500, blank=True)
    retired = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Team(models.Model):
    """This station's team (JSW-61, ``core.teams``): a name and a worker profile per role, the profiles a request's runs
    take. A role left unset means the built-in default for that role (``teams.BUILTIN``). At most one team is the
    station's default (``is_default``): a request planned without one gets it, and a run no request's team covers takes
    it. A team never holds a retired profile, and a profile a team holds isn't retired (``profiles.update_profile``).
    Never deleted in phase 1: requests point at it. ``manager`` (JSW-62): a job's manager runs' seat (``core.jobs``)."""

    ROLES = ("assigner", "executor", "reviewer", "qa", "manager")

    name = models.CharField(max_length=40, unique=True)
    assigner = models.ForeignKey(WorkerProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    executor = models.ForeignKey(WorkerProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    reviewer = models.ForeignKey(WorkerProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    qa = models.ForeignKey(WorkerProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    manager = models.ForeignKey(WorkerProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    is_default = models.BooleanField(default=False, help_text="the station's default team (at most one)")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["is_default"], condition=models.Q(is_default=True),
                                               name="one_default_team")]

    def __str__(self):
        return self.name


class StoredFile(models.Model):
    """A file someone gave the app (backlog 917, ``core.files``): its bytes are kept once by ``sha256`` under
    ``JSW_DATA_ROOT/files/``, and a row is one giving of it, with its own caption. It doesn't say where it is used: what
    uses it points here (``Run.files``)."""

    sha256 = models.CharField(max_length=64, db_index=True)
    name = models.CharField(max_length=200, help_text="as it was sent, made one safe line")
    type = models.CharField(max_length=100, help_text="its media type, read from its bytes")
    size = models.PositiveBigIntegerField(help_text="bytes")
    caption = models.TextField(blank=True, help_text="what its giver said of it: in a chat, the message it came with")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.name} ({self.type}, {self.size})"


class Run(models.Model):
    """A headless run of one of the plugin's skills for a project (docs/onboarding.md §6.1, §6.3).

    - ``survey``: the stack plugin's ``/stack:survey`` (JSW-132), which writes ``stack.d/STACK.md`` on the local branch
      ``stack/survey``; the app delivers the branch as a PR (``core.setup_runs.deliver``);
    - ``stack``: the stack plugin's ``/stack:build``, which builds ``./stack`` from the merged document on
      ``stack/build`` and runs the trial; delivered the same way, never after a failed trial (``trial_failed``);
    - ``release``: the stack plugin's ``/stack:release`` (JSW-143), which writes the release workflows and the document's
      Release section on ``stack/release``; delivered the same way;
    - ``executor``: ``/jira-sdlc:jira-task-executor`` in an issue's worktree (slice 6a): it
      implements the issue, starts the worktree's instance, opens the PR, moves the issue to review;
    - ``assigner``: ``/jira-sdlc:jira-task-assigner <request>`` in the main checkout (slice 6b): it
      plans the request into Jira issues, their branches and worktrees (``issue_keys``);
    - ``reviewer``: ``/jira-sdlc:jira-task-reviewer`` in an issue's worktree (slice 6c): it reviews the
      issue's PR(s), posts its verdict to GitHub and Jira (``outcome`` approved / changes requested,
      ``marker`` its ``jsw/review`` record's text, ``core.records``), never merges;
    - ``qa``: ``/jira-sdlc:jira-task-qa`` in an issue's worktree (JSW-51, ``core.qa``), with Claude in Chrome
      (``--chrome``): it follows the executor's QA plan in a browser, keeps its evidence under its run's ``qa/`` folder
      and ends on its marker (``outcome`` ``qa_passed``, ``qa_failed``, ``qa_incomplete``, ``qa_not_needed``); it
      never edits code;
    - ``handover``: ``/jira-sdlc:handover`` in an ended lead conversation, forked (JSW-56, ``core.lead_start``):
      ``claude --resume <its conversation> --fork-session``, where that conversation ran, so the old one stays as it
      was; its final message is stored as that lead's brief (``lead``, ``LeadHandover`` ``late``);
    - ``manager`` and ``agent`` (JSW-62, ``core.jobs``): a job's steps. A manager run is one step of the job's skill
      (``job_node`` plan, start or report) in the project's main checkout, with a token for its job's verbs; an agent
      run is one node of the plan as run (``job_node`` the node's id), read-only, its brief its prompt. Neither holds a
      checkout: they run beside the project's other runs, in the station's skill-run slots;
    - ``convert``: ``/jira-sdlc:jira-task-assigner mode=playground-to-issue`` in a playground's worktree (JSW-123,
      ``core.convert``): the assigner's playground mode turns the playground into one issue (its branches renamed and
      pushed, its PRs open) and ends on its marker (``outcome`` ``converted`` / ``not_converted``); on ``converted`` the
      playground's ``Instance`` row becomes the issue's (``issue_key`` here and in ``issue_keys``).
    - ``playground``: one turn of a playground's chat (JSW-124, ``core.playground_chat``): no skill, the message is its
      prompt, in the playground's worktree (``instance``), holding it like the executor; a turn that goes on
      with a chat resumes its last one (``revises``), so each of the playground's chats is one Claude session;
    - ``task``: one agent of a job of version 2 (``core.job_runs``): no skill, its machine's task is its prompt, its
      answer is data (``structured_output``) and its tools are the ones ticked for its role. ``attempt`` is what it works
      on; a resume of it works on the same one.

    One ``claude -p`` process, run by Dagster (``core.setup_runs.run_setup``): survey and stack in
    the project's main checkout (the skill makes its own worktree), the executor in
    ``checkout_path``. The stream is the truth: every event goes to
    ``<JSW_DATA_ROOT>/runs/setup-<id>/stream.jsonl`` as it happens, and the UI tails that file.
    ``marker`` is a stack skill's last line (``SURVEY WRITTEN <branch>``, ``STACK NOT WRITTEN: …``);
    ``outcome`` and the branch are read from it, ``pr_url`` and ``prs`` are the branch's delivery's (JSW-132); an executor's and a reviewer's ``pr_url`` and ``prs`` are their
    issue's PRs on GitHub (JSW-128), an assigner's ``issue_keys`` the issues its account created in Jira, never what
    their final message says.
    ``status`` says how the process ended; ``outcome`` what the skill reported. (Named ``SetupRun``
    until slice 6a; its asks still point at it as ``RunAsk.setup_run``.)

    ``profile`` is the worker profile it runs with (JSW-20), and ``model`` and ``effort`` what that profile said
    when the run was queued, so a later edit of the profile doesn't rewrite it; all empty = the CLI's default model
    (a run from before profiles, or a kind with no role and no profile picked). ``team`` (JSW-61) is the team it took
    them from, as its name was then: ``built-in`` for the built-in default, empty when its profile was picked for it.
    """

    KINDS = [("survey", "stack:survey"), ("stack", "stack:build"), ("release", "stack:release"),
             ("executor", "jira-task-executor"),
             ("assigner", "jira-task-assigner"), ("reviewer", "jira-task-reviewer"), ("qa", "jira-task-qa"),
             ("handover", "handover"), ("manager", "job manager"), ("agent", "job agent"),
             ("convert", "playground to issue"), ("playground", "playground chat"), ("task", "machine job agent")]
    STATUSES = [("queued", "queued"), ("running", "running"), ("done", "done"), ("failed", "failed"),
                ("cancelled", "cancelled")]
    OUTCOMES = [("", "unknown"), ("written", "written"), ("untried", "written, trial not run"),
                ("trial_failed", "written, trial failed"), ("skipped", "skipped"),
                ("not_written", "not written"), ("approved", "approved"), ("changes_requested", "changes requested"),
                # JSW-87: a reviewer run's heads carry a jsw/review status that isn't a record of this app.
                ("record_invalid", "record invalid"),
                ("resolved", "conflict resolved"), ("not_resolved", "conflict not resolved"),
                # JSW-47: it stopped on the plan's usage limit (status failed): an interruption, not a verdict.
                ("limit_stopped", "stopped: usage limit"),
                # Its conversation reached its limit (status failed, an interruption too): it wrote its note, or was ended.
                ("context_limit", "reached its context limit"),
                # JSW-51: a QA run's marker (core.qa.MARKER_RE).
                ("qa_passed", "QA passed"), ("qa_failed", "QA failed"), ("qa_incomplete", "QA incomplete"),
                ("qa_not_needed", "QA not needed"),
                # JSW-59, backlog 992: a late handover run whose final message is too long for a start line to carry
                # (lead_start.ARGUMENT_MAX, bytes; no budget any more, the label is from then): not stored.
                ("brief_too_long", "brief over its budget"),
                # JSW-123: a convert run's marker (core.convert): CONVERTED <KEY> <PR urls>, NOT CONVERTED: <reason>.
                ("converted", "converted to an issue"), ("not_converted", "not converted"),
                # JSW-128: an assigner run that ended done, once its issues are read from Jira (setup_runs.keep_made):
                # its report and issues; issues and no report line; neither (it asked); the line and no issue.
                ("planned", "planned"), ("unmarked", "planned, report line missing"), ("asked", "asked a question"),
                ("no_issues", "created no issues")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="runs")
    issue_key = models.CharField(max_length=40, blank=True, help_text="the issue an executor run is for")
    issue_keys = models.JSONField(default=list, blank=True, help_text="the issues an assigner run created (slice 6b)")
    checkout_path = models.CharField(
        max_length=500, blank=True, help_text="where it runs: an issue's worktree; blank = the main checkout")
    instance = models.ForeignKey(
        "Instance", on_delete=models.SET_NULL, null=True, blank=True, related_name="runs",
        help_text="the instance of the worktree an executor run is for (slice 6a)")
    kind = models.CharField(max_length=20, choices=KINDS)
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    requested_by = models.CharField(max_length=40, blank=True)
    note = models.TextField(blank=True, help_text="what the human asked for, passed to the skill")
    files = models.ManyToManyField(
        StoredFile, blank=True, related_name="runs",
        help_text="a playground's chat turn: the pictures sent with its message (backlog 917)")
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    dagster_seen_at = models.DateTimeField(
        null=True, blank=True, help_text="queued: when the sensor last found Dagster holding its run (JSW-18)")
    session_id = models.CharField(max_length=36, blank=True, help_text="chosen by us (--session-id)")
    pid = models.IntegerField(null=True, blank=True)
    exit_code = models.IntegerField(null=True, blank=True)
    outcome = models.CharField(max_length=20, choices=OUTCOMES, blank=True)
    marker = models.TextField(blank=True)
    pr_url = models.CharField(max_length=300, blank=True)
    cost_usd = models.FloatField(null=True, blank=True)
    error = models.TextField(blank=True)
    ask_token_hash = models.CharField(
        max_length=64, blank=True, help_text="sha256 of the token its permit server files asks with (slice 4b)")
    revises = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="revisions",
        help_text="the run whose session this one resumes with the human's changes (slice 4c)")
    profile = models.ForeignKey(
        WorkerProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="runs",
        help_text="the worker profile it runs with (JSW-20); null = the CLI's default model")
    model = models.CharField(max_length=100, blank=True, help_text="--model, as its profile said at queue time")
    effort = models.CharField(max_length=10, blank=True, help_text="--effort, as its profile said at queue time")
    # A playground's chat turn, its Subagents select (core.profiles.subagents_of): empty = the same as the chat.
    subagents_profile = models.ForeignKey(
        WorkerProfile, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="a chat turn: the worker profile the person fixed for its subagents; null = the same as the chat")
    subagents_model = models.CharField(
        max_length=100, blank=True, help_text="the model every subagent of it runs on, as that profile said then")
    subagents_effort = models.CharField(max_length=10, blank=True, help_text="and their effort")
    team = models.CharField(
        max_length=40, blank=True,
        help_text="the team it took its profile from, by its name then (JSW-61); built-in: the built-in default; "
                  "empty: a profile picked for it, or a kind with no role")
    heads = models.JSONField(
        default=dict, blank=True,
        help_text="a reviewer run: each repo's origin/<branch> tip when it ended, what its verdict covers (JSW-33); "
                  "an executor or a QA run: the same, the code it pushed or checked (JSW-51)")
    keys_kept_at = models.DateTimeField(
        null=True, blank=True,
        help_text="an assigner run: when issue_keys were read from Jira, the issues its account created in its window "
                  "(setup_runs.keep_made, JSW-35, JSW-128); null = not read yet")
    reply_closed = models.CharField(
        max_length=300, blank=True,
        help_text="why the question this run ended with can no longer be answered (a backlog request's Stop, JSW-35)")
    allowed_tools = models.JSONField(
        default=list, blank=True,
        help_text="the --allowedTools it was queued with (JSW-38): [{rule, source, id}], source fixed, project, issue "
                  "or run (a rule its chain's human allowed for the run); empty = a run from before, the fixed list")
    disallowed_tools = models.JSONField(
        default=list, blank=True,
        help_text="a job's run (JSW-101): the --disallowedTools it was queued with, by its job's environment and "
                  "boxes; empty = its kind's own list (core.setup_runs.command)")
    rule_uses = models.JSONField(
        default=dict, blank=True,
        help_text="the tool calls each project or issue rule covered in its stream, read at its end (JSW-38): "
                  "{rule id: {count, last}}")
    usage = models.JSONField(
        default=dict, blank=True,
        help_text="its requests' tokens, read once from its stream at its end (JSW-38, core.run_costs): the model, the "
                  "turns, the first and last request's usage, the session's size, the last request's time and source")
    report = models.TextField(blank=True, help_text="the skill's final result text, kept at its end (JSW-42)")
    prs = models.JSONField(
        default=list, blank=True,
        help_text="its pull requests, kept at its end (JSW-42): [{url, slug, number}], in order; an executor's or a "
                  "reviewer's read from GitHub by its issue's branch (JSW-128), another kind's from its report")
    # JSW-47: what its stream last showed while it ran (core.run_activity), read on each heartbeat.
    last_line_at = models.DateTimeField(
        null=True, blank=True, help_text="when its stream last grew (a line arrived): quiet reads it, not heartbeat_at")
    activity = models.JSONField(
        default=dict, blank=True,
        help_text="its stream so far (JSW-47): {at, tool, turns, context, cost_usd}; context and cost null = unmeasured")
    limit_window = models.CharField(
        max_length=20, blank=True, help_text="a limit stop: the usage window it hit (five_hour, seven_day), JSW-47")
    limit_resets_at = models.DateTimeField(null=True, blank=True, help_text="a limit stop: when that window resets")
    not_before = models.DateTimeField(
        null=True, blank=True, help_text="queued: not started before this (a resume after the reset, JSW-47)")
    limit_resume = models.BooleanField(
        default=False, help_text="a revision that resumes a run stopped on the usage limit (JSW-47)")
    qa = models.JSONField(
        default=dict, blank=True,
        help_text="an executor run: what its end said about QA (JSW-51, core.qa): {state, plan, reason, station, run}; "
                  "{} = not read (a run from before, or one that didn't end done)")
    context_warned = models.CharField(
        max_length=10, blank=True,
        help_text="the context level already warned while it ran (JSW-58, run.context_high): '', warn or high")
    lead = models.ForeignKey(
        "AgentSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="handover_runs",
        help_text="a handover run (JSW-56): the lead conversation whose brief it makes, forking its conversation")
    agent_session = models.ForeignKey(
        "AgentSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="queued_runs",
        help_text="the agent session it is for (JSW-111): the one whose token queued it, or whose run it carries on (a "
                  "revision, a resume, its QA run); null = a staff session's, or the app's own. GET agent/runs/")
    # JSW-62: a job's runs (core.jobs).
    job = models.ForeignKey(
        "Job", on_delete=models.CASCADE, null=True, blank=True, related_name="runs",
        help_text="a manager or agent run: the job it belongs to")
    job_node = models.CharField(
        max_length=40, blank=True,
        help_text="its part in its job: a manager run's step (plan, start, report), an agent run's node id")
    role = models.CharField(
        max_length=20, blank=True, help_text="an agent run: the team seat it took its profile from (its node's role)")
    job_token_hash = models.CharField(
        max_length=64, blank=True, db_index=True,
        help_text="a manager run: sha256 of its JSW_TOKEN, good for its job's verbs while it runs (core.jobs)")
    lost_resume = models.BooleanField(
        default=False, help_text="a job's run that resumes one lost (a restart, a dead worker): once only (JSW-62)")
    # A job of version 2's (core.job_runs).
    attempt = models.ForeignKey(
        "JobAttempt", on_delete=models.CASCADE, null=True, blank=True, related_name="runs",
        help_text="a task run: the attempt it works on; the latest of an attempt's runs says how it went")
    structured_output = models.TextField(
        blank=True, help_text="a task run: its answer in its role's shape, as JSON text; blank = it gave none")
    # Its limits (core.run_limits): the time after which one notice is given, and how much its conversation may hold.
    time_limit_min = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="after how many minutes of work one notice is given (core.run_limits); it never stops the run; null = "
                  "no notice, not started, or a run from before")
    held_s = models.PositiveIntegerField(
        default=0, help_text="seconds a card held it (it waited on the human): no part of the time it worked")
    time_noticed = models.CharField(
        max_length=10, blank=True,
        help_text="the notice given of its time (run.over_time): '', over, or quiet (it was quiet then: the last one)")
    context_limit = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="how many tokens its conversation may hold before it is told to stop, as last read while it ran; null = none")
    context_stop = models.JSONField(
        default=dict, blank=True,
        help_text="{} = it never reached it; else when it was told and at what size {at, context, limit} and, once it ended "
                  "there, who ended it {by: run | app} (core.context_limit)")

    class Meta:
        ordering = ["project", "-created"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"{self.project.slug} run {self.pk} {self.kind} {self.status}"


# Where a job's runs work (JSW-101, D1): the project's main checkout (notes-only), a dedicated worktree, or a dedicated
# worktree with its own instance of the stack (an ``Instance`` of kind ``job``).
JOB_ENVIRONMENTS = [("main", "the main checkout: notes-only"), ("worktree", "a dedicated worktree"),
                    ("instance", "a dedicated worktree with its own instance")]


class JobKind(models.Model):
    """A job kind (JSW-63, ``core.job_kinds``): a skill added on purpose, and its card. The app never scans the machine
    for skills: a kind is added by the skill's reference (``skill``: the name Claude Code invokes it by,
    ``architecture-review`` or ``plugin:skill``, or its folder's absolute path), checked then and on every read (it
    exists, its frontmatter, whether it declares the ``jsw job`` contract). The skill stays where it is; the card
    points at it and keeps what the app needs to start a job of it: a title and purpose, the manager's seat and the
    role its agents play (team seats, ``core.teams``), and the defaults New job fills in (team, who drives, arguments).
    The app's, across projects, like its teams. Removing one leaves its past jobs readable (``Job.kind`` is nulled; a
    job keeps what it ran)."""

    DRIVES = [("fresh", "the app: a fresh manager run per step"),
              ("continue", "the app: one manager conversation, resumed step by step")]

    name = models.CharField(max_length=40, unique=True, help_text="what jsw job start --kind names: architecture-review")
    title = models.CharField(max_length=200)
    purpose = models.TextField(blank=True)
    skill = models.CharField(max_length=500, help_text="the skill's reference: a name as invoked, plugin:skill, or a "
                                                       "folder's absolute path")
    manager_seat = models.CharField(max_length=20, default="manager", help_text="the team seat its manager runs take")
    agent_role = models.CharField(max_length=20, default="reviewer",
                                  help_text="the team seat its agents take when the plan names none")
    team = models.ForeignKey(Team, on_delete=models.SET_NULL, null=True, blank=True, related_name="job_kinds",
                             help_text="the default team; null = the station's default then")
    drive = models.CharField(max_length=10, choices=DRIVES, default="fresh", help_text="the default: who drives")
    environment = models.CharField(max_length=10, choices=JOB_ENVIRONMENTS, default="main",
                                   help_text="the default: where its jobs' runs work (JSW-101)")
    args = models.TextField(blank=True, help_text="the default arguments")
    by = models.CharField(max_length=40, help_text="who added it")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Job(models.Model):
    """Work for the system itself (JSW-62, ``core.jobs``): an architecture review, an investigation, an audit. A
    project's job runs a skill (``skill`` and its ``args``) or, JSW-63, a prompt (``prompt``: an instruction written at
    the start, an inline skill kept with the job). ``kind`` is the job kind it was started from (null for a prompt job,
    or once that kind is removed); ``skill`` is what it runs, as the start resolved it: a name invoked as ``/<skill>``,
    or a skill folder's absolute path its manager is told to follow (a kind added by path whose name isn't invocable).
    ``manager_seat`` and ``agent_role`` are the team seats its runs take (the kind's). Its **manager** holds the skill's judgment in steps (plan,
    start the agents, report), each a ``manager`` run; its **agents** are ``agent`` runs, one per node of the plan as
    run. The row is the job's whole state: which step it is in, the plan as proposed and as run, the user's edits, the
    report; the step mover (``core.jobs.advance``) reads it, never a process's memory, so a job resumes after a restart.

    ``drive``: who moves the manager. ``fresh``: the app, a fresh manager run per step; ``continue``: the app, one
    manager session resumed step by step (``session_id``); ``terminal``: the user's own conversation runs the skill
    (``driver``, its agent session; ``session_id`` its conversation, ``cwd`` where it runs), the app keeps the record and
    runs the agents, and can take over (``drive`` becomes ``continue``) once that conversation has ended.

    ``state``: ``planning`` → ``plan_ready`` (the plan card waits for the user) → ``running`` (the start step and the
    agents) → ``reporting`` → ``done``; ``stopped`` (the work's own failure: it waits for whoever drives),
    ``cancelled``. A node stopped for a mechanical reason (the usage limit, a lost run) isn't a state: it resumes by
    itself (``core.jobs``)."""

    DRIVES = [("fresh", "the app: a fresh manager run per step"),
              ("continue", "the app: one manager conversation, resumed step by step"),
              ("terminal", "a terminal conversation: the user's")]
    STATES = [("planning", "planning"), ("plan_ready", "plan ready"), ("running", "running"), ("reporting", "reporting"),
              ("done", "done"), ("stopped", "stopped"), ("cancelled", "cancelled")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="jobs")
    title = models.CharField(max_length=200, blank=True)
    kind = models.ForeignKey(JobKind, on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs",
                             help_text="the kind it was started from (JSW-63); null: a prompt job, or a removed kind")
    skill = models.CharField(max_length=500, blank=True,
                             help_text="the skill it runs: a name as invoked (architecture-review), or a skill folder's "
                                       "absolute path to follow; blank for a prompt job")
    prompt = models.TextField(blank=True, help_text="a prompt job's instruction (JSW-63), kept with the job")
    args = models.TextField(blank=True, help_text="the skill's arguments")
    manager_seat = models.CharField(max_length=20, default="manager", help_text="the team seat its manager runs take")
    agent_role = models.CharField(max_length=20, default="reviewer",
                                  help_text="the team seat its agents take when the plan names none")
    drive = models.CharField(max_length=10, choices=DRIVES)
    state = models.CharField(max_length=20, choices=STATES, default="planning")
    team = models.ForeignKey(Team, on_delete=models.PROTECT, null=True, blank=True, related_name="jobs",
                             help_text="the team its runs take their profiles from; null = the station's default then")
    by = models.CharField(max_length=40, help_text="who started it")
    driver = models.ForeignKey(
        "AgentSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs",
        help_text="a terminal job: the agent session of the conversation that drives it")
    session_id = models.CharField(
        max_length=80, blank=True,
        help_text="the manager's Claude Code session: the terminal conversation's, or (continue) the first step's")
    cwd = models.CharField(max_length=500, blank=True, help_text="a terminal job: where its conversation runs")
    environment = models.CharField(
        max_length=10, choices=JOB_ENVIRONMENTS, default="main",
        help_text="where its runs work (JSW-101): the main checkout, or a dedicated worktree or instance (``env``)")
    tools = models.JSONField(
        default=list, blank=True,
        help_text="the extended boxes ticked at its start (a dedicated environment's only): shell, web, write")
    env = models.OneToOneField(
        "Instance", on_delete=models.SET_NULL, null=True, blank=True, related_name="job",
        help_text="a dedicated environment: its worktree (and instance), made at the start, kept after the end")
    plan_proposed = models.JSONField(
        default=list, blank=True, help_text="the plan the manager proposed: [{id, title, size, brief, role}]")
    plan = models.JSONField(default=list, blank=True, help_text="the plan as run, the same shape; [] before Run")
    plan_edits = models.JSONField(default=list, blank=True,
                                  help_text="the user's edits, in order: [{op: merge|drop|add, …}]")
    plan_notes = models.JSONField(
        default=list, blank=True, help_text="the user's Revise with a note, in order: [{note, by, at}]")
    plan_run_by = models.CharField(max_length=40, blank=True)
    plan_run_at = models.DateTimeField(null=True, blank=True)
    report_path = models.CharField(max_length=500, blank=True,
                                   help_text="the report in the project's notes folder, from its checkout's root")
    report_copy = models.CharField(max_length=500, blank=True,
                                   help_text="the app's copy, under its data root (jobs/<id>/report.md)")
    report_at = models.DateTimeField(null=True, blank=True)
    stop_reason = models.TextField(blank=True, help_text="stopped: why (the work's own failure)")
    stopped_from = models.CharField(max_length=20, blank=True, help_text="stopped: the state it stopped in")
    stop_run = models.ForeignKey(
        "Run", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="stopped: the run whose end stopped it, which Retry queues again")
    error = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["project", "-created", "-pk"]
        indexes = [models.Index(fields=["state"])]

    def __str__(self):
        return f"{self.project.slug} job {self.pk} {self.skill or 'prompt'} {self.state}"


class Story(models.Model):
    """A story as the plugin's machine last read it (JSW-73, JSW-92, ``core.machine``): ``repos.sh story <KEY>``'s
    answer, parsed (``machine.parse_story``), kept where it is read anyway (a sync, a step, Read again), never on a
    page's GET (it calls Jira and GitHub). A cache of the machine's answer: no state of its own. (The fields keep their
    old names, ``plan*``, from when it held ``repos.sh plan``'s.)"""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="stories")
    issue_key = models.CharField(max_length=40, unique=True, help_text="the story's key")
    plan = models.JSONField(default=dict, blank=True,
                            help_text="parse_story's answer: story, branch, state, action, who, features, …")
    plan_exit = models.IntegerField(null=True, blank=True, help_text="repos.sh story's exit code (4: unknown)")
    plan_error = models.TextField(blank=True, help_text="why the last read gave no answer ('' when it did)")
    plan_read_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["project", "issue_key"]

    def __str__(self):
        return self.issue_key


class MachineAnswer(models.Model):
    """One issue's state and next action as the plugin's machine last read them (JSW-92, ``core.machine``):
    ``repos.sh next <KEY>``'s answer, parsed (``machine.parse_next``), for every kind of issue. The one place the app
    learns what an issue is (``kind``: single, feature or story), which story a feature is of, its state, its action and
    who takes it: the app computes none of these itself. Read where it is read anyway (the instances' sync, a run or a
    landing of it ending, a story read), never on a page's GET (one read calls Jira and GitHub). A cache: no state of
    its own."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="machine_answers")
    issue_key = models.CharField(max_length=40)
    kind = models.CharField(max_length=10, blank=True, help_text="single, feature or story; '' until a read says")
    story = models.CharField(max_length=40, blank=True, help_text="a feature's story ('' for any other)")
    state = models.CharField(max_length=20, blank=True)
    known = models.CharField(max_length=20, blank=True,
                             help_text="the last state read completely: an unknown read leaves it (what a pause reads)")
    known_reason = models.CharField(max_length=500, blank=True, help_text="that read's reason")
    answer = models.JSONField(default=dict, blank=True, help_text="parse_next's answer, the last complete or unknown one")
    exit_code = models.IntegerField(null=True, blank=True, help_text="repos.sh next's exit (3 blocked, 4 unknown, 5 stopped)")
    error = models.TextField(blank=True, help_text="why the last read gave no answer ('' when it did)")
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["project", "issue_key"]
        constraints = [models.UniqueConstraint(fields=["project", "issue_key"], name="machine_answer_once")]
        indexes = [models.Index(fields=["project", "kind"]), models.Index(fields=["project", "story"])]

    def __str__(self):
        return f"{self.issue_key} {self.state}"


class EpicLink(models.Model):
    """One link from an epic to one of the app's own things (JSW-76, ``core.epics``). The epic is Jira's (an Epic of
    the project, by its key): its issues and stories are its children in Jira, read from the read model, never stored
    here. What Jira can't hold is linked here, one row per link, typed by ``kind``: an ``idea``, a backlog ``item``, a
    backlog ``request``, a ``job`` (``target`` its id), or a ``ref`` (``target`` a doc path or a URL: design notes until
    a Docs section exists). A new kind is a new value of ``kind``, never a new field. A thing of the app is on one epic
    at most (linking it elsewhere moves it); a ref may be on several."""

    KINDS = [("idea", "an idea"), ("item", "a backlog item"), ("request", "a backlog request"), ("job", "a job"),
             ("ref", "a ref: a doc path or a URL")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="epic_links")
    epic_key = models.CharField(max_length=40, help_text="the Jira Epic's key")
    kind = models.CharField(max_length=10, choices=KINDS)
    target = models.CharField(max_length=300, help_text="the thing's id, or a ref's path or URL")
    by = models.CharField(max_length=100)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["project", "epic_key", "kind", "pk"]
        constraints = [models.UniqueConstraint(fields=["project", "epic_key", "kind", "target"], name="epic_link_once")]
        indexes = [models.Index(fields=["project", "kind", "target"])]

    def __str__(self):
        return f"{self.epic_key} {self.kind} {self.target}"


class StoryAction(models.Model):
    """One step on a story the app takes (JSW-73, ``core.stories``), run by Dagster (the ``story_action`` job):

    - ``read``: ``repos.sh story`` read again (Read again, an edge edited, a landing into the story's branch);
    - ``start``: a ready feature's branch and worktree (``repos.sh cut <FEATURE>``), its instance read, and its executor
      run queued there (``run``);
    - ``cut``: the story's own worktree when the machine asks for a model run on it (``repos.sh cut <STORY>``), its
      instance read, and the story's QA queued there when the project's QA setting is on;
    - ``advance``: the machine's script step on the story (``repos.sh advance <STORY>``, JSW-92): its branch or QA
      worktree cut, a refresh, as the machine's answer asks (``who=script``).

    ``issue_key`` is the story's, ``target`` the feature's (a start) or the story's. ``results`` says what happened,
    step by step. Liveness's rule applies (JSW-19)."""

    KINDS = [("read", "read the plan again"), ("start", "start a ready feature"), ("cut", "the story's worktree"),
             ("advance", "the machine's script step"),
             # JSW-92: the user's commands from the story page, run through the app's confirmed entry (core.entries)
             ("dismiss", "dismiss a finding"), ("confirm-fixes", "the fixes feature"),
             ("override", "land without passing QA"), ("release-hold", "release the landing hold"),
             ("relink", "a dependency added or dropped")]
    USER_COMMANDS = ("dismiss", "confirm-fixes", "override", "release-hold", "relink")
    STATUSES = StatusCheck.STATUSES

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="story_actions")
    issue_key = models.CharField(max_length=40, help_text="the story's key")
    kind = models.CharField(max_length=20, choices=KINDS)
    target = models.CharField(max_length=40, help_text="a start's or a relink's feature; the story's key otherwise")
    args = models.JSONField(default=dict, blank=True,
                            help_text="a user command's arguments (JSW-92): finding, reason, findings, depends_on, op")
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    requested_by = models.CharField(max_length=40, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True, help_text="running: its last heartbeat (JSW-19)")
    dagster_seen_at = models.DateTimeField(
        null=True, blank=True, help_text="queued: when the sensor last found Dagster holding its run (JSW-19)")
    results = models.JSONField(default=dict, blank=True)
    run = models.ForeignKey("Run", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                            help_text="a start's executor run, a cut's QA run: what it queued")
    agent_session = models.ForeignKey(
        "AgentSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="the agent session that asked for it (JSW-111): the run it queues is that session's")
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["project", "-created", "-pk"]
        indexes = [models.Index(fields=["status"]), models.Index(fields=["issue_key"])]

    def __str__(self):
        return f"{self.issue_key} {self.kind} {self.target} {self.status}"


class Landing(models.Model):
    """Merge an approved issue's PR(s) from the app, one landing at a time per project (JSW-21, ``core.landing``).

    Queued from the issue's row once its latest reviewer run is approved, with no executor run since; run by
    Dagster (the ``landing`` job, one per project: its ``jsw/project`` tag). What to merge is ``repos.sh merge``'s (JSW-92): the
    open PRs (``gh.sh pr merge --merge``), then, with member repos, the plugin's lander and the landing PR, last
    (JSW-88). ``steps`` is what it did (``{step, ok, detail}``), ``merged`` the PRs it merged. ``tips`` are the bases' tips once it landed (``{repo, slug, base, sha}``): another worktree
    whose branch doesn't contain one is behind its base. ``failed`` stops at the first step that failed, ``error``
    its reason; ``cancelled`` only while queued or paused.

    ``paused`` (JSW-33): it met the merge-conflict pause (the machine's ``conflict``) and waits for the conflict's
    resolution and its review, ``error`` saying why; no Dagster run holds it, so ``core.liveness`` never expires it.
    Once the resolution review approves, a new landing (``resumes`` this one) is queued and this one is ``resumed``.

    ``policy`` (JSW-44): an agent's merge by policy (``core.merge_policy``): who asked, the setting it went under and
    what was checked (``summary``, said in a comment on each PR it merges). Empty for a staff session's Merge.
    """

    STATUSES = [*Run.STATUSES, ("paused", "paused"), ("resumed", "resumed")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="landings")
    instance = models.ForeignKey(Instance, on_delete=models.SET_NULL, null=True, blank=True, related_name="landings")
    issue_key = models.CharField(max_length=40)
    worktree_path = models.CharField(max_length=500)
    branch = models.CharField(max_length=300)
    status = models.CharField(max_length=20, choices=STATUSES, default="queued")
    requested_by = models.CharField(max_length=40, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    heartbeat_at = models.DateTimeField(null=True, blank=True)
    dagster_seen_at = models.DateTimeField(
        null=True, blank=True, help_text="queued: when the sensor last found Dagster holding its run")
    steps = models.JSONField(default=list, blank=True)
    merged = models.JSONField(default=list, blank=True, help_text="the PRs it merged, by URL")
    tips = models.JSONField(default=list, blank=True, help_text="each merged repo's base tip once landed")
    error = models.TextField(blank=True)
    resumes = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="resumed_by",
                                help_text="the paused landing this one carries on, after a conflict's resolution")
    policy = models.JSONField(default=dict, blank=True,
                              help_text="merge by policy (JSW-44): the agent that asked, the setting and what was checked")
    agent_session = models.ForeignKey(
        "AgentSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="queued_landings",
        help_text="the agent session that asked for it (JSW-116, as Run.agent_session): its jsw merge (a station's: "
                  "none); null = a staff session's Merge. GET agent/runs/ (jsw wait --mine)")

    class Meta:
        ordering = ["project", "-created"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"{self.project.slug} landing {self.pk} {self.issue_key} {self.status}"


class UserEntry(models.Model):
    """The app's confirmed entry to one of the user's commands (JSW-92, D16; ``core.entries``, the plugin's
    contracts/user-entry.txt): who decided (``requested_by``: the user's click, or the agent whose merge by policy runs
    under the user's away box, ``started`` ``policy``), which command, on which key, when. Made by the job that runs the
    command, from the row the decision made (a :class:`Landing` for merge and land, a :class:`StoryAction` for the story
    page's commands), one per ``repos.sh`` call: its ``secret`` is handed to that call alone (``JSW_ENTRY_SECRET``), and
    the plugin asks the app to confirm it (``GET entries/<id>/confirm/``) before it reads anything; the confirm uses it
    (``used``), so it confirms once."""

    COMMANDS = ("merge", "land", "relink", "confirm-fixes", "dismiss", "override", "release-hold")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="user_entries")
    issue_key = models.CharField(max_length=40, help_text="the key the command names")
    command = models.CharField(max_length=20, choices=[(c, c) for c in COMMANDS])
    started = models.CharField(max_length=10, choices=[("user", "user"), ("policy", "policy")], default="user")
    requested_by = models.CharField(max_length=40, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    secret = models.CharField(max_length=64, help_text="handed to its one repos.sh call; never shown")
    used = models.DateTimeField(null=True, blank=True, help_text="when the plugin's confirm used it")
    landing = models.ForeignKey(Landing, on_delete=models.CASCADE, null=True, blank=True, related_name="entries")
    story_action = models.ForeignKey("StoryAction", on_delete=models.CASCADE, null=True, blank=True,
                                     related_name="entries")

    class Meta:
        ordering = ["project", "-created", "-pk"]

    def __str__(self):
        return f"{self.project.slug} entry {self.pk} {self.command} {self.issue_key}"


class Grant(models.Model):
    """A standing answer to one of the app's own questions, set by a staff user (JSW-33; ``core.grants``).

    ``scope`` is what it answers: ``resolve-conflicts`` (start the resolver on a merge-conflict pause without asking),
    ``done`` and ``wipe`` (an agent may mark the issue Done or wipe its instance, JSW-41) and ``merge`` (who merges into
    the base, JSW-44) are settable; ``answer-recommended`` (``backlog/agent-interface.md``) not yet. They are values of
    the same field, so the scopes live in ``core.grants.SCOPES`` (``SETTABLE``), never as the field's choices. ``level`` is ``project`` (the default) or ``issue`` (``issue_key``), which overrides
    it either way: ``allow`` false is a deny. A grant is never deleted or edited: setting one clears the one it
    replaces, and a cleared (``cleared_at``) or expired (``expires_at`` past) grant is kept for the record and never
    read as granted. A grant answers only the app's question: Claude Code's permission asks inside a run stay the
    user's click. ``value`` is what an allow allows where a scope has a choice: ``merge``'s policy (JSW-44,
    ``approved-green`` or ``approved``; a deny, or no grant, is "You merge"); empty for every other scope.
    """

    LEVELS = [("project", "project"), ("issue", "issue")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="grants")
    scope = models.CharField(max_length=40)
    level = models.CharField(max_length=10, choices=LEVELS)
    issue_key = models.CharField(max_length=40, blank=True, help_text="the issue an issue-level grant is for")
    allow = models.BooleanField(default=True, help_text="false: a deny, which overrides an allow above it")
    value = models.CharField(max_length=20, blank=True,
                             help_text="what an allow allows, for a scope with a choice: merge's policy (JSW-44)")
    set_by = models.CharField(max_length=40)
    set_at = models.DateTimeField()
    expires_at = models.DateTimeField(null=True, blank=True)
    cleared_by = models.CharField(max_length=40, blank=True)
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["project", "-set_at", "-pk"]
        indexes = [models.Index(fields=["project", "scope", "level", "issue_key"])]

    def __str__(self):
        where = self.issue_key if self.level == "issue" else "project"
        return f"{self.project.slug} {self.scope} {where} {'allow' if self.allow else 'deny'}"


class ToolRule(models.Model):
    """A tool a project's runs may use without asking, beyond the fixed ones (JSW-38; ``core.tool_rules``).

    ``rule`` is Claude Code's own rule syntax, passed through to ``--allowedTools`` (``Monitor``,
    ``WebFetch(domain:docs.djangoproject.com)``, ``Skill(claude-api)``), checked when it is set, never at queue time.
    Never a Bash rule (a Bash command is allowed once or for a run, on its card), but our own commands' prefixes.
    Kept like a grant: a ``level`` (``project``, or ``issue`` with its key, which wins for that rule either way),
    ``allow`` or deny, never edited or deleted: setting one clears the one it replaces (same rule, level and key), a
    cleared one is kept for the record. ``source_ask``: the permission card whose "Allow for this project" set it.
    """

    LEVELS = Grant.LEVELS

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="tool_rules")
    level = models.CharField(max_length=10, choices=LEVELS)
    issue_key = models.CharField(max_length=40, blank=True)
    rule = models.CharField(max_length=300)
    allow = models.BooleanField(default=True, help_text="false: a deny, which takes a project rule away from an issue")
    set_by = models.CharField(max_length=40)
    set_at = models.DateTimeField()
    cleared_by = models.CharField(max_length=40, blank=True)
    cleared_at = models.DateTimeField(null=True, blank=True)
    source_ask = models.ForeignKey("RunAsk", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["project", "-set_at", "-pk"]
        indexes = [models.Index(fields=["project", "level", "issue_key"])]

    def __str__(self):
        where = self.issue_key if self.level == "issue" else "project"
        return f"{self.project.slug} {self.rule} {where} {'allow' if self.allow else 'deny'}"


class RunLimit(models.Model):
    """A project's limit for one kind of run (``core.run_limits``), over its default: ``time``, the minutes after which
    one notice is given (``minutes`` null: none is), or ``context``, the ``tokens`` its conversation may hold. Kept like a
    tool rule: setting one clears the one it replaces, clearing one restores the default, and a cleared row is kept for
    the record."""

    WHAT = [("time", "time: a notice"), ("context", "context: the run stops")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="run_limits")
    kind = models.CharField(max_length=20, choices=Run.KINDS)
    what = models.CharField(max_length=10, choices=WHAT, default="time")
    minutes = models.PositiveSmallIntegerField(null=True, blank=True)
    tokens = models.PositiveIntegerField(null=True, blank=True)
    set_by = models.CharField(max_length=40)
    set_at = models.DateTimeField()
    cleared_by = models.CharField(max_length=40, blank=True)
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["project", "-set_at", "-pk"]
        indexes = [models.Index(fields=["project", "kind"])]

    def __str__(self):
        said = f"{self.tokens} tokens" if self.what == "context" else f"{self.minutes} min" if self.minutes else "no notice"
        return f"{self.project.slug} {self.kind} {said}"


class ModelPrice(models.Model):
    """A model's API prices per million tokens (JSW-38; ``core.run_costs``), staff-edited on Settings → Prices: what
    a run's tokens would cost, API-equivalent. A model without a row has no estimate (never $0). ``context_window``
    (JSW-58): its context window in tokens, what a live run's context meter reads; null = unknown."""

    model = models.CharField(max_length=100, unique=True, help_text="as the stream names it (claude-opus-5-5)")
    context_window = models.PositiveIntegerField(null=True, blank=True, help_text="tokens; null = unknown (JSW-58)")
    input = models.FloatField()
    cache_read = models.FloatField()
    cache_write_5m = models.FloatField()
    cache_write_1h = models.FloatField()
    output = models.FloatField()
    updated_by = models.CharField(max_length=40, blank=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["model"]

    def __str__(self):
        return self.model


class CostSetting(models.Model):
    """The workspace's cost settings (JSW-38), one row (pk 1): ``window_k_usd``, K, the API-equivalent dollars per 1%
    of a subscription's 5-hour window (``backlog/cache-resume-vs-fresh.md`` §2b); null = dollars only. The follow-up
    badge's two session sizes (§7): a warm session up to ``resume_short_max_tokens`` resumes for a short fix (and by
    default), up to ``resume_long_max_tokens`` for a long one. A live run's context warnings (JSW-58,
    ``run.context_high``): ``context_warn_pct`` and ``context_high_pct`` of its limit (``core.run_limits``), 0 < warn <
    high < 100. From the first on, a session has little room for another round (``core.context_limit.room``)."""

    RESUME_SHORT_DEFAULT, RESUME_LONG_DEFAULT = 200_000, 100_000
    CONTEXT_WARN_DEFAULT, CONTEXT_HIGH_DEFAULT = 90, 97

    window_k_usd = models.FloatField(null=True, blank=True)
    resume_short_max_tokens = models.PositiveIntegerField(default=RESUME_SHORT_DEFAULT)
    resume_long_max_tokens = models.PositiveIntegerField(default=RESUME_LONG_DEFAULT)
    context_warn_pct = models.PositiveSmallIntegerField(default=CONTEXT_WARN_DEFAULT)
    context_high_pct = models.PositiveSmallIntegerField(default=CONTEXT_HIGH_DEFAULT)
    updated_by = models.CharField(max_length=40, blank=True)
    updated = models.DateTimeField(auto_now=True)


class QaSetting(models.Model):
    """This station's QA (JSW-51, ``core.qa``), one row (pk 1), as ``CostSetting`` is: whether it runs QA (Chrome with
    Claude in Chrome signed in: one browser, so one QA run at a time), off by default. Its QA runs' profile is a team's
    (JSW-61, ``core.teams``)."""

    enabled = models.BooleanField(default=False, help_text="this station runs QA: Chrome with Claude in Chrome")
    updated_by = models.CharField(max_length=40, blank=True)
    updated = models.DateTimeField(auto_now=True)


class Resolution(models.Model):
    """One way out of a merge-conflict pause, and its review (JSW-33; ``core.resolutions``).

    ``by`` ``agent``: the executor in resolve mode (``resolver_run``), started by a staff user's "Let the agent resolve
    it" or by a grant (``grant``); ``hand``: the machine stopped reading ``conflict`` with no resolver running (a merge
    pushed by hand). Then the resolution review (``review_run``, a fresh reviewer run). ``status``:

    - ``resolving``: the resolver runs; ``reviewing``: its review is queued or runs (``review_run`` null: not queued
      yet, the worktree was busy);
    - ``approved``: the review approved, the flow resumes (a paused landing is queued again);
    - ``failed``: the resolver didn't resolve, or the review didn't approve: ``error`` says why, and the issue stays
      paused until a new resolution, or its review again, approves;
    - ``abandoned``: a merge-screen session the user left (JSW-34): the worktree is as it found it, the card asks again.

    ``conflict`` is the machine's reason when it started (``repos.sh gate``'s before JSW-93), ``sensitive`` the files
    the plugin marked for a human (``repos.sh conflicts``' base rows).
    ``screen`` (JSW-34, ``core.merge_screen``): a ``hand`` resolution made on the app's three-way merge screen, which
    stays ``resolving`` while the user works: each repo's HEAD before (``heads``), its base and conflicted files
    (``repos``), and when it was pushed. Empty for a merge pushed outside the app.
    """

    STATUSES = [("resolving", "resolving"), ("reviewing", "reviewing"), ("approved", "approved"), ("failed", "failed"),
                ("abandoned", "abandoned")]
    BY = [("agent", "agent"), ("hand", "hand")]
    LIVE = ("resolving", "reviewing")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="resolutions")
    instance = models.ForeignKey(Instance, on_delete=models.SET_NULL, null=True, blank=True, related_name="resolutions")
    issue_key = models.CharField(max_length=40)
    worktree_path = models.CharField(max_length=500)
    status = models.CharField(max_length=20, choices=STATUSES)
    by = models.CharField(max_length=10, choices=BY)
    started_by = models.CharField(max_length=40, blank=True, help_text="who asked for the agent; blank for a grant")
    grant = models.ForeignKey(Grant, on_delete=models.SET_NULL, null=True, blank=True, related_name="resolutions",
                              help_text="the grant that started the resolver without asking")
    conflict = models.CharField(max_length=500, blank=True, help_text="the machine's reason when it started")
    sensitive = models.JSONField(default=list, blank=True)
    resolver_run = models.ForeignKey(Run, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="resolved_conflicts")
    review_run = models.ForeignKey(Run, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="reviewed_resolutions")
    error = models.TextField(blank=True)
    screen = models.JSONField(default=dict, blank=True, help_text="the merge screen's session (JSW-34)")
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["project", "-created", "-pk"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"{self.project.slug} resolution {self.pk} {self.issue_key} {self.by} {self.status}"


class RunAsk(models.Model):
    """What a run asks the human while it runs (onboarding slice 4b, ``core.asks``).

    ``claude -p --permission-prompt-tool mcp__jsw__permit``: every ``AskUserQuestion`` (a
    ``question``) and every tool call outside the run's allowed tools (a ``permission``) reaches
    ``core/permit_mcp.py``, which files a row here and waits for its answer, then hands it back
    into the same session. ``pending``, then ``answered`` (a question), ``allowed`` or ``denied``
    (a permission), or ``expired`` (no answer by ``expires_at``, or the run ended). ``questions``
    is the normalized form of a question's input (``q1``…, its options); ``answers`` what the
    human picked or typed per question; ``reply`` a free-form answer instead. ``message`` is what
    the run is told when it is denied or expired.
    """

    KINDS = [("question", "question"), ("permission", "permission")]
    STATUSES = [("pending", "pending"), ("answered", "answered"), ("allowed", "allowed"), ("denied", "denied"),
                ("expired", "expired")]

    setup_run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="asks")
    kind = models.CharField(max_length=20, choices=KINDS)
    status = models.CharField(max_length=20, choices=STATUSES, default="pending")
    tool_use_id = models.CharField(max_length=100, blank=True)
    tool_name = models.CharField(max_length=200, blank=True)
    input = models.JSONField(default=dict)
    questions = models.JSONField(default=list)
    answers = models.JSONField(default=list)
    reply = models.TextField(blank=True)
    note = models.TextField(blank=True, help_text="the human's note with a permission decision")
    message = models.TextField(blank=True)
    decided_by = models.CharField(max_length=100, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    # JSW-38: a human's allow can also allow the same rule for the rest of the run (and its revisions) or for the
    # project; an ask a rule allowed has no card (``decided_by`` rule:<source>:<id>) and names that rule here.
    scope = models.CharField(max_length=10, blank=True, help_text="'run' or 'project': what the human's allow set")
    rule = models.TextField(blank=True, help_text="the rule it set (scope; a Bash call's exact command), or the one that "
                                                  "allowed it")
    tool_rule = models.ForeignKey(ToolRule, on_delete=models.SET_NULL, null=True, blank=True, related_name="asks",
                                  help_text="the project or issue rule it set or was allowed by")

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"run {self.setup_run_id} {self.kind} {self.pk} {self.status}"

    @property
    def project_id(self) -> int:
        """The run's project: its events (``core.events.emit``) belong to it."""
        return self.setup_run.project_id


class BacklogItem(models.Model):
    """A finding or a request, before anything reaches Jira (JSW-35, ``core.backlog``): the app's own intake data.

    An item isn't an issue: its ``status`` ends at ``planned`` (``issue_keys``, the issues its request's assigner run
    created), and whether those issues are done is read from ``JiraIssue`` on display, never stored here. ``new`` →
    ``triaged`` → ``in_request`` (``request``, its current one) → ``planned``; or ``merged`` (``merged_into``) or
    ``rejected`` (``reject_reason``), which ``reopen`` takes back to ``new``. ``by`` is who added it as they said it (a
    user's name, a session's label); ``user`` the signed-in user who added it from the web, who may edit it while it
    is ``new`` (null for one added by ``manage.py backlog``). ``refs`` are free references: issue keys, PR URLs,
    backlog doc paths.

    **Who added it, as the app knows it** (JSW-100): ``added_kind`` is the request's actor (``core.actors``): ``staff``,
    ``agent`` (``added_session``, its agent session) or ``run`` (``added_run``, a job's
    manager run by its own token: its job, issue and conversation are the run's), or ``command`` (``manage.py backlog``,
    whose ``by`` is what it was told); empty for an item from before. Never from text the caller sends.
    """

    ADDED_KINDS = [("staff", "staff"), ("agent", "agent"), ("run", "run"), ("command", "command")]

    STATUSES = [("new", "new"), ("triaged", "triaged"), ("in_request", "in request"), ("planned", "planned"),
                ("merged", "merged"), ("rejected", "rejected")]
    URGENCIES = [("now", "now"), ("soon", "soon"), ("later", "later")]
    IMPACTS = [("high", "high"), ("medium", "medium"), ("low", "low")]
    # lead and manager: the agent seats to come (backlog/agent-team.md).
    SOURCES = [("human", "human"), ("session", "session"), ("run", "run"), ("review", "review"), ("lead", "lead"),
               ("manager", "manager")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="backlog_items")
    title = models.CharField(max_length=300)
    what = models.TextField(blank=True, help_text="Markdown")
    why = models.TextField(blank=True, help_text="Markdown")
    urgency = models.CharField(max_length=10, choices=URGENCIES, default="soon")
    impact = models.CharField(max_length=10, choices=IMPACTS, default="medium")
    source = models.CharField(max_length=10, choices=SOURCES, default="human")
    by = models.CharField(max_length=100)
    user = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                             help_text="the signed-in user who added it from the web")
    run = models.ForeignKey(Run, on_delete=models.SET_NULL, null=True, blank=True, related_name="backlog_items",
                            help_text="the run it came from, if any")
    refs = models.JSONField(default=list, blank=True, help_text="issue keys, PR URLs, backlog doc paths")
    status = models.CharField(max_length=20, choices=STATUSES, default="new")
    merged_into = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="merged_items")
    request = models.ForeignKey("BacklogRequest", on_delete=models.SET_NULL, null=True, blank=True,
                                related_name="current_items", help_text="its current request")
    issue_keys = models.JSONField(default=list, blank=True, help_text="the issues its request was planned as")
    reject_reason = models.TextField(blank=True)
    idea = models.ForeignKey("Idea", on_delete=models.SET_NULL, null=True, blank=True, related_name="items",
                             help_text="the idea it was promoted from (JSW-52)")
    # JSW-100: who added it, from the request's actor.
    added_kind = models.CharField(max_length=10, choices=ADDED_KINDS, blank=True,
                                  help_text="who added it as the app knows it; empty: from before JSW-100")
    added_session = models.ForeignKey("AgentSession", on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name="+", help_text="the agent session that added it")
    added_run = models.ForeignKey(Run, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                  help_text="the job's manager run that added it, by its own token")
    tags = models.ManyToManyField("BacklogTag", blank=True, related_name="items",
                                  help_text="what it is about, from its project's list (core.backlog_tags)")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["project", "-created", "-pk"]
        indexes = [models.Index(fields=["project", "status"])]

    def __str__(self):
        return f"{self.project.slug} backlog item {self.pk} {self.status}"


class BacklogTag(models.Model):
    """A tag of a project's backlog (backlog 1020, ``core.backlog_tags``): which part of the app or which kind of work an
    item is about. One short list per project: an item takes tags from it (several), and a new one is made on purpose.
    ``name`` is kept as ``backlog_tags.name_of`` writes it (lower case, hyphens for spaces), so one word is one tag."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="backlog_tags")
    name = models.CharField(max_length=40)
    by = models.CharField(max_length=100)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["project", "name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="backlog_tag_once")]

    def __str__(self):
        return f"{self.project.slug} backlog tag {self.name}"


class BacklogRequest(models.Model):
    """Backlog items combined into one request for the assigner (JSW-35, ``core.backlog``).

    ``draft`` (its title, text and items edited) → ``planning`` (``run``, the assigner run it queued; a question the
    assigner asked is answered by a revision of that run, which the request follows) → ``planned`` (``issue_keys``,
    the issues the run created) or ``failed`` (``error``: its items are back to ``triaged``); a draft can be
    ``discarded`` (its items back to ``triaged`` as well). It keeps its items and their order after it ends
    (``BacklogRequestItem``), while an item's ``request`` is its current one.
    """

    STATUSES = [("draft", "draft"), ("planning", "planning"), ("planned", "planned"), ("failed", "failed"),
                ("discarded", "discarded")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="backlog_requests")
    title = models.CharField(max_length=300)
    text = models.TextField(blank=True, help_text="the request for the assigner, Markdown")
    status = models.CharField(max_length=20, choices=STATUSES, default="draft")
    items = models.ManyToManyField(BacklogItem, through="BacklogRequestItem", related_name="requests")
    run = models.ForeignKey(Run, on_delete=models.SET_NULL, null=True, blank=True, related_name="backlog_requests",
                            help_text="the assigner run it queued; its revisions answer the assigner's questions")
    issue_keys = models.JSONField(default=list, blank=True, help_text="the issues its run created")
    team = models.ForeignKey(
        Team, on_delete=models.PROTECT, null=True, blank=True, related_name="requests",
        help_text="the team its runs take their profiles from (JSW-61), chosen at Plan it; null = the station's default")
    error = models.TextField(blank=True)
    by = models.CharField(max_length=100)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["project", "-created", "-pk"]
        indexes = [models.Index(fields=["project", "status"])]

    def __str__(self):
        return f"{self.project.slug} backlog request {self.pk} {self.status}"


class BacklogRequestItem(models.Model):
    """An item of a request, at its place in the order chosen."""

    request = models.ForeignKey(BacklogRequest, on_delete=models.CASCADE, related_name="entries")
    item = models.ForeignKey(BacklogItem, on_delete=models.CASCADE, related_name="entries")
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["request", "position"]
        constraints = [models.UniqueConstraint(fields=["request", "item"], name="backlog_request_item_once")]


class Idea(models.Model):
    """A "what if", before the backlog (JSW-52, ``core.ideas``): explored, then promoted into backlog items, or parked,
    or dropped.

    ``words`` are the user's own words, quoted; ``body`` the design, both Markdown, kept here so every station and the
    lead read the same one. ``seed`` → ``exploring`` → ``shaped``, and ``parked`` / ``dropped`` (``drop_reason``) from
    any of them, freely back and forth; ``promoted`` only by ``ideas.promote``, which makes backlog items
    (``BacklogItem.idea``) and is final (a promoted idea may promote more). ``by``, ``user`` and ``source`` as a backlog
    item's. ``conversation`` and ``moment`` (a message uuid or a timestamp in it, free text) say where it came up.
    Links are to ideas of the same project: ``depends_on`` (read back as ``depended_on_by``), ``alternative_to``
    (symmetrical: either side lists the other), ``part_of`` (read back as ``parts``).
    """

    STATUSES = [("seed", "seed"), ("exploring", "exploring"), ("shaped", "shaped"), ("promoted", "promoted"),
                ("parked", "parked"), ("dropped", "dropped")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="ideas")
    title = models.CharField(max_length=300)
    words = models.TextField(blank=True, help_text="the user's words, quoted, Markdown")
    body = models.TextField(blank=True, help_text="the design, Markdown")
    status = models.CharField(max_length=20, choices=STATUSES, default="seed")
    drop_reason = models.TextField(blank=True)
    source = models.CharField(max_length=10, choices=BacklogItem.SOURCES, default="human")
    by = models.CharField(max_length=100)
    user = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                             help_text="the staff user who added it from the web")
    conversation = models.ForeignKey(Conversation, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="ideas", help_text="the conversation it came up in")
    moment = models.CharField(max_length=100, blank=True, help_text="a message uuid or a timestamp in it")
    refs = models.JSONField(default=list, blank=True, help_text="issue keys, PR URLs, doc paths, backlog items")
    depends_on = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="depended_on_by")
    alternative_to = models.ManyToManyField("self", symmetrical=True, blank=True)
    part_of = models.ManyToManyField("self", symmetrical=False, blank=True, related_name="parts")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["project", "-created", "-pk"]
        indexes = [models.Index(fields=["project", "status"])]

    def __str__(self):
        return f"{self.project.slug} idea {self.pk} {self.status}"


class IdeaQuestion(models.Model):
    """An idea's open question (JSW-52): numbered within its idea (1, 2, …, never reused), answered in the app in the
    user's own words (``answer``, ``answered_by``, ``answered_at``; ``relayed`` when a session recorded an answer the
    user gave it in chat), or withdrawn (``withdraw_reason``)."""

    STATUSES = [("open", "open"), ("answered", "answered"), ("withdrawn", "withdrawn")]

    idea = models.ForeignKey(Idea, on_delete=models.CASCADE, related_name="questions")
    number = models.PositiveIntegerField()
    text = models.TextField(help_text="Markdown")
    suggestion = models.TextField(blank=True, help_text="the asker's suggested answer, Markdown")
    status = models.CharField(max_length=20, choices=STATUSES, default="open")
    answer = models.TextField(blank=True, help_text="the user's words, Markdown")
    answered_by = models.CharField(max_length=100, blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    relayed = models.BooleanField(default=False, help_text="a session recorded the answer the user gave in chat")
    withdraw_reason = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["idea", "number"]
        constraints = [models.UniqueConstraint(fields=["idea", "number"], name="uniq_idea_question_number")]
        indexes = [models.Index(fields=["status"])]

    def __str__(self):
        return f"idea {self.idea_id} question {self.number} {self.status}"


class Event(models.Model):
    """Append-only outbox of every state change (ControlFreak's, copied at ada8bed).

    Written only by ``core.events.emit``, last in its transaction: ids are commit-ordered, so
    a reader at "after id N" never skips one.
    """

    type = models.CharField(max_length=60, db_index=True)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True, blank=True, related_name="events")
    issue_key = models.CharField(
        max_length=40, blank=True, db_index=True,
        help_text="the issue it is about (events/?issue=, JSW-42): its subject's, or its payload's key; blank = none")
    subject_type = models.CharField(max_length=30)
    subject_id = models.BigIntegerField()
    payload = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [models.Index(fields=["subject_type", "subject_id"])]

    def __str__(self):
        return f"{self.id} {self.type}"


class AgentSession(models.Model):
    """A coding assistant's session with the app (JSW-41, ``core.agents``): its role, lane and scopes, and who it
    acts for.

    A staff user creates one on Settings → Agents, which shows a **start code** once: single use, ten minutes
    (``code_hash``, ``code_expires_at``). ``POST agent/exchange`` trades it for a **bearer token**; only the sha256 of
    either is kept (as ``Run.ask_token_hash``), and the code's is blanked once used. The token works until
    ``expires_at`` (12 h by default) or a revoke. ``role`` is ``lead``, ``manager`` or ``station`` (JSW-45: a hub's
    read of this station, ``read`` and ``sync`` only); ``lane`` the issue keys a
    manager may act on (empty: any issue); ``scopes`` what it may do (``core.actors.SCOPES``). Every row and event it
    writes names it for its user: ``manager-2 for admin`` (``core.actors.Actor.name``).

    **Bound to its conversation** (JSW-55): ``conversation_id`` is the Claude Code conversation that exchanged the code
    (``jsw login`` sends its ``CLAUDE_CODE_SESSION_ID``); its token is refused from any other. Blank: exchanged from no
    conversation (a hub's read of a station, a plain terminal), so bound to none.

    **A lead conversation** (``role`` ``lead``, JSW-55) is made in the Lead view, never on Settings → Agents: one is
    live at a time (``LeadSeat``), it has no expiry (``expires_at`` null: it ends by a handover or a revoke,
    ``ended_how``), ``previous`` is the lead it took over from, and the ``away_*`` fields are the user's away grant
    for it (``core.agents.away``): a switch, the boxes ticked, an optional end.
    """

    ROLES = [("lead", "lead"), ("manager", "manager"), ("station", "station")]

    label = models.CharField(max_length=20, help_text="its name in every row it writes: manager-2")
    role = models.CharField(max_length=10, choices=ROLES)
    lane = models.JSONField(default=list, blank=True, help_text="issue keys a manager may act on; [] = any issue")
    scopes = models.JSONField(default=list, blank=True)
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE, related_name="agent_sessions",
                             help_text="the staff user who created it, whom it acts for")
    created = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True,
                                      help_text="the token's end; null = none (a lead conversation)")
    code_hash = models.CharField(max_length=64, blank=True, db_index=True,
                                 help_text="sha256 of the start code; blank once exchanged")
    code_expires_at = models.DateTimeField()
    exchanged_at = models.DateTimeField(null=True, blank=True)
    token_hash = models.CharField(max_length=64, blank=True, db_index=True, help_text="sha256 of the bearer token")
    # A station session's token, traded for a new one (core.agents.renew): until the new one is first used the old one
    # goes on working, to its own end, so a trade cut short leaves the hub with one that works.
    renewed_at = models.DateTimeField(null=True, blank=True, help_text="when its token was last traded for a new one")
    old_token_hash = models.CharField(max_length=64, blank=True, db_index=True,
                                      help_text="sha256 of the token before the last trade; blank once the new one was used")
    old_token_expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.CharField(max_length=40, blank=True)
    last_call_at = models.DateTimeField(null=True, blank=True)
    last_call = models.CharField(max_length=200, blank=True, help_text="its last request: method and path")
    conversation_id = models.CharField(
        max_length=80, blank=True, db_index=True,
        help_text="the Claude Code conversation it is bound to (its session id); blank = none")
    ended_how = models.CharField(max_length=10, blank=True,
                                 help_text="how it ended: revoked, handover (a lead's, to the next lead) or replaced (its "
                                           "conversation signed in again, core.login_requests); blank = not ended")
    previous = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="successors",
                                 help_text="a lead conversation: the lead it took over from")
    away_on = models.BooleanField(default=False, help_text="a lead conversation: away mode's switch")
    away_boxes = models.JSONField(default=list, blank=True,
                                  help_text="a lead conversation: the away boxes ticked (core.agents.AWAY_BOXES)")
    away_until = models.DateTimeField(null=True, blank=True, help_text="away mode's end; null = until switched off")
    away_set_by = models.CharField(max_length=40, blank=True)
    away_set_at = models.DateTimeField(null=True, blank=True)
    # JSW-56: what a lead conversation started with, on the line its code was shown with (core.lead_start).
    instructions = models.ForeignKey(
        "LeadInstructions", on_delete=models.PROTECT, null=True, blank=True, related_name="leads",
        help_text="a lead conversation: the standing instructions' version its start line carried; null = none")
    # JSW-59: the brief it started with, in place of the recap the line carried before (start_recap, dropped: a recap
    # is read on demand, ``jsw recap --session``).
    brief_of = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="briefed",
        help_text="a lead conversation: the predecessor whose brief its start line carried (the live lead when the "
                  "code was made, else the latest that started); null = none")
    start_brief = models.ForeignKey(
        "LeadHandover", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="a lead conversation: the brief version its start line carried (the predecessor's latest then); "
                  "null = none")
    without_brief = models.BooleanField(
        default=False, help_text="a lead conversation: the user chose to start it without its predecessor's brief, "
                                 "which had none")
    class Meta:
        ordering = ["-created", "-pk"]

    def __str__(self):
        return f"{self.label} ({self.role}) for {self.user}"


class LoginRequest(models.Model):
    """A session's request to sign in, which the user allows or denies in the app (backlog item 49,
    ``core.login_requests``). ``public_id`` is in the link and opens nothing by itself; ``secret_hash`` is the sha256 of
    the secret ``jsw`` holds, which alone collects the token, once. The ``AgentSession`` is made when it is collected."""

    STATUSES = [(s, s) for s in ("pending", "allowed", "denied", "ended", "collected")]

    public_id = models.CharField(max_length=32, unique=True, help_text="names it in its link; not a secret")
    secret_hash = models.CharField(max_length=64, unique=True, help_text="sha256 of the secret jsw collects its token with")
    check_code = models.CharField(max_length=7, help_text="shown by the session and on the page, for the user to compare")
    label = models.CharField(max_length=20, blank=True, help_text="the label asked for; blank = the next free manager-N")
    scopes = models.JSONField(default=list, help_text="the scopes asked for")
    lane = models.JSONField(default=list, blank=True, help_text="issue keys asked for; [] = any issue")
    hours = models.PositiveIntegerField(help_text="how long it asked for")
    conversation_id = models.CharField(max_length=80, blank=True, help_text="the conversation it says it comes from")
    address = models.CharField(max_length=45, help_text="the client address it was asked from")
    created = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=10, choices=STATUSES, default="pending", db_index=True)
    ended_why = models.CharField(max_length=20, blank=True, help_text="time, not collected, or replaced (asked again)")
    answered_by = models.ForeignKey("auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    answered_at = models.DateTimeField(null=True, blank=True)
    allowed_scopes = models.JSONField(default=list, blank=True)
    allowed_hours = models.PositiveIntegerField(null=True, blank=True)
    session = models.ForeignKey(AgentSession, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                help_text="the session its token opened, once collected")

    class Meta:
        ordering = ["-created", "-pk"]

    def __str__(self):
        return f"{self.label or 'a session'} asks to sign in ({self.status})"


class LeadInstructions(models.Model):
    """The user's standing instructions for the lead conversation (JSW-56, ``core.lead_start``): a text the user edits
    in Settings → Lead, versioned. Each save is a new row (``version`` 1, 2, …); the latest is the current text. A lead's
    start line carries it in ``--append-system-prompt``, and the lead records the version it started with
    (``AgentSession.instructions``). Never deleted: a past lead points at its version."""

    version = models.PositiveIntegerField(unique=True)
    text = models.TextField()
    by = models.CharField(max_length=60, help_text="who saved it: a staff user, or where the first value came from")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-version"]

    def __str__(self):
        return f"lead instructions v{self.version}"


class LeadHandover(models.Model):
    """A lead conversation's handover brief (JSW-56, ``core.lead_start``): what only the whole conversation holds
    (intent, the user's unrecorded words, what was tried and dropped, the next step), written into the app by
    ``/jira-sdlc:handover``. Versioned: a second write is a new row, the latest is the brief, each keeps when.

    ``how``: ``lead`` (the live lead wrote it with its own token) or ``late`` (a ``handover`` run forked the ended lead's
    conversation headless, and the app stored its final message: ``run``, ``by`` who asked)."""

    HOWS = [("lead", "written by the lead"), ("late", "made later, from its conversation")]

    session = models.ForeignKey(AgentSession, on_delete=models.CASCADE, related_name="handovers")
    version = models.PositiveIntegerField()
    text = models.TextField()
    how = models.CharField(max_length=10, choices=HOWS)
    by = models.CharField(max_length=60)
    run = models.ForeignKey("Run", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                            help_text="a late one: the handover run whose final message it is")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["session", "-version"]
        constraints = [models.UniqueConstraint(fields=["session", "version"], name="uniq_lead_handover_version")]

    def __str__(self):
        return f"{self.session.label} handover v{self.version}"


class LeadSeat(models.Model):
    """The lead seat (JSW-41, JSW-55, ``core.agents``): one row, pk 1. ``session`` is the live lead conversation, who
    shares the seat with the user (null, or no row at all: the user plans alone). It is never taken from the user:
    binding a new lead conversation puts it here and ends the previous one (the handover), under this row's lock, so
    one lead is live at a time. ``taken_by`` / ``taken_at``: who it changed for last, and when. ``threads_rev``: the
    number of the user's last change to the open threads (``core.lead_threads``)."""

    session = models.ForeignKey(AgentSession, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    taken_by = models.CharField(max_length=40, blank=True)
    taken_at = models.DateTimeField(null=True, blank=True)
    threads_rev = models.PositiveIntegerField(default=0)


class LeadThread(models.Model):
    """An open thread of the lead's (backlog 992, ``core.lead_threads``): something agreed with or promised to the user
    that isn't finished and that no other record says. It is the seat's, not one conversation's: the next lead has it.

    ``waits_on``: ``user``, ``lead``, or what else it waits for, in words. ``ref``: what it hangs on, if anything (an
    issue's key, ``idea:N``, ``item:N``, ``run:N``, a pull request's or a page's address). Closed (``closed_at``, by
    whom, ``ending``: how it ended) by the lead or the user, never by the app; reopened, those three are empty again.

    ``user_change`` / ``user_rev``: what the user did to it last that the lead hasn't said it has read ("" when there is
    none), and that change's number, which the lead confirms it by."""

    USER_CHANGES = [("added", "added"), ("edited", "edited"), ("closed", "closed"), ("reopened", "reopened")]

    text = models.TextField()
    waits_on = models.CharField(max_length=80)
    ref = models.CharField(max_length=300, blank=True)
    by = models.CharField(max_length=60)
    created = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True, db_index=True)
    closed_by = models.CharField(max_length=60, blank=True)
    ending = models.CharField(max_length=300, blank=True)
    user_change = models.CharField(max_length=10, choices=USER_CHANGES, blank=True)
    user_rev = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["created", "pk"]

    def __str__(self):
        return f"lead thread {self.pk} {'closed' if self.closed_at else 'open'}"


class Station(models.Model):
    """A station this hub reads (JSW-45, ``core.stations``): its entry point and what its last check found.

    The unit is a station: one entry point URL and a token, whatever is behind it (a PC on the LAN now; a cluster or a
    service later). Its rows are its own (the one-writer rule): this row is only the hub's registry entry, and the
    copies of its runs come with N1. **Its token is never here**: it is in a file of its own, ``0600`` in a ``0700``
    ``<config>/jira-sdlc/stations/`` (``core.stations.token_path``); this row keeps only when it expires (the session
    the station's ``agent/me/`` answers with). The hub itself is not a row: ``stations/`` lists it first, read in
    process.
    """

    KINDS = [("pc", "pc"), ("cluster", "cluster"), ("service", "service")]
    HEALTH = [("", "not checked"), ("ok", "ok"), ("down", "down"), ("refused", "refused")]

    name = models.CharField(max_length=20, unique=True, help_text="its label: pc2 (the agents' label rules)")
    kind = models.CharField(max_length=10, choices=KINDS, default="pc")
    url = models.CharField(max_length=200, help_text="its entry point: the API's origin, http://10.0.0.3:8590")
    added_by = models.CharField(max_length=40, blank=True)
    created = models.DateTimeField(auto_now_add=True)
    paired_at = models.DateTimeField(help_text="when its current token was traded for a start code")
    session_label = models.CharField(max_length=40, blank=True, help_text="the station's session: station-1 for admin")
    token_expires_at = models.DateTimeField(null=True, blank=True, help_text="the station session's end")
    renewed_at = models.DateTimeField(null=True, blank=True,
                                      help_text="when this hub last traded its token for a new one; null = not since the pairing")
    renew_error = models.CharField(max_length=300, blank=True, help_text="why the last trade failed; blank = it didn't")
    about = models.JSONField(null=True, blank=True,
                             help_text="what its last check read of station/: its repos' commits, its Dagster, its last "
                                       "update; {} = its version doesn't say, null = not read")
    checked_at = models.DateTimeField(null=True, blank=True, help_text="its last check")
    last_seen_at = models.DateTimeField(null=True, blank=True, help_text="the last call it answered")
    health = models.CharField(max_length=10, choices=HEALTH, blank=True)
    api_version = models.IntegerField(null=True, blank=True)
    events_version = models.IntegerField(null=True, blank=True)
    refusal = models.CharField(max_length=300, blank=True,
                               help_text="why its last check didn't read it (a version mismatch, a 401, no answer)")
    live_runs = models.IntegerField(null=True, blank=True, help_text="its runs queued or running; null = unread")
    # N1 (JSW-46): the pull of its outbox (core.station_sync), and where its own UI is.
    web_url = models.CharField(max_length=200, blank=True,
                               help_text="its web UI as this hub's browser reaches it (a copied run links there); blank = none")
    cursor = models.BigIntegerField(default=0, help_text="the last event id of its outbox copied here")
    pulled_at = models.DateTimeField(null=True, blank=True, help_text="the last pull it answered")
    pull_error = models.CharField(max_length=300, blank=True, help_text="why its last pull got no answer; blank = it answered")
    pull_stopped = models.CharField(max_length=300, blank=True,
                                    help_text="why its pull stopped (its token, a version mismatch); blank = it pulls")
    stale_since = models.DateTimeField(null=True, blank=True, help_text="when its pull was found stale; null = it isn't")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.kind}) {self.url}"


# --- a station's copies (JSW-46, stations N1) ----------------------------------------------------------------------

_COPY_WRITER = contextvars.ContextVar("jsw_station_copy_writer", default=False)


class CopyRefused(RuntimeError):
    """A write to a station's copy from anything but the station sync (the one-writer rule)."""


@contextlib.contextmanager
def copy_writer():
    """The station sync's writes (``core.station_sync``): the only code that writes a copy."""
    token = _COPY_WRITER.set(True)
    try:
        yield
    finally:
        _COPY_WRITER.reset(token)


def _refuse_unless_writer() -> None:
    if not _COPY_WRITER.get():
        raise CopyRefused("a station's copy is read only here: only the station sync writes it (core.station_sync)")


class CopyQuerySet(models.QuerySet):
    """Writes in bulk are the station sync's only. (A station's removal still deletes its copies: a cascade.)"""

    def update(self, **kwargs):
        _refuse_unless_writer()
        return super().update(**kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        _refuse_unless_writer()
        return super().bulk_create(objs, *args, **kwargs)

    def bulk_update(self, objs, *args, **kwargs):
        _refuse_unless_writer()
        return super().bulk_update(objs, *args, **kwargs)

    def delete(self):
        _refuse_unless_writer()
        return super().delete()


class StationCopy(models.Model):
    """A row a station owns, copied here: its writes are the station sync's only (``CopyRefused`` otherwise)."""

    objects = CopyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        _refuse_unless_writer()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        _refuse_unless_writer()
        return super().delete(*args, **kwargs)


class StationEvent(StationCopy):
    """One event of a station's outbox, as the station gave it (``events/``): never edited once copied."""

    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="event_copies")
    origin_id = models.BigIntegerField(help_text="its id in the station's outbox")
    type = models.CharField(max_length=60)
    subject_type = models.CharField(max_length=30, blank=True)
    subject_id = models.BigIntegerField(null=True, blank=True)
    issue_key = models.CharField(max_length=40, blank=True, db_index=True)
    project_slug = models.CharField(max_length=80, blank=True, help_text="the station's project slug")
    payload = models.JSONField(default=dict, blank=True)
    created = models.DateTimeField(null=True, blank=True, help_text="when the station emitted it")
    copied_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["station", "origin_id"]
        constraints = [models.UniqueConstraint(fields=["station", "origin_id"], name="uniq_station_event")]

    def __str__(self):
        return f"{self.station_id}:{self.origin_id} {self.type}"


class StationRun(StationCopy):
    """A station's run, as its ``runs/<id>/`` last answered: replaced from a fresh read on each event that names it.
    Its global id is (station, origin id)."""

    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="run_copies")
    origin_id = models.BigIntegerField(help_text="its id on the station")
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                help_text="this hub's project it belongs to (by slug, else the key's), if any")
    project_slug = models.CharField(max_length=80, blank=True, help_text="the station's project slug")
    kind = models.CharField(max_length=20)
    issue_key = models.CharField(max_length=40, blank=True, db_index=True)
    issue_keys = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=20)
    outcome = models.CharField(max_length=20, blank=True)
    requested_by = models.CharField(max_length=40, blank=True)
    profile = models.CharField(max_length=40, blank=True, help_text="its worker profile's name on the station")
    model = models.CharField(max_length=100, blank=True)
    effort = models.CharField(max_length=10, blank=True)
    team = models.CharField(max_length=40, blank=True, help_text="the team it took its profile from, by name (JSW-61)")
    cost_usd = models.FloatField(null=True, blank=True, help_text="the session's running total")
    own_cost_usd = models.FloatField(null=True, blank=True)
    pr_url = models.CharField(max_length=300, blank=True)
    prs = models.JSONField(default=list, blank=True)
    report = models.TextField(blank=True)
    error = models.TextField(blank=True)
    asks = models.JSONField(default=list, blank=True, help_text="[{id, kind, status, tool_name, questions, created}]")
    waiting = models.IntegerField(default=0, help_text="its cards pending while it runs")
    activity = models.JSONField(default=dict, blank=True)
    limit = models.JSONField(null=True, blank=True)
    summary = models.JSONField(null=True, blank=True, help_text="an ended run's numbers, as its station gave them (JSW-58)")
    created = models.DateTimeField(null=True, blank=True)
    started = models.DateTimeField(null=True, blank=True)
    finished = models.DateTimeField(null=True, blank=True)
    last_line_at = models.DateTimeField(null=True, blank=True)
    copied_at = models.DateTimeField(help_text="when it was last read from the station")

    class Meta:
        ordering = ["station", "-origin_id"]
        constraints = [models.UniqueConstraint(fields=["station", "origin_id"], name="uniq_station_run")]

    def __str__(self):
        return f"{self.station_id}:{self.origin_id} {self.kind} {self.status}"


class WindowWord(models.Model):
    """The user's word that the usage window is open (JSW-65, "Resume now"): newer evidence than every limit stop that
    ended before it (``core.usage_limit.limit_hold``). A limit stop after it is newer evidence again: the hold comes back."""

    at = models.DateTimeField(default=timezone.now, db_index=True)
    by = models.CharField(max_length=40, help_text="who said it: the actor's recorded name")
    run = models.ForeignKey("Run", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                            help_text="the run whose Resume now said it; null for a job's")
    job = models.ForeignKey("Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
                            help_text="the job whose Resume now said it")

    class Meta:
        ordering = ["-at"]

    def __str__(self):
        return f"window open by {self.by} at {self.at:%Y-%m-%d %H:%M}"


# --- Jobs version 2 (core.machine_jobs): a job driven by an XState machine. Its own tables: nothing here is version 1's
# (``Job``, ``JobKind``), and nothing here writes there. ---------------------------------------------------------------


class JobMachine(models.Model):
    """**A machine's files as they were when a job started** (``machines/<name>/``), kept once per content. A job names
    one of these, never the folder, so editing a machine changes no job that is running. ``about`` is what the XState
    script said of it when it was loaded: its id, the schema of its input, its answers' schemas, its outside events."""

    name = models.CharField(max_length=100, help_text="its folder under machines/")
    sha256 = models.CharField(max_length=64, unique=True, help_text="of its name and files")
    files = models.JSONField(help_text="{path: text}")
    about = models.JSONField(help_text="{id, input, answers, cards, blocks, events}: backend/xstate/step.ts, describe")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self):
        return f"{self.name} {self.sha256[:12]}"


class MachineJob(models.Model):
    """A job of version 2 (``core.machine_jobs``). ``state`` is its machine's, as XState saves it, after the last step
    taken (null until the first); the machine alone decides what comes next.

    ``status``: ``running`` (it works, or waits for an agent or a person: its open blocks say which); ``stuck`` (its next
    event can't be taken: ``error`` says why, nothing was saved, and it can be tried again); ``ended``, in the machine's
    final state ``at``."""

    STATUSES = [("running", "running"), ("stuck", "stuck"), ("ended", "ended")]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="machine_jobs")
    machine = models.ForeignKey(JobMachine, on_delete=models.PROTECT, related_name="jobs")
    input = models.JSONField(help_text="what it was started with, checked against the machine's input schema")
    by = models.CharField(max_length=40, help_text="who started it")
    status = models.CharField(max_length=10, choices=STATUSES, default="running")
    state = models.JSONField(null=True, blank=True, help_text="the machine's state after the last step taken")
    at = models.TextField(blank=True, help_text="the machine's states it is in, by name: planReady; its end's once ended")
    steps_taken = models.PositiveIntegerField(default=0, help_text="the number of the last step taken")
    output = models.JSONField(null=True, blank=True, help_text="what the machine gave at its end")
    error = models.TextField(blank=True, help_text="stuck: why its next event can't be taken")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["project", "-pk"]
        indexes = [models.Index(fields=["project", "status"])]

    def __str__(self):
        return f"machine job {self.pk} {self.status} {self.at}"


class JobBlock(models.Model):
    """**A piece of work a job's machine started**, in the step that entered its state (``step``), and ended for it: one
    agent (``agent``), one agent per item (``agents``), or a person's card (``askUser``: ``input`` is ``{title, show,
    answers}``, ``answer`` what they gave, ``by`` who).

    ``name`` is the machine's id for it, which it uses again in other states, so a block is known by its row: ``status``
    ``working``; ``ended`` (its end is saved and waits its turn); ``taken`` (the machine has it); ``left`` (the job left
    its state first: its end is nobody's any more). At most one of a name is going."""

    KINDS = [("agent", "agent"), ("agents", "agents"), ("askUser", "askUser")]
    STATUSES = [("working", "working"), ("ended", "ended"), ("taken", "taken"), ("left", "left")]
    LIVE = ("working", "ended")

    job = models.ForeignKey(MachineJob, on_delete=models.CASCADE, related_name="blocks")
    step = models.ForeignKey("JobStep", on_delete=models.CASCADE, related_name="started")
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=KINDS)
    at = models.TextField(help_text="the machine's state that started it")
    input = models.JSONField()
    status = models.CharField(max_length=10, choices=STATUSES, default="working")
    answer = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True, help_text="why it failed; blank when it didn't")
    by = models.CharField(max_length=40, blank=True, help_text="a card's: who answered it")
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["job", "name"], condition=models.Q(status__in=("working", "ended")),
                                               name="uniq_live_job_block")]

    @property
    def project_id(self):  # core.events: the project its events belong to
        return self.job.project_id

    def __str__(self):
        return f"{self.kind} {self.name} of machine job {self.job_id} {self.status}"


class JobStep(models.Model):
    """**An event of a job, and once it is taken, what it led to.** It is saved before it is taken, so a crash loses none.
    ``block``: the piece of work whose end it is. ``outcome``: ``waiting``; ``taken`` (``state`` and ``at`` after it);
    ``ignored`` (nothing in the machine takes it now) or ``late`` (the job had left what it is about), ``why`` saying so
    and the state as it was."""

    OUTCOMES = [("waiting", "waiting"), ("taken", "taken"), ("ignored", "ignored"), ("late", "late")]

    job = models.ForeignKey(MachineJob, on_delete=models.CASCADE, related_name="steps")
    number = models.PositiveIntegerField(null=True, blank=True, help_text="its place among the steps taken, from 1")
    type = models.TextField(help_text="xstate.init, a block's end (xstate.done.actor.…), or one from outside")
    payload = models.JSONField(default=dict, blank=True)
    block = models.ForeignKey(JobBlock, on_delete=models.CASCADE, null=True, blank=True, related_name="ends")
    by = models.CharField(max_length=40, blank=True)
    outcome = models.CharField(max_length=10, choices=OUTCOMES, default="waiting")
    why = models.TextField(blank=True)
    state = models.JSONField(null=True, blank=True, help_text="taken: the machine's state after it")
    at = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    taken_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["job", "number"], name="uniq_job_step_number"),
                       models.UniqueConstraint(fields=["block"], name="uniq_block_end")]

    def __str__(self):
        return f"step {self.number or '-'} of machine job {self.job_id}: {self.type} {self.outcome}"


class JobTask(models.Model):
    """One agent's task in a block: the only one of an ``agent``, one per item of an ``agents`` (``position``, its place;
    ``task_id``, the item's own id). ``status``: ``working``, ``done``, ``failed``, ``left``."""

    STATUSES = [("working", "working"), ("done", "done"), ("failed", "failed"), ("left", "left")]

    block = models.ForeignKey(JobBlock, on_delete=models.CASCADE, related_name="tasks")
    position = models.PositiveIntegerField()
    task_id = models.TextField(blank=True)
    role = models.CharField(max_length=100)
    model = models.CharField(max_length=100)
    effort = models.CharField(max_length=20)
    tools = models.JSONField(default=list, blank=True)
    task = models.JSONField(null=True, blank=True, help_text="what the machine gave it")
    status = models.CharField(max_length=10, choices=STATUSES, default="working")
    answer = models.JSONField(null=True, blank=True, help_text="done: its answer, in its role's shape")
    error = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["block", "position"]
        constraints = [models.UniqueConstraint(fields=["block", "position"], name="uniq_job_task")]

    @property
    def project_id(self):
        return self.block.job.project_id

    def __str__(self):
        return f"{self.role} {self.task_id or self.position} of block {self.block_id} {self.status}"


class JobAttempt(models.Model):
    """One go at a task: the first, or the second of the same agent, told what was wrong with its answer's shape
    (``told``). This row is the order to start it: it is saved with the state that asked for it. ``answer`` is what came
    back, whatever its shape; ``error`` why it doesn't count. ``stopped_at``: a ``left`` one's agent was told to stop."""

    STATUSES = JobTask.STATUSES

    task = models.ForeignKey(JobTask, on_delete=models.CASCADE, related_name="attempts")
    number = models.PositiveIntegerField(default=1)
    told = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default="working")
    answer = models.JSONField(null=True, blank=True)
    error = models.TextField(blank=True)
    created = models.DateTimeField(auto_now_add=True)
    finished = models.DateTimeField(null=True, blank=True)
    stopped_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["task", "number"]
        constraints = [models.UniqueConstraint(fields=["task", "number"], name="uniq_job_attempt")]

    def __str__(self):
        return f"attempt {self.number} of task {self.task_id} {self.status}"
