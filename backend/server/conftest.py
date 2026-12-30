"""The suite's header and its skip rule (JSW-28): the log says which database the run used, and a CI run
fails on a skipped test rather than passing without it. And its guard: a test writes in the temporary folder only."""

import os
import sqlite3

import pytest

pytest_plugins = ["core.tests.write_guard"]


def pytest_report_header(config):
    from django.conf import settings
    from django.db import connection

    if connection.vendor == "postgresql":
        # The suite blocks database access until a test asks for it; a connection of its own is outside that.
        raw = connection.get_new_connection(connection.get_connection_params())
        try:
            version = raw.info.server_version  # 170011 for 17.11
        finally:
            raw.close()
        version = f"{version // 10000}.{version % 10000}"
    else:
        version = sqlite3.sqlite_version
    return f"database: {connection.vendor} {version} ({settings.SETTINGS_MODULE})"


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    """``JSW_NO_SKIPS=1`` (CI): a skipped test fails the run, so green means every test ran."""
    if os.environ.get("JSW_NO_SKIPS") != "1":
        return
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    skipped = len(reporter.stats.get("skipped", [])) if reporter else 0
    if skipped and session.exitstatus == pytest.ExitCode.OK:
        reporter.ensure_newline()
        reporter.write_line(f"JSW_NO_SKIPS: {skipped} test(s) skipped, which fails the run", red=True)
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
