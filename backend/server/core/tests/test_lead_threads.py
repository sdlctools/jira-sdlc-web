"""Backlog 992: the lead's open threads (``core.lead_threads``): the seat's list, who writes it, how the lead hears of
the user's changes, what a thread hangs on, and when it may be finished."""

from datetime import timedelta

import pytest
from django.utils import timezone

from core import agents
from core.front_door import THREADS_HEADER
from core.models import BacklogItem, Event, Idea, Instance, JiraIssue, Landing, LeadThread, Run
from core.tests.test_agents import lead_for, token_for
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

THREADS = "/api/v1/agent/lead/threads/"
READ = f"{THREADS}read/"

pytestmark = pytest.mark.django_db


def one(thread) -> str:
    return f"{THREADS}{thread['id']}/"


def add(api, text="Show the new price list before it goes out.", waits_on="lead", **more) -> dict:
    r = api.post(THREADS, {"text": text, "waits_on": waits_on, **more}, format="json")
    assert r.status_code == 201, r.json()
    return r.json()


def close(api, thread, ending="Shown, and agreed."):
    return api.post(f"{one(thread)}close/", {"ending": ending}, format="json")


def confirm(api, *numbers):
    return api.post(READ, {"changes": list(numbers)}, format="json")


def listed(api, status="") -> dict:
    r = api.get(THREADS, {"status": status} if status else {})
    assert r.status_code == 200, r.json()
    return r.json()


# --- a thread's life -----------------------------------------------------------------------------------------------


def test_the_lead_opens_edits_closes_and_reopens_a_thread():
    lead, _ = lead_for("conv-1", "lead-3")
    thread = add(lead, "  The user decides on Sunday whether the old page stays.  ", "user", ref="app-12")
    assert (thread["text"], thread["waits_on"], thread["ref"], thread["status"], thread["by"]) == (
        "The user decides on Sunday whether the old page stays.", "user", "APP-12", "open", "lead-3 for s")
    assert thread["created"] and thread["closed_at"] is None and thread["user_change"] == ""

    r = lead.patch(one(thread), {"waits_on": "the printer's answer", "ref": ""}, format="json")
    assert (r.json()["waits_on"], r.json()["ref"], r.json()["link"], r.json()["text"]) == (
        "the printer's answer", "", None, thread["text"])

    r = close(lead, thread, "It stays.")
    assert (r.json()["status"], r.json()["ending"], r.json()["closed_by"]) == ("closed", "It stays.", "lead-3 for s")
    assert r.json()["closed_at"]
    assert close(lead, thread).status_code == 409  # already
    assert lead.patch(one(thread), {"text": "x"}, format="json").status_code == 409  # reopen it first

    r = lead.post(f"{one(thread)}reopen/")
    assert (r.json()["status"], r.json()["ending"], r.json()["closed_by"], r.json()["closed_at"]) == ("open", "", "", None)
    assert lead.post(f"{one(thread)}reopen/").status_code == 409

    events = list(Event.objects.filter(subject_type="LeadThread").order_by("pk"))
    assert [e.type for e in events] == [f"lead_thread.{what}" for what in ("opened", "edited", "closed", "reopened")]
    assert all(e.payload["by"] == "lead-3 for s" and e.payload["by_user"] is False for e in events)
    assert events[1].payload["was"] == {"waits_on": "user", "ref": "APP-12"}
    assert events[2].payload["ending"] == events[3].payload["ending"] == "It stays."


def test_an_edit_that_changes_nothing_says_nothing(staff):  # noqa: F811
    lead, _ = lead_for()
    thread = add(lead)
    assert staff.patch(one(thread), {"text": thread["text"]}, format="json").status_code == 200
    assert not Event.objects.filter(type="lead_thread.edited").exists()
    assert listed(lead)["changed"] == []


@pytest.mark.parametrize(("body", "why"), [
    ({"waits_on": "user"}, "say what the thread is"),
    ({"text": "  ", "waits_on": "user"}, "say what the thread is"),
    ({"text": "x"}, "say who it waits on"),
    ({"text": "x" * 1001, "waits_on": "user"}, "longer than 1000"),
    ({"text": "a\x00b", "waits_on": "user"}, "NUL"),
    ({"text": ["x"], "waits_on": "user"}, "must be text"),
    ({"text": "x", "waits_on": "user", "ref": "the green one"}, "ref is an issue's key"),
    ({"text": "x", "waits_on": "user", "ref": "javascript:alert(1)"}, "ref is an issue's key"),
    ({"text": "x", "waits_on": "user", "ref": "//elsewhere.example/x"}, "ref is an issue's key"),
    ({"text": "x", "waits_on": "user", "ref": "idea:404"}, "there is no idea 404"),
    ({"text": "x", "waits_on": "user", "ref": "item:404"}, "there is no backlog item 404"),
])
def test_what_a_thread_cant_be(staff, body, why):  # noqa: F811
    r = staff.post(THREADS, body, format="json")
    assert r.status_code == 400 and why in r.json()["error"]
    assert not LeadThread.objects.exists()


