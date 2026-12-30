from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from backend.config import _normalize_reasoning_effort
from backend.models import (
    ArbiterOutput,
    EpilogueOutput,
    GameState,
    NarratorOutput,
    Player,
    PlayerSubmission,
    StrictModel,
    to_strict_json_schema,
)


def _assert_strict_schema_tree(node: Any, path: str = "$") -> None:
    if isinstance(node, list):
        for idx, item in enumerate(node):
            _assert_strict_schema_tree(item, f"{path}[{idx}]")
        return
    if not isinstance(node, dict):
        return

    if "$ref" in node:
        assert set(node.keys()) == {"$ref"}, f"Unexpected siblings next to $ref at {path}: {node}"
        return

    assert "default" not in node, f"Unexpected 'default' key in strict schema at {path}"

    if node.get("type") == "object" or "properties" in node:
        props = node.get("properties")
        assert isinstance(props, dict) and props, f"Empty/free-form object at {path}: {node}"
        assert node.get("additionalProperties") is False, f"additionalProperties must be False at {path}"
        required = node.get("required")
        assert isinstance(required, list)
        assert set(required) == set(props.keys()), (
            f"required mismatch at {path}: {set(required)} != {set(props.keys())}"
        )

    for key, value in node.items():
        _assert_strict_schema_tree(value, f"{path}.{key}")


@pytest.mark.parametrize("model_cls", [ArbiterOutput, NarratorOutput, EpilogueOutput])
def test_llm_output_schemas_are_strict_compatible(model_cls: type[StrictModel]) -> None:
    schema = to_strict_json_schema(model_cls)
    _assert_strict_schema_tree(schema)


def test_to_strict_json_schema_rejects_free_form_dict() -> None:
    class BadOutput(StrictModel):
        data: dict[str, str]

    with pytest.raises(ValueError, match="free-form"):
        to_strict_json_schema(BadOutput)


def test_removed_fields_rejected_by_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        GameState(room_code="ABC123", difficulty="hardcore")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        Player(id="p1", token="t1", name="Анна", location_id="loc_1", entity_type="dog")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        Player(id="p1", token="t1", name="Анна", location_id="loc_1", traits=["Тихая"])  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        PlayerSubmission(player_id="p1", role_tag="Помогаю")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        NarratorOutput(
            headline="Заголовок",
            public_summary="Текст",
            next_turn_hook="Хук",
            extra_key="nope",  # type: ignore[call-arg]
        )


def test_reasoning_effort_never_medium() -> None:
    assert _normalize_reasoning_effort("medium") == "low"
    assert _normalize_reasoning_effort("") == "low"
    assert _normalize_reasoning_effort(None) == "low"
    assert _normalize_reasoning_effort("low") == "low"
    assert _normalize_reasoning_effort("high") == "high"
