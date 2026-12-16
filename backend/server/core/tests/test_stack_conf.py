"""A repo's machine-read stack values (JSW-151, ``core.stack_conf``; its branches, ``core.stack_branches``, JSW-148):
its own ``stack.d/stack.conf``, read with the plugin's rules and words, never a default; and the readers that act on
them."""

import subprocess
from pathlib import Path

import pytest
from django.conf import settings

from core import resources, stack_branches, stack_conf
from core.stack_branches import BranchesError, branches_of
from core.tests.stack_doc import record_branches
from core.tests.test_contracts import STACK_CONTRACTS, stack_conf_cases

CONFIG_SH = Path(settings.JSW_PLUGIN_ROOT) / "skills/_shared/scripts/posix/_jst_config.sh"


def plugin_reads(root: Path, repo: Path) -> tuple[int, str]:
    """``jst_branches <repo>`` and ``jst_members <repo>`` as the plugin's reader answers in the project at ``root``:
    0 and ``base production [members]``, or 1 and its message."""
    script = (f'. "{CONFIG_SH.parent}/_jst_root.sh"; . "{CONFIG_SH}"; jst_config_init "$1"; '
              'if jst_branches "$2" && jst_members "$2"; then printf "%s %s [%s]" "$JST_BASE" "$JST_PROD" "$JST_MEMBER_LIST"; '
              'else printf "%s" "$JST_BR_ERR"; exit 1; fi')
    done = subprocess.run(["bash", "-c", script, "-", str(root), str(repo)], capture_output=True, text=True, cwd=root)
    return done.returncode, done.stdout


needs_plugin = pytest.mark.skipif(
    not CONFIG_SH.is_file() or "stackconf_read" not in CONFIG_SH.read_text()
    or not (STACK_CONTRACTS / "stack-conf.txt").is_file(), reason="the plugin checkout predates JSW-151's stack.conf")


def _write(repo: Path, text: str, newline: str | None = None) -> None:
    (repo / "stack.d").mkdir(parents=True, exist_ok=True)
    (repo / "stack.d" / "stack.conf").write_text(text, encoding="utf-8", newline=newline)


@needs_plugin
def test_the_same_answer_and_the_same_words_as_the_plugins_reader(tmp_path):
    """Every case of the stack plugin's stack-conf.txt, read by both readers: the same values, or the same refusal word
    for word."""
    for name, case in stack_conf_cases().items():
        _write(tmp_path, case.text)
        code, said = plugin_reads(tmp_path, tmp_path)
        try:
            found = stack_conf.conf_of(str(tmp_path))
        except stack_conf.StackConfError as exc:
            assert (code, said) == (1, str(exc)), name
        else:
            assert (code, said) == (0, f"{found.base} {found.production} [{' '.join(found.members)}]"), name


@needs_plugin
@pytest.mark.parametrize("text", ["", "MEMBERS=none\r\nBASE_BRANCH=a\nPRODUCTION_BRANCH=b\nRELEASE_BUMP=minor\nRELEASE_MEMBERS=none\n",
                                  "\r\nMEMBERS=none\nBASE_BRANCH=a\nPRODUCTION_BRANCH=b\nRELEASE_BUMP=minor\nRELEASE_MEMBERS=none",
                                  " MEMBERS=none\n", "MEMBERS=a\tb\n", "# only a comment\n"])
def test_edge_files_read_alike(text, tmp_path):
    _write(tmp_path, text, newline="")
    code, said = plugin_reads(tmp_path, tmp_path)
    found = stack_conf.read(str(tmp_path))
    want = (1, found["error"]) if found["error"] else (0, f"{found['base']} {found['production']} [{' '.join(found['members'])}]")
    assert (code, said) == want


@needs_plugin
def test_no_file_and_a_members_file_are_named_as_the_root_sees_them(tmp_path):
    """No stack.conf: the reader's message, naming /stack:survey; a member's is its own, named from the root."""
    member = tmp_path / "web"
    member.mkdir()
    for repo in (tmp_path, member):
        code, said = plugin_reads(tmp_path, repo)
        with pytest.raises(BranchesError) as refused:
            branches_of(str(repo), str(tmp_path))
        assert (code, said) == (1, str(refused.value)) and "/stack:survey" in said
    assert "no web/stack.d/stack.conf" in plugin_reads(tmp_path, member)[1]
    record_branches(member, "dev", "prod")
    assert tuple(branches_of(str(member), str(tmp_path))) == ("dev", "prod")
    with pytest.raises(BranchesError, match=r"^no stack\.d/stack\.conf"):
        branches_of(str(tmp_path))  # the root's own record: never a member's


