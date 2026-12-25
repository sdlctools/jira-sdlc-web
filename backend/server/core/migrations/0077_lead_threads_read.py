"""The lead says which of the user's changes it has read, one by one: what was read up to ``threads_seen`` is so already."""

from django.db import migrations


def read_already(apps, schema_editor):
    seat = apps.get_model("core", "LeadSeat").objects.first()
    if seat is not None:
        apps.get_model("core", "LeadThread").objects.filter(user_rev__lte=seat.threads_seen).update(user_change="")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0076_lead_threads"),
    ]

    operations = [
        migrations.RunPython(read_already, migrations.RunPython.noop),
        migrations.RemoveField(model_name="leadseat", name="threads_seen"),
    ]
