from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import aiosqlite
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from starlette.websockets import WebSocketDisconnect

from backend.db import Database
from backend.llm_client import LLMCallAttemptLog, LLMCallResult
from backend.main import create_app
from backend.models import (
    ArbiterOutput,
    EpilogueOutput,
    FactItem,
    GameState,
    Location,
    NarratorOutput,
    Player,
    PlayerEpilogue,
    PlayerOp,
    PlayerPrivateNote,
    ResourcePool,
)


class _ScriptedLLM:
    """Deterministic mock LLM with configurable scenarios and optional slow hook."""

    def __init__(
        self,
        *,
        kill_p2_on_turn: int | None = 1,
        kill_all_on_turn: int | None = None,
        on_arbiter_call=None,
    ) -> None:
        self.kill_p2_on_turn = kill_p2_on_turn
        self.kill_all_on_turn = kill_all_on_turn
        self.on_arbiter_call = on_arbiter_call

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        output_model: type[BaseModel],
        schema_name: str,
        model_override: str | None = None,
    ) -> LLMCallResult[Any]:
        if output_model is ArbiterOutput:
            if self.on_arbiter_call is not None:
                await self.on_arbiter_call()
            turn = user_payload["turn_context"]["turn"]
            player_ops: list[PlayerOp] = []
            if self.kill_all_on_turn == turn:
                for p in user_payload["game_state"]["players"]:
                    if p["entity_type"] == "human" and p["status"] != "dead":
                        player_ops.append(
                            PlayerOp(player_id=p["id"], hp_delta=-200, set_status="dead")
                        )
            elif self.kill_p2_on_turn == turn:
                player_ops.append(
                    PlayerOp(player_id="p2", hp_delta=-150, set_status="dead")
                )

            parsed: BaseModel = ArbiterOutput(
                reasoning_brief=f"REASONING_SECRET_{turn}",
                player_ops=player_ops,
                location_ops=[],
                vehicle_ops=[],
                threat_ops=[],
                add_archives=[],
                add_canon_facts=[f"Факт хода {turn}"],
                environment=None,
                facts=[
                    FactItem(
                        text=f"Публичное событие хода {turn}",
                        visibility="public",
                        visible_to_player_ids=["p1", "p2"],
                    ),
                    FactItem(
                        text=f"PRIVATE_FACT_P1_{turn}",
                        visibility="private",
                        visible_to_player_ids=["p1"],
                    ),
                ],
                player_notes=[
                    PlayerPrivateNote(player_id="p1", note=f"NOTE_FOR_P1_{turn}"),
                    PlayerPrivateNote(player_id="p2", note=f"NOTE_FOR_P2_{turn}"),
                ],
                chronicle_public_entry=f"Публичная запись хода {turn}.",
                secret_log_entries=[f"SECRET_LOG_ENTRY_{turn}"],
                next_turn_hook_idea="Тишина во дворе.",
            )
        elif output_model is NarratorOutput:
            turn = user_payload["turn_context"]["turn"]
            parsed = NarratorOutput(
                headline=f"Ход {turn}: тихий квартал",
                public_summary="Публичная сводка без каких-либо тайн и без других людей в мире.",
                next_turn_hook="Что принесёт следующий час?",
            )
        elif output_model is EpilogueOutput:
            players = user_payload["world_state"]["players"]
            secret_log = user_payload["world_state"].get("secret_log", [])
            parsed = EpilogueOutput(
                title="Тихий финал",
                group_fate="Группа завершила путь в пустом мире.",
                player_fates=[
                    PlayerEpilogue(
                        player_id=p["id"],
                        name=p["dog_name"] if p["entity_type"] == "dog" else p["name"],
                        fate="История завершена в тишине пустого города.",
                    )
                    for p in players
                ],
                secrets_revealed=list(secret_log),
            )
        else:
            raise ValueError(f"Unexpected model: {output_model}")

        return LLMCallResult(
            parsed=parsed,
            raw_text=parsed.model_dump_json(),
            model_used="mock/stage2",
            attempts=[
                LLMCallAttemptLog(
                    stage="mock",
                    model="mock/stage2",
                    response_mode="mock",
                    status_code=200,
                    finish_reason="stop",
                    latency_ms=1,
                )
            ],
        )


