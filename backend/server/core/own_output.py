"""A run reads its own saved output without a card (backlog 1062): the whole list of what passes.

When a command prints a lot, Claude Code saves the output in a file of that conversation. The run then reads the file piece
by piece, and Claude Code asks before the reads it takes for an edit under ``~/.claude``, which it guards: no setting lifts
that, only the answer to its question does. So the app answers yes, on the server, where a rule is checked
(``tool_rules.rule_for``), to a command that is such a read and nothing else.

Which reads it asks for is Claude Code's, and changes with its version: 2.1.358 asks for a ``sed`` with a ``/pattern/`` (asks
479 and 482) and lets a plain ``cat``, ``head`` or ``sed -n 1,5p`` through by itself, of another conversation's file too. What it
lets through never reaches this check, which neither opens nor closes it.

**The list** (the user's decision, 30 December 2026; nothing is added to it without them). A read passes by itself only
when all of these are true:

(a) The run is one that may use Bash already. A run that has no Bash gets nothing from this, and neither does a job's
    manager.
(b) The file belongs to this run's own conversation. It lies directly in that conversation's folder of saved outputs
    (``<Claude's projects folder>/<folder>/<the run's session id>/tool-results/<file>``), it is written with its full path,
    it exists, and it is an ordinary file. It is not a link, no folder on the way to it is a link, and it has no second
    name elsewhere (a hard link).
(c) The command is one line: one program that reads that one file, and after it, if wanted, more programs joined by ``|``
    that only filter what comes through. Those name no file.
(d) The programs are only these, with only these options:

    | program | options |
    | -- | -- |
    | ``cat`` | none |
    | ``head``, ``tail`` | how many lines or characters: ``-n N``, ``-c N``, ``-N``, and tail's ``+N`` (``-n +N``). Never ``tail -f``, which waits for more |
    | ``sed`` | only as ``sed -n`` (also with ``-E``) and only to print: a line number, the last line (``$``), a ``/pattern/``, or a range of two of these, followed by ``p``. More than one, separated by ``;`` inside the quotes, is fine |
    | ``grep`` | one pattern, with ``-n -i -v -c -o -w -x -h -E -F``, and ``-A -B -C -m`` with a number |
    | ``cut`` | ``-c``, ``-d``, ``-f``, ``-s`` |
    | ``wc`` | ``-l -w -c -m`` |

(e) Every word is plain characters or a quoted text in which the shell changes nothing.

So these always ask: jq, python, awk, sort and every other program; every option not named above; writing anywhere (``>``,
``>>``, ``tee``, sed's ``w`` and ``e``); a second command (``;`` ``&&`` ``||`` ``&`` or a new line); a command inside a
command (``$(…)`` or backquotes); a variable, ``~`` or ``*``; a read in the background.

Each read that passes is recorded on the run and shown there in one line. Nothing passes silently.

**How it is held.** By what is allowed, never by what is forbidden: a word, an option or a pattern that isn't known here
asks, and so does an error while checking. Where the list leaves room, the narrower reading:

- (a) is Bash among the tools the run uses without asking (``Run.allowed_tools``). A job's agent with the shell box alone,
  whose every other command is a card, asks for this too; so does a run from before its tools were recorded.
- (b)'s names are the ones Claude Code gives (letters, digits, ``-``, ``_``, ``.``, no dot first), so no ``..``, ``.``, doubled
  ``/`` or space can stand in the path. The whole path is plain ASCII: a home folder of another alphabet asks.
- (e) is one or the other: a word made of joined pieces (``'a''b'``, ``c'a't``) asks, since a shell can read two quotes side
  by side as a quote mark (zsh with ``RC_QUOTES``). One joined form is left, cut's delimiter, one quoted character: ``-d' '``.
- Options stand before the pattern and the file (GNU's programs also take them after, others read them as files there). A
  value may be joined to its option (``-c1-500``, ``-n60``) and flags to each other (``-nE``), never flags to a value (``-nA5``).
- A sed pattern has no ``/`` inside brackets, where seds differ on whether it ends the pattern, no backslash there, and
  after a backslash only a mark or one of ``n s S w W b B < >``.
- A letter outside ASCII (Hebrew, a dash) may stand in a pattern, never right before a backslash: in a locale of another
  alphabet (GBK, Shift JIS, …) its last byte and the plain character after it can be one letter, and the backslash would be
  gone. None of those alphabets takes a quote, a blank or a ``/`` that way, so no word and no pattern ends elsewhere there:
  the command may print other lines of the same file, or none, and does nothing else (the tests read it in fourteen of
  them).
- A line is at most 1,000 characters (``LINE_MAX``), four times the longest read found in a PC's past conversations.
- ``head`` and ``tail`` are told how many once: some read a second one (``tail -5 -n +2``) as a file's name.
- A quoted text has no control character but a tab, and a word doesn't start with ``=`` (zsh would look a program up).

**What this can't close**, and what using it takes:

- **The file is looked at before the command runs.** Between the two, a moment, something could put a link in its place, or
  in a folder's. It takes a process that already runs as this user, outside the command, and hits that moment. Such a
  process can read the other file itself.
- **A program is what the shell finds under its name.** An alias or a function in the user's shell profile, or a program put
  before it on the ``PATH``, would run instead. It takes writing one of those first, which Claude Code asks about or which
  is a command of the run already.
"""

