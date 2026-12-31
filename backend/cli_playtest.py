from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
from typing import Any, TypeVar

from pydantic import BaseModel

from backend.config import get_settings
from backend.llm_client import LLMCallAttemptLog, LLMCallResult, OpenRouterClient
from backend.models import (
    ArbiterOutput,
    EpilogueOutput,
    EnvironmentPatch,
    FactItem,
    GameState,
    Location,
    LocationOp,
    NarratorOutput,
    Player,
    PlayerEpilogue,
    PlayerOp,
    PlayerPrivateNote,
    PlayerSkills,
    PlayerSubmission,
    ResourcePool,
    Squad,
    ThreatOp,
    VehicleOp,
)
from backend.pipeline import run_epilogue, run_turn

TModel = TypeVar("TModel", bound=BaseModel)


class MockLLMClient:
    """Deterministic mock LLM client for offline playtest verification."""

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        output_model: type[TModel],
        schema_name: str,
        model_override: str | None = None,
    ) -> LLMCallResult[TModel]:
        model_name = model_override or "mock/v2-playtest"

        if output_model is ArbiterOutput:
            parsed: BaseModel = self._mock_arbiter(user_payload)
        elif output_model is NarratorOutput:
            parsed = self._mock_narrator(user_payload)
        elif output_model is EpilogueOutput:
            parsed = self._mock_epilogue(user_payload)
        else:
            raise ValueError(f"Unsupported mock output model: {output_model}")

        raw_text = parsed.model_dump_json(indent=2)
        return LLMCallResult(
            parsed=parsed,  # type: ignore[arg-type]
            raw_text=raw_text,
            model_used=model_name,
            used_json_object_fallback=False,
            attempts=[
                LLMCallAttemptLog(
                    stage="mock",
                    model=model_name,
                    response_mode="mock",
                    status_code=200,
                    finish_reason="stop",
                    latency_ms=1,
                    reasoning_tokens=0,
                )
            ],
        )

    def _mock_arbiter(self, payload: dict[str, Any]) -> ArbiterOutput:
        turn = payload["turn_context"]["turn"]
        if turn == 1:
            return ArbiterOutput(
                reasoning_brief=(
                    "Отряд успешно привёз воду и инструменты со двора. Илья в соло-вылазке "
                    "погиб от короткого замыкания, одновременно тайно пряча банку кофе."
                ),
                player_ops=[
                    PlayerOp(
                        player_id="p1",
                        stress_delta=-5,
                        add_carried=["Фонарик", "Мультитул"],
                        remove_carried=["аптечка"],
                    ),
                    PlayerOp(
                        player_id="p2",
                        stress_delta=-3,
                        add_carried=["Бинты"],
                    ),
                    PlayerOp(
                        player_id="p3",
                        hp_delta=-120,
                        stress_delta=20,
                        set_status="dead",
                        add_carried=["Секретная банка кофе"],
                    ),
                ],
                location_ops=[
                    LocationOp(
                        location_id="loc_start",
                        food_delta=4,
                        water_delta=6,
                        meds_delta=1,
                        remove_stash=["канистра"],
                    ),
                    LocationOp(
                        location_id="loc_yard",
                        is_new=True,
                        name="Заставленный двор и автосервис",
                        type="urban",
                        distance_note="0.4 км от старта",
                        heat_source="none",
                        water_source="none",
                        power_source="none",
                        add_stash=["Домкрат", "Моток верёвки"],
                        add_features=["Разбитая витрина автомагазина"],
                    ),
                ],
                vehicle_ops=[
                    VehicleOp(
                        vehicle_id="veh_found",
                        is_new=True,
                        name="Toyota RAV4",
                        fuel_type="gasoline",
                        fuel_pct=46,
                        condition="ok",
                        location_id="loc_yard",
                    )
                ],
                threat_ops=[
                    ThreatOp(
                        action="add",
                        threat_id="thr_spark",
                        description="Искрящийся щиток в подъезде первого этажа",
                        urgency="high",
                        location_id="loc_start",
                    )
                ],
                add_archives=["Справочник по автоэлектрике"],
                add_canon_facts=["Илья погиб у силового щитка на первом этаже"],
                environment=EnvironmentPatch(
                    weather="Пасмурно, морозно",
                    temperature_c=-12,
                ),
                facts=[
                    FactItem(
                        text="Алексей и Марина вместе принесли воду и фонари с соседнего двора.",
                        visibility="public",
                        visible_to_player_ids=["p1", "p2", "p3"],
                    ),
                    FactItem(
                        text="Илья погиб у открытого щитка в подсобке после короткого замыкания.",
                        visibility="public",
                        visible_to_player_ids=["p1", "p2", "p3"],
                    ),
                    FactItem(
                        text="СЕКРЕТ_МАРКЕР_777: Илья тайком сунул в рюкзак последнюю банку кофе.",
                        visibility="private",
                        visible_to_player_ids=["p3"],
                    ),
                ],
                player_notes=[
                    PlayerPrivateNote(
                        player_id="p1",
                        note="Фонарь и мультитул теперь под рукой, аптечку пришлось потратить на мелкий порез.",
                    ),
                    PlayerPrivateNote(
                        player_id="p2",
                        note="Ты сохранила спокойствие и помогла вынести воду без лишнего шума.",
                    ),
                    PlayerPrivateNote(
                        player_id="p3",
                        note="Тебе удалось спрятать кофе, но удар тока оказался смертельным.",
                    ),
                ],
                chronicle_public_entry=(
                    "[Ход 1] Отряд пополнил запасы воды и снаряжения во дворе. Илья погиб у "
                    "неисправного электрощитка — группа потеряла первого участника."
                ),
                secret_log_entries=[
                    "[Ход 1] СЕКРЕТ_ЛОГ_777: Илья перед гибелью тайно присвоил банку молотого кофе."
                ],
                next_turn_hook_idea="Нужно обесточить щиток, пока не вспыхнула проводка.",
            )

        if turn == 2:
            return ArbiterOutput(
                reasoning_brief=(
                    "Отряд безопасно обесточил щиток и перенёс часть вещей в квартиру. "
                    "Попытка поднять навык на коротком ходу блокируется патчером."
                ),
                player_ops=[
                    PlayerOp(
                        player_id="p1",
                        stress_delta=-5,
                        skill_up="mechanics",  # blocked: 12h < 168h
                        drop_carried=["Ключи от машины"],
                        add_carried=["Свечи", "Изолента", "Нож", "Консервы", "Пауэрбанк", "Верёвка", "Спички"],
                    ),
                    PlayerOp(
                        player_id="p2",
                        stress_delta=-2,
                        hp_delta=-5,
                        add_injury_name="Порез ладони",
                        add_injury_severity="minor",
                        add_injury_hours=24,
                    ),
                ],
                location_ops=[
                    LocationOp(
                        location_id="loc_start",
                        food_delta=3,
                        water_delta=2,
                    )
                ],
                vehicle_ops=[],
                threat_ops=[ThreatOp(action="resolve", threat_id="thr_spark")],
                add_archives=[],
                add_canon_facts=["Щиток в подъезде безопасно обесточен"],
                environment=None,
                facts=[
                    FactItem(
                        text="Алексей безопасно обесточил щиток в подъезде.",
                        visibility="public",
                        visible_to_player_ids=["p1", "p2"],
                    ),
                    FactItem(
                        text="Марина получила неглубокий порез при разборе коробки со стеклом.",
                        visibility="public",
                        visible_to_player_ids=["p1", "p2"],
                    ),
                ],
                player_notes=[
                    PlayerPrivateNote(
                        player_id="p1",
                        note="Лишнее снаряжение осталось в тайнике квартиры.",
                    ),
                    PlayerPrivateNote(
                        player_id="p2",
                        note="Порез неглубокий, через сутки заживёт.",
                    ),
                ],
                chronicle_public_entry="Алексей обесточил щиток, Марина слегка поранила ладонь.",
                secret_log_entries=[],
                next_turn_hook_idea="Пора планировать вылазку на неделю.",
            )

        return ArbiterOutput(
            reasoning_brief=(
                "Неделя автономного выживания: Алексей освоил ремонт, Марина практиковалась "
                "в перевязках. Добыча компенсировала расход недели."
            ),
            player_ops=[
                PlayerOp(player_id="p1", skill_up="mechanics", stress_delta=-10),
                PlayerOp(player_id="p2", skill_up="medicine", hp_delta=5, stress_delta=-8),
            ],
            location_ops=[
                LocationOp(
                    location_id="loc_start",
                    is_base=True,
                    food_delta=24,
                    water_delta=24,
                    meds_delta=2,
                    notes="Укреплённая база, собрана система фильтрации воды",
                    water_source="rain_filter",
                )
            ],
            vehicle_ops=[],
            threat_ops=[],
            add_archives=["Базовое руководство по фильтрации воды"],
            add_canon_facts=["Стартовая квартира оборудована дождевым фильтром"],
            environment=None,
            facts=[
                FactItem(
                    text="За неделю Алексей и Марина наладили дождевой фильтр и перенесли запас консервов.",
                    visibility="public",
                    visible_to_player_ids=["p1", "p2"],
                )
            ],
            player_notes=[
                PlayerPrivateNote(
                    player_id="p1",
                    note="Постоянная практика с инструментом подняла твой навык механики.",
                ),
                PlayerPrivateNote(
                    player_id="p2",
                    note="Порез зажил, а неделя работы с аптечкой улучшила медицину.",
                ),
            ],
            chronicle_public_entry=(
                "За долгую неделю группа превратила квартиру в базу с дождевым фильтром "
                "и освоила базовый ремонт и перевязки."
            ),
            secret_log_entries=[],
            next_turn_hook_idea="Оставаться в городе или двинуться дальше?",
        )

    def _mock_narrator(self, payload: dict[str, Any]) -> NarratorOutput:
        turn = payload["turn_context"]["turn"]
        if turn == 1:
            return NarratorOutput(
                headline="Первая потеря у открытого щитка",
                public_summary=(
                    "К ночи пустой квартал окончательно стих. Алексей и Марина действовали "
                    "слаженно: она прикрывала вход, а он проверил машины и вернул на базу воду "
                    "вместе с инструментом. В подсобке тишину оборвала короткая вспышка — Илья "
                    "в одиночку полез к неисправному силовому щитку и погиб от удара током."
                ),
                next_turn_hook="В подъезде остаётся оголённый провод.",
            )
        if turn == 2:
            return NarratorOutput(
                headline="Щиток обесточен ценой пореза",
                public_summary=(
                    "Утром Алексей аккуратно обесточил аварийный щиток и перенёс лишние вещи "
                    "в квартиру. Марина разбирала коробки в прихожей и слегка порезала ладонь "
                    "о битое стекло, но быстро перевязала рану. За окном по-прежнему не было "
                    "ни единого человека."
                ),
                next_turn_hook="Припасы тают — пора планировать целую неделю.",
            )
        return NarratorOutput(
            headline="Неделя тишины и новая база",
            public_summary=(
                "Семь долгих дней превратили случайное убежище в настоящий опорный пункт. "
                "Алексей по справочнику освоил мелкий ремонт, а Марина увереннее работает "
                "с перевязками и антисептиками. На балконе заработал дождевой фильтр, "
                "в шкафах выстроились консервы."
            ),
            next_turn_hook="Пора решить, оставаться в городе или уйти за город.",
        )

    def _mock_epilogue(self, payload: dict[str, Any]) -> EpilogueOutput:
        players = payload["world_state"]["players"]
        secret_log = payload["world_state"].get("secret_log", [])
        fates: list[PlayerEpilogue] = []
        for p in players:
            fates.append(
                PlayerEpilogue(
                    player_id=p["id"],
                    name=p["name"],
                    fate=(
                        f"{p['name']} погиб в самом начале пути."
                        if p["status"] == "dead"
                        else f"{p['name']} пережил зиму на укреплённой базе."
                        if p.get("gender") == "M"
                        else f"{p['name']} пережила зиму на укреплённой базе."
                    ),
                )
            )
        return EpilogueOutput(
            title="Огоньки в пустом квартале",
            group_fate=(
                "Они не нашли других людей — и никогда не должны были. Алексей и Марина "
                "научились жить в тишине, поддерживая друг друга на базе с дождевым фильтром. "
                "Потеря Ильи в первый день оставила шрам, но именно она заставила их беречь "
                "каждый шаг."
            ),
            player_fates=fates,
            secrets_revealed=list(secret_log),
        )


