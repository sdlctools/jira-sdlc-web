"""Backlog 1020: tags on backlog items, from one list per project (``core.backlog_tags``)."""

import threading
import time

import pytest
from django.db import DatabaseError, connection
from rest_framework.test import APIClient

from core import backlog, backlog_tags
from core.backlog import BacklogRefused
from core.models import BacklogItem, BacklogRequest, BacklogTag, Event, Project
from core.tests.test_backlog import ITEMS, REQUESTS, cmd, cmd_refused, member, types  # noqa: F401 - fixtures
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

TAGS = "/api/v1/projects/app/backlog/tags/"


@pytest.fixture
def tags(project):  # noqa: F811
    for name in ("playground", "chat", "runs"):
        backlog_tags.make(project, name, by="s")
    return project


def add(project, title, *names, status="new", **data) -> BacklogItem:  # noqa: F811
    item = backlog.add(project, {"title": title, "tags": list(names), **data}, by="s")
    if status != "new":
        BacklogItem.objects.filter(pk=item.pk).update(status=status)
        item.refresh_from_db()
    return item


def names(item) -> list[str]:
    return list(BacklogItem.objects.get(pk=item.pk).tags.values_list("name", flat=True))


# --- the list --------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_tag_is_made_on_purpose_and_written_one_way(project, staff):  # noqa: F811
    r = staff.post(TAGS, {"name": "  Flaky Test "}, format="json")
    assert (r.status_code, r.json()) == (201, {"tags": [{"name": "flaky-test", "open": 0, "total": 0}]})
    assert staff.post(TAGS, {"name": "בדיקות"}, format="json").status_code == 201
    for again in ("flaky-test", "FLAKY_TEST"):
        r = staff.post(TAGS, {"name": again}, format="json")
        assert (r.status_code, r.json()) == (409, {"error": "there is a tag flaky-test already"})
    for bad in ("", "a,b", "a/b", "-a", "x" * 41, None, 7):
        assert staff.post(TAGS, {"name": bad}, format="json").status_code == 400, bad
    made = Event.objects.filter(type="backlog_tag.made").order_by("id").first()
    assert (made.payload, made.project_id) == ({"by": "s", "name": "flaky-test"}, project.pk)
    other = Project.objects.create(slug="other", name="Other", repo_path="/o")
    backlog_tags.make(other, "flaky-test", by="s")  # each project its own list
    assert [t["name"] for t in APIClient().get(TAGS).json()["tags"]] == ["flaky-test", "בדיקות"]


@pytest.mark.django_db
def test_the_list_counts_each_tags_open_items(tags):
    for status in ("new", "triaged", "in_request", "planned", "merged", "rejected"):
        add(tags, status, "chat", status=status)
    assert backlog_tags.list_tags(tags) == {"tags": [
        {"name": "chat", "open": 3, "total": 6}, {"name": "playground", "open": 0, "total": 0},
        {"name": "runs", "open": 0, "total": 0}]}


@pytest.mark.django_db
def test_renaming_and_merging_a_tag_change_every_item_that_has_it(tags, staff):  # noqa: F811
    one, both = add(tags, "A", "runs", status="planned"), add(tags, "B", "runs", "chat")
    r = staff.patch(f"{TAGS}runs/", {"name": "Skill runs"}, format="json")
    assert r.status_code == 200 and [t["name"] for t in r.json()["tags"]] == ["chat", "playground", "skill-runs"]
    assert (names(one), names(both)) == (["skill-runs"], ["chat", "skill-runs"])
    assert Event.objects.get(type="backlog_tag.renamed").payload == {"by": "s", "name": "skill-runs", "was": "runs"}
    r = staff.patch(f"{TAGS}skill-runs/", {"name": "chat"}, format="json")
    assert (r.status_code, r.json()["error"]) == (
        409, "there is a tag chat already: merge skill-runs into it instead")
    assert names(one) == ["skill-runs"]
    r = staff.post(f"{TAGS}skill-runs/merge/", {"into": "chat"}, format="json")
    assert r.json()["tags"][0] == {"name": "chat", "open": 1, "total": 2}
    assert (names(one), names(both)) == (["chat"], ["chat"])
    assert Event.objects.get(type="backlog_tag.merged").payload == {
        "by": "s", "name": "chat", "was": "skill-runs", "items": [one.pk, both.pk]}
    assert staff.post(f"{TAGS}chat/merge/", {"into": "Chat"}, format="json").status_code == 400
    assert staff.post(f"{TAGS}chat/merge/", {"into": "nope"}, format="json").status_code == 404
    assert staff.patch(f"{TAGS}chat/", {"name": "chat"}, format="json").status_code == 200  # nothing to do
    assert Event.objects.filter(type="backlog_tag.renamed").count() == 1


