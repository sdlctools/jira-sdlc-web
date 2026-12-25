"""**What a ``Read`` rule closes**, by where it is written: the truth that the rules of ``core.job_runs`` are tested against.

``MEANS`` was read off Claude Code itself, version 2.1.358, on 2026-12-24. For each row the rule was put alone into the
``.claude/settings.json`` of the place it is for (a scratch home, the checkout at ``~/app``, its member at ``~/app/web``),
``claude -p`` was run there (for the user's own file: in the checkout), and it was asked to ``Read`` each of ``FILES``: the
ones its permission settings refused are the row's. A script stood in for the model and asked for exactly those calls. A newer
version may read a rule otherwise: then read the rows off it again, don't work them out.

``closed`` is the same reading as a function, so that the rules this app makes can be tried here. It is held to each row too.
"""

import functools
import re
import subprocess
import tempfile
from pathlib import Path

OWN = ("x/a.txt", "x.txt", "src/x/b.txt", "src/x.txt", "d/x/c.txt", "src/d/x/e.txt", "open.txt")
FILES = (*OWN, *(f"web/{name}" for name in OWN))

X, D_X = ("x/a.txt", "src/x/b.txt", "d/x/c.txt", "src/d/x/e.txt"), ("d/x/c.txt", "src/d/x/e.txt")
# A rule's path, and what it closes of the folder it is written for: at any depth (in the project: the member's files too) …
ANYWHERE = {
    "x": X, "x/**": X, "./x": X, "./x/**": X, "x/": X, "./x/": X, "**/x": X, "**/x/**": X, "/**/x/**": X,
    "d": D_X, "**/d/x/**": D_X, "x.txt": ("x.txt", "src/x.txt"), "x?txt": ("x.txt", "src/x.txt"), "x*": (*X, "x.txt", "src/x.txt"),
    "X/**": X, "[x]/**": X, "\\x/**": X, "x /**": X, " x": (), "{x,y}/**": (),
    "*.txt": OWN, "**": OWN, "./**": OWN, "/**": OWN, "./*": OWN, "/*": OWN, "**/*": OWN,
}
# … or there only.
THERE = {
    "/x": ("x/a.txt",), "/x/**": ("x/a.txt",), "/x/": ("x/a.txt",), "x/*": ("x/a.txt",), "x/**/*": ("x/a.txt",), "x/**/": ("x/a.txt",),
    "x/**/**": ("x/a.txt",), "x/a.txt": ("x/a.txt",), "x//a.txt": ("x/a.txt",), "x/**/a.txt": ("x/a.txt",), "/!x": (), "/d/**/e.txt": (),
    "d/x": ("d/x/c.txt",), "d/x/**": ("d/x/c.txt",), "./d/x/**": ("d/x/c.txt",), "/d/x": ("d/x/c.txt",),
    "s*/x/**": ("src/x/b.txt",), "/s*/x": ("src/x/b.txt",),
}


def _web(files) -> tuple[str, ...]:
    return tuple(f"web/{name}" for name in files)


# (where it is written, the rule, what it closes). ``{app}`` is the checkout's path.
MEANS = [
    *(("project", f"Read({path})", (*files, *_web(files))) for path, files in ANYWHERE.items()),
    *(("project", f"Read({path})", files) for path, files in THERE.items()),
    *(("member", f"Read({path})", _web(files)) for path, files in (ANYWHERE | THERE).items()),
    *((where, f"Read({path}{end})", (file,)) for where in ("project", "member") for end in ("", "/**") for path, file in (
        ("/{app}/x", "x/a.txt"), ("/{app}/web/x", "web/x/a.txt"), ("~/app/x", "x/a.txt"), ("~/app/web/x", "web/x/a.txt"))),
    ("user", "Read(./x/**)", (*X, *_web(X))), ("user", "Read(d/x/**)", ("d/x/c.txt",)),
    ("user", "Read(/x/**)", ()), ("user", "Read(/app/x/**)", ()),  # its ``/`` is ``~/.claude``
    # What Claude Code takes for nothing.
    *((where, rule, ()) for where in ("project", "member") for rule in ("Read()", "Read (x/**)", "Read(x/**", "Grep(x/**)", "Glob(x/**)")),
]
# What can't be carried over: a ``!`` opens what another rule closed, ``**/`` closes all but the files at the top, and by the
# others Claude Code refuses no ``Read``.
REFUSED = ("**/", "/**/", "!x", "./!x", "./!**/x", "../x/**", "./../x", "././x", "/./x", "/../x", "x/../d", ".", "./", "/")


def _read(rule: str, here: Path, slash: Path | None, home: Path | None) -> tuple[Path | None, str]:
    """The folder a rule starts at, and its gitignore pattern there; no pattern: it closes nothing."""
    found = re.fullmatch(r"Read\((.+)\)", rule, re.DOTALL)
    path = re.sub(r"\\([\\()])", r"\1", found[1]) if found else ""
    if path.startswith("//"):
        root, path = Path("/"), path[1:]
    elif path.startswith("~/"):
        root, path = home, path[1:]
    elif path.startswith("/"):
        root = slash
    else:
        root, path = here, path.removeprefix("./")
    if path == "/**":
        return root, "*"
    path = re.sub(r"(?<=[^*])/\*\*/$", "/**", path.removesuffix("/**"))  # ``x/**/``: the files right in ``x`` too, unlike git
    return root, re.sub("/+", "/", re.sub("^#", r"\#", path))


@functools.cache
def _patterns() -> tempfile.TemporaryDirectory:
    """An empty repository whose one ignore file is the patterns to try: git answers for any path in it, there or not."""
    folder = tempfile.TemporaryDirectory(prefix="read-rules-")
    subprocess.run(["git", "init", "-q", folder.name], check=True)
    return folder


def closed(rules: list[str], files: list[Path], *, here: Path, slash: Path | None = None, home: Path | None = None) -> set[Path]:
    """The ``files`` that a session in ``here`` is refused by any of the rules (none with a ``!``), by git's own reading of
    their patterns. ``slash``: where the ``/x`` of the settings file they are in starts."""
    patterns: dict[Path, list[str]] = {}
    for root, pattern in (_read(rule, here, slash, home) for rule in rules):
        if root is not None and pattern:
            patterns.setdefault(root, []).append(pattern)
    found = set()
    for root, some in patterns.items():
        asked = {str(file.relative_to(root)): file for file in files if file.is_relative_to(root)}
        if not asked:
            continue
        empty = Path(_patterns().name)
        (empty / ".git" / "info" / "exclude").write_text("\n".join(some) + "\n", encoding="utf-8", errors="surrogateescape")
        done = subprocess.run(["git", "-C", str(empty), "-c", "core.ignorecase=true", "-c", "core.excludesFile=/dev/null", "check-ignore", "--no-index",
                               "-z", "--stdin"], input="\0".join(asked) + "\0", capture_output=True, encoding="utf-8", errors="surrogateescape")
        assert done.returncode in (0, 1), done.stderr
        found |= {asked[name] for name in done.stdout.split("\0") if name}
    return found
