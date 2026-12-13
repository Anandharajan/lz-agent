"""Organization profile and organization snapshot (brownfield awareness).

* ``OrgProfile``: an organization's conventions (OU strategy, naming, e-mails, tags, VPC sizes,
  compliance by business unit). The built-in ``DEMO_PROFILE`` reproduces the two-day
  prototype's Finance conventions exactly, so existing behaviour is unchanged.
* ``OrgSnapshot``: what already exists in the AWS Organization (OU names to ids, account names
  and e-mails), read by a read-only discovery tool. Designs reuse existing OUs, write the
  AFT ``Name (ou-id)`` form for them, and refuse to propose accounts that already exist.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contracts import validate

EXAMPLE_DOMAINS = {"example.com", "example.org", "example.net"}


@dataclass(frozen=True)
class OrgProfile:
    raw: dict[str, Any]

    def __getattr__(self, name: str) -> Any:
        try:
            return self.raw[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    @property
    def uses_example_values(self) -> bool:
        return self.raw["email_domain"] in EXAMPLE_DOMAINS

    def fmt(self, pattern_key: str, **values: str) -> str:
        return str(self.raw[pattern_key]).format(domain=self.raw["email_domain"], org=self.raw["org_name"], **values)

    def ou_for(self, bu: str, env: str) -> str:
        strategy = self.raw["ou_strategy"]
        tier = "Prod" if env == "prod" else "NonProd"
        if strategy == "env":
            return tier
        if strategy == "bu":
            return bu.capitalize()
        return f"{bu.capitalize()}-{tier}"

    def classification(self, env: str) -> str:
        return str(self.raw["data_classification_by_environment"].get(env, self.raw["default_data_classification"]))


def make_profile(data: dict[str, Any]) -> OrgProfile:
    return OrgProfile(validate("profile", data))


def load_profile(path: Path) -> OrgProfile:
    """Load a profile from JSON, or YAML when PyYAML is installed."""
    text = Path(path).read_text(encoding="utf-8")
    if Path(path).suffix.lower() in {".yaml", ".yml"}:
        try:
            import yaml  # noqa: PLC0415 (optional dependency)
        except ImportError as exc:
            raise RuntimeError("PyYAML is required for YAML profiles; use JSON or `pip install pyyaml`") from exc
        data = yaml.safe_load(text)
    else:
        data = json.loads(text)
    return make_profile(data)


DEMO_PROFILE = make_profile({"schema_version": "1.0", "org_name": "demo", "email_domain": "example.com"})


@dataclass
class OrgSnapshot:
    """Existing organization state relevant to a proposal (all read-only facts)."""

    ous: dict[str, str] = field(default_factory=dict)          # OU name -> OU id
    accounts: list[dict[str, str]] = field(default_factory=list)  # {"name", "email", "id"}
    source: str = "none"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OrgSnapshot:
        return cls(ous=dict(data.get("ous", {})), accounts=list(data.get("accounts", [])),
                   source=str(data.get("source", "provided")))

    def to_dict(self) -> dict[str, Any]:
        return {"ous": self.ous, "accounts": self.accounts, "source": self.source}

    def account_names(self) -> set[str]:
        return {a.get("name", "").lower() for a in self.accounts}

    def account_emails(self) -> set[str]:
        return {a.get("email", "").lower() for a in self.accounts}