def test_the_lead_says_how_it_ended_the_user_may_leave_it_out(staff):  # noqa: F811
    lead, _ = lead_for()
    thread = add(lead)
    r = close(lead, thread, " ")
    assert r.status_code == 400 and "how it ended" in r.json()["error"]
    assert close(staff, thread, "").json()["status"] == "closed"


def test_a_thread_that_isnt_there(staff):  # noqa: F811
    assert staff.patch(f"{THREADS}99/", {"text": "x"}, format="json").status_code == 404
    assert staff.post(f"{THREADS}99/close/", {"ending": "x"}, format="json").status_code == 404
    assert staff.post(f"{THREADS}99/reopen/").status_code == 404


# --- the seat's, and who writes ------------------------------------------------------------------------------------


def test_the_next_lead_has_the_list_and_the_one_before_writes_it_no_more():
    first, _ = lead_for("conv-1", "lead-1")
    thread = add(first)
    second, _ = lead_for("conv-2", "lead-2")
    assert [t["id"] for t in listed(second)["threads"]] == [thread["id"]]
    assert first.post(THREADS, {"text": "x", "waits_on": "user"}, format="json").status_code == 401  # handed over
    assert close(second, thread).json()["closed_by"] == "lead-2 for s"


def test_only_the_live_lead_and_the_user_write_and_any_session_reads(client):  # noqa: F811
    lead, _ = lead_for()
    thread = add(lead)
    token, _ = token_for(scopes=("read", "run", "answer", "backlog"), label="deploys")
    from core.tests.test_agents import client as caller

    manager = caller(token)
    assert [t["id"] for t in listed(manager)["threads"]] == [thread["id"]]
    for api, why in ((manager, "plan"), (client, "staff session required")):
        for r in (api.post(THREADS, {"text": "x", "waits_on": "user"}, content_type="application/json") if api is client
                  else api.post(THREADS, {"text": "x", "waits_on": "user"}, format="json"),
                  api.post(f"{one(thread)}close/"), api.post(f"{one(thread)}reopen/"), api.post(READ)):
            assert r.status_code == 403 and why in r.json()["error"]
    assert LeadThread.objects.get().closed_at is None
    assert listed(client)["counts"] == {"open": 1, "closed": 0}  # the reads are open here, as every read


# --- the list ------------------------------------------------------------------------------------------------------


def test_the_users_come_first_then_the_leads_then_the_rest_each_the_oldest_first():
    lead, _ = lead_for()
    names = [("else, new", "the printer"), ("mine, new", "lead"), ("yours, new", "user"), ("else, old", "a landing"),
             ("mine, old", "lead"), ("yours, old", "user")]
    for i, (text, waits_on) in enumerate(names):
        row = add(lead, text, waits_on)
        LeadThread.objects.filter(pk=row["id"]).update(created=timezone.now() - timedelta(days=i))
    gone = [add(lead, text) for text in ("closed first", "closed last")]
    for row in gone:
        close(lead, row)
    wanted = ["yours, old", "yours, new", "mine, old", "mine, new", "else, old", "else, new"]
    assert [t["text"] for t in listed(lead)["threads"]] == wanted
    assert [t["text"] for t in listed(lead, "closed")["threads"]] == ["closed last", "closed first"]
    assert [t["text"] for t in listed(lead, "all")["threads"]] == [*wanted, "closed last", "closed first"]
    assert listed(lead)["counts"] == {"open": 6, "closed": 2}
    assert lead.get(THREADS, {"status": "old"}).status_code == 400


# --- what the user changed, told to the lead -----------------------------------------------------------------------