def build_initial_state() -> GameState:
    return GameState(
        room_code="TEST01",
        turn=0,
        target_years=0,
        target_months=0,
        target_days=10,
        target_hours=240,
        phase="PLANNING",
        pvp_enabled=True,
        prologue_text=(
            "К восьми вечера улицы опустели без единого крика. Вы пережили первый шок "
            "и собрались в стартовой квартире."
        ),
        start_datetime="2026-12-15T20:00",
        current_datetime="2026-12-15T20:00",
        elapsed_hours=4,
        current_step_hours=4,
        display_date="15 декабря 2026, 20:00",
        time_of_day="evening",
        season="winter",
        region="Томская область",
        weather="Морозно, слабый снег",
        temperature_c=-15,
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
                resources=ResourcePool(food_rations=6, water_rations=6, meds=2),
                stash=["Канистра пустая", "Запасные батарейки"],
            )
        ],
        vehicles=[],
        players=[
            Player(
                id="p1",
                token="tok_secret_alex_1",
                name="Алексей",
                age=29,
                gender="M",
                location_id="loc_start",
                skills=PlayerSkills(driving=2, mechanics=1, electronics=1),
                carried=["Аптечка автомобильная", "Ключи от машины"],
            ),
            Player(
                id="p2",
                token="tok_secret_marina_2",
                name="Марина",
                age=27,
                gender="F",
                location_id="loc_start",
                skills=PlayerSkills(medicine=1, crafting=1, survival=1),
                carried=["Телефон", "Бутылка воды"],
            ),
            Player(
                id="p3",
                token="tok_secret_ilya_3",
                name="Илья",
                age=30,
                gender="M",
                location_id="loc_start",
                skills=PlayerSkills(electronics=1, survival=1),
                carried=["Отвёртка"],
            ),
        ],
    )


