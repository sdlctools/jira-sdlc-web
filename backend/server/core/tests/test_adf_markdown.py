"""JSW-17: a Jira description edited as Markdown, ADF → Markdown → ADF."""

import json
import random
from pathlib import Path

import pytest

from core.adf_markdown import MarkdownError, normalize, to_adf, to_markdown


def t(text, *marks, href=None):
    node = {"type": "text", "text": text}
    ms = [{"type": m} for m in marks]
    if href:
        ms.insert(0, {"type": "link", "attrs": {"href": href}})
    if ms:
        node["marks"] = ms
    return node


def p(*content):
    return {"type": "paragraph", "content": list(content)}


def doc(*content):
    return {"type": "doc", "version": 1, "content": list(content)}


def bullets(*items):
    return {"type": "bulletList", "content": [{"type": "listItem", "content": list(i)} for i in items]}


def ordered(start, *items):
    return {"type": "orderedList", "attrs": {"order": start}, "content": [{"type": "listItem", "content": list(i)} for i in items]}


RICH = doc(
    {"type": "heading", "attrs": {"level": 2}, "content": [t("Goal")]},
    p(t("Read "), t("the issue", "strong"), t(", edit it "), t("if needed", "em"), t(", "), t("not this", "strike"),
      t("; run "), t("jira.sh issue edit", "code"), t(" (see "), t("the docs", href="https://example.com/a_b"), t(").")),
    p(t("line one"), {"type": "hardBreak"}, t("line two")),
    bullets([p(t("first"))], [p(t("second")), bullets([p(t("nested"))])]),
    ordered(3, [p(t("three"))], [p(t("four"))]),
    {"type": "codeBlock", "attrs": {"language": "python"}, "content": [{"type": "text", "text": "def f():\n    return 1\n"}]},
    {"type": "blockquote", "content": [p(t("quoted"))]},
    {"type": "rule"},
)

RICH_MD = """## Goal

Read **the issue**, edit it *if needed*, ~~not this~~; run `jira.sh issue edit` (see [the docs](https://example.com/a_b)).

line one
line two

- first
- second
  - nested

3. three
4. four

```python
def f():
    return 1

```

> quoted

---"""


def roundtrip(d):
    md, kept = to_markdown(d)
    return md, kept, to_adf(md)


def test_the_supported_nodes_read_as_markdown_and_come_back_the_same():
    md, kept, back = roundtrip(RICH)
    assert md == RICH_MD
    assert kept == []
    assert back == normalize(RICH)


def test_markdown_a_human_writes_becomes_adf():
    back = to_adf("# Title\n\n_italic_ and ***both***, snake_case and ~/path, 2 * 3 * 4\nnext line\n\n"
                  "* star item\n+ plus item\n\n1) one\n2) two\n\n[a link](<https://x.test/a b>) `code`")
    assert back["content"] == [
        {"type": "heading", "attrs": {"level": 1}, "content": [t("Title")]},
        p(t("italic", "em"), t(" and "), {"type": "text", "text": "both", "marks": [{"type": "strong"}, {"type": "em"}]},
          t(", snake_case and ~/path, 2 * 3 * 4"), {"type": "hardBreak"}, t("next line")),
        bullets([p(t("star item"))]),
        bullets([p(t("plus item"))]),
        ordered(1, [p(t("one"))], [p(t("two"))]),
        p(t("a link", href="https://x.test/a b"), t(" "), t("code", "code")),
    ]


@pytest.mark.parametrize("text", [
    "# not a heading", "- not a list", "+ nor this", "1. not numbered", "> not a quote", "---", "```not code",
    "*stars* and _under_ and ~~tildes~~", "[not](a link)", "back\\slash \\* and `ticks`", "~~~", "a_b_c __init__",
    'show "approved by <user>, <when>" or a < b',
])
def test_markdown_characters_in_the_text_are_escaped_and_read_back_as_text(text):
    d = doc(p(t(text)))
    md, kept, back = roundtrip(d)
    assert kept == []
    assert back == normalize(d), md


