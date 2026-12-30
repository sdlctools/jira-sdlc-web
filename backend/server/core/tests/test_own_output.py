"""A run reads its own saved output without a card, and nothing else (backlog 1062, ``core/own_output.py``): what the list
names passes, and each way past it that the issue and the builder thought of asks."""

import ast
import functools
import os
import random
import re
import re._constants as ops
import re._parser as parser
import signal
import subprocess
import time
from itertools import islice
from pathlib import Path

import pytest

from core import asks, jobs, own_output, tool_rules
from core.models import Event
from core.tests.test_executor_runs import instance, synced  # noqa: F401 - fixtures
from core.tests.test_setup_runs import fake_claude, project, staff  # noqa: F401 - fixtures
from core.tests.test_tool_rules import _executor

SESSION = "61430655-6def-49c0-8e39-a5aae65f1381"
OTHER = "b4127a9a-d58b-4214-8bc7-098627649be7"
TEXT = "jobs/unit-tests.yml\n+one two\n+three\n four\ndiff --git a/CLAUDE.md b/CLAUDE.md\n+five;six\n"


@pytest.fixture
def saved(tmp_path, monkeypatch) -> Path:
    """The run's own conversation's folder of saved outputs, with ``b1.txt`` in it."""
    projects = Path(os.path.realpath(tmp_path)) / "claude-home" / "projects"
    monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(projects))
    folder = projects / "-home-u-app" / SESSION / "tool-results"
    folder.mkdir(parents=True)
    (folder / "b1.txt").write_text(TEXT)
    return folder


def passes(command, session: str = SESSION) -> bool:
    path = own_output.read_file(command)
    return path is not None and own_output.is_own(path, session)


# --- what passes: the list, each form of it ----------------------------------------------------------

LISTED = [
    # The two cards of item 1062 (asks 479 and 482), as they were asked.
    "sed -n '/unit-tests.yml$/,$p' {f} | sed -n 60,420p",
    "sed -n '/^diff --git a\\/CLAUDE.md/,$p' {f} | grep -E '^[+]' | cut -c1-500 | head -230",
    "cat {f}", "  cat   '{f}'\t| cat", 'cat "{f}"',
    "head {f}", "head -n 3 {f}", "head -c 20 {f}", "head -3 {f}", "head -n3 {f}",
    "tail {f}", "tail -n 3 {f}", "tail -c 20 {f}", "tail -3 {f}", "tail -n +3 {f}", "tail -c +20 {f}", "tail -n+3 {f}",
    "sed -n 2p {f}", "sed -n '$p' {f}", "sed -n '/one/p' {f}", "sed -n 2,3p {f}", "sed -n '2,$p' {f}", "sed -n '/one/,/four/p' {f}",
    "sed -n '2,/four/p' {f}", "sed -n '1p;3p' {f}", "sed -n '1,2p; /five/p ;$p' {f}", "sed -n -E '/(one|two)+/p' {f}",
    "sed -E -n '/o{1,2}/p' {f}", "sed -nE '/[a-z]+ [^x]/p' {f}", "sed -n '/^[[:space:]]*four/p' {f}", "sed -n '/a\\/C/p' {f}",
    "grep one {f}", "grep 'one two' {f}", "grep -n one {f}", "grep -i ONE {f}", "grep -v one {f}", "grep -c one {f}", "grep -o one {f}",
    "grep -w one {f}", "grep -x +three {f}", "grep -h one {f}", "grep -E 'one|four' {f}", "grep -F '+one' {f}", "grep -nE '^[+]' {f}",
    "grep -A 1 one {f}", "grep -B 1 four {f}", "grep -C 1 four {f}", "grep -m 1 '+' {f}", "grep -n -A2 -m1 one {f}", "grep '' {f}",
    "grep 'w;x | $(id) `id` > out && é—ש' {f}",  # quoted: the shell changes nothing in it
    "cut -c 1-5 {f}", "cut -c1-5,8 {f}", "cut -d ' ' -f 2 {f}", "cut -d' ' -f2- -s {f}", "cut -d '|' -f -2 {f}", "cut -d '\t' -f 1 {f}",
    "wc {f}", "wc -l {f}", "wc -w {f}", "wc -c {f}", "wc -m {f}", "wc -lw {f}",
    # Hebrew and the like, in a pattern
    "grep 'שלום' {f}", "sed -n '/שלום/p' {f}", "sed -n '/[א-ת]/,/—/p' {f}", "sed -n '/ש \\.$/p' {f}", "cut -d ' ' -f 1 {f} | grep -v 'é—ש'",
    "cat {f} | grep one | head -n 1 | tail -n +1 | sed -n 1p | cut -c 1- | wc -l", "cat {f}|wc -l",
]


