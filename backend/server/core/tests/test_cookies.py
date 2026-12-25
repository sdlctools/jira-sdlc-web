"""Each installation's cookies have names of their own (backlog item 36, ``server/cookies.py``): two of these apps on one
host, at two ports, share a browser's cookies, and both logins hold."""

import pytest
from django.conf import settings as django_settings
from django.contrib.auth.models import User
from rest_framework.test import APIClient

from server import cookies

SESSION = "/api/v1/auth/session/"
LOGIN = "/api/v1/auth/login/"
LOGOUT = "/api/v1/auth/logout/"
TEAMS = "/api/v1/teams/"
PASSWORD = "pw-long-enough-1"


def test_the_names_are_an_installations_own_and_stay(tmp_path, monkeypatch):
    here = cookies.names("/a/jira-sdlc-web")
    assert here == cookies.names("/a/jira-sdlc-web")
    assert [name.rsplit("_", 1)[0] for name in here] == ["jsw_sessionid", "jsw_csrftoken"]
    assert len({name.rsplit("_", 1)[1] for name in here}) == 1  # one rule for both
    # Another folder on this computer, or the same folder on another computer.
    assert not set(here) & set(cookies.names("/b/jira-sdlc-web"))
    monkeypatch.setattr(cookies, "MACHINE_ID", tmp_path / "machine-id")
    cookies.MACHINE_ID.write_text("another\n")
    assert not set(here) & set(cookies.names("/a/jira-sdlc-web"))
    # No such file: the host's name.
    monkeypatch.setattr(cookies, "MACHINE_ID", tmp_path / "none")
    monkeypatch.setattr(cookies.socket, "gethostname", lambda: "pc1")
    pc1 = cookies.names("/a")
    monkeypatch.setattr(cookies.socket, "gethostname", lambda: "pc2")
    assert pc1 != cookies.names("/a")


def test_the_settings_take_them():
    names = (django_settings.SESSION_COOKIE_NAME, django_settings.CSRF_COOKIE_NAME)
    assert names == cookies.names(django_settings.JSW_INSTANCE_HOME or django_settings.REPO_DIR)


@pytest.fixture
def apps(settings):
    """``as_app(home)``: the app answers from now on as the installation in ``home``."""
    def as_app(home):
        settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME = cookies.names(home)
    for name in ("ann", "ben"):
        User.objects.create_user(name, password=PASSWORD, is_staff=True)
    return as_app


def token(browser) -> str:
    """The CSRF token as the page takes it: the cookie the app names."""
    return browser.cookies[browser.get(SESSION).json()["csrf_cookie"]].value


def sign_in(browser, username):
    return browser.post(LOGIN, {"username": username, "password": PASSWORD}, format="json", HTTP_X_CSRFTOKEN=token(browser))


def who(browser) -> str:
    return browser.get(SESSION).json()["username"]


@pytest.mark.django_db
def test_two_apps_in_one_browser_keep_both_logins(apps):
    browser = APIClient(enforce_csrf_checks=True)
    apps("/a")
    assert sign_in(browser, "ann").status_code == 200
    apps("/b")
    assert who(browser) == ""  # the other app's cookies are no login here
    assert sign_in(browser, "ben").status_code == 200
    for home, name in (("/a", "ann"), ("/b", "ben")):  # a write in each
        apps(home)
        assert who(browser) == name
        made = browser.post(TEAMS, {}, format="json", HTTP_X_CSRFTOKEN=token(browser))
        assert made.status_code == 400, made.content  # let in: refused for its empty body alone
    assert browser.post(LOGOUT, HTTP_X_CSRFTOKEN=token(browser)).status_code == 204
    assert who(browser) == ""
    apps("/a")
    assert who(browser) == "ann"


@pytest.mark.django_db
def test_the_other_apps_csrf_token_is_refused(apps):
    browser = APIClient(enforce_csrf_checks=True)
    apps("/b")
    others = token(browser)
    apps("/a")
    sign_in(browser, "ann")
    for headers in ({}, {"HTTP_X_CSRFTOKEN": others}):
        refused = browser.post(TEAMS, {}, format="json", **headers)
        assert refused.status_code == 403 and "CSRF" in refused.json()["error"]


@pytest.mark.django_db
def test_the_cookies_are_as_safe_as_before(apps):
    answer = sign_in(APIClient(enforce_csrf_checks=True), "ann")
    session, csrf = (answer.cookies[name] for name in (django_settings.SESSION_COOKIE_NAME, django_settings.CSRF_COOKIE_NAME))
    assert session["httponly"] and not csrf["httponly"]  # the page reads the CSRF token's
    assert {session["samesite"], csrf["samesite"]} == {"Lax"}
    assert not session["domain"] and not csrf["domain"]


@pytest.mark.django_db
def test_the_old_cookies_are_no_login_and_a_sign_in_removes_them(apps, settings):
    browser = APIClient(enforce_csrf_checks=True)
    settings.SESSION_COOKIE_NAME, settings.CSRF_COOKIE_NAME = cookies.OLD_NAMES
    sign_in(browser, "ann")
    assert who(browser) == "ann"
    apps("/a")
    read = browser.get(SESSION)
    assert read.json()["username"] == ""
    # Left alone until then: another app on this host, not updated yet, is signed in with them.
    assert not set(cookies.OLD_NAMES) & set(read.cookies)
    answer = sign_in(browser, "ann")
    for name in cookies.OLD_NAMES:
        assert (answer.cookies[name].value, answer.cookies[name]["max-age"], answer.cookies[name]["path"]) == ("", 0, "/")
    # A browser that has none gets no removal.
    assert not set(cookies.OLD_NAMES) & set(sign_in(APIClient(enforce_csrf_checks=True), "ann").cookies)
