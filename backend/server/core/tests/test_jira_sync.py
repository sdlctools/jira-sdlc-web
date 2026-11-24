import json

import pytest

from core.jira_sync import JiraError, sync_project_jira
from core.models import Event, JiraIssue, Project

ISSUES = {
    "DEM-1": {"summary": "First", "status": "Done", "created": "2026-11-01T10:00:00.000+0200"},
    "DEM-2": {"summary": "Second", "status": "In Review", "created": "2026-11-02T10:00:00.000+0200"},
}


def _fake_jira(tmp_path, issues, log):
    """A jira.sh stand-in: answers search and changelog from `issues`, logs each call's args and cwd."""
    data = tmp_path / "issues.json"
    data.write_text(json.dumps(issues))
    script = tmp_path / "jira.sh"
    script.write_text(f"""#!/usr/bin/env bash
echo "$PWD $*" >> {log}
python3 - "$@" <<'PY'
import json, sys, urllib.parse
issues = json.load(open({str(data)!r}))
path = sys.argv[-1]
if path.startswith("/search/jql"):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(path).query)
    keys = sorted(issues)
    start = int(q.get("nextPageToken", ["0"])[0])
    page = keys[start:start + 1]
    out = {{"issues": [{{"key": k, "fields": {{"summary": issues[k]["summary"], "status": {{"name": issues[k]["status"]}},
            "issuetype": {{"name": "Task"}}, "created": issues[k]["created"], "updated": issues[k]["created"],
            "priority": {{"name": "Medium"}}, "assignee": None, "parent": None}}}} for k in page]}}
    if start + 1 < len(keys):
        out["nextPageToken"] = str(start + 1)
    print(json.dumps(out))
elif path.startswith("/issue/"):
    key = urllib.parse.unquote(path.split("/")[2].split("?")[0])
    print(json.dumps({{"changelog": {{"histories": [{{"created": "2026-11-03T00:00:00.000+0200",
        "items": [{{"field": "status", "fromString": "To Do", "toString": issues[key]["status"]}},
                  {{"field": "assignee", "fromString": "a", "toString": "b"}}]}}]}}}}))
else:
    sys.exit(3)
PY
""")
    return script


@pytest.fixture
def project(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    return Project.objects.create(slug="demo", name="Demo", repo_path=str(repo), jira_key="DEM")


@pytest.mark.django_db
def test_sync_pages_through_jira_from_the_checkout(tmp_path, settings, project):
    log = tmp_path / "calls.log"
    settings.JSW_JIRA_SH = _fake_jira(tmp_path, ISSUES, log)
    result = sync_project_jira(project)
    assert result == {"mode": "incremental", "since": None, "issues": 2, "removed": 0}
    calls = log.read_text().splitlines()
    assert all(c.startswith(f"{project.repo_path} --role executor raw GET /") for c in calls)
    assert sum("/search/jql" in c for c in calls) == 2  # two pages
    issue = JiraIssue.objects.get(key="DEM-2")
    assert (issue.status, issue.type, issue.priority) == ("In Review", "Task", "Medium")
    assert [(c.from_status, c.to_status) for c in issue.status_changes.all()] == [("To Do", "In Review")]
    project.refresh_from_db()
    assert project.jira_synced_at is not None and project.jira_full_synced_at is None
    assert Event.objects.filter(type="project.jira_synced").count() == 1


@pytest.mark.django_db
def test_incremental_asks_for_recent_updates_and_full_removes_what_jira_dropped(tmp_path, settings, project):
    log = tmp_path / "calls.log"
    settings.JSW_JIRA_SH = _fake_jira(tmp_path, ISSUES, log)
    sync_project_jira(project)
    log.write_text("")
    sync_project_jira(project)
    assert "updated%20%3E%3D%20%22" in log.read_text()  # updated >= "<date>"
    settings.JSW_JIRA_SH = _fake_jira(tmp_path, {"DEM-1": ISSUES["DEM-1"]}, log)
    result = sync_project_jira(project, full=True)
    assert result["removed"] == 1 and list(JiraIssue.objects.values_list("key", flat=True)) == ["DEM-1"]


@pytest.mark.django_db
def test_a_failing_script_changes_nothing(tmp_path, settings, project):
    script = tmp_path / "jira.sh"
    script.write_text("#!/usr/bin/env bash\necho 'jira.sh: HTTP 401' >&2\nexit 1\n")
    settings.JSW_JIRA_SH = script
    with pytest.raises(JiraError, match="HTTP 401"):
        sync_project_jira(project)
    project.refresh_from_db()
    assert project.jira_synced_at is None and not Event.objects.exists()