@pytest.mark.parametrize("command", LISTED)
def test_what_the_list_names_passes_and_only_reads(saved, tmp_path, command):
    command = command.replace("{f}", str(saved / "b1.txt"))
    assert passes(command)
    # And it is what it was taken for: run for real, it ends well, changes nothing and starts nothing else.
    here = tmp_path / "cwd"
    here.mkdir()
    before = sorted(tmp_path.rglob("*"))
    # In the C locale, whatever the computer's own: C.UTF-8 (CI's) takes no range of Hebrew letters, where sed and grep say so
    # and do nothing.
    done = subprocess.run(["bash", "-c", command], cwd=here, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                          env={**os.environ, "LC_ALL": "C"})
    assert done.stderr == "" and done.returncode in (0, 1)  # 1: grep found nothing
    assert sorted(tmp_path.rglob("*")) == before and (saved / "b1.txt").read_text() == TEXT


def test_the_docstring_names_every_program_and_option():
    """The list a person reads and the one that is held are the same."""
    said = own_output.__doc__
    for name, (flags, valued, _) in own_output.PROGRAMS.items():
        [row] = [line for line in said.splitlines() if line.strip().startswith("|") and f"``{name}``" in line.split("|")[1]]
        assert all(f"-{letter}" in row for letter in (*flags, *valued)), name


# --- what asks ---------------------------------------------------------------------------------------

