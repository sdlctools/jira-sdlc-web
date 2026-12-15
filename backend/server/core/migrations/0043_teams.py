"""Teams (JSW-61): a station's teams replace a project's role defaults and the station's QA profile.

Each project that had a default for any role a run reads (assigner, executor, reviewer, QA) becomes one team named after
the project: its roles are the project's choices, else for QA the station's QA profile, if set; a role it didn't set
stays unset (the built-in default for that role). Every existing request of the project takes that team. No team is
marked the station's default (Settings → Teams invites the user to pick one). ``landing`` and ``manager``, which no
run ever read, are dropped; so is a retired default, which runs already passed over. Then ``ProjectProfile`` and
``QaSetting.profile`` go. The reverse brings back the schema, not the choices.
"""

import re

import django.db.models.deletion
from django.db import migrations, models

ROLES = ("assigner", "executor", "reviewer", "qa")
BUILTIN_NAME = "built-in"


def _team_name(slug: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9._-]+", "-", slug.lower()).strip("-._")[:40] or "project"
    if not base[0].isalnum():
        base = f"p{base}"[:40]
    name, n = base, 2
    while name in taken or name == BUILTIN_NAME:
        suffix = f"-{n}"
        name, n = base[:40 - len(suffix)] + suffix, n + 1
    taken.add(name)
    return name


def project_defaults_to_teams(apps, schema_editor):
    Project = apps.get_model("core", "Project")
    ProjectProfile = apps.get_model("core", "ProjectProfile")
    QaSetting = apps.get_model("core", "QaSetting")
    Team = apps.get_model("core", "Team")
    BacklogRequest = apps.get_model("core", "BacklogRequest")

    station = QaSetting.objects.filter(pk=1).select_related("profile").first()
    station_qa = station.profile if station is not None and station.profile_id and not station.profile.retired else None
    taken = set(Team.objects.values_list("name", flat=True))
    for project in Project.objects.order_by("slug"):
        chosen = {pp.role: pp.profile for pp in ProjectProfile.objects.filter(project=project, role__in=ROLES)
                  .select_related("profile") if not pp.profile.retired}
        if not chosen:
            continue
        roles = {role: chosen.get(role) for role in ROLES}
        if roles["qa"] is None:
            roles["qa"] = station_qa
        team = Team.objects.create(name=_team_name(project.slug, taken), **roles)
        BacklogRequest.objects.filter(project=project).update(team=team)


class Migration(migrations.Migration):

    dependencies = [
        ('core', '0042_lead_brief_on_the_line'),
    ]

    operations = [
        migrations.CreateModel(
            name='Team',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=40, unique=True)),
                ('assigner', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workerprofile')),
                ('executor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workerprofile')),
                ('reviewer', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workerprofile')),
                ('qa', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='core.workerprofile')),
                ('is_default', models.BooleanField(default=False, help_text="the station's default team (at most one)")),
                ('created', models.DateTimeField(auto_now_add=True)),
                ('updated', models.DateTimeField(auto_now=True)),
            ],
            options={
                'ordering': ['name'],
            },
        ),
        migrations.AddConstraint(
            model_name='team',
            constraint=models.UniqueConstraint(condition=models.Q(('is_default', True)), fields=('is_default',), name='one_default_team'),
        ),
        migrations.AddField(
            model_name='backlogrequest',
            name='team',
            field=models.ForeignKey(blank=True, help_text="the team its runs take their profiles from (JSW-61), chosen at Plan it; null = the station's default", null=True, on_delete=django.db.models.deletion.PROTECT, related_name='requests', to='core.team'),
        ),
        migrations.AddField(
            model_name='run',
            name='team',
            field=models.CharField(blank=True, help_text='the team it took its profile from, by its name then (JSW-61); built-in: the built-in default; empty: a profile picked for it, or a kind with no role', max_length=40),
        ),
        migrations.AddField(
            model_name='stationrun',
            name='team',
            field=models.CharField(blank=True, help_text='the team it took its profile from, by name (JSW-61)', max_length=40),
        ),
        migrations.RunPython(project_defaults_to_teams, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='qasetting',
            name='profile',
        ),
        migrations.RemoveConstraint(
            model_name='projectprofile',
            name='uniq_project_role_profile',
        ),
        migrations.DeleteModel(
            name='ProjectProfile',
        ),
    ]
