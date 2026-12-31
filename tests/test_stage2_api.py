from __future__ import annotations

import asyncio
import json
import sqlite3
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
    def __init__(
        self,
        *,
        fail_next_arbiter_calls: int = 0,
        kill_all_on_turn: int | None = None,
        on_arbiter_call=None,
    ) -> None:
        self.fail_next_arbiter_calls = fail_next_arbiter_calls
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
            if self.fail_next_arbiter_calls > 0:
                self.fail_next_arbiter_calls -= 1
                raise RuntimeError("Simulated OpenRouter timeout")
            turn = user_payload["turn_context"]["turn"]
            player_ops: list[PlayerOp] = []
            if self.kill_all_on_turn == turn:
                for p in user_payload["game_state"]["players"]:
                    if p["status"] != "dead":
                        player_ops.append(
                            PlayerOp(player_id=p["id"], hp_delta=-200, set_status="dead")
                        )
            else:
                player_ops.append(
                    PlayerOp(
                        player_id="p1",
                        hp_delta=-5,
                        stress_delta=10,
                        add_carried=["Сумка"],
                    )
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
                chronicle_public_entry=f"[Ход {turn}] Публичная запись хода {turn}.",
                secret_log_entries=[f"[Ход {turn}] SECRET_LOG_ENTRY_{turn}"],
                next_turn_hook_idea="Тишина во дворе.",
            )
        elif output_model is NarratorOutput:
            turn = user_payload["turn_context"]["turn"]
            parsed = NarratorOutput(
                headline=f"Ход {turn}: тихий квартал",
                public_summary=f"Публичная сводка хода {turn} без тайн.",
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
                        name=p["name"],
                        fate="История завершена в тишине.",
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
            model_used="mock/v2",
            attempts=[
                LLMCallAttemptLog(
                    stage="mock",
                    model="mock/v2",
                    response_mode="mock",
                    status_code=200,
                    finish_reason="stop",
                    latency_ms=1,
                    reasoning_tokens=10,
                )
            ],
        )


def _assert_host_clean(host_view: dict[str, Any], tokens: list[str], extra_secrets: list[str]) -> None:
    serialized = json.dumps(host_view, ensure_ascii=False)
    for marker in (
        "secret_log",
        "secrets_revealed",
        "secret_intent",
        "last_secret_rolls",
        "last_player_notes",
        "personal_goal",
        "defense_rolls",
        "food_rations",
        "water_rations",
        "natural_roll",
        "modifier_total",
        "modifiers",
        *tokens,
        *extra_secrets,
    ):
        assert marker not in serialized, f"Host leak detected: {marker!r}"
    for r in host_view.get("last_public_rolls", []):
        assert set(r.keys()) == {
            "label",
            "kind",
            "participant_ids",
            "effective_roll",
            "roll_band",
            "is_crit",
        }