from __future__ import annotations

import logging
import os
import re
import stat

from .conversation_sync import claude_projects_dir
from .models import Run

log = logging.getLogger(__name__)

# What allowed it (``RunAsk.decided_by`` ``rule:own:output``): the app itself, never a rule a human sets (as jsw's).
RULE = {"rule": "own-output", "source": "own", "id": "output"}
# Longer than any honest read: the longest found in a PC's past conversations had 232 characters. A longer one asks before a
# pattern sees it.
LINE_MAX = 1000

# Python lets nothing else of the app run while a pattern is tried, so none may take long (JSW-176's first review: one that
# could read ``[^a]`` in two ways held the whole app for 30 seconds with 26 of them). So every repetition here is one that
# never gives back what it took (``++``, ``*+``, ``?+``), which leaves one way to read a text, and every pattern stands here,
# not in a function: the tests try each with a growing text.

# (e) A word: plain characters, or one quoted text with nothing in it the shell expands, never the two joined, but for
# cut's delimiter (``-d' '``), one quoted character. It ends at a blank, a ``|`` or the line's end.
_SINGLE = r"[^'\x00-\x08\x0a-\x1f\x7f]"
_DOUBLE = r'[^"$`\\!\x00-\x08\x0a-\x1f\x7f]'
WORD = re.compile(r"(?:(?!=)[A-Za-z0-9_./:=,@%+-]++"
                  rf"|'{_SINGLE}*+'|\"{_DOUBLE}*+\""
                  rf"|-d(?:'{_SINGLE}'|\"{_DOUBLE}\"))(?![^ \t|])")

# (b) Where it lies under Claude's projects folder, its names as Claude Code gives them (``conversation_sync.encode``; a
# session's id is a uuid): the project's folder, the session's, the file.
PLACE = re.compile(r"/[A-Za-z0-9-]++/([A-Za-z0-9-]++)/tool-results/[A-Za-z0-9_-][A-Za-z0-9._-]*+")

# (d) sed's script: an address is a line, the last one or a pattern; one or two of them, then p; more after a ;.
_PATTERN = (r"/(?:[^/\\\[\]\x80-\U0010ffff]"                         # a plain character
            r"|[^\x00-\x7f](?!\\)"                                    # any other letter, but right before a backslash
            r"|\\[/.*\[\]^$\\(){}+?|nsSwWbB<>]"                       # one after a backslash
            r"|\[\^?+(?:[^/\\\[\]]|\[:[a-z]++:\])++\])++/")            # one of several, [:space:] and the like among them
_ADDRESS = rf"(?:[0-9]++|\$|{_PATTERN})"
_PRINT = rf"{_ADDRESS}(?:,{_ADDRESS})?+p"
SED = re.compile(rf"{_PRINT}(?: *+; *+{_PRINT})*+")

NUMBER, FROM, RANGES, ONE, ANY = (re.compile(p, re.S) for p in ("[0-9]++", r"\+?+[0-9]++", "[0-9,-]++", ".", ".*+"))
# (d) Each program: its flags, its options with what their value may be, and what its one operand (beside the file) may be.
PROGRAMS: dict[str, tuple[str, dict[str, re.Pattern], re.Pattern | None]] = {
    "cat": ("", {}, None),
    "head": ("", {"n": NUMBER, "c": NUMBER}, None),
    "tail": ("", {"n": FROM, "c": FROM}, None),
    "sed": ("nE", {}, SED),
    "grep": ("nivcowxhEF", {"A": NUMBER, "B": NUMBER, "C": NUMBER, "m": NUMBER}, ANY),
    "cut": ("s", {"c": RANGES, "f": RANGES, "d": ONE}, None),
    "wc": ("lwcm", {}, None),
}