ASKS = [
    # another program, an option not in the list, a program by its path, a variable set before it
    "jq . {f}", "python3 {f}", "awk 1 {f}", "sort {f}", "less {f}", "tee {f}", "uniq {f}", "xxd {f}", "zcat {f}", "egrep x {f}", "bash {f}",
    "cat -n {f}", "cat -- {f}", "cat - {f}", "head -q {f}", "head --lines=3 {f}", "head -n -3 {f}", "head -n 3k {f}", "head -n {f}",
    "tail -f {f}", "tail -F {f}", "tail -n 3 -f {f}", "tail -3f {f}", "tail +3 {f}", "tail --follow {f}", "tail -n -3 {f}",
    "wc --files0-from={f}", "wc -L {f}", "cut -b 1 {f}", "cut -d ab -f 1 {f}", "cut -d '' -f 1 {f}", "cut --output-delimiter=x -f 1 {f}",
    "/bin/cat {f}", "./cat {f}", "command cat {f}", "env cat {f}", "exec cat {f}", "time cat {f}", "nice cat {f}", "\\cat {f}", "=cat {f}",
    "PATH=/tmp cat {f}", "LC_ALL=C cat {f}", "A= cat {f}", "! cat {f}", "( cat {f} )", "{ cat {f}; }", "",
    # a second command, a command inside, a redirection, the background
    "cat {f}; id", "cat {f} ;id", "cat {f};", "cat {f} && id", "cat {f} || id", "cat {f} & id", "cat {f} &", "cat {f}\nid", "cat {f}\n",
    "\ncat {f}", "cat {f}\r\nid", "cat {f}\r", "cat {f} |& cat", "cat {f} | | cat", "cat {f} |", "| cat {f}", "cat {f} \\\n| id",
    "cat {f} | tee x", "cat {f} | sh", "cat {f} | xargs id", "cat $(id) {f}", "cat `id` {f}", "cat {f} | grep \"$(id)\"", "cat {f} | grep \"`id`\"",
    "cat <(id) {f}", "cat <(cat {f})", "cat < {f}", "cat {f} < /etc/passwd", "cat {f} > x", "cat {f} >> x", "cat {f} >| x", "cat {f} 2>/dev/null",
    "cat {f} 2>&1", "cat {f} <<< x", "cat {f} # x", "cat {f}\x00", "cat {f} \x0b", "cat {f}\x0cid", "cat\u00a0{f}", "cat {f}\u2003| id", "cat {f}\u2028id",
    "cat {f} | grep 'a\nb'", "cat {f} | grep 'a\rb'", "cat {f} | grep 'a\x1bb'",
    # words the shell would change
    "cat ~/x {f}", "cat ~{f}", "cat $HOME{f}", "cat {f}*", "cat {f}?", "cat {f}[1]", "cat {{f},/etc/passwd}", "cat $'{f}'", 'cat $"{f}"',
    "cat {f} | grep $x", 'cat {f} | grep "$x"', 'cat {f} | grep "a!b"', "cat {f} | grep a\\ b", "cat '{f}", 'cat "{f}', "cat {f} | grep [a]",
    "cat {f} | grep =id", "cat {f} | grep ^a",
    # a word of joined pieces: one shell or another reads two quotes side by side as a quote mark
    "sed -n '/a\\''/w y/p' {f}", "c'a't {f}", "'c''at' {f}", "cat ''{f}", "cat {f}''", "cat '{f}'''", 'cat "{f}"\'\'', "grep 'a''b' {f}", "grep 'a'\"b\" {f}",
    "grep a'b' {f}", "grep 'a'b {f}", "sed -n 1'p' {f}", "sed -n '1''p' {f}", "sed -'n' 1p {f}", "head -n'3' {f}", "head -'3' {f}", "cut -c'1-5' {f}", "cut -d'' -f 1 {f}",
    "cut -d'ab' -f 1 {f}", "cut -d' '' ' -f 1 {f}", "cut -d' 'x -f 1 {f}", "cut -s-d' ' -f 1 {f}", "grep -d' ' one {f}", "sed -nd' ' 1p {f}", "cat -d' ' {f}",
    # a letter whose last byte could take the backslash after it with it, in a locale of another alphabet
    "sed -n '/—\\/w x/p' {f}", "sed -n '/ש\\/w x/p' {f}", "sed -n '/[ש]—\\]/p' {f}",
    # how many, said twice: toybox reads the first as a file's name
    "tail -5 -n +2 {f}", "tail -n +2 -5 {f}", "tail -n 3 -n 4 {f}", "tail -n 3 -c 4 {f}", "head -5 -n 2 {f}", "head -n 5 -c 3 {f}", "head -3 -4 {f}",
    # two files, a file after the |, options after the file, none at all
    "cat {f} {f}", "cat {f} /etc/passwd", "head -n 3 /etc/passwd {f}", "cat {f} | cat {f}", "cat {f} | cat /etc/passwd", "cat {f} | head -n 1 /etc/passwd",
    "cat {f} | grep x /etc/passwd", "cat {f} | sed -n 1p /etc/passwd", "cat {f} | wc -l /etc/passwd", "cat {f} | cut -c 1 /etc/passwd", "cat {f} | cat -",
    "cat {f} -n", "head {f} -n 3", "grep one {f} -r", "grep one {f} -f/etc/passwd", "sed -n 1p {f} -i", "cat", "head -n 3", "grep one", "sed -n 1p", "cat ''",
    # grep: a file of patterns, a folder, a long option, more than one pattern, perl's
    "grep -f /etc/passwd {f}", "grep -f/etc/passwd {f}", "grep -nf /etc/passwd {f}", "grep '-f/etc/passwd' {f}", "grep -'f' /etc/passwd {f}",
    "grep -r x {f}", "grep -R x {f}", "grep -nr x {f}", "grep -d recurse x {f}", "grep --file=/etc/passwd {f}", "grep --include=x y {f}", "grep -e x {f}",
    "grep -P x {f}", "grep -a x {f}", "grep -l x {f}", "grep -5 x {f}", "grep -nA5 x {f}", "grep -A x {f}", "grep -A -1 x {f}", "grep -A ٣ x {f}", "grep -- x {f}",
    # sed: without -n, in place, a script file, its writing, running, reading and changing commands, and any it wasn't given
    "sed 1p {f}", "sed -E 1p {f}", "sed -i 1p {f}", "sed -n -i 1p {f}", "sed -ni 1p {f}", "sed -n -i.bak 1p {f}", "sed -n -f /etc/passwd {f}", "sed -nf /etc/passwd {f}",
    "sed -n -e 1p {f}", "sed -n -s 1p {f}", "sed -n --expression=1p {f}", "sed -n p {f}", "sed -n '' {f}", "sed -n '1p;' {f}", "sed -n '1 p' {f}", "sed -n '1,p' {f}",
    "sed -n '1w x' {f}", "sed -n '1p;w x' {f}", "sed -n '1p;1w x' {f}", "sed -n 'w /tmp/x' {f}", "sed -n '1e id' {f}", "sed -n 'e' {f}", "sed -n '1p;e id' {f}",
    "sed -n '1r /etc/passwd' {f}", "sed -n '1R /etc/passwd' {f}", "sed -n 's/a/b/p' {f}", "sed -n 's/a/id/e' {f}", "sed -n 's/a/b/w x' {f}", "sed -n '/a/s//b/p' {f}",
    "sed -n '1{p;w x' {f}", "sed -n '1!p' {f}", "sed -n '1,+2p' {f}", "sed -n '1~2p' {f}", "sed -n '/a/Ip' {f}", "sed -n '1i x' {f}", "sed -n '1a x' {f}", "sed -n '1q' {f}",
    "sed -n '1F' {f}", "sed -n '1y/a/b/' {f}", "sed -n '\\,a,p' {f}", "sed -n '1p#x' {f}", "sed -n '٣p' {f}",
    # a / inside a pattern, where one sed and another may end it differently, and what could hide after it
    "sed -n '/a/w x/p' {f}", "sed -n '/[/]/p' {f}", "sed -n '/[/w x]/p' {f}", "sed -n '/[^/]/w x;/]/p' {f}", "sed -n '/a\\\\/w x/p' {f}", "sed -n '/[\\]/p' {f}",
    "sed -n '/[]/w x]/p' {f}", "sed -n '/a[/p' {f}", "sed -n '/a]/p' {f}", "sed -n '/\\cx/p' {f}", "sed -n '/\\x2f/p' {f}", "sed -n '//p' {f}", "sed -n '/a' {f}", "sed -n '/a\\' {f}",
    "sed -n '/[[:x/w y:]]/p' {f}", "sed -n '/[[.a.]]/p' {f}",
]