def test_every_answer_tells_the_lead_until_it_says_it_has_read_the_users_changes(staff):  # noqa: F811
    lead, _ = lead_for()
    kept, ended = add(lead, "Kept."), add(lead, "Ended.")
    assert THREADS_HEADER not in lead.get("/api/v1/agent/me/")  # its own writes are no news to it
    staff.patch(one(kept), {"text": "Kept, by Friday."}, format="json")
    close(staff, ended, "Not needed any more.")
    new = add(staff, "Call the printer.", "lead", ref="/settings/lead")

    assert lead.get("/api/v1/projects/")[THREADS_HEADER] == "3"  # any call's answer
    assert THREADS_HEADER not in staff.get("/api/v1/projects/")
    answer = listed(lead)
    assert next(iter(answer)) == "changed"  # before the threads: an answer shown in part still shows them
    assert [(c["id"], c["change"], c["status"], c["ending"]) for c in answer["changed"]] == [
        (kept["id"], "edited", "open", ""), (ended["id"], "closed", "closed", "Not needed any more."),
        (new["id"], "added", "open", "")]
    assert (answer["changed"][2]["waits_on"], answer["changed"][2]["ref"]) == ("lead", "/settings/lead")
    assert [t["user_change"] for t in answer["threads"]] == ["edited", "added"]
    # However often it is listed, and in whatever way: nothing is read until the lead says so.
    assert listed(lead, "closed")["changed"] == listed(lead)["changed"] == answer["changed"]
    assert lead.get("/api/v1/projects/")[THREADS_HEADER] == "3"

    first, second, third = (c["number"] for c in answer["changed"])
    r = confirm(lead, first)  # one of them: the others are still told
    assert r.json() == {"read": [first], "unread": 2} and r[THREADS_HEADER] == "2"
    assert [c["number"] for c in listed(lead)["changed"]] == [second, third]

    # Changed again before the lead said so: what it read is not what is there now.
    staff.post(f"{one(ended)}reopen/")
    r = confirm(lead, second, third)
    assert r.status_code == 409 and str(second) in r.json()["error"] and str(third) not in r.json()["error"]
    again = listed(lead)["changed"]  # nothing of a refused call counts
    assert [(c["id"], c["change"]) for c in again] == [(new["id"], "added"), (ended["id"], "reopened")]
    r = confirm(lead, *(c["number"] for c in again))
    assert r.json()["unread"] == 0 and THREADS_HEADER not in r
    assert listed(lead)["changed"] == []
    # Each time is said once, so the page's "not read yet" goes by itself.
    assert [e.payload["count"] for e in Event.objects.filter(type="lead_thread.read").order_by("pk")] == [1, 2]
    staff.patch(one(kept), {"waits_on": "user"}, format="json")
    assert [c["id"] for c in listed(lead)["changed"]] == [kept["id"]]


def test_a_number_that_isnt_an_unread_change_is_refused(staff):  # noqa: F811
    lead, _ = lead_for()
    threads = [add(lead, f"Thread {n}.") for n in range(3)]
    for thread in reversed(threads):
        staff.patch(one(thread), {"waits_on": "user"}, format="json")
    numbers = [c["number"] for c in listed(lead)["changed"]]
    # A thread's id is never a change's number: read by mistake, it would confirm another thread's change.
    for wrong in (threads[0]["id"], 0, max(numbers) + 1):
        r = confirm(lead, numbers[0], wrong)
        assert r.status_code == 409 and str(wrong) in r.json()["error"]
    assert [c["number"] for c in listed(lead)["changed"]] == numbers
    assert confirm(lead, numbers[0], numbers[0]).json()["read"] == [numbers[0]]  # twice in one call is once
    assert confirm(lead, numbers[0]).status_code == 409  # read already
    assert Event.objects.filter(type="lead_thread.read").count() == 1


@pytest.mark.parametrize("changes", [None, [], "3", 3, ["3"], [-1], [True], [1.5], [2**70]])
def test_what_isnt_a_list_of_numbers(changes):
    lead, _ = lead_for()
    assert lead.post(READ, {"changes": changes}, format="json").status_code == (409 if changes == [2**70] else 400)


@pytest.mark.parametrize("words", ["Print 500 flyers, NOT before Sunday.", "הדפיסו 500 עלונים, לא לפני יום ראשון."])
def test_the_lead_cant_write_over_an_edit_it_hasnt_read(staff, words):  # noqa: F811
    lead, _ = lead_for()
    thread = add(lead, "Print 100 flyers.")
    staff.patch(one(thread), {"text": words}, format="json")
    number = listed(lead)["changed"][0]["number"]
    for r in (lead.patch(one(thread), {"text": "Print 100 flyers on blue paper."}, format="json"),
              lead.patch(one(thread), {"waits_on": "the printer"}, format="json"), close(lead, thread, "Printed."),
              lead.post(f"{one(thread)}reopen/")):
        assert r.status_code == 409 and words in r.json()["error"] and str(number) in r.json()["error"]
    row = listed(lead)["threads"][0]
    assert (row["text"], row["waits_on"], row["status"], row["user_change"]) == (words, "lead", "open", "edited")
    assert add(lead, "Another.")["status"] == "open"  # only that thread waits
    confirm(lead, number)
    assert lead.patch(one(thread), {"waits_on": "the printer"}, format="json").json()["text"] == words
    assert close(lead, thread, "Printed.").status_code == 200


