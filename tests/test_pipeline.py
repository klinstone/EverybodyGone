from __future__ import annotations

import json
import random
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import BaseModel

from backend.config import Settings
from backend.llm_client import DEFAULT_HTTP_TIMEOUT, LLMCallAttemptLog, LLMCallResult, OpenRouterClient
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
    Squad,
)
from backend.pipeline import DEFAULT_SQUAD_HELP_TEXT, run_turn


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
                    reasoning_tokens=123,
                )
            ],
        )


@pytest.mark.asyncio
async def test_arbiter_compression_default_squad_text_and_narrator_isolation() -> None:
    state = GameState(
        room_code="SEC02",
        turn=1,
        start_datetime="2026-12-15T20:00",
        current_datetime="2026-12-16T00:00",
        elapsed_hours=8,
        pvp_enabled=True,
        previous_summary="ПРЕДЫДУЩАЯ_СВОДКА_1",
        chronicle_archive=[f"[Ход {i}] Архив {i}" for i in range(1, 22)],
        secret_log=[f"[Ход {i}] СЕКРЕТ_{i}" for i in range(1, 22)],
        locations=[
            Location(
                id="loc_active",
                name="Квартира",
                is_base=False,
                resources=ResourcePool(food_rations=10, water_rations=10),
                notes="Длинное описание активной локации",
                stash=["Фонарик"],
            ),
            Location(
                id="loc_base",
                name="Дальняя база",
                is_base=True,
                notes="База не сжимается",
                stash=["Генератор"],
            ),
            Location(
                id="loc_empty",
                name="Пустой магазин",
                is_base=False,
                distance_note="1 км",
                notes="Огромный текст, который нужно сжать",
                features=["Разбитая витрина"],
                stash=["Пыльные полки"],
            ),
        ],
        players=[
            Player(
                id="p1",
                token="TOP_SECRET_TOKEN_AAA",
                name="Иван",
                gender="M",
                location_id="loc_active",
                personal_goal="PRIVATE_GOAL_ZZZ",
            ),
            Player(
                id="p2",
                token="TOP_SECRET_TOKEN_BBB",
                name="Маша",
                gender="F",
                location_id="loc_active",
            ),
        ],
        squads=[Squad(id="sq1", creator_player_id="p1", goal_text="Проверить кухню")],
        submissions=[
            PlayerSubmission(
                player_id="p1",
                squad_id="sq1",
                action_text="Открываю шкаф",
                secret_intent="SECRET_INTENT_MARKER_111",
                is_ready=True,
            ),
            PlayerSubmission(
                player_id="p2",
                squad_id="sq1",
                action_text="",  # empty -> gets DEFAULT_SQUAD_HELP_TEXT in Arbiter payload!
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
                visible_to_player_ids=["p1", "p2"],
            ),
            FactItem(
                text="PRIVATE_FACT_MARKER_333",
                visibility="private",
                visible_to_player_ids=["p1"],
            ),
        ],
        player_notes=[PlayerPrivateNote(player_id="p1", note="PRIVATE_NOTE_MARKER_444")],
        chronicle_public_entry="CHRONICLE_PUBLIC_ENTRY_NOT_FOR_NARRATOR",
        secret_log_entries=["NEW_SECRET_LOG_MARKER_555"],
        next_turn_hook_idea="Темнеет.",
    )
    narrator_out = NarratorOutput(
        headline="Тихий вечер",
        public_summary="Сводка.",
        next_turn_hook="Становится темно.",
    )
    spy = _SpyLLMClient(arbiter_out, narrator_out)

    res = await run_turn(state, step_hours=4, llm_client=spy, rng=random.Random(10), update_weather=False)

    # 1. Arbiter payload checks
    arb_locs = {l["id"]: l for l in res.arbiter_payload["game_state"]["locations"]}
    assert "stash" in arb_locs["loc_active"]
    assert "stash" in arb_locs["loc_base"]
    assert set(arb_locs["loc_empty"].keys()) == {"id", "name", "type", "distance_note"}
    assert len(res.arbiter_payload["game_state"]["chronicle_archive"]) == 15
    assert len(res.arbiter_payload["game_state"]["secret_log"]) == 15
    assert res.arbiter_payload["game_state"]["chronicle_archive"][-1] == "[Ход 21] Архив 21"
    p2_sub = next(
        s for s in res.arbiter_payload["untrusted_player_submissions"]["submissions"]
        if s["player_id"] == "p2"
    )
    assert p2_sub["action_text"] == DEFAULT_SQUAD_HELP_TEXT
    assert "TOP_SECRET_TOKEN_AAA" not in json.dumps(res.arbiter_payload, ensure_ascii=False)

    # 2. Narrator payload checks
    assert "chronicle_public_entry" not in res.narrator_payload
    assert res.narrator_payload["previous_summary"] == "ПРЕДЫДУЩАЯ_СВОДКА_1"
    narrator_json = json.dumps(res.narrator_payload, ensure_ascii=False)
    for forbidden in (
        "CHRONICLE_PUBLIC_ENTRY_NOT_FOR_NARRATOR",
        "СЕКРЕТ_21",
        "NEW_SECRET_LOG_MARKER_555",
        "SECRET_INTENT_MARKER_111",
        "ARBITER_INTERNAL_REASONING_222",
        "PRIVATE_FACT_MARKER_333",
        "PRIVATE_NOTE_MARKER_444",
        "TOP_SECRET_TOKEN_AAA",
        "PRIVATE_GOAL_ZZZ",
        "secret_log",
        "secret_rolls",
        "defense_rolls",
        "secret_intent",
        "background_transitions",
    ):
        assert forbidden not in narrator_json, f"Leak found in narrator payload: {forbidden}"


