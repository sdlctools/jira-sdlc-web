"""A value checked against a JSON Schema, in the few keywords a machine's files use (``machines/<name>/schema.ts`` is the
list): a job's input, an agent's answer, what a person hands back with a card. ``problems`` says what is wrong in words
an agent can act on. NaN and the infinities are wrong in every schema: Python reads them in JSON, and no database takes
them there. A schema with any other keyword, or one ``problems`` can't read, is refused when its machine is loaded
(``unknown``), never half checked.
"""

from __future__ import annotations

import json
import math
import re

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool,
         "null": type(None)}
WORDS = {"title", "description", "default"}  # say nothing about the value
KEYWORDS = WORDS | {"type", "enum", "properties", "required", "additionalProperties", "items", "minItems", "maxItems",
                    "uniqueItems", "minLength", "maxLength", "pattern", "minimum", "maximum"}


def _compiles(value) -> bool:
    try:
        re.compile(value)
    except (TypeError, re.error, OverflowError):
        return False
    return isinstance(value, str)


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _number(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) or isinstance(value, float) and math.isfinite(value)


# What ``_problems`` takes a keyword's own value for. ``type``, ``properties``' schemas and ``items`` are ``unknown``'s.
TAKES = {
    "enum": ("a list", lambda v: isinstance(v, list)),
    "properties": ("an object", lambda v: isinstance(v, dict)),
    "required": ("a list of names", lambda v: isinstance(v, list) and all(isinstance(name, str) for name in v)),
    **dict.fromkeys(("additionalProperties", "uniqueItems"), ("true or false", lambda v: isinstance(v, bool))),
    **dict.fromkeys(("minItems", "maxItems", "minLength", "maxLength"), ("a whole number", _count)),
    **dict.fromkeys(("minimum", "maximum"), ("a number", _number)),
    "pattern": ("a pattern Python reads", _compiles),
}
SHOWN = 8  # a long list of problems helps nobody
DEEPEST = 100  # levels of lists and objects: no schema here needs more, and Python's own functions give up near 1,000


def _is(value, kind: str) -> bool:
    if isinstance(value, bool):  # Python's True is an int
        return kind == "boolean"
    return isinstance(value, TYPES[kind]) or (kind == "integer" and isinstance(value, float) and value.is_integer())


def _problems(value, schema: dict, at: str) -> list[str]:
    kind = schema.get("type")
    if kind is not None and not _is(value, kind):
        return [f"{at} must be {'an' if kind[0] in 'aeiou' else 'a'} {kind}"]
    if "enum" in schema and value not in schema["enum"]:
        return [f"{at} must be one of {', '.join(map(str, schema['enum']))}"]
    found = []
    if isinstance(value, dict):
        known = schema.get("properties", {})
        found += [f"{at}.{name} is missing" for name in schema.get("required", []) if name not in value]
        for name, one in value.items():
            if name in known:
                found += _problems(one, known[name], f"{at}.{name}")
            elif schema.get("additionalProperties") is False:
                found.append(f"{at}.{name} isn't a field of it")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            found.append(f"{at} has {len(value)} items, and needs at least {schema['minItems']}")
        if len(value) > schema.get("maxItems", len(value)):
            found.append(f"{at} has {len(value)} items, and takes at most {schema['maxItems']}")
        if schema.get("uniqueItems") and any(one in value[:i] for i, one in enumerate(value)):
            found.append(f"{at} has the same item twice")
        for i, one in enumerate(value):
            found += _problems(one, schema.get("items", {}), f"{at}[{i}]")
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            found.append(f"{at} is empty" if not value else f"{at} is shorter than {schema['minLength']} characters")
        if len(value) > schema.get("maxLength", len(value)):
            found.append(f"{at} is longer than {schema['maxLength']} characters")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            found.append(f"{at} doesn't match {schema['pattern']}")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if value < schema.get("minimum", value):
            found.append(f"{at} must be at least {schema['minimum']}")
        if value > schema.get("maximum", value):
            found.append(f"{at} must be at most {schema['maximum']}")
    return found


def _no_numbers(value, at: str) -> list[str]:
    """The numbers in ``value`` that JSON doesn't have, wherever they are: also in what its schema says nothing of."""
    if isinstance(value, float) and not math.isfinite(value):
        return [f"{at} is {json.dumps(value)}, and JSON has no such number"]
    inner = [(f"{at}.{name}", one) for name, one in value.items()] if isinstance(value, dict) else \
        [(f"{at}[{i}]", one) for i, one in enumerate(value)] if isinstance(value, list) else []
    return [why for name, one in inner for why in _no_numbers(one, name)]


def too_deep(value, what: str) -> str:
    """Why ``value`` can't be looked into at all, or "": asked first, since everything else here calls itself."""
    level = [value]
    for _ in range(DEEPEST + 1):
        level = [one for held in level if isinstance(held, (list, dict))
                 for one in (held.values() if isinstance(held, dict) else held)]
        if not level:
            return ""
    return f"{what} is nested more than {DEEPEST} deep"


def problems(value, schema: dict, what: str) -> str:
    """What is wrong with ``value`` (called ``what``), or "" when it has the schema's shape."""
    if why := too_deep(value, what):
        return why
    found = _no_numbers(value, what) + _problems(value, schema, what)
    more = f"; and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return "; ".join(found[:SHOWN]) + more


def unknown(schema, at: str) -> str:
    """The first thing in ``schema`` that ``problems`` wouldn't check, or couldn't read, or ""."""
    if not isinstance(schema, dict):
        return f"{at} isn't a schema"
    for word in schema:
        if word not in KEYWORDS:
            return f"{at} uses {word}, which isn't checked here"
        if word in TAKES and not TAKES[word][1](schema[word]):
            return f"{at} has a {word} that isn't {TAKES[word][0]}: {schema[word]!r}"
    if not isinstance(kind := schema.get("type", "null"), str) or kind not in TYPES:
        return f"{at} has the type {kind!r}, which isn't checked here"
    inner = [(f"{at}.{name}", one) for name, one in schema.get("properties", {}).items()]
    inner += [(f"{at}[]", schema["items"])] if "items" in schema else []
    return next((why for name, one in inner if (why := unknown(one, name))), "")


def defaults(schema: dict) -> dict:
    """What an object's form starts as: each field's ``default``."""
    return {name: one["default"] for name, one in schema.get("properties", {}).items() if "default" in one}


def storable(value):
    """``value`` with the two things Postgres refuses in JSON (the NUL character, half a surrogate pair) replaced: an
    agent's answer that held one could never be saved, whatever was tried. The numbers JSON doesn't have stay as they are,
    for ``problems`` to name."""
    if isinstance(value, str):
        return value.replace("\0", "\ufffd").encode("utf-8", "replace").decode("utf-8") \
            if "\0" in value or any("\ud800" <= c <= "\udfff" for c in value) else value
    if isinstance(value, list):
        return [storable(one) for one in value]
    if isinstance(value, dict):
        return {storable(name): storable(one) for name, one in value.items()}
    return value


def spelled(value):
    """``value`` with each number JSON doesn't have as its name, a text (``"NaN"``): a wrong answer kept to be read."""
    return json.loads(json.dumps(value), parse_constant=str)
