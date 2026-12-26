"""``manage.py backlog``: the backlog (JSW-35, ``core.backlog``) for a coding-assistant session, until A0a's ``jsw``.

One JSON document on stdout per call (its shape is in ``AGENTS.md`` → *The backlog from a session*, fixed by
``test_backlog.py``); a refusal is its reason on stderr and exit 1 (a bad argument: argparse's usage and exit 2).
Planning a request isn't here: it is the Backlog tab's Plan it, or the lead conversation's ``jsw backlog request plan``.

    backlog add --project <slug> --title T --by B [--what W | --what-file F] [--why W | --why-file F]
                [--urgency now|soon|later] [--impact high|medium|low] [--source …] [--ref R]… [--tag T]… [--run <id>]
    backlog list --project <slug> [--status S] [--urgency U] [--impact I] [--source S] [--tag T]… [--q TEXT]
    backlog show <id>
    backlog edit <id> --by B [--title …] [--what … | --what-file …] [--why … | --why-file …] [--urgency …]
                [--impact …] [--source …] [--no-refs] [--ref R]… [--tag T]… [--no-tag T]… [--run <id>]
                (--ref adds to the item's refs; --no-refs clears them first: --no-refs --ref X leaves exactly X;
                --tag puts a tag of the project's on it, --no-tag takes one off)
    backlog triage <id> --by B
    backlog merge <id> --into <id> --by B
    backlog reject <id> --reason R --by B
    backlog reopen <id> --by B
    backlog request make <id>… --title T --by B
    backlog request show <id>
    backlog tags list --project <slug>
    backlog tags add --project <slug> <name>… --by B
    backlog tags suggest --project <slug> --out F [--words TAG=WORD,WORD…]…
    backlog tags apply --project <slug> --file F --by B

The tags (backlog 1020, ``core.backlog_tags``) print ``{tags: [{name, open, total}]}``. ``suggest`` writes a file to look
through, a line per open item with no tag, and prints ``{file, suggested, without}``; it tags nothing. ``apply`` puts the
file's tags on its items, all or none: ``{tagged, unchanged}``. A tag is renamed, merged and removed on the Backlog tab or
with ``jsw backlog tags``.

The ideas (JSW-52, ``core.ideas``), in the API's shapes (an idea in full, ``{ideas, counts}``, a question):

    backlog idea add --project P --title T --by B [--words W | --words-file F] [--body-file F] [--source S] [--ref R]…
                [--conversation C] [--moment M]
    backlog idea list --project P [--status S] [--q TEXT]
    backlog idea show <id>
    backlog idea edit <id> --by B [--title …] [--words … | --words-file …] [--body-file …] [--ref R… | --no-refs]
                [--depends-on ID…] [--alternative-to ID…] [--part-of ID…]
    backlog idea status <id> <status> --by B [--reason R]
    backlog idea promote <id> --by B --item-file F
    backlog idea question add <id> --text T [--suggestion S | --suggestion-file F] --by B
    backlog idea question answer <id> <n> --by B (--answer A | --answer-file F) [--relayed]
    backlog idea question withdraw <id> <n> --by B [--reason R]

A file is ``-`` for stdin; ``--item-file`` is a JSON list of items (``{title, what?, why?, urgency?, impact?}``). A
link option given with no ids clears that kind.
"""

import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction

from core import backlog, backlog_tags, ideas
from core.models import BacklogItem, BacklogRequest, Idea, Project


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


def _read(path: str, option: str) -> str:
    try:
        return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise backlog.BacklogRefused(f"can't read {option}: {exc}", 400) from None


def _text(options: dict, field: str) -> str | None:
    """``--<field>`` or ``--<field>-file`` (``-`` reads stdin); None when neither was given."""
    path = options.get(f"{field}_file")
    if path is not None:
        if options.get(field) is not None:
            raise backlog.BacklogRefused(f"--{field} or --{field}-file, not both", 400)
        return _read(path, f"--{field.replace('_', '-')}-file")
    return options.get(field)


