"""The admin is read-only for the read model: Jira and git are the system of record."""

from django.contrib import admin

from .models import (
    Branch,
    Commit,
    Conversation,
    Event,
    ImportRun,
    JiraIssue,
    MuseSessionFile,
    Project,
    SessionCost,
    SetupAction,
    StationEvent,
    StationRun,
    StatusCheck,
    Worktree,
)


class ReadOnly(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ["slug", "name", "jira_key", "repo_path", "default_base_branch", "synced_at"]
    search_fields = ["slug", "name", "jira_key"]


@admin.register(JiraIssue)
class JiraIssueAdmin(ReadOnly):
    list_display = ["key", "project", "type", "status", "summary", "created"]
    list_filter = ["project", "status", "type"]
    search_fields = ["key", "summary"]


@admin.register(Commit)
class CommitAdmin(ReadOnly):
    list_display = ["sha", "project", "date", "author", "subject"]
    list_filter = ["project"]
    search_fields = ["sha", "subject"]


@admin.register(Conversation)
class ConversationAdmin(ReadOnly):
    list_display = ["session_id", "project", "provider", "skill", "issue_key", "first_ts", "skill_turns"]
    list_filter = ["project", "provider", "skill", "provenance"]
    search_fields = ["session_id", "issue_key"]


# A station's copies (JSW-46): read only, as the read model; only the station sync writes them.
@admin.register(StationRun)
class StationRunAdmin(ReadOnly):
    list_display = ["station", "origin_id", "kind", "issue_key", "status", "outcome", "copied_at"]
    list_filter = ["station", "kind", "status"]
    search_fields = ["issue_key"]


@admin.register(StationEvent)
class StationEventAdmin(ReadOnly):
    list_display = ["station", "origin_id", "type", "issue_key", "created"]
    list_filter = ["station"]
    search_fields = ["type", "issue_key"]


for model in (Branch, Worktree, SessionCost, ImportRun, Event, MuseSessionFile, StatusCheck, SetupAction):
    admin.site.register(model, ReadOnly)
