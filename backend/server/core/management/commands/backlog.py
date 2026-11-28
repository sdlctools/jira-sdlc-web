"""``manage.py backlog``: the backlog (JSW-35, ``core.backlog``) for a coding-assistant session, until A0a's ``jsw``.

One JSON document on stdout per call (its shape is in ``AGENTS.md`` → *The backlog from a session*, fixed by
``test_backlog.py``); a refusal is its reason on stderr and exit 1 (a bad argument: argparse's usage and exit 2).
Planning a request isn't here: it stays a human's click until the lead seat exists.

    backlog add --project <slug> --title T --by B [--what W | --what-file F] [--why W | --why-file F]
                [--urgency now|soon|later] [--impact high|medium|low] [--source …] [--ref R]… [--run <id>]
    backlog list --project <slug> [--status S] [--urgency U] [--impact I] [--source S] [--q TEXT]
    backlog show <id>
    backlog edit <id> --by B [--title …] [--what … | --what-file …] [--why … | --why-file …] [--urgency …]
                [--impact …] [--source …] [--ref R… | --no-refs] [--run <id>]
    backlog triage <id> --by B
    backlog merge <id> --into <id> --by B
    backlog reject <id> --reason R --by B
    backlog reopen <id> --by B
    backlog request make <id>… --title T --by B
    backlog request show <id>
"""

import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder

from core import backlog
from core.models import BacklogItem, BacklogRequest, Project


def _project(slug: str) -> Project:
    project = Project.objects.filter(slug=slug).first()
    if project is None:
        raise backlog.BacklogRefused(f"no project {slug}", 400)
    return project


def _item(pk: int) -> BacklogItem:
    item = BacklogItem.objects.select_related("project", "user").filter(pk=pk).first()
    if item is None:
        raise backlog.BacklogRefused(f"no item {pk}", 404)
    return item


def _text(options: dict, field: str) -> str | None:
    """``--<field>`` or ``--<field>-file`` (``-`` reads stdin); None when neither was given."""
    path = options.get(f"{field}_file")
    if path is not None:
        if options.get(field) is not None:
            raise backlog.BacklogRefused(f"--{field} or --{field}-file, not both", 400)
        try:
            return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise backlog.BacklogRefused(f"can't read --{field}-file: {exc}", 400) from None
    return options.get(field)


def _fields(options: dict) -> dict:
    data = {}
    for field in ("title", "urgency", "impact", "source", "run"):
        if options.get(field) is not None:
            data[field] = options[field]
    for field in ("what", "why"):
        if (value := _text(options, field)) is not None:
            data[field] = value
    if options.get("no_refs"):
        data["refs"] = []
    elif options.get("ref"):
        data["refs"] = options["ref"]
    return data


