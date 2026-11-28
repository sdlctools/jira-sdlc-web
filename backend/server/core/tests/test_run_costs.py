"""JSW-38: what a run cost, and what a follow-up would (``core.run_costs``; ``backlog/cache-resume-vs-fresh.md``)."""

import json
from datetime import datetime, timedelta, timezone as tz

import pytest
from rest_framework.test import APIClient

from core import run_costs
from core.models import Event, ModelPrice, Run
from core.setup_runs import payload, queue_executor, queue_revision
from core.tests.test_executor_runs import instance  # noqa: F401 - fixtures
from core.tests.test_setup_runs import project, staff  # noqa: F401 - fixtures

OPUS = {"input": 4.0, "cache_read": 0.2, "cache_write_5m": 5.0, "cache_write_1h": 8.0, "output": 20.0}


def _message(mid, *, read=0, write=0, out=10, inp=2, at="2026-11-28T11:00:00.000Z", model="claude-opus-5-5", **extra):
    return {"type": "assistant", "timestamp": at, **extra, "message": {
        "id": mid, "model": model, "content": [], "usage": {
            "input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": write,
            "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": write}, "output_tokens": out}}}


def _stream(path, events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


def test_a_runs_usage_is_its_main_sessions_requests_once_each(tmp_path):
    stream = _stream(tmp_path / "s.jsonl", [
        {"type": "system", "subtype": "init"},
        _message("m1", read=15_000, write=32_000, out=5, at="2026-11-28T11:00:00.000Z"),
        _message("m1", read=15_000, write=32_000, out=400, at="2026-11-28T11:00:01.000Z"),  # the same request again
        _message("sub", read=999_999, parent_tool_use_id="toolu_agent"),  # a sub-agent's: not the session's
        _message("m2", read=47_000, write=1_000, out=300, at="2026-11-28T11:02:00.000Z"),
        {"type": "result", "total_cost_usd": 0.5},
    ])
    usage = run_costs.read_usage(stream, None)
    assert (usage["model"], usage["turns"]) == ("claude-opus-5-5", 2)
    assert usage["first"] == {"input": 2, "cache_read": 15_000, "cache_write_5m": 0, "cache_write_1h": 32_000, "output": 400}
    assert usage["context"] == 2 + 47_000 + 1_000
    assert usage["totals"]["claude-opus-5-5"]["output"] == 700
    assert (usage["last_request_at"], usage["last_request_source"]) == ("2026-11-28T11:02:00+00:00", "stream")
    # A stream without timestamps: the run's end, and it says so.
    bare = _stream(tmp_path / "b.jsonl", [{k: v for k, v in _message("m1", read=5).items() if k != "timestamp"}])
    ended = datetime(2026, 11, 28, 12, 0, tzinfo=tz.utc)
    assert run_costs.read_usage(bare, ended)["last_request_source"] == "finished"
    assert run_costs.read_usage(tmp_path / "none.jsonl", ended) == {"unread": "no stream"}
    assert run_costs.read_usage(_stream(tmp_path / "e.jsonl", [{"type": "result"}]), ended) == {
        "unread": "no requests in the stream"}


def test_the_estimates_follow_the_arithmetic():
    # A 190K session on Opus 5.5: §2b's table reads $0.04 warm and $1.52 cold for its first request.
    usage = {"model": "claude-opus-5-5", "context": 190_000, "turns": 10, "last": {"input": 5_000},
             "totals": {"claude-opus-5-5": {"cache_write_5m": 0, "cache_write_1h": 7_500, "output": 7_000}}}
    est = run_costs.estimates(usage, OPUS)
    assert est["resume"]["first_warm"] == pytest.approx(0.038)
    assert est["resume"]["first_cold"] == pytest.approx(1.52)  # the size already holds the last request's input
    assert est["resume"]["per_turn"] == pytest.approx(0.038 + 750 * 8e-6 + 700 * 20e-6)
    assert est["fresh"]["first"] == pytest.approx(0.259)  # §4: ~$0.26 (32K written, 15K read)
    per_turn = 48_000 * 0.2e-6 + 1_100 * 8e-6 + 400 * 20e-6
    assert (est["fresh"]["per_turn"], est["fresh"]["rediscovery"]) == (pytest.approx(per_turn), pytest.approx(8 * per_turn))
    assert run_costs.cost({"output": 1_000_000}, OPUS) == 20.0 and run_costs.cost({"output": 1}, None) is None


@pytest.mark.django_db
def test_prices_are_seeded_and_a_model_without_them_has_no_cost():
    prices = run_costs.all_prices()
    assert sorted(prices) == ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5"]
    assert prices["claude-opus-5-5"] == OPUS
    assert run_costs.price_of("claude-opus-5-5[1m]") == OPUS
    tokens = {"totals": {"claude-opus-5-5": {"output": 1_000_000}, "claude-haiku-9": {"output": 5}}}
    assert run_costs.tokens_cost(tokens) is None  # unmeasured is not zero
    assert run_costs.tokens_cost({"totals": {"claude-opus-5-5": {"output": 1_000_000}}}) == 20.0


@pytest.mark.django_db
def test_a_revisions_own_cost_is_its_total_less_the_run_it_resumed(project, instance, settings, tmp_path):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    first = queue_executor(instance, by="s")
    Run.objects.filter(pk=first.pk).update(status="done", session_id="sess", cost_usd=9.69,
                                           finished=datetime(2026, 11, 28, 11, 0, tzinfo=tz.utc),
                                           usage={"model": "claude-opus-5-5", "context": 250_000, "turns": 40})
    first.refresh_from_db()
    revision = queue_revision(first, by="s", note="fix it")
    Run.objects.filter(pk=revision.pk).update(status="done", cost_usd=12.16, finished=datetime(2026, 11, 28, 11, 30, tzinfo=tz.utc),
                                              usage={"model": "claude-opus-5-5", "turns": 5, "context": 260_000,
                                                     "first": {"cache_read": 13_000}})
    revision.refresh_from_db()
    shown = payload(revision)
    assert shown["own_cost_usd"] == pytest.approx(2.47) and shown["session_cost_usd"] == 12.16
    assert shown["cache_missed"] is True  # read 13K of a 250K session
    Run.objects.filter(pk=revision.pk).update(usage={**revision.usage, "first": {"cache_read": 240_000}})
    revision.refresh_from_db()
    assert run_costs.cache_missed(revision) is False
    # The revised run's cost unknown: the own share is unknown too, never the total.
    Run.objects.filter(pk=first.pk).update(cost_usd=None)
    revision.refresh_from_db()
    assert run_costs.own_cost(revision) is None
    first.refresh_from_db()
    assert run_costs.own_cost(first) is None and payload(first)["cache_missed"] is None


@pytest.mark.django_db
def test_a_finished_run_offers_resume_or_fresh_with_the_caches_countdown(project, instance, settings, tmp_path):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    run = queue_executor(instance, by="s")
    assert payload(run)["followup"] is None  # queued: nothing to follow up yet
    _stream(tmp_path / "data" / "runs" / f"setup-{run.pk}" / "stream.jsonl", [
        _message("m1", read=15_000, write=32_000, at="2026-11-28T10:00:00.000Z"),
        _message("m2", read=180_000, write=10_000, at="2026-11-28T10:20:00.000Z")])
    Run.objects.filter(pk=run.pk).update(status="done", session_id="sess", finished=datetime(2026, 11, 28, 10, 21, tzinfo=tz.utc))
    run.refresh_from_db()
    follow = payload(run)["followup"]  # a run from before is read the first time
    assert Run.objects.get(pk=run.pk).usage["turns"] == 2
    assert (follow["measured"], follow["priced"], follow["context"], follow["model"]) == (True, True, 190_002, "claude-opus-5-5")
    assert follow["warm_until"] == "2026-11-28T11:20:00+00:00" and follow["window_k_usd"] is None
    assert follow["resume_limits"] == {"short": 200_000, "long": 100_000}  # today's values, by default
    assert follow["estimates"]["resume"]["first_warm"] == pytest.approx(190_002 * 0.2e-6)
    ModelPrice.objects.all().delete()
    unpriced = payload(run)["followup"]
    assert (unpriced["priced"], unpriced["estimates"]) == (False, None)
    reviewer = queue_executor(instance, by="s", kind="reviewer")
    assert payload(reviewer)["followup"] is None
    Run.objects.filter(pk=reviewer.pk).update(status="done", session_id="r", finished=datetime(2026, 11, 28, tzinfo=tz.utc))
    reviewer.refresh_from_db()
    assert payload(reviewer)["followup"]["measured"] is False  # no stream: said, not guessed


@pytest.mark.django_db
def test_staff_edit_the_prices_and_k(staff):  # noqa: F811
    seen = APIClient().get("/api/v1/prices/").json()
    assert [m["model"] for m in seen["models"]] == ["claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5"]
    assert seen["window_k_usd"] is None
    row = {"model": "claude-opus-5-5", **OPUS}
    assert APIClient().put("/api/v1/prices/", {"models": [row]}, format="json").status_code == 403
    for body, why in [({"models": [{**row, "input": -1}]}, "between 0"), ({"models": [{**row, "output": "x"}]}, "a number"),
                      ({"models": [row, row]}, "twice"), ({"models": [{**row, "model": "a b"}]}, "a model's name"),
                      ({"models": [row], "window_k_usd": 0}, "more than 0"), ({}, "send")]:
        r = staff.put("/api/v1/prices/", body, format="json")
        assert r.status_code == 400 and why in r.json()["error"], (body, r.json())
    r = staff.put("/api/v1/prices/", {"models": [row, {**row, "model": "claude-haiku-5-5", "input": 0.1}],
                                      "window_k_usd": 0.1}, format="json")
    assert r.status_code == 200 and r.json()["window_k_usd"] == 0.1
    assert sorted(run_costs.all_prices()) == ["claude-haiku-5-5", "claude-opus-5-5"]  # the table as saved
    assert run_costs.window_k() == 0.1 and Event.objects.filter(type="prices.set").count() == 1
    assert staff.put("/api/v1/prices/", {"models": [row], "window_k_usd": None}, format="json").json()["window_k_usd"] is None


def test_the_cache_is_warm_for_an_hour():
    assert run_costs.WARM_FOR == timedelta(minutes=60)


@pytest.mark.django_db
def test_staff_set_the_badges_session_sizes_beside_k(staff):  # noqa: F811
    seen = APIClient().get("/api/v1/prices/").json()
    assert (seen["resume_short_max_tokens"], seen["resume_long_max_tokens"]) == (200_000, 100_000)
    assert seen["resume_defaults"] == {"short": 200_000, "long": 100_000}
    models = seen["models"]
    for body, why in [({"resume_short_max_tokens": 150_000.5}, "whole number"), ({"resume_short_max_tokens": 10}, "between 1,000"),
                      ({"resume_long_max_tokens": "x"}, "whole number"), ({"resume_long_max_tokens": True}, "whole number"),
                      ({"resume_short_max_tokens": 300_000, "resume_long_max_tokens": 400_000}, "can't be larger")]:
        r = staff.put("/api/v1/prices/", {"models": models, **body}, format="json")
        assert r.status_code == 400 and why in r.json()["error"], (body, r.json())
    r = staff.put("/api/v1/prices/", {"models": models, "resume_short_max_tokens": 500_000, "resume_long_max_tokens": 250_000},
                  format="json")
    assert r.status_code == 200 and (r.json()["resume_short_max_tokens"], r.json()["resume_long_max_tokens"]) == (500_000, 250_000)
    assert run_costs.resume_limits() == {"short": 500_000, "long": 250_000}
    kept = staff.put("/api/v1/prices/", {"models": models, "window_k_usd": 0.7}, format="json").json()
    assert (kept["resume_short_max_tokens"], kept["window_k_usd"]) == (500_000, 0.7)  # left out: kept
