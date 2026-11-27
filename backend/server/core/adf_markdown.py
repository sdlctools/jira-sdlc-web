"""A Jira description, edited as Markdown (JSW-17): ADF (Atlassian Document Format) to Markdown and back.

Our own small converter, no dependency. What it writes as Markdown:

| ADF | Markdown |
| -- | -- |
| ``paragraph`` | text; a ``hardBreak`` is a line break (one newline, as GitHub's comments: a ``\\`` at a line's end too) |
| ``heading`` 1–6 | ``#`` … ``######`` |
| ``bulletList`` / ``orderedList`` (its ``order``) / ``listItem`` | ``- item`` / ``1. item``, nested by indenting |
| ``codeBlock`` (its ``language``) | a fenced block |
| ``blockquote`` | ``> `` lines |
| ``rule`` | ``---`` |
| marks ``strong``, ``em``, ``strike``, ``code``, ``link`` | ``**b**``, ``*i*`` (or ``_i_``), ``~~s~~``, ```c```, ``[t](url)`` |

**Nothing is dropped silently.** A top-level block that can't be written so (a table, a panel, a mention,
an underline, a link with a title, …) is kept whole as its ADF, a fenced ``adf`` block of one JSON line,
which turns back into the same node on the way in; ``to_markdown`` names what it kept, so the screen
says so. Every block it does write is parsed back and compared first: one that wouldn't come back as
the same ADF is kept as ``adf`` too. What isn't content is normalized away: a node's ``localId``,
empty paragraphs between blocks, adjacent text with the same marks merged, the spaces at a strong,
em or strike run's ends moved outside it.

**Escapes** (JSW-27): a character is escaped only where ``to_adf`` or the Description tab's preview (react-markdown,
GFM, raw HTML shown as its text) would read it otherwise: ``\\``, backticks, ``*``, ``[`` (and ``]`` in a link's
text), ``_`` and ``~`` where they could open or close a run, a line that would start a block (``1\\.``, ``\\-``,
``\\#``: to_adf would read a list or a heading), an autolink or a ``<`` that could hide markup in a tag, a ``<`` that
starts a line (an HTML block), and an entity (``\\&amp;``). A plain tag-like word (``<KEY>``) is written as it is.
"""

import json
import re

FENCE_LANG = "adf"

BLOCKS = {"paragraph", "heading", "bulletList", "orderedList", "listItem", "codeBlock", "blockquote", "rule"}
INLINES = {"text", "hardBreak"}
MARKS = {"strong", "em", "strike", "code", "link"}
# A text node's marks, in the order they open (the outermost first).
MARK_ORDER = {"link": 0, "strong": 1, "em": 2, "strike": 3, "code": 4}
DELIMS = {"strong": "**", "em": "*", "strike": "~~"}
SPACED = {"strong", "em", "strike"}  # their runs' outer spaces move outside them
IGNORED_ATTRS = {"localId"}


class Unrepresentable(Exception):
    """This node can't be written as Markdown: it is kept as its ADF."""


class MarkdownError(ValueError):
    """The Markdown can't be turned into ADF (an ``adf`` block that isn't a JSON node)."""


# --- normal form -----------------------------------------------------------------------------------


def _mark_key(mark: dict):
    return (MARK_ORDER.get(mark.get("type"), 9), mark.get("type") or "", json.dumps(mark.get("attrs") or {}, sort_keys=True))


def _norm_mark(mark: dict) -> dict:
    out = {"type": mark.get("type")}
    if mark.get("attrs"):
        out["attrs"] = dict(mark["attrs"])
    return out


