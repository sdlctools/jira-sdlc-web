"""JSW-58: a run's numbers for its row: the context window (its model's row, else what its end reported), the live
share and its warnings (``run.context_high``, once per level), an ended run's summary, and the thresholds' settings.

The fake streams are synthetic: the fields a real Opus 5.5 run's final result carries (``modelUsage.<model>.
contextWindow`` 1,000,000), no transcript text.
"""

import json
import sys
from datetime import datetime, timezone as tz

import pytest
from django.db import transaction
from rest_framework.test import APIClient

from core import events, run_activity, run_costs, setup_runs
from core.models import Event, ModelPrice, Run, StationRun
from core.run_activity import Tail
from core.setup_runs import payload, queue_run, run_setup
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures

FAKE = r'''#!PYTHON
import json, os, sys, time
open(os.environ["FAKE_ARGS"], "w").write(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read()}))
def say(event):
    print(json.dumps(event), flush=True)
say({"type": "system", "subtype": "init", "session_id": sys.argv[sys.argv.index("--session-id") + 1]})
for i, read in enumerate((700, 820, 880)):  # of a 1,000-token window, whose runs wrap up at 900: 78%, 91%, 98% of it
    say({"type": "assistant", "message": {"id": f"m{i}", "model": "claude-test[1m]", "content": [],
         "usage": {"input_tokens": 0, "cache_read_input_tokens": read, "output_tokens": 5}}})
    time.sleep(0.5)
say({"type": "result", "subtype": "success", "is_error": False, "result": "SURVEY NOT WRITTEN: a fake run",
     "total_cost_usd": 0.2, "modelUsage": {"claude-test[1m]": {"contextWindow": 2000, "canonicalModel": "claude-test"}}})
'''


@pytest.fixture
def fake(tmp_path, fake_claude):  # noqa: F811
    script = tmp_path / "claude"
    script.write_text(FAKE.replace("#!PYTHON", "#!" + sys.executable))
    script.chmod(0o755)
    return fake_claude


def _price(model="claude-test", window=1000):
    return ModelPrice.objects.create(model=model, input=1, cache_read=1, cache_write_5m=1, cache_write_1h=1, output=1,
                                     context_window=window)


# --- the window ------------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_a_models_window_is_kept_with_its_prices_and_matched_as_its_prices_are():
    assert run_costs.all_windows() == {"claude-opus-5-5": 1_000_000}  # the one measured window, seeded
    assert run_costs.model_window("claude-opus-5-5[1m]") == 1_000_000  # the suffix stripped, as price_of does
    assert run_costs.model_window("claude-sonnet-5-5") is None  # priced, window unknown: never made up
    assert run_costs.model_window("claude-unknown-1") is None and run_costs.model_window("") is None


def test_the_reported_window_is_the_models_entry_in_the_final_result():
    final = {"modelUsage": {"claude-haiku-5-5": {"contextWindow": 200_000},
                            "claude-opus-5-5[1m]": {"contextWindow": 1_000_000, "canonicalModel": "claude-opus-5-5"}}}
    assert run_costs.reported_window(final, "claude-opus-5-5[1m]") == 1_000_000
    assert run_costs.reported_window(final, "claude-opus-5-5") == 1_000_000  # by its canonical name
    assert run_costs.reported_window(final, "claude-haiku-5-5") == 200_000
    assert run_costs.reported_window(final, "claude-fable-5-2") is None  # several entries, none its own
    assert run_costs.reported_window({"modelUsage": {"x": {"contextWindow": 5000}}}, "") == 5000  # the only one
    for bad in (None, {}, {"modelUsage": []}, {"modelUsage": {"x": {"contextWindow": "big"}}},
                {"modelUsage": {"x": {"contextWindow": True}}}, {"modelUsage": {"x": {}}}):
        assert run_costs.reported_window(bad, "x") is None


@pytest.mark.django_db
def test_a_runs_window_is_the_reported_one_once_it_ended_else_its_models_else_unknown(project):  # noqa: F811
    _price(window=1000)
    live = Run.objects.create(project=project, kind="executor", status="running", activity={"model": "claude-test"})
    assert run_costs.window_of(live) == {"window": 1000, "source": "model"}
    live.activity = {"model": "claude-other"}
    assert run_costs.window_of(live) == {"window": None, "source": ""}
    ended = Run.objects.create(project=project, kind="executor", status="done", finished=datetime(2026, 11, 30, tzinfo=tz.utc),
                               usage={"model": "claude-test", "context": 500, "turns": 3, "context_window": 2000})
    assert run_costs.window_of(ended) == {"window": 2000, "source": "reported"}
    ended.usage = {"model": "claude-test", "context": 500}  # a run from before: its model's row
    assert run_costs.window_of(ended) == {"window": 1000, "source": "model"}


