from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from backend.config import _normalize_reasoning_effort
from backend.models import (
    ArbiterOutput,
    EpilogueOutput,
    FactItem,
    GameState,
    NarratorOutput,
    Player,
    PlayerSubmission,
    StrictModel,
    compute_target_hours,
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
        GameState(room_code="ABC123", max_turns=15)  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        Player(id="p1", token="t1", name="Анна", location_id="loc_1", entity_type="dog")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        Player(id="p1", token="t1", name="Анна", location_id="loc_1", traits=["Тихая"])  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        Player(id="p1", token="t1", name="Анна", location_id="loc_1", personal_goal="Выжить")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        PlayerSubmission(player_id="p1", role_tag="Помогаю")  # type: ignore[call-arg]

    with pytest.raises(ValidationError):
        NarratorOutput(
            headline="Заголовок",
            public_summary="Текст",
            next_turn_hook="Хук",
            extra_key="nope",  # type: ignore[call-arg]
        )


def test_arbiter_facts_requires_at_least_one_item() -> None:
    schema = to_strict_json_schema(ArbiterOutput)
    assert schema["properties"]["facts"]["minItems"] == 1

    with pytest.raises(ValidationError):
        ArbiterOutput(
            reasoning_brief="ok",
            player_ops=[],
            location_ops=[],
            vehicle_ops=[],
            threat_ops=[],
            add_archives=[],
            add_canon_facts=[],
            environment=None,
            facts=[],
            player_notes=[],
            chronicle_public_entry="",
            secret_log_entries=[],
            next_turn_hook_idea="",
        )

    valid = ArbiterOutput(
        reasoning_brief="ok",
        player_ops=[],
        location_ops=[],
        vehicle_ops=[],
        threat_ops=[],
        add_archives=[],
        add_canon_facts=[],
        environment=None,
        facts=[FactItem(text="Тихий двор", visibility="public", visible_to_player_ids=[])],
        player_notes=[],
        chronicle_public_entry="",
        secret_log_entries=[],
        next_turn_hook_idea="",
    )
    assert len(valid.facts) == 1


def test_compute_target_hours_minimum_24() -> None:
    assert compute_target_hours(0, 0, 0) == 24
    assert compute_target_hours(0, 0, 10) == 240
    assert compute_target_hours(1, 2, 3) == 365 * 24 + 60 * 24 + 3 * 24


def test_reasoning_effort_never_medium() -> None:
    assert _normalize_reasoning_effort("medium") == "low"
    assert _normalize_reasoning_effort("") == "low"
    assert _normalize_reasoning_effort(None) == "low"
    assert _normalize_reasoning_effort("low") == "low"
    assert _normalize_reasoning_effort("high") == "high"
