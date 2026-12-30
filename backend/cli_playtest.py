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
    Vehicle,
    VehicleOp,
)
from backend.patcher import spawn_dogs_for_dead_players
from backend.pipeline import run_epilogue, run_turn

TModel = TypeVar("TModel", bound=BaseModel)


class MockLLMClient:
    """Deterministic mock LLM client for offline Stage 1 playtest verification."""

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_payload: dict[str, Any],
        output_model: type[TModel],
        schema_name: str,
        model_override: str | None = None,
    ) -> LLMCallResult[TModel]:
        model_name = model_override or "mock/stage1-playtest"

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
                )
            ],
        )

    def _mock_arbiter(self, payload: dict[str, Any]) -> ArbiterOutput:
        turn = payload["turn_context"]["turn"]
        if turn == 1:
            return ArbiterOutput(
                reasoning_brief=(
                    "Отряд успешно привёз воду и инструменты со двора. Илья в соло-вылазке "
                    "получил фатальное поражение током, одновременно тайно пряча банку кофе."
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
                        vehicle_id="veh_1",
                        fuel_pct=46,
                        condition="ok",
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
                add_canon_facts=["На первом этаже подъезда искрит силовой щиток"],
                environment=EnvironmentPatch(
                    weather="Пасмурно, безветренно",
                    temperature_c=16,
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
                    "Отряд пополнил запасы воды и снаряжения во дворе. Илья погиб у неисправного "
                    "электрощитка — группа потеряла первого участника."
                ),
                secret_log_entries=[
                    "СЕКРЕТ_ЛОГ_777: Илья перед гибелью тайно присвоил банку молотого кофе."
                ],
                next_turn_hook_idea="У входа в подъезд поскуливает брошенный дворовый пёс.",
            )

        if turn == 2:
            # Intentionally tries to kill/injure/level-up the dog so patcher guards are visible!
            return ArbiterOutput(
                reasoning_brief=(
                    "Пёс Рекс поддержал Алексея и отвлёк бродячих птиц, пока отряд "
                    "готовил укрепление квартиры. Попытка Арбитра ранить собаку должна быть "
                    "заблокирована патчером."
                ),
                player_ops=[
                    PlayerOp(
                        player_id="p1",
                        stress_delta=-5,
                        skill_up="mechanics",  # Must be BLOCKED because step_hours=12 < 168
                        add_carried=["Свечи", "Изолента", "Нож", "Консервы", "Пауэрбанк"],
                    ),
                    PlayerOp(
                        player_id="p2",
                        stress_delta=-2,
                        hp_delta=-5,
                        add_injury_name="Порез ладони",
                        add_injury_severity="minor",
                        add_injury_hours=24,
                    ),
                    PlayerOp(
                        player_id="p3",  # Now a dog!
                        hp_delta=-999,
                        set_status="dead",
                        add_injury_name="Удар обломком",
                        add_injury_severity="critical",
                        add_injury_hours=120,
                        skill_up="survival",
                        add_carried=["Гаечный ключ"],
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
                threat_ops=[
                    ThreatOp(
                        action="resolve",
                        threat_id="thr_spark",
                    )
                ],
                add_archives=[],
                add_canon_facts=["К группе прибился рыжий пёс по кличке Рекс"],
                environment=None,
                facts=[
                    FactItem(
                        text="Рекс вовремя предупредил Алексея лаем и помог безопасно обесточить щиток.",
                        visibility="public",
                        visible_to_player_ids=["p1", "p2", "p3"],
                    ),
                    FactItem(
                        text="Марина получила неглубокий порез при разборе коробки со стеклом.",
                        visibility="public",
                        visible_to_player_ids=["p1", "p2", "p3"],
                    ),
                ],
                player_notes=[
                    PlayerPrivateNote(
                        player_id="p1",
                        note="Лишнее снаряжение ушло в общий тайник квартиры.",
                    ),
                    PlayerPrivateNote(
                        player_id="p2",
                        note="Порез неглубокий, через сутки заживёт.",
                    ),
                    PlayerPrivateNote(
                        player_id="p3",
                        note="Ты остался цел и невредим — люди почувствовали, что на тебя можно положиться.",
                    ),
                ],
                chronicle_public_entry=(
                    "Прибившийся пёс Рекс помог Алексею безопасно обесточить щиток в подъезде. "
                    "Марина поранила ладонь при уборке."
                ),
                secret_log_entries=[],
                next_turn_hook_idea="Запасы скоропорта истекают — пора планировать вылазку на неделю.",
            )

        # Turn 3: long turn (168h) with valid skill_up
        return ArbiterOutput(
            reasoning_brief=(
                "Неделя автономного выживания: Алексей освоил ремонт по справочнику, "
                "Марина практиковалась в перевязках и антисептике, а Рекс обнюхал подвал "
                "и предупредил о влаге. Добыча со склада компенсировала расход недели."
            ),
            player_ops=[
                PlayerOp(
                    player_id="p1",
                    skill_up="mechanics",
                    stress_delta=-10,
                ),
                PlayerOp(
                    player_id="p2",
                    skill_up="medicine",
                    hp_delta=5,
                    stress_delta=-8,
                ),
                PlayerOp(
                    player_id="p3",
                    stress_delta=0,
                ),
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
            vehicle_ops=[
                VehicleOp(
                    vehicle_id="veh_1",
                    fuel_pct=35,
                )
            ],
            threat_ops=[],
            add_archives=["Базовое руководство по фильтрации воды"],
            add_canon_facts=["Стартовая квартира оборудована дождевым фильтром"],
            environment=None,
            facts=[
                FactItem(
                    text="За неделю Алексей и Марина наладили дождевой фильтр и перенесли запас консервов.",
                    visibility="public",
                    visible_to_player_ids=["p1", "p2", "p3"],
                ),
                FactItem(
                    text="Рекс уверенно держит периметр двора и заранее реагирует на скрипы и протечки.",
                    visibility="public",
                    visible_to_player_ids=["p1", "p2", "p3"],
                ),
            ],
            player_notes=[
                PlayerPrivateNote(
                    player_id="p1",
                    note="Постоянная практика с инструментом заметно подняла твои навыки механики.",
                ),
                PlayerPrivateNote(
                    player_id="p2",
                    note="Порез зажил, а неделя работы с аптечкой улучшила твоё знание медицины.",
                ),
                PlayerPrivateNote(
                    player_id="p3",
                    note="Твоё чутьё безошибочно уловило сырость и гул труб в подвале.",
                ),
            ],
            chronicle_public_entry=(
                "За долгую неделю группа превратила квартиру в базу с дождевым фильтром, "
                "пополнила запас консервов и научилась чинить базовое оборудование."
            ),
            secret_log_entries=[],
            next_turn_hook_idea="Пришло время решить, оставаться в городе или уйти за город.",
        )

    def _mock_narrator(self, payload: dict[str, Any]) -> NarratorOutput:
        turn = payload["turn_context"]["turn"]
        if turn == 1:
            return NarratorOutput(
                headline="Первая потеря у открытого щитка",
                public_summary=(
                    "К вечеру пустой квартал окончательно стих, если не считать ветра "
                    "в проводах и редких щелчков остывающих двигателей. Алексей и Марина "
                    "действовали слаженно: она прикрывала вход, а он проверил машины и "
                    "вернул на базу воду вместе с нужным инструментом. В квартире снова "
                    "появилась надежда пережить ближайшую ночь, но тишину оборвала короткая "
                    "вспышка в подсобке. Илья рискнул в одиночку полезть к неисправному "
                    "силовому щитку и погиб мгновенно от короткого замыкания. Никаких чужих "
                    "следов, голосов или помощи рядом не было и быть не могло — только холодный "
                    "бетон, запах гари и двое потрясённых друзей, оставшихся вдвоём перед "
                    "наступающей темнотой первого дня."
                ),
                next_turn_hook="У подъездной двери тихо скулит потерявшаяся дворовая собака.",
            )
        if turn == 2:
            return NarratorOutput(
                headline="Рыжий сторож и тихий щиток",
                public_summary=(
                    "На следующий день возле подъезда прочно обосновался рыжий пёс — он "
                    "не отходил от входа и первым учуял запах нагретой изоляции. Когда "
                    "Алексей подошёл к опасному щитку, собака тревожно залаяла и отвлекла "
                    "его ровно на секунду, дав заметить оголённый провод. Щиток удалось "
                    "безопасно обесточить, а напряжение внутри маленькой группы заметно "
                    "спало. Марина наводила порядок в прихожей и слегка порезала ладонь о "
                    "битое стекло, но быстро перевязала рану. За окном по-прежнему не было "
                    "ни единой живой души, кроме стаи ворон на крыше напротив и нового "
                    "четвероногого спутника, свернувшегося клубочком на коврике у двери "
                    "квартиры."
                ),
                next_turn_hook="Припасы скоропортящейся еды кончаются — пора планировать целую неделю.",
            )
        return NarratorOutput(
            headline="Неделя тишины и новая база",
            public_summary=(
                "Семь долгих дней превратили случайное убежище в настоящий опорный пункт. "
                "В абсолютном безмолвии опустевшего города Алексей по справочнику освоил "
                "мелкий ремонт, а Марина тщательно разобрала аптечки и научилась увереннее "
                "работать с перевязками и антисептиками. На балконе заработал самодельный "
                "дождевой фильтр, в шкафах выстроились ряды консервов, добытых в ближних "
                "кладовых, а порез на ладони Марины давно затянулся. Рыжий пёс Рекс выучил "
                "каждый скрип на лестничной площадке и безошибочно предупреждал о протечках "
                "и порывах ветра. Где-то далеко мир продолжал остывать и ржаветь сам по себе, "
                "но внутри квартиры впервые за всю неделю стало по-настоящему спокойно и "
                "уютно."
            ),
            next_turn_hook="За окнами тянется пустая трасса — пора решить, оставаться или ехать дальше.",
        )

    def _mock_epilogue(self, payload: dict[str, Any]) -> EpilogueOutput:
        players = payload["world_state"]["players"]
        secret_log = payload["world_state"].get("secret_log", [])
        fates: list[PlayerEpilogue] = []
        for p in players:
            is_dog = p["entity_type"] == "dog"
            fates.append(
                PlayerEpilogue(
                    player_id=p["id"],
                    name=p["dog_name"] if is_dog else p["name"],
                    fate=(
                        f"Пёс {p['dog_name']} (бывший {p['former_human_name']}) стал неотъемлемой "
                        "частью команды, предупредил лаем у искрящего щитка и пережил все "
                        "испытания рядом с людьми."
                        if is_dog
                        else f"{p['name']} прошёл до финала, наладил фильтр и освоил ремонт."
                        if p.get("gender") == "M"
                        else f"{p['name']} прошла до финала, сохранила спокойствие и помогла всем выстоять."
                    ),
                )
            )
        return EpilogueOutput(
            title="Огоньки в пустом квартале",
            group_fate=(
                "Они не нашли других людей — и никогда не должны были. Вместо напрасной "
                "погони за чужими следами Алексей и Марина научились жить в тишине, "
                "поддерживая друг друга и полагаясь на простое тепло, собранный инструмент "
                "и верного рыжего пса. Позже в разобранных вещах Ильи нашлась та самая "
                "спрятанная банка кофе — она заставила их впервые за долгое время грустно "
                "улыбнуться. Огромный город остался принадлежать ветру, птицам и ржавеющим "
                "машинам, реакторы по всей стране спокойно заглушены автоматикой, а на одном "
                "маленьком балконе по-прежнему ровно капала чистая вода из фильтра."
            ),
            player_fates=fates,
            secrets_revealed=list(secret_log),
        )


def build_initial_state() -> GameState:
    return GameState(
        room_code="TEST01",
        turn=0,
        max_turns=15,
        phase="PLANNING",
        difficulty="realistic",
        pvp_enabled=True,
        prologue_text=(
            "К пяти вечера улицы опустели без единого крика. Вы пережили первый шок "
            "и собрались в стартовой квартире."
        ),
        start_hour=17,
        elapsed_hours=4,
        current_step_hours=4,
        display_date="День 1, 17:00",
        time_of_day="evening",
        season="summer",
        region="Томская область",
        weather="Пасмурно, без осадков",
        temperature_c=18,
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
        players=[
            Player(
                id="p1",
                token="tok_secret_alex_1",
                name="Алексей",
                age=29,
                gender="M",
                location_id="loc_start",
                skills=PlayerSkills(driving=2, mechanics=1, electronics=1),
                traits=["Спокойный", "Практичный"],
                personal_goal="Оборудовать надёжную базу",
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
                traits=["Внимательная", "Сдержанная"],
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
                traits=["Импульсивный"],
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

    # Turn 1: Squad (p1 + p2) + Solo (p3) with secret_intent
    state.squads = [Squad(id="sq1", creator_player_id="p1", goal_text="Проверить двор и принести воду")]
    state.submissions = [
        PlayerSubmission(
            player_id="p1", squad_id="sq1", role_tag="За рулём",
            action_text="Осматриваю машины во дворе и собираю воду", is_ready=True,
        ),
        PlayerSubmission(
            player_id="p2", squad_id="sq1", role_tag="На стрёме",
            action_text="Помогаю носить канистры и слежу за подъездом", is_ready=True,
        ),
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

    # Convert deceased human -> dog for Turn 2
    converted = spawn_dogs_for_dead_players(state)
    if converted:
        for pid in converted:
            dog = next(p for p in state.players if p.id == pid)
            dog.dog_name = "Рекс"
            dog.dog_description = "Дружелюбный рыжий дворовый пёс."
        print(f"\n[Между ходами] Переведены в режим собаки: {converted}")

    # Turn 2: Dog buff (+10) + squad + blocked skill_up + dog immortality test
    state.squads = [Squad(id="sq2", creator_player_id="p1", goal_text="Обесточить искрящий щиток")]
    state.submissions = [
        PlayerSubmission(
            player_id="p1", squad_id="sq2", role_tag="Помогаю",
            action_text="Аккуратно обесточиваю щиток и забираю инструменты", is_ready=True,
        ),
        PlayerSubmission(
            player_id="p2", squad_id="sq2", role_tag="На стрёме",
            action_text="Убираю битое стекло в прихожей", is_ready=True,
        ),
        PlayerSubmission(
            player_id="p3",  # dog
            action_text="Лаю при запахе искры и предупреждаю Алексея",
            dog_sense_mode="buff",
            dog_sense_target_id="p1",
            is_ready=True,
        ),
    ]
    res2 = await run_turn(state, step_hours=12, llm_client=client, rng=rng)
    _assert_no_secrets_in_narrator(res2.narrator_payload)
    state = res2.state
    _print_turn_summary(res2)

    # Turn 3: Long turn (168h = 1 week) with valid skill_up + dog hint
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
        PlayerSubmission(
            player_id="p3",  # dog
            action_text="Охраняю двор и обнюхиваю подвал",
            dog_sense_mode="hint",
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
    print(f"Раскрытые тайны (кнопка «Показать все тайны»): {ep.secrets_revealed}")
    print(f"Тайный лог: {state.secret_log}")
    print("\nPlaytest завершён успешно.")


def _print_turn_summary(res: Any) -> None:
    st = res.state
    print(f"\n--- ХОД {st.turn} | {st.display_date} | шаг {st.current_step_hours}ч | {st.weather} ({st.temperature_c}°C) ---")
    print(f"Публичные броски: {[(r.roll_id, r.natural_roll, r.effective_roll, r.roll_band) for r in res.rolls.public_rolls]}")
    print(f"Секретные броски (скрыты от /host и Рассказчика): {list(res.rolls.secret_rolls.keys())}")
    print(f"Скрытые defense_rolls: {list(res.rolls.defense_rolls.keys())}")
    print(f"Ощутимые события мира: {res.decay_result.immediate_world_events}")
    print(f"Фоновые диффы (скрыты от Рассказчика): {res.decay_result.background_transitions}")
    if res.random_event:
        print(f"Случайное событие: [{res.random_event.id}/{res.random_event.tone}] {res.random_event.directive}")
    if res.dog_hints:
        print(f"Подсказки Чутья: {res.dog_hints}")
    if res.patch_report.warnings:
        print(f"Предупреждения патчера: {res.patch_report.warnings}")
    nar = res.narrator_result.parsed
    print(f"Рассказчик: «{nar.headline}» ({len(nar.public_summary.split())} слов)")
    print(f"  {nar.public_summary}")
    print(f"  Зацепка: {nar.next_turn_hook}")
    for p in st.players:
        label = f"{p.dog_name} (пёс)" if p.entity_type == "dog" else p.name
        print(
            f"  [{p.id}] {label}: status={p.status}, hp={p.hp}, stress={p.stress}, "
            f"carried={len(p.carried)}/6, mech={p.skills.mechanics}, med={p.skills.medicine}"
        )


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="CLI playtest for Empty World Stage 1")
    parser.add_argument("--mock", action="store_true", help="Run deterministic offline playtest")
    args = parser.parse_args()
    asyncio.run(run_playtest(use_mock=args.mock))


if __name__ == "__main__":
    main()
