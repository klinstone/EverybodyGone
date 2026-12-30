from __future__ import annotations

import random

from backend.models import Difficulty, EventTone, GameState, Player, RandomEventDirective

EVENT_CHANCE = 0.35

TONE_WEIGHTS: dict[Difficulty, dict[EventTone, float]] = {
    "easy": {"positive": 0.45, "atmospheric": 0.35, "negative": 0.20},
    "realistic": {"positive": 0.25, "atmospheric": 0.40, "negative": 0.35},
    "hardcore": {"positive": 0.15, "atmospheric": 0.30, "negative": 0.55},
}

EVENT_CATALOG: tuple[RandomEventDirective, ...] = (
    # Positive (3)
    RandomEventDirective(
        id="pos_1",
        tone="positive",
        directive=(
            "Полезная находка: рядом открывается брошенная аптечка, рабочий фонарь "
            "или нетронутый запас воды/консервов в машине или подсобке."
        ),
    ),
    RandomEventDirective(
        id="pos_2",
        tone="positive",
        directive=(
            "Техническое везение: у одного из объектов срабатывает сохранённый заряд, "
            "заводится застоявшаяся техника или удаётся найти ключи/инструмент."
        ),
    ),
    RandomEventDirective(
        id="pos_3",
        tone="positive",
        directive=(
            "Короткая передышка: погода временно проясняется, открывается безопасный "
            "проход или удобное сухое укрытие поблизости."
        ),
    ),
    # Negative (3)
    RandomEventDirective(
        id="neg_1",
        tone="negative",
        directive=(
            "Мелкая авария: из-за короткого замыкания, утечки или оставленного прибора "
            "появляется локальная опасность (дым, искра, скользкая лужа, стекло)."
        ),
    ),
    RandomEventDirective(
        id="neg_2",
        tone="negative",
        directive=(
            "Досада с ресурсами или техникой: ломается мелочь, спускает колесо, "
            "проливается запас или клинит замок — требуется время и усилия."
        ),
    ),
    RandomEventDirective(
        id="neg_3",
        tone="negative",
        directive=(
            "Помеха от животных или среды: стая бродячих собак, вороньё, резкий "
            "порыв ветра или сорвавшаяся вывеска мешают планам и повышают стресс."
        ),
    ),
    # Atmospheric (3)
    RandomEventDirective(
        id="atm_1",
        tone="atmospheric",
        directive=(
            "Призрачный след автоматики: внезапно срабатывает автоответчик, сирена "
            "автомобиля или зацикленное объявление (строго без живых людей)."
        ),
    ),
    RandomEventDirective(
        id="atm_2",
        tone="atmospheric",
        directive=(
            "Город без хозяев: по улице неторопливо проходит домашнее животное или "
            "косяк птиц занимает пустой фасад — напоминание об абсолютном одиночестве."
        ),
    ),
    RandomEventDirective(
        id="atm_3",
        tone="atmospheric",
        directive=(
            "Бытовая тишина: в глаза бросается застывшая сцена обычного дня — "
            "недопитый чай, включённый таймер, открытая дверца, мигающий светофор."
        ),
    ),
)


def _pick_tone(difficulty: Difficulty, rng: random.Random) -> EventTone:
    weights = TONE_WEIGHTS[difficulty]
    tones: list[EventTone] = ["positive", "atmospheric", "negative"]
    probs = [weights[t] for t in tones]
    return rng.choices(tones, weights=probs, k=1)[0]


def maybe_pick_random_event(
    state: GameState,
    *,
    rng: random.Random | None = None,
    force: bool = False,
) -> RandomEventDirective | None:
    """With 35% chance pick one of 9 directives, never repeating state.last_event_id."""
    generator = rng or random.Random()
    if not force and generator.random() >= EVENT_CHANCE:
        return None

    tone = _pick_tone(state.difficulty, generator)
    candidates = [
        e for e in EVENT_CATALOG if e.tone == tone and e.id != state.last_event_id
    ]
    if not candidates:
        candidates = [e for e in EVENT_CATALOG if e.id != state.last_event_id]
    return generator.choice(candidates)


def generate_dog_hint(
    state: GameState,
    dog_player: Player,
    *,
    rng: random.Random | None = None,
) -> str:
    """Generate a grounded animal-perspective hint about nearest risk or decay (no humans!)."""
    generator = rng or random.Random()
    infra = state.infrastructure
    dog_loc = dog_player.location_id

    # 1. Prioritize active threats (same location first, high urgency first)
    urgency_rank = {"high": 3, "medium": 2, "low": 1}
    sorted_threats = sorted(
        state.active_threats,
        key=lambda t: (
            1 if t.location_id == dog_loc else 0,
            urgency_rank[t.urgency],
        ),
        reverse=True,
    )
    if sorted_threats:
        threat = sorted_threats[0]
        where = "совсем рядом" if threat.location_id == dog_loc else "неподалёку"
        return (
            f"Чутьё настораживает {where}: тянет тревогой — возможное опасение: "
            f"«{threat.description}». Других людей нет, источник — техника, среда или животные."
        )

    # 2. Check acute infrastructure risks and hazards
    candidates: list[str] = []
    if infra.tap_water == "pipes_burst":
        candidates.append(
            "Чутьё улавливает сырость и металлический звон из стен — трубы не выдержали холода."
        )
    elif infra.tap_water == "low_pressure":
        candidates.append(
            "В стенах глухо булькает и стихает гул — напор воды скоро совсем сойдёт на нет."
        )
    if "local_fires" in infra.city_hazards:
        candidates.append(
            "Ветер приносит едкую гарь горелой проводки и пластика со стороны пустых домов."
        )
    if infra.grid_power == "unstable":
        candidates.append(
            "Трансформатор и провода поблизости гудят неровно, попахивает нагретой изоляцией."
        )
    if infra.heating == "cooling":
        candidates.append(
            "От батарей уходит последнее тепло — к ночи в помещениях заметно выстудит."
        )
    if infra.food_status == "perishables_spoiling":
        candidates.append(
            "Из закрытых шкафов и багажников уже тянет кислым духом портящейся еды."
        )
    if "feral_dogs" in infra.city_hazards:
        candidates.append(
            "На соседних улицах чужие звериные запахи и далёкий лай — сбиваются в стаи."
        )

    if candidates:
        return generator.choice(candidates)

    # 3. Ambient fallback
    if state.temperature_c <= -10:
        return "Воздух колючий и сухой: мороз быстро вымораживает неотапливаемые углы и технику."
    return (
        "Вокруг тихо и пусто: острый слух ловит только ветер, скрип жести и "
        "редкие щелчки остывающей техники."
    )


def generate_dog_hints(
    state: GameState,
    *,
    rng: random.Random | None = None,
) -> dict[str, str]:
    """Generate private hints for every active dog whose submission chose mode='hint'."""
    hints: dict[str, str] = {}
    players_by_id = {p.id: p for p in state.players}
    for sub in state.submissions:
        player = players_by_id.get(sub.player_id)
        if not player or player.entity_type != "dog" or player.status != "active":
            continue
        if sub.dog_sense_mode == "hint":
            hints[player.id] = generate_dog_hint(state, player, rng=rng)
    return hints
