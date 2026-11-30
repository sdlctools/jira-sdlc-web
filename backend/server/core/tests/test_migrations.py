"""The core app's migrations: one leaf, and the models match them.

Two issues landing migrations with the same number (JSW-56's ``lead_handover`` and JSW-58's ``run_numbers``, both
``0040``) leave two leaves that ``migrate`` refuses, or a model field no migration adds; this keeps either from
reaching development unnoticed. Both sides' fields on ``Run`` are checked by name, so a resolution that drops one
fails here too.
"""

from io import StringIO

import pytest
from django.core.management import call_command
from django.db.migrations.loader import MigrationLoader


def test_core_has_one_leaf():
    loader = MigrationLoader(None, ignore_no_migrations=True)
    leaves = loader.graph.leaf_nodes("core")
    assert len(leaves) == 1, f"core has several migration leaves: {leaves}"


def test_no_numbers_shared_in_core():
    loader = MigrationLoader(None, ignore_no_migrations=True)
    numbers = [name.split("_", 1)[0] for app, name in loader.disk_migrations if app == "core"]
    shared = sorted({n for n in numbers if numbers.count(n) > 1})
    assert not shared, f"core migrations share a number: {shared}"


@pytest.mark.django_db
def test_models_match_the_migrations():
    out = StringIO()
    call_command("makemigrations", "core", check=True, dry_run=True, stdout=out)  # exits non-zero on drift
    assert "No changes detected" in out.getvalue()


@pytest.mark.parametrize("field", ["context_warned", "lead"])  # JSW-58's, JSW-56's
def test_run_keeps_both_sides_fields(field):
    loader = MigrationLoader(None, ignore_no_migrations=True)
    state = loader.project_state(loader.graph.leaf_nodes("core")[0])
    assert field in state.models["core", "run"].fields
