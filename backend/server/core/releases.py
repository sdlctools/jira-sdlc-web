"""A project's releases, read-only (JSW-143): what the stack plugin's release workflows shipped, as git has it here.

``releases(project)`` (``GET projects/<slug>/setup/releases/``, the Stack tab's Releases):

- **each repo's latest release**: the project's main checkout and each of its members (the submodules ``.gitmodules``
  declares and the checkout pins), its highest plain ``vX.Y.Z`` tag (``release.sh``'s picker: a prerelease such as
  ``vX.Y.Z-lab.N`` never counts), the tag's date, and its GitHub release page;
- **what a workspace pinned at its latest release**: each member's commit at the root's latest tag, and the release
  that commit is (the member's tag on it, or ``untagged``), with its page.

Read from the checkouts' local tags, **as last fetched**: no network, no ``gh`` (the syncs fetch; a tag pushed since
shows after the next fetch). Releasing stays on GitHub (Actions → Cut release, or Release all): there is no start
button here, since it needs a token that may run workflows. A repo whose tags can't be read is ``readable: false``,
never "no release" (unmeasured is not zero).
"""

from __future__ import annotations

import os
import re
import subprocess

from .models import Project
from .records import slug_of
from .safe_git import safe_git

SEMVER = re.compile(r"^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")


def _git(path: str, *args: str) -> str | None:
    """git's stdout, or None when it failed (no repo, a timeout)."""
    try:
        out = safe_git(path, *args)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def _key(tag: str) -> tuple[int, int, int]:
    m = SEMVER.match(tag)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (-1, -1, -1)


def latest_tag(path: str) -> dict | None:
    """``{tag, date}`` of the highest plain vX.Y.Z tag in the checkout at ``path``, ``{}`` for none, None unreadable."""
    out = _git(path, "for-each-ref", "--format=%(refname:short)\t%(creatordate:iso-strict)", "refs/tags/v*")
    if out is None:
        return None
    tags = [line.split("\t", 1) for line in out.splitlines() if "\t" in line]
    tags = [(t, d) for t, d in tags if SEMVER.match(t)]
    if not tags:
        return {}
    tag, date = max(tags, key=lambda td: _key(td[0]))
    return {"tag": tag, "date": date}


def tag_at(path: str, sha: str) -> str | None:
    """The highest plain vX.Y.Z tag on commit ``sha`` in the checkout at ``path``: "" for none, None unreadable."""
    out = _git(path, "tag", "--points-at", sha, "--list", "v*")
    if out is None:
        return None
    tags = [t for t in out.split() if SEMVER.match(t)]
    return max(tags, key=_key) if tags else ""


def _page(slug: str, tag: str) -> str:
    return f"https://github.com/{slug}/releases/tag/{tag}" if slug and tag else ""


def members(root: str) -> list[dict]:
    """``[{name, path}]``: each submodule ``.gitmodules`` declares that the checkout's HEAD pins."""
    out = _git(root, "config", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$")
    if not out:
        return []
    found = []
    for line in out.splitlines():
        key, _, path = line.partition(" ")
        if path and _git(root, "ls-tree", "HEAD", "--", path):
            found.append({"name": key[len("submodule."):-len(".path")], "path": path})
    return found


def _repo(name: str, path: str) -> dict:
    slug = slug_of(_git(path, "remote", "get-url", "origin") or "")
    latest = latest_tag(path) if os.path.isdir(path) else None
    return {
        "name": name, "path": path, "slug": slug, "readable": latest is not None,
        "latest": ({**latest, "url": _page(slug, latest["tag"])} if latest else None),
        "releases_url": f"https://github.com/{slug}/releases" if slug else "",
    }


def releases(project: Project) -> dict:
    """``{repos: [{name, path, slug, readable, latest: {tag, date, url} | null, releases_url}], pinned: {tag, url,
    members: [{path, sha, version, url}]} | null, source}``: the root first, then its members; ``pinned`` is a
    workspace's latest release's member versions (``version`` "untagged" for a commit no release tag is on, null when
    the member's tags can't be read)."""
    root = project.repo_path
    found = members(root) if os.path.isdir(root) else []
    repos = [_repo(project.name or project.slug, root)]
    repos += [_repo(m["path"], os.path.join(root, m["path"])) for m in found]
    pinned = None
    head = repos[0]["latest"]
    if head and found:
        rows = []
        for m in found:
            listing = _git(root, "ls-tree", head["tag"], "--", m["path"]) or ""
            parts = listing.split()
            sha = parts[2] if len(parts) >= 3 and parts[1] == "commit" else ""
            if not sha:
                continue
            member = next(r for r in repos[1:] if r["name"] == m["path"])
            version = tag_at(os.path.join(root, m["path"]), sha)
            rows.append({"path": m["path"], "sha": sha, "version": ("untagged" if version == "" else version),
                         "url": _page(member["slug"], version or "")})
        pinned = {"tag": head["tag"], "url": head["url"], "members": rows}
    return {"repos": repos, "pinned": pinned, "source": "the checkouts' local tags, as last fetched"}
