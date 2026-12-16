"""A repo's stack values for the tests (JSW-148, JSW-151): its ``stack.d/stack.conf`` (stack contract 4), the one place
the app and the plugin read a repo's base and production branch, and a workspace's members, from
(``core.stack_conf``, ``core.stack_branches``)."""

from pathlib import Path


def stack_conf(base: str = "development", production: str = "main", members: str = "none") -> str:
    return (f"MEMBERS={members}\nBASE_BRANCH={base}\nPRODUCTION_BRANCH={production}\nRELEASE_BUMP=minor\n"
            "RELEASE_MEMBERS=none\n")


def record_branches(repo, base: str = "development", production: str = "main", members: str = "none") -> Path:
    """Write ``repo``'s ``stack.d/stack.conf`` recording ``base``, ``production`` and ``members`` (not committed); its
    path."""
    path = Path(repo) / "stack.d" / "stack.conf"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(stack_conf(base, production, members), encoding="utf-8")
    return path
