from __future__ import annotations

import asyncio
import json
import random
import secrets
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import WebSocket

from backend.config import get_settings
from backend.db import Database
from backend.decay import SEASON_BASE_TEMP, format_display_date, time_of_day_for_hour
from backend.llm_client import LLMCallError, OpenRouterClient, StructuredLLMClient
from backend.models import (
    Difficulty,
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
    Vehicle,
)
from backend.patcher import CARRIED_LIMIT, all_humans_dead, spawn_dogs_for_dead_players
from backend.pipeline import run_epilogue, run_turn
from backend.projections import (
    admin_projection,
    host_projection,
    player_projection,
)

ROOM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ALLOWED_STEP_HOURS = (4, 12, 24, 72, 168, 720)

_BOT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "name": "Сергей",
        "age": 31,
        "gender": "M",
        "traits": ["Спокойный", "Запасливый"],
        "personal_goal": "Найти надёжную машину и генератор",
        "skills": {"driving": 2, "mechanics": 2, "survival": 1},
        "carried": ["Ключи", "Фонарик", "Мультитул"],
    },
    {
        "name": "Ольга",
        "age": 28,
        "gender": "F",
        "traits": ["Внимательная", "Решительная"],
        "personal_goal": "Собрать запас медикаментов для группы",
        "skills": {"medicine": 2, "crafting": 1, "survival": 1},
        "carried": ["Аптечка", "Блокнот", "Бутылка воды"],
    },
    {
        "name": "Дмитрий",
        "age": 34,
        "gender": "M",
        "traits": ["Упрямый", "Любопытный"],
        "personal_goal": "Разобраться с резервным питанием",
        "skills": {"electronics": 2, "mechanics": 1, "driving": 1},
        "carried": ["Пауэрбанк", "Отвёртка", "Изолента"],
    },
    {
        "name": "Елена",
        "age": 26,
        "gender": "F",
        "traits": ["Осторожная", "Находчивая"],
        "personal_goal": "Добраться до загородного дома",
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
    start_hour: int,
    season: Season,
    region: str,
) -> str:
    season_ru = {
        "winter": "зимы",
        "spring": "весны",
        "summer": "лета",
        "autumn": "осени",
    }[season]
    return (
        f"Прошло четыре часа с момента, когда в один миг исчезли все люди в мире. "
        f"Начало {season_ru}, {region}, около {start_hour:02d}:00. Сначала вы разошлись "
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
    ) -> None:
        self.db = db
        self._llm_client = llm_client
        self.rng = rng or random.Random()
        self._locks: dict[str, asyncio.Lock] = {}
        self._connections: dict[str, list[WSConnection]] = {}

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
        """Restore any rooms left in RESOLVING phase back to PLANNING."""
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
    # WebSocket management & SPEC.md §7.3 events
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
            except Exception:  # noqa: BLE001 — drop dead sockets safely
                dead.append(conn)

        for conn in dead:
            self.disconnect_ws(code, conn)

    async def broadcast_rolls_ready(
        self,
        room_code: str,
        state: GameState,
        rolls: TurnRolls,
    ) -> None:
        """Send public rolls to all; private secret roll STRICTLY to owner (and admin)."""
        code = _normalize_code(room_code)
        conns = list(self._connections.get(code, []))
        if not conns:
            return

        public_list = [r.model_dump() for r in rolls.public_rolls if r.is_public]
        players_by_id = {p.id: p for p in state.players}
        dead: list[WSConnection] = []
        for conn in conns:
            try:
                if conn.role == "host":
                    payload: dict[str, Any] = {
                        "turn": state.turn,
                        "public_rolls": public_list,
                    }
                elif conn.role == "admin":
                    payload = {
                        "turn": state.turn,
                        "public_rolls": public_list,
                        "secret_rolls": {k: v.model_dump() for k, v in rolls.secret_rolls.items()},
                        "defense_rolls": {k: v.model_dump() for k, v in rolls.defense_rolls.items()},
                    }
                else:
                    player = players_by_id.get(conn.player_id or "")
                    if player is None:
                        dead.append(conn)
                        continue
                    if player.entity_type == "dog":
                        payload = {
                            "turn": state.turn,
                            "public_rolls": public_list,
                        }
                    else:
                        own_secret = rolls.secret_rolls.get(player.id)
                        payload = {
                            "turn": state.turn,
                            "public_rolls": public_list,
                            "secret_roll": own_secret.model_dump() if own_secret else None,
                        }
                await conn.websocket.send_json({"type": "rolls_ready", "data": payload})
            except Exception:  # noqa: BLE001
                dead.append(conn)

        for conn in dead:
            self.disconnect_ws(code, conn)

    async def broadcast_error(self, room_code: str, message: str) -> None:
        code = _normalize_code(room_code)
        conns = list(self._connections.get(code, []))
        dead: list[WSConnection] = []
        for conn in conns:
            try:
                await conn.websocket.send_json({"type": "error", "data": {"message": message}})
            except Exception:  # noqa: BLE001
                dead.append(conn)
        for conn in dead:
            self.disconnect_ws(code, conn)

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
        start_hour: int = 17,
        season: Season = "summer",
        region: str = "Томская область",
        difficulty: Difficulty = "realistic",
        max_turns: int = 15,
        pvp_enabled: bool = True,
        room_code: str | None = None,
    ) -> GameState:
        if not (0 <= start_hour <= 23):
            raise InvalidActionError("start_hour must be in 0..23")
        if not (1 <= max_turns <= 100):
            raise InvalidActionError("max_turns must be in 1..100")

        if room_code:
            code = _normalize_code(room_code)
            if await self.db.get_room(code) is not None:
                raise ConflictError(f"Room '{code}' already exists")
        else:
            code = _generate_room_code(self.rng)
            while await self.db.get_room(code) is not None:
                code = _generate_room_code(self.rng)

        display_date, hour = format_display_date(start_hour, 4)
        base_temp = SEASON_BASE_TEMP[season]
        weather_by_season = {
            "winter": "Морозно, слабый снег",
            "spring": "Пасмурно, прохладно",
            "summer": "Пасмурно, без осадков",
            "autumn": "Облачно, сырой ветер",
        }
        state = GameState(
            room_code=code,
            turn=0,
            max_turns=max_turns,
            turn_version=0,
            phase="LOBBY",
            difficulty=difficulty,
            pvp_enabled=pvp_enabled,
            prologue_text=build_prologue(
                start_hour=start_hour,
                season=season,
                region=region.strip() or "Томская область",
            ),
            start_hour=start_hour,
            elapsed_hours=4,
            current_step_hours=4,
            display_date=display_date,
            time_of_day=time_of_day_for_hour(hour),
            season=season,
            region=region.strip() or "Томская область",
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
            vehicles=[
                Vehicle(
                    id="veh_1",
                    name="Toyota RAV4",
                    fuel_type="gasoline",
                    fuel_pct=50,
                    condition="ok",
                    location_id="loc_start",
                )
            ],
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
        traits: list[str] | None = None,
        personal_goal: str | None = None,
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

            clean_traits = [t.strip() for t in (traits or []) if t.strip()][:3]
            clean_carried = [c.strip() for c in (carried or []) if c.strip()][:CARRIED_LIMIT]

            player = Player(
                id=_next_player_id(state),
                token=secrets.token_urlsafe(16),
                is_bot=False,
                entity_type="human",
                name=clean_name[:40],
                age=age,
                gender=gender,
                status="active",
                is_afk=False,
                location_id=state.locations[0].id if state.locations else "loc_start",
                hp=100,
                stress=35,
                skills=skills or PlayerSkills(),
                traits=clean_traits,
                personal_goal=(personal_goal.strip()[:200] if personal_goal and personal_goal.strip() else None),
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
        traits: list[str] | None = None,
        personal_goal: str | None = None,
        skills: PlayerSkills | None = None,
        carried: list[str] | None = None,
        dog_name: str | None = None,
        dog_description: str | None = None,
    ) -> tuple[Player, GameState]:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            player = _find_player_by_token(state, token)

            if player.entity_type == "dog":
                if state.phase not in ("PLANNING", "REVIEW"):
                    raise ConflictError("Dog profile can only be updated in PLANNING or REVIEW")
                if dog_name is not None and dog_name.strip():
                    player.dog_name = dog_name.strip()[:40]
                if dog_description is not None:
                    player.dog_description = dog_description.strip()[:200] or None
            else:
                if state.phase != "LOBBY":
                    raise ConflictError("Human profile can only be edited in LOBBY")
                if name is not None and name.strip():
                    player.name = name.strip()[:40]
                if age is not None:
                    player.age = age
                if gender is not None:
                    player.gender = gender
                if traits is not None:
                    player.traits = [t.strip() for t in traits if t.strip()][:3]
                if personal_goal is not None:
                    player.personal_goal = personal_goal.strip()[:200] or None
                if skills is not None:
                    player.skills = skills
                if carried is not None:
                    player.carried = [c.strip() for c in carried if c.strip()][:CARRIED_LIMIT]

            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return player, state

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
                    start_hour=state.start_hour,
                    season=state.season,
                    region=state.region,
                )
            await self.db.save_room(state, preserve_epilogue=False)

        await self.broadcast_state(code, state)
        return state

    async def set_step_hours(self, room_code: str, step_hours: int) -> GameState:
        code = _normalize_code(room_code)
        if step_hours not in ALLOWED_STEP_HOURS:
            raise InvalidActionError(
                f"step_hours must be one of {ALLOWED_STEP_HOURS}"
            )
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase not in ("LOBBY", "PLANNING", "REVIEW"):
                raise ConflictError("Cannot change step_hours in current phase")
            state.current_step_hours = step_hours
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state

    async def create_squad(
        self, room_code: str, *, token: str, goal_text: str
    ) -> tuple[Squad, GameState]:
        code = _normalize_code(room_code)
        clean_goal = goal_text.strip()[:120]
        if not clean_goal:
            raise InvalidActionError("squad goal_text is required")

        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Squads can only be created during PLANNING")
            player = _find_player_by_token(state, token)
            if player.entity_type != "human" or player.status != "active":
                raise InvalidActionError("Only active human players can create squads")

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
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return squad, state

    async def delete_squad(
        self, room_code: str, *, token: str, squad_id: str
    ) -> GameState:
        code = _normalize_code(room_code)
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
                        update={"squad_id": None, "role_tag": None, "is_ready": False}
                    )
            state.turn_version += 1
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state

    async def join_squad(
        self, room_code: str, *, token: str, squad_id: str | None
    ) -> GameState:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Squad membership can only change during PLANNING")
            player = _find_player_by_token(state, token)
            if player.entity_type != "human" or player.status != "active":
                raise InvalidActionError("Only active human players can join squads")
            if squad_id is not None and not any(s.id == squad_id for s in state.squads):
                raise InvalidActionError(f"Squad '{squad_id}' not found")

            existing = next(
                (s for s in state.submissions if s.player_id == player.id), None
            )
            sub = (
                existing.model_copy(
                    update={
                        "squad_id": squad_id,
                        "role_tag": existing.role_tag if squad_id else None,
                        "is_ready": False,
                    }
                )
                if existing
                else PlayerSubmission(player_id=player.id, squad_id=squad_id)
            )
            _upsert_submission(state, sub)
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
        role_tag: str | None = None,
        action_text: str = "",
        secret_intent: str = "",
        dog_sense_mode: Literal["hint", "buff"] | None = None,
        dog_sense_target_id: str | None = None,
        is_ready: bool = True,
    ) -> tuple[GameState, bool]:
        """Save player submission and report whether all active non-AFK players are now ready."""
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, epilogue = await self._require_room(code)
            if state.phase != "PLANNING":
                raise ConflictError("Submissions are only accepted during PLANNING")
            player = _find_player_by_token(state, token)
            if player.status != "active":
                raise InvalidActionError("Only active players can submit actions")

            if player.entity_type == "dog":
                if secret_intent.strip():
                    raise InvalidActionError("Dogs cannot submit secret_intent")
                if squad_id is not None:
                    raise InvalidActionError("Dogs cannot join squads")
                target_id = dog_sense_target_id
                if dog_sense_mode == "buff":
                    if not target_id:
                        raise InvalidActionError(
                            "dog_sense_target_id is required when dog_sense_mode='buff'"
                        )
                    target = next((p for p in state.players if p.id == target_id), None)
                    if (
                        target is None
                        or target.entity_type != "human"
                        or target.status != "active"
                        or target.location_id != player.location_id
                    ):
                        raise InvalidActionError(
                            "Dog buff target must be an active human in the same location"
                        )
                else:
                    target_id = None

                submission = PlayerSubmission(
                    player_id=player.id,
                    squad_id=None,
                    role_tag=None,
                    action_text=action_text.strip()[:250],
                    secret_intent="",
                    dog_sense_mode=dog_sense_mode,
                    dog_sense_target_id=target_id,
                    is_ready=is_ready,
                )
            else:
                if dog_sense_mode is not None or dog_sense_target_id is not None:
                    raise InvalidActionError("Only dogs can use dog_sense_mode")
                if squad_id is not None and not any(s.id == squad_id for s in state.squads):
                    raise InvalidActionError(f"Squad '{squad_id}' not found")
                clean_action = action_text.strip()[:250]
                if is_ready and squad_id is None and not clean_action:
                    raise InvalidActionError("Solo action_text is required when ready")

                submission = PlayerSubmission(
                    player_id=player.id,
                    squad_id=squad_id,
                    role_tag=role_tag.strip()[:40] if role_tag else None,
                    action_text=clean_action,
                    secret_intent=secret_intent.strip()[:200],
                    dog_sense_mode=None,
                    dog_sense_target_id=None,
                    is_ready=is_ready,
                )

            _upsert_submission(state, submission)
            state.turn_version += 1
            should_auto_resolve = is_ready and all_active_ready(state)
            await self.db.save_room(state, epilogue=epilogue)

        await self.broadcast_state(code, state, epilogue)
        return state, should_auto_resolve

    async def toggle_afk(
        self, room_code: str, player_id: str, is_afk: bool | None = None
    ) -> GameState:
        code = _normalize_code(room_code)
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
        suppress_errors: bool = False,
    ) -> tuple[GameState, EpilogueOutput | None]:
        code = _normalize_code(room_code)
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
                    p.name if p.entity_type == "human" else (p.dog_name or p.id)
                    for p in state.players
                    if p.status == "active"
                    and not p.is_afk
                    and not (subs.get(p.id) and subs[p.id].is_ready)
                ]
                if suppress_errors:
                    return state, None
                raise ConflictError(f"Players not ready: {', '.join(unready)}")

            state_before = state.model_copy(deep=True)
            state_before_json = state_before.model_dump_json()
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
            state.last_dog_hints = {}
            state.turn_version += 1
            latest_version = state.turn_version
            await self.db.save_room(state, preserve_epilogue=False)
            await self.broadcast_state(code, state)

            async def on_rolls_ready(mid_state: GameState, rolls: TurnRolls) -> None:
                nonlocal latest_version
                latest_version += 1
                mid_state.room_code = code
                mid_state.turn_version = latest_version
                await self.db.save_room(mid_state, preserve_epilogue=False)
                await self.broadcast_rolls_ready(code, mid_state, rolls)
                await self.broadcast_state(code, mid_state)

            try:
                result = await run_turn(
                    state,
                    step_hours=step_hours,
                    llm_client=self._get_llm_client(),
                    rng=self.rng,
                    on_rolls_ready=on_rolls_ready,
                )
            except Exception as exc:  # noqa: BLE001 — restore snapshot safely on LLM failure
                latest_version += 1
                restored = state_before.model_copy(deep=True)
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
                "pre_warnings": result.pre_warnings,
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
                try:
                    final_state, ep_res = await run_epilogue(
                        final_state, self._get_llm_client()
                    )
                    epilogue_out = ep_res.parsed
                    latest_version += 1
                    final_state.turn_version = latest_version
                    await self.db.save_room(final_state, epilogue=epilogue_out)
                except Exception as exc:  # noqa: BLE001 — keep EPILOGUE phase so host can retry
                    await self.broadcast_error(
                        code,
                        f"Все люди погибли, но генерация эпилога не удалась: {exc}",
                    )

            await self.broadcast_state(code, final_state, epilogue_out)
            return final_state, epilogue_out

    async def next_turn(
        self, room_code: str, *, step_hours: int | None = None
    ) -> tuple[GameState, EpilogueOutput | None]:
        code = _normalize_code(room_code)
        if step_hours is not None and step_hours not in ALLOWED_STEP_HOURS:
            raise InvalidActionError(
                f"step_hours must be one of {ALLOWED_STEP_HOURS}"
            )
        async with self._get_lock(code):
            state, _ = await self._require_room(code)
            if state.phase != "REVIEW":
                raise ConflictError("Next turn is only available from REVIEW")

            if all_humans_dead(state):
                state, ep_res = await run_epilogue(state, self._get_llm_client())
                state.turn_version += 1
                await self.db.save_room(state, epilogue=ep_res.parsed)
                await self.broadcast_state(code, state, ep_res.parsed)
                return state, ep_res.parsed

            # Dead humans transition to immortal dogs on the NEXT turn (SPEC.md §1.7)
            spawn_dogs_for_dead_players(state)

            state.squads = []
            state.submissions = []
            state.last_public_rolls = []
            state.last_secret_rolls = {}
            state.last_narrative = None
            state.last_player_notes = {}
            state.last_dog_hints = {}
            if step_hours is not None:
                state.current_step_hours = step_hours
            state.phase = "PLANNING"
            state.turn_version += 1
            await self.db.save_room(state, preserve_epilogue=False)

        await self.broadcast_state(code, state, None)
        return state, None

    async def rollback_turn(self, room_code: str) -> GameState:
        code = _normalize_code(room_code)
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
            restored.turn_version = current.turn_version + 1
            await self.db.save_room(restored, preserve_epilogue=False)
            await self.db.mark_turn_rolled_back(int(turn_row["id"]))

        await self.broadcast_state(code, restored, None)
        return restored

    async def finish_game_epilogue(
        self, room_code: str
    ) -> tuple[GameState, EpilogueOutput]:
        code = _normalize_code(room_code)
        async with self._get_lock(code):
            state, _ = await self._require_room(code)
            if state.phase == "LOBBY":
                raise ConflictError("Cannot generate epilogue before game starts")
            final_state, ep_res = await run_epilogue(state, self._get_llm_client())
            final_state.turn_version = state.turn_version + 1
            await self.db.save_room(final_state, epilogue=ep_res.parsed)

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
                entity_type="human",
                name=bot_name,
                age=tmpl["age"],
                gender=tmpl["gender"],
                status="active",
                is_afk=False,
                location_id=state.locations[0].id if state.locations else "loc_start",
                hp=100,
                stress=35,
                skills=PlayerSkills(**tmpl["skills"]),
                traits=list(tmpl["traits"]),
                personal_goal=tmpl["personal_goal"],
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
                if not player.is_bot or player.status != "active":
                    continue
                if player.entity_type == "dog":
                    allies = [
                        p
                        for p in state.players
                        if p.entity_type == "human"
                        and p.status == "active"
                        and p.location_id == player.location_id
                    ]
                    if allies:
                        sub = PlayerSubmission(
                            player_id=player.id,
                            action_text="Держусь рядом и настороженно принюхиваюсь к воздуху",
                            dog_sense_mode="buff",
                            dog_sense_target_id=allies[0].id,
                            is_ready=True,
                        )
                    else:
                        sub = PlayerSubmission(
                            player_id=player.id,
                            action_text="Обнюхиваю периметр и прислушиваюсь к звукам вокруг",
                            dog_sense_mode="hint",
                            is_ready=True,
                        )
                else:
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
