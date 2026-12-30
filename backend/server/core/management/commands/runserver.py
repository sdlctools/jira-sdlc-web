"""``runserver``, which starts while the database is down too (backlog 1154): the api's, and its LAN listener's.

Django's checks the migrations before it listens. With the database down that check fails, and the server then waits for a
file to change: it stayed dead after the database was back. Here that one failure is said in the log, in one line, and the
server starts: what reads the database answers 503 (``core.database_down``) until it is back, then works, with no restart.
Anything else that fails at the start stops it, as Django shows it, a database that answers and refuses this app too (a
wrong password, no such database: ``database_down.unreachable``).

``core`` stands before ``django.contrib.staticfiles`` in ``INSTALLED_APPS``: the first app that has a command gives it, and
staticfiles has a ``runserver`` of its own, which this one extends.
"""

from django.contrib.staticfiles.management.commands.runserver import Command as Runserver
from django.db import InterfaceError, OperationalError

from core import database_down

SAID = ("the app's database is down: the server starts without it, answers 503 to what reads it, and works again by "
        "itself once it is back (whether every migration is applied wasn't checked)")


class Command(Runserver):
    def check_migrations(self):
        try:
            return super().check_migrations()
        except (OperationalError, InterfaceError):
            if database_down.unreachable():
                self.stderr.write(self.style.WARNING(SAID))
                return None
        # It answers now: back since, or it refuses this app, which the check says again.
        return super().check_migrations()
