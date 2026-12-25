"""What a run cost, and what a follow-up would: resume its session or start fresh (JSW-38).

The design is ``backlog/cache-resume-vs-fresh.md`` (§2 prices, §2b K, §3 the arithmetic, §4 the measurements, §7 the
decision, §8 the panel). Every figure is **API-equivalent**: what the tokens would cost at the prices on Settings →
Prices (``ModelPrice``), an estimate that bills and limits nothing. A model without prices has no estimate, never $0.

**Read once at a run's end** (``read_usage``, into ``Run.usage``) from its ``stream.jsonl``: the main session's
requests (assistant messages, once per message id; a sub-agent's are left out), their model, the turn count, the first
and the last request's usage, the session's size (the last request's input + cache read + cache write), each model's
totals, and the last request's time: the timestamp the stream gives its message, else the run's ``finished``
(``last_request_source`` says which). A run from before is read the first time its panel asks (``usage_of``).

**A revision's own cost** (``own_cost``): Claude Code reports a resumed session's running total, so a revision's own
share is its ``cost_usd`` minus the revised run's (run 128 resuming run 126: $12.16 − $9.69 ≈ $2.47); the revised run's
unknown → unknown (null), never the total. **A cache miss** (``cache_missed``): a revision whose first request read
less than half its session from the cache (run 60 read 13K of ~250K).

**A follow-up** (``followup``): resuming warm costs the session × the cache-read price on its first request, cold the
session × the 1-hour write price; then each turn reads the context again and writes and outputs what this run's turns
did on average. A fresh run starts at the skill's measured first request (~32K written, ~15K read) and ~8 turns of
rediscovery from ~48K. The cache stays warm ``WARM_FOR`` after the last request; the badge is the panel's (§7).

**A run's context window** (JSW-58, ``window_of``): once it ended, the window Claude Code reported in its final result
(``modelUsage.<model>.contextWindow``, kept as ``Run.usage.context_window`` by ``reported_window``); else its model's
row on Settings → Prices (``ModelPrice.context_window``, matched as ``price_of`` matches prices); else unknown (null),
never a made-up size. ``share`` is the context out of it. ``summary`` is an ended run's numbers for its row: turns,
the session's size, the window, and each model's token totals.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from .events import emit
from .models import CostSetting, ModelPrice, Run

WARM_FOR = timedelta(minutes=60)  # Claude Code writes its cache with the 1-hour TTL (§1, measured on runs 118, 120)
MISS_SHARE = 0.5
FIELDS = ("input", "cache_read", "cache_write_5m", "cache_write_1h", "output")
# §4: a fresh run's first request writes the skill and prompt (~32K, 1 h TTL) and reads ~15K; its turns start from
# ~48K and add ~1.1K new tokens and ~400 output each; rediscovery (healthcheck, sync, reading again) is ~8 turns.
FRESH_FIRST_WRITE, FRESH_FIRST_READ, FRESH_CONTEXT = 32_000, 15_000, 48_000
FRESH_NEW_PER_TURN, FRESH_OUT_PER_TURN, REDISCOVERY_TURNS = 1_100, 400, 8
# §3, a resumed fix's turns when the run has none of its own to measure: ~0.5–1K new tokens, ~550–850 output.
RESUME_NEW_PER_TURN, RESUME_OUT_PER_TURN = 750, 700
PRICE_MAX = 10_000.0
TOKENS_MAX = 10_000_000
MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,99}$")
FOLLOWUP_KINDS = ("executor", "reviewer")


class PriceRefused(ValueError):
    pass


# --- reading a run's stream ----------------------------------------------------------------------


def _usage(raw: dict) -> dict:
    """A request's usage in five fields; a write without the 5 min / 1 h breakdown counts as 5 min (the API's
    default TTL)."""
    raw = raw if isinstance(raw, dict) else {}
    split = raw.get("cache_creation") if isinstance(raw.get("cache_creation"), dict) else None
    written = int(raw.get("cache_creation_input_tokens") or 0)
    w5 = int((split or {}).get("ephemeral_5m_input_tokens") or 0) if split else written
    w1 = int((split or {}).get("ephemeral_1h_input_tokens") or 0) if split else 0
    return {"input": int(raw.get("input_tokens") or 0), "cache_read": int(raw.get("cache_read_input_tokens") or 0),
            "cache_write_5m": w5, "cache_write_1h": w1, "output": int(raw.get("output_tokens") or 0)}


def context(usage: dict | None) -> int | None:
    """A request's whole prompt: input + cache read + cache write (the session's size when it is the last one)."""
    if not usage:
        return None
    return sum(int(usage.get(k) or 0) for k in ("input", "cache_read", "cache_write_5m", "cache_write_1h"))


def read_usage(stream, finished: datetime | None) -> dict:
    """``Run.usage`` from a stream-json file; ``{"unread": why}`` when it holds no request."""
    messages: dict[str, dict] = {}
    try:
        with open(stream, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"assistant"' not in line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict) or event.get("type") != "assistant" or event.get("parent_tool_use_id"):
                    continue
                message = event.get("message") if isinstance(event.get("message"), dict) else {}
                key = str(message.get("id") or f"line-{len(messages)}")
                seen = messages.setdefault(key, {"at": event.get("timestamp"), "model": message.get("model") or ""})
                if isinstance(message.get("usage"), dict):  # the message's events repeat it, the last the fullest
                    seen["usage"] = _usage(message["usage"])
    except OSError:
        return {"unread": "no stream"}
    requests = [m for m in messages.values() if "usage" in m]
    if not requests:
        return {"unread": "no requests in the stream"}
    totals: dict[str, dict] = {}
    for m in requests:
        into = totals.setdefault(m["model"] or "unknown", dict.fromkeys(FIELDS, 0))
        for k in FIELDS:
            into[k] += m["usage"][k]
    last = requests[-1]
    at, source = _when(last.get("at")), "stream"
    if at is None:
        at, source = finished, "finished"
    return {"model": last["model"], "turns": len(requests), "first": requests[0]["usage"], "last": last["usage"],
            "context": context(last["usage"]), "totals": totals,
            "last_request_at": at.isoformat() if at else None, "last_request_source": source if at else ""}


def _when(text) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return at if at.tzinfo else timezone.make_aware(at)


def usage_of(run: Run) -> dict:
    """The run's usage, read from its stream the first time for a run that ended before it was kept."""
    if run.usage or run.finished is None:
        return run.usage or {}
    from .setup_runs import run_dir

    run.usage = read_usage(run_dir(run) / "stream.jsonl", run.finished)
    Run.objects.filter(pk=run.pk).update(usage=run.usage)
    return run.usage


