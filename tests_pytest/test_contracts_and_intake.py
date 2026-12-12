from __future__ import annotations

import json
from typing import Any

import pytest

from lz_agent.agents.intake import ClarificationNeeded, extract_requirement
from lz_agent.contracts import ContractViolation, digest, validate
from lz_agent.llm import ScriptedLLM


def test_requirement_defaults_are_applied(requirement: dict[str, Any]) -> None:
    doc = validate("requirement", requirement)
    assert doc["network"]["prefix_by_environment"]["prod"] == 20
    assert doc["business_units"][1]["compliance"] == []


def test_unknown_fields_rejected(requirement: dict[str, Any]) -> None:
    requirement["surprise"] = True
    with pytest.raises(ContractViolation):
        validate("requirement", requirement)


def test_digest_is_order_independent() -> None:
    assert digest({"a": 1, "b": [1, 2]}) == digest({"b": [1, 2], "a": 1})


def test_intake_retries_with_validation_feedback(requirement: dict[str, Any]) -> None:
    bad = dict(requirement, home_region="Mumbai")  # violates region pattern
    llm = ScriptedLLM(["not json at all", json.dumps(bad), "```json\n" + json.dumps(requirement) + "\n```"])
    out = extract_requirement(llm, "3 BUs, PCI for payments, Mumbai region")
    assert out["home_region"] == "ap-south-1"
    assert len(llm.calls) == 3
    assert "rejected" in llm.calls[2][1]  # errors were fed back to the model


def test_intake_gives_up_after_budget(requirement: dict[str, Any]) -> None:
    llm = ScriptedLLM(["{}", "{}", "{}"])
    with pytest.raises(ContractViolation):
        extract_requirement(llm, "anything")


def test_intake_asks_user_instead_of_guessing(requirement: dict[str, Any]) -> None:
    requirement["network"]["supernet"] = "ASK_USER"
    llm = ScriptedLLM([json.dumps(requirement)])
    with pytest.raises(ClarificationNeeded) as exc:
        extract_requirement(llm, "build me a landing zone")
    assert exc.value.fields == ["network.supernet"]
    assert len(llm.calls) == 1  # no wasted retries
