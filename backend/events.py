from __future__ import annotations

import random

from backend.models import EventTone, GameState, RandomEventDirective, TurnRolls

EVENT_CHANCE = 0.35

BALANCED_TONE_WEIGHTS: dict[EventTone, float] = {
    "positive": 0.25,
    "atmospheric": 0.40,
    "negative": 0.35,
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

COMPLICATION_CATALOG: tuple[tuple[str, str], ...] = (
    ("comp_wear", "поломка или износ вещи"),
    ("comp_time", "потеря времени"),
    ("comp_locked", "запертая преграда"),
    ("comp_nav", "ошибка ориентирования"),
    ("comp_noise", "шум или животные"),
    ("comp_fatigue", "усталость или стресс"),
    ("comp_clothes", "порча одежды"),
    ("comp_tool", "нехватка инструмента"),
    ("comp_weather", "погодная или дорожная помеха"),
    ("comp_spill", "пролитый или испорченный запас"),
    ("comp_minor", "бытовая мелочь"),
    ("comp_injury", "неловкая травма"),
)

_COMPLICATION_BANDS = frozenset(
    {"critical_fail", "fail", "fail_with_silver_lining", "success_with_cost"}
)


def _pick_tone(rng: random.Random) -> EventTone:
    tones: list[EventTone] = ["positive", "atmospheric", "negative"]
    probs = [BALANCED_TONE_WEIGHTS[t] for t in tones]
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

    tone = _pick_tone(generator)
    candidates = [
        e for e in EVENT_CATALOG if e.tone == tone and e.id != state.last_event_id
    ]
    if not candidates:
        candidates = [e for e in EVENT_CATALOG if e.id != state.last_event_id]
    return generator.choice(candidates)


def pick_complication_hints(
    state: GameState,
    rolls: TurnRolls,
    *,
    rng: random.Random | None = None,
) -> tuple[list[str], list[str]]:
    """If any roll failed or succeeded with cost, pick 2 distinct complication types not used last turn."""
    all_rolls = list(rolls.public_rolls) + list(rolls.secret_rolls.values())
    if not any(r.roll_band in _COMPLICATION_BANDS for r in all_rolls):
        return [], []

    generator = rng or random.Random()
    excluded = set(state.last_complication_ids)
    candidates = [c for c in COMPLICATION_CATALOG if c[0] not in excluded]
    if len(candidates) < 2:
        candidates = list(COMPLICATION_CATALOG)
    chosen = generator.sample(candidates, k=2)
    return [c[0] for c in chosen], [c[1] for c in chosen]
