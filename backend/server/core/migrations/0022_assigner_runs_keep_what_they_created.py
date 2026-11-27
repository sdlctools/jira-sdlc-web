"""JSW-25: an assigner run's ``issue_keys`` held every key its report named, so a run that filed one issue and named
another (run 53 filed JSW-24 and named JSW-23) was listed as creating both. New runs keep only what they created
(``core.setup_runs.made_by``); this applies the same rule to the rows already there: a key whose synced issue Jira
created outside the run (two minutes' slack) is dropped, one the sync hasn't seen is kept.

The rule is copied here rather than imported, so the migration doesn't change when the code does. Not reversed: the
dropped keys were never the run's.
"""

from datetime import datetime, timedelta

from django.db import migrations

SLACK = timedelta(minutes=2)


def _at(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def keep_what_they_created(apps, schema_editor):
    Run = apps.get_model("core", "Run")
    JiraIssue = apps.get_model("core", "JiraIssue")
    for run in Run.objects.filter(kind="assigner").exclude(started=None).iterator():
        keys = [k for k in run.issue_keys or [] if isinstance(k, str)]
        if not keys:
            continue
        start, end = run.started - SLACK, (run.finished or run.started) + SLACK
        created = dict(JiraIssue.objects.filter(project_id=run.project_id, key__in=keys).values_list("key", "created"))
        kept = [k for k in keys if k not in created or _at(created[k]) is None or start <= _at(created[k]) <= end]
        if kept != run.issue_keys:
            Run.objects.filter(pk=run.pk).update(issue_keys=kept)


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0021_landing"),
    ]

    operations = [
        migrations.RunPython(keep_what_they_created, migrations.RunPython.noop),
    ]
