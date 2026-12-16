"""A repo's base and production branch (JSW-148, ``core.stack_branches``): its own ``stack.d/STACK.md``, read with the
plugin's rules and words, never a default; and the readers that act on them."""

import subprocess
from pathlib import Path

import pytest
from django.conf import settings

from core import stack_branches
from core.stack_branches import BranchesError, branches_of, parse_branches
from core.tests.test_contracts import cases

CONFIG_SH = Path(settings.JSW_PLUGIN_ROOT) / "skills/_shared/scripts/posix/_jst_config.sh"


def write_doc(repo: Path, line: str = "Branches: . base=development production=main") -> Path:
    (repo / "stack.d").mkdir(parents=True, exist_ok=True)
    (repo / "stack.d" / "STACK.md").write_text(f"# Stack\n\n## Branches\n\n{line}\n", encoding="utf-8")
    return repo


def plugin_reads(root: Path, repo: Path) -> tuple[int, str]:
    """``jst_branches <repo>`` as the plugin's reader answers in the project at ``root``: 0 and ``base production``,
    or 1 and its message."""
    script = (f'. "{CONFIG_SH.parent}/_jst_root.sh"; . "{CONFIG_SH}"; jst_config_init "$1"; '
              'if jst_branches "$2"; then printf "%s %s" "$JST_BASE" "$JST_PROD"; else printf "%s" "$JST_BR_ERR"; exit 1; fi')
    done = subprocess.run(["bash", "-c", script, "-", str(root), str(repo)], capture_output=True, text=True, cwd=root)
    return done.returncode, done.stdout


needs_plugin = pytest.mark.skipif(not CONFIG_SH.is_file() or "jst_branches" not in CONFIG_SH.read_text(),
                                  reason="the plugin checkout predates JSW-148's jst_branches")


@needs_plugin
@pytest.mark.parametrize("name", list(cases("stack-branches")))
def test_the_same_answer_and_the_same_words_as_the_plugins_reader(name, tmp_path):
    """Every contract case, read by both readers: the same branches, or the same refusal word for word."""
    case = cases("stack-branches")[name]
    (tmp_path / "stack.d").mkdir()
    (tmp_path / "stack.d" / "STACK.md").write_text(case.text, encoding="utf-8")
    code, said = plugin_reads(tmp_path, tmp_path)
    try:
        found = branches_of(str(tmp_path))
    except BranchesError as exc:
        assert (code, said) == (1, str(exc))
    else:
        assert (code, said) == (0, f"{found.base} {found.production}")


@needs_plugin
@pytest.mark.parametrize("text", ["", "Branches: . base=a production=b\r\n", "Branches: .\r\n",
                                  "  Branches: . base=a production=b\n", "Branches:\t.\tbase=a\tproduction=b\t\n",
                                  "Branches: . base=a production=b extra\n"])
def test_edge_documents_read_alike(text, tmp_path):
    (tmp_path / "stack.d").mkdir()
    (tmp_path / "stack.d" / "STACK.md").write_text(text, encoding="utf-8", newline="")
    code, said = plugin_reads(tmp_path, tmp_path)
    found = stack_branches.read(str(tmp_path))
    assert (code, said) == ((1, found["error"]) if found["error"] else (0, f"{found['base']} {found['production']}"))


@needs_plugin
def test_no_document_and_a_members_document_are_named_as_the_root_sees_them(tmp_path):
    """No document: the reader's message, naming /stack:survey; a member's is its own, named from the root."""
    member = tmp_path / "web"
    member.mkdir()
    for repo in (tmp_path, member):
        code, said = plugin_reads(tmp_path, repo)
        with pytest.raises(BranchesError) as refused:
            branches_of(str(repo), str(tmp_path))
        assert (code, said) == (1, str(refused.value)) and "/stack:survey" in said
    assert "no web/stack.d/STACK.md" in plugin_reads(tmp_path, member)[1]
    write_doc(member, "Branches: . base=dev production=prod")
    assert tuple(branches_of(str(member), str(tmp_path))) == ("dev", "prod")
    with pytest.raises(BranchesError, match=r"^no stack\.d/STACK\.md"):
        branches_of(str(tmp_path))  # the root's own record: never a member's


def test_never_a_default(tmp_path):
    """No document, or no valid line: nothing to read, the reason given; never a branch made up."""
    assert stack_branches.read(str(tmp_path)) == {
        "base": "", "production": "",
        "error": "no stack.d/STACK.md: the stack records the repo's base and production branch there; run /stack:survey"}
    assert stack_branches.base_of(str(tmp_path)) == ""
    assert stack_branches.cache_fields(str(tmp_path)) == {"default_base_branch": "", "production_branch": ""}
    write_doc(tmp_path, "Branches: . base=trunk production=live")
    assert stack_branches.cache_fields(str(tmp_path)) == {"default_base_branch": "trunk", "production_branch": "live"}
    with pytest.raises(BranchesError, match="they are two branches"):
        parse_branches("Branches: . base=main production=main", "stack.d/STACK.md")


# --- the readers that act on them -----------------------------------------------------------------------------------


@pytest.mark.django_db
def test_merge_by_policy_reads_each_repos_branches_from_its_document(tmp_path):
    """Merge by policy's bases (JSW-148): a repo's base and production are its own document's; a repo that records
    none is refused with the reader's reason, never measured against a default."""
    from core.merge_policy import _allowed_bases, _base_refusal, production_branch
    from core.models import Project

    write_doc(tmp_path, "Branches: . base=trunk production=live")
    write_doc(tmp_path / "web", "Branches: . base=dev production=prod")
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
    (tmp_path / "web" / "stack.d" / "STACK.md").unlink()
    said = _base_refusal(project, "MP-1", [row("web", "dev")])
    assert "no web/stack.d/STACK.md" in said and "/stack:survey" in said


@pytest.mark.django_db
def test_the_base_branch_action_reads_the_document(tmp_path):
    """Creating the base branch (jst-install 2b) takes both names from stack.d/STACK.md; without one it is refused
    with the reader's reason."""
    from core.models import Project
    from core.setup_actions import ActionRefused, _params

    project = Project.objects.create(slug="ba", name="BA", repo_path=str(tmp_path), default_base_branch="development",
                                     production_branch="main")
    with pytest.raises(ActionRefused, match="run /stack:survey"):
        _params(project, "base_branch")