def _assert_host_clean(host_view: dict[str, Any], tokens: list[str], extra_secrets: list[str]) -> None:
    serialized = json.dumps(host_view, ensure_ascii=False)
    forbidden = [
        "secret_log",
        "secrets_revealed",
        "secret_intent",
        "last_secret_rolls",
        "last_player_notes",
        "last_dog_hints",
        "personal_goal",
        "defense_rolls",
        "food_rations",
        "water_rations",
        *tokens,
        *extra_secrets,
    ]
    for marker in forbidden:
        assert marker not in serialized, f"Host leak detected: {marker!r}"
    for p in host_view["players"]:
        assert "token" not in p
    for loc in host_view["locations"]:
        assert "resources" not in loc
        assert loc["food_level"] in ("empty", "critical", "low", "enough", "abundant")


@pytest.mark.asyncio
async def test_db_wal_two_tables_spec_columns_and_startup_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    await db.init()

    assert await db.get_journal_mode() == "wal"
    assert await db.list_table_names() == ["rooms", "turns"]

    # Verify SPEC.md §7.1 column names
    async with aiosqlite.connect(db_path) as conn:
        async with conn.execute("PRAGMA table_info(rooms);") as cur:
            room_cols = [r[1] for r in await cur.fetchall()]
        async with conn.execute("PRAGMA table_info(turns);") as cur:
            turn_cols = [r[1] for r in await cur.fetchall()]
    assert {"code", "state_json", "updated_at"}.issubset(room_cols)
    assert {
        "id",
        "room_code",
        "turn_number",
        "state_before_json",
        "actions_json",
        "rolls_json",
        "llm_trace_json",
        "narrative_json",
        "state_after_json",
        "status",
        "created_at",
    }.issubset(turn_cols)

    # Seed a room stuck in RESOLVING with a snapshot turn
    before = GameState(
        room_code="STUCK1",
        turn=0,
        phase="PLANNING",
        locations=[Location(id="loc_start", name="Старт", resources=ResourcePool(food_rations=10, water_rations=10))],
        players=[Player(id="p1", token="tok1", name="Антон", location_id="loc_start")],
    )
    await db.create_room(before)
    await db.create_turn_record(
        room_code="STUCK1",
        turn_number=1,
        state_before_json=before.model_dump_json(),
        actions_json="{}",
    )
    stuck = before.model_copy(deep=True)
    stuck.phase = "RESOLVING"
    await db.save_room(stuck)

    # Starting the app must recover STUCK1 -> PLANNING and mark the turn failed
    app = create_app(db_path=db_path, llm_client=_ScriptedLLM())
    with TestClient(app) as client:
        view = client.get("/api/rooms/STUCK1/state?role=host").json()
        assert view["phase"] == "PLANNING"
        turns = client.get("/api/rooms/STUCK1/admin").json()["turns"]
        assert turns[0]["status"] == "failed"
        assert "restarted" in turns[0]["llm_trace"]["error"].lower()