def _idea(pk: int) -> Idea:
    idea = Idea.objects.select_related("project").filter(pk=pk).first()
    if idea is None:
        raise ideas.IdeaRefused(f"no idea {pk}", 404)
    return idea


def _idea_fields(options: dict) -> dict:
    data = {}
    for field in ("title", "source", "conversation", "moment"):
        if options.get(field) is not None:
            data[field] = options[field]
    if (words := _text(options, "words")) is not None:
        data["words"] = words
    if options.get("body_file") is not None:
        data["body"] = _read(options["body_file"], "--body-file")
    if options.get("no_refs"):
        data["refs"] = []
    elif options.get("ref"):
        data["refs"] = options["ref"]
    links = {kind: options[kind] for kind in ideas.LINKS if options.get(kind) is not None}
    if links:
        data["links"] = links
    return data


def _items(path: str):
    try:
        return json.loads(_read(path, "--item-file"))
    except json.JSONDecodeError as exc:
        raise ideas.IdeaRefused(f"--item-file isn't JSON: {exc}", 400) from None


def _fields(options: dict, *, editing: bool = False) -> dict:
    """The item's fields from the options. Editing (JSW-127), ``--ref`` adds to the item's refs and ``--no-refs`` clears
    them first, so ``--no-refs --ref X`` leaves exactly ``[X]``."""
    data = {}
    for field in ("title", "urgency", "impact", "source", "run"):
        if options.get(field) is not None:
            data[field] = options[field]
    for field in ("what", "why"):
        if (value := _text(options, field)) is not None:
            data[field] = value
    if options.get("no_refs"):
        data["refs"] = []
    if options.get("ref"):
        data["add_refs" if editing else "refs"] = options["ref"]
    if options.get("tag"):
        data["add_tags" if editing else "tags"] = options["tag"]
    if options.get("no_tag"):
        data["remove_tags"] = options["no_tag"]
    return data