@pytest.mark.parametrize("command", ASKS)
def test_everything_else_asks(saved, command):
    assert not passes(command.replace("{f}", str(saved / "b1.txt")))


def test_a_file_that_isnt_the_runs_own_saved_output_asks(saved, tmp_path):
    projects, own = saved.parents[2], saved / "b1.txt"
    elsewhere = tmp_path / "secret.txt"
    elsewhere.write_text("secret\n")
    for folder in (projects / "-home-u-app" / OTHER, projects / "-home-u-other" / OTHER):  # another session's, another project's
        (folder / "tool-results").mkdir(parents=True)
        (folder / "tool-results" / "b1.txt").write_text("theirs\n")
        assert passes(f"cat {folder}/tool-results/b1.txt", OTHER)
        assert not passes(f"cat {folder}/tool-results/b1.txt")
    # beside it, under it, over it, or it under another way to write it
    (saved / "deeper").mkdir()
    for place in (saved.parent / "b1.txt", saved / "deeper" / "b1.txt", projects / "-home-u-app" / f"{SESSION}.jsonl",
                  saved.parent / "subagents" / "b1.txt", saved / "with space.txt", saved / "it's.txt", saved / ".hidden", saved / "é.txt",
                  saved / "a|b", saved / "a\\b"):
        place.parent.mkdir(exist_ok=True)
        place.write_text("x\n")
        assert not passes(f'cat "{place}"') and not passes(f"cat '{place}'") and not passes(f"cat {place}"), place
    name = f"{SESSION}/tool-results"
    for path in (f"{saved}/../tool-results/b1.txt", f"{saved}/./b1.txt", f"{saved}//b1.txt", f"/{own}", f"{own}/", f"{own}/.", f"{saved}/",
                 str(saved), f"{projects}/-home-u-app/../-home-u-app/{name}/b1.txt", f"{projects}/./{name}/b1.txt", f"{projects}/*/{name}/b1.txt",
                 f"{saved}/{OTHER}/../b1.txt", f"{saved}/../../{OTHER}/tool-results/b1.txt", f"{saved}/nowhere.txt", f"{saved}/deeper", "b1.txt",
                 f"tool-results/{own.name}", str(elsewhere), "/etc/passwd", f"/proc/self/root{own}", str(own).upper(), f"{own}\u200b"):
        for quote in ("", "'", '"'):
            assert not passes(f"cat {quote}{path}{quote}"), path
    # no session, or one that is a pattern of others
    for session in ("", ".*", "[A-Za-z0-9-]+", OTHER, SESSION.upper(), SESSION[:-1], None):
        assert not passes(f"cat {own}", session)