def _read_room_and_turns(db_path: Path, room_code: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT state_json FROM rooms WHERE code = ?;", (room_code,)).fetchone()
        state = json.loads(row["state_json"])
        turns = [
            {
                "id": t["id"],
                "status": t["status"],
                "rolls": json.loads(t["rolls_json"]) if t["rolls_json"] else None,
            }
            for t in conn.execute(
                "SELECT id, status, rolls_json FROM turns WHERE room_code = ? ORDER BY id ASC;",
                (room_code,),
            ).fetchall()
        ]
        return state, turns
    finally:
        conn.close()


@pytest.mark.asyncio
async def test_db_wal_two_tables_and_startup_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    db = Database(db_path)
    await db.init()

    assert await db.get_journal_mode() == "wal"
    assert await db.list_table_names() == ["rooms", "turns"]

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

    app = create_app(db_path=db_path, llm_client=_ScriptedLLM())
    with TestClient(app) as client:
        view = client.get("/api/rooms/STUCK1/state?role=host").json()
        assert view["phase"] == "PLANNING"
        _, turns = _read_room_and_turns(db_path, "STUCK1")
        assert turns[0]["status"] == "failed"


@pytest.mark.asyncio
async def test_no_db_lock_held_during_llm_call(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrent.db"

    async def probe_db_write() -> None:
        await asyncio.sleep(0.02)
        async with aiosqlite.connect(db_path, timeout=0.5) as conn:
            await conn.execute("UPDATE rooms SET updated_at = 'probe-ok' WHERE code = ?;", (room_code,))
            await conn.commit()

    app = create_app(db_path=db_path, llm_client=_ScriptedLLM(on_arbiter_call=probe_db_write))
    with TestClient(app) as client:
        created = client.post("/api/rooms", json={"region": "Томск"}).json()
        room_code = created["room_code"]
        assert created["state"]["vehicles"] == []  # No hardcoded Toyota RAV4!
        joined = client.post(f"/api/rooms/{room_code}/join", json={"name": "Алекс"}).json()
        tok = joined["player_token"]
        client.post(f"/api/rooms/{room_code}/host/action", json={"action": "start_game"})
        client.post(
            f"/api/rooms/{room_code}/submit",
            json={"token": tok, "action_text": "Проверяю дверь", "is_ready": True, "auto_resolve": False},
        )
        res = client.post(f"/api/rooms/{room_code}/host/action", json={"action": "force_resolve"})
        assert res.status_code == 200
        assert res.json()["state"]["phase"] == "REVIEW"


def test_squads_edit_kick_limits_pending_rolls_retry_and_epilogue(tmp_path: Path) -> None:
    db_path = tmp_path / "cycle2.db"
    llm = _ScriptedLLM(fail_next_arbiter_calls=1, kill_all_on_turn=2)
    app = create_app(db_path=db_path, llm_client=llm)

    with TestClient(app) as client:
        room = client.post(
            "/api/rooms",
            json={"start_datetime": "2026-12-15T20:00", "region": "Томск"},
        ).json()
        code = room["room_code"]
        assert room["state"]["vehicles"] == []
        assert room["state"]["season"] == "winter"
        assert room["state"]["display_date"] == "15 декабря 2026, 20:00"
        # Nominative season in prologue (not genitive "зимы")
        assert "(зима)" in room["state"]["prologue_text"]
        assert "(зимы)" not in room["state"]["prologue_text"]

        j1 = client.post(
            f"/api/rooms/{code}/join",
            json={
                "name": "Алексей",
                "gender": "M",
                "carried": ["A", "B", "C", "D", "E", "F", "G", "H"],
            },
        ).json()
        j2 = client.post(f"/api/rooms/{code}/join", json={"name": "Марина", "gender": "F"}).json()
        tok1, tok2 = j1["player_token"], j2["player_token"]

        client.post(f"/api/rooms/{code}/host/action", json={"action": "start_game"})

        # New limits: goal=200, squad action=300, solo=400, secret=300
        long_goal = "G" * 250
        sq = client.post(f"/api/rooms/{code}/squads", json={"token": tok1, "goal_text": long_goal}).json()["squad"]
        assert len(sq["goal_text"]) == 200

        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok1, "squad_id": sq["id"], "action_text": "X" * 350, "secret_intent": "S" * 350, "is_ready": True, "auto_resolve": False},
        )
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok2, "squad_id": sq["id"], "action_text": "Черновик не готов", "is_ready": False, "auto_resolve": False},
        )

        # Host readiness shows ready player's action_text, hides unready draft & secret_intent!
        host_plan = client.get(f"/api/rooms/{code}/state?role=host").json()
        rd_map = {r["player_id"]: r for r in host_plan["readiness"]}
        assert len(rd_map["p1"]["action_text"]) == 300
        assert rd_map["p2"]["action_text"] is None
        _assert_host_clean(host_plan, [tok1, tok2], ["Черновик не готов", "S" * 20, "GOAL_P1"])

        # Edit squad goal resets is_ready=False for all members of squad
        edited = client.put(
            f"/api/rooms/{code}/squads/{sq['id']}",
            json={"token": tok1, "goal_text": "Новая цель"},
        )
        assert edited.status_code == 200
        assert edited.json()["state"]["squads"][0]["goal_text"] == "Новая цель"
        assert all(not r["is_ready"] for r in edited.json()["state"]["readiness"])

        # Kick p2 back to solo
        kicked = client.post(
            f"/api/rooms/{code}/squads/{sq['id']}/kick",
            json={"token": tok1, "player_id": "p2"},
        )
        assert kicked.status_code == 200
        p2_rd = next(r for r in kicked.json()["state"]["readiness"] if r["player_id"] == "p2")
        assert p2_rd["squad_id"] is None
        assert p2_rd["is_ready"] is False

        # Submit solo action up to 400 chars
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok1, "squad_id": sq["id"], "action_text": "Ищу инструменты", "secret_intent": "SECRET_INTENT_1", "is_ready": True, "auto_resolve": False},
        )
        p2_sub = client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok2, "action_text": "Z" * 450, "is_ready": True, "auto_resolve": False},
        ).json()["state"]["my_submission"]
        assert len(p2_sub["action_text"]) == 400

        # First resolve fails (simulated timeout) -> pending_rolls MUST be saved!
        fail_resp = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"})
        assert fail_resp.status_code == 502
        state_after_fail, turns_after_fail = _read_room_and_turns(db_path, code)
        saved_pending = state_after_fail["pending_rolls"]
        assert saved_pending is not None
        assert turns_after_fail[-1]["status"] == "failed"
        assert turns_after_fail[-1]["rolls"] is not None

        # retry_resolve reuses the EXACT SAME pending_rolls without re-rolling!
        retry_resp = client.post(f"/api/rooms/{code}/host/action", json={"action": "retry_resolve"})
        assert retry_resp.status_code == 200
        rev1 = retry_resp.json()["state"]
        assert rev1["phase"] == "REVIEW"
        assert rev1["has_pending_rolls"] is False
        _assert_host_clean(rev1, [tok1, tok2], ["SECRET_INTENT_1", "SECRET_LOG_ENTRY_1", "NOTE_FOR_P1_1"])

        state_after_retry, turns_after_retry = _read_room_and_turns(db_path, code)
        assert turns_after_retry[-1]["rolls"] == saved_pending

        # Player view has full roll (with natural_roll & modifiers) + my_turn_delta with items_overflowed!
        p1_view = client.get(f"/api/rooms/{code}/state?role=player&token={tok1}").json()
        assert "natural_roll" in p1_view["my_public_roll"]
        assert "modifiers" in p1_view["my_public_roll"]
        assert p1_view["my_secret_roll"] is not None
        assert p1_view["my_turn_delta"]["hp_delta"] == -5
        assert p1_view["my_turn_delta"]["items_overflowed"] == ["Сумка (оставлен в: Стартовая квартира)"]
        assert "last_random_event_tone" in rev1
        assert "last_infra_changes" in rev1
        assert "last_random_event_tone" in p1_view
        assert "last_infra_changes" in p1_view

        # Auto-saved text log created in tmp_path/logs/<log_filename>
        log_filename = state_after_retry["log_filename"]
        assert log_filename.endswith(f"_{code}.txt")
        log_path = tmp_path / "logs" / log_filename
        assert log_path.is_file()
        log_text_t1 = log_path.read_text(encoding="utf-8")
        assert "ХОД 1" in log_text_t1
        assert "Ищу инструменты" in log_text_t1
        assert "reasoning=10" in log_text_t1

        # Prefix dedup applied
        assert rev1["chronicle_recent"] == ["[Ход 1] Публичная запись хода 1."]
        assert state_after_retry["secret_log"] == ["[Ход 1] SECRET_LOG_ENTRY_1"]

        # Turn 2: all die -> automatic EPILOGUE (all_dead, cannot continue sandbox, cannot re-trigger epilogue!)
        client.post(f"/api/rooms/{code}/host/action", json={"action": "next_turn"})
        client.post(f"/api/rooms/{code}/submit", json={"token": tok1, "action_text": "Выхожу", "is_ready": True, "auto_resolve": False})
        client.post(f"/api/rooms/{code}/submit", json={"token": tok2, "action_text": "Выхожу", "is_ready": True, "auto_resolve": False})
        ep = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"}).json()["state"]
        assert ep["phase"] == "EPILOGUE"
        assert ep["epilogue_reason"] == "all_dead"
        assert ep["can_continue_sandbox"] is False
        assert ep["epilogue"] is not None
        assert client.get(f"/api/rooms/{code}/epilogue/secrets").status_code == 200
        # Cannot re-generate epilogue once already produced
        re_ep = client.post(f"/api/rooms/{code}/host/action", json={"action": "trigger_epilogue"})
        assert re_ep.status_code == 409
        # continue_sandbox rejected on all_dead
        bad_sb = client.post(f"/api/rooms/{code}/host/action", json={"action": "continue_sandbox"})
        assert bad_sb.status_code == 409
        # Log updated with epilogue
        assert "ЭПИЛОГ" in log_path.read_text(encoding="utf-8")