def _assert_no_secrets_in_narrator(narrator_payload: dict[str, Any]) -> None:
    serialized = json.dumps(narrator_payload, ensure_ascii=False)
    forbidden_markers = (
        "tok_secret_",
        "secret_log",
        "secret_intent",
        "secret_rolls",
        "defense_rolls",
        "chronicle_public_entry",
        "СЕКРЕТ_МАРКЕР_777",
        "СЕКРЕТ_ЛОГ_777",
    )
    for marker in forbidden_markers:
        if marker in serialized:
            raise AssertionError(f"Secret leak detected in narrator payload: {marker}")


async def run_playtest(use_mock: bool) -> None:
    if use_mock:
        client: Any = MockLLMClient()
        print("=== Режим: --mock (детерминированный прогон без OpenRouter) ===")
    else:
        settings = get_settings()
        if not settings.openrouter_api_key:
            raise SystemExit("OPENROUTER_API_KEY не задан в .env — используй --mock или заполни .env")
        client = OpenRouterClient(settings=settings)
        print(f"=== Режим: LIVE OpenRouter ({settings.openrouter_model}) ===")

    rng = random.Random(42)
    state = build_initial_state()

    # Turn 1: Squad (p1 + p2, p2 with empty action_text!) + Solo (p3) with secret_intent
    state.squads = [Squad(id="sq1", creator_player_id="p1", goal_text="Проверить двор и принести воду")]
    state.submissions = [
        PlayerSubmission(
            player_id="p1", squad_id="sq1",
            action_text="Осматриваю машины во дворе и собираю воду", is_ready=True,
        ),
        PlayerSubmission(player_id="p2", squad_id="sq1", action_text="", is_ready=True),
        PlayerSubmission(
            player_id="p3",
            action_text="Проверяю силовой щиток в подсобке без перчаток",
            secret_intent="Тайком прячу последнюю банку кофе из кладовой",
            is_ready=True,
        ),
    ]
    res1 = await run_turn(state, step_hours=4, llm_client=client, rng=rng)
    _assert_no_secrets_in_narrator(res1.narrator_payload)
    state = res1.state
    _print_turn_summary(res1)

    # Turn 2: Short turn (12h) with blocked skill_up, drop_carried & overflow
    state.squads = [Squad(id="sq2", creator_player_id="p1", goal_text="Обесточить искрящий щиток")]
    state.submissions = [
        PlayerSubmission(
            player_id="p1", squad_id="sq2",
            action_text="Аккуратно обесточиваю щиток и забираю инструменты", is_ready=True,
        ),
        PlayerSubmission(
            player_id="p2", squad_id="sq2",
            action_text="Убираю битое стекло в прихожей", is_ready=True,
        ),
    ]
    res2 = await run_turn(state, step_hours=12, llm_client=client, rng=rng)
    _assert_no_secrets_in_narrator(res2.narrator_payload)
    state = res2.state
    _print_turn_summary(res2)

    # Turn 3: Long turn (168h = 1 week) with valid skill_up
    state.squads = []
    state.submissions = [
        PlayerSubmission(
            player_id="p1",
            action_text="Неделю чиню двери, собираю фильтр и учу механику по справочнику",
            is_ready=True,
        ),
        PlayerSubmission(
            player_id="p2",
            action_text="Неделю разбираю аптечки и практикую перевязки",
            is_ready=True,
        ),
    ]
    res3 = await run_turn(state, step_hours=168, llm_client=client, rng=rng)
    _assert_no_secrets_in_narrator(res3.narrator_payload)
    state = res3.state
    _print_turn_summary(res3)

    # Epilogue
    state, ep_res = await run_epilogue(state, client)
    ep = ep_res.parsed
    print(f"\n=== ЭПИЛОГ ({ep_res.model_used}) ===")
    print(f"Заголовок: {ep.title}")
    print(f"Судьба группы: {ep.group_fate}")
    for pf in ep.player_fates:
        print(f"  - [{pf.player_id}] {pf.name}: {pf.fate}")
    print(f"Тайный лог (без дублей префиксов): {state.secret_log}")
    print("\nPlaytest завершён успешно.")