@pytest.mark.asyncio
async def test_no_db_lock_held_during_llm_call(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrent.db"

    async def probe_db_write() -> None:
        await asyncio.sleep(0.02)
        async with aiosqlite.connect(db_path, timeout=0.5) as conn:
            await conn.execute("UPDATE rooms SET updated_at = 'probe-ok' WHERE code = ?;", (room_code,))
            await conn.commit()

    app = create_app(db_path=db_path, llm_client=_ScriptedLLM(kill_p2_on_turn=None, on_arbiter_call=probe_db_write))
    with TestClient(app) as client:
        created = client.post("/api/rooms", json={"region": "Томск"}).json()
        room_code = created["room_code"]
        joined = client.post(f"/api/rooms/{room_code}/join", json={"name": "Алекс"}).json()
        tok = joined["player_token"]
        client.post(f"/api/rooms/{room_code}/host/action", json={"action": "start_game"})
        # Single player ready triggers auto-resolve cleanly!
        sub_res = client.post(
            f"/api/rooms/{room_code}/submit",
            json={"token": tok, "action_text": "Проверяю дверь", "is_ready": True},
        )
        assert sub_res.status_code == 200
        assert sub_res.json()["auto_resolve_triggered"] is True
        host_after = client.get(f"/api/rooms/{room_code}/state?role=host").json()
        assert host_after["phase"] == "REVIEW"


def test_full_cycle_rollback_dog_sense_and_epilogue(tmp_path: Path) -> None:
    db_path = tmp_path / "cycle.db"
    llm = _ScriptedLLM(kill_p2_on_turn=1, kill_all_on_turn=3)
    app = create_app(db_path=db_path, llm_client=llm)

    with TestClient(app) as client:
        for path in ("/", "/host", "/play", "/info", "/admin123"):
            assert client.get(path).status_code == 200

        room = client.post("/api/rooms", json={"start_hour": 17, "season": "summer"}).json()
        code = room["room_code"]
        assert room["state"]["phase"] == "LOBBY"

        j1 = client.post(
            f"/api/rooms/{code}/join",
            json={"name": "Алексей", "gender": "M", "personal_goal": "GOAL_P1_SECRET"},
        ).json()
        j2 = client.post(
            f"/api/rooms/{code}/join",
            json={"name": "Марина", "gender": "F", "personal_goal": "GOAL_P2_SECRET"},
        ).json()
        tok1, tok2 = j1["player_token"], j2["player_token"]

        bot = client.post(f"/api/rooms/{code}/admin/dev", json={"action": "add_bot", "name": "Бот-Вася"}).json()
        tok_bot = bot["bot_token"]

        # Start game -> PLANNING (Turn 1 prologue visible)
        started = client.post(f"/api/rooms/{code}/host/action", json={"action": "start_game"}).json()["state"]
        assert started["phase"] == "PLANNING"
        assert started["planning_turn"] == 1
        assert "четыре часа" in started["prologue_text"]

        # Create & delete squad via REST (§7.3)
        tmp_sq = client.post(
            f"/api/rooms/{code}/squads",
            json={"token": tok1, "goal_text": "Временный отряд"},
        ).json()["squad"]
        del_resp = client.delete(f"/api/rooms/{code}/squads/{tmp_sq['id']}?token={tok1}")
        assert del_resp.status_code == 200
        assert del_resp.json()["state"]["squads"] == []

        # Create real squad + submit + autofill bots (no auto_resolve on p1/p2)
        sq = client.post(
            f"/api/rooms/{code}/squads",
            json={"token": tok1, "goal_text": "Разведка двора"},
        ).json()["squad"]
        client.post(
            f"/api/rooms/{code}/submit",
            json={
                "token": tok1,
                "squad_id": sq["id"],
                "role_tag": "За рулём",
                "action_text": "Смотрю машины",
                "secret_intent": "SECRET_INTENT_P1_TEXT",
                "is_ready": True,
            },
        )
        client.post(
            f"/api/rooms/{code}/submit",
            json={
                "token": tok2,
                "squad_id": sq["id"],
                "role_tag": "На стрёме",
                "is_ready": True,
            },
        )
        autofill = client.post(f"/api/rooms/{code}/admin/dev", json={"action": "autofill_bots"}).json()
        assert autofill["filled"] == 1

        # Verify host during PLANNING hides drafts and secrets
        host_plan = client.get(f"/api/rooms/{code}/state?role=host").json()
        _assert_host_clean(
            host_plan,
            [tok1, tok2, tok_bot],
            ["SECRET_INTENT_P1_TEXT", "GOAL_P1_SECRET", "GOAL_P2_SECRET", "Смотрю машины"],
        )

        # Turn 1 force_resolve -> REVIEW (p2 dies)
        rev1 = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"}).json()["state"]
        assert rev1["phase"] == "REVIEW"
        assert rev1["turn"] == 1
        assert rev1["last_narrative"]["headline"] == "Ход 1: тихий квартал"
        _assert_host_clean(
            rev1,
            [tok1, tok2, tok_bot],
            [
                "SECRET_INTENT_P1_TEXT",
                "SECRET_LOG_ENTRY_1",
                "NOTE_FOR_P1_1",
                "NOTE_FOR_P2_1",
                "PRIVATE_FACT_P1_1",
                "REASONING_SECRET_1",
                "GOAL_P1_SECRET",
            ],
        )

        # Epilogue secrets endpoint MUST be blocked before EPILOGUE
        assert client.get(f"/api/rooms/{code}/epilogue/secrets").status_code == 409

        # p1 sees own secret roll & note; p2 does NOT see p1's secrets
        p1_view = client.get(f"/api/rooms/{code}/state?role=player&token={tok1}").json()
        p2_view = client.get(f"/api/rooms/{code}/state?role=player&token={tok2}").json()
        assert p1_view["my_secret_roll"] is not None
        assert p1_view["my_private_note"] == "NOTE_FOR_P1_1"
        assert "NOTE_FOR_P1_1" not in json.dumps(p2_view, ensure_ascii=False)
        assert "SECRET_INTENT_P1_TEXT" not in json.dumps(p2_view, ensure_ascii=False)
        assert p2_view["me"]["status"] == "dead"

        # Invalid token rejected with 401
        assert client.get(f"/api/rooms/{code}/state?role=player&token=bad").status_code == 401

        # Rollback Turn 1 -> back to PLANNING, p2 alive again!
        rolled = client.post(f"/api/rooms/{code}/host/action", json={"action": "rollback_turn"}).json()["state"]
        assert rolled["phase"] == "PLANNING"
        assert rolled["turn"] == 0
        assert next(p for p in rolled["players"] if p["id"] == "p2")["status"] == "active"

        # Re-resolve Turn 1 -> advance to Turn 2 -> p2 converts to DOG!
        client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"})
        t2_host = client.post(
            f"/api/rooms/{code}/host/action",
            json={"action": "next_turn", "step_hours": 12},
        ).json()["state"]
        assert t2_host["phase"] == "PLANNING"
        assert t2_host["current_step_hours"] == 12
        p2_dog = next(p for p in t2_host["players"] if p["id"] == "p2")
        assert p2_dog["entity_type"] == "dog"
        assert p2_dog["status"] == "active"

        # Dog sets custom name & description via PUT /profile (§7.3)
        dog_upd = client.put(
            f"/api/rooms/{code}/profile",
            json={"token": tok2, "dog_name": "Рекс", "dog_description": "Рыжий пёс"},
        ).json()["state"]
        assert dog_upd["role_view"] == "dog"
        assert dog_upd["me"]["dog_name"] == "Рекс"
        assert "my_secret_roll" not in dog_upd
        assert "my_public_roll" not in dog_upd
        assert any(a["id"] == "p1" for a in dog_upd["same_location_allies"])

        # Dog cannot submit secret_intent
        bad_dog = client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok2, "action_text": "Лаю", "secret_intent": "Прячу кость"},
        )
        assert bad_dog.status_code == 400

        # Turn 2: dog chooses "hint" Чутьё
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok1, "action_text": "Чиним замок", "is_ready": True},
        )
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok2, "action_text": "Обнюхиваю двери", "dog_sense_mode": "hint", "is_ready": True},
        )
        client.post(f"/api/rooms/{code}/admin/dev", json={"action": "autofill_bots"})
        rev2 = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"}).json()["state"]
        assert rev2["phase"] == "REVIEW"

        dog_rev2 = client.get(f"/api/rooms/{code}/state?role=player&token={tok2}").json()
        p1_rev2 = client.get(f"/api/rooms/{code}/state?role=player&token={tok1}").json()
        assert dog_rev2["my_dog_hint"]
        assert dog_rev2["my_dog_hint"] not in json.dumps(rev2, ensure_ascii=False)
        assert dog_rev2["my_dog_hint"] not in json.dumps(p1_rev2, ensure_ascii=False)

        # Turn 3: all humans die -> automatic EPILOGUE + epilogue generated!
        client.post(f"/api/rooms/{code}/host/action", json={"action": "next_turn"})
        client.post(f"/api/rooms/{code}/submit", json={"token": tok1, "action_text": "Иду в подвал", "is_ready": True})
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok2, "action_text": "Сторожу", "dog_sense_mode": "buff", "dog_sense_target_id": "p1", "is_ready": True},
        )
        client.post(f"/api/rooms/{code}/admin/dev", json={"action": "autofill_bots"})
        ep_state = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"}).json()["state"]
        assert ep_state["phase"] == "EPILOGUE"
        assert ep_state["epilogue"] is not None
        assert len(ep_state["epilogue"]["player_fates"]) == 3

        # Secret log and secrets_revealed hidden in host_projection until button endpoint!
        _assert_host_clean(ep_state, [tok1, tok2, tok_bot], ["SECRET_LOG_ENTRY_1"])
        sec_resp = client.get(f"/api/rooms/{code}/epilogue/secrets")
        assert sec_resp.status_code == 200
        assert any("SECRET_LOG_ENTRY_1" in entry for entry in sec_resp.json()["secret_log"])
        assert any("SECRET_LOG_ENTRY_1" in entry for entry in sec_resp.json()["secrets_revealed"])

        # Admin sees everything including tokens, exact resources, and turns with llm_trace
        admin_view = client.get(f"/api/rooms/{code}/admin").json()
        assert admin_view["state"]["players"][0]["token"] == tok1
        assert "food_rations" in admin_view["state"]["locations"][0]["resources"]
        assert len(admin_view["turns"]) >= 4
        completed = [t for t in admin_view["turns"] if t["status"] == "completed"]
        assert completed[0]["llm_trace"]["arbiter_model"] == "mock/stage2"
        assert completed[0]["narrative"]["headline"] == "Ход 1: тихий квартал"


