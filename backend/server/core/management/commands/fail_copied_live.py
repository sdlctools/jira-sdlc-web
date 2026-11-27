"""Fail the live work an instance's copied database holds (JSW-27): ``core.liveness.fail_copied_live``.

    manage.py fail_copied_live --instance-copy

Run by ``./stack start --instance N`` after the migrate step, once, at the start that copied the main database. It
writes to the database this process's settings name: the instance's own, through its env file, never the main
checkout's. ``--instance-copy`` is required so it is never run by accident against a database that isn't a copy.
"""

from django.core.management.base import BaseCommand, CommandError

from core.liveness import fail_copied_live


class Command(BaseCommand):
    help = "Fail the queued and running work an instance's copy of the main database holds (./stack runs it)."

    def add_arguments(self, parser):
        parser.add_argument("--instance-copy", action="store_true",
                            help="this database is an instance's fresh copy of the main one")

    def handle(self, *args, **options):
        if not options["instance_copy"]:
            raise CommandError("only for an instance's copied database: ./stack runs it with --instance-copy")
        done = fail_copied_live()
        listed = ", ".join(f"{n} {name}" for name, n in done.items() if n) or "none"
        self.stdout.write(f"{sum(done.values())} live row(s) copied from the main database marked failed ({listed})")