@pytest.mark.asyncio
async def test_openrouter_client_timeout_reasoning_tokens_and_retries() -> None:
    assert DEFAULT_HTTP_TIMEOUT.connect == 20.0
    assert DEFAULT_HTTP_TIMEOUT.read == 120.0
    assert DEFAULT_HTTP_TIMEOUT.write == 30.0
    assert DEFAULT_HTTP_TIMEOUT.pool == 10.0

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

        if idx == 1:
            return httpx.Response(400, json={"error": "json_schema strict unsupported"})
        if idx == 2:
            raise httpx.ConnectTimeout("timed out")
        if idx == 3:
            return httpx.Response(
                200,
                json={
                    "choices": [{"finish_reason": "stop", "message": {"content": "not json"}}],
                    "usage": {
                        "prompt_tokens": 12,
                        "completion_tokens": 100,
                        "completion_tokens_details": {"reasoning_tokens": 80},
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": valid_narrator_json}}],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 250,
                    "completion_tokens_details": {"reasoning_tokens": 200},
                },
            },
        )

    settings = Settings(
        openrouter_api_key="test-key",
        openrouter_model="primary/model",
        openrouter_fallback_model="fallback/model",
        openrouter_epilogue_model="fallback/model",
        openrouter_reasoning_effort="low",
    )
    client = OpenRouterClient(
        settings=settings,
        transport=httpx.MockTransport(handler),
        retry_delay_seconds=2.0,
    )
    sleep_mock = AsyncMock()
    with patch("backend.llm_client.asyncio.sleep", sleep_mock):
        result = await client.generate_structured(
            system_prompt="sys",
            user_payload={"hello": "world"},
            output_model=NarratorOutput,
            schema_name="narrator_output",
        )

    assert len(seen_requests) == 4
    # Sleep called before retry and before fallback
    assert sleep_mock.await_count == 2
    sleep_mock.assert_awaited_with(2.0)

    # ConnectTimeout class name logged explicitly
    assert any("ConnectTimeout" in (a.error or "") for a in result.attempts)

    # reasoning_tokens extracted from completion_tokens_details
    assert result.attempts[-1].reasoning_tokens == 200
    assert result.model_used == "fallback/model"
    assert result.parsed.headline == "Тест"