def pipeline(line: str) -> list[list[str]] | None:
    """The line as the shell would split it: the words of each program (their quotes removed), the programs joined by
    ``|``; None for a line with anything else in it."""
    programs, words, i = [], [], 0
    while True:
        while i < len(line) and line[i] in " \t":
            i += 1
        if i == len(line) or line[i] == "|":
            programs.append(words)
            if i == len(line):
                return programs
            words, i = [], i + 1
            continue
        word = WORD.match(line, i)
        if word is None:
            return None
        mark = word[0][-1]  # a quoted text holds none of its own marks, so taking them out leaves the text
        words.append(word[0].replace(mark, "") if mark in "'\"" else word[0])
        i = word.end()


def operands(words: list[str]) -> list[str] | None:
    """What a program of ``PROGRAMS`` is given after its options; None when it isn't one, or an option isn't in the list."""
    if not words or words[0] not in PROGRAMS:
        return None
    name, rest, given = words[0], words[1:], set()
    flags, valued, _ = PROGRAMS[name]
    counted = False
    while rest and rest[0].startswith("-"):
        option, rest = rest[0][1:], rest[1:]
        if name in ("head", "tail"):  # each of their options says how many: one of them
            if counted:
                return None
            counted = True
            if NUMBER.fullmatch(option):  # -N
                continue
        if option and all(letter in flags for letter in option):
            given |= set(option)
            continue
        if option[:1] not in valued:  # an unknown one, a long one, a lone dash
            return None
        value = option[1:]
        if not value:
            if not rest:
                return None
            value, rest = rest[0], rest[1:]
        if not valued[option[0]].fullmatch(value):
            return None
    if name == "sed" and "n" not in given:
        return None
    return None if any(word.startswith("-") for word in rest) else rest


def read_file(line: str) -> str | None:
    """(c), (d), (e): the one file ``line`` reads when it is only such a read; None otherwise."""
    if len(line) > LINE_MAX:
        return None
    programs = pipeline(line)
    if programs is None:
        return None
    path = None
    for i, words in enumerate(programs):
        rest = operands(words)
        if rest is None:
            return None
        if (wanted := PROGRAMS[words[0]][2]) is not None:  # sed's script, grep's pattern
            if not rest or not wanted.fullmatch(rest[0]):
                return None
            rest = rest[1:]
        if len(rest) != (1 if i == 0 else 0):  # the first reads the file; no other names one
            return None
        if i == 0:
            path = rest[0]
    return path


def is_own(path: str, session: str) -> bool:
    """(b): whether ``path`` is a saved output of the conversation ``session``, as the disk is now."""
    root = os.fspath(claude_projects_dir())
    at = PLACE.fullmatch(path, len(root)) if path.isascii() and path.startswith(root) else None
    if at is None or at[1] != session or os.path.realpath(path) != path:  # realpath: a link anywhere on the way
        return False
    try:
        found = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(found.st_mode) and found.st_nlink == 1


def has_bash(run: Run) -> bool:
    """(a): whether the run uses Bash without asking, and isn't a job's manager."""
    return run.kind != "manager" and any(e.get("rule") == "Bash" for e in run.allowed_tools or [])


def rule_for(run: Run, tool_name: str, tool_input: dict) -> dict | None:
    """``RULE`` when this ask of ``run`` is a read of its own saved output (the module's list), else None: a card. An error
    while it checks is a card too."""
    try:
        if tool_name != "Bash" or not run.session_id or not has_bash(run):
            return None
        # A read in the background, one outside the sandbox, or a field that isn't known here: a card.
        if any(value for key, value in tool_input.items() if key not in ("command", "description", "timeout")):
            return None
        path = read_file(tool_input["command"])
        return dict(RULE) if path is not None and is_own(path, run.session_id) else None
    except Exception:  # noqa: BLE001 - whatever goes wrong, the human is asked
        log.warning("own_output: run %s's command could not be checked, so it asks", run.pk, exc_info=True)
        return None
