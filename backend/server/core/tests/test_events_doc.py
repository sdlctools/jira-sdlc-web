"""The outbox is a contract (JSW-42): ``docs/events.md`` lists every type, at ``core.events.EVENTS_VERSION``.

Two checks hold the code to it: this file's scan of every ``emit(...)`` in ``core`` (the types written as literals,
``setup_runs.event(run, "<what>")``'s pair, and the f-strings' families), and ``conftest.documented_events``, which
fails any test that makes the app emit a type the doc doesn't list (the ones only known at run time).
"""

import ast
import re
from functools import cache
from pathlib import Path

from core import events

CORE = Path(__file__).resolve().parents[1]
DOC = CORE.parents[2] / "docs" / "events.md"
ROW_RE = re.compile(r"^\| `([a-z_]+\.[a-z_.]+)` \|", re.M)


@cache
def documented() -> frozenset[str]:
    """The types ``docs/events.md``'s tables list."""
    return frozenset(ROW_RE.findall(DOC.read_text(encoding="utf-8")))


def _emits():
    """Each ``emit(...)`` call in ``core`` (not its tests): ``(file:line, the type's AST node)``."""
    for path in sorted(CORE.rglob("*.py")):
        if "tests" in path.parts or "migrations" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "emit"
                    and node.args):
                yield f"{path.relative_to(CORE)}:{node.lineno}", node.args[0]


def _types_of(node) -> tuple[set[str], list[str]]:
    """``(the literal types a node can be, the regexes of the f-strings it can be)``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}, []
    if isinstance(node, ast.IfExp):
        a, pa = _types_of(node.body)
        b, pb = _types_of(node.orelse)
        return a | b, pa + pb
    if isinstance(node, ast.JoinedStr):
        parts = [re.escape(v.value) if isinstance(v, ast.Constant) else "[a-z_]+" for v in node.values]
        return set(), ["".join(parts)]
    if (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "event" and len(node.args) == 2
            and isinstance(node.args[1], ast.Constant)):
        return {f"run.{node.args[1].value}", f"setup_run.{node.args[1].value}"}, []
    return set(), []  # a variable: the run-time check covers it


def test_the_doc_says_the_version():
    assert re.search(r"^\*\*EVENTS_VERSION: (\d+)\*\*$", DOC.read_text(encoding="utf-8"), re.M).group(1) == str(
        events.EVENTS_VERSION)


def test_every_type_the_code_emits_is_documented():
    missing, families = [], []
    for where, node in _emits():
        literal, patterns = _types_of(node)
        missing += [f"{where} {t}" for t in sorted(literal - documented())]
        for pattern in patterns:
            families.append(pattern)
            if not any(re.fullmatch(pattern, t) for t in documented()):
                missing.append(f"{where} {pattern} (no type of this family)")
    assert not missing, "emitted, but docs/events.md doesn't list them:\n" + "\n".join(missing)
    assert families, "the scan found no f-string type: it no longer reads the code"


def test_every_documented_type_is_emitted_somewhere():
    """The doc names nothing the code never emits: a type it lists is a literal in an ``emit``, ``event()``'s pair, or
    one of an f-string's family (``backlog_item.<what>``), or one of the types made at run time below."""
    literal, patterns = set(), []
    for _, node in _emits():
        found, more = _types_of(node)
        literal |= found
        patterns += more
    # Made at run time from a table or a model's name: liveness's FINISHED_EVENT and _finish_simple, the instance
    # sync's list of (type, subject, payload), and the blocks' of a machine's job (job_blocks.EVENTS).
    from core import job_blocks, liveness

    runtime = set(liveness.FINISHED_EVENT.values()) | {"instance.state", "instance.gone"} | set(job_blocks.EVENTS)
    stray = sorted(t for t in documented() - literal - runtime if not any(re.fullmatch(p, t) for p in patterns))
    assert not stray, f"docs/events.md lists types nothing emits: {stray}"