def _norm_inline(nodes: list) -> list:
    """Adjacent text with the same marks as one; a strong/em/strike run's outer spaces outside it."""
    out: list = []
    for node in nodes:
        if node.get("type") != "text":
            out.append(normalize(node))
            continue
        text = node.get("text") or ""
        if not text:
            continue
        marks = sorted((_norm_mark(m) for m in node.get("marks") or []), key=_mark_key)
        pieces = [(text, marks)]
        if any(m["type"] in SPACED for m in marks) and text != text.strip(" "):
            bare = [m for m in marks if m["type"] not in SPACED]
            core = text.strip(" ")
            lead, trail = text[: len(text) - len(text.lstrip(" "))], text[len(text.rstrip(" ")):]
            pieces = [(lead, bare), (core, marks if core else bare), (trail, bare)]
        for piece, piece_marks in pieces:
            if not piece:
                continue
            last = out[-1] if out else None
            if last is not None and last.get("type") == "text" and (last.get("marks") or []) == piece_marks:
                last["text"] += piece
            else:
                out.append({"type": "text", "text": piece, **({"marks": piece_marks} if piece_marks else {})})
    return out


def _trim(nodes: list) -> list:
    """No spaces at a paragraph's edges, nor around its line breaks (outside code): Markdown has none;
    nor a line break at its end, which shows nothing."""
    nodes = [dict(n) for n in nodes]
    while nodes and nodes[-1].get("type") == "hardBreak":
        nodes.pop()
    for i, node in enumerate(nodes):
        if node.get("type") != "text" or any(m.get("type") == "code" for m in node.get("marks") or []):
            continue
        if i == 0 or nodes[i - 1].get("type") == "hardBreak":
            node["text"] = node["text"].lstrip(" ")
        if i == len(nodes) - 1 or nodes[i + 1].get("type") == "hardBreak":
            node["text"] = node["text"].rstrip(" ")
    return [n for n in nodes if n.get("type") != "text" or n["text"]]


def _inline_block(nodes: list) -> list:
    return _trim(_norm_inline(nodes))


def normalize(node: dict) -> dict:
    """``node`` without what isn't content: the form the Markdown parser gives back."""
    kind = node.get("type")
    out: dict = {"type": kind}
    if kind == "text":
        out["text"] = node.get("text") or ""
        if node.get("marks"):
            out["marks"] = sorted((_norm_mark(m) for m in node["marks"]), key=_mark_key)
        return out
    attrs = {k: v for k, v in (node.get("attrs") or {}).items() if k not in IGNORED_ATTRS}
    if kind == "orderedList":
        attrs["order"] = attrs.get("order") or 1
    if kind == "codeBlock" and not attrs.get("language"):
        attrs.pop("language", None)
    if attrs:
        out["attrs"] = attrs
    for key, value in node.items():
        if key not in ("type", "attrs", "content", "text"):
            out[key] = value  # block marks (alignment), anything else: kept, so it won't compare equal
    content = node.get("content")
    if kind in ("paragraph", "heading"):
        out["content"] = _inline_block(content or [])
    elif kind == "codeBlock":
        text = "".join(c.get("text") or "" for c in content or [] if c.get("type") == "text")
        if len(content or []) != len([c for c in content or [] if c.get("type") == "text" and not c.get("marks")]):
            out["content"] = [normalize(c) for c in content or []]  # not plain text: won't compare equal
        else:
            out["content"] = [{"type": "text", "text": text}] if text else []
    elif content is not None or kind in ("doc", "bulletList", "orderedList", "listItem", "blockquote"):
        out["content"] = [normalize(c) for c in content or []]
    return out


def _empty_paragraph(node: dict) -> bool:
    return node.get("type") == "paragraph" and not node.get("content") and set(node) <= {"type", "content", "attrs"}


# --- ADF → Markdown --------------------------------------------------------------------------------


# Escapes (JSW-27): only what ``to_adf`` or the Description tab's preview (react-markdown with GFM, raw HTML shown as
# its text: ``MarkdownText``'s ``htmlAsText``) would otherwise read differently, so the editor reads as written.
AUTOLINK_RE = re.compile(r"<(?:[A-Za-z][A-Za-z0-9+.-]{1,31}:[^<>\x00-\x20]*|[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9]"
                         r"(?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*)>")
ENTITY_RE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});")
TAG_UNSAFE = set("\\`*_[]~&\"'\n")


