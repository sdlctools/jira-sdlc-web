"""A repo's branch record for the tests (JSW-148): its ``stack.d/STACK.md`` with the ``Branches: .`` line, the one place
the app and the plugin read a repo's base and production branch from (``core.stack_branches``)."""

from pathlib import Path


def stack_doc(base: str = "development", production: str = "main") -> str:
    return f"# Stack: demo\n\n## Branches\n\nBranches: . base={base} production={production}\n"


def record_branches(repo, base: str = "development", production: str = "main") -> Path:
    """Write ``repo``'s ``stack.d/STACK.md`` recording ``base`` and ``production`` (not committed); its path."""
    path = Path(repo) / "stack.d" / "STACK.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(stack_doc(base, production), encoding="utf-8")
    return path
