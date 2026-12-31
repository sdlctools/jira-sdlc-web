"""Base Django settings for jira-sdlc-web (copied from controlfreak@ada8bed, then owned here).

This module holds no database secrets and reads nothing from ``.env`` files.
Environment-specific settings live in ``settings_local`` (Postgres) and
``settings_pytest`` (tests).
"""

import os
from pathlib import Path

from .cookies import names as cookie_names

# backend/server/
BASE_DIR = Path(__file__).resolve().parent.parent
# backend/
BACKEND_DIR = BASE_DIR.parent
# Repository root.
REPO_DIR = BACKEND_DIR.parent

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-jsw-dev-only-change-me")

DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"

ALLOWED_HOSTS = []

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "core",  # before staticfiles, which has a runserver too: the first app's is the one that runs (backlog 1154)
    "django.contrib.staticfiles",
    "rest_framework",
    "django_filters",
    "drf_spectacular",
]

MIDDLEWARE = [
    # Outermost: whatever failed because the database is down is a 503 that says so.
    "core.database_down.DatabaseDown",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Off loopback (a station's LAN bind, JSW-45), a token or a staff session, for every URL.
    "core.front_door.FrontDoor",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "server.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "server.wsgi.application"
ASGI_APPLICATION = "server.asgi.application"

# Placeholder only: settings_local and settings_pytest override this.
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": BASE_DIR / "db.sqlite3"}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# Instance N (JSW-29): only ./stack sets these, in an instance's own env file (write_instance_env); its main mode
# unsets JSW_INSTANCE. Read here, before settings_local loads backend/.env.local (which refuses to start when it sets
# it, as ./stack start does), so the main app is never taken for an instance. Set: the app never writes to the real
# world (core/instance_guard.py, JSW-126).
JSW_INSTANCE = os.environ.get("JSW_INSTANCE", "").strip() or None
JSW_INSTANCE_HOME = os.environ.get("JSW_INSTANCE_HOME", "") if JSW_INSTANCE else ""
# This station's name (JSW-126; empty: the host's, core.instance_guard.station_name) and its main app's UI, as this
# machine's browser reaches it. Set in the main checkout's backend/.env.local; ./stack copies both into an instance's
# env file, so an instance names the station it runs on and links the main app (never from its copied database).
JSW_STATION_NAME = os.environ.get("JSW_STATION_NAME", "").strip()
JSW_MAIN_URL = os.environ.get("JSW_MAIN_URL", "").strip() or "http://127.0.0.1:8790"

# Where the app keeps its own files: run streams (runs/), transcript copies (conversations/), job reports (jobs/), instance
# op logs (instance-ops/), and the pictures people send, by their hash (files/, core.files).
JSW_DATA_ROOT = Path(os.path.expanduser(os.environ.get("JSW_DATA_ROOT", str(REPO_DIR / "data"))))
# A job's dedicated environment (JSW-101): its worktree, ``<root>/<project slug>/job-<id>``, made at its start and kept
# after its end until the user wipes it. Outside any checkout by default: Claude Code reads the CLAUDE.md files of a
# run's parent folders, so a job's runs under this app's checkout would take this workspace's rules.
JOB_ENVS_DEFAULT = Path(os.path.expanduser("~/.local/share/jsw/job-envs"))
JSW_JOB_ENVS_ROOT = Path(os.path.expanduser(os.environ.get("JSW_JOB_ENVS_ROOT", str(JOB_ENVS_DEFAULT))))

# The frontend dev server (127.0.0.1:8790) proxies to this API with the browser's Host kept
# (Vite's changeOrigin: false, JSW-30), so its requests are same-origin; these defaults are
# belt and braces. An instance sets its own origins in JSW_CSRF_TRUSTED_ORIGINS (a comma list).
CSRF_TRUSTED_ORIGINS = [
    o.strip() for o in os.environ.get("JSW_CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()
] or ["http://127.0.0.1:8790", "http://localhost:8790"]

# This installation's own names (server/cookies.py): two of these apps on one host, at two ports, share its cookies.
SESSION_COOKIE_NAME, CSRF_COOKIE_NAME = cookie_names(JSW_INSTANCE_HOME or REPO_DIR)
SESSION_COOKIE_AGE = 8 * 3600
SESSION_EXPIRE_AT_BROWSER_CLOSE = True

STATIC_URL = "static/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    # An agent's bearer token on every endpoint (JSW-41): a bad one is a 401 even on a read. Sessions where a view
    # names them (core.actors.AUTH).
    "DEFAULT_AUTHENTICATION_CLASSES": ["core.actors.AgentTokenAuthentication"],
    "EXCEPTION_HANDLER": "core.actors.exception_handler",
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_FILTER_BACKENDS": ["django_filters.rest_framework.DjangoFilterBackend"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.LimitOffsetPagination",
    "PAGE_SIZE": 50,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # A session's sign-in requests and its waits on them have rates of their own (core.login_requests): from this
    # computer every caller is one address, and asking must not use up the user's own sign-in tries.
    "DEFAULT_THROTTLE_RATES": {"login": "10/min", "login_request": "10/min", "login_request_wait": "120/min"},
    # No proxy in front of the app (JSW-45): a throttle keys on REMOTE_ADDR, never on X-Forwarded-For, which a
    # caller writes itself (rotating it would make every login and start-code exchange a new client).
    "NUM_PROXIES": 0,
}

SPECTACULAR_SETTINGS = {
    "TITLE": "jira-sdlc-web API",
    "DESCRIPTION": "The local control plane for jira-sdlc managed projects.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# The jira-sdlc plugin whose scripts the app runs (jira.sh, later statuscheck.sh): a checkout's
# plugins/jira-sdlc, or an installed copy. Its scripts read each project's own credentials; the app
# never does (docs/architecture.md, principle 5).
# Default: the plugin member beside this one in the jira-sdlc workspace
# (`<workspace>/jira-sdlc-plugin`); outside the workspace, the plugin checkout it used before.
_WORKSPACE_PLUGIN = REPO_DIR.parent / "jira-sdlc-plugin" / "plugins" / "jira-sdlc"
JSW_PLUGIN_ROOT = Path(os.path.expanduser(os.environ.get(
    "JSW_PLUGIN_ROOT",
    str(_WORKSPACE_PLUGIN) if _WORKSPACE_PLUGIN.is_dir() else "~/src/skills-dev/claude-code-plugins/plugins/jira-sdlc")))
JSW_JIRA_SH = Path(os.environ.get("JSW_JIRA_SH", str(JSW_PLUGIN_ROOT / "skills/_shared/scripts/posix/jira.sh")))
# The stack plugin (JSW-132), beside jira-sdlc in the marketplace: the Stack tab's runs load it (/stack:survey,
# /stack:build). Default: the sibling of JSW_PLUGIN_ROOT (`plugins/stack`).
JSW_STACK_PLUGIN_ROOT = Path(os.path.expanduser(os.environ.get("JSW_STACK_PLUGIN_ROOT", str(JSW_PLUGIN_ROOT.parent / "stack"))))
# The Claude Code CLI setup runs launch (core/setup_runs.py), headless: `claude -p`.
JSW_CLAUDE_BIN = os.environ.get("JSW_CLAUDE_BIN", "claude")
# Jobs version 2 (core/xstate_script.py): the machines (one folder each), the script that takes a job's step and the Node
# that runs it: JSW_NODE, else ./stack's (JSW_NODE_BIN's, by default fnm's), else the PATH's (CI; a bare name is
# looked up there when the script is started). A step is a calculation of about 60 ms, so one that takes this long goes
# round for ever.
JSW_MACHINES_ROOT = Path(os.path.expanduser(os.environ.get("JSW_MACHINES_ROOT", str(REPO_DIR / "machines"))))
JSW_XSTATE_DIR = BACKEND_DIR / "xstate"
_STACK_NODE = Path(os.path.expanduser(os.environ.get("JSW_NODE_BIN", "~/.local/share/fnm/aliases/default/bin"))) / "node"
JSW_NODE = os.environ.get("JSW_NODE") or (str(_STACK_NODE) if _STACK_NODE.is_file() else "node")
JSW_STEP_TIMEOUT_S = float(os.environ.get("JSW_STEP_TIMEOUT_S", "30"))
# Onboarding slice 4b: a setup run's permit server (core/permit_mcp.py) files the run's questions and
# permission prompts at this API; the human has JSW_ASK_TIMEOUT_S to answer one.
JSW_API_URL = os.environ.get("JSW_API_URL", "http://127.0.0.1:8590/api/v1")
JSW_ASK_TIMEOUT_S = int(os.environ.get("JSW_ASK_TIMEOUT_S", "3600"))
JSW_PERMIT_POLL_S = float(os.environ.get("JSW_PERMIT_POLL_S", "3"))
# JSW-47: a live run whose stream showed no line for this many minutes reads "quiet for N min" (it may have hung).
JSW_RUN_QUIET_MIN = int(os.environ.get("JSW_RUN_QUIET_MIN", "10"))
# Its own Dagster, asked whether it runs (core/this_station.py), and how this checkout's last ./stack update ended.
DAGSTER_GRAPHQL_URL = os.environ.get("DAGSTER_GRAPHQL_URL", "http://127.0.0.1:8690/graphql")
JSW_UPDATE_RECORD = REPO_DIR / "logs" / "stack" / "last-update"
# Stations N1 (JSW-46, core/station_sync.py): a station whose pull had no answer for this long is stale (its row and
# its copied runs say so); each pull run long-polls the station's outbox for this long, then ends and is launched again;
# and each of its requests waits up to this long for an event (the outbox's wait, 0-60 s).
JSW_STATION_STALE_S = int(os.environ.get("JSW_STATION_STALE_S", "120"))
JSW_STATION_PULL_S = int(os.environ.get("JSW_STATION_PULL_S", "300"))
JSW_STATION_WAIT_S = min(60, max(0, int(os.environ.get("JSW_STATION_WAIT_S", "30"))))
# The role jira.sh authenticates as for reads (every project has the three roles).
JSW_JIRA_ROLE = os.environ.get("JSW_JIRA_ROLE", "executor")
# JSW-88: a landing waits this long for the landing PR's checks (the workspace's contracts gate on the pair of members
# it records) before it merges it, reading them every JSW_LANDING_CI_POLL_S; still running past it, it stops unmerged.
JSW_LANDING_CI_WAIT_S = int(os.environ.get("JSW_LANDING_CI_WAIT_S", "1800"))
JSW_LANDING_CI_POLL_S = int(os.environ.get("JSW_LANDING_CI_POLL_S", "30"))
# JSW-178: a required check with no run at all on the head for this long is told in the Landing tab, once, with what to do
# (close the PR and open it again); the landing goes on waiting to its end.
JSW_LANDING_CI_START_S = int(os.environ.get("JSW_LANDING_CI_START_S", "300"))
# JSW-179: a merge call that couldn't read everything, or got no answer from GitHub, is asked again by the same landing after
# each of these pauses, in seconds; an answered call starts them anew. After the last one the landing ends with the reason.
JSW_LANDING_RETRY_S = tuple(int(s) for s in os.environ.get("JSW_LANDING_RETRY_S", "15,30,60,120,240").split(",") if s.strip())
# JSW-102: the landing PR's head reading check=unknown (repos.sh land --check: GitHub not caught up with a merge seconds
# old) is read again every JSW_LANDING_CHECK_POLL_S, up to JSW_LANDING_CHECK_WAIT_S; still unknown past it, the landing
# stops unmerged, saying so (never "not a lander commit").
JSW_LANDING_CHECK_WAIT_S = int(os.environ.get("JSW_LANDING_CHECK_WAIT_S", "300"))
JSW_LANDING_CHECK_POLL_S = int(os.environ.get("JSW_LANDING_CHECK_POLL_S", "15"))
# The role a review's writes go as (core/issue_review.py, JSW-17): an edit and the approval comment on an
# issue an assigner run created, so its owner by default.
JSW_REVIEW_ROLE = os.environ.get("JSW_REVIEW_ROLE", "assigner")
# The Setup tab's checklist (core/statuscheck.py): needs a statuscheck from JST-331 on, never the
# installed copy under ~/.claude/plugins/cache/ (it lags the checkout).
JSW_STATUSCHECK_SH = Path(os.environ.get(
    "JSW_STATUSCHECK_SH", str(JSW_PLUGIN_ROOT / "skills/_shared/scripts/posix/statuscheck.sh")))
# A project's resources check (core/resources.py, slice 5c): the stack plugin's stack-resources.sh (JSW-133: jira-sdlc's
# copy went with its instance helper; a project's instances are its ./stack's own, core/instances.py).
JSW_STACK_RESOURCES_SH = Path(os.environ.get(
    "JSW_STACK_RESOURCES_SH", str(JSW_STACK_PLUGIN_ROOT / "skills/_shared/scripts/stack-resources.sh")))
# A wipe's gate (core/instance_ops.py, JSW-14): repos.sh remove-check, in the worktree.
JSW_REPOS_SH = Path(os.environ.get(
    "JSW_REPOS_SH", str(JSW_PLUGIN_ROOT / "skills/_shared/scripts/posix/repos.sh")))
# The landing queue (core/landing.py, JSW-21): gh as the project's own GitHub identity, per request (JST-331).
JSW_GH_SH = Path(os.environ.get("JSW_GH_SH", str(JSW_PLUGIN_ROOT / "skills/_shared/scripts/posix/gh.sh")))
# Stacks on this machine the registry doesn't hold (ControlFreak's, …): their resources.conf files,
# colon-separated, which every project's resource check is compared against too (core/resources.py).
JSW_STACK_CONFS_EXTRA = os.environ.get("JSW_STACK_CONFS_EXTRA", "")
# A skill run's process gets an environment built from an allow-list (core/setup_runs.py, slice 6a);
# these names (comma-separated) are passed through too.
JSW_RUN_ENV_PASS = os.environ.get("JSW_RUN_ENV_PASS", "")
# The placeholder file a project's first .jst/jira-sdlc-tools.local.env starts from (core/jst_config.py).
JSW_LOCAL_ENV_TEMPLATE = Path(os.environ.get(
    "JSW_LOCAL_ENV_TEMPLATE", str(JSW_PLUGIN_ROOT / "skills/_shared/templates/jira-sdlc-tools.local.env.example")))
