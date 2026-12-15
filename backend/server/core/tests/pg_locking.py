"""Postgres's rule for ``FOR UPDATE``, checked on SQLite (JSW-24).

The suite runs on SQLite (``server/settings_pytest.py``), which ignores ``select_for_update()``, while
the app runs on Postgres, which refuses to lock the nullable side of an outer join: ``FOR UPDATE``
without ``OF`` locks every table of the ``FROM``, and a ``select_related()`` of a nullable foreign key
joins its table ``LEFT OUTER``. JSW-21's ``_claim`` did that (``Landing.instance`` is nullable), passed
every test here, and failed the first landing on the stack with ``NotSupportedError``.

``check_locking`` wraps Django's SQL compiler for every core test (``conftest.py``): a locking query
whose locked tables include an outer join's nullable side raises the error Postgres would. A lock
that names only its own row (``select_for_update(of=("self",))``) or joins only non-null relations
passes. The rule is Postgres's, applied to the query as Django builds it, so it guards every locking
query a test runs, not a list of known ones.
"""

from django.db import NotSupportedError
from django.db.models.sql.compiler import SQLCompiler
from django.db.models.sql.constants import LOUTER
from django.db.models.sql.datastructures import Join


def nullable_locked(compiler: SQLCompiler, sql: str) -> list[str]:
    """The aliases the locking query ``sql`` (as ``compiler`` compiled it) locks on the nullable side of an
    outer join (none: [])."""
    query = compiler.query
    if not query.select_for_update:
        return []
    # The joins in the SQL (as_sql resets the alias refcounts it used before it returns).
    outer = {alias for alias, join in query.alias_map.items()
             if isinstance(join, Join) and join.join_type == LOUTER
             and join.as_sql(compiler, compiler.connection)[0] in sql}
    if not outer:
        return []
    if query.select_for_update_of:  # FOR UPDATE OF <these>: the compiler resolves the names to aliases
        locked = {name.strip('"') for name in compiler.get_select_for_update_of_arguments()}
    else:  # FOR UPDATE: every table of the FROM
        locked = set(query.alias_map)
    return sorted(outer & locked)


def check_locking(monkeypatch) -> None:
    """From now on in this test, a query Postgres would refuse to lock raises as Postgres would."""
    as_sql = SQLCompiler.as_sql

    def guarded(self, *args, **kwargs):
        compiled = as_sql(self, *args, **kwargs)  # the joins are set up while it compiles
        if bad := nullable_locked(self, compiled[0]):
            raise NotSupportedError(
                f"FOR UPDATE cannot be applied to the nullable side of an outer join ({', '.join(bad)}): "
                f"Postgres refuses this lock; use select_for_update(of=('self', ...)) (JSW-24)")
        return compiled

    monkeypatch.setattr(SQLCompiler, "as_sql", guarded)