def test_the_lead_cant_reopen_or_close_over_the_users_closing_or_reopening(staff):  # noqa: F811
    lead, _ = lead_for()
    thread = add(lead, "Print 100 flyers.")
    close(staff, thread, "Don't print them: cancelled.")
    for r in (lead.post(f"{one(thread)}reopen/"), close(lead, thread, "Printed.")):
        assert r.status_code == 409 and "Don't print them: cancelled." in r.json()["error"]
    assert LeadThread.objects.get().ending == "Don't print them: cancelled."
    confirm(lead, listed(lead)["changed"][0]["number"])
    assert lead.post(f"{one(thread)}reopen/").status_code == 200

    close(lead, thread, "Printed.")
    staff.post(f"{one(thread)}reopen/")
    r = close(lead, thread, "Printed.")
    assert r.status_code == 409 and "Print 100 flyers." in r.json()["error"]


def test_the_users_writes_are_never_refused_for_the_leads(staff):  # noqa: F811
    lead, _ = lead_for()
    thread = add(lead, "Print 100 flyers.", "lead")
    lead.patch(one(thread), {"waits_on": "the printer"}, format="json")
    r = staff.patch(one(thread), {"text": "Print 500 flyers."}, format="json")  # the page sends only what they changed
    assert (r.json()["text"], r.json()["waits_on"]) == ("Print 500 flyers.", "the printer")
    assert staff.patch(one(thread), {"text": "Print 600 flyers."}, format="json").status_code == 200  # over their own too
    assert close(staff, thread, "").status_code == 200
    assert staff.post(f"{one(thread)}reopen/").status_code == 200


def test_what_one_lead_didnt_read_is_told_to_the_next(staff):  # noqa: F811
    first, _ = lead_for("conv-1", "lead-1")
    thread = add(first)
    close(staff, thread, "Done on the phone.")
    second, _ = lead_for("conv-2", "lead-2")
    assert second.get("/api/v1/agent/me/")[THREADS_HEADER] == "1"
    assert listed(second)["changed"][0]["ending"] == "Done on the phone."


def test_a_thread_the_user_added_and_then_edited_is_still_new_to_the_lead(staff):  # noqa: F811
    lead, _ = lead_for()
    thread = add(staff, "Call the printer.")
    staff.patch(one(thread), {"text": "Call the printer on Monday."}, format="json")
    assert [(c["change"], c["text"]) for c in listed(lead)["changed"]] == [("added", "Call the printer on Monday.")]


def test_the_users_look_isnt_the_leads(staff):  # noqa: F811
    lead_for()
    add(staff)
    number = listed(staff)["changed"][0]["number"]
    assert confirm(staff, number).status_code == 403
    assert [c["number"] for c in listed(staff)["changed"]] == [number]


# --- what it hangs on, and "may be finished" -----------------------------------------------------------------------