@pytest.mark.parametrize("text, md", [
    # JSW-27: neither to_adf nor the preview (raw HTML shown as its text) reads these as anything but text.
    ("approved by <user>, <when> and a < b", "approved by <user>, <when> and a < b"),
    ("see <KEY> or </b> and a]b", "see <KEY> or </b> and a]b"),
    ("AT&T, R&D", "AT&T, R&D"),
    # What either would read differently keeps its escape.
    ("<KEY> at a line's start", "\\<KEY> at a line's start"),  # the preview: an HTML block
    ("mail <https://x.test/a> or <a@b.test>", "mail \\<https://x.test/a> or \\<a@b.test>"),  # the preview: links
    ('a <a title="*x*"> tag', 'a \\<a title="\\*x\\*"> tag'),  # markup inside a tag: the preview shows it raw
    ("&amp; and &#169;", "\\&amp; and \\&#169;"),  # the preview: & and ©
    ("an open <tag at the end", "an open \\<tag at the end"),
])
def test_only_what_would_read_differently_is_escaped(text, md):
    d = doc(p(t(text)))
    assert to_markdown(d) == (md, [])
    assert to_adf(md) == normalize(d)


def test_a_bracket_in_a_links_text_is_escaped_and_one_outside_is_not():
    d = doc(p(t("a]b", href="https://x.test"), t(" c] [d]")))
    md, kept, back = roundtrip(d)
    assert (md, kept) == ("[a\\]b](https://x.test) c] \\[d]", [])
    assert back == normalize(d)


JSW17 = json.loads((Path(__file__).parent / "fixtures" / "jsw17-description.json").read_text())


def test_jsw17s_description_reads_with_no_needless_escape_and_saves_back_unchanged():
    """JSW-27: JSW-17's description, as Jira holds it. The escapes left are the ones ``to_adf`` needs: a paragraph
    that starts ``1. `` or ``- `` would read as a list (``1\\.``, ``\\-``)."""
    md, kept = to_markdown(JSW17)
    assert kept == []
    assert "\\<" not in md and "approved by <user>, <when>" in md
    escaped = {line.split(" ", 1)[0] for line in md.split("\n") if "\\" in line}
    assert escaped <= {"\\-", *(f"{n}\\." for n in range(1, 10))}, escaped
    assert to_adf(md) == normalize(JSW17)  # saved unedited: the same ADF
    assert to_markdown(to_adf(md))[0] == md


def test_what_markdown_cant_hold_is_kept_as_its_adf_and_named():
    table = {"type": "table", "attrs": {"isNumberColumnEnabled": False},
             "content": [{"type": "tableRow", "content": [{"type": "tableCell", "content": [p(t("cell"))]}]}]}
    mention = p(t("ask "), {"type": "mention", "attrs": {"id": "abc", "text": "@Val"}})
    underline = p(t("under", "underline"))
    titled = p({"type": "text", "text": "x", "marks": [{"type": "link", "attrs": {"href": "https://a.test", "title": "T"}}]})
    d = doc(p(t("before")), table, mention, underline, titled, p(t("after")))
    md, kept, back = roundtrip(d)
    assert kept == ["table", "tableRow", "tableCell", "mention", "underline", "formatting"]
    assert md.startswith("before\n\n```adf\n{")
    assert json.loads(md.split("```adf\n")[1].split("\n```")[0]) == table
    assert back["content"] == [normalize(p(t("before"))), table, mention, underline, titled, normalize(p(t("after")))]


def test_two_lists_in_a_row_stay_two_lists():
    d = doc(bullets([p(t("a"))]), bullets([p(t("b"))]), ordered(1, [p(t("c"))]), ordered(1, [p(t("d"))]))
    md, kept, back = roundtrip(d)
    assert md == "- a\n\n* b\n\n1. c\n\n1) d"
    assert back == normalize(d)


