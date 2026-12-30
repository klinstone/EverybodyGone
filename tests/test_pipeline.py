from __future__ import annotations

import json
import random
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from backend.config import Settings
from backend.llm_client import LLMCallAttemptLog, LLMCallResult, OpenRouterClient
from backend.models import (
    ArbiterOutput,
    FactItem,
    GameState,
    Location,
    NarratorOutput,
    Player,
    PlayerPrivateNote,
    PlayerSubmission,
    ResourcePool,
)
from backend.pipeline import build_narrator_payload, resource_level_label, run_turn


class _SpyLLMClient:
    def __init__(self, arbiter_out: ArbiterOutput, narrator_out: NarratorOutput) -> None:
        self.arbiter_out = arbiter_out
        self.narrator_out = narrator_out
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        output_model: type[BaseModel],
        schema_name: str,
        model_override: str | None = None,
    ) -> LLMCallResult[Any]:
        self.calls.append((schema_name, user_payload))
        parsed: BaseModel = (
            self.arbiter_out if output_model is ArbiterOutput else self.narrator_out
        )
        return LLMCallResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model_used="spy/model",
            attempts=[
                LLMCallAttemptLog(
                    stage="spy",
                    model="spy/model",
                    response_mode="spy",
                    status_code=200,
                    finish_reason="stop",
                )
            ],
        )


@pytest.mark.asyncio
async def test_narrator_never_receives_secrets_private_facts_or_tokens() -> None:
    state = GameState(
        room_code="SEC01",
        turn=0,
        elapsed_hours=4,
        pvp_enabled=True,
        secret_log=["OLD_SECRET_LOG_999"],
        locations=[
            Location(
                id="loc_1",
                name="Квартира",
                resources=ResourcePool(food_rations=13, water_rations=5, meds=0),
            )
        ],
        players=[
            Player(
                id="p1",
                token="TOP_SECRET_TOKEN_AAA",
                name="Иван",
                gender="M",
                location_id="loc_1",
                personal_goal="PRIVATE_GOAL_ZZZ",
            ),
            Player(
                id="d1",
                token="TOP_SECRET_TOKEN_DOG",
                entity_type="dog",
                name="x",
                dog_name="Шарик",
                location_id="loc_1",
            ),
        ],
        submissions=[
            PlayerSubmission(
                player_id="p1",
                action_text="Осматриваю кухню",
                secret_intent="SECRET_INTENT_MARKER_111",
                is_ready=True,
            ),
            PlayerSubmission(
                player_id="d1",
                dog_sense_mode="hint",
                is_ready=True,
            ),
        ],
    )

    arbiter_out = ArbiterOutput(
        reasoning_brief="ARBITER_INTERNAL_REASONING_222",
        player_ops=[],
        location_ops=[],
        vehicle_ops=[],
        threat_ops=[],
        add_archives=[],
        add_canon_facts=[],
        environment=None,
        facts=[
            FactItem(
                text="Публичный факт: на кухне тихо.",
                visibility="public",
                visible_to_player_ids=["p1", "d1"],
            ),
            FactItem(
                text="PRIVATE_FACT_MARKER_333",
                visibility="private",
                visible_to_player_ids=["p1"],
            ),
        ],
        player_notes=[
            PlayerPrivateNote(player_id="p1", note="PRIVATE_NOTE_MARKER_444")
        ],
        chronicle_public_entry="Иван спокойно осмотрел кухню.",
        secret_log_entries=["NEW_SECRET_LOG_MARKER_555"],
        next_turn_hook_idea="Вечереет.",
    )
    narrator_out = NarratorOutput(
        headline="Тихий вечер",
        public_summary="Сводка.",
        next_turn_hook="Становится темно.",
    )
    spy = _SpyLLMClient(arbiter_out, narrator_out)

    # Step 4 -> 12h creates background_transitions (grid unstable, internet degraded, local_fires)
    res = await run_turn(state, step_hours=8, llm_client=spy, rng=random.Random(10), update_weather=False)

    arbiter_json = json.dumps(res.arbiter_payload, ensure_ascii=False)
    narrator_json = json.dumps(res.narrator_payload, ensure_ascii=False)

    # Arbiter MUST NOT receive player.token or background_transitions
    assert "TOP_SECRET_TOKEN_AAA" not in arbiter_json
    assert "TOP_SECRET_TOKEN_DOG" not in arbiter_json
    assert "background_transitions" not in res.arbiter_payload

    # Narrator MUST NEVER receive any secret, private fact, note, dog hint, token, reasoning, or background diff
    forbidden = (
        "OLD_SECRET_LOG_999",
        "NEW_SECRET_LOG_MARKER_555",
        "SECRET_INTENT_MARKER_111",
        "ARBITER_INTERNAL_REASONING_222",
        "PRIVATE_FACT_MARKER_333",
        "PRIVATE_NOTE_MARKER_444",
        "TOP_SECRET_TOKEN_AAA",
        "TOP_SECRET_TOKEN_DOG",
        "PRIVATE_GOAL_ZZZ",
        "secret_log",
        "secret_rolls",
        "defense_rolls",
        "secret_intent",
        "background_transitions",
    )
    for marker in forbidden:
        assert marker not in narrator_json, f"Leak found in narrator payload: {marker}"

    # Dog hint must not leak to Narrator
    assert res.dog_hints["d1"] not in narrator_json

    # Exact resource numbers must be rounded labels in Narrator payload
    loc_pub = res.narrator_payload["locations_public"][0]
    assert loc_pub["food_level"] == resource_level_label(res.state.locations[0].resources.food_rations)
    assert "food_rations" not in loc_pub

    # Defense-in-depth check on build_narrator_payload directly when mixed facts are passed
    direct = build_narrator_payload(
        state=res.state,
        step_hours=8,
        public_rolls=res.rolls.public_rolls + list(res.rolls.secret_rolls.values()),
        decay_result=res.decay_result,
        public_facts=[
            FactItem(text="PUB_OK", visibility="public", visible_to_player_ids=[]),
            FactItem(text="PRIV_LEAK_ATTEMPT", visibility="private", visible_to_player_ids=["p1"]),
        ],
        chronicle_public_entry="ok",
        next_turn_hook_idea="ok",
    )
    direct_json = json.dumps(direct, ensure_ascii=False)
    assert "PUB_OK" in direct_json
    assert "PRIV_LEAK_ATTEMPT" not in direct_json
    assert len(direct["public_rolls"]) == 1  # secret roll stripped out