# --- prices --------------------------------------------------------------------------------------


def _matched(model: str, rows: dict):
    name = (model or "").strip()
    return rows.get(name) or rows.get(re.sub(r"\[.*\]$", "", name))


def price_of(model: str, prices: dict | None = None) -> dict | None:
    """The model's prices per MTok (``FIELDS``), or None. ``claude-opus-5-5[1m]`` is priced as ``claude-opus-5-5``."""
    return _matched(model, prices if prices is not None else all_prices())


def all_prices() -> dict[str, dict]:
    return {p.model: {k: getattr(p, k) for k in FIELDS} for p in ModelPrice.objects.all()}


# --- the context window (JSW-58) -----------------------------------------------------------------


def all_windows() -> dict[str, int]:
    """Each model's context window, as Settings → Prices has it (the models whose window is known)."""
    return dict(ModelPrice.objects.exclude(context_window=None).values_list("model", "context_window"))


def model_window(model: str, windows: dict | None = None) -> int | None:
    """The model's window from its row (``claude-opus-5-5[1m]`` reads ``claude-opus-5-5``'s), or None."""
    return _matched(model, windows if windows is not None else all_windows()) if model else None


def reported_window(final: dict | None, model: str) -> int | None:
    """The window Claude Code reported for ``model`` in its final result (``modelUsage.<model>.contextWindow``): the
    model's entry (by its name, without a ``[…]`` suffix, or its ``canonicalModel``), else the only entry; None when it
    reported none."""
    usage = (final or {}).get("modelUsage") if isinstance(final, dict) else None
    if not isinstance(usage, dict) or not usage:
        return None
    entries = {k: v for k, v in usage.items() if isinstance(v, dict)}
    name = (model or "").strip()
    bare = re.sub(r"\[.*\]$", "", name)
    found = entries.get(name) or entries.get(bare) or next(
        (v for v in entries.values() if name and v.get("canonicalModel") in (name, bare)), None)
    if found is None and len(entries) == 1:
        found = next(iter(entries.values()))
    window = (found or {}).get("contextWindow")
    return int(window) if isinstance(window, (int, float)) and not isinstance(window, bool) and window > 0 else None


