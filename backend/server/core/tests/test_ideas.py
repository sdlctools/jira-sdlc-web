"""JSW-52: ideas, a stage before the backlog (``core.ideas``): the models, the API, the rights, the events, the
command."""

import json
from io import StringIO

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from core import ideas
from core.models import BacklogItem, Conversation, Event, Idea, IdeaQuestion, Project
from core.tests.test_agents import client, lead_for, token_for
from core.tests.test_backlog import ITEM_DETAIL_KEYS, member  # noqa: F401 - fixtures
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures
from core.tests.test_stations import station_token

IDEAS = "/api/v1/projects/app/ideas/"
WAITING = "/api/v1/ideas/questions/"

ROW_KEYS = ["id", "project", "title", "status", "source", "by", "open_questions", "questions", "items", "created",
            "updated", "epic"]
DETAIL_KEYS = [*ROW_KEYS, "words", "body", "drop_reason", "added_by_user", "refs", "conversation", "moment", "links"]
QUESTION_KEYS = ["id", "number", "text", "suggestion", "status", "answer", "answered_by", "answered_at", "relayed",
                 "withdraw_reason", "created"]


def cmd(*args) -> dict:
    out = StringIO()
    call_command("backlog", *args, stdout=out)
    return json.loads(out.getvalue())


def cmd_refused(*args) -> str:
    err = StringIO()
    with pytest.raises(SystemExit) as exited:
        call_command("backlog", *args, stdout=StringIO(), stderr=err)
    assert exited.value.code == 1
    return err.getvalue().strip()


def events(idea_id: int) -> list[tuple[str, dict]]:
    return [(e.type, e.payload) for e in Event.objects.filter(subject_type="Idea", subject_id=idea_id).order_by("id")]


def last_event() -> Event:
    return Event.objects.order_by("-id").first()


