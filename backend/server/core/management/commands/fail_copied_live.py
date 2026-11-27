"""Fail the live work an instance's copied database holds (JSW-27): ``core.liveness.fail_copied_live``.

    manage.py fail_copied_live

Run by ``./stack start --instance N`` after the migrate step, at the start that copied the main database. It writes to
the database this process's settings name, and only when that database holds the marker table ``copy_main_db`` creates
next to the restored copy (``liveness.COPIED_MARKER``), which it drops with the updates. Anywhere else (the main
database, an instance's database after its first start) it refuses and changes nothing.
"""

from django.core.management.base import BaseCommand, CommandError

from core.liveness import NotACopy, fail_copied_live


class Command(BaseCommand):
    help = "Fail the queued and running work an instance's fresh copy of the main database holds (./stack runs it)."

    def handle(self, *args, **options):
        try:
            done = fail_copied_live()
        except NotACopy as e:
            raise CommandError(str(e)) from e
        listed = ", ".join(f"{n} {name}" for name, n in done.items() if n) or "none"
        self.stdout.write(f"{sum(done.values())} live row(s) copied from the main database marked failed ({listed})")