def share(tokens: int | None, window: int | None) -> float | None:
    """The context out of the window (0–1, four places); None when either is unknown."""
    if tokens is None or not window:
        return None
    return round(tokens / window, 4)


def window_of(run: Run, windows: dict | None = None) -> dict:
    """The run's window and where it came from: ``reported`` (its end's), ``model`` (its model's row) or ``""``
    (unknown: ``window`` null)."""
    usage = run.usage or {}
    reported = usage.get("context_window") if run.finished is not None else None
    if isinstance(reported, int) and reported > 0:
        return {"window": reported, "source": "reported"}
    model = usage.get("model") or (run.activity or {}).get("model") or ""
    found = model_window(model, windows)
    return {"window": found, "source": "model"} if found else {"window": None, "source": ""}


def summary(run: Run) -> dict | None:
    """An ended run's numbers for its row (JSW-58): ``{turns, context, window, window_source, share, totals}``, its
    ``totals`` each model's tokens (``FIELDS``); None while it hasn't ended, or when its stream held no request."""
    if run.finished is None:
        return None
    usage = usage_of(run)
    if not usage or "unread" in usage:
        return None
    window = window_of(run)
    return {"turns": usage.get("turns"), "context": usage.get("context"), "window": window["window"],
            "window_source": window["source"], "share": share(usage.get("context"), window["window"]),
            "totals": usage.get("totals") or {}}


def cost(usage: dict, price: dict | None) -> float | None:
    """Tokens × prices (per MTok), in dollars; None without prices."""
    if price is None or not usage:
        return None
    return sum(int(usage.get(k) or 0) * float(price[k]) for k in FIELDS) / 1e6


def tokens_cost(usage: dict, prices: dict | None = None) -> float | None:
    """A run's own cost from its tokens (every model it used); None when a model it used has no prices."""
    totals = (usage or {}).get("totals") or {}
    if not totals:
        return None
    prices = prices if prices is not None else all_prices()
    parts = [cost(t, price_of(model, prices)) for model, t in totals.items()]
    return None if any(p is None for p in parts) else round(sum(parts), 6)


def settings_row() -> CostSetting:
    """The cost settings, unsaved defaults when none were saved yet."""
    return CostSetting.objects.filter(pk=1).first() or CostSetting(pk=1)


def window_k() -> float | None:
    return settings_row().window_k_usd


def context_levels(row: CostSetting | None = None) -> dict:
    """The live context warnings' thresholds, percent of the run's own limit (JSW-58, ``core.run_limits``): ``warn`` then ``high``."""
    row = row or settings_row()
    return {"warn": row.context_warn_pct, "high": row.context_high_pct}


def resume_limits(row: CostSetting | None = None) -> dict:
    """The badge's session sizes (§7): ``short`` (a short fix, and the measured default) and ``long``."""
    row = row or settings_row()
    return {"short": row.resume_short_max_tokens, "long": row.resume_long_max_tokens}


def prices_payload() -> dict:
    row = settings_row()
    return {"models": [{"model": p.model, **{k: getattr(p, k) for k in FIELDS}, "context_window": p.context_window,
                        "updated_by": p.updated_by, "updated": p.updated} for p in ModelPrice.objects.all()],
            "fields": list(FIELDS), "window_k_usd": row.window_k_usd,
            "resume_short_max_tokens": row.resume_short_max_tokens, "resume_long_max_tokens": row.resume_long_max_tokens,
            "resume_defaults": {"short": CostSetting.RESUME_SHORT_DEFAULT, "long": CostSetting.RESUME_LONG_DEFAULT},
            "context_warn_pct": row.context_warn_pct, "context_high_pct": row.context_high_pct,
            "context_defaults": {"warn": CostSetting.CONTEXT_WARN_DEFAULT, "high": CostSetting.CONTEXT_HIGH_DEFAULT},
            "window_updated_by": row.updated_by, "window_updated": row.updated}


def _number(value, what: str, *, allow_none: bool = False) -> float | None:
    if value in (None, "") and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PriceRefused(f"{what} must be a number")
    try:
        n = float(value)
    except ValueError:
        raise PriceRefused(f"{what} must be a number") from None
    if not 0 <= n <= PRICE_MAX or n != n:
        raise PriceRefused(f"{what} must be between 0 and {PRICE_MAX:g}")
    if allow_none and n == 0:
        raise PriceRefused(f"{what} must be more than 0, or empty")
    return n


