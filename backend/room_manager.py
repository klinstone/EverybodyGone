from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import WebSocket

from backend.config import get_settings
from backend.db import Database
from backend.decay import (
    SEASON_BASE_TEMP,
    format_display_date,
    format_iso_datetime,
    parse_iso_datetime,
    season_for_month,
    time_of_day_for_hour,
)
from backend.exporter import save_room_log
from backend.llm_client import LLMCallError, OpenRouterClient, StructuredLLMClient
from backend.models import (
    EpilogueOutput,
    GameState,
    Gender,
    Location,
    Player,
    PlayerSkills,
    PlayerSubmission,
    ResourcePool,
    Season,
    Squad,
    TurnRolls,
    compute_target_hours,
)
from backend.patcher import CARRIED_LIMIT, all_players_dead
from backend.pipeline import run_epilogue, run_turn
from backend.projections import (
    admin_projection,
    host_projection,
    host_public_roll,
    player_projection,
)

ROOM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ALLOWED_STEP_HOURS = (4, 12, 24, 72, 168, 720)
SQUAD_GOAL_MAX_LEN = 200
SQUAD_ACTION_MAX_LEN = 300
SOLO_ACTION_MAX_LEN = 400
SECRET_INTENT_MAX_LEN = 300
DEFAULT_COUNTDOWN_SECONDS = 5.0

logger = logging.getLogger(__name__)

_BOT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "name": "Сергей",
        "age": 31,
        "gender": "M",
        "skills": {"driving": 2, "mechanics": 2, "survival": 1},
        "carried": ["Ключи", "Фонарик", "Мультитул"],
    },
    {
        "name": "Ольга",
        "age": 28,
        "gender": "F",
        "skills": {"medicine": 2, "crafting": 1, "survival": 1},
        "carried": ["Аптечка", "Блокнот", "Бутылка воды"],
    },
    {
        "name": "Дмитрий",
        "age": 34,
        "gender": "M",
        "skills": {"electronics": 2, "mechanics": 1, "driving": 1},
        "carried": ["Пауэрбанк", "Отвёртка", "Изолента"],
    },
    {
        "name": "Елена",
        "age": 26,
        "gender": "F",
        "skills": {"survival": 2, "crafting": 2, "medicine": 1},
        "carried": ["Термос", "Нож", "Спички"],
    },
)

_BOT_ACTIONS: tuple[str, ...] = (
    "Осматриваю соседние помещения и проверяю запасы воды и консервов",
    "Проверяю окна, замки и припаркованные машины во дворе",
    "Собираю полезные мелочи, батарейки и тёплые вещи в прихожей",
    "Занимаюсь укреплением двери и сортировкой инструментов",
)


class RoomError(Exception):
    """Base domain error mapped to HTTP status codes in FastAPI."""


class RoomNotFoundError(RoomError):
    pass


class UnauthorizedError(RoomError):
    pass


class InvalidActionError(RoomError):
    pass


class ConflictError(RoomError):
    pass


RoleType = Literal["host", "player", "admin"]


@dataclass
class WSConnection:
    websocket: WebSocket
    role: RoleType
    player_id: str | None = None


def build_prologue(
    *,
    display_date: str,
    season: Season,
    region: str,
) -> str:
    season_ru = {
        "winter": "зима",
        "spring": "весна",
        "summer": "лето",
        "autumn": "осень",
    }[season]
    return (
        f"Прошло четыре часа с момента, когда в один миг исчезли все люди в мире. "
        f"{display_date} ({season_ru}), {region}. Сначала вы разошлись "
        f"по обычным делам, потом заметили застывшие машины, пустые улицы и пропажу близких. "
        f"Пережив первый шок и не найдя ни одной живой души вокруг, вы собрались в стартовой точке."
    )


def _generate_room_code(rng: random.Random) -> str:
    return "".join(rng.choice(ROOM_CODE_ALPHABET) for _ in range(6))


def _next_player_id(state: GameState) -> str:
    existing = {p.id for p in state.players}
    idx = 1
    while f"p{idx}" in existing:
        idx += 1
    return f"p{idx}"


def _next_squad_id(state: GameState) -> str:
    existing = {s.id for s in state.squads}
    idx = 1
    while f"sq{idx}" in existing:
        idx += 1
    return f"sq{idx}"


def _normalize_code(room_code: str) -> str:
    return room_code.strip().upper()


def _find_player_by_token(state: GameState, token: str) -> Player:
    cleaned = token.strip()
    if not cleaned:
        raise UnauthorizedError("Missing player token")
    for player in state.players:
        if secrets.compare_digest(player.token, cleaned):
            return player
    raise UnauthorizedError("Invalid player token")


def _upsert_submission(state: GameState, submission: PlayerSubmission) -> None:
    for idx, existing in enumerate(state.submissions):
        if existing.player_id == submission.player_id:
            state.submissions[idx] = submission
            return
    state.submissions.append(submission)


def all_active_ready(state: GameState) -> bool:
    """Return True if at least 1 active non-AFK player exists and all of them are ready."""
    required = [p for p in state.players if p.status == "active" and not p.is_afk]
    if not required:
        return False
    subs = {s.player_id: s for s in state.submissions}
    return all(bool(subs.get(p.id) and subs[p.id].is_ready) for p in required)