def test_websocket_events_private_secrets_and_isolation(tmp_path: Path) -> None:
    db_path = tmp_path / "ws.db"
    app = create_app(db_path=db_path, llm_client=_ScriptedLLM(kill_p2_on_turn=None))

    with TestClient(app) as client:
        code = client.post("/api/rooms", json={}).json()["room_code"]
        j1 = client.post(f"/api/rooms/{code}/join", json={"name": "Иван"}).json()
        j2 = client.post(f"/api/rooms/{code}/join", json={"name": "Света"}).json()
        tok1, tok2 = j1["player_token"], j2["player_token"]
        client.post(f"/api/rooms/{code}/host/action", json={"action": "start_game"})
        client.post(
            f"/api/rooms/{code}/submit",
            json={
                "token": tok1,
                "action_text": "Проверяю кухню",
                "secret_intent": "WS_SECRET_INTENT_IVAN",
                "is_ready": True,
            },
        )
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok2, "action_text": "Проверяю балкон", "is_ready": True, "auto_resolve": False},
        )

        # Bad player token rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/{code}?role=player&token=wrong") as bad_ws:
                bad_ws.receive_json()

        with (
            client.websocket_connect(f"/ws/{code}?role=host") as ws_host,
            client.websocket_connect(f"/ws/{code}?role=player&token={tok1}") as ws_p1,
            client.websocket_connect(f"/ws/{code}?role=player&token={tok2}") as ws_p2,
            client.websocket_connect(f"/ws/{code}?role=admin") as ws_admin,
        ):
            init_host = ws_host.receive_json()
            init_p1 = ws_p1.receive_json()
            init_p2 = ws_p2.receive_json()
            init_admin = ws_admin.receive_json()
            assert init_host["type"] == "state_updated"
            assert init_p1["type"] == "state_updated"
            assert init_p1["data"]["my_submission"]["secret_intent"] == "WS_SECRET_INTENT_IVAN"
            assert "WS_SECRET_INTENT_IVAN" not in json.dumps(init_host, ensure_ascii=False)
            assert "WS_SECRET_INTENT_IVAN" not in json.dumps(init_p2, ensure_ascii=False)
            assert init_admin["data"]["role_view"] == "admin"

            # Trigger resolve -> expects: state_updated(RESOLVING), rolls_ready, state_updated(RESOLVING+rolls), state_updated(REVIEW)
            resp = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"})
            assert resp.status_code == 200

            host_msgs = [ws_host.receive_json() for _ in range(4)]
            p1_msgs = [ws_p1.receive_json() for _ in range(4)]
            p2_msgs = [ws_p2.receive_json() for _ in range(4)]
            admin_msgs = [ws_admin.receive_json() for _ in range(4)]

            assert [m["type"] for m in host_msgs] == [
                "state_updated",
                "rolls_ready",
                "state_updated",
                "state_updated",
            ]
            # Check rolls_ready privacy!
            assert "secret_roll" not in host_msgs[1]["data"]
            assert len(host_msgs[1]["data"]["public_rolls"]) == 2
            assert p1_msgs[1]["data"]["secret_roll"] is not None
            assert p2_msgs[1]["data"]["secret_roll"] is None
            assert "p1" in admin_msgs[1]["data"]["secret_rolls"]

            # Verify ZERO secret leaks across EVERY WS message to host and p2
            for msg in host_msgs:
                if msg["type"] == "state_updated":
                    _assert_host_clean(
                        msg["data"],
                        [tok1, tok2],
                        ["WS_SECRET_INTENT_IVAN", "SECRET_LOG_ENTRY_1", "NOTE_FOR_P1_1", "NOTE_FOR_P2_1"],
                    )
                else:
                    dump = json.dumps(msg["data"], ensure_ascii=False)
                    assert "WS_SECRET_INTENT_IVAN" not in dump
                    assert tok1 not in dump
            for msg in p2_msgs:
                dump = json.dumps(msg["data"], ensure_ascii=False)
                assert "WS_SECRET_INTENT_IVAN" not in dump
                assert "NOTE_FOR_P1_1" not in dump
                assert "SECRET_LOG_ENTRY_1" not in dump
                assert tok1 not in dump

            # Owner receives private note on REVIEW, admin receives secret_log
            assert p1_msgs[-1]["data"]["my_private_note"] == "NOTE_FOR_P1_1"
            assert "SECRET_LOG_ENTRY_1" in json.dumps(admin_msgs[-1]["data"]["state"]["secret_log"])