def test_a_link_and_a_second_name_ask(saved, tmp_path):
    projects = saved.parents[2]
    secret = tmp_path / "secret.txt"
    secret.write_text("secret\n")
    (saved / "link.txt").symlink_to(secret)
    (saved / "own-link.txt").symlink_to(saved / "b1.txt")
    (saved / "loop.txt").symlink_to(saved / "loop.txt")
    os.link(secret, saved / "second-name.txt")
    os.mkfifo(saved / "pipe.txt")
    for name in ("link.txt", "own-link.txt", "loop.txt", "second-name.txt", "pipe.txt"):
        assert not passes(f"cat {saved}/{name}"), name
    # a folder on the way: the saved outputs', the session's, the project's, one over them all
    linked = projects / "-linked"
    linked.symlink_to(projects / "-home-u-app")
    assert not passes(f"cat {linked}/{SESSION}/tool-results/b1.txt")
    other = projects / "-home-u-other"
    other.mkdir()
    (other / SESSION).symlink_to(saved.parent)
    assert not passes(f"cat {other}/{SESSION}/tool-results/b1.txt")
    (projects / "-third" / SESSION).mkdir(parents=True)
    (projects / "-third" / SESSION / "tool-results").symlink_to(saved)
    assert not passes(f"cat {projects}/-third/{SESSION}/tool-results/b1.txt")
    assert passes(f"cat {saved}/b1.txt")
    moved = projects.with_name("moved")
    projects.rename(moved)
    projects.symlink_to(moved)
    assert not passes(f"cat {saved}/b1.txt")


def test_a_link_put_in_its_place_is_seen_at_the_next_look(saved, tmp_path):
    """The check looks at the disk each time: what it can't close is only the moment between its look and the command's."""
    own = saved / "b1.txt"
    assert passes(f"cat {own}")
    secret = tmp_path / "secret.txt"
    secret.write_text("secret\n")
    own.unlink()
    own.symlink_to(secret)
    assert not passes(f"cat {own}")


# --- a letter outside ASCII, in every locale ----------------------------------------------------------------------------
# A computer may read a command's bytes in another alphabet than the one it was written in, where a byte of a letter and
# the plain character after it are one letter: the character is gone. These are the alphabets in which that happens.
ALPHABETS = ("gbk", "gb18030", "big5", "big5hkscs", "cp950", "shift_jis", "shift_jisx0213", "shift_jis_2004", "cp932", "cp949", "johab",
             "euc_kr", "euc_jp", "gb2312")


@functools.cache
def letter(data: bytes, alphabet: str) -> int:
    """How many bytes the letter at the start of ``data`` has there (what is no letter there counts as one byte)."""
    if data[0] >= 0x80:
        for size in range(2, len(data) + 1):
            try:
                if len(data[:size].decode(alphabet)) == 1:
                    return size
            except UnicodeDecodeError:
                continue
    return 1