@pytest.mark.django_db
def test_removing_a_tag_takes_it_off_its_items(tags, staff):  # noqa: F811
    item = add(tags, "A", "runs", "chat")
    pk = BacklogTag.objects.get(name="runs").pk
    r = staff.delete(f"{TAGS}runs/")
    assert (r.status_code, [t["name"] for t in r.json()["tags"]]) == (200, ["chat", "playground"])
    assert names(item) == ["chat"]
    event = Event.objects.get(type="backlog_tag.removed")
    assert (event.subject_id, event.payload) == (pk, {"by": "s", "name": "runs", "items": [item.pk]})
    assert staff.delete(f"{TAGS}runs/").status_code == 404


# --- an item's tags --------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_item_takes_several_tags_of_the_list_and_never_a_new_one(tags, staff):  # noqa: F811
    r = staff.post(ITEMS, {"title": "A", "tags": ["Runs", "chat", "runs"]}, format="json")
    assert (r.status_code, r.json()["tags"]) == (201, ["chat", "runs"])
    assert r.json()["history"][0]["payload"]["tags"] == ["chat", "runs"]
    refused = staff.post(ITEMS, {"title": "B", "tags": ["playgrounds"]}, format="json")
    assert (refused.status_code, refused.json()["error"]) == (
        400, "no tag playgrounds in this project (did you mean playground?); its tags: chat, playground, runs. "
             "A new tag is made on purpose, by staff or the lead")
    assert not BacklogItem.objects.filter(title="B").exists() and BacklogTag.objects.count() == 3
    assert staff.post(ITEMS, {"title": "B", "tags": 7}, format="json").status_code == 400


@pytest.mark.django_db
def test_an_edit_replaces_adds_and_takes_off_tags_and_its_event_says_both(tags, staff):  # noqa: F811
    item = add(tags, "A", "runs")
    url = f"{ITEMS}{item.pk}/"
    assert staff.patch(url, {"add_tags": ["chat"], "remove_tags": ["runs"]}, format="json").json()["tags"] == ["chat"]
    assert staff.patch(url, {"tags": ["playground"], "title": "A2"}, format="json").json()["tags"] == ["playground"]
    same = staff.patch(url, {"add_tags": ["playground"], "remove_tags": ["chat"]}, format="json").json()
    assert [h["payload"] for h in same["history"][1:]] == [
        {"by": "s", "status": "new", "fields": ["tags"], "tags": {"was": ["runs"], "now": ["chat"]}},
        {"by": "s", "status": "new", "fields": ["title", "tags"], "tags": {"was": ["chat"], "now": ["playground"]}}]
    assert staff.patch(url, {"remove_tags": ["nope"]}, format="json").status_code == 400
    assert staff.patch(url, {"title": "A3"}, format="json").json()["tags"] == ["playground"]  # untouched


@pytest.mark.django_db
def test_an_item_is_tagged_in_any_state_while_its_fields_stay_a_new_or_triaged_items(tags, staff):  # noqa: F811
    for status in ("in_request", "planned", "merged", "rejected"):
        url = f"{ITEMS}{add(tags, status, status=status).pk}/"
        assert staff.patch(url, {"add_tags": ["chat"]}, format="json").json()["tags"] == ["chat"], status
        for body in ({"title": "x"}, {"title": "x", "add_tags": ["runs"]}, {}):
            assert staff.patch(url, body, format="json").status_code == 409, (status, body)
        assert staff.get(url).json()["tags"] == ["chat"]