def _tokens(value, what: str, current: int) -> int:
    """A session size in tokens; absent keeps ``current``."""
    if value is None:
        return current
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PriceRefused(f"{what} must be a whole number of tokens")
    try:
        n = float(value)
    except ValueError:
        raise PriceRefused(f"{what} must be a whole number of tokens") from None
    if n != int(n) or not 1_000 <= n <= TOKENS_MAX:
        raise PriceRefused(f"{what} must be a whole number of tokens between 1,000 and {TOKENS_MAX:,}")
    return int(n)


def _window(value, what: str) -> int | None:
    """A model's context window in tokens; empty (or absent) = unknown."""
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PriceRefused(f"{what} must be a whole number of tokens, or empty")
    try:
        n = float(value)
    except ValueError:
        raise PriceRefused(f"{what} must be a whole number of tokens, or empty") from None
    if n != n or n != int(n) or not 1_000 <= n <= TOKENS_MAX:
        raise PriceRefused(f"{what} must be a whole number of tokens between 1,000 and {TOKENS_MAX:,}, or empty")
    return int(n)


def _percent(value, what: str, current: int) -> int:
    """A threshold in whole percent; absent keeps ``current``."""
    if value is None:
        return current
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PriceRefused(f"{what} must be a whole percent")
    try:
        n = float(value)
    except ValueError:
        raise PriceRefused(f"{what} must be a whole percent") from None
    if n != n or n != int(n) or not 0 < n < 100:
        raise PriceRefused(f"{what} must be a whole percent between 1 and 99")
    return int(n)


def set_prices(data, *, by: str) -> dict:
    """The whole table as staff saved it (``{models: [{model, input, …, context_window?}], window_k_usd,
    resume_short_max_tokens?, resume_long_max_tokens?, context_warn_pct?, context_high_pct?}``): rows not in it are
    removed; a session size or a threshold left out stays as it is. ``PriceRefused`` names the first field at fault."""
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        raise PriceRefused("send {models: [...], window_k_usd}")
    rows, names = [], set()
    for i, item in enumerate(data["models"]):
        if not isinstance(item, dict):
            raise PriceRefused(f"row {i + 1} must be an object")
        name = str(item.get("model") or "").strip()
        if not MODEL_RE.match(name):
            raise PriceRefused(f"row {i + 1}: a model's name as the stream names it (claude-opus-5-5)")
        if name in names:
            raise PriceRefused(f"{name} is in the table twice")
        names.add(name)
        rows.append({"model": name, **{k: _number(item.get(k), f"{name}'s {k.replace('_', ' ')}") for k in FIELDS},
                     "context_window": _window(item.get("context_window"), f"{name}'s context window")})
    k = _number(data.get("window_k_usd"), "K", allow_none=True)
    current = settings_row()
    short = _tokens(data.get("resume_short_max_tokens"), "A short fix's session size", current.resume_short_max_tokens)
    long_ = _tokens(data.get("resume_long_max_tokens"), "A long fix's session size", current.resume_long_max_tokens)
    if long_ > short:
        raise PriceRefused("A long fix's session size can't be larger than a short fix's: each turn re-reads it")
    warn = _percent(data.get("context_warn_pct"), "The context warning", current.context_warn_pct)
    high = _percent(data.get("context_high_pct"), "The high context warning", current.context_high_pct)
    if warn >= high:
        raise PriceRefused("The context warning must be below the high one")
    with transaction.atomic():
        ModelPrice.objects.exclude(model__in=names).delete()
        for row in rows:
            ModelPrice.objects.update_or_create(model=row["model"], defaults={**row, "updated_by": by[:40]})
        setting, _ = CostSetting.objects.get_or_create(pk=1)
        setting.window_k_usd, setting.updated_by = k, by[:40]
        setting.resume_short_max_tokens, setting.resume_long_max_tokens = short, long_
        setting.context_warn_pct, setting.context_high_pct = warn, high
        setting.save()
        emit("prices.set", setting, {"by": by, "models": sorted(names), "window_k_usd": k,
                                     "resume_short_max_tokens": short, "resume_long_max_tokens": long_,
                                     "context_warn_pct": warn, "context_high_pct": high})
    return prices_payload()