def test_countdown_start_cancel_and_complete_plus_ws_sanitization(tmp_path: Path) -> None:
    db_path = tmp_path / "countdown.db"
    app = create_app(db_path=db_path, llm_client=_ScriptedLLM(), countdown_seconds=0.35)

    with TestClient(app) as client:
        code = client.post("/api/rooms", json={}).json()["room_code"]
        j1 = client.post(f"/api/rooms/{code}/join", json={"name": "Иван"}).json()
        j2 = client.post(f"/api/rooms/{code}/join", json={"name": "Света"}).json()
        tok1, tok2 = j1["player_token"], j2["player_token"]
        client.post(f"/api/rooms/{code}/host/action", json={"action": "start_game"})

        # Bad token rejected
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"/ws/{code}?role=player&token=wrong") as bad_ws:
                bad_ws.receive_json()

        with (
            client.websocket_connect(f"/ws/{code}?role=host") as ws_host,
            client.websocket_connect(f"/ws/{code}?role=player&token={tok1}") as ws_p1,
        ):
            assert ws_host.receive_json()["type"] == "state_updated"
            assert ws_p1.receive_json()["type"] == "state_updated"

            # p1 ready (not all ready yet)
            client.post(
                f"/api/rooms/{code}/submit",
                json={"token": tok1, "action_text": "Жду", "secret_intent": "WS_SEC_1", "is_ready": True},
            )
            assert ws_host.receive_json()["type"] == "state_updated"
            assert ws_p1.receive_json()["type"] == "state_updated"

            # p2 ready -> countdown_started!
            sub2 = client.post(
                f"/api/rooms/{code}/submit",
                json={"token": tok2, "action_text": "Готова", "is_ready": True},
            )
            assert sub2.json()["countdown_started"] is True
            assert ws_host.receive_json()["type"] == "state_updated"
            cd_msg = ws_host.receive_json()
            assert cd_msg["type"] == "countdown_started"
            assert "ends_at" in cd_msg["data"]
            assert ws_p1.receive_json()["type"] == "state_updated"
            assert ws_p1.receive_json()["type"] == "countdown_started"

            # Cancel countdown by unreadying p2 before timer expires!
            client.post(
                f"/api/rooms/{code}/submit",
                json={"token": tok2, "action_text": "Передумала", "is_ready": False},
            )
            cancel_msg = ws_host.receive_json()
            assert cancel_msg["type"] == "countdown_cancelled"
            assert ws_host.receive_json()["type"] == "state_updated"
            assert ws_p1.receive_json()["type"] == "countdown_cancelled"
            assert ws_p1.receive_json()["type"] == "state_updated"

            # Now confirm p2 -> let countdown finish -> rolls_ready + REVIEW!
            client.post(
                f"/api/rooms/{code}/submit",
                json={"token": tok2, "action_text": "Теперь готова", "is_ready": True},
            )
            # Drain state_updated + countdown_started, then wait for RESOLVING/rolls_ready/REVIEW
            host_events: list[dict[str, Any]] = []
            p1_events: list[dict[str, Any]] = []
            for _ in range(6):
                host_events.append(ws_host.receive_json())
                p1_events.append(ws_p1.receive_json())

            host_rolls = next(m for m in host_events if m["type"] == "rolls_ready")
            p1_rolls = next(m for m in p1_events if m["type"] == "rolls_ready")

            # Host rolls_ready MUST hide natural_roll & modifiers!
            for r in host_rolls["data"]["public_rolls"]:
                assert "natural_roll" not in r
                assert "modifiers" not in r
                assert "is_crit" in r
            assert "secret_roll" not in host_rolls["data"]

            # Owner receives full own public roll AND secret roll
            assert "natural_roll" in p1_rolls["data"]["my_public_roll"]
            assert p1_rolls["data"]["secret_roll"] is not None
            assert host_events[-1]["data"]["phase"] == "REVIEW"