@pytest.mark.django_db
def test_who_may_add_an_item_tags_it_and_the_list_is_staffs_and_the_leads(tags, member):  # noqa: F811
    from core.tests.test_agents import client, lead_for, token_for

    url = f"{ITEMS}{add(tags, 'A').pk}/"
    manager = client(token_for(scopes=("read", "run", "backlog"), label="manager-2")[0])
    assert manager.patch(url, {"add_tags": ["chat"]}, format="json").json()["tags"] == ["chat"]
    assert manager.post(ITEMS, {"title": "B", "tags": ["runs"]}, format="json").json()["tags"] == ["runs"]
    assert manager.patch(url, {"add_tags": ["runs"], "title": "x"}, format="json").status_code == 403
    plain = client(token_for(scopes=("read", "run"), label="manager-3")[0])
    lead, _ = lead_for(label="lead-3")
    for api in (plain, member, APIClient()):
        assert api.patch(url, {"add_tags": ["runs"]}, format="json").status_code == 403
    for api in (manager, member, APIClient()):
        assert api.post(TAGS, {"name": "x"}, format="json").status_code == 403
        assert api.patch(f"{TAGS}chat/", {"name": "x"}, format="json").status_code == 403
        assert api.post(f"{TAGS}chat/merge/", {"into": "runs"}, format="json").status_code == 403
        assert api.delete(f"{TAGS}chat/").status_code == 403
    assert lead.post(TAGS, {"name": "x"}, format="json").status_code == 201
    assert Event.objects.filter(type="backlog_tag.made").last().payload["by"].startswith("lead-3")


# --- the filter, and a request from it ------------------------------------------------------------


@pytest.mark.django_db
def test_the_filter_keeps_the_items_with_all_of_the_tags(tags):
    add(tags, "one", "chat")
    add(tags, "both", "chat", "runs", urgency="now")
    add(tags, "none")

    def listed(query):
        r = APIClient().get(f"{ITEMS}?{query}")
        assert r.status_code == 200, r.json()
        return [i["title"] for i in r.json()["items"]]

    assert listed("tag=chat") == ["both", "one"]
    assert listed("tag=chat&tag=runs") == listed("tag=chat,Runs") == ["both"]
    assert listed("tag=chat&urgency=soon") == ["one"]
    assert listed("tag=playground") == []
    assert listed("tag=") == ["none", "both", "one"]
    r = APIClient().get(f"{ITEMS}?tag=chats")
    assert r.status_code == 400 and "did you mean chat?" in r.json()["error"]