def test_never_a_default_and_never_stack_md(tmp_path):
    """No stack.conf, or an invalid one: nothing to read, the reason given; never a branch made up, and never
    stack.d/STACK.md's old Branches line."""
    (tmp_path / "stack.d").mkdir()
    (tmp_path / "stack.d" / "STACK.md").write_text("Members: a\nBranches: . base=x production=y\n", encoding="utf-8")
    assert stack_branches.read(str(tmp_path)) == {"base": "", "production": "", "error": stack_conf.missing("stack.d/stack.conf")}
    assert stack_branches.base_of(str(tmp_path)) == ""
    assert stack_branches.cache_fields(str(tmp_path)) == {"default_base_branch": "", "production_branch": "",
                                                          "members": [], "kind": "single"}
    record_branches(tmp_path, "trunk", "live", "web api")
    assert stack_branches.cache_fields(str(tmp_path)) == {"default_base_branch": "trunk", "production_branch": "live",
                                                          "members": ["web", "api"], "kind": "submodules"}
    with pytest.raises(stack_conf.StackConfError, match="they are two branches"):
        stack_conf.parse("MEMBERS=none\nBASE_BRANCH=main\nPRODUCTION_BRANCH=main\nRELEASE_BUMP=minor\nRELEASE_MEMBERS=none\n",
                         "stack.d/stack.conf")


def test_read_at_a_ref(tmp_path):
    """A branch's own stack.conf (a first survey's, before it merges): read through git, the file named at the ref."""
    git = ["git", "-C", str(tmp_path)]
    subprocess.run([*git, "init", "-q", "-b", "development"], check=True)
    subprocess.run([*git, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    assert stack_conf.read_at(str(tmp_path), "development")["error"] == stack_conf.missing("development:stack.d/stack.conf")
    record_branches(tmp_path, "trunk", "live", "web")
    subprocess.run([*git, "add", "stack.d"], check=True)
    subprocess.run([*git, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "survey"], check=True)
    assert stack_conf.read_at(str(tmp_path), "development") == {
        "members": ["web"], "base": "trunk", "production": "live", "bump": "minor", "release": [], "error": ""}


def test_a_workspaces_resources_conf_is_its_one_members(tmp_path):
    """Stack contract 4: a workspace with no stack.d/resources.conf of its own reads the one member's, of MEMBERS, that
    has one; none, or several, is none."""
    record_branches(tmp_path, members="web api")
    assert resources.conf_path_of(str(tmp_path)) == ""
    (tmp_path / "web" / "stack.d").mkdir(parents=True)
    (tmp_path / "web" / "stack.d" / "resources.conf").write_text("NAME_PREFIX=x\n")
    assert resources.conf_path_of(str(tmp_path)) == str(tmp_path / "web" / "stack.d" / "resources.conf")
    (tmp_path / "api" / "stack.d").mkdir(parents=True)
    (tmp_path / "api" / "stack.d" / "resources.conf").write_text("NAME_PREFIX=y\n")
    assert resources.conf_path_of(str(tmp_path)) == ""  # which one is a person's call
    (tmp_path / "stack.d" / "resources.conf").write_text("NAME_PREFIX=z\n")
    assert resources.conf_path_of(str(tmp_path)) == str(tmp_path / "stack.d" / "resources.conf")


# --- the readers that act on them -----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_merge_by_policy_reads_each_repos_branches_from_its_stack_conf(tmp_path):
    """Merge by policy's bases (JSW-148): a repo's base and production are its own stack.conf's; a repo that records
    none is refused with the reader's reason, never measured against a default."""
    from core.merge_policy import _allowed_bases, _base_refusal, production_branch
    from core.models import Project

    record_branches(tmp_path, "trunk", "live", "web")
    record_branches(tmp_path / "web", "dev", "prod")
    project = Project.objects.create(slug="mp", name="MP", repo_path=str(tmp_path), default_base_branch="development",
                                     production_branch="main")  # the display copy: never what acts
    assert production_branch(project) == "live" and production_branch(project, "web") == "prod"
    assert _allowed_bases(project, "MP-1") == {"trunk"} and _allowed_bases(project, "MP-1", "web") == {"dev"}

    def row(repo, base):
        return {"repo": repo, "slug": f"acme/{repo.strip('.') or 'root'}", "number": 7, "base": base}
    assert _base_refusal(project, "MP-1", [row(".", "trunk"), row("web", "dev")]) == ""
    assert "always the human" in _base_refusal(project, "MP-1", [row(".", "live")])
    assert "always the human" in _base_refusal(project, "MP-1", [row("web", "prod")])
    assert "goes only into trunk" in _base_refusal(project, "MP-1", [row(".", "development")])
    (tmp_path / "web" / "stack.d" / "stack.conf").unlink()
    said = _base_refusal(project, "MP-1", [row("web", "dev")])
    assert "no web/stack.d/stack.conf" in said and "/stack:survey" in said


@pytest.mark.django_db
def test_the_base_branch_action_reads_stack_conf(tmp_path):
    """Creating the base branch (jst-install 2b) takes both names from stack.d/stack.conf; without one it is refused
    with the reader's reason."""
    from core.models import Project
    from core.setup_actions import ActionRefused, _params

    project = Project.objects.create(slug="ba", name="BA", repo_path=str(tmp_path), default_base_branch="development",
                                     production_branch="main")
    with pytest.raises(ActionRefused, match="run /stack:survey"):
        _params(project, "base_branch")