def new_idea(api, title="What if runs shared a cache", **data) -> dict:
    r = api.post(IDEAS, {"title": title, **data}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


@pytest.fixture
def other(tmp_path):
    repo = tmp_path / "other"
    repo.mkdir()
    return Project.objects.create(slug="other", name="Other", repo_path=str(repo), jira_key="OTH")


# --- ideas ----------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_staff_add_an_idea_with_its_words_body_refs_and_conversation_and_anyone_reads_it(project, staff):  # noqa: F811
    conv = Conversation.objects.create(project=project, provider="claude-code", session_id="5f1c-aa")
    made = new_idea(staff, words="> what if every run\n> shared one cache?", body="# Design\n\nA cache.",
                    refs=["APP-3", "backlog/teams.md"], conversation="5f1c-aa", moment="2026-11-29T12:00:00Z")
    assert list(made) == DETAIL_KEYS  # the row's questions and items, in full: lists
    assert (made["status"], made["source"], made["by"], made["added_by_user"]) == ("seed", "human", "s", "s")
    assert made["conversation"] == {"id": conv.pk, "session_id": "5f1c-aa", "provider": "claude-code"}
    assert (made["moment"], made["refs"], made["questions"], made["items"]) == (
        "2026-11-29T12:00:00Z", ["APP-3", "backlog/teams.md"], [], [])
    assert made["links"] == {"depends_on": [], "alternative_to": [], "part_of": [], "parts": [], "depended_on_by": []}
    assert events(made["id"]) == [("idea.added", {"by": "s", "idea": made["id"], "title": "What if runs shared a cache",
                                                  "status": "seed", "source": "human"})]
    assert last_event().project_id == project.pk
    # By the conversation's id too; one that isn't the project's is refused.
    assert new_idea(staff, "By id", conversation=conv.pk)["conversation"]["id"] == conv.pk
    r = staff.post(IDEAS, {"title": "x", "conversation": "nope"}, format="json")
    assert (r.status_code, r.json()) == (400, {"error": "no conversation nope for this project"})
    # The reads are anyone's.
    shown = APIClient().get(f"{IDEAS}{made['id']}/")
    assert shown.status_code == 200 and shown.json()["body"] == "# Design\n\nA cache."
    assert APIClient().get(f"{IDEAS}999/").status_code == 404


@pytest.mark.django_db
def test_the_list_is_newest_first_filtered_by_status_and_text_with_the_counts(project, staff, other):  # noqa: F811
    a = new_idea(staff, "Teams", words="a team of agents")["id"]
    b = new_idea(staff, "Cache", body="shared CACHE design")["id"]
    c = new_idea(staff, "Ideas tab")["id"]
    ideas.add(other, {"title": "Elsewhere"}, by="x")
    staff.post(f"{IDEAS}{b}/status/", {"status": "exploring"}, format="json")
    staff.post(f"{IDEAS}{c}/status/", {"status": "parked"}, format="json")
    listed = APIClient().get(IDEAS).json()
    assert list(listed) == ["ideas", "counts"] and list(listed["ideas"][0]) == ROW_KEYS
    assert [i["id"] for i in listed["ideas"]] == [c, b, a]
    assert listed["counts"] == {"seed": 1, "exploring": 1, "shaped": 0, "promoted": 0, "parked": 1, "dropped": 0}
    assert [i["id"] for i in APIClient().get(IDEAS, {"status": "seed,parked"}).json()["ideas"]] == [c, a]
    assert [i["id"] for i in APIClient().get(IDEAS, {"q": "cache"}).json()["ideas"]] == [b]
    assert [i["id"] for i in APIClient().get(IDEAS, {"q": "TEAM OF"}).json()["ideas"]] == [a]
    assert APIClient().get(IDEAS, {"status": "someday"}).status_code == 400


@pytest.mark.django_db
def test_an_edit_changes_the_fields_and_links_given_and_emits_what_changed(project, staff, other):  # noqa: F811
    a, b, c = (new_idea(staff, t)["id"] for t in ("A", "B", "C"))
    r = staff.patch(f"{IDEAS}{a}/", {"title": "A2", "body": "the design", "refs": ["APP-1"],
                                     "links": {"depends_on": [b], "alternative_to": [c], "part_of": [b]}}, format="json")
    assert r.status_code == 200, r.json()
    links = r.json()["links"]
    assert (r.json()["title"], r.json()["body"], r.json()["refs"]) == ("A2", "the design", ["APP-1"])
    assert links["depends_on"] == [{"id": b, "title": "B", "status": "seed"}]
    assert [x["id"] for x in links["alternative_to"]] == [c] and [x["id"] for x in links["part_of"]] == [b]
    # Read back from the other side.
    seen_b = staff.get(f"{IDEAS}{b}/").json()["links"]
    assert ([x["id"] for x in seen_b["depended_on_by"]], [x["id"] for x in seen_b["parts"]]) == ([a], [a])
    assert [x["id"] for x in staff.get(f"{IDEAS}{c}/").json()["links"]["alternative_to"]] == [a]
    assert events(a)[-1] == ("idea.edited", {"by": "s", "idea": a, "fields": [
        "title", "body", "refs", "depends_on", "alternative_to", "part_of"]})
    # A kind given replaces that kind only; nothing changed is no event.
    r = staff.patch(f"{IDEAS}{a}/", {"links": {"depends_on": []}}, format="json")
    assert (r.json()["links"]["depends_on"], len(r.json()["links"]["part_of"])) == ([], 1)
    n = Event.objects.count()
    assert staff.patch(f"{IDEAS}{a}/", {"title": "A2", "links": {"part_of": [b]}}, format="json").status_code == 200
    assert Event.objects.count() == n
    # Never itself, never another project's, never a bad shape; a refusal emits nothing.
    elsewhere = ideas.add(other, {"title": "X"}, by="x").pk
    n = Event.objects.count()
    for body, error in (({"links": {"depends_on": [a]}}, "an idea isn't linked to itself (depends_on)"),
                        ({"links": {"part_of": [elsewhere]}}, f"no idea {elsewhere} in this project"),
                        ({"links": {"related": [b]}}, "links are depends_on, alternative_to, part_of, not related"),
                        ({"links": {"depends_on": "b"}}, "links.depends_on must be a list of idea ids"),
                        ({"title": ""}, "say the title")):
        r = staff.patch(f"{IDEAS}{a}/", body, format="json")
        assert (r.status_code, r.json()) == (400, {"error": error}), body
    assert Event.objects.count() == n


@pytest.mark.django_db
def test_the_status_moves_freely_but_never_into_or_out_of_promoted_and_dropped_needs_a_reason(project, staff):  # noqa: F811
    a = new_idea(staff)["id"]
    url = f"{IDEAS}{a}/status/"
    for status in ("exploring", "shaped", "parked", "seed"):
        r = staff.post(url, {"status": status}, format="json")
        assert (r.status_code, r.json()["status"]) == (200, status)
    assert events(a)[-1] == ("idea.status", {"by": "s", "idea": a, "status": "seed", "reason": ""})
    n = Event.objects.count()
    assert staff.post(url, {"status": "dropped"}, format="json").json() == {"error": "say the reason"}
    assert staff.post(url, {"status": "promoted"}, format="json").status_code == 400
    assert staff.post(url, {"status": "later"}, format="json").status_code == 400
    r = staff.post(url, {"status": "seed"}, format="json")
    assert (r.status_code, r.json()) == (409, {"error": f"idea {a} is seed already"})
    assert Event.objects.count() == n
    dropped = staff.post(url, {"status": "dropped", "reason": "Teams covers it"}, format="json").json()
    assert (dropped["status"], dropped["drop_reason"]) == ("dropped", "Teams covers it")
    assert events(a)[-1][1] == {"by": "s", "idea": a, "status": "dropped", "reason": "Teams covers it"}
    # Picked up again: the drop reason goes.
    assert staff.post(url, {"status": "exploring"}, format="json").json()["drop_reason"] == ""
    staff.post(f"{IDEAS}{a}/promote/", {"items": [{"title": "Do it"}]}, format="json")
    r = staff.post(url, {"status": "parked"}, format="json")
    assert (r.status_code, r.json()) == (409, {"error": f"idea {a} is promoted: its status stays"})


@pytest.mark.django_db
def test_promote_makes_backlog_items_from_the_idea_and_the_idea_is_promoted(project, staff):  # noqa: F811
    a = new_idea(staff, refs=["APP-9"])["id"]
    r = staff.post(f"{IDEAS}{a}/promote/", {"items": [
        {"title": "A cache per project", "what": "One cache.", "urgency": "now", "impact": "high"},
        {"title": "Its eviction", "why": "It grows."}]}, format="json")
    assert r.status_code == 201, r.json()
    promoted = r.json()
    made = list(BacklogItem.objects.filter(idea_id=a).order_by("pk"))
    assert promoted["status"] == "promoted" and promoted["items"] == [
        {"id": made[0].pk, "title": "A cache per project", "status": "new"},
        {"id": made[1].pk, "title": "Its eviction", "status": "new"}]
    assert (made[0].what, made[0].urgency, made[0].impact, made[1].why) == ("One cache.", "now", "high", "It grows.")
    assert all((i.source, i.by, i.refs, i.status) == ("human", "s", [f"idea:{a}", "APP-9"], "new") for i in made)
    item = staff.get(f"/api/v1/projects/app/backlog/items/{made[0].pk}/").json()
    assert list(item) == ITEM_DETAIL_KEYS and item["idea"] == a
    assert events(a)[-1] == ("idea.promoted", {"by": "s", "idea": a, "items": [made[0].pk, made[1].pk]})
    assert last_event().type == "idea.promoted"  # last in its transaction, after the items' own
    # A promoted idea may promote more.
    more = staff.post(f"{IDEAS}{a}/promote/", {"items": [{"title": "Later"}]}, format="json")
    assert more.status_code == 201 and len(more.json()["items"]) == 3
    assert APIClient().get(IDEAS).json()["ideas"][0]["items"] == 3


@pytest.mark.django_db
def test_promote_refuses_no_items_a_bad_item_and_a_dropped_idea_and_makes_none(project, staff):  # noqa: F811
    a = new_idea(staff)["id"]
    url = f"{IDEAS}{a}/promote/"
    n = Event.objects.count()
    assert staff.post(url, {"items": []}, format="json").json() == {
        "error": "say the items to make (items: a list, one at least)"}
    r = staff.post(url, {"items": [{"title": "Good"}, {"title": "Bad", "urgency": "whenever"}]}, format="json")
    assert (r.status_code, r.json()) == (400, {"error": "item 2: urgency must be one of now, soon, later"})
    assert staff.post(url, {"items": ["a title"]}, format="json").status_code == 400
    assert not BacklogItem.objects.exists() and Event.objects.count() == n
    assert Idea.objects.get(pk=a).status == "seed"
    staff.post(f"{IDEAS}{a}/status/", {"status": "dropped", "reason": "no"}, format="json")
    r = staff.post(url, {"items": [{"title": "x"}]}, format="json")
    assert (r.status_code, r.json()["error"]) == (
        409, f"idea {a} is dropped: set it to another status before promoting it")


# --- questions ------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_questions_are_numbered_answered_in_the_users_words_and_withdrawn_once(project, staff):  # noqa: F811
    a = new_idea(staff)["id"]
    url = f"{IDEAS}{a}/questions/"
    q1 = staff.post(url, {"text": "One cache or one per project?", "suggestion": "One per project."}, format="json")
    assert q1.status_code == 201 and list(q1.json()) == QUESTION_KEYS
    assert (q1.json()["number"], q1.json()["status"], q1.json()["suggestion"]) == (1, "open", "One per project.")
    q2 = staff.post(url, {"text": "Evict when?"}, format="json").json()
    assert q2["number"] == 2
    assert staff.post(url, {"text": ""}, format="json").json() == {"error": "say the text"}
    answered = staff.post(f"{url}1/answer/", {"answer": "Per project, **always**.", "relayed": True}, format="json")
    assert answered.status_code == 200, answered.json()
    got = answered.json()
    assert (got["status"], got["answer"], got["answered_by"], got["relayed"]) == (
        "answered", "Per project, **always**.", "s", False)  # a staff answer is the user's own, never relayed
    assert got["answered_at"]
    r = staff.post(f"{url}1/answer/", {"answer": "again"}, format="json")
    assert (r.status_code, r.json()["error"]) == (
        409, f"question 1 of idea {a} is answered: only an open question is answered")
    assert staff.post(f"{url}2/answer/", {"answer": ""}, format="json").json() == {"error": "say the answer"}
    withdrawn = staff.post(f"{url}2/withdraw/", {"reason": "moot"}, format="json").json()
    assert (withdrawn["status"], withdrawn["withdraw_reason"]) == ("withdrawn", "moot")
    assert staff.post(f"{url}2/withdraw/", {}, format="json").status_code == 409
    assert staff.post(f"{url}2/answer/", {"answer": "x"}, format="json").status_code == 409
    assert staff.post(f"{url}9/answer/", {"answer": "x"}, format="json").status_code == 404
    # Numbers are never reused.
    assert staff.post(url, {"text": "Third"}, format="json").json()["number"] == 3
    shown = staff.get(f"{IDEAS}{a}/").json()
    assert [(q["number"], q["status"]) for q in shown["questions"]] == [(1, "answered"), (2, "withdrawn"), (3, "open")]
    assert (shown["open_questions"], APIClient().get(IDEAS).json()["ideas"][0]["questions"]) == (1, 3)
    assert [e for e in events(a) if e[0].startswith("idea.question")] == [
        ("idea.question_added", {"by": "s", "idea": a, "question": 1}),
        ("idea.question_added", {"by": "s", "idea": a, "question": 2}),
        ("idea.question_answered", {"by": "s", "idea": a, "question": 1, "relayed": False}),
        ("idea.question_withdrawn", {"by": "s", "idea": a, "question": 2, "reason": "moot"}),
        ("idea.question_added", {"by": "s", "idea": a, "question": 3})]


@pytest.mark.django_db
def test_waiting_on_you_lists_every_projects_open_questions_newest_idea_first(project, staff, other):  # noqa: F811
    old = ideas.add(project, {"title": "Old"}, by="s")
    for text in ("o1", "o2"):
        ideas.add_question(old, text=text, by="s")
    elsewhere = ideas.add(other, {"title": "Elsewhere"}, by="s")
    ideas.add_question(elsewhere, text="e1", by="s")
    done = ideas.add_question(elsewhere, text="e2", by="s")
    ideas.answer(done, answer="yes", by="s")
    waiting = APIClient().get(WAITING).json()
    assert waiting["count"] == 3
    assert [(q["idea"]["title"], q["number"]) for q in waiting["questions"]] == [
        ("Elsewhere", 1), ("Old", 1), ("Old", 2)]
    first = waiting["questions"][0]
    assert list(first) == [*QUESTION_KEYS, "idea", "project"]
    assert (first["idea"], first["project"]) == (
        {"id": elsewhere.pk, "title": "Elsewhere", "status": "seed"}, {"slug": "other", "name": "Other"})
    assert [q["text"] for q in APIClient().get(WAITING, {"status": "answered"}).json()["questions"]] == ["e2"]
    assert APIClient().get(WAITING, {"status": "open,answered"}).json()["count"] == 4
    assert APIClient().get(WAITING, {"status": "closed"}).status_code == 400


# --- rights ---------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_nobody_signed_in_and_a_member_who_isnt_staff_are_refused_every_write(project, staff, member):  # noqa: F811
    a = new_idea(staff)["id"]
    staff.post(f"{IDEAS}{a}/questions/", {"text": "Q?"}, format="json")
    n = Event.objects.count()
    for api in (APIClient(), member):
        for method, url, body in (("post", IDEAS, {"title": "x"}), ("patch", f"{IDEAS}{a}/", {"title": "x"}),
                                  ("post", f"{IDEAS}{a}/status/", {"status": "parked"}),
                                  ("post", f"{IDEAS}{a}/promote/", {"items": [{"title": "x"}]}),
                                  ("post", f"{IDEAS}{a}/questions/", {"text": "x"}),
                                  ("post", f"{IDEAS}{a}/questions/1/answer/", {"answer": "x"}),
                                  ("post", f"{IDEAS}{a}/questions/1/withdraw/", {})):
            r = getattr(api, method)(url, body, format="json")
            assert (r.status_code, r.json()) == (403, {"error": "staff session required"}), url
    assert Event.objects.count() == n


@pytest.mark.django_db
def test_plan_is_the_lead_conversations_and_every_staff_sessions_with_no_seat_to_take(project, staff):  # noqa: F811
    manager, _ = token_for("manager", scopes=("read", "run", "answer"), label="manager-2")
    r = client(manager).post(IDEAS, {"title": "x"}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-2 has no plan scope"})
    # The live lead conversation writes ideas as itself (JSW-55): it shares the seat with the user.
    lead, _ = lead_for(label="lead-1")
    made = lead.post(IDEAS, {"title": "From the lead"}, format="json")
    assert made.status_code == 201, made.json()
    assert (made.json()["source"], made.json()["by"], made.json()["added_by_user"]) == ("lead", "lead-1 for s", "")
    a = made.json()["id"]
    assert lead.patch(f"{IDEAS}{a}/", {"words": "the user's words"}, format="json").status_code == 200
    assert lead.post(f"{IDEAS}{a}/status/", {"status": "exploring"}, format="json").status_code == 200
    asked = lead.post(f"{IDEAS}{a}/questions/", {"text": "Q?"}, format="json")
    assert asked.status_code == 201
    assert [payload["by"] for _, payload in events(a)] == ["lead-1 for s"] * 4
    # The user's own answer, relayed by the lead with the user present: no away box is asked.
    r = lead.post(f"{IDEAS}{a}/questions/1/answer/", {"answer": "Yes.", "relayed": True}, format="json")
    assert (r.status_code, r.json()["answered_by"], r.json()["relayed"]) == (200, "lead-1 for s", True)
    lead.post(f"{IDEAS}{a}/questions/", {"text": "Q2?"}, format="json")
    promoted = lead.post(f"{IDEAS}{a}/promote/", {"items": [{"title": "I"}]}, format="json")
    assert promoted.status_code == 201
    assert BacklogItem.objects.get(idea_id=a).source == "lead"
    # The staff session writes ideas too while its lead is live: it is never refused.
    assert new_idea(staff, "The user's")["by"] == "s"
    assert staff.post(f"{IDEAS}{a}/questions/2/withdraw/", {}, format="json").status_code == 200


@pytest.mark.django_db
def test_an_agent_answers_only_by_relaying_the_users_words_and_a_station_never(project, staff):  # noqa: F811
    a = new_idea(staff)["id"]
    for text in ("Q1?", "Q2?"):
        staff.post(f"{IDEAS}{a}/questions/", {"text": text}, format="json")
    url = f"{IDEAS}{a}/questions/1/answer/"
    manager, _ = token_for("manager", scopes=("read", "answer"), label="manager-2")
    n = len(events(a))
    for body in ({"answer": "Per project."}, {"answer": "Per project.", "relayed": "yes"}):
        r = client(manager).post(url, body, format="json")
        assert (r.status_code, r.json()) == (400, {"error": "an agent records the user's own answer: send relayed: "
                                                            "true"})
    no_answer, _ = token_for("manager", scopes=("read", "run"), label="manager-3")
    r = client(no_answer).post(url, {"answer": "x", "relayed": True}, format="json")
    assert (r.status_code, r.json()) == (403, {"error": "manager-3 has no answer scope"})
    station, _ = station_token(label="pc2")
    for method, path, body in (("post", url, {"answer": "x", "relayed": True}), ("post", IDEAS, {"title": "x"}),
                               ("post", f"{IDEAS}{a}/questions/", {"text": "x"}),
                               ("post", f"{IDEAS}{a}/status/", {"status": "parked"})):
        r = getattr(client(station), method)(path, body, format="json")
        assert r.status_code == 403 and "is a station" in r.json()["error"], path
    assert len(events(a)) == n
    relayed = client(manager).post(url, {"answer": "Per project, the user said.", "relayed": True}, format="json")
    assert relayed.status_code == 200, relayed.json()
    assert (relayed.json()["answered_by"], relayed.json()["relayed"]) == ("manager-2 for s", True)
    assert events(a)[-1] == ("idea.question_answered", {"by": "manager-2 for s", "idea": a, "question": 1,
                                                        "relayed": True})
    # A station reads, as anyone does.
    assert client(station).get(WAITING).json()["count"] == 1


# --- the command ----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_the_idea_commands_json_is_stable(project, tmp_path, monkeypatch):  # noqa: F811
    words, body, items = tmp_path / "words.md", tmp_path / "body.md", tmp_path / "items.json"
    words.write_text("> what if", encoding="utf-8")
    body.write_text("# Design", encoding="utf-8")
    Conversation.objects.create(project=project, provider="claude-code", session_id="abc")
    made = cmd("idea", "add", "--project", "app", "--title", "Ideas", "--words-file", str(words), "--body-file",
               str(body), "--ref", "backlog/ideas.md", "--conversation", "abc", "--moment", "m-1", "--by", "session 4")
    assert list(made) == ["id", "project", "title", "status", "source", "by", "open_questions", "questions", "items",
                          "created", "updated", "epic", "words", "body", "drop_reason", "added_by_user", "refs",
                          "conversation", "moment", "links"]
    assert (made["source"], made["by"], made["words"], made["body"], made["refs"], made["moment"]) == (
        "session", "session 4", "> what if", "# Design", ["backlog/ideas.md"], "m-1")
    assert list(made["conversation"]) == ["id", "session_id", "provider"]
    assert list(made["links"]) == ["depends_on", "alternative_to", "part_of", "parts", "depended_on_by"]
    i = str(made["id"])
    other = cmd("idea", "add", "--project", "app", "--title", "Teams", "--by", "session 4")
    edited = cmd("idea", "edit", i, "--title", "Ideas 2", "--no-refs", "--depends-on", str(other["id"]), "--by", "s4")
    assert (edited["title"], edited["refs"], list(edited["links"]["depends_on"][0])) == (
        "Ideas 2", [], ["id", "title", "status"])
    assert cmd("idea", "edit", i, "--depends-on", "--by", "s4")["links"]["depends_on"] == []
    listed = cmd("idea", "list", "--project", "app", "--status", "seed")
    assert list(listed) == ["ideas", "counts"] and list(listed["ideas"][0]) == ROW_KEYS
    assert list(listed["counts"]) == ["seed", "exploring", "shaped", "promoted", "parked", "dropped"]
    assert [x["title"] for x in cmd("idea", "list", "--project", "app", "--q", "team")["ideas"]] == ["Teams"]
    assert cmd("idea", "show", i)["title"] == "Ideas 2"
    assert cmd("idea", "status", i, "exploring", "--by", "s4")["status"] == "exploring"
    assert cmd_refused("idea", "status", i, "dropped", "--by", "s4") == "say the reason"
    q = cmd("idea", "question", "add", i, "--text", "Per project?", "--suggestion", "Yes.", "--by", "s4")
    assert list(q) == QUESTION_KEYS and q["number"] == 1
    a = cmd("idea", "question", "answer", i, "1", "--answer", "Yes, per project.", "--relayed", "--by",
            "session 4 for admin")
    assert (a["status"], a["answered_by"], a["relayed"]) == ("answered", "session 4 for admin", True)
    cmd("idea", "question", "add", i, "--text", "Evict?", "--by", "s4")
    assert cmd("idea", "question", "withdraw", i, "2", "--by", "s4")["status"] == "withdrawn"
    assert cmd_refused("idea", "question", "answer", i, "2", "--answer", "x", "--by", "s4") == (
        f"question 2 of idea {i} is withdrawn: only an open question is answered")
    assert cmd_refused("idea", "question", "answer", i, "1", "--by", "s4") == (
        "say the answer (--answer or --answer-file)")
    items.write_text(json.dumps([{"title": "Ideas tab", "impact": "high"}]), encoding="utf-8")
    promoted = cmd("idea", "promote", i, "--item-file", str(items), "--by", "s4")
    assert promoted["status"] == "promoted" and list(promoted["items"][0]) == ["id", "title", "status"]
    item = BacklogItem.objects.get(pk=promoted["items"][0]["id"])
    assert (item.source, item.idea_id, item.refs) == ("session", made["id"], [f"idea:{i}"])
    monkeypatch.setattr("sys.stdin", StringIO(json.dumps([{"title": "From stdin"}])))
    assert len(cmd("idea", "promote", i, "--item-file", "-", "--by", "s4")["items"]) == 2
    items.write_text("not json", encoding="utf-8")
    assert cmd_refused("idea", "promote", i, "--item-file", str(items), "--by", "s4").startswith(
        "--item-file isn't JSON")
    assert cmd_refused("idea", "show", "999") == "no idea 999"
    assert cmd_refused("idea", "add", "--project", "nope", "--title", "x", "--by", "s") == "no project nope"


@pytest.mark.django_db
def test_the_ideas_are_in_the_openapi_schema(project):  # noqa: F811
    paths = APIClient().get("/api/schema/", {"format": "json"}).json()["paths"]
    for path in ("ideas/", "ideas/{idea_id}/", "ideas/{idea_id}/status/", "ideas/{idea_id}/promote/",
                 "ideas/{idea_id}/questions/", "ideas/{idea_id}/questions/{number}/answer/",
                 "ideas/{idea_id}/questions/{number}/withdraw/"):
        assert f"/api/v1/projects/{{slug}}/{path}" in paths, path
    assert "/api/v1/ideas/questions/" in paths


@pytest.mark.django_db
def test_a_question_event_belongs_to_its_ideas_project(project, other):  # noqa: F811
    idea = ideas.add(other, {"title": "Elsewhere"}, by="s")
    question = ideas.add_question(idea, text="Q?", by="s")
    ideas.withdraw(question, by="s")
    assert set(Event.objects.filter(subject_type="Idea").values_list("project_id", flat=True)) == {other.pk}
    assert IdeaQuestion.objects.get(pk=question.pk).withdraw_reason == ""
