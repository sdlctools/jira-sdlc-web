"""Worker profiles (JSW-20): the profiles, a project's default per role, and the profile each run ran with.
Seeds the four profiles of the design (opus-high, sonnet-high, fable-medium, fable-high); a run from before keeps none."""

import django.db.models.deletion
from django.db import migrations, models


SEEDS = [
    ("opus-high", "claude-opus-5-5", "high", ""),
    ("sonnet-high", "claude-sonnet-5-5", "high", ""),
    ("fable-medium", "claude-fable-5-2", "medium", ""),
    ("fable-high", "claude-fable-5-2", "high", ""),
]


def seed(apps, schema_editor):
    WorkerProfile = apps.get_model("core", "WorkerProfile")
    for name, model, effort, note in SEEDS:
        WorkerProfile.objects.get_or_create(name=name, defaults={"model": model, "effort": effort, "note": note})


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0019_liveness_heartbeats'),
    ]

    operations = [
        migrations.CreateModel(
            name='WorkerProfile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=40, unique=True)),
                ('model', models.CharField(max_length=100)),
                ('effort', models.CharField(blank=True, choices=[('', "the CLI's default"), ('low', 'low'), ('medium', 'medium'), ('high', 'high'), ('xhigh', 'xhigh'), ('max', 'max')], max_length=10)),
                ('note', models.CharField(blank=True, max_length=500)),
                ('retired', models.BooleanField(default=False)),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.AddField(
            model_name='run',
            name='effort',
            field=models.CharField(blank=True, help_text='--effort, as its profile said at queue time', max_length=10),
        ),
        migrations.AddField(
            model_name='run',
            name='model',
            field=models.CharField(blank=True, help_text='--model, as its profile said at queue time', max_length=100),
        ),
        migrations.AddField(
            model_name='run',
            name='profile',
            field=models.ForeignKey(blank=True, help_text="the worker profile it runs with (JSW-20); null = the CLI's default model", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='runs', to='core.workerprofile'),
        ),
        migrations.CreateModel(
            name='ProjectProfile',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('role', models.CharField(choices=[('assigner', 'assigner'), ('executor', 'executor'), ('reviewer', 'reviewer'), ('landing', 'landing'), ('manager', 'manager')], max_length=20)),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='role_profiles', to='core.project')),
                ('profile', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workerprofile')),
            ],
            options={
                'ordering': ['project', 'role'],
                'constraints': [models.UniqueConstraint(fields=('project', 'role'), name='uniq_project_role_profile')],
            },
        ),
        migrations.RunPython(seed, migrations.RunPython.noop),  # backwards, the tables go,
    ]