class Command(BaseCommand):
    help = "The backlog for a session: add, list, show, edit, triage, merge, reject, reopen items; make requests."

    def add_arguments(self, parser):
        sub = parser.add_subparsers(dest="verb", required=True)

        def by(p):
            p.add_argument("--by", required=True, help="who does it: your name, or the session's label")

        def fields(p, *, adding: bool):
            p.add_argument("--title", required=adding)
            for field in ("what", "why"):
                p.add_argument(f"--{field}", help="Markdown")
                p.add_argument(f"--{field}-file", help=f"the {field} from a file (- for stdin)")
            p.add_argument("--urgency", choices=backlog.CHOICES["urgency"])
            p.add_argument("--impact", choices=backlog.CHOICES["impact"])
            p.add_argument("--source", choices=backlog.CHOICES["source"])
            p.add_argument("--ref", action="append", help="an issue key, a PR URL, a backlog doc path (repeat it)")
            p.add_argument("--run", type=int, help="the run it came from")

        add = sub.add_parser("add", help="add an item")
        add.add_argument("--project", required=True)
        fields(add, adding=True)
        by(add)

        listing = sub.add_parser("list", help="the project's items, newest first, and the counts per status")
        listing.add_argument("--project", required=True)
        for field in ("status", "urgency", "impact", "source"):
            listing.add_argument(f"--{field}", help="one value, or several comma-separated")
        listing.add_argument("--q", help="text in the title, what, why or by")

        show = sub.add_parser("show", help="an item in full: its history, what merged into it, its requests")
        show.add_argument("id", type=int)

        edit = sub.add_parser("edit", help="change a new or triaged item's fields")
        edit.add_argument("id", type=int)
        fields(edit, adding=False)
        edit.add_argument("--no-refs", action="store_true", help="clear its refs")
        by(edit)

        for verb, what in (("triage", "new → triaged"), ("reopen", "merged or rejected → new")):
            p = sub.add_parser(verb, help=what)
            p.add_argument("id", type=int)
            by(p)
        merge = sub.add_parser("merge", help="a duplicate: merged into another item")
        merge.add_argument("id", type=int)
        merge.add_argument("--into", type=int, required=True)
        by(merge)
        reject = sub.add_parser("reject", help="rejected, with a reason")
        reject.add_argument("id", type=int)
        reject.add_argument("--reason", required=True)
        by(reject)

        request = sub.add_parser("request", help="requests: make one from triaged items, show one")
        rsub = request.add_subparsers(dest="request_verb", required=True)
        make = rsub.add_parser("make", help="a draft request of triaged items, in the order given")
        make.add_argument("ids", type=int, nargs="+")
        make.add_argument("--title", required=True)
        by(make)
        rshow = rsub.add_parser("show", help="a request in full: its items, its run, its history")
        rshow.add_argument("id", type=int)

    def handle(self, *args, **options):
        try:
            out = self._run(options)
        except backlog.BacklogRefused as exc:
            self.stderr.write(str(exc))
            sys.exit(1)
        except CommandError:
            raise
        self.stdout.write(json.dumps(out, cls=DjangoJSONEncoder, ensure_ascii=False))

    def _run(self, options: dict) -> dict:
        verb = options["verb"]
        if verb == "add":
            item = backlog.add(_project(options["project"]), {**_fields(options), "source": options.get("source") or "session"},
                               by=options["by"])
            return backlog.item_payload(item, detail=True)
        if verb == "list":
            filters = {k: options[k] for k in ("status", "urgency", "impact", "source", "q") if options.get(k)}
            return backlog.list_items(_project(options["project"]), filters)
        if verb == "show":
            return backlog.item_payload(_item(options["id"]), detail=True)
        if verb == "edit":
            item = backlog.edit(_item(options["id"]), _fields(options), by=options["by"], staff=True)
            return backlog.item_payload(item, detail=True)
        if verb == "triage":
            return backlog.item_payload(backlog.triage(_item(options["id"]), by=options["by"]), detail=True)
        if verb == "merge":
            return backlog.item_payload(backlog.merge(_item(options["id"]), options["into"], by=options["by"]),
                                        detail=True)
        if verb == "reject":
            item = backlog.reject(_item(options["id"]), reason=options["reason"], by=options["by"])
            return backlog.item_payload(item, detail=True)
        if verb == "reopen":
            return backlog.item_payload(backlog.reopen(_item(options["id"]), by=options["by"]), detail=True)
        # request
        if options["request_verb"] == "make":
            ids = options["ids"]
            first = BacklogItem.objects.select_related("project").filter(pk=ids[0]).first()
            if first is None:
                raise backlog.BacklogRefused(f"no item {ids[0]}", 404)
            req = backlog.make_request(first.project, ids, title=options["title"], by=options["by"])
            return backlog.request_payload(req, detail=True)
        req = BacklogRequest.objects.select_related("project").filter(pk=options["id"]).first()
        if req is None:
            raise backlog.BacklogRefused(f"no request {options['id']}", 404)
        return backlog.read_request(req)