# --- a run's costs, and its follow-up ------------------------------------------------------------


def own_cost(run: Run) -> float | None:
    """What this run itself cost, as reported: a revision's ``cost_usd`` less the revised run's (Claude Code reports
    the session's running total); a new run's is its ``cost_usd``. Unknown (null) when either is."""
    if run.cost_usd is None:
        return None
    if not run.revises_id:
        return run.cost_usd
    before = run.revises.cost_usd if run.revises is not None else None
    if before is None or run.cost_usd < before:
        return None
    return round(run.cost_usd - before, 6)


def cache_missed(run: Run) -> bool | None:
    """A revision whose first request read less than ``MISS_SHARE`` of the session it resumed from the cache; None
    when it isn't a revision, or either side wasn't measured."""
    if not run.revises_id or run.revises is None:
        return None
    first = (usage_of(run) or {}).get("first")
    size = (usage_of(run.revises) or {}).get("context")
    if not first or not size:
        return None
    return first["cache_read"] < MISS_SHARE * size


def estimates(usage: dict, price: dict) -> dict:
    """§3's estimates, in dollars, from a session's usage and its model's prices (per MTok)."""
    per = {k: float(price[k]) / 1e6 for k in FIELDS}
    size = int(usage.get("context") or 0)
    totals = (usage.get("totals") or {}).get(usage.get("model") or "", {})
    turns = int(usage.get("turns") or 0)
    new = (totals.get("cache_write_5m", 0) + totals.get("cache_write_1h", 0)) / turns if turns else RESUME_NEW_PER_TURN
    out = totals.get("output", 0) / turns if turns else RESUME_OUT_PER_TURN
    fresh_turn = FRESH_CONTEXT * per["cache_read"] + FRESH_NEW_PER_TURN * per["cache_write_1h"] + FRESH_OUT_PER_TURN * per["output"]
    return {
        # The session's size already holds its last request's uncached input: cold, all of it is written again.
        "resume": {"first_warm": size * per["cache_read"],
                   "first_cold": size * per["cache_write_1h"],
                   "per_turn": size * per["cache_read"] + new * per["cache_write_1h"] + out * per["output"]},
        "fresh": {"first": FRESH_FIRST_WRITE * per["cache_write_1h"] + FRESH_FIRST_READ * per["cache_read"],
                  "rediscovery": REDISCOVERY_TURNS * fresh_turn, "rediscovery_turns": REDISCOVERY_TURNS,
                  "per_turn": fresh_turn, "context": FRESH_CONTEXT},
    }


def followup(run: Run) -> dict | None:
    """What the panel shows beside Revise / Start fresh on a finished executor or reviewer run with a session; None
    for any other run."""
    if run.kind not in FOLLOWUP_KINDS or run.finished is None or not run.session_id:
        return None
    usage = usage_of(run)
    if not usage or "unread" in usage:
        return {"measured": False, "why": (usage or {}).get("unread") or "not read", "model": "", "priced": False,
                "context": None, "turns": None, "last_request_at": None, "last_request_source": "", "warm_until": None,
                "estimates": None, "window_k_usd": window_k(), "resume_limits": resume_limits()}
    at = _when(usage.get("last_request_at"))
    price = price_of(usage.get("model") or "")
    return {
        "measured": True, "why": "", "model": usage.get("model") or "", "priced": price is not None,
        "context": usage.get("context"), "turns": usage.get("turns"),
        "last_request_at": usage.get("last_request_at"), "last_request_source": usage.get("last_request_source") or "",
        "warm_until": (at + WARM_FOR).isoformat() if at else None,
        "estimates": estimates(usage, price) if price is not None else None,
        "window_k_usd": window_k(),
        # The badge's session sizes, staff-set beside K (Settings → Prices): today's sessions reach 340–480K.
        "resume_limits": resume_limits(),
    }


def costs_payload(run: Run) -> dict:
    """The run's cost fields for its JSON: its own share (a revision's), the session's running total, its cost from
    its own tokens, and whether a resume missed the cache."""
    usage = usage_of(run) if run.finished is not None else (run.usage or {})
    return {"own_cost_usd": own_cost(run), "session_cost_usd": run.cost_usd,
            "tokens_cost_usd": tokens_cost(usage) if usage and "unread" not in usage else None,
            "cache_missed": cache_missed(run), "followup": followup(run)}