class Command(BaseCommand):
    help = ("The backlog for a session: add, list, show, edit, triage, merge, reject, reopen items; make requests; "
            "the project's tags; ideas and their questions.")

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
            p.add_argument("--ref", action="append",
                           help="an issue key, a PR URL, a backlog doc path (repeat it)" if adding else
                           "a ref added to the item's (repeat it); after --no-refs, which clears them first")
            p.add_argument("--tag", action="append", help="a tag of the project's list (repeat it)")
            p.add_argument("--run", type=int, help="the run it came from")

        add = sub.add_parser("add", help="add an item")
        add.add_argument("--project", required=True)
        fields(add, adding=True)
        by(add)

        listing = sub.add_parser("list", help="the project's items, newest first, and the counts per status")
        listing.add_argument("--project", required=True)
        for field in ("status", "urgency", "impact", "source"):
            listing.add_argument(f"--{field}", help="one value, or several comma-separated")
        listing.add_argument("--tag", action="append", help="a tag of the project's (repeat it: the items with them all)")
        listing.add_argument("--q", help="text in the title, what, why or by")

        show = sub.add_parser("show", help="an item in full: its history, what merged into it, its requests")
        show.add_argument("id", type=int)

        edit = sub.add_parser("edit", help="change a new or triaged item's fields")
        edit.add_argument("id", type=int)
        fields(edit, adding=False)
        edit.add_argument("--no-refs", action="store_true",
                          help="clear its refs, before any --ref (--no-refs --ref X leaves exactly X)")
        edit.add_argument("--no-tag", action="append", help="a tag taken off it (repeat it)")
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

        tags = sub.add_parser("tags", help="the project's tags: list, add; suggest some for the untagged items, apply them")
        tsub = tags.add_subparsers(dest="tags_verb", required=True)
        for verb, what in (("list", "the tags, how many open items each has"), ("add", "make new tags"),
                           ("suggest", "write a file of suggested tags to look through; tags nothing"),
                           ("apply", "put a looked-through file's tags on its items")):
            p = tsub.add_parser(verb, help=what)
            p.add_argument("--project", required=True)
            if verb == "add":
                p.add_argument("names", nargs="+")
            if verb == "suggest":
                p.add_argument("--out", required=True, help="the file to write (never over one that is there)")
                p.add_argument("--words", action="append", default=[], metavar="TAG=WORD,WORD",
                               help="more words that mean a tag (repeat it)")
            if verb == "apply":
                p.add_argument("--file", required=True, help="the file (- for stdin)")
            if verb in ("add", "apply"):
                by(p)

        self._idea_arguments(sub.add_parser("idea", help="ideas, before the backlog: add, list, show, edit, status, "
                                                         "promote; their questions"), by)

    def _idea_arguments(self, idea, by):
        isub = idea.add_subparsers(dest="idea_verb", required=True)

        def texts(p, *, adding: bool):
            p.add_argument("--title", required=adding)
            p.add_argument("--words", help="the user's words, quoted, Markdown")
            p.add_argument("--words-file", help="the words from a file (- for stdin)")
            p.add_argument("--body-file", help="the design, Markdown, from a file (- for stdin)")
            p.add_argument("--ref", action="append", help="an issue key, a PR URL, a doc path (repeat it)")

        add = isub.add_parser("add", help="add an idea (a seed)")
        add.add_argument("--project", required=True)
        texts(add, adding=True)
        add.add_argument("--source", choices=backlog.CHOICES["source"])
        add.add_argument("--conversation", help="the conversation it came up in: its id, or its session id")
        add.add_argument("--moment", help="a message uuid or a timestamp in that conversation")
        by(add)

        listing = isub.add_parser("list", help="the project's ideas, newest first, and the counts per status")
        listing.add_argument("--project", required=True)
        listing.add_argument("--status", help="one value, or several comma-separated")
        listing.add_argument("--q", help="text in the title, words, body or by")

        show = isub.add_parser("show", help="an idea in full: its links, its questions, its items")
        show.add_argument("id", type=int)

        edit = isub.add_parser("edit", help="change an idea's texts, refs and links")
        edit.add_argument("id", type=int)
        texts(edit, adding=False)
        edit.add_argument("--no-refs", action="store_true", help="clear its refs")
        for kind in ideas.LINKS:
            edit.add_argument(f"--{kind.replace('_', '-')}", dest=kind, type=int, nargs="*", metavar="ID",
                              help="replaces that kind of link (none given: clears it)")
        by(edit)

        status = isub.add_parser("status", help="seed, exploring, shaped, parked, dropped (with --reason)")
        status.add_argument("id", type=int)
        status.add_argument("status", choices=ideas.SETTABLE)
        status.add_argument("--reason")
        by(status)

        promote = isub.add_parser("promote", help="make backlog items from it: the idea promoted")
        promote.add_argument("id", type=int)
        promote.add_argument("--item-file", required=True, help="a JSON list of {title, what?, why?, urgency?, "
                                                                "impact?} (- for stdin)")
        by(promote)

        question = isub.add_parser("question", help="an idea's questions: add, answer, withdraw")
        qsub = question.add_subparsers(dest="question_verb", required=True)
        qadd = qsub.add_parser("add", help="ask an open question")
        qadd.add_argument("id", type=int)
        qadd.add_argument("--text", required=True)
        qadd.add_argument("--suggestion", help="a suggested answer, Markdown")
        qadd.add_argument("--suggestion-file", help="the suggestion from a file (- for stdin)")
        by(qadd)
        qanswer = qsub.add_parser("answer", help="record the user's answer, in their words")
        qanswer.add_argument("id", type=int)
        qanswer.add_argument("number", type=int)
        qanswer.add_argument("--answer")
        qanswer.add_argument("--answer-file", help="the answer from a file (- for stdin)")
        qanswer.add_argument("--relayed", action="store_true", help="the user gave it in chat, you record it")
        by(qanswer)
        qwithdraw = qsub.add_parser("withdraw", help="withdraw an open question")
        qwithdraw.add_argument("id", type=int)
        qwithdraw.add_argument("number", type=int)
        qwithdraw.add_argument("--reason")
        by(qwithdraw)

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
        if verb == "idea":
            return self._run_idea(options)
        if verb == "tags":
            return self._run_tags(options)
        if verb == "add":
            item = backlog.add(_project(options["project"]), {**_fields(options), "source": options.get("source") or "session"},
                               by=options["by"])
            return backlog.item_payload(item, detail=True)
        if verb == "list":
            filters = {k: options[k] for k in ("status", "urgency", "impact", "source", "tag", "q") if options.get(k)}
            return backlog.list_items(_project(options["project"]), filters)
        if verb == "show":
            return backlog.item_payload(_item(options["id"]), detail=True)
        if verb == "edit":
            item = backlog.edit(_item(options["id"]), _fields(options, editing=True), by=options["by"])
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

    def _run_tags(self, options: dict) -> dict:
        project, verb = _project(options["project"]), options["tags_verb"]
        if verb == "add":
            with transaction.atomic():
                for name in options["names"]:
                    backlog_tags.make(project, name, by=options["by"])
        if verb == "suggest":
            words = {}
            for given in options["words"]:
                tag, equals, more = given.partition("=")
                if not equals or not (listed := [w.strip() for w in more.split(",") if w.strip()]):
                    raise backlog.BacklogRefused(f"--words is TAG=WORD,WORD (not {given})", 400)
                words[tag] = listed
            text = backlog_tags.suggest(project, words)
            try:
                with open(options["out"], "x", encoding="utf-8") as out:
                    out.write(text)
            except OSError as exc:
                raise backlog.BacklogRefused(f"can't write --out: {exc}", 400) from None
            lines = [line.split("|")[1].strip() for line in text.splitlines() if line and not line.startswith("#")]
            return {"file": options["out"], "suggested": sum(map(bool, lines)), "without": lines.count("")}
        if verb == "apply":
            return backlog_tags.apply(project, _read(options["file"], "--file"), by=options["by"])
        return backlog_tags.list_tags(project)

    def _run_idea(self, options: dict) -> dict:
        verb, by = options["idea_verb"], options.get("by")
        if verb == "add":
            data = {**_idea_fields(options), "source": options.get("source") or "session"}
            return ideas.idea_payload(ideas.add(_project(options["project"]), data, by=by))
        if verb == "list":
            filters = {k: options[k] for k in ("status", "q") if options.get(k)}
            return ideas.list_ideas(_project(options["project"]), filters)
        if verb == "show":
            return ideas.idea_payload(_idea(options["id"]))
        if verb == "edit":
            return ideas.idea_payload(ideas.edit(_idea(options["id"]), _idea_fields(options), by=by))
        if verb == "status":
            return ideas.idea_payload(ideas.set_status(_idea(options["id"]), options["status"],
                                                       reason=options.get("reason"), by=by))
        if verb == "promote":
            idea, _made = ideas.promote(_idea(options["id"]), _items(options["item_file"]), by=by, source="session")
            return ideas.idea_payload(idea)
        # question
        idea = _idea(options["id"])
        qverb = options["question_verb"]
        if qverb == "add":
            return ideas.question_payload(ideas.add_question(idea, text=options["text"],
                                                             suggestion=_text(options, "suggestion"), by=by))
        question = ideas.question_of(idea, options["number"])
        if qverb == "answer":
            text = _text(options, "answer")
            if text is None:
                raise ideas.IdeaRefused("say the answer (--answer or --answer-file)", 400)
            return ideas.question_payload(ideas.answer(question, answer=text, by=by, relayed=options["relayed"]))
        return ideas.question_payload(ideas.withdraw(question, reason=options.get("reason"), by=by))