def _tag_like(text: str, i: int) -> bool:
    """Whether the ``<`` at ``text[i]`` needs its escape: an autolink (the preview links it), or anything an HTML tag
    could hide markup in. A plain tag-like word (``<KEY>``, ``<user>``, ``</b>``) doesn't: ``to_adf`` reads it as text,
    and so does the preview, which shows raw HTML as its text."""
    nxt = text[i + 1] if i + 1 < len(text) else ""
    if not (nxt.isalpha() or nxt in "/!?"):
        return nxt == ""  # ``a < b`` is never a tag; one at the node's end might open one with the next node
    end = text.find(">", i)
    if end == -1:
        return True  # it might close in a later node, around markup
    return bool(AUTOLINK_RE.match(text, i)) or bool(TAG_UNSAFE.intersection(text[i:end + 1]))


def _escape(text: str, *, in_link: bool = False) -> str:
    out = []
    for i, c in enumerate(text):
        prev = text[i - 1] if i > 0 else ""
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if c in "\\`*[" or (c == "]" and in_link):  # a bare ``]`` closes nothing: every ``[`` of the text is escaped
            out.append("\\" + c)
        elif c == "_" and not (prev.isalnum() and nxt.isalnum()):
            out.append("\\_")
        elif c == "~" and (i == 0 or i == len(text) - 1 or "~" in (prev, nxt)):  # an edge may touch a ~~
            out.append("\\~")
        elif c == "<" and _tag_like(text, i):
            out.append("\\<")
        elif c == "&" and ENTITY_RE.match(text, i):  # the preview would show ``&amp;`` as ``&``
            out.append("\\&")
        else:
            out.append(c)
    return "".join(out)


def _escape_line_starts(text: str) -> str:
    """A line that would start a block (``# x``, ``- x``, ``1. x`` as a paragraph's text: ``to_adf`` would read a
    heading or a list), escaped; and a ``<`` that starts a line, which the preview could read as an HTML block."""
    lines = []
    for line in text.split("\n"):
        if _starts_block(line):
            digits = re.match(r"\d*", line).group(0)
            line = digits + "\\" + line[len(digits):]
        elif line.startswith("<") and (len(line) == 1 or line[1].isalpha() or line[1] in "/!?"):
            line = "\\" + line
        lines.append(line)
    return "\n".join(lines)


def _code_span(text: str) -> str:
    longest = max((len(r) for r in re.findall(r"`+", text)), default=0)
    ticks = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") or (text.startswith(" ") and text.endswith(" ") and text.strip()) else ""
    return f"{ticks}{pad}{text}{pad}{ticks}"


def _link_target(href: str) -> str:
    if not href or any(c in href for c in "<>\n"):
        raise Unrepresentable("link")
    if " " in href or href.count("(") != href.count(")"):
        return f"<{href}>"
    return href


def _close(mark: dict, delim: str) -> str:
    if mark["type"] == "link":
        attrs = mark.get("attrs") or {}
        if set(attrs) != {"href"}:
            raise Unrepresentable("link")
        return f"]({_link_target(attrs['href'])})"
    return delim


def _inline_md(nodes: list, *, breaks: bool = True) -> str:
    out: list[str] = []
    stack: list[tuple[dict, str]] = []  # the open marks and the delimiter each opened with

    def close_to(depth: int):
        while len(stack) > depth:
            out.append(_close(*stack.pop()))

    for node in nodes:
        kind = node.get("type")
        if kind == "hardBreak":
            if not breaks:
                raise Unrepresentable("hardBreak")
            close_to(0)
            out.append("\n")
            continue
        if kind != "text":
            raise Unrepresentable(kind or "?")
        text = node.get("text") or ""
        if "\n" in text:
            raise Unrepresentable("text")
        marks = node.get("marks") or []
        for m in marks:
            if m.get("type") not in MARKS:
                raise Unrepresentable(m.get("type") or "?")
        code = any(m["type"] == "code" for m in marks)
        outer = [m for m in marks if m["type"] != "code"]
        if code and any(m["type"] != "link" for m in outer):
            raise Unrepresentable("code")
        depth = 0
        while depth < len(stack) and depth < len(outer) and stack[depth][0] == outer[depth]:
            depth += 1
        close_to(depth)
        for m in outer[depth:]:
            delim = "[" if m["type"] == "link" else DELIMS[m["type"]]
            if delim == "*" and out and out[-1].endswith("*"):
                delim = "_"  # ``**a***b*`` would read as one run
            out.append(delim)
            stack.append((m, delim))
        in_link = any(m["type"] == "link" for m, _ in stack)
        out.append(_code_span(text) if code else _escape(text, in_link=in_link))
    close_to(0)
    return "".join(out)