# --- live: the share and its warnings ---------------------------------------------------------------------------------


def _assistant(f, mid, read, model="claude-test"):
    f.write(json.dumps({"type": "assistant", "message": {"id": mid, "model": model, "content": [],
                                                         "usage": {"cache_read_input_tokens": read}}}) + "\n")
    f.flush()


@pytest.mark.django_db
def test_the_live_activity_carries_the_window_and_the_share(project, tmp_path):  # noqa: F811
    _price(window=1000)
    tail = Tail(tmp_path / "stream.jsonl")
    with open(tail.path, "w") as f:
        _assistant(f, "a", 275)
        tail.read()
        shown = tail.activity()
        assert (shown["model"], shown["context"], shown["window"], shown["share"]) == ("claude-test", 275, 1000, 0.275)
        _assistant(f, "b", 300, model="claude-mystery")
        tail.read()
        shown = tail.activity()  # a window unknown: the tokens, never a percentage
        assert (shown["context"], shown["window"], shown["share"]) == (300, None, None)


@pytest.mark.django_db
def test_context_high_is_emitted_once_per_level_and_never_twice_after_a_restart(project, tmp_path):  # noqa: F811
    _price(window=1000)
    run = Run.objects.create(project=project, kind="executor", issue_key="APP-1", status="running")
    path = tmp_path / "stream.jsonl"
    with open(path, "w") as f:
        tail = Tail(path)
        tail.tokens = 900_000  # the default: 900 of this window
        for mid, read in (("a", 600), ("b", 810), ("c", 850)):
            _assistant(f, mid, read)
            tail.update(run)
        warned = list(Event.objects.filter(type="run.context_high").values_list("payload", flat=True))
        assert warned == [{"key": "APP-1", "level": "warn", "threshold": 90, "context": 810, "window": 1000, "share": 0.81,
                           "limit": 900}]
        restarted = Tail(path)  # a new heartbeat reads the stream again from the start
        restarted.tokens = 900_000
        restarted.update(run)
        assert Event.objects.filter(type="run.context_high").count() == 1
        _assistant(f, "d", 873)
        restarted.update(run)
        _assistant(f, "e", 890)
        restarted.update(run)
    levels = list(Event.objects.filter(type="run.context_high").values_list("payload__level", flat=True))
    assert levels == ["warn", "high"]
    run.refresh_from_db()
    assert run.context_warned == "high" and payload(run)["context_warned"] == "high"


@pytest.mark.django_db
def test_a_jump_past_both_levels_warns_high_only_and_one_with_no_limit_never_warns(project):  # noqa: F811
    run = Run.objects.create(project=project, kind="survey", status="running")
    with transaction.atomic():
        assert run_activity.warn_context(run, {"context": 99, "window": 100, "limit": None}) == ""
        assert run_activity.warn_context(run, {"context": 98, "window": None, "limit": 100}) == "high"  # window unknown
        assert run_activity.warn_context(run, {"context": 92, "window": None, "limit": 100}) == ""  # below what was said
    assert list(Event.objects.values_list("type", "payload__level")) == [("setup_run.context_high", "high")]


@pytest.mark.django_db
def test_context_high_is_never_hidden_like_the_activity(project):  # noqa: F811
    run = Run.objects.create(project=project, kind="executor", status="running")
    with transaction.atomic():
        events.emit("run.activity", run, {"tool": "Bash"})
        events.emit("run.context_high", run, {"level": "warn"})
    assert list(events.filtered({"types": "run.*"}).values_list("type", flat=True)) == ["run.context_high"]  # jsw wait's


