"""Slice 5c (JSW-8): every project's resources.conf, checked by the plugin's stack-resources.sh against the others."""

import subprocess

import pytest
from rest_framework.test import APIClient

from core.git_sync import sync_project_git
from core.instances import sync_project_instances
from core.models import Event, Project
from core.resources import instance_ports, read_conf, summary, sync_project_resources
from core.tests.stack_fake import contract3
from core.tests.test_instances import STACK, assign, home, staff  # noqa: F401 - fixtures

GIT = ["-c", "user.name=T", "-c", "user.email=t@x"]


def make_project(tmp_path, slug, conf, key="DEM", stack=""):
    repo = tmp_path / slug
    (repo / "stack.d").mkdir(parents=True)
    (repo / "stack.d" / "resources.conf").write_text(conf)
    if stack:  # a ./stack under the contract 3: its instances are read through it (JSW-133)
        (repo / "stack").write_text(stack)
        (repo / "stack").chmod(0o755)
    subprocess.run(["git", "init", "-q", "-b", "development", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), *GIT, "commit", "-q", "-m", "conf"], check=True)
    p = Project.objects.create(slug=slug, name=slug.title(), repo_path=str(repo), jira_key=key)
    sync_project_git(p)
    return p


# Aligned ranges whose highest N (95) fits a 1000-port block at 10 ports each (stack contract 2).
ONE = "# the first\nNAME_PREFIX=one\nISSUE_RANGE=32-63\nPLAYGROUND_RANGE=64-95\nJOB_RANGE=8-15\nTRIAL_RANGE=4-7\nPORT_BASE=26000\nPORT_COUNT=1000\nPORTS_PER_INSTANCE=10\nSUBNET=10.241.0.0/16\nDB_PORT=53990\n"


def test_the_conf_is_read_by_the_contracts_grammar(tmp_path):
    conf = tmp_path / "resources.conf"
    conf.write_text(ONE)
    values, problem = read_conf(str(conf))
    assert problem == "" and values["NAME_PREFIX"] == "one"
    s = summary(values)
    assert s == {"name_prefix": "one", "instances": [4, 95], "block": [26000, 26999], "ports_per_instance": 10,
                 "subnet": "10.241.0.0/16", "main_ports": {"DB_PORT": 53990},
                 "ranges": {"issue": [32, 63], "playground": [64, 95], "job": [8, 15], "trial": [4, 7]}}
    assert instance_ports(values, 1) == [26000, 26009] and instance_ports(values, 47) == [26460, 26469]
    conf.write_text("NAME_PREFIX=one\nPORT_BASE=$(rm -rf /)\n")
    assert read_conf(str(conf)) == ({}, f"{conf}:2 is not KEY=value")


@pytest.mark.django_db
def test_two_projects_apart_pass_and_an_overlap_is_flagged_on_both(tmp_path, home):  # noqa: F811
    one = make_project(tmp_path, "one", ONE)
    two = make_project(tmp_path, "two", "NAME_PREFIX=two\nISSUE_RANGE=32-63\nPLAYGROUND_RANGE=64-95\nJOB_RANGE=8-15\nTRIAL_RANGE=4-7\nPORT_BASE=27000\nPORT_COUNT=1000\nPORTS_PER_INSTANCE=10\n")
    assert sync_project_resources(one) == {"conf": True, "fails": []}
    rows = {r["name"]: r for r in one.resources["check"]["rows"]}
    assert rows["port_block"]["status"] == "OK" and rows["others"]["detail"] == "1 other project(s) compared: two"

    # A scratch project whose block overlaps one's, and whose subnet is one's too.
    scratch = make_project(tmp_path, "scratch", "NAME_PREFIX=scratch\nISSUE_RANGE=32-63\nPLAYGROUND_RANGE=64-95\nJOB_RANGE=8-15\nTRIAL_RANGE=4-7\nPORT_BASE=26500\nPORT_COUNT=1000\nPORTS_PER_INSTANCE=10\nSUBNET=10.241.0.0/16\n")
    assert sync_project_resources(scratch)["fails"] == ["port_block", "subnet"]
    detail = {r["name"]: r["detail"] for r in scratch.resources["check"]["rows"]}
    assert detail["port_block"] == "26500-27499 overlaps one (26000-26999)"
    assert detail["subnet"] == "10.241.0.0/16 is also one's"
    assert sync_project_resources(one)["fails"] == ["port_block", "subnet"]  # flagged from both sides
    assert sync_project_resources(two)["fails"] == ["port_block"]  # 27000-27999 meets scratch's block too
    assert Event.objects.filter(type="project.resources_checked", project=one).count() == 1  # only on a change


@pytest.mark.django_db
def test_extra_stacks_count_and_a_bad_conf_says_why(tmp_path, home, settings):  # noqa: F811
    cf = tmp_path / "cf.conf"
    cf.write_text("NAME_PREFIX=controlfreak\nISSUE_RANGE=32-63\nPLAYGROUND_RANGE=64-95\nJOB_RANGE=8-15\nTRIAL_RANGE=4-7\nPORT_BASE=26000\nPORT_COUNT=1000\n")
    settings.JSW_STACK_CONFS_EXTRA = f"{cf}:{tmp_path}/missing.conf"
    one = make_project(tmp_path, "one", ONE)
    assert sync_project_resources(one)["fails"] == ["port_block"]
    bad = make_project(tmp_path, "bad", "NAME_PREFIX=bad\nPORT_BASE=1 2\n")
    sync_project_resources(bad)
    assert bad.resources["check"] == {"exit_code": 2, "error": f"{bad.repo_path}/stack.d/resources.conf:2 is not KEY=value"}
    plain = Project.objects.create(slug="plain", name="Plain", repo_path=str(tmp_path))
    assert sync_project_resources(plain) == {"conf": False, "fails": []}


@pytest.mark.django_db
def test_the_api_shows_every_claim_and_flags_clashes_on_the_instances_tab(tmp_path, home, staff):  # noqa: F811
    one = make_project(tmp_path, "one", ONE, stack=contract3(STACK))
    make_project(tmp_path, "scratch", "NAME_PREFIX=scratch\nISSUE_RANGE=32-63\nPLAYGROUND_RANGE=64-95\nJOB_RANGE=8-15\nTRIAL_RANGE=4-7\nPORT_BASE=26900\nPORT_COUNT=1000\n")
    subprocess.run(["git", "-C", one.repo_path, "worktree", "add", "-q", str(tmp_path / "wt"), "-b", "feature/DEM-1-a"], check=True)
    assign(tmp_path / "one", "DEM-1", tmp_path / "wt")  # the executor's start took one: a row without one has no N, no ports
    sync_project_git(one)
    sync_project_instances(one)  # its resources too

    body = APIClient().get("/api/v1/resources/").json()
    row = next(p for p in body["projects"] if p["slug"] == "one")
    assert row["summary"]["block"] == [26000, 26999] and row["check"]["exit_code"] == 1
    assert [(i["issue_key"], i["ports"]) for i in row["instances"]] == [("DEM-1", instance_ports(one.resources["values"], row["instances"][0]["n"]))]
    clashes = APIClient().get("/api/v1/projects/one/instances/").json()["resource_clashes"]
    assert [c["name"] for c in clashes] == ["port_block"]

    assert APIClient().post("/api/v1/resources/").status_code == 403
    r = staff.post("/api/v1/resources/", {}, format="json")
    assert r.status_code == 202 and r.json()["asked"] == ["one", "scratch"]
