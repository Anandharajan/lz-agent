"""Schema-backed data contracts shared by all agents.

Every hand-off between agents is a JSON document validated against a versioned
JSON Schema (``schemas/``). Agents never exchange free text; this is what makes
LLM output testable and the pipeline deterministic downstream of design.
"""

from __future__ import annotations

import copy
import hashlib
import json
from functools import cache
from pathlib import Path
from typing import Any, cast

try:  # full JSON Schema validation when the optional dependency is installed
    import jsonschema
except ImportError:  # pragma: no cover - exercised by the stdlib-only test
    jsonschema = None  # type: ignore[assignment]

from ._mini_schema import iter_errors as _mini_iter_errors

SCHEMA_DIR = Path(__file__).resolve().parent / "schemas"


class ContractViolation(ValueError):
    """Raised when a document does not satisfy its schema contract."""

    def __init__(self, contract: str, errors: list[str]) -> None:
        self.contract = contract
        self.errors = errors
        super().__init__(f"{contract} contract violated: " + "; ".join(errors[:5]))


@cache
def _load_schema(name: str) -> dict[str, Any]:
    path = SCHEMA_DIR / f"{name}.schema.json"
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _apply_defaults(schema: dict[str, Any], doc: Any) -> Any:
    """Fill ``default`` values from the schema (draft 2020-12 has no built-in defaulting)."""
    if not isinstance(doc, dict) or schema.get("type") != "object":
        return doc
    for key, sub in schema.get("properties", {}).items():
        if key not in doc and "default" in sub:
            doc[key] = copy.deepcopy(sub["default"])
        if key in doc:
            if sub.get("type") == "object":
                _apply_defaults(sub, doc[key])
            elif sub.get("type") == "array" and isinstance(sub.get("items"), dict):
                for item in doc[key]:
                    _apply_defaults(sub["items"], item)
    return doc


def validate(contract: str, doc: dict[str, Any]) -> dict[str, Any]:
    """Validate ``doc`` against ``contract`` and return a defaulted deep copy."""
    schema = _load_schema(contract)
    doc = _apply_defaults(schema, copy.deepcopy(doc))
    messages = _schema_errors(schema, doc)
    if messages:
        raise ContractViolation(contract, messages)
    return doc


def _schema_errors(schema: dict[str, Any], doc: Any, force_builtin: bool = False) -> list[str]:
    if jsonschema is not None and not force_builtin:
        validator = jsonschema.Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(doc), key=lambda e: list(e.path))
        return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in errors]
    return _mini_iter_errors(schema, doc)


def digest(doc: dict[str, Any]) -> str:
    """Stable SHA-256 of a document (canonical JSON). Used for idempotency and audit."""
    canonical = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
