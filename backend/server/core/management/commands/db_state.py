"""How this code and its database fit, for ``./stack`` (``stack.d/station.sh``): read only, ``KEY=value`` lines.

    manage.py db_state

| key | what |
| -- | -- |
| ``fits`` | ``yes``; ``behind``: the code has migrations the database lacks; ``ahead``: the database has one of the app's newer than any this code has (newer code migrated it); ``new``: an empty database |
| ``pending`` | the first migration to apply (``core.0070_name``), "" for none: a backup is named by it |
| ``unknown`` | the newer ones the database has, comma-separated |

Ahead is told by number, not by an unknown name alone: a migration renumbered before it was merged leaves its old name
behind in a database that fits.
"""

import re

from django.core.management.base import BaseCommand
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

APP = "core"


def _number(name: str) -> int:
    found = re.match(r"\d+", name)
    return int(found.group()) if found else 0


def db_state(applied, on_disk, pending) -> dict[str, str]:
    """From the applied and the known migrations (``(app, name)``) and the plan's, in order."""
    newest = max((_number(name) for app, name in on_disk if app == APP), default=0)
    ahead = sorted(name for app, name in applied if app == APP and (app, name) not in on_disk and _number(name) > newest)
    fits = "new" if not applied else "ahead" if ahead else "behind" if pending else "yes"
    return {"fits": fits, "pending": ".".join(pending[0]) if pending else "", "unknown": ", ".join(ahead)}


class Command(BaseCommand):
    help = "How this code and its database fit (./stack reads it before a migrate and a start)."

    def handle(self, *args, **options):
        executor = MigrationExecutor(connection)
        loader = executor.loader
        plan = [(m.app_label, m.name) for m, _ in executor.migration_plan(loader.graph.leaf_nodes())]
        for key, value in db_state(set(loader.applied_migrations), set(loader.disk_migrations), plan).items():
            self.stdout.write(f"{key}={value}")
