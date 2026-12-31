from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import (
    FastAPI,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from backend.config import get_settings
from backend.db import Database
from backend.llm_client import StructuredLLMClient
from backend.models import Gender, PlayerSkills
from backend.room_manager import (
    ConflictError,
    DEFAULT_COUNTDOWN_SECONDS,
    InvalidActionError,
    RoleType,
    RoomError,
    RoomManager,
    RoomNotFoundError,
    UnauthorizedError,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"


# ---------------------------------------------------------------------------
# Request schemas
# ---------------------------------------------------------------------------


class _ReqModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateRoomRequest(_ReqModel):
    start_datetime: str | None = None
    region: str = "Томская область"
    target_years: int = Field(default=0, ge=0, le=50)
    target_months: int = Field(default=0, ge=0, le=120)
    target_days: int = Field(default=10, ge=0, le=3650)
    pvp_enabled: bool = True


class JoinRoomRequest(_ReqModel):
    name: str
    age: int | None = None
    gender: Gender | None = None
    skills: PlayerSkills = Field(default_factory=PlayerSkills)
    carried: list[str] = Field(default_factory=list)
    existing_token: str | None = None


class ProfileRequest(_ReqModel):
    token: str
    name: str | None = None
    age: int | None = None
    gender: Gender | None = None
    skills: PlayerSkills | None = None
    carried: list[str] | None = None


class LeaveRoomRequest(_ReqModel):
    token: str


class CreateSquadRequest(_ReqModel):
    token: str
    goal_text: str


class EditSquadRequest(_ReqModel):
    token: str
    goal_text: str


class KickSquadRequest(_ReqModel):
    token: str
    player_id: str


class JoinSquadRequest(_ReqModel):
    token: str
    squad_id: str | None = None


class SubmitTurnRequest(_ReqModel):
    token: str
    squad_id: str | None = None
    action_text: str = ""
    secret_intent: str = ""
    is_ready: bool = True
    auto_resolve: bool = True


class HostActionRequest(_ReqModel):
    action: Literal[
        "start_game",
        "next_turn",
        "force_resolve",
        "retry_resolve",
        "rollback_turn",
        "toggle_afk",
        "trigger_epilogue",
        "continue_sandbox",
        "set_step_hours",
    ]
    step_hours: int | None = None
    player_id: str | None = None
    is_afk: bool | None = None


class AdminDevRequest(_ReqModel):
    action: Literal["add_bot", "autofill_bots"]
    name: str | None = None


def _raise_http(exc: RoomError) -> None:
    if isinstance(exc, RoomNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, UnauthorizedError):
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if isinstance(exc, ConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, InvalidActionError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=400, detail=str(exc)) from exc


def _serve_spa(route_label: str):
    index_path = STATIC_DIR / "index.html"
    if index_path.is_file():
        return FileResponse(index_path)
    return HTMLResponse(
        content=(
            f"<!doctype html><html lang='ru'><head><meta charset='utf-8'>"
            f"<title>Пустой мир — {route_label}</title></head>"
            f"<body><h1>Пустой мир ({route_label})</h1>"
            f"<p>Фронтенд собирается в backend/static.</p></body></html>"
        ),
        status_code=200,
    )


def create_app(
    *,
    db_path: str | Path | None = None,
    llm_client: StructuredLLMClient | None = None,
    countdown_seconds: float = DEFAULT_COUNTDOWN_SECONDS,
) -> FastAPI:
    db = Database(db_path=db_path)
    manager = RoomManager(
        db=db,
        llm_client=llm_client,
        countdown_seconds=countdown_seconds,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await db.init()
        await manager.recover_stuck_rooms()
        yield

    app = FastAPI(title="Пустой мир API", version="0.2.0", lifespan=lifespan)
    app.state.db = db
    app.state.room_manager = manager

    assets_dir = STATIC_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    # ------------------------------------------------------------------
    # Health & public config
    # ------------------------------------------------------------------

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/config")
    async def public_config() -> dict[str, str]:
        settings = get_settings()
        return {"public_base_url": settings.public_base_url}

    # ------------------------------------------------------------------
    # REST API
    # ------------------------------------------------------------------

    @app.post("/api/rooms")
    async def create_room(req: CreateRoomRequest):
        try:
            state = await manager.create_room(
                start_datetime=req.start_datetime,
                region=req.region,
                target_years=req.target_years,
                target_months=req.target_months,
                target_days=req.target_days,
                pvp_enabled=req.pvp_enabled,
            )
        except RoomError as exc:
            _raise_http(exc)
        view = await manager.get_state_view(state.room_code, role="host")
        return {"room_code": state.room_code, "state": view}

    @app.get("/api/rooms/{code}/state")
    async def get_room_state(
        code: str,
        role: RoleType = Query(default="host"),
        token: str | None = Query(default=None),
    ):
        try:
            return await manager.get_state_view(code, role=role, token=token)
        except RoomError as exc:
            _raise_http(exc)

    @app.post("/api/rooms/{code}/join")
    async def join_room(code: str, req: JoinRoomRequest):
        try:
            player, _ = await manager.join_room(
                code,
                name=req.name,
                age=req.age,
                gender=req.gender,
                skills=req.skills,
                carried=req.carried,
                existing_token=req.existing_token,
            )
            view = await manager.get_state_view(code, role="player", token=player.token)
        except RoomError as exc:
            _raise_http(exc)
        return {
            "player_id": player.id,
            "player_token": player.token,
            "state": view,
        }

    @app.put("/api/rooms/{code}/profile")
    async def update_profile(code: str, req: ProfileRequest):
        try:
            player, _ = await manager.update_player_profile(
                code,
                token=req.token,
                name=req.name,
                age=req.age,
                gender=req.gender,
                skills=req.skills,
                carried=req.carried,
            )
            view = await manager.get_state_view(code, role="player", token=player.token)
        except RoomError as exc:
            _raise_http(exc)
        return {"player_id": player.id, "state": view}

    @app.post("/api/rooms/{code}/leave")
    async def leave_room(code: str, req: LeaveRoomRequest):
        try:
            await manager.leave_room(code, token=req.token)
            view = await manager.get_state_view(code, role="host")
        except RoomError as exc:
            _raise_http(exc)
        return {"ok": True, "state": view}

    @app.post("/api/rooms/{code}/squads")
    async def create_squad(code: str, req: CreateSquadRequest):
        try:
            squad, _ = await manager.create_squad(
                code, token=req.token, goal_text=req.goal_text
            )
            view = await manager.get_state_view(code, role="player", token=req.token)
        except RoomError as exc:
            _raise_http(exc)
        return {"squad": squad.model_dump(), "state": view}

    @app.put("/api/rooms/{code}/squads/{sid}")
    async def edit_squad(code: str, sid: str, req: EditSquadRequest):
        try:
            squad, _ = await manager.edit_squad(
                code, token=req.token, squad_id=sid, goal_text=req.goal_text
            )
            view = await manager.get_state_view(code, role="player", token=req.token)
        except RoomError as exc:
            _raise_http(exc)
        return {"squad": squad.model_dump(), "state": view}

    @app.post("/api/rooms/{code}/squads/{sid}/kick")
    async def kick_from_squad(code: str, sid: str, req: KickSquadRequest):
        try:
            await manager.kick_from_squad(
                code,
                token=req.token,
                squad_id=sid,
                target_player_id=req.player_id,
            )
            view = await manager.get_state_view(code, role="player", token=req.token)
        except RoomError as exc:
            _raise_http(exc)
        return {"state": view}

    @app.post("/api/rooms/{code}/squads/join")
    async def join_squad(code: str, req: JoinSquadRequest):
        try:
            await manager.join_squad(code, token=req.token, squad_id=req.squad_id)
            view = await manager.get_state_view(code, role="player", token=req.token)
        except RoomError as exc:
            _raise_http(exc)
        return {"state": view}

    @app.delete("/api/rooms/{code}/squads/{sid}")
    async def delete_squad(
        code: str,
        sid: str,
        token: str = Query(...),
    ):
        try:
            await manager.delete_squad(code, token=token, squad_id=sid)
            view = await manager.get_state_view(code, role="player", token=token)
        except RoomError as exc:
            _raise_http(exc)
        return {"state": view}

    @app.post("/api/rooms/{code}/submit")
    async def submit_turn(code: str, req: SubmitTurnRequest):
        try:
            _, countdown_started = await manager.submit_turn(
                code,
                token=req.token,
                squad_id=req.squad_id,
                action_text=req.action_text,
                secret_intent=req.secret_intent,
                is_ready=req.is_ready,
                auto_resolve=req.auto_resolve,
            )
            view = await manager.get_state_view(code, role="player", token=req.token)
        except RoomError as exc:
            _raise_http(exc)

        return {"countdown_started": countdown_started, "state": view}

    @app.post("/api/rooms/{code}/host/action")
    async def host_action(code: str, req: HostActionRequest):
        try:
            if req.action == "start_game":
                state = await manager.start_game(code)
            elif req.action == "next_turn":
                state, _ = await manager.next_turn(code, step_hours=req.step_hours)
            elif req.action == "force_resolve":
                state, _ = await manager.resolve_turn(code, force=True)
            elif req.action == "retry_resolve":
                state, _ = await manager.resolve_turn(
                    code, force=True, reuse_pending_rolls=True
                )
            elif req.action == "rollback_turn":
                state = await manager.rollback_turn(code)
            elif req.action == "toggle_afk":
                if not req.player_id:
                    raise InvalidActionError("player_id is required for toggle_afk")
                state = await manager.toggle_afk(code, req.player_id, req.is_afk)
            elif req.action == "trigger_epilogue":
                state, _ = await manager.finish_game_epilogue(code)
            elif req.action == "continue_sandbox":
                state = await manager.continue_sandbox(code, step_hours=req.step_hours)
            elif req.action == "set_step_hours":
                if req.step_hours is None:
                    raise InvalidActionError("step_hours is required for set_step_hours")
                state = await manager.set_step_hours(code, req.step_hours)
            else:
                raise InvalidActionError(f"Unsupported host action: {req.action}")
            view = await manager.get_state_view(state.room_code, role="host")
        except RoomError as exc:
            _raise_http(exc)
        except Exception as exc:  # noqa: BLE001 — return clean 502 on LLM failure
            raise HTTPException(status_code=502, detail=f"LLM error: {exc}") from exc
        return {"state": view}

    @app.get("/api/rooms/{code}/epilogue/secrets")
    async def epilogue_secrets(code: str):
        try:
            return await manager.get_epilogue_secrets(code)
        except RoomError as exc:
            _raise_http(exc)

    # ------------------------------------------------------------------
    # Admin & solo-testing API (/admin123)
    # ------------------------------------------------------------------

    @app.get("/api/rooms/{code}/admin")
    async def admin_state(code: str):
        try:
            return await manager.get_state_view(code, role="admin")
        except RoomError as exc:
            _raise_http(exc)

    @app.post("/api/rooms/{code}/admin/dev")
    async def admin_dev(code: str, req: AdminDevRequest):
        try:
            if req.action == "add_bot":
                bot, _ = await manager.add_bot(code, name=req.name)
                view = await manager.get_state_view(code, role="admin")
                return {"bot_id": bot.id, "bot_token": bot.token, "admin": view}
            if req.action == "autofill_bots":
                filled, _ = await manager.autofill_bots(code)
                view = await manager.get_state_view(code, role="admin")
                return {"filled": filled, "admin": view}
            raise InvalidActionError(f"Unsupported admin dev action: {req.action}")
        except RoomError as exc:
            _raise_http(exc)

    # ------------------------------------------------------------------
    # WebSocket (role-isolated delivery)
    # ------------------------------------------------------------------

    @app.websocket("/ws/{code}")
    async def room_websocket(
        websocket: WebSocket,
        code: str,
        role: RoleType = Query(default="host"),
        token: str | None = Query(default=None),
    ):
        conn = None
        try:
            conn = await manager.connect_ws(code, websocket, role=role, token=token)
            while True:
                msg = await websocket.receive_json()
                if isinstance(msg, dict) and msg.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
        except RoomNotFoundError:
            await websocket.close(code=4404, reason="Room not found")
        except UnauthorizedError:
            await websocket.close(code=4401, reason="Unauthorized")
        except WebSocketDisconnect:
            pass
        finally:
            if conn is not None:
                manager.disconnect_ws(code, conn)

    # ------------------------------------------------------------------
    # Static SPA fallback (/host, /play, /info, /admin123)
    # ------------------------------------------------------------------

    @app.get("/")
    async def page_root():
        return _serve_spa("/")

    @app.get("/host")
    async def page_host():
        return _serve_spa("/host")

    @app.get("/play")
    async def page_play():
        return _serve_spa("/play")

    @app.get("/info")
    async def page_info():
        return _serve_spa("/info")

    @app.get("/admin123")
    async def page_admin():
        return _serve_spa("/admin123")

    @app.get("/{full_path:path}")
    async def page_fallback(full_path: str):
        if full_path.startswith("api/") or full_path.startswith("ws/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = STATIC_DIR / full_path
        if STATIC_DIR.is_dir() and candidate.is_file():
            try:
                candidate.resolve().relative_to(STATIC_DIR.resolve())
                return FileResponse(candidate)
            except ValueError:
                raise HTTPException(status_code=404, detail="Not found")
        return _serve_spa(f"/{full_path}")

    return app


app = create_app()
