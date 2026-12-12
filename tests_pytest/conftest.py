from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def requirement() -> dict[str, Any]:
    return copy.deepcopy(yaml.safe_load((ROOT / "examples" / "requirement.yaml").read_text()))