def sed_reads(script: str, alphabet: str, brackets: bool) -> str:
    """The commands a sed makes of ``script`` in that alphabet, a letter each, or ``error`` (it then does nothing at all).
    ``brackets``: whether a ``/`` between brackets doesn't end a pattern for it (GNU's newer ones, BSD's)."""
    data, i, found = script.encode(), 0, ""

    def one(at: int) -> tuple[str, int]:  # the plain character there ("" for a letter outside ASCII), and its length
        return chr(data[at]) if data[at] < 0x80 else "", letter(data[at:at + 4], alphabet)

    while i < len(data):
        if data[i] in b" ;":
            i += 1
            continue
        while i < len(data) and data[i] in b"0123456789$,/":
            pattern, inside, i = data[i] == ord("/"), False, i + 1
            while pattern:
                if i >= len(data):
                    return "error"
                plain, size = one(i)
                if inside:
                    if data[i:i + 2] == b"[:" and (end := data.find(b":]", i + 2)) > 0:
                        size = end + 2 - i
                    inside = plain != "]"
                elif plain == "\\" and i + 1 < len(data):
                    size += one(i + 1)[1]
                elif plain == "[" and brackets:
                    inside, size = True, 2 if data[i + 1:i + 2] == b"^" else 1
                elif plain == "/":
                    pattern = False
                i += size
        if i >= len(data):
            return "error"
        found += chr(data[i])
        if found[-1] != "p":
            return found
        i += 1
    return found


def test_no_alphabet_makes_another_command_of_a_script_that_passes():
    """What passes with a letter outside ASCII in it prints lines and does nothing else, whatever alphabet it is read in: it
    may there pick other lines of the run's own file."""
    assert (sed_reads("/—\\/w x/p", "gbk", False), sed_reads("/—\\/w x/p", "euc_kr", False)) == ("w", "p")  # the review's: it is seen
    chance, passed = random.Random(176), 0
    pieces = [*"שת—😀éß€", *"שת—😀éß€", "[", "]", "[^", "[:space:]", "\\", "\\/", "\\]", "/", "/", "/p", ";", ",", "p", "w x", "e", "1", "$", " ", "a", "^", "|", "}", "`", "~"]
    for _ in range(60_000):
        script = "/" + "".join(chance.choice(pieces) for _ in range(chance.randint(2, 9))) + "/p" + chance.choice(["", ";/[b]/p", ";/w x/p", ",/]/p"])
        if own_output.SED.fullmatch(script) and not script.isascii():
            passed += 1
            for alphabet in ALPHABETS:
                for brackets in (False, True):
                    assert sed_reads(script, alphabet, brackets).strip("p") in ("", "error"), (script, alphabet, brackets)
    assert passed > 1000


def test_no_alphabet_moves_a_words_end():
    """A quoted text ends at the same mark in each, and so does a pattern: none of them takes a quote, a blank or a ``/``
    together with the byte before."""
    for alphabet in ALPHABETS:
        assert not {chr(plain) for first in range(0x80, 0x100) for plain in b" \t'\"/" if letter(bytes([first, plain]), alphabet) > 1}, alphabet
    assert letter("—\\".encode()[-2:], "gbk") == 2  # a backslash is taken: what is, is seen


def test_a_path_that_isnt_plain_ascii_asks(tmp_path, monkeypatch):
    for name, plain in (("home", True), ("דני", False), ("jos\u00e9", False)):
        projects = Path(os.path.realpath(tmp_path)) / name / "projects"
        monkeypatch.setenv("JSW_CLAUDE_PROJECTS_DIR", str(projects))
        file = projects / "-home-u-app" / SESSION / "tool-results" / "b1.txt"
        file.parent.mkdir(parents=True)
        file.write_text(TEXT)
        assert passes(f"cat '{file}'") is plain


# --- how long the check takes: the whole app waits for a pattern (Python lets nothing else run meanwhile) -------------

SOON = 0.25  # seconds, for a text grown step by step to the longest line there may be: honestly about a thousandth of one