def _fence(text: str, info: str = "") -> str:
    longest = max((len(r) for r in re.findall(r"^ {0,3}(`{3,})", text, re.M)), default=2)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}{info}\n{text}\n{ticks}" if text else f"{ticks}{info}\n{ticks}"


def _indent(text: str, first: str, rest: str) -> str:
    lines = text.split("\n")
    return "\n".join([first + lines[0]] + [(rest + ln) if ln else "" for ln in lines[1:]])


def _blocks_md(nodes: list, *, tight: bool = False) -> str:
    """Blocks inside a container, a blank line apart (in a list item, ``tight``: a nested list right under
    its line); two lists of a kind in a row get the other marker, so they don't read as one."""
    out, prev, alt = "", None, False
    for node in nodes:
        kind = node.get("type")
        alt = (not alt) if kind == prev and kind in ("bulletList", "orderedList") else False
        text = _block_md(node, alt=alt)
        if prev is None:
            out = text
        else:
            out += ("\n" if tight and prev == "paragraph" and kind in ("bulletList", "orderedList") else "\n\n") + text
        prev = kind
    return out


def _block_md(node: dict, *, alt: bool = False) -> str:
    kind = node.get("type")
    if kind not in BLOCKS or set(node) - {"type", "attrs", "content"}:
        raise Unrepresentable(kind or "?")
    attrs = node.get("attrs") or {}
    content = node.get("content") or []
    if kind == "paragraph":
        if attrs:
            raise Unrepresentable("paragraph")
        return _escape_line_starts(_inline_md(content))
    if kind == "heading":
        level = attrs.get("level")
        if set(attrs) != {"level"} or level not in range(1, 7):
            raise Unrepresentable("heading")
        text = _inline_md(content, breaks=False)
        return "#" * level + (" " + text if text else "")
    if kind == "codeBlock":
        language = attrs.get("language") or ""
        if set(attrs) - {"language"} or not re.fullmatch(r"[A-Za-z0-9_+.#-]*", language) or language == FENCE_LANG:
            raise Unrepresentable("codeBlock")
        return _fence("".join(c.get("text") or "" for c in content), language)
    if kind == "rule":
        return "---"
    if kind == "blockquote":
        if attrs:
            raise Unrepresentable("blockquote")
        return "\n".join(f"> {ln}" if ln else ">" for ln in _blocks_md(content).split("\n"))
    if kind in ("bulletList", "orderedList"):
        start = attrs.get("order", 1) if kind == "orderedList" else 1
        if set(attrs) - ({"order"} if kind == "orderedList" else set()) or not isinstance(start, int) or start < 0:
            raise Unrepresentable(kind)
        items = []
        for i, item in enumerate(content):
            if item.get("type") != "listItem" or item.get("attrs") or not item.get("content"):
                raise Unrepresentable("listItem")
            marker = ("* " if alt else "- ") if kind == "bulletList" else f"{start + i}{')' if alt else '.'} "
            items.append(_indent(_blocks_md(item["content"], tight=True), marker, " " * len(marker)))
        return "\n".join(items)
    raise Unrepresentable(kind)


def unsupported(node: dict) -> list[str]:
    """The node and mark types under ``node`` this converter doesn't write, in order, once each."""
    found: list[str] = []

    def walk(n: dict):
        kind = n.get("type") or "?"
        if kind not in BLOCKS | INLINES:
            found.append(kind)
        for m in n.get("marks") or []:
            if m.get("type") not in MARKS:
                found.append(m.get("type") or "?")
        for c in n.get("content") or []:
            if isinstance(c, dict):
                walk(c)

    walk(node)
    return list(dict.fromkeys(found))


def kept_block(node: dict) -> str:
    return _fence(json.dumps(node, ensure_ascii=False), FENCE_LANG)