def _print_turn_summary(res: Any) -> None:
    st = res.state
    print(
        f"\n--- ХОД {st.turn} | {st.display_date} | шаг {st.current_step_hours}ч | "
        f"{st.weather} ({st.temperature_c}°C) ---"
    )
    print(
        f"Публичные броски: "
        f"{[(r.roll_id, r.natural_roll, r.effective_roll, r.roll_band) for r in res.rolls.public_rolls]}"
    )
    print(f"Секретные броски: {list(res.rolls.secret_rolls.keys())}")
    print(f"Осложнения: {res.complication_hints}")
    print(f"Хроника[-1]: {st.chronicle_recent[-1] if st.chronicle_recent else ''}")
    if res.patch_report.warnings:
        print(f"Предупреждения патчера: {res.patch_report.warnings}")
    nar = res.narrator_result.parsed
    print(f"Рассказчик: «{nar.headline}»")
    for p in st.players:
        delta = st.last_player_deltas.get(p.id)
        overflow = delta.items_overflowed if delta else []
        print(
            f"  [{p.id}] {p.name}: status={p.status}, hp={p.hp}, stress={p.stress}, "
            f"carried={len(p.carried)}/8, overflow={overflow}, "
            f"mech={p.skills.mechanics}, med={p.skills.medicine}"
        )


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="CLI playtest for Empty World v2")
    parser.add_argument("--mock", action="store_true", help="Run deterministic offline playtest")
    args = parser.parse_args()
    asyncio.run(run_playtest(use_mock=args.mock))


if __name__ == "__main__":
    main()
