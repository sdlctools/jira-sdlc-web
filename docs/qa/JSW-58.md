# QA plan: JSW-58 — A run's collapsed row shows its numbers, with a live context meter and warnings before the window fills

What a browser shows of this issue: the chips on a run's collapsed row (an issue's Executor / Reviewer tabs, the same
row on every role tab), the same chips on another station's copied run, the live line inside the panel, Settings →
Prices (each model's context window, the two warning thresholds) and the meter in the design gallery. The
`run.context_high` event, the end's reported window and the payload's fields have no screen: the Coverage table names
the tests that cover them.

## Instance

- N: 3 (`instance.sh lookup --checkout <worktree>` in the worktree)
- URLs: frontend http://i3.localhost:23008 · api http://i3.localhost:23006 (the names `./stack status --instance 3`
  prints: `web app`, `API docs`)
- Start: `./stack start --instance 3` from the worktree root. It migrates the instance's database to
  `core.0040_run_numbers`; `./stack restart api` alone doesn't.
- Login: none. Every step reads, signed out, on loopback (Settings → Prices shows its fields disabled, read only).

## Setup

From the worktree root. The first line loads the instance's own environment (its database): never print it. Everything
here writes the instance's own database only: an issue key no real issue has (`JSW-9058`), its runs, and a made-up
station `qa-pc9` (its address answers nothing).

```bash
set -a; . ~/.local/state/jsw/i3/env; set +a
cd jira-sdlc-web/backend/server && PY="$PWD/../../venv/bin/python"
cat > /tmp/jsw58-setup.py <<'PY'
from datetime import timedelta
from django.utils import timezone
from core.models import Project, Run, Station, StationRun, copy_writer
now = timezone.now()
p = Project.objects.get(jira_key="JSW")
Run.objects.filter(project=p, issue_key="JSW-9058").delete()
with copy_writer():
    StationRun.objects.filter(issue_key="JSW-9058").delete()
opus = {"input": 50, "cache_read": 960000, "cache_write_5m": 0, "cache_write_1h": 39950, "output": 34000}
ended = Run.objects.create(project=p, kind="reviewer", issue_key="JSW-9058", status="done", outcome="approved",
    model="claude-opus-5-5", effort="high", started=now - timedelta(minutes=50), finished=now - timedelta(minutes=4, seconds=30),
    cost_usd=12.16, pr_url="https://github.com/sdlctools/jira-sdlc-web/pull/62",
    prs=[{"url": "https://github.com/sdlctools/jira-sdlc-web/pull/62", "slug": "sdlctools/jira-sdlc-web", "number": 62}],
    usage={"model": "claude-opus-5-5", "turns": 61, "context": 338000, "context_window": 1000000, "totals": {"claude-opus-5-5": opus}})
live = Run.objects.create(project=p, kind="executor", issue_key="JSW-9058", status="running", model="claude-opus-5-5",
    effort="high", started=now - timedelta(minutes=12), heartbeat_at=now, last_line_at=now - timedelta(seconds=20),
    activity={"at": (now - timedelta(seconds=20)).isoformat(), "tool": "Read: the row", "turns": 42, "context": 275000,
              "model": "claude-opus-5-5", "window": 1000000, "share": 0.275, "cost_usd": 3.1})
st, _ = Station.objects.get_or_create(name="qa-pc9", defaults={"url": "http://127.0.0.1:9", "paired_at": now})
with copy_writer():
    StationRun.objects.create(station=st, origin_id=900, kind="executor", issue_key="JSW-9058", status="done",
        model="claude-sonnet-5-5", effort="medium", cost_usd=4.0, own_cost_usd=1.5, pr_url="https://github.com/o/r/pull/3",
        created=now - timedelta(hours=2), started=now - timedelta(hours=2), finished=now - timedelta(hours=1, minutes=50),
        copied_at=now, summary=None, activity={})
print(f"live={live.pk} ended={ended.pk}")
PY
# Sets the live run's context (QA_CONTEXT tokens; QA_WINDOW tokens, or "none" for an unknown window), as a beat would.
cat > /tmp/jsw58-context.py <<'PY'
import os
from core.models import Run
run = Run.objects.get(pk=int(os.environ["QA_LIVE"]))
context, window = int(os.environ["QA_CONTEXT"]), os.environ.get("QA_WINDOW", "1000000")
window = None if window == "none" else int(window)
Run.objects.filter(pk=run.pk).update(activity={**run.activity, "context": context, "window": window,
                                              "share": round(context / window, 4) if window else None})
PY
"$PY" manage.py shell < /tmp/jsw58-setup.py 2>/dev/null | tail -1
```

