"""Standard-library validator for the JSON Schema subset used in ``schemas/``.

It lets the prototype run with no third-party packages (two-day brief requirement).
When ``jsonschema`` is installed, ``contracts.validate`` uses it instead. The keyword
set below is exactly what our schemas use; unsupported keywords raise immediately so
the subset cannot silently drift from the schemas.
"""

from __future__ import annotations

import re
from typing import Any

_TYPES: dict[str, tuple[type, ...]] = {
    "object": (dict,), "array": (list,), "string": (str,), "integer": (int,),
    "number": (int, float), "boolean": (bool,), "null": (type(None),),
}
_SUPPORTED = {
    "$schema", "$id", "title", "description", "default", "type", "properties", "required",
    "additionalProperties", "items", "enum", "const", "pattern", "minItems", "uniqueItems",
    "minimum", "maximum", "format",
}


def _type_ok(value: Any, expected: str | list[str]) -> bool:
    names = expected if isinstance(expected, list) else [expected]
    for name in names:
        if name in {"integer", "number"} and isinstance(value, bool):
            continue
        if isinstance(value, _TYPES[name]):
            return True
    return False


def iter_errors(schema: dict[str, Any], doc: Any, path: str = "") -> list[str]:
    unknown = set(schema) - _SUPPORTED
    if unknown:
        raise NotImplementedError(f"mini-schema does not support keywords {sorted(unknown)}")
    where = path or "<root>"
    errors: list[str] = []
    if "type" in schema and not _type_ok(doc, schema["type"]):
        return [f"{where}: {doc!r} is not of type {schema['type']!r}"]
    if "const" in schema and doc != schema["const"]:
        errors.append(f"{where}: {schema['const']!r} was expected")
    if "enum" in schema and doc not in schema["enum"]:
        errors.append(f"{where}: {doc!r} is not one of {schema['enum']!r}")
    if isinstance(doc, str) and "pattern" in schema and not re.search(schema["pattern"], doc):
        errors.append(f"{where}: {doc!r} does not match {schema['pattern']!r}")
    if isinstance(doc, (int, float)) and not isinstance(doc, bool):
        if "minimum" in schema and doc < schema["minimum"]:
            errors.append(f"{where}: {doc} is less than the minimum of {schema['minimum']}")
        if "maximum" in schema and doc > schema["maximum"]:
            errors.append(f"{where}: {doc} is greater than the maximum of {schema['maximum']}")
    if isinstance(doc, dict):
        errors += [f"{where}: {k!r} is a required property" for k in schema.get("required", []) if k not in doc]
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, value in doc.items():
            sub = f"{path}/{key}" if path else key
            if key in props:
                errors += iter_errors(props[key], value, sub)
            elif extra is False:
                errors.append(f"{where}: additional property {key!r} is not allowed")
            elif isinstance(extra, dict):
                errors += iter_errors(extra, value, sub)
    if isinstance(doc, list):
        if len(doc) < schema.get("minItems", 0):
            errors.append(f"{where}: {doc!r} should have at least {schema['minItems']} items")
        if schema.get("uniqueItems") and len({repr(x) for x in doc}) != len(doc):
            errors.append(f"{where}: {doc!r} has non-unique elements")
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(doc):
                errors += iter_errors(schema["items"], item, f"{path}/{i}" if path else str(i))
    return errors