@pytest.mark.django_db
def test_reading_the_list_takes_the_same_queries_however_many_tags(tags, django_assert_num_queries):
    """The items' tags are read in one query, not one an item."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    def tag_reads():
        with CaptureQueriesContext(connection, ) as seen:
            backlog.list_items(tags)
        return sum('"core_backlogtag"' in q["sql"] for q in seen)

    add(tags, "a", "chat")
    before = tag_reads()
    for n in range(5):
        add(tags, f"b{n}", "chat", "runs")
    assert tag_reads() == before == 1


@pytest.mark.django_db
def test_a_request_from_a_list_triages_its_new_items_on_the_way(tags, staff):  # noqa: F811
    new, triaged, planned = add(tags, "N"), add(tags, "T", status="triaged"), add(tags, "P", status="planned")
    body = {"items": [new.pk, triaged.pk], "title": "Batch"}
    assert staff.post(REQUESTS, body, format="json").status_code == 409  # not unless it is asked for
    refused = staff.post(REQUESTS, {**body, "items": [new.pk, planned.pk], "triage": True}, format="json")
    assert refused.status_code == 409 and not BacklogRequest.objects.exists()
    assert BacklogItem.objects.get(pk=new.pk).status == "new"  # nothing half done
    r = staff.post(REQUESTS, {**body, "triage": True}, format="json")
    assert r.status_code == 201 and [i["status"] for i in r.json()["items"]] == ["in_request", "in_request"]
    assert types(new) == ["backlog_item.added", "backlog_item.triaged", "backlog_item.in_request"]
    assert types(triaged) == ["backlog_item.added", "backlog_item.in_request"]


# --- the command, and the items that were there before --------------------------------------------


@pytest.mark.django_db
def test_the_command_tags_and_lists(project):  # noqa: F811
    assert cmd("tags", "add", "--project", "app", "chat", "Runs", "--by", "s") == {"tags": [
        {"name": "chat", "open": 0, "total": 0}, {"name": "runs", "open": 0, "total": 0}]}
    assert cmd_refused("tags", "add", "--project", "app", "new", "chat", "--by", "s") == "there is a tag chat already"
    assert not BacklogTag.objects.filter(name="new").exists()  # all or none
    item = cmd("add", "--project", "app", "--title", "A", "--tag", "chat", "--by", "s")
    assert item["tags"] == ["chat"]
    assert cmd("edit", str(item["id"]), "--tag", "runs", "--no-tag", "chat", "--by", "s")["tags"] == ["runs"]
    assert [i["id"] for i in cmd("list", "--project", "app", "--tag", "runs")["items"]] == [item["id"]]
    assert cmd("list", "--project", "app", "--tag", "runs", "--tag", "chat")["items"] == []
    assert cmd("tags", "list", "--project", "app")["tags"][1] == {"name": "runs", "open": 1, "total": 1}


@pytest.mark.django_db
def test_suggestions_are_a_file_to_look_through_and_tag_nothing(tags, tmp_path):
    title = add(tags, "The  playground's chat | loses a turn")
    text = add(tags, "It stops", what="A run ended. The run said so.", why="Runs cost.")
    twice = add(tags, "Something else", what="A run ended, the run said so.")
    word = add(tags, "The executor waits")
    add(tags, "Tagged chat", "chat")
    add(tags, "Planned chat", status="planned")
    out = tmp_path / "tags.txt"
    said = cmd("tags", "suggest", "--project", "app", "--out", str(out), "--words", "runs=executor,reviewer")
    assert said == {"file": str(out), "suggested": 3, "without": 1}
    lines = [line for line in out.read_text(encoding="utf-8").splitlines() if line and line[0] != "#"]
    assert lines == [f"{word.pk} | runs | The executor waits", f"{text.pk} | runs | It stops",
                     f"{title.pk} | chat, playground | The playground's chat | loses a turn",
                     f"{twice.pk} |  | Something else"]
    assert not BacklogItem.objects.exclude(title="Tagged chat").filter(tags__isnull=False).exists()
    assert "can't write --out" in cmd_refused("tags", "suggest", "--project", "app", "--out", str(out))  # never over it
    assert "TAG=WORD" in cmd_refused("tags", "suggest", "--project", "app", "--out", str(out), "--words", "runs")
    # As it was written, then changed by hand: only what the file says is put on.
    edited = out.read_text(encoding="utf-8").replace(f"{word.pk} | runs", f"{word.pk} | Runs, playground").replace(
        f"{text.pk} | runs", f"{text.pk} | ")
    out.write_text(edited, encoding="utf-8")
    assert cmd("tags", "apply", "--project", "app", "--file", str(out), "--by", "s") == {
        "tagged": [word.pk, title.pk], "unchanged": []}
    assert (names(word), names(title), names(text), names(twice)) == (
        ["playground", "runs"], ["chat", "playground"], [], [])
    assert cmd("tags", "apply", "--project", "app", "--file", str(out), "--by", "s") == {
        "tagged": [], "unchanged": [word.pk, title.pk]}
    assert types(word) == ["backlog_item.added", "backlog_item.edited"]


@pytest.mark.django_db
def test_a_file_with_one_bad_line_tags_nothing(tags):
    item = add(tags, "A")
    good = f"{item.pk} | chat | A\n"
    for bad, says in (("nonsense", 'line 2 isn\'t "number | tags | title"'), ("999 | chat | x", "line 2: no item 999"),
                      (f"{item.pk} | chats | A", "line 2: no tag chats in this project (did you mean chat?)")):
        with pytest.raises(BacklogRefused) as refused:
            backlog_tags.apply(tags, good + bad, by="s")
        assert says in str(refused.value)
        assert names(item) == []
    BacklogTag.objects.all().delete()
    with pytest.raises(BacklogRefused, match="has no tags yet"):
        backlog_tags.suggest(tags)


# --- two writes at once ---------------------------------------------------------------------------


def at_once(monkeypatch, first, second) -> list[str]:
    """``first`` and ``second`` in two transactions, met on purpose: ``first`` is held where it has its locks and hasn't
    emitted (an item's save, a change of the list's event) until ``second`` has ended or waits for a lock. How each
    ended: "done", a refusal's status, or the database error a caller would get as a 500."""
    held, go, ended = threading.Event(), threading.Event(), {}
    save, emit = BacklogItem.save, backlog_tags.emit

    def hold():
        if threading.current_thread().name == "first" and not held.is_set():
            held.set()
            assert go.wait(30)

    def run(write):
        try:
            write()
            ended[threading.current_thread().name] = "done"
        except BacklogRefused as exc:
            ended[threading.current_thread().name] = str(exc.status)
        except DatabaseError as exc:
            ended[threading.current_thread().name] = type(exc.__cause__ or exc).__name__
        finally:
            connection.close()

    def waits() -> bool:
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                           "AND wait_event_type = 'Lock'")
            return cursor.fetchone()[0] > 0

    with monkeypatch.context() as patch:
        patch.setattr(BacklogItem, "save", lambda self, *a, **kw: (hold(), save(self, *a, **kw))[1])
        patch.setattr(backlog_tags, "emit", lambda *a, **kw: (hold(), emit(*a, **kw))[1])
        one, two = (threading.Thread(target=run, args=(write,), name=name)
                    for write, name in ((first, "first"), (second, "second")))
        one.start()
        try:
            assert held.wait(30)
            two.start()
            until = time.monotonic() + 30
            while two.is_alive() and not waits():
                assert time.monotonic() < until
                time.sleep(0.01)
        finally:
            go.set()
        one.join(30)
        two.join(30)
    assert not one.is_alive() and not two.is_alive()
    return [ended["first"], ended["second"]]