1. It prints `live=<L> ended=<E>`. Keep `<L>` and `<E>`: the steps name the runs by them.
2. Keep the live run alive for the steps (`core.liveness` ends a running run after 45 s without a heartbeat): in the
   same shell, `(for i in $(seq 1 180); do QA_LIVE=<L> "$PY" manage.py shell -c 'import os; from django.utils import timezone; from core.models import Run; Run.objects.filter(pk=int(os.environ["QA_LIVE"]), status="running").update(heartbeat_at=timezone.now())' >/dev/null 2>&1; sleep 10; done) &`
   It beats every 10 s for 30 minutes and prints nothing.

## Steps

Keep the Setup shell open: steps 7, 8, 9 and 10 run a command in it.

| # | Do | Expect | Evidence | Touches |
| -- | -- | -- | -- | -- |
| 1 | open http://i3.localhost:23008/issues/JSW-9058 and click the "Executor" tab | a row "Run <L>" with the badge "Running" and "1 of 1 · latest"; under its date, one line of chips: "Profile claude-opus-5-5 · high", "Running <m>m <s>s" (about 12 minutes), "Turns 42", a meter "Context 275K / 1M" with a short grey bar, "Cost so far $3.10", "Last Read · <n>s ago" (or "<n>m ago"), "Station <this station's name>" | screenshot, console | `jira-sdlc-web/frontend/src/views/shared/RunNumbers.tsx`, `jira-sdlc-web/frontend/src/views/issues/IssueMain.tsx`, `jira-sdlc-web/frontend/src/design-system/components/lists/ExpandableRow/**` |
| 2 | hover the meter "Context 275K / 1M" | its tooltip reads "275,000 of 1,000,000 tokens (28%). Warns at 70%, high at 85%."; the chip's border is grey | screenshot | `jira-sdlc-web/frontend/src/design-system/components/charts/MeterChip/**` |
| 3 | wait 5 seconds, read the "Running" chip again | its minutes and seconds went up (it ticks) | screenshot | `jira-sdlc-web/frontend/src/views/shared/RunNumbers.tsx` |
| 4 | read the open panel under the row (the run's live line, under "Running…") | the line reads "Last line <time> · Read: the row · 42 turns · context 275K / 1M (28%) · $3.10 so far" | screenshot | `jira-sdlc-web/frontend/src/views/projects/RunActivity.tsx` |
| 5 | scroll to "On other stations", the row "Run 900 on qa-pc9" | its station badge reads "qa-pc9" or "qa-pc9 · stale" (the made-up station answers nothing: either is right); its chips: "Profile claude-sonnet-5-5 · medium", "Took 10m 0s", "Turns —", "Tokens —", "Cost $1.50 (session $4.00)", "PRs" with a link "o/r#3"; no chip shows "0" or "$0.00"; hovering the dash in "Turns —" shows the tooltip "not measured" | screenshot | `jira-sdlc-web/frontend/src/views/shared/StationRuns.tsx`, `jira-sdlc-web/frontend/src/views/shared/runNumbers.ts` |
| 6 | click the "Reviewer" tab | the row "Run <E>" with "Finished"; its chips: "Profile claude-opus-5-5 · high", "Approved", "Took 45m 30s", "Turns 61", "Tokens 1M in · 34K out · 96% cached", "Cost $12.16", "PRs" with a link "sdlctools/jira-sdlc-web#62" whose address is https://github.com/sdlctools/jira-sdlc-web/pull/62 | screenshot | `jira-sdlc-web/frontend/src/views/shared/RunNumbers.tsx`, `jira-sdlc-web/backend/server/core/run_costs.py`, `jira-sdlc-web/backend/server/core/setup_runs.py` |
| 7 | in the Setup shell: `QA_LIVE=<L> QA_CONTEXT=720000 "$PY" manage.py shell < /tmp/jsw58-context.py`; then reload the page and click "Executor" | the meter reads "Context 720K / 1M"; its bar and border are amber (the theme's warning colour); its tooltip says "(72%)" | screenshot | `jira-sdlc-web/frontend/src/design-system/components/charts/MeterChip/**` |
| 8 | in the Setup shell: `QA_LIVE=<L> QA_CONTEXT=900000 "$PY" manage.py shell < /tmp/jsw58-context.py`; reload, click "Executor" | the meter reads "Context 900K / 1M"; its bar and border are red (the theme's error colour); its tooltip says "(90%)" | screenshot | `jira-sdlc-web/frontend/src/design-system/components/charts/MeterChip/**` |
| 9 | in the Setup shell: `QA_LIVE=<L> QA_CONTEXT=275000 QA_WINDOW=none "$PY" manage.py shell < /tmp/jsw58-context.py`; reload, click "Executor" | the context chip reads "Context 275K · window unknown", with no bar and no "%" anywhere in it; the panel's live line says "context 275K, window unknown" | screenshot | `jira-sdlc-web/frontend/src/views/shared/RunNumbers.tsx`, `jira-sdlc-web/frontend/src/views/projects/RunActivity.tsx` |
| 10 | in the Setup shell: `QA_LIVE=<L> QA_CONTEXT=275000 "$PY" manage.py shell < /tmp/jsw58-context.py`; then open http://i3.localhost:23008/he/issues/JSW-9058 and click the tab "המבצע" | the page is right to left; the row's chips run from the right: "פרופיל claude-opus-5-5 · high", "רצה <m>m <s>s", "סבבים 42", the meter "הקשר 275K / 1M", "עלות עד כה $3.10"; the numbers read left to right | screenshot | `jira-sdlc-web/frontend/src/locales/he.ts`, `jira-sdlc-web/frontend/src/views/shared/RunNumbers.tsx` |
| 11 | resize the window to 600 px wide, open http://i3.localhost:23008/issues/JSW-9058, click "Executor" | the row's chips wrap onto two or more lines inside the row; none is cut off or overflows the row's border | screenshot | `jira-sdlc-web/frontend/src/design-system/components/lists/ExpandableRow/**` |
| 12 | at full width, open http://i3.localhost:23008/settings/prices | each model's row has a field "Context window (tokens)": "1000000" for claude-opus-5-5, empty for claude-sonnet-5-5; under the rows the line "Context window: a model's, in tokens, which a live run's meter reads. Empty: unknown, and the meter shows the tokens only."; a section "Context warnings" with "Warn at (% of the window)" 70 ("Below the high one. Default 70%.") and "High at (% of the window)" 85 ("Below 100. Default 85%.") | screenshot | `jira-sdlc-web/frontend/src/views/settings/PricesTab.tsx`, `jira-sdlc-web/backend/server/core/run_costs.py` |
| 13 | open http://i3.localhost:23008/dev/design, open "Charts" in the menu, click "MeterChip" | the page "Base / Charts / MeterChip" shows three demos: three meters "910K / 1M" (red), "720K / 1M" (amber), "275K / 1M" (grey); one "300K · חלון לא ידוע" with no bar; one with the caption "Context" | screenshot | `jira-sdlc-web/frontend/src/design-system/components/charts/MeterChip/**` |

## Coverage

| Done when | Steps |
| -- | -- |
| A model's context window is kept with its prices: ModelPrice gains a nullable window, edited on Settings → Prices | 12; the save: `core/tests/test_run_numbers.py` `test_staff_set_each_models_window_and_the_warnings_thresholds`, `PricesTab.test.tsx` |
| A run's end keeps the window Claude Code reported; a run's window is the reported one once it ended, else its model's row ([1m] stripped), else unknown | 6 (an ended run's numbers); none in a browser for the source: covered by `test_run_numbers.py` (`test_the_reported_window_is_the_models_entry_in_the_final_result`, `test_a_runs_window_is_the_reported_one_once_it_ended_else_its_models_else_unknown`, `test_a_run_warns_live_and_its_end_keeps_the_reported_window`) |
| The live activity carries the window and the share; an unknown window shows the tokens with "window unknown", never a made-up percentage | 1, 2, 9 |
| Warnings: run.context_high at 70% then 85%, once per level per run, never hidden, kept on the run; thresholds on CostSetting, staff-set, validated; documented in docs/events.md | 12 (the thresholds' fields); none in a browser for the event: covered by `test_run_numbers.py` (`test_context_high_is_emitted_once_per_level_and_never_twice_after_a_restart`, `test_a_jump_past_both_levels_warns_high_only_and_an_unknown_window_never_warns`, `test_context_high_is_never_hidden_like_the_activity`, the thresholds' validation) and `conftest.py`'s events.md check |
| The collapsed row on every role tab shows compact chips on one line that wrap; while live: profile, elapsed (ticking), turns, the context meter coloured by its share with the exact numbers in its tooltip, cost so far, last activity, station | 1, 2, 3, 7, 8, 11 |
| Once ended: outcome, duration, turns, tokens in and out with the cache share, own cost (and the session's for a revision), the PRs as links; a queued run shows its profile and a scheduled resume's time | 5, 6; the queued row: `RunNumbers.test.tsx` "shows a live run without activity yet as unmeasured, and a queued resume's time" |
| A number the profilers couldn't measure shows as unmeasured (a dash titled "not measured"), never 0 | 5; `RunNumbers.test.tsx` "shows what wasn't measured as a dash titled not measured, never 0" |
| Other stations' rows show the same chips from what their copies carry; the rest unmeasured | 5 |
| The expanded panel's live line shows the context out of the window and its share | 4, 9 |
| UI rules: the design system (MeterChip, ExpandableRow's figures, gallery and doc), en.ts and he.ts, RTL, numbers dir="ltr", theme colours | 10, 11, 13; `locales.test.ts`, the conventions tests |
| Tests: pytest -q, yarn test:run, yarn lint, yarn build pass | none in a browser: the run report's test results |