class RoomManager:
    def __init__(
        self,
        db: Database,
        *,
        llm_client: StructuredLLMClient | None = None,
        rng: random.Random | None = None,
        countdown_seconds: float = DEFAULT_COUNTDOWN_SECONDS,
        logs_dir: Path | None = None,
    ) -> None:
        self.db = db
        self._llm_client = llm_client
        self.rng = rng or random.Random()
        self.countdown_seconds = countdown_seconds
        self.logs_dir = Path(logs_dir) if logs_dir is not None else (db.db_path.parent / "logs")
        self._locks: dict[str, asyncio.Lock] = {}
        self._connections: dict[str, list[WSConnection]] = {}
        self._countdown_tasks: dict[str, asyncio.Task[None]] = {}

    async def _safe_save_log(self, room_code: str) -> None:
        try:
            await save_room_log(self.db, room_code, logs_dir=self.logs_dir)
        except Exception as exc:  # noqa: BLE001 — never fail a turn over log export IO
            logger.warning("Failed to auto-save room log for %s: %s", room_code, exc)

    def _get_lock(self, room_code: str) -> asyncio.Lock:
        lock = self._locks.get(room_code)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[room_code] = lock
        return lock

    def _get_llm_client(self) -> StructuredLLMClient:
        if self._llm_client is not None:
            return self._llm_client
        return OpenRouterClient(settings=get_settings())

    async def _require_room(
        self, room_code: str
    ) -> tuple[GameState, EpilogueOutput | None]:
        loaded = await self.db.get_room(room_code)
        if loaded is None:
            raise RoomNotFoundError(f"Room '{room_code}' not found")
        return loaded

    # ------------------------------------------------------------------
    # Startup recovery
    # ------------------------------------------------------------------

    async def recover_stuck_rooms(self) -> list[str]:
        """Restore any rooms left in RESOLVING phase back to PLANNING (preserving pending_rolls)."""
        stuck_codes = await self.db.list_resolving_room_codes()
        recovered: list[str] = []
        for code in stuck_codes:
            async with self._get_lock(code):
                loaded = await self.db.get_room(code)
                if loaded is None:
                    continue
                current_state, _ = loaded
                if current_state.phase != "RESOLVING":
                    continue
                latest_turn = await self.db.get_latest_turn(
                    code, statuses=("resolving",)
                )
                if latest_turn is not None:
                    restored = GameState.model_validate_json(
                        latest_turn["state_before_json"]
                    )
                    restored.phase = "PLANNING"
                    restored.pending_rolls = current_state.pending_rolls
                    restored.turn_version = max(
                        restored.turn_version, current_state.turn_version
                    ) + 1
                    await self.db.save_room(restored, preserve_epilogue=False)
                    await self.db.fail_turn_record(
                        int(latest_turn["id"]),
                        llm_trace_json=json.dumps(
                            {
                                "error": "Server restarted during RESOLVING; snapshot restored to PLANNING"
                            },
                            ensure_ascii=False,
                        ),
                    )
                else:
                    current_state.phase = "PLANNING"
                    current_state.turn_version += 1
                    await self.db.save_room(current_state, preserve_epilogue=False)
                recovered.append(code)
        return recovered

    # ------------------------------------------------------------------
    # 5-second countdown before RESOLVING
    # ------------------------------------------------------------------

    def has_active_countdown(self, room_code: str) -> bool:
        code = _normalize_code(room_code)
        task = self._countdown_tasks.get(code)
        return task is not None and not task.done()

    async def cancel_countdown(self, room_code: str, *, broadcast: bool = True) -> bool:
        code = _normalize_code(room_code)
        task = self._countdown_tasks.pop(code, None)
        if task is None or task.done():
            return False
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        if broadcast:
            await self.broadcast_event(code, "countdown_cancelled", {"room_code": code})
        return True

    async def start_countdown(self, room_code: str) -> str:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=False)
        ends_at = (
            datetime.now(timezone.utc) + timedelta(seconds=self.countdown_seconds)
        ).isoformat()
        seconds_int = max(1, int(math.ceil(self.countdown_seconds)))

        async def _runner() -> None:
            try:
                await asyncio.sleep(self.countdown_seconds)
                # Pop self before resolving so resolve_turn doesn't try to cancel itself
                self._countdown_tasks.pop(code, None)
                await self.resolve_turn(code, force=False, suppress_errors=True)
            except asyncio.CancelledError:
                return

        self._countdown_tasks[code] = asyncio.create_task(_runner())
        await self.broadcast_event(
            code,
            "countdown_started",
            {"seconds": seconds_int, "ends_at": ends_at},
        )
        return ends_at

    # ------------------------------------------------------------------
    # WebSocket management & events
    # ------------------------------------------------------------------

    async def connect_ws(
        self,
        room_code: str,
        websocket: WebSocket,
        *,
        role: RoleType,
        token: str | None = None,
    ) -> WSConnection:
        code = _normalize_code(room_code)
        state, epilogue = await self._require_room(code)

        player_id: str | None = None
        if role == "player":
            player = _find_player_by_token(state, token or "")
            player_id = player.id

        await websocket.accept()
        conn = WSConnection(websocket=websocket, role=role, player_id=player_id)
        self._connections.setdefault(code, []).append(conn)

        payload = await self._build_projection_for_conn(code, conn, state, epilogue)
        await websocket.send_json({"type": "state_updated", "data": payload})
        return conn

    def disconnect_ws(self, room_code: str, conn: WSConnection) -> None:
        code = _normalize_code(room_code)
        conns = self._connections.get(code)
        if not conns:
            return
        self._connections[code] = [c for c in conns if c is not conn]
        if not self._connections[code]:
            self._connections.pop(code, None)

    async def _build_projection_for_conn(
        self,
        room_code: str,
        conn: WSConnection,
        state: GameState,
        epilogue: EpilogueOutput | None,
    ) -> dict[str, Any]:
        if conn.role == "host":
            return host_projection(state, epilogue=epilogue)
        if conn.role == "admin":
            turns = await self.db.list_turns(room_code)
            return admin_projection(state, turns=turns, epilogue=epilogue)
        if conn.player_id is not None:
            return player_projection(state, conn.player_id, epilogue=epilogue)
        raise UnauthorizedError("Missing player_id for player WebSocket")

    async def broadcast_event(
        self, room_code: str, event_type: str, payload: dict[str, Any]
    ) -> None:
        code = _normalize_code(room_code)
        conns = list(self._connections.get(code, []))
        dead: list[WSConnection] = []
        for conn in conns:
            try:
                await conn.websocket.send_json({"type": event_type, "data": payload})
            except Exception:  # noqa: BLE001
                dead.append(conn)
        for conn in dead:
            self.disconnect_ws(code, conn)

    async def broadcast_state(
        self,
        room_code: str,
        state: GameState | None = None,
        epilogue: EpilogueOutput | None = None,
    ) -> None:
        code = _normalize_code(room_code)
        conns = list(self._connections.get(code, []))
        if not conns:
            return

        if state is None:
            loaded = await self.db.get_room(code)
            if loaded is None:
                return
            state, epilogue = loaded

        host_payload = host_projection(state, epilogue=epilogue)
        admin_payload: dict[str, Any] | None = None
        if any(c.role == "admin" for c in conns):
            turns = await self.db.list_turns(code)
            admin_payload = admin_projection(state, turns=turns, epilogue=epilogue)

        dead: list[WSConnection] = []
        for conn in conns:
            try:
                if conn.role == "host":
                    data = host_payload
                elif conn.role == "admin":
                    data = admin_payload  # type: ignore[assignment]
                else:
                    if conn.player_id is None or not any(
                        p.id == conn.player_id for p in state.players
                    ):
                        dead.append(conn)
                        continue
                    data = player_projection(state, conn.player_id, epilogue=epilogue)
                await conn.websocket.send_json({"type": "state_updated", "data": data})
            except Exception:  # noqa: BLE001
                dead.append(conn)

        for conn in dead:
            self.disconnect_ws(code, conn)

    async def broadcast_rolls_ready(
        self,
        room_code: str,
        state: GameState,
        rolls: TurnRolls,
    ) -> None:
        """Send sanitized rolls to host, full own rolls to owner, and all rolls to admin."""
        code = _normalize_code(room_code)
        conns = list(self._connections.get(code, []))
        if not conns:
            return

        sanitized_public = [host_public_roll(r) for r in rolls.public_rolls if r.is_public]
        dead: list[WSConnection] = []
        for conn in conns:
            try:
                if conn.role == "host":
                    payload: dict[str, Any] = {
                        "turn": state.turn,
                        "public_rolls": sanitized_public,
                    }
                elif conn.role == "admin":
                    payload = {
                        "turn": state.turn,
                        "public_rolls": [r.model_dump() for r in rolls.public_rolls],
                        "secret_rolls": {k: v.model_dump() for k, v in rolls.secret_rolls.items()},
                        "defense_rolls": {k: v.model_dump() for k, v in rolls.defense_rolls.items()},
                    }
                else:
                    pid = conn.player_id or ""
                    own_public = next(
                        (r.model_dump() for r in rolls.public_rolls if pid in r.participant_ids),
                        None,
                    )
                    own_secret = rolls.secret_rolls.get(pid)
                    payload = {
                        "turn": state.turn,
                        "public_rolls": sanitized_public,
                        "my_public_roll": own_public,
                        "secret_roll": own_secret.model_dump() if own_secret else None,
                    }
                await conn.websocket.send_json({"type": "rolls_ready", "data": payload})
            except Exception:  # noqa: BLE001
                dead.append(conn)

        for conn in dead:
            self.disconnect_ws(code, conn)

    async def broadcast_error(self, room_code: str, message: str) -> None:
        await self.broadcast_event(room_code, "error", {"message": message})

    # ------------------------------------------------------------------
    # Read views
    # ------------------------------------------------------------------

    async def get_state_view(
        self,
        room_code: str,
        *,
        role: RoleType = "host",
        token: str | None = None,
    ) -> dict[str, Any]:
        code = _normalize_code(room_code)
        state, epilogue = await self._require_room(code)
        if role == "host":
            return host_projection(state, epilogue=epilogue)
        if role == "admin":
            turns = await self.db.list_turns(code)
            return admin_projection(state, turns=turns, epilogue=epilogue)
        player = _find_player_by_token(state, token or "")
        return player_projection(state, player.id, epilogue=epilogue)

    async def get_epilogue_secrets(self, room_code: str) -> dict[str, Any]:
        code = _normalize_code(room_code)
        state, epilogue = await self._require_room(code)
        if state.phase != "EPILOGUE":
            raise ConflictError("Secret log can only be revealed during EPILOGUE")
        return {
            "room_code": code,
            "secret_log": list(state.secret_log),
            "secrets_revealed": list(epilogue.secrets_revealed) if epilogue else [],
        }

    # ------------------------------------------------------------------
    # Room lifecycle & player actions
    # ------------------------------------------------------------------

    async def create_room(
        self,
        *,
        start_datetime: str | None = None,
        region: str = "Томская область",
        target_years: int = 0,
        target_months: int = 0,
        target_days: int = 10,
        pvp_enabled: bool = True,
        room_code: str | None = None,
    ) -> GameState:
        if target_years < 0 or target_months < 0 or target_days < 0:
            raise InvalidActionError("target_years, target_months, target_days must be >= 0")
        target_hours = compute_target_hours(target_years, target_months, target_days)

        if start_datetime and start_datetime.strip():
            try:
                start_dt = parse_iso_datetime(start_datetime)
            except ValueError as exc:
                raise InvalidActionError(
                    f"Invalid start_datetime ISO format (expected YYYY-MM-DDTHH:MM): {exc}"
                ) from exc
        else:
            start_dt = datetime.now().replace(second=0, microsecond=0)

        iso_start = format_iso_datetime(start_dt)
        season = season_for_month(start_dt.month)
        display_date = format_display_date(start_dt)
        base_temp = SEASON_BASE_TEMP[season]
        weather_by_season = {
            "winter": "Морозно, слабый снег",
            "spring": "Пасмурно, прохладно",
            "summer": "Пасмурно, без осадков",
            "autumn": "Облачно, сырой ветер",
        }

        if room_code:
            code = _normalize_code(room_code)
            if await self.db.get_room(code) is not None:
                raise ConflictError(f"Room '{code}' already exists")
        else:
            code = _generate_room_code(self.rng)
            while await self.db.get_room(code) is not None:
                code = _generate_room_code(self.rng)

        clean_region = region.strip() or "Томская область"
        log_filename = f"{datetime.now().strftime('%Y-%m-%d_%H-%M')}_{code}.txt"
        state = GameState(
            room_code=code,
            turn=0,
            turn_version=0,
            phase="LOBBY",
            pvp_enabled=pvp_enabled,
            target_years=target_years,
            target_months=target_months,
            target_days=target_days,
            target_hours=target_hours,
            log_filename=log_filename,
            prologue_text=build_prologue(
                display_date=display_date,
                season=season,
                region=clean_region,
            ),
            start_datetime=iso_start,
            current_datetime=iso_start,
            elapsed_hours=4,
            current_step_hours=4,
            display_date=display_date,
            time_of_day=time_of_day_for_hour(start_dt.hour),
            season=season,
            region=clean_region,
            weather=weather_by_season[season],
            temperature_c=base_temp,
            locations=[
                Location(
                    id="loc_start",
                    name="Стартовая квартира",
                    type="urban",
                    is_base=False,
                    distance_note="0 км (старт)",
                    heat_source="central",
                    water_source="tap",
                    power_source="grid",
                    features=["Балкон", "Кладовая"],
                    resources=ResourcePool(food_rations=10, water_rations=10, meds=2),
                    stash=["Запасные батарейки", "Свечи"],
                )
            ],
            vehicles=[],  # No hardcoded starting car
        )
        await self.db.create_room(state)
        return state

    async def join_room(
        self,
        room_code: str,
        *,
        name: str,
        age: int | None = None,
        gender: Gender | None = None,
        skills: PlayerSkills | None = None,
        carried: list[str] | None = None,
        existing_token: str | None = None,
    ) -> tuple[Player, GameState]:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)

            if existing_token:
                for p in state.players:
                    if secrets.compare_digest(p.token, existing_token.strip()):
                        return p, state

            if state.phase != "LOBBY":
                raise ConflictError("Cannot join after game has left LOBBY")
            if len(state.players) >= 10:
                raise ConflictError("Room is full (max 10 players)")

            clean_name = name.strip()
            if not clean_name:
                raise InvalidActionError("Player name is required")

            clean_carried = [c.strip() for c in (carried or []) if c.strip()][:CARRIED_LIMIT]

            player = Player(
                id=_next_player_id(state),
                token=secrets.token_urlsafe(16),
                is_bot=False,
                name=clean_name[:40],
                age=age,
                gender=gender,
                status="active",
                is_afk=False,
                location_id=state.locations[0].id if state.locations else "loc_start",
                hp=100,
                stress=35,
                skills=skills or PlayerSkills(),
                carried=clean_carried,
            )
            state.players.append(player)
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return player, state

    async def update_player_profile(
        self,
        room_code: str,
        *,
        token: str,
        name: str | None = None,
        age: int | None = None,
        gender: Gender | None = None,
        skills: PlayerSkills | None = None,
        carried: list[str] | None = None,
    ) -> tuple[Player, GameState]:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            player = _find_player_by_token(state, token)

            if state.phase != "LOBBY":
                raise ConflictError("Profile can only be edited in LOBBY")
            if name is not None and name.strip():
                player.name = name.strip()[:40]
            if age is not None:
                player.age = age
            if gender is not None:
                player.gender = gender
            if skills is not None:
                player.skills = skills
            if carried is not None:
                player.carried = [c.strip() for c in carried if c.strip()][:CARRIED_LIMIT]

            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return player, state

    async def leave_room(self, room_code: str, *, token: str) -> GameState:
        """Remove player in LOBBY, or mark them AFK and unready in active phases."""
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            player = _find_player_by_token(state, token)

            if state.phase == "LOBBY":
                state.players = [p for p in state.players if p.id != player.id]
                state.submissions = [s for s in state.submissions if s.player_id != player.id]
                should_countdown = False
            else:
                player.is_afk = True
                for idx, sub in enumerate(state.submissions):
                    if sub.player_id == player.id:
                        state.submissions[idx] = sub.model_copy(update={"is_ready": False})
                        break
                state.pending_rolls = None
                should_countdown = bool(state.phase == "PLANNING" and all_active_ready(state))

            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        if should_countdown:
            await self.start_countdown(code)
        return state

    async def start_game(self, room_code: str) -> GameState:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, _ = await self._require_room(code)
            if state.phase != "LOBBY":
                raise ConflictError("Game can only be started from LOBBY")
            if not state.players:
                raise InvalidActionError("At least 1 player is required to start")
            state.phase = "PLANNING"
            state.turn_version += 1
            if not state.prologue_text:
                state.prologue_text = build_prologue(
                    display_date=state.display_date,
                    season=state.season,
                    region=state.region,
                )
            await self.db.save_room(state, preserve_epilogue=False)

        await self.broadcast_state(code, state)
        return state

    async def set_step_hours(self, room_code: str, step_hours: int) -> GameState:
        code = _normalize_code(room_code)
        if step_hours not in ALLOWED_STEP_HOURS:
            raise InvalidActionError(f"step_hours must be one of {ALLOWED_STEP_HOURS}")
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase not in ("LOBBY", "PLANNING", "REVIEW"):
                raise ConflictError("Cannot change step_hours in current phase")
            state.current_step_hours = step_hours
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state

    # ------------------------------------------------------------------
    # Squads management
    # ------------------------------------------------------------------

    async def create_squad(
        self, room_code: str, *, token: str, goal_text: str
    ) -> tuple[Squad, GameState]:
        code = _normalize_code(room_code)
        clean_goal = goal_text.strip()[:SQUAD_GOAL_MAX_LEN]
        if not clean_goal:
            raise InvalidActionError("squad goal_text is required")

        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Squads can only be created during PLANNING")
            player = _find_player_by_token(state, token)
            if player.status != "active":
                raise InvalidActionError("Only active players can create squads")

            squad = Squad(
                id=_next_squad_id(state),
                creator_player_id=player.id,
                goal_text=clean_goal,
            )
            state.squads.append(squad)
            existing = next(
                (s for s in state.submissions if s.player_id == player.id), None
            )
            sub = (
                existing.model_copy(update={"squad_id": squad.id, "is_ready": False})
                if existing
                else PlayerSubmission(player_id=player.id, squad_id=squad.id)
            )
            _upsert_submission(state, sub)
            state.pending_rolls = None
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return squad, state

    async def edit_squad(
        self, room_code: str, *, token: str, squad_id: str, goal_text: str
    ) -> tuple[Squad, GameState]:
        code = _normalize_code(room_code)
        clean_goal = goal_text.strip()[:SQUAD_GOAL_MAX_LEN]
        if not clean_goal:
            raise InvalidActionError("squad goal_text is required")

        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Squads can only be edited during PLANNING")
            player = _find_player_by_token(state, token)
            squad = next((s for s in state.squads if s.id == squad_id), None)
            if squad is None:
                raise InvalidActionError(f"Squad '{squad_id}' not found")
            if squad.creator_player_id != player.id:
                raise UnauthorizedError("Only the squad creator can edit the squad")

            squad.goal_text = clean_goal
            for idx, sub in enumerate(state.submissions):
                if sub.squad_id == squad_id:
                    state.submissions[idx] = sub.model_copy(update={"is_ready": False})
            state.pending_rolls = None
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return squad, state

    async def kick_from_squad(
        self, room_code: str, *, token: str, squad_id: str, target_player_id: str
    ) -> GameState:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Squads can only be modified during PLANNING")
            player = _find_player_by_token(state, token)
            squad = next((s for s in state.squads if s.id == squad_id), None)
            if squad is None:
                raise InvalidActionError(f"Squad '{squad_id}' not found")
            if squad.creator_player_id != player.id:
                raise UnauthorizedError("Only the squad creator can kick members")
            if target_player_id == player.id:
                raise InvalidActionError("Creator cannot kick self; delete the squad instead")

            found = False
            for idx, sub in enumerate(state.submissions):
                if sub.player_id == target_player_id and sub.squad_id == squad_id:
                    state.submissions[idx] = sub.model_copy(
                        update={"squad_id": None, "is_ready": False}
                    )
                    found = True
                    break
            if not found:
                raise InvalidActionError(
                    f"Player '{target_player_id}' is not in squad '{squad_id}'"
                )

            state.pending_rolls = None
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state

    async def delete_squad(
        self, room_code: str, *, token: str, squad_id: str
    ) -> GameState:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Squads can only be deleted during PLANNING")
            player = _find_player_by_token(state, token)
            squad = next((s for s in state.squads if s.id == squad_id), None)
            if squad is None:
                raise InvalidActionError(f"Squad '{squad_id}' not found")
            if squad.creator_player_id != player.id:
                raise UnauthorizedError("Only the squad creator can disband the squad")

            state.squads = [s for s in state.squads if s.id != squad_id]
            for idx, sub in enumerate(state.submissions):
                if sub.squad_id == squad_id:
                    state.submissions[idx] = sub.model_copy(
                        update={"squad_id": None, "is_ready": False}
                    )
            state.pending_rolls = None
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state

    async def join_squad(
        self, room_code: str, *, token: str, squad_id: str | None
    ) -> GameState:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Squad membership can only change during PLANNING")
            player = _find_player_by_token(state, token)
            if player.status != "active":
                raise InvalidActionError("Only active players can join squads")
            if squad_id is not None and not any(s.id == squad_id for s in state.squads):
                raise InvalidActionError(f"Squad '{squad_id}' not found")

            existing = next(
                (s for s in state.submissions if s.player_id == player.id), None
            )
            sub = (
                existing.model_copy(update={"squad_id": squad_id, "is_ready": False})
                if existing
                else PlayerSubmission(player_id=player.id, squad_id=squad_id)
            )
            _upsert_submission(state, sub)
            state.pending_rolls = None
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state

    async def submit_turn(
        self,
        room_code: str,
        *,
        token: str,
        squad_id: str | None = None,
        action_text: str = "",
        secret_intent: str = "",
        is_ready: bool = True,
        auto_resolve: bool = True,
    ) -> tuple[GameState, bool]:
        """Save submission, cancel countdown on edits, and start 5s countdown if all ready."""
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Submissions are only accepted during PLANNING")
            player = _find_player_by_token(state, token)
            if player.status != "active":
                raise InvalidActionError("Only active players can submit actions")

            if squad_id is not None and not any(s.id == squad_id for s in state.squads):
                raise InvalidActionError(f"Squad '{squad_id}' not found")

            max_action_len = SQUAD_ACTION_MAX_LEN if squad_id else SOLO_ACTION_MAX_LEN
            clean_action = action_text.strip()[:max_action_len]
            if is_ready and squad_id is None and not clean_action:
                raise InvalidActionError("Solo action_text is required when ready")

            submission = PlayerSubmission(
                player_id=player.id,
                squad_id=squad_id,
                action_text=clean_action,
                secret_intent=secret_intent.strip()[:SECRET_INTENT_MAX_LEN],
                is_ready=is_ready,
            )

            _upsert_submission(state, submission)
            state.pending_rolls = None
            state.turn_version += 1
            should_countdown = bool(auto_resolve and is_ready and all_active_ready(state))
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        if should_countdown:
            await self.start_countdown(code)
        return state, should_countdown

    async def toggle_afk(
        self, room_code: str, player_id: str, is_afk: bool | None = None
    ) -> GameState:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            player = next((p for p in state.players if p.id == player_id), None)
            if player is None:
                raise InvalidActionError(f"Player '{player_id}' not found")
            player.is_afk = (not player.is_afk) if is_afk is None else is_afk
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state

    # ------------------------------------------------------------------
    # Turn resolution (NO DB transaction held during LLM HTTP calls!)
    # ------------------------------------------------------------------

    async def resolve_turn(
        self,
        room_code: str,
        *,
        force: bool = False,
        reuse_pending_rolls: bool = False,
        suppress_errors: bool = False,
    ) -> tuple[GameState, EpilogueOutput | None]:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=False)
        async with self._get_lock(code):
            loaded = await self.db.get_room(code)
            if loaded is None:
                if suppress_errors:
                    return None  # type: ignore[return-value]
                raise RoomNotFoundError(f"Room '{code}' not found")
            state, _ = loaded
            if state.phase != "PLANNING":
                if suppress_errors:
                    return state, None
                raise ConflictError("Turn can only be resolved from PLANNING")

            if not force and not all_active_ready(state):
                subs = {s.player_id: s for s in state.submissions}
                unready = [
                    p.name
                    for p in state.players
                    if p.status == "active"
                    and not p.is_afk
                    and not (subs.get(p.id) and subs[p.id].is_ready)
                ]
                if suppress_errors:
                    return state, None
                raise ConflictError(f"Players not ready: {', '.join(unready)}")

            if reuse_pending_rolls:
                if state.pending_rolls is None:
                    if suppress_errors:
                        return state, None
                    raise ConflictError("No saved pending_rolls available to retry")
                saved_rolls: TurnRolls | None = state.pending_rolls.model_copy(deep=True)
            else:
                saved_rolls = None

            state_before = state.model_copy(deep=True)
            state_before.pending_rolls = None
            state_before_json = state_before.model_dump_json()
            prior_summary = (
                state.last_narrative.public_summary
                if state.last_narrative
                else state.previous_summary
            )
            actions_json = json.dumps(
                {
                    "step_hours": state.current_step_hours,
                    "squads": [sq.model_dump() for sq in state.squads],
                    "submissions": [sub.model_dump() for sub in state.submissions],
                },
                ensure_ascii=False,
            )
            step_hours = state.current_step_hours
            turn_id = await self.db.create_turn_record(
                room_code=code,
                turn_number=state.turn + 1,
                state_before_json=state_before_json,
                actions_json=actions_json,
            )

            state.phase = "RESOLVING"
            state.last_public_rolls = []
            state.last_secret_rolls = {}
            state.last_narrative = None
            state.last_player_notes = {}
            state.last_player_deltas = {}
            state.last_random_event_tone = None
            state.last_infra_changes = []
            state.turn_version += 1
            latest_version = state.turn_version
            await self.db.save_room(state, preserve_epilogue=False)
            await self.broadcast_state(code, state)

            async def on_rolls_ready(mid_state: GameState, rolls: TurnRolls) -> None:
                nonlocal latest_version, saved_rolls
                saved_rolls = rolls.model_copy(deep=True)
                latest_version += 1
                mid_state.room_code = code
                mid_state.pending_rolls = rolls
                mid_state.turn_version = latest_version
                await self.db.update_turn_rolls(turn_id, rolls_json=rolls.model_dump_json())
                await self.db.save_room(mid_state, preserve_epilogue=False)
                await self.broadcast_rolls_ready(code, mid_state, rolls)
                await self.broadcast_state(code, mid_state)

            try:
                result = await run_turn(
                    state,
                    step_hours=step_hours,
                    llm_client=self._get_llm_client(),
                    rng=self.rng,
                    existing_rolls=saved_rolls,
                    previous_summary=prior_summary,
                    on_rolls_ready=on_rolls_ready,
                )
            except Exception as exc:  # noqa: BLE001 — preserve pending_rolls on LLM failure
                latest_version += 1
                restored = state_before.model_copy(deep=True)
                restored.pending_rolls = saved_rolls
                restored.turn_version = latest_version
                await self.db.save_room(restored, preserve_epilogue=False)
                trace_payload: dict[str, Any] = {"error": str(exc)}
                if isinstance(exc, LLMCallError):
                    trace_payload["attempts"] = [a.model_dump() for a in exc.attempts]
                await self.db.fail_turn_record(
                    turn_id,
                    llm_trace_json=json.dumps(trace_payload, ensure_ascii=False),
                )
                await self.broadcast_error(code, f"Ошибка генерации хода: {exc}")
                await self.broadcast_state(code, restored)
                if suppress_errors:
                    return restored, None
                raise

            final_state = result.state
            final_state.pending_rolls = None
            latest_version += 1
            final_state.turn_version = latest_version

            llm_trace_dict = {
                "step_hours": step_hours,
                "arbiter_model": result.arbiter_result.model_used,
                "arbiter_fallback_json_object": result.arbiter_result.used_json_object_fallback,
                "arbiter_prompt": result.arbiter_payload,
                "arbiter_raw": result.arbiter_result.raw_text,
                "arbiter_attempts": [a.model_dump() for a in result.arbiter_result.attempts],
                "narrator_model": result.narrator_result.model_used,
                "narrator_fallback_json_object": result.narrator_result.used_json_object_fallback,
                "narrator_prompt": result.narrator_payload,
                "narrator_raw": result.narrator_result.raw_text,
                "narrator_attempts": [a.model_dump() for a in result.narrator_result.attempts],
                "pre_consumed": result.pre_consumed,
                "pre_warnings": result.pre_warnings,
                "infra_changes": [c.model_dump() for c in result.decay_result.infra_changes],
                "patch_warnings": result.patch_report.warnings,
                "applied_ops": result.patch_report.applied_ops,
                "skipped_ops": result.patch_report.skipped_ops,
            }

            await self.db.save_room(final_state, preserve_epilogue=False)
            await self.db.complete_turn_record(
                turn_id,
                rolls_json=result.rolls.model_dump_json(),
                llm_trace_json=json.dumps(llm_trace_dict, ensure_ascii=False),
                narrative_json=result.narrator_result.parsed.model_dump_json(),
                state_after_json=final_state.model_dump_json(),
            )

            epilogue_out: EpilogueOutput | None = None
            if final_state.phase == "EPILOGUE":
                reason = final_state.epilogue_reason
                can_sandbox = final_state.can_continue_sandbox
                try:
                    final_state, ep_res = await run_epilogue(
                        final_state, self._get_llm_client()
                    )
                    final_state.epilogue_reason = reason
                    final_state.can_continue_sandbox = can_sandbox
                    epilogue_out = ep_res.parsed
                    latest_version += 1
                    final_state.turn_version = latest_version
                    await self.db.save_room(final_state, epilogue=epilogue_out)
                except Exception as exc:  # noqa: BLE001
                    msg = (
                        f"Цель выживания достигнута, но генерация эпилога не удалась: {exc}"
                        if reason == "goal_reached"
                        else f"Все игроки погибли, но генерация эпилога не удалась: {exc}"
                    )
                    await self.broadcast_error(code, msg)

            await self._safe_save_log(code)
            await self.broadcast_state(code, final_state, epilogue_out)
            return final_state, epilogue_out

    async def next_turn(
        self, room_code: str, *, step_hours: int | None = None
    ) -> tuple[GameState, EpilogueOutput | None]:
        code = _normalize_code(room_code)
        if step_hours is not None and step_hours not in ALLOWED_STEP_HOURS:
            raise InvalidActionError(f"step_hours must be one of {ALLOWED_STEP_HOURS}")
        async with self._get_lock(code):
            state, _ = await self._require_room(code)
            if state.phase != "REVIEW":
                raise ConflictError("Next turn is only available from REVIEW")

            if all_players_dead(state):
                state, ep_res = await run_epilogue(state, self._get_llm_client())
                state.epilogue_reason = "all_dead"
                state.can_continue_sandbox = False
                state.turn_version += 1
                await self.db.save_room(state, epilogue=ep_res.parsed)
                await self._safe_save_log(code)
                await self.broadcast_state(code, state, ep_res.parsed)
                return state, ep_res.parsed

            if state.last_narrative is not None:
                state.previous_summary = state.last_narrative.public_summary

            state.squads = []
            state.submissions = []
            state.pending_rolls = None
            state.last_public_rolls = []
            state.last_secret_rolls = {}
            state.last_narrative = None
            state.last_player_notes = {}
            state.last_player_deltas = {}
            state.last_random_event_tone = None
            state.last_infra_changes = []
            if step_hours is not None:
                state.current_step_hours = step_hours
            state.phase = "PLANNING"
            state.turn_version += 1
            await self.db.save_room(state, preserve_epilogue=False)

        await self.broadcast_state(code, state, None)
        return state, None

    async def continue_sandbox(
        self, room_code: str, *, step_hours: int | None = None
    ) -> GameState:
        """Continue surviving in sandbox mode after reaching target_hours."""
        code = _normalize_code(room_code)
        if step_hours is not None and step_hours not in ALLOWED_STEP_HOURS:
            raise InvalidActionError(f"step_hours must be one of {ALLOWED_STEP_HOURS}")
        async with self._get_lock(code):
            state, _ = await self._require_room(code)
            if state.phase != "EPILOGUE" or not state.can_continue_sandbox:
                raise ConflictError(
                    "Sandbox mode can only be started from EPILOGUE after reaching the survival goal"
                )

            if state.last_narrative is not None:
                state.previous_summary = state.last_narrative.public_summary

            state.sandbox_mode = True
            state.epilogue_reason = None
            state.can_continue_sandbox = False
            state.squads = []
            state.submissions = []
            state.pending_rolls = None
            state.last_public_rolls = []
            state.last_secret_rolls = {}
            state.last_narrative = None
            state.last_player_notes = {}
            state.last_player_deltas = {}
            state.last_random_event_tone = None
            state.last_infra_changes = []
            if step_hours is not None:
                state.current_step_hours = step_hours
            state.phase = "PLANNING"
            state.turn_version += 1
            await self.db.save_room(state, preserve_epilogue=False)

        await self.broadcast_state(code, state, None)
        return state

    async def rollback_turn(self, room_code: str) -> GameState:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=True)
        async with self._get_lock(code):
            current, _ = await self._require_room(code)
            if current.phase not in ("REVIEW", "EPILOGUE", "PLANNING"):
                raise ConflictError("Cannot rollback during active RESOLVING")

            turn_row = await self.db.get_latest_turn(
                code, statuses=("completed", "failed", "resolving")
            )
            if turn_row is None:
                raise ConflictError("No turn snapshot available to rollback")

            restored = GameState.model_validate_json(turn_row["state_before_json"])
            restored.phase = "PLANNING"
            restored.pending_rolls = None
            restored.turn_version = current.turn_version + 1
            await self.db.save_room(restored, preserve_epilogue=False)
            await self.db.mark_turn_rolled_back(int(turn_row["id"]))

        await self.broadcast_state(code, restored, None)
        return restored

    async def finish_game_epilogue(
        self, room_code: str
    ) -> tuple[GameState, EpilogueOutput]:
        code = _normalize_code(room_code)
        await self.cancel_countdown(code, broadcast=False)
        async with self._get_lock(code):
            state, _ = await self._require_room(code)
            if state.phase == "LOBBY":
                raise ConflictError("Cannot generate epilogue before game starts")
            final_state, ep_res = await run_epilogue(state, self._get_llm_client())
            final_state.epilogue_reason = "manual"
            final_state.can_continue_sandbox = False
            final_state.turn_version = state.turn_version + 1
            await self.db.save_room(final_state, epilogue=ep_res.parsed)
            await self._safe_save_log(code)

        await self.broadcast_state(code, final_state, ep_res.parsed)
        return final_state, ep_res.parsed

    # ------------------------------------------------------------------
    # Dev helpers (/admin123)
    # ------------------------------------------------------------------

    async def add_bot(
        self, room_code: str, *, name: str | None = None
    ) -> tuple[Player, GameState]:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase not in ("LOBBY", "PLANNING"):
                raise ConflictError("Bots can only be added in LOBBY or PLANNING")
            if len(state.players) >= 10:
                raise ConflictError("Room is full (max 10 players)")

            idx = len([p for p in state.players if p.is_bot])
            tmpl = _BOT_TEMPLATES[idx % len(_BOT_TEMPLATES)]
            bot_name = (name.strip()[:40] if name and name.strip() else f"{tmpl['name']} (бот)")

            bot = Player(
                id=_next_player_id(state),
                token=secrets.token_urlsafe(16),
                is_bot=True,
                name=bot_name,
                age=tmpl["age"],
                gender=tmpl["gender"],
                status="active",
                is_afk=False,
                location_id=state.locations[0].id if state.locations else "loc_start",
                hp=100,
                stress=35,
                skills=PlayerSkills(**tmpl["skills"]),
                carried=list(tmpl["carried"]),
            )
            state.players.append(bot)
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return bot, state

    async def autofill_bots(self, room_code: str) -> tuple[int, GameState]:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Autofill is only available during PLANNING")

            filled = 0
            for player in state.players:
                if not player.is_bot or player.status != "active" or player.is_afk:
                    continue
                sub = PlayerSubmission(
                    player_id=player.id,
                    action_text=self.rng.choice(_BOT_ACTIONS),
                    is_ready=True,
                )
                _upsert_submission(state, sub)
                filled += 1

            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return filled, state