on_postgres = pytest.mark.skipif(connection.vendor != "postgresql", reason="SQLite has one writer, and no lock to try")
LIST_CHANGES = {
    "rename": lambda p: backlog_tags.rename(p, "runs", "skill-runs", by="s"),
    "merge": lambda p: backlog_tags.merge(p, "runs", "playground", by="s"),
    "remove": lambda p: backlog_tags.remove(p, "runs", by="s"),
}
# An item's tags before, its edit, and its tags after both writes: {the list's change: names}, "" for every change.
EDITS = {
    "the title of an item with no tags": ([], {"title": "B"}, {"": []}),
    "the title of an item that has it": (
        ["runs"], {"title": "B"}, {"rename": ["skill-runs"], "merge": ["playground"], "remove": []}),
    "another tag put on": (["runs"], {"add_tags": ["chat"]}, {
        "rename": ["chat", "skill-runs"], "merge": ["chat", "playground"], "remove": ["chat"]}),
    "every tag replaced": (["runs"], {"tags": ["chat"]}, {"": ["chat"]}),
}


@on_postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("change", LIST_CHANGES)
def test_the_list_changes_while_an_item_is_edited(project, monkeypatch, change):  # noqa: F811
    """Neither write fails, whichever is first, and the item ends with both."""
    ends = {}
    for edit, (had, data, after) in EDITS.items():
        for edit_first in (True, False):
            BacklogTag.objects.all().delete()
            for name in ("playground", "chat", "runs"):
                backlog_tags.make(project, name, by="s")
            item = add(project, "A", *had)
            writes = [lambda item=item, data=data: backlog.edit(item, data, by="s"),
                      lambda: LIST_CHANGES[change](project)]
            how = at_once(monkeypatch, *(writes if edit_first else reversed(writes)))
            said = (*how, names(item))
            if said != ("done", "done", after.get(change, after.get(""))):
                ends[f"{edit}, {'the edit' if edit_first else 'the ' + change} first"] = said
    assert ends == {}


@on_postgres
@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("change", LIST_CHANGES)
def test_an_edit_names_the_tag_the_list_is_changing(tags, monkeypatch, change):
    """First, the edit is done and the list's change reaches its item; second, it is refused as any gone name is."""
    ends = {}
    for field, had in (("add_tags", ["chat"]), ("remove_tags", ["chat", "runs"]), ("tags", ["chat"])):
        for edit_first in (True, False):
            BacklogTag.objects.exclude(name__in=["chat", "playground"]).delete()
            backlog_tags.make(tags, "runs", by="s")
            item = add(tags, "A", *had)
            writes = [lambda item=item, field=field: backlog.edit(item, {field: ["runs"]}, by="s"),
                      lambda: LIST_CHANGES[change](tags)]
            how = at_once(monkeypatch, *(writes if edit_first else reversed(writes)))
            if how != (["done", "done"] if edit_first else ["done", "400"]):
                ends[f"{field}, {'the edit' if edit_first else 'the ' + change} first"] = how
    assert ends == {}


@on_postgres
@pytest.mark.django_db(transaction=True)
def test_a_file_is_applied_while_one_of_its_items_is_edited(tags, monkeypatch):
    one, two = add(tags, "A"), add(tags, "B")
    text = f"{one.pk} | chat | A\n{two.pk} | runs | B\n"
    assert at_once(monkeypatch, lambda: backlog.edit(two, {"title": "B2"}, by="s"),
                   lambda: backlog_tags.apply(tags, text, by="s")) == ["done", "done"]
    two.refresh_from_db()
    assert (names(one), two.title, names(two)) == (["chat"], "B2", ["runs"])