def patterns() -> dict[str, re.Pattern]:
    """Every pattern of the module, wherever it stands: a new one is tried with the rest."""
    found: dict[str, re.Pattern] = {}

    def look(name, value):
        if isinstance(value, re.Pattern):
            found[name] = value
        elif isinstance(value, dict | list | tuple):
            for key, one in value.items() if isinstance(value, dict) else enumerate(value):
                look(f"{name}[{key}]", one)

    for name, value in vars(own_output).items():
        if not name.startswith("__"):
            look(name, value)
    return found


def too_slow(check, start: str, piece: str, end: str) -> str:
    """The text ``check`` is stopped at, as ``piece`` is repeated in it up to the longest line there may be, when that takes
    longer than ``SOON`` in all, three times over (a slow moment of the computer isn't the check's); "" when it doesn't."""

    def stop(*_):
        raise TimeoutError  # Python's matcher looks for a signal as it goes, so one that would never end does too

    text, before = "", signal.signal(signal.SIGALRM, stop)
    try:
        for _ in range(3):
            try:
                signal.setitimer(signal.ITIMER_REAL, SOON)
                n = 1
                while len(text := start + piece * n + end) <= own_output.LINE_MAX:
                    check(text)
                    n = n + 1 if n < 8 else n * 2 if n > 32 else n + 6
                return ""
            except TimeoutError:
                continue
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
        return text
    finally:
        signal.signal(signal.SIGALRM, before)


def grown(texts):
    """``(start, piece, end)`` for each short piece of each text: the piece to repeat, and the rest without its first
    letter, which mostly lets nothing match: a pattern is slow when it fails at the end and tries every other way."""
    return sorted({(text[:i], text[i:j], text[j + 1:]) for text in texts for i in range(len(text)) for j in range(i + 1, min(i + 6, len(text)) + 1)})


def test_no_pattern_takes_longer_and_longer():
    """The review's finding: ``\\[\\^?(?:[^…])+\\]`` read a ``[^a]`` in two ways, so N of them took 2^N tries."""
    words = {word for line in LISTED for program in own_output.pipeline(line.replace("{f}", "/f")) for word in program}
    found = patterns()
    assert {"SED", "NUMBER", "FROM", "RANGES", "ONE"} <= set(found) and len(found) > 8
    slow = (f"{name}: {text[:60]!r}… ({len(text)} characters)" for name, pattern in found.items() for pump in grown(words)
            if (text := too_slow(pattern.fullmatch, *pump)))
    assert list(islice(slow, 2)) == []


def test_no_line_takes_the_check_longer_and_longer():
    lines = [line.replace("{f}", "/f") for line in LISTED if len(line) < 60]
    slow = (text[:80] for pump in grown(lines) if (text := too_slow(own_output.read_file, *pump)))
    assert list(islice(slow, 2)) == []


def test_every_repetition_keeps_what_it_took():
    """Why none of them can: a repetition that never gives a letter back (``++``, ``*+``, ``?+``) leaves one way to read a
    text. It tells of a slow pattern too whose slow text no listed command leads to."""

    def gives_back(tree) -> bool:
        return any(op in (ops.MAX_REPEAT, ops.MIN_REPEAT) or any(
            gives_back(part) for arg in (value if isinstance(value, tuple | list) else [value])
            for part in (arg if isinstance(arg, list) else [arg]) if isinstance(part, parser.SubPattern)) for op, value in tree)

    assert gives_back(parser.parse("a(?:b|c*)d")) and not gives_back(parser.parse("a(?:b|c*+)++d"))
    assert [name for name, pattern in patterns().items() if gives_back(parser.parse(pattern.pattern))] == []
    # And none is made inside a function, where ``patterns`` wouldn't see it.
    tree = ast.parse(Path(own_output.__file__).read_text())
    inside = [ast.unparse(call.func) for made in ast.walk(tree) if isinstance(made, ast.FunctionDef) for call in ast.walk(made)
              if isinstance(call, ast.Call) and ast.unparse(call.func).startswith("re.")]
    assert inside == []


