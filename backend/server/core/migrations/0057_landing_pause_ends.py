"""JSW-92 cutover (scope 4): a landing never pauses any more (repos.sh merge refuses a conflict and says why), so a
landing left ``paused`` on a merge conflict waits for nothing: it ends ``cancelled``, saying so. Merge is asked again
once the conflict is resolved, and repos.sh merge reads the resolved branch in full."""

from django.db import migrations
from django.utils import timezone

SAID = ("cancelled by the JSW-92 cutover: a landing no longer pauses on a merge conflict; once it is resolved, "
        "Merge again (repos.sh merge reads the branch in full)")


def forwards(apps, schema_editor):
    Landing = apps.get_model("core", "Landing")
    for row in Landing.objects.filter(status="paused"):
        row.status, row.finished = "cancelled", timezone.now()
        row.error = f"{row.error}\n{SAID}".strip()[:2000]
        row.save(update_fields=["status", "finished", "error"])


class Migration(migrations.Migration):
    dependencies = [("core", "0056_landing_secret")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