def test_what_isnt_content_is_left_out():
    d = doc(p(), {"type": "paragraph", "attrs": {"localId": "x1"}, "content": [t("bold ", "strong"), t("text ")]}, p())
    md, kept, back = roundtrip(d)
    assert (md, kept) == ("**bold** text", [])
    assert back["content"] == [p(t("bold", "strong"), t(" text"))]


def test_a_code_block_holding_a_fence_gets_a_longer_one():
    d = doc({"type": "codeBlock", "content": [{"type": "text", "text": "```js\nx\n```"}]})
    md, kept, back = roundtrip(d)
    assert md.startswith("````\n")
    assert back == normalize(d)


def test_no_description_is_empty_markdown_and_empty_markdown_an_empty_doc():
    assert to_markdown(None) == ("", [])
    assert to_markdown({"type": "doc", "version": 1, "content": []}) == ("", [])
    assert to_adf("") == {"type": "doc", "version": 1, "content": []}
    assert to_adf("  \n\n") == {"type": "doc", "version": 1, "content": []}


def test_an_adf_block_that_isnt_a_node_is_refused_with_its_line():
    with pytest.raises(MarkdownError, match="line 3: the ```adf block isn't valid JSON"):
        to_adf("intro\n\n```adf\n{not json\n```")
    with pytest.raises(MarkdownError, match="must hold one ADF node"):
        to_adf("```adf\n[1, 2]\n```")


WORDS = ["plain", "two words", "a_b", "x*y", "[b]", "`tick`", "~/p", "#1", "- dash", "1. one", " lead", "trail ",
         "back\\", "(paren)", "é ü", "שלום", "~~", "_u_", "<a>", "a  b", "<KEY>", "<https://x.test>", "a]b", "&amp;",
         "<b>x</b>", "<"]
MARKSETS = [(), ("strong",), ("em",), ("strike",), ("code",), ("strong", "em"), ("em", "strike"), ("link",), ("link", "code"),
            ("link", "strong")]


def _rand_inline(rng):
    out = []
    for _ in range(rng.randint(1, 5)):
        if rng.random() < 0.1:
            out.append({"type": "hardBreak"})
            continue
        marks = rng.choice(MARKSETS)
        out.append(t(rng.choice(WORDS), *[m for m in marks if m != "link"],
                     href="https://e.test/x" if "link" in marks else None))
    return out


def _rand_block(rng, depth=0):
    kind = rng.choice(["p", "p", "h", "ul", "ol", "code", "quote", "rule"] if depth < 2 else ["p"])
    if kind == "p":
        return p(*_rand_inline(rng))
    if kind == "h":
        return {"type": "heading", "attrs": {"level": rng.randint(1, 6)}, "content": [n for n in _rand_inline(rng) if n["type"] == "text"]}
    if kind in ("ul", "ol"):
        items = [[p(*_rand_inline(rng))] + ([_rand_block(rng, depth + 1)] if rng.random() < 0.3 else [])
                 for _ in range(rng.randint(1, 3))]
        return bullets(*items) if kind == "ul" else ordered(rng.randint(0, 12), *items)
    if kind == "code":
        return {"type": "codeBlock", "content": [{"type": "text", "text": rng.choice(["x = 1", "a\n\n  b", "```\nin\n```"])}]}
    if kind == "quote":
        return {"type": "blockquote", "content": [p(*_rand_inline(rng))]}
    return {"type": "rule"}


def test_any_document_comes_back_as_it_was_or_its_blocks_kept_whole():
    rng = random.Random(17)
    kept_any = 0
    for _ in range(400):
        d = doc(*[_rand_block(rng) for _ in range(rng.randint(1, 5))])
        md, kept, back = roundtrip(d)
        kept_any += bool(kept)
        want = [n for n in d["content"] if normalize(n) != {"type": "paragraph", "content": []}]
        assert len(back["content"]) == len(want), md
        for got, original in zip(back["content"], want):
            assert got in (normalize(original), original), md
        # Saving what it reads changes nothing more: Markdown → ADF → Markdown is stable.
        assert to_markdown(back)[0] == md
    assert kept_any < 400 * 0.5  # most of them are written as Markdown
