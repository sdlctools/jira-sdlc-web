# SetupRun becomes Run (onboarding slice 6a, JSW-10): the same table renamed, the executor kind,
# and where an executor run works. Written by hand: a rename, not a new model.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0013_project_resources")]

    operations = [
        migrations.RenameModel(old_name="SetupRun", new_name="Run"),
        migrations.RenameIndex(
            model_name="run", new_name="core_run_status_b9a383_idx", old_name="core_setupr_status_de12b7_idx"),
        migrations.AlterField(
            model_name="run",
            name="project",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="runs", to="core.project"),
        ),
        migrations.AlterField(
            model_name="run",
            name="kind",
            field=models.CharField(
                choices=[("survey", "jst-survey"), ("stack", "jst-stack"), ("executor", "jira-task-executor")],
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="run",
            name="issue_key",
            field=models.CharField(blank=True, help_text="the issue an executor run is for", max_length=40),
        ),
        migrations.AddField(
            model_name="run",
            name="checkout_path",
            field=models.CharField(
                blank=True, help_text="where it runs: an issue's worktree; blank = the main checkout", max_length=500),
        ),
        migrations.AddField(
            model_name="run",
            name="instance",
            field=models.ForeignKey(
                blank=True, help_text="the instance of the worktree an executor run is for (slice 6a)", null=True,
                on_delete=django.db.models.deletion.SET_NULL, related_name="runs", to="core.instance"),
        ),
    ]
