"""A value checked against a JSON Schema, in the few keywords a machine's files use (``machines/<name>/schema.ts`` is the
list): a job's input, an agent's answer, what a person hands back with a card. ``problems`` says what is wrong in words
an agent can act on. A schema with any other keyword is refused when its machine is loaded (``unknown``), never half
checked.
"""

from __future__ import annotations

import re

TYPES = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float), "boolean": bool,
         "null": type(None)}
WORDS = {"title", "description", "default"}  # say nothing about the value
KEYWORDS = WORDS | {"type", "enum", "properties", "required", "additionalProperties", "items", "minItems", "maxItems",
                    "uniqueItems", "minLength", "maxLength", "pattern", "minimum", "maximum"}
SHOWN = 8  # a long list of problems helps nobody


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


def problems(value, schema: dict, what: str) -> str:
    """What is wrong with ``value`` (called ``what``), or "" when it has the schema's shape."""
    found = _problems(value, schema, what)
    more = f"; and {len(found) - SHOWN} more" if len(found) > SHOWN else ""
    return "; ".join(found[:SHOWN]) + more


def unknown(schema, at: str) -> str:
    """The first thing in ``schema`` that ``problems`` wouldn't check, or ""."""
    if not isinstance(schema, dict):
        return f"{at} isn't a schema"
    for word in schema:
        if word not in KEYWORDS:
            return f"{at} uses {word}, which isn't checked here"
    if schema.get("type", "null") not in TYPES:
        return f"{at} has the type {schema['type']!r}"
    inner = [(f"{at}.{name}", one) for name, one in schema.get("properties", {}).items()]
    inner += [(f"{at}[]", schema["items"])] if "items" in schema else []
    return next((why for name, one in inner if (why := unknown(one, name))), "")


def defaults(schema: dict) -> dict:
    """What an object's form starts as: each field's ``default``."""
    return {name: one["default"] for name, one in schema.get("properties", {}).items() if "default" in one}


def storable(value):
    """``value`` with the two things Postgres refuses in JSON (the NUL character, half a surrogate pair) replaced: an
    agent's answer that held one could never be saved, whatever was tried."""
    if isinstance(value, str):
        return value.replace("\0", "\ufffd").encode("utf-8", "replace").decode("utf-8") \
            if "\0" in value or any("\ud800" <= c <= "\udfff" for c in value) else value
    if isinstance(value, list):
        return [storable(one) for one in value]
    if isinstance(value, dict):
        return {storable(name): storable(one) for name, one in value.items()}
    return value