def to_markdown(doc: dict | None) -> tuple[str, list[str]]:
    """``(markdown, kept)``: ``doc`` as Markdown, and what it kept as ADF (``adf`` blocks), by type
    (``formatting`` when every type is supported but the block wouldn't come back the same)."""
    if not isinstance(doc, dict):
        return "", []
    parts: list[str] = []
    kept: list[str] = []
    prev, alt = None, False
    for node in doc.get("content") or []:
        if not isinstance(node, dict):
            continue
        norm = normalize(node)
        if _empty_paragraph(norm):
            continue
        kind = norm.get("type")
        alt = (not alt) if kind == prev and kind in ("bulletList", "orderedList") else False
        try:
            text = _block_md(norm, alt=alt)
            if _parse_blocks(text.split("\n")) != [norm]:
                raise Unrepresentable("formatting")
        except Unrepresentable:
            text = kept_block(node)
            kept += unsupported(node) or ["formatting"]
            kind = None  # an adf block between two lists keeps them apart
        parts.append(text)
        prev = kind
    return "\n\n".join(parts), list(dict.fromkeys(kept))


# --- Markdown → ADF --------------------------------------------------------------------------------


FENCE_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})[ \t]*([^`\s]*)[^`]*$")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
RULE_RE = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
QUOTE_RE = re.compile(r"^ {0,3}> ?(.*)$")
ITEM_RE = re.compile(r"^( {0,3})([-+*]|(\d{1,9})([.)]))(?:( +)(.*))?$")


def _blank(line: str) -> bool:
    return not line.strip()


def _item(line: str):
    """``(kind, marker char, start, content indent, rest)`` of a list item's first line, else None."""
    m = ITEM_RE.match(line)
    if not m:
        return None
    indent, marker, number, delim, spaces, rest = m.groups()
    spaces, rest = spaces or "", rest or ""
    if not rest:
        spaces = " "  # an empty item: its content starts one past the marker
    elif len(spaces) > 4:
        rest = spaces[1:] + rest
        spaces = " "
    width = len(indent) + len(marker) + len(spaces)
    if number is not None:
        return "ordered", delim, int(number), width, rest
    return "bullet", marker, 1, width, rest


def _starts_block(line: str) -> bool:
    return bool(FENCE_RE.match(line) or HEADING_RE.match(line) or RULE_RE.match(line) or QUOTE_RE.match(line) or _item(line))


def _leading(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _parse_blocks(lines: list[str], first_line: int = 1) -> list[dict]:
    out: list[dict] = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if _blank(line):
            i += 1
            continue
        if m := FENCE_RE.match(line):
            indent, fence, info = len(m.group(1)), m.group(2), m.group(3)
            body, j = [], i + 1
            while j < n:
                close = lines[j].strip()
                if close and set(close) == {fence[0]} and len(close) >= len(fence) and _leading(lines[j]) < 4:
                    break
                cut = min(indent, _leading(lines[j]))
                body.append(lines[j][cut:])
                j += 1
            text = "\n".join(body)
            if info == FENCE_LANG:
                out.append(_adf_node(text, first_line + i))
            else:
                node: dict = {"type": "codeBlock", "content": [{"type": "text", "text": text}] if text else []}
                if info:
                    node["attrs"] = {"language": info}
                out.append(node)
            i = j + 1
            continue
        if m := HEADING_RE.match(line):
            out.append({"type": "heading", "attrs": {"level": len(m.group(1))}, "content": _inline_block(_inline(m.group(2) or ""))})
            i += 1
            continue
        if RULE_RE.match(line):
            out.append({"type": "rule"})
            i += 1
            continue
        if QUOTE_RE.match(line):
            body, j = [], i
            while j < n and (m := QUOTE_RE.match(lines[j])):
                body.append(m.group(1))
                j += 1
            out.append({"type": "blockquote", "content": _parse_blocks(body, first_line + i)})
            i = j
            continue
        if first := _item(line):
            kind, char = first[0], first[1]
            items, j = [], i
            while j < n and (item := _item(lines[j])) and item[0] == kind and item[1] == char:
                width, body, start_line = item[3], [item[4]], j
                j += 1
                while j < n:
                    nxt = lines[j]
                    if _blank(nxt):
                        body.append("")
                    elif _leading(nxt) >= width:
                        body.append(nxt[width:])
                    elif body[-1] != "" and not _starts_block(nxt):
                        body.append(nxt.strip())  # a paragraph's lazy continuation
                    else:
                        break
                    j += 1
                while body and body[-1] == "":
                    body.pop()  # blank lines before the next item, or after the list
                content = _parse_blocks(body, first_line + start_line)
                items.append({"type": "listItem", "content": content or [{"type": "paragraph", "content": []}]})
            if kind == "bullet":
                out.append({"type": "bulletList", "content": items})
            else:
                out.append({"type": "orderedList", "attrs": {"order": first[2]}, "content": items})
            i = j
            continue
        para, j = [line.strip()], i + 1
        while j < n and not _blank(lines[j]) and not _starts_block(lines[j]):
            para.append(lines[j].strip())
            j += 1
        out.append({"type": "paragraph", "content": _inline_block(_inline("\n".join(para)))})
        i = j
    return out


def _adf_node(text: str, line: int) -> dict:
    try:
        node = json.loads(text)
    except json.JSONDecodeError as exc:
        raise MarkdownError(f"line {line}: the ```{FENCE_LANG} block isn't valid JSON ({exc.msg})") from exc
    if not isinstance(node, dict) or not isinstance(node.get("type"), str):
        raise MarkdownError(f"line {line}: the ```{FENCE_LANG} block must hold one ADF node (an object with a type)")
    return node


# Inline: a tree of ("text", s) | ("code", s) | ("break",) | ("link", href, children) | ("mark", type, children)
# | ["delim", char, count, can_open, can_close, original count] (a list: its count goes down as it is used).

TICKS = re.compile(r"`+")
PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")


def _flanking(prev: str, nxt: str) -> tuple[bool, bool]:
    left = nxt != "" and not nxt.isspace() and (nxt not in PUNCT or prev == "" or prev.isspace() or prev in PUNCT)
    right = prev != "" and not prev.isspace() and (prev not in PUNCT or nxt == "" or nxt.isspace() or nxt in PUNCT)
    return left, right


def _link_end(s: str, i: int):
    """``(text end, href, after)`` for a link whose ``[`` is at ``i``, else None."""
    depth, j = 0, i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "`":
            run = re.match(r"`+", s[j:]).group(0)
            close = s.find(run, j + len(run))
            j = close + len(run) if close != -1 else j + len(run)
            continue
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                break
        j += 1
    else:
        return None
    if j + 1 >= len(s) or s[j + 1] != "(":
        return None
    k = j + 2
    if k < len(s) and s[k] == "<":
        end = s.find(">", k)
        if end == -1 or "\n" in s[k:end] or end + 1 >= len(s) or s[end + 1] != ")":
            return None
        return j, s[k + 1:end], end + 2
    depth, start = 0, k
    while k < len(s):
        c = s[k]
        if c.isspace():
            return None
        if c == "\\" and k + 1 < len(s) and s[k + 1] in PUNCT:
            k += 2
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            if depth == 0:
                break
            depth -= 1
        k += 1
    else:
        return None
    href = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", s[start:k])
    return (j, href, k + 1) if href else None


def _tokens(s: str) -> list:
    items: list = []
    buf: list[str] = []

    def flush():
        if buf:
            items.append(("text", "".join(buf)))
            buf.clear()

    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c == "\\" and i + 1 < n and s[i + 1] in PUNCT:
            buf.append(s[i + 1])
            i += 2
        elif c == "\\" and i + 1 < n and s[i + 1] == "\n":
            flush()
            items.append(("break",))
            i += 2
        elif c == "\n":
            while buf and buf[-1] == " ":
                buf.pop()
            flush()
            items.append(("break",))
            i += 1
            while i < n and s[i] == " ":
                i += 1
        elif c == "`":
            run = re.match(r"`+", s[i:]).group(0)
            close, at = -1, i + len(run)
            while (m := TICKS.search(s, at)) is not None:
                if len(m.group(0)) == len(run):
                    close = m.start()
                    break
                at = m.end()
            if close == -1:
                buf.append(run)
                i += len(run)
                continue
            flush()
            code = s[i + len(run):close].replace("\n", " ")
            if len(code) >= 2 and code[0] == " " and code[-1] == " " and code.strip():
                code = code[1:-1]
            items.append(("code", code))
            i = close + len(run)
        elif c == "[" and (link := _link_end(s, i)):
            end, href, after = link
            flush()
            items.append(("link", href, _tokens(s[i + 1:end])))
            i = after
        elif c in "*_~":
            run = re.match(re.escape(c) + "+", s[i:]).group(0)
            prev = s[i - 1] if i > 0 else ""
            nxt = s[i + len(run)] if i + len(run) < n else ""
            if c == "~" and len(run) != 2:
                buf.append(run)
                i += len(run)
                continue
            left, right = _flanking(prev, nxt)
            if c == "_":
                can_open = left and (not right or prev in PUNCT)
                can_close = right and (not left or nxt in PUNCT)
            else:
                can_open, can_close = left, right
            flush()
            items.append(["delim", c, len(run), can_open, can_close, len(run)])
            i += len(run)
        else:
            buf.append(c)
            i += 1
    flush()
    return _emphasis(items)


def _emphasis(items: list) -> list:
    """CommonMark's delimiter run processing, cut down: ``*``/``_`` (one: em, two: strong), ``~~`` (strike)."""
    def delim(x):
        return isinstance(x, list) and x[0] == "delim" and x[2] > 0

    i = 0
    while i < len(items):
        closer = items[i]
        if not (delim(closer) and closer[4]):
            i += 1
            continue
        found = None
        for j in range(i - 1, -1, -1):
            opener = items[j]
            if not (delim(opener) and opener[3] and opener[1] == closer[1]):
                continue
            if closer[1] != "~" and (opener[4] or closer[3]) and (opener[5] + closer[5]) % 3 == 0 \
                    and not (opener[5] % 3 == 0 and closer[5] % 3 == 0):
                continue
            found = j
            break
        if found is None:
            i += 1
            continue
        opener = items[found]
        use = 2 if closer[1] == "~" or (opener[2] >= 2 and closer[2] >= 2) else 1
        kind = "strike" if closer[1] == "~" else ("strong" if use == 2 else "em")
        group = ("mark", kind, items[found + 1:i])
        opener[2] -= use
        closer[2] -= use
        items[found + 1:i] = [group]
        i = found + 2  # the closer, now just after the group
        if opener[2] == 0:
            del items[found]
            i -= 1
        if closer[2] == 0:
            del items[i]
    return items


def _flatten(items: list, marks: list[dict]) -> list[dict]:
    out: list[dict] = []
    for item in items:
        if isinstance(item, list):  # an unused delimiter: its characters
            item = ("text", item[1] * item[2])
        kind = item[0]
        if kind == "break":
            out.append({"type": "hardBreak"})
        elif kind in ("text", "code"):
            ms = marks + [{"type": "code"}] if kind == "code" else marks
            if kind == "code":
                ms = [m for m in ms if m["type"] in ("link", "code")]  # ADF: code goes with a link only
            if item[1]:
                out.append({"type": "text", "text": item[1], "marks": ms})
        elif kind == "link":
            out += _flatten(item[2], [m for m in marks if m["type"] != "link"] + [{"type": "link", "attrs": {"href": item[1]}}])
        elif kind == "mark":
            out += _flatten(item[2], marks if any(m["type"] == item[1] for m in marks) else marks + [{"type": item[1]}])
    return out


def _inline(s: str) -> list[dict]:
    nodes = _flatten(_tokens(s), [])
    for node in nodes:
        if node.get("type") == "text":
            if node["marks"]:
                node["marks"] = sorted(node["marks"], key=_mark_key)
            else:
                del node["marks"]
    return nodes


def to_adf(markdown: str) -> dict:
    """``markdown`` as an ADF doc; ``MarkdownError`` when an ``adf`` block isn't one node of JSON."""
    lines = (markdown or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return {"type": "doc", "version": 1, "content": _parse_blocks(lines)}
