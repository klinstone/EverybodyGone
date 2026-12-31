from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

import aiosqlite

from backend.config import PROJECT_ROOT
from backend.models import EpilogueOutput, GameState

DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "everybodygone.db"


def get_default_db_path() -> Path:
    raw = (os.getenv("DATABASE_PATH") or "").strip()
    return Path(raw) if raw else DEFAULT_DB_PATH


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _maybe_load_json(raw: str | None) -> Any:
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


class Database:
    """Async SQLite repository (WAL mode, 2 tables: rooms and turns — SPEC.md §7.1).

    Every method opens a short-lived connection and commits/closes immediately so
    no database transaction is ever held open during LLM HTTP calls.
    """

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else get_default_db_path()

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiosqlite.Connection]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self.db_path, timeout=10.0)
        try:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA foreign_keys = ON;")
            await conn.execute("PRAGMA busy_timeout = 5000;")
            yield conn
        finally:
            await conn.close()

    async def init(self) -> None:
        """Initialize WAL mode and create the two tables (rooms, turns)."""
        async with self._connect() as conn:
            await conn.execute("PRAGMA journal_mode = WAL;")
            await conn.execute("PRAGMA synchronous = NORMAL;")
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rooms (
                    code TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL,
                    epilogue_json TEXT,
                    updated_at TEXT NOT NULL
                );
                """
            )
            await conn.execute(
                """
                CREATE TABLE IF NOT EXISTS turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    room_code TEXT NOT NULL,
                    turn_number INTEGER NOT NULL,
                    state_before_json TEXT NOT NULL,
                    actions_json TEXT,
                    rolls_json TEXT,
                    llm_trace_json TEXT,
                    narrative_json TEXT,
                    state_after_json TEXT,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (room_code) REFERENCES rooms(code) ON DELETE CASCADE
                );
                """
            )
            await conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_turns_room_id ON turns(room_code, id DESC);"
            )
            await conn.commit()

    async def get_journal_mode(self) -> str:
        async with self._connect() as conn:
            async with conn.execute("PRAGMA journal_mode;") as cursor:
                row = await cursor.fetchone()
                return str(row[0]).lower() if row else ""

    async def list_table_names(self) -> list[str]:
        async with self._connect() as conn:
            async with conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name;"
            ) as cursor:
                rows = await cursor.fetchall()
                return [str(r[0]) for r in rows]

    async def create_room(self, state: GameState) -> None:
        now = _utc_now_iso()
        async with self._connect() as conn:
            await conn.execute(
                """
                INSERT INTO rooms (code, state_json, epilogue_json, updated_at)
                VALUES (?, ?, NULL, ?);
                """,
                (state.room_code, state.model_dump_json(), now),
            )
            await conn.commit()

    async def get_room(self, room_code: str) -> tuple[GameState, EpilogueOutput | None] | None:
        async with self._connect() as conn:
            async with conn.execute(
                "SELECT state_json, epilogue_json FROM rooms WHERE code = ?;",
                (room_code,),
            ) as cursor:
                row = await cursor.fetchone()
        if row is None:
            return None
        state = GameState.model_validate_json(row["state_json"])
        epilogue = (
            EpilogueOutput.model_validate_json(row["epilogue_json"])
            if row["epilogue_json"]
            else None
        )
        return state, epilogue

    async def save_room(
        self,
        state: GameState,
        epilogue: EpilogueOutput | None = None,
        *,
        preserve_epilogue: bool = True,
    ) -> None:
        now = _utc_now_iso()
        ep_json = epilogue.model_dump_json() if epilogue is not None else None
        async with self._connect() as conn:
            if epilogue is not None or not preserve_epilogue:
                cursor = await conn.execute(
                    """
                    UPDATE rooms
                    SET state_json = ?, epilogue_json = ?, updated_at = ?
                    WHERE code = ?;
                    """,
                    (state.model_dump_json(), ep_json, now, state.room_code),
                )
            else:
                cursor = await conn.execute(
                    """
                    UPDATE rooms
                    SET state_json = ?, updated_at = ?
                    WHERE code = ?;
                    """,
                    (state.model_dump_json(), now, state.room_code),
                )
            if cursor.rowcount == 0:
                raise KeyError(f"Room '{state.room_code}' does not exist")
            await conn.commit()

    async def list_resolving_room_codes(self) -> list[str]:
        async with self._connect() as conn:
            async with conn.execute("SELECT code, state_json FROM rooms;") as cursor:
                rows = await cursor.fetchall()
        codes: list[str] = []
        for row in rows:
            try:
                data = json.loads(row["state_json"])
                if data.get("phase") == "RESOLVING":
                    codes.append(str(row["code"]))
            except json.JSONDecodeError:
                continue
        return codes

    async def create_turn_record(
        self,
        *,
        room_code: str,
        turn_number: int,
        state_before_json: str,
        actions_json: str,
    ) -> int:
        now = _utc_now_iso()
        async with self._connect() as conn:
            cursor = await conn.execute(
                """
                INSERT INTO turns (
                    room_code, turn_number, state_before_json, actions_json, status, created_at
                )
                VALUES (?, ?, ?, ?, 'resolving', ?);
                """,
                (room_code, turn_number, state_before_json, actions_json, now),
            )
            await conn.commit()
            return int(cursor.lastrowid)

    async def update_turn_rolls(self, turn_id: int, *, rolls_json: str) -> None:
        async with self._connect() as conn:
            await conn.execute(
                "UPDATE turns SET rolls_json = ? WHERE id = ?;",
                (rolls_json, turn_id),
            )
            await conn.commit()

    async def complete_turn_record(
        self,
        turn_id: int,
        *,
        rolls_json: str,
        llm_trace_json: str,
        narrative_json: str,
        state_after_json: str,
    ) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                UPDATE turns
                SET status = 'completed',
                    rolls_json = ?,
                    llm_trace_json = ?,
                    narrative_json = ?,
                    state_after_json = ?
                WHERE id = ?;
                """,
                (rolls_json, llm_trace_json, narrative_json, state_after_json, turn_id),
            )
            await conn.commit()

    async def fail_turn_record(
        self,
        turn_id: int,
        *,
        llm_trace_json: str,
    ) -> None:
        async with self._connect() as conn:
            await conn.execute(
                """
                UPDATE turns
                SET status = 'failed',
                    llm_trace_json = ?
                WHERE id = ?;
                """,
                (llm_trace_json, turn_id),
            )
            await conn.commit()

    async def mark_turn_rolled_back(self, turn_id: int) -> None:
        async with self._connect() as conn:
            await conn.execute(
                "UPDATE turns SET status = 'rolled_back' WHERE id = ?;",
                (turn_id,),
            )
            await conn.commit()

    async def get_latest_turn(
        self,
        room_code: str,
        *,
        statuses: tuple[str, ...] | None = None,
    ) -> dict[str, Any] | None:
        async with self._connect() as conn:
            if statuses:
                placeholders = ",".join("?" for _ in statuses)
                sql = (
                    f"SELECT * FROM turns WHERE room_code = ? AND status IN ({placeholders}) "
                    "ORDER BY id DESC LIMIT 1;"
                )
                params: tuple[Any, ...] = (room_code, *statuses)
            else:
                sql = "SELECT * FROM turns WHERE room_code = ? ORDER BY id DESC LIMIT 1;"
                params = (room_code,)
            async with conn.execute(sql, params) as cursor:
                row = await cursor.fetchone()
        return dict(row) if row is not None else None

    async def list_turns(self, room_code: str) -> list[dict[str, Any]]:
        async with self._connect() as conn:
            async with conn.execute(
                "SELECT * FROM turns WHERE room_code = ? ORDER BY id ASC;",
                (room_code,),
            ) as cursor:
                rows = await cursor.fetchall()
        items: list[dict[str, Any]] = []
        for row in rows:
            items.append(
                {
                    "id": row["id"],
                    "room_code": row["room_code"],
                    "turn_number": row["turn_number"],
                    "status": row["status"],
                    "actions": _maybe_load_json(row["actions_json"]),
                    "rolls": _maybe_load_json(row["rolls_json"]),
                    "llm_trace": _maybe_load_json(row["llm_trace_json"]),
                    "narrative": _maybe_load_json(row["narrative_json"]),
                    "created_at": row["created_at"],
                }
            )
        return items

    async def list_turns_full(self, room_code: str) -> list[dict[str, Any]]:
        """Return full turn rows including state_before_json and state_after_json for text logs."""
        async with self._connect() as conn:
            async with conn.execute(
                "SELECT * FROM turns WHERE room_code = ? ORDER BY id ASC;",
                (room_code,),
            ) as cursor:
                rows = await cursor.fetchall()
        return [dict(row) for row in rows]