def test_the_reviews_line_and_others_like_it_end_at_once(saved):
    own = saved / "b1.txt"
    for n in (*range(2, 30), 60, 100):  # the review's: 26 columns stopped the app for 30 seconds
        for line in (f"sed -n '/^{'[^,]*,' * n}/q' {own}", f"sed -n '/{'[^^]' * n}/q' {own}", f"sed -n '/{'[a' * n}/p' {own}",
                     f"sed -n '{'1p; ' * n}x' {own}", f"grep '{'[^a]' * n}' {own} x", f"cat {own}" + " |cat" * n + " x"):
            began = time.perf_counter()
            assert not passes(line)
            assert time.perf_counter() - began < 0.5, line


def test_a_line_longer_than_any_honest_read_asks_before_a_pattern_sees_it(saved, monkeypatch):
    """The longest read found in a PC's past conversations had 232 characters (134 of them); the limit is 1,000."""
    read = f"grep '{{}}' {saved}/b1.txt"
    room = own_output.LINE_MAX - len(read.format(""))
    assert own_output.LINE_MAX == 1000 and passes(read.format("a" * room))

    def seen(line):
        raise AssertionError("a pattern saw it")

    monkeypatch.setattr(own_output, "pipeline", seen)
    for line in (read.format("a" * (room + 1)), "[^a]" * 16_000):
        assert own_output.read_file(line) is None


# --- from a run's ask to its record ------------------------------------------------------------------


@pytest.fixture
def run(saved, project, instance):  # noqa: F811
    run = _executor(instance)
    run.session_id = SESSION
    run.save()
    return run


def _ask(run, command, **more):
    return asks.file_ask(run, {"tool_name": "Bash", "input": {"command": command, "description": "Read it", **more}, "tool_use_id": "t1"})


@pytest.mark.django_db
def test_a_read_that_passes_is_recorded_as_the_apps_with_its_event(saved, run):
    ask = _ask(run, f"sed -n 1,2p {saved}/b1.txt", timeout=5000, run_in_background=False)
    assert (ask.status, ask.decided_by, ask.rule, ask.tool_rule_id) == ("allowed", "rule:own:output", "own-output", None)
    assert asks.payload(ask)["allowed_by"] == {"rule": "own-output", "source": "own", "set_by": "", "set_at": None}
    answered = Event.objects.get(type="ask.answered")
    assert (answered.payload["status"], answered.payload["by"], answered.payload["rule"]) == ("allowed", "rule:own:output", "own-output")
    assert not asks.run_waiting(run.pk) and tool_rules.rule_uses(run, saved / "b1.txt") == {}


@pytest.mark.django_db
def test_the_same_read_asks_when_the_run_or_the_call_isnt_one_the_list_names(saved, run, monkeypatch):
    read = f"cat {saved}/b1.txt"

    def status(tool="Bash", **given):
        return asks.file_ask(run, {"tool_name": tool, "input": {"command": read, **given}}).status

    assert status() == "allowed"
    assert {status(run_in_background=True), status(dangerouslyDisableSandbox=True), status(something_new="x"), status("Monitor"),
            status("Read", file_path=f"{saved}/b1.txt"), status(command=None), status(command=["cat", f"{saved}/b1.txt"]),
            status(command={"cat": 1}), status(command="")} == {"pending"}
    assert asks.file_ask(run, {"tool_name": "Bash", "input": {}}).status == "pending"
    for tools in ([], [{"rule": "Read", "source": "fixed", "id": None}], [{"rule": "Bash(cat:*)", "source": "project", "id": 1}]):
        run.allowed_tools = tools  # a run with no Bash
        run.save()
        assert status() == "pending"
    run.allowed_tools = [{"rule": "Bash", "source": "fixed", "id": None}]
    run.session_id = ""  # one whose conversation isn't known
    run.save()
    assert status() == "pending"
    run.session_id = SESSION
    run.save()
    assert status() == "allowed"
    monkeypatch.setattr(own_output, "is_own", lambda *a: 1 / 0)  # an error while it checks
    assert status() == "pending"


@pytest.mark.django_db
def test_a_jobs_manager_gets_nothing_from_it(saved, run):
    run.kind = "manager"
    assert own_output.rule_for(run, "Bash", {"command": f"cat {saved}/b1.txt"}) is None
    assert {e["rule"] for e in jobs.run_tools(jobs.Job(environment="main"), "manager", run.project)[0]}.isdisjoint({"Bash"})