def test_what_it_hangs_on_is_linked_and_may_be_finished_is_only_said(project, staff):  # noqa: F811
    def issue(n, category):
        return JiraIssue.objects.create(project=project, key=f"APP-{n}", type="Task", summary=f"Issue {n}",
                                        status="Done" if category == "done" else "In Review", status_category=category)

    issue(1, "done"), issue(2, "indeterminate")
    seed, dropped = (Idea.objects.create(project=project, title=t, status=t, by="s") for t in ("seed", "dropped"))
    items = [BacklogItem.objects.create(project=project, title=t, by="s", status=st, issue_keys=keys) for t, st, keys in (
        ("New", "new", []), ("Under way", "planned", ["APP-1", "APP-2"]), ("Landed", "planned", ["APP-1"]))]
    runs = [Run.objects.create(project=project, kind="executor", issue_key=key, status="done", pr_url=url) for key, url in (
        ("APP-1", "https://github.com/o/r/pull/7"), ("APP-2", "https://github.com/o/r/pull/8"))]
    ground = Instance.objects.create(project=project, kind="playground", branch="playground/x", worktree_path="/w",
                                     checked_at=timezone.now())
    chat = Run.objects.create(project=project, kind="playground", instance=ground, status="done")
    Landing.objects.create(project=project, issue_key="APP-9", worktree_path="/w", branch="b", status="done",
                           merged=["https://github.com/o/r/pull/9"])
    slug = project.slug
    wanted = {
        "APP-1": ("/issues/APP-1", True), "APP-2": ("/issues/APP-2", False), "APP-77": ("/issues/APP-77", False),
        f"idea:{seed.pk}": (f"/projects/{slug}/ideas?idea={seed.pk}", False),
        f"idea:{dropped.pk}": (f"/projects/{slug}/ideas?idea={dropped.pk}", True),
        f"item:{items[0].pk}": (f"/projects/{slug}/backlog?item={items[0].pk}", False),
        f"item:{items[1].pk}": (f"/projects/{slug}/backlog?item={items[1].pk}", False),
        f"item:{items[2].pk}": (f"/projects/{slug}/backlog?item={items[2].pk}", True),
        f"run:{runs[0].pk}": ("/issues/APP-1", True), f"run:{runs[1].pk}": ("/issues/APP-2", False),
        f"run:{chat.pk}": (f"/projects/{slug}/playgrounds/{ground.pk}", False),
        "https://github.com/o/r/pull/7": ("https://github.com/o/r/pull/7", True),  # its run's issue is Done
        "https://github.com/o/r/pull/8": ("https://github.com/o/r/pull/8", False),
        "https://github.com/o/r/pull/9": ("https://github.com/o/r/pull/9", True),  # a landing merged it
        "https://example.org/prices": ("https://example.org/prices", False), "/settings/lead": ("/settings/lead", False),
    }
    for ref in wanted:
        add(staff, f"About {ref}", "user", ref=ref)
    rows = listed(staff)["threads"]
    assert {t["ref"]: (t["link"]["path"] or t["link"]["url"], t["may_be_finished"]) for t in rows} == wanted
    links = {t["ref"]: t["link"] for t in rows}
    assert (links["APP-1"]["title"], links["APP-1"]["state"]) == ("Issue 1", "Done")
    assert links["https://github.com/o/r/pull/9"]["label"] == "o/r#9"
    # Said, never done: every one is still open, and once closed it is no longer said.
    assert LeadThread.objects.filter(closed_at__isnull=False).count() == 0
    done = next(t for t in rows if t["ref"] == "APP-1")
    assert close(staff, done).json()["may_be_finished"] is False


def test_a_thread_outlives_what_it_hangs_on(project, staff):  # noqa: F811
    idea = Idea.objects.create(project=project, title="A map", status="seed", by="s")
    thread = add(staff, ref=f"idea:{idea.pk}")
    idea.delete()
    link = listed(staff)["threads"][0]["link"]
    assert (link["path"], link["url"], link["label"]) == ("", "", str(thread["ref"].split(":")[1]))
    # Its words still change with the reference left as it is.
    r = staff.patch(one(thread), {"text": "Ask about the map.", "ref": thread["ref"]}, format="json")
    assert r.status_code == 200 and r.json()["text"] == "Ask about the map."


def test_the_list_reads_once_per_kind_not_per_thread(project, staff, django_assert_max_num_queries):  # noqa: F811
    for n in range(20):
        JiraIssue.objects.create(project=project, key=f"APP-{n}", type="Task", summary="x", status="Done", status_category="done")
        add(staff, ref=f"APP-{n}")
    with django_assert_max_num_queries(16):
        listed(staff)


def test_a_hebrew_thread_comes_back_whole(staff):  # noqa: F811
    text = "המשתמש מחליט ביום ראשון אם הדף הישן נשאר, ואז «lead» סוגר."
    assert add(staff, text)["text"] == text and listed(staff)["threads"][0]["text"] == text


def test_the_lead_whose_seat_was_taken_meanwhile_is_refused():
    """The rights are read again under the seat's lock: a lead that ended between the two writes nothing."""
    from core import lead_threads

    _, old = lead_for("conv-1", "lead-1")
    lead_for("conv-2", "lead-2")
    with pytest.raises(lead_threads.ThreadRefused, match="isn't the live lead"):
        lead_threads.add({"text": "x", "waits_on": "user"}, by="lead-1 for s", session=old)
    assert agents.live_lead().label == "lead-2"