def test_goal_reached_sandbox_manual_epilogue_and_leave_auto_afk(tmp_path: Path) -> None:
    db_path = tmp_path / "v3_flow.db"
    app = create_app(db_path=db_path, llm_client=_ScriptedLLM(), countdown_seconds=5.0)

    with TestClient(app) as client:
        # Target = 1 day (24h)
        room = client.post(
            "/api/rooms",
            json={"target_years": 0, "target_months": 0, "target_days": 1, "region": "Томск"},
        ).json()
        code = room["room_code"]
        assert room["state"]["target_hours"] == 24
        assert "max_turns" not in room["state"]

        # Join 3 players; p3 leaves in LOBBY -> removed cleanly
        j1 = client.post(f"/api/rooms/{code}/join", json={"name": "Аня", "gender": "F"}).json()
        j2 = client.post(f"/api/rooms/{code}/join", json={"name": "Боря", "gender": "M"}).json()
        j3 = client.post(f"/api/rooms/{code}/join", json={"name": "Лишний", "gender": "M"}).json()
        tok1, tok2, tok3 = j1["player_token"], j2["player_token"], j3["player_token"]

        left_lobby = client.post(f"/api/rooms/{code}/leave", json={"token": tok3})
        assert left_lobby.status_code == 200
        assert [p["id"] for p in left_lobby.json()["state"]["players"]] == ["p1", "p2"]

        client.post(f"/api/rooms/{code}/host/action", json={"action": "start_game"})
        client.post(f"/api/rooms/{code}/host/action", json={"action": "set_step_hours", "step_hours": 24})

        # p1 is ready, p2 leaves during PLANNING -> p2 becomes AFK & countdown starts!
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok1, "action_text": "Держусь сутки", "is_ready": True, "auto_resolve": False},
        )
        with client.websocket_connect(f"/ws/{code}?role=host") as ws_host:
            assert ws_host.receive_json()["type"] == "state_updated"
            left_active = client.post(f"/api/rooms/{code}/leave", json={"token": tok2})
            assert left_active.status_code == 200
            p2_state = next(p for p in left_active.json()["state"]["players"] if p["id"] == "p2")
            assert p2_state["is_afk"] is True
            msg1 = ws_host.receive_json()
            msg2 = ws_host.receive_json()
            assert {msg1["type"], msg2["type"]} == {"state_updated", "countdown_started"}

        # Force resolve Turn 1 (+24h -> elapsed=28 >= 24) -> goal_reached EPILOGUE!
        ep = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"}).json()["state"]
        assert ep["phase"] == "EPILOGUE"
        assert ep["epilogue_reason"] == "goal_reached"
        assert ep["can_continue_sandbox"] is True
        assert ep["epilogue"] is not None

        # Continue in sandbox mode
        sb = client.post(
            f"/api/rooms/{code}/host/action",
            json={"action": "continue_sandbox", "step_hours": 24},
        ).json()["state"]
        assert sb["phase"] == "PLANNING"
        assert sb["sandbox_mode"] is True
        assert sb["epilogue_reason"] is None
        assert sb["can_continue_sandbox"] is False
        assert sb["epilogue"] is None

        # Next turn stays in REVIEW (sandbox ignores target_hours)
        client.post(
            f"/api/rooms/{code}/submit",
            json={"token": tok1, "action_text": "Продолжаю жить", "is_ready": True, "auto_resolve": False},
        )
        rev2 = client.post(f"/api/rooms/{code}/host/action", json={"action": "force_resolve"}).json()["state"]
        assert rev2["phase"] == "REVIEW"
        assert rev2["sandbox_mode"] is True

        # Manual epilogue sets reason="manual", can_continue_sandbox=False
        manual_ep = client.post(f"/api/rooms/{code}/host/action", json={"action": "trigger_epilogue"}).json()["state"]
        assert manual_ep["phase"] == "EPILOGUE"
        assert manual_ep["epilogue_reason"] == "manual"
        assert manual_ep["can_continue_sandbox"] is False
        assert client.post(f"/api/rooms/{code}/host/action", json={"action": "continue_sandbox"}).status_code == 409
        assert client.post(f"/api/rooms/{code}/host/action", json={"action": "trigger_epilogue"}).status_code == 409


def test_removed_routes_rollback_and_no_10_player_cap(tmp_path: Path) -> None:
    db_path = tmp_path / "removed.db"
    app = create_app(db_path=db_path, llm_client=_ScriptedLLM())

    with TestClient(app) as client:
        code = client.post("/api/rooms", json={}).json()["room_code"]

        # Removed pages & APIs return 404
        assert client.get("/info").status_code == 404
        assert client.get("/admin123").status_code == 404
        assert client.get(f"/api/rooms/{code}/admin").status_code == 404
        assert client.post(f"/api/rooms/{code}/admin/dev", json={"action": "add_bot"}).status_code in (404, 405)
        # admin role query param rejected
        assert client.get(f"/api/rooms/{code}/state?role=admin").status_code == 422
        # rollback_turn rejected
        assert client.post(f"/api/rooms/{code}/host/action", json={"action": "rollback_turn"}).status_code == 422

        # More than 10 players (e.g. 12) can join without error
        for i in range(1, 13):
            resp = client.post(f"/api/rooms/{code}/join", json={"name": f"Игрок {i}", "gender": "M"})
            assert resp.status_code == 200
        host_view = client.get(f"/api/rooms/{code}/state?role=host").json()
        assert len(host_view["players"]) == 12