@pytest.mark.asyncio
async def test_openrouter_client_400_fallback_retry_and_fallback_model() -> None:
    seen_requests: list[dict[str, Any]] = []
    valid_narrator_json = NarratorOutput(
        headline="Тест",
        public_summary="Текст сводки.",
        next_turn_hook="Дальше.",
    ).model_dump_json()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append(body)
        idx = len(seen_requests)

        # 1: strict json_schema -> HTTP 400
        if idx == 1:
            return httpx.Response(400, json={"error": "json_schema strict unsupported"})
        # 2: json_object fallback -> bad finish_reason triggers retry
        if idx == 2:
            return httpx.Response(
                200,
                json={
                    "choices": [{"finish_reason": "length", "message": {"content": "{"}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )
        # 3: retry same model (json_object) -> invalid JSON triggers fallback model
        if idx == 3:
            return httpx.Response(
                200,
                json={
                    "choices": [{"finish_reason": "stop", "message": {"content": "not json"}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 2},
                },
            )
        # 4: fallback model (starts with strict json_schema) -> success!
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": valid_narrator_json}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 15},
            },
        )

    settings = Settings(
        openrouter_api_key="test-key",
        openrouter_model="primary/model",
        openrouter_fallback_model="fallback/model",
        openrouter_epilogue_model="fallback/model",
        openrouter_reasoning_effort="low",
    )
    client = OpenRouterClient(settings=settings, transport=httpx.MockTransport(handler))
    result = await client.generate_structured(
        system_prompt="sys",
        user_payload={"hello": "world"},
        output_model=NarratorOutput,
        schema_name="narrator_output",
    )

    assert len(seen_requests) == 4
    # First request uses strict json_schema, reasoning=low, max_tokens=16384, top_p=0.95
    req1 = seen_requests[0]
    assert req1["model"] == "primary/model"
    assert req1["reasoning"] == {"effort": "low"}
    assert req1["max_tokens"] == 16384
    assert req1["top_p"] == 0.95
    assert req1["response_format"]["type"] == "json_schema"
    assert req1["response_format"]["json_schema"]["strict"] is True
    assert req1["provider"]["require_parameters"] is True

    # Second request fell back to json_object
    assert seen_requests[1]["response_format"] == {"type": "json_object"}
    assert "provider" not in seen_requests[1]

    # Third request retried primary with error message appended
    assert seen_requests[2]["model"] == "primary/model"
    assert "finish_reason" in seen_requests[2]["messages"][-1]["content"]

    # Fourth request used fallback model and succeeded
    assert seen_requests[3]["model"] == "fallback/model"
    assert result.model_used == "fallback/model"
    assert result.parsed.headline == "Тест"