@pytest.mark.django_db
def test_a_run_warns_live_and_its_end_keeps_the_reported_window(project, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(setup_runs, "HEARTBEAT_S", 0.2)
    _price(window=1000)
    run = queue_run(project, "survey", by="s")
    run_setup(run.pk)
    run.refresh_from_db()
    levels = list(Event.objects.filter(type="setup_run.context_high").values_list("payload__level", flat=True))
    assert levels and levels[-1] == "high" and len(levels) == len(set(levels))  # each level at most once
    assert run.usage["context_window"] == 2000  # what Claude Code reported, kept on its usage
    shown = payload(run)
    assert shown["summary"]["window"] == 2000 and shown["summary"]["window_source"] == "reported"
    assert shown["summary"]["share"] == 0.44  # 880 of 2,000


# --- the payload's summary ---------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_an_ended_runs_payload_summarises_its_usage_and_a_live_ones_doesnt(project, settings, tmp_path):  # noqa: F811
    settings.JSW_DATA_ROOT = tmp_path / "data"
    _price(window=1000)
    totals = {"claude-test": {"input": 10, "cache_read": 600, "cache_write_5m": 0, "cache_write_1h": 90, "output": 40}}
    ended = Run.objects.create(project=project, kind="executor", status="done", finished=datetime(2026, 11, 30, tzinfo=tz.utc),
                               usage={"model": "claude-test", "turns": 4, "context": 700, "totals": totals})
    shown = payload(ended)
    assert shown["summary"] == {"turns": 4, "context": 700, "window": 1000, "window_source": "model", "share": 0.7,
                                "totals": totals}
    assert shown["context_levels"] == {"warn": 90, "high": 97} and shown["station"]
    live = Run.objects.create(project=project, kind="executor", status="running")
    assert payload(live)["summary"] is None
    # A run whose stream held no request is unmeasured: no summary, never zeros.
    unread = Run.objects.create(project=project, kind="executor", status="failed", finished=datetime(2026, 11, 30, tzinfo=tz.utc))
    assert payload(unread)["summary"] is None
    assert set(setup_runs.detail(ended)) >= {"summary", "usage", "prs"}
    Run.objects.filter(pk=ended.pk).update(prs=[{"url": "https://github.com/o/r/pull/7", "slug": "o/r", "number": 7}])
    ended.refresh_from_db()
    assert payload(ended)["prs"] == [{"url": "https://github.com/o/r/pull/7", "slug": "o/r", "number": 7}]


@pytest.mark.django_db
def test_a_station_copy_keeps_the_summary_its_station_gave(project):  # noqa: F811
    from core.station_sync import copy_fields

    fields = copy_fields({"kind": "executor", "status": "done", "summary": {"turns": 3, "context": 9}}, "app")
    assert fields["summary"] == {"turns": 3, "context": 9}
    assert copy_fields({"kind": "executor", "status": "done", "summary": "junk"}, "app")["summary"] is None
    assert copy_fields({"kind": "executor", "status": "done"}, "app")["summary"] is None  # an older station: none
    assert "summary" in {f.name for f in StationRun._meta.get_fields()}


# --- the settings ----------------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_staff_set_each_models_window_and_the_warnings_thresholds(staff):  # noqa: F811
    seen = APIClient().get("/api/v1/prices/").json()
    assert (seen["context_warn_pct"], seen["context_high_pct"]) == (90, 97)
    assert seen["context_defaults"] == {"warn": 90, "high": 97}
    assert {m["model"]: m["context_window"] for m in seen["models"]}["claude-opus-5-5"] == 1_000_000
    models = seen["models"]
    for body, why in [({"context_warn_pct": 0}, "between 1 and 99"), ({"context_high_pct": 100}, "between 1 and 99"),
                      ({"context_warn_pct": 70.5}, "whole percent"), ({"context_high_pct": "x"}, "whole percent"),
                      ({"context_warn_pct": True}, "whole percent"),
                      ({"context_warn_pct": 85, "context_high_pct": 85}, "below the high one"),
                      ({"context_warn_pct": 97}, "below the high one"),
                      ({"models": [{**models[0], "context_window": 10}]}, "between 1,000"),
                      ({"models": [{**models[0], "context_window": 1.5e3 + 0.5}]}, "whole number"),
                      ({"models": [{**models[0], "context_window": "big"}]}, "whole number")]:
        r = staff.put("/api/v1/prices/", {"models": models, **body}, format="json")
        assert r.status_code == 400 and why in r.json()["error"], (body, r.json())
    edited = [{**m, "context_window": 200_000 if m["model"] == "claude-sonnet-5-5" else m["context_window"]} for m in models]
    r = staff.put("/api/v1/prices/", {"models": edited, "context_warn_pct": 60, "context_high_pct": 80}, format="json")
    assert r.status_code == 200, r.json()
    assert run_costs.context_levels() == {"warn": 60, "high": 80}
    assert run_costs.all_windows() == {"claude-opus-5-5": 1_000_000, "claude-sonnet-5-5": 200_000}
    blank = [{**m, "context_window": ""} for m in edited]  # emptied: unknown again
    kept = staff.put("/api/v1/prices/", {"models": blank, "window_k_usd": 0.7}, format="json").json()
    assert run_costs.all_windows() == {} and (kept["context_warn_pct"], kept["context_high_pct"]) == (60, 80)  # left out: kept
    assert Event.objects.filter(type="prices.set").last().payload["context_high_pct"] == 80
