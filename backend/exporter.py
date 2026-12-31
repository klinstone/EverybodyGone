from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.db import Database
from backend.models import EpilogueOutput, GameState

SKILL_RU: dict[str, str] = {
    "driving": "вождение",
    "medicine": "медицина",
    "mechanics": "механика",
    "electronics": "электроника",
    "crafting": "ремесло",
    "survival": "выживание",
}

BAND_RU: dict[str, str] = {
    "critical_fail": "КРИТ. ПРОВАЛ",
    "fail": "провал",
    "fail_with_silver_lining": "провал с плюсом",
    "success_with_cost": "успех с ценой",
    "success": "успех",
    "critical_success": "КРИТ. УСПЕХ",
}

EPILOGUE_REASON_RU: dict[str, str] = {
    "goal_reached": "достигнута цель выживания",
    "all_dead": "все участники погибли",
    "manual": "завершено ведущим вручную",
}

EVENT_TONE_RU: dict[str, str] = {
    "positive": "благоприятное",
    "negative": "неблагоприятное",
    "atmospheric": "атмосферное",
}


def _load_json(raw: Any) -> Any:
    if raw is None:
        return None
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _fmt_skills(skills: dict[str, int]) -> str:
    return ", ".join(f"{SKILL_RU.get(k, k)}={v}" for k, v in skills.items())


def _fmt_roll(r: dict[str, Any]) -> str:
    mods = r.get("modifiers") or {}
    mod_parts = [f"{k}:{v:+d}" for k, v in mods.items() if v]
    mod_str = f" [{', '.join(mod_parts)}]" if mod_parts else ""
    band = BAND_RU.get(r.get("roll_band", ""), r.get("roll_band", ""))
    return (
        f"nat={r.get('natural_roll')} -> eff={r.get('effective_roll')} "
        f"({r.get('modifier_total', 0):+d}){mod_str} => {band}"
    )


def _fmt_attempts(
    attempts: list[dict[str, Any]] | None,
    lines: list[str],
    prefix: str,
) -> tuple[int, int, int, int]:
    if not attempts:
        return 0, 0, 0, 0
    total_ms = 0
    total_in = 0
    total_out = 0
    total_reasoning = 0
    for a in attempts:
        ms = int(a.get("latency_ms") or 0)
        pin = int(a.get("prompt_tokens") or 0)
        pout = int(a.get("completion_tokens") or 0)
        preason = int(a.get("reasoning_tokens") or 0)
        total_ms += ms
        total_in += pin
        total_out += pout
        total_reasoning += preason
        err = f" | ERROR: {a.get('error')}" if a.get("error") else ""
        lines.append(
            f"  {prefix} [{a.get('stage')}] model={a.get('model')} mode={a.get('response_mode')} "
            f"http={a.get('status_code')} finish={a.get('finish_reason')} "
            f"time={ms}ms tokens={pin}/{pout} (reasoning={preason}){err}"
        )
    return total_ms, total_in, total_out, total_reasoning


def _diff_states(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    out: list[str] = []

    for key, label in [
        ("display_date", "Дата"),
        ("time_of_day", "Время суток"),
        ("season", "Сезон"),
        ("region", "Регион"),
        ("weather", "Погода"),
        ("temperature_c", "Температура (°C)"),
        ("elapsed_hours", "Прошло часов"),
    ]:
        if before.get(key) != after.get(key):
            out.append(f"  - {label}: {before.get(key)} -> {after.get(key)}")

    bi = before.get("infrastructure") or {}
    ai = after.get("infrastructure") or {}
    for k in sorted(set(bi) | set(ai)):
        if bi.get(k) != ai.get(k):
            out.append(f"  - Инфраструктура.{k}: {bi.get(k)} -> {ai.get(k)}")

    bl = {loc["id"]: loc for loc in before.get("locations") or []}
    al = {loc["id"]: loc for loc in after.get("locations") or []}
    for lid, loc in al.items():
        if lid not in bl:
            r = loc.get("resources") or {}
            out.append(
                f"  - Новая локация [{lid}] «{loc.get('name')}» "
                f"(еда={r.get('food_rations')}, вода={r.get('water_rations')}, мед={r.get('meds')}, "
                f"stash={loc.get('stash')})"
            )
            continue
        old = bl[lid]
        changes: list[str] = []
        for rk, rl in [("food_rations", "еда"), ("water_rations", "вода"), ("meds", "мед")]:
            ov = (old.get("resources") or {}).get(rk, 0)
            nv = (loc.get("resources") or {}).get(rk, 0)
            if ov != nv:
                changes.append(f"{rl}: {ov} -> {nv}")
        for fk in ("is_base", "heat_source", "water_source", "power_source", "notes"):
            if old.get(fk) != loc.get(fk):
                changes.append(f"{fk}: {old.get(fk)!r} -> {loc.get(fk)!r}")
        if (old.get("stash") or []) != (loc.get("stash") or []):
            changes.append(f"stash: {old.get('stash')} -> {loc.get('stash')}")
        if (old.get("features") or []) != (loc.get("features") or []):
            changes.append(f"features: {old.get('features')} -> {loc.get('features')}")
        if changes:
            out.append(f"  - Локация [{lid}] «{loc.get('name')}»: " + "; ".join(changes))

    bv = {v["id"]: v for v in before.get("vehicles") or []}
    av = {v["id"]: v for v in after.get("vehicles") or []}
    for vid, v in av.items():
        if vid not in bv:
            out.append(
                f"  - Новый транспорт [{vid}] {v.get('name')} "
                f"({v.get('fuel_type')}, {v.get('fuel_pct')}%, {v.get('condition')}, loc={v.get('location_id')})"
            )
        else:
            old = bv[vid]
            ch = [
                f"{k}: {old.get(k)} -> {v.get(k)}"
                for k in ("fuel_pct", "condition", "location_id", "name", "fuel_type")
                if old.get(k) != v.get(k)
            ]
            if ch:
                out.append(f"  - Транспорт [{vid}] {v.get('name')}: " + "; ".join(ch))

    bp = {p["id"]: p for p in before.get("players") or []}
    ap = {p["id"]: p for p in after.get("players") or []}
    for pid, p in ap.items():
        pname = p.get("name") or pid
        if pid not in bp:
            out.append(f"  - Новый игрок [{pid}] {pname}")
            continue
        old = bp[pid]
        ch = []
        for k, kl in [
            ("status", "статус"),
            ("location_id", "локация"),
            ("hp", "HP"),
            ("stress", "стресс"),
            ("is_afk", "AFK"),
        ]:
            if old.get(k) != p.get(k):
                ch.append(f"{kl}: {old.get(k)} -> {p.get(k)}")
        if (old.get("carried") or []) != (p.get("carried") or []):
            ch.append(f"carried: {old.get('carried')} -> {p.get('carried')}")
        os_sk = old.get("skills") or {}
        ns_sk = p.get("skills") or {}
        for sk in SKILL_RU:
            if os_sk.get(sk) != ns_sk.get(sk):
                ch.append(f"навык {SKILL_RU[sk]}: {os_sk.get(sk)} -> {ns_sk.get(sk)}")
        oi = [
            (i.get("name"), i.get("severity"), i.get("hours_remaining"))
            for i in old.get("injuries") or []
        ]
        ni = [
            (i.get("name"), i.get("severity"), i.get("hours_remaining"))
            for i in p.get("injuries") or []
        ]
        if oi != ni:
            ch.append(f"травмы: {oi} -> {ni}")
        if ch:
            out.append(f"  - Игрок [{pid}] {pname}: " + "; ".join(ch))

    bt = {t["id"]: t for t in before.get("active_threats") or []}
    at = {t["id"]: t for t in after.get("active_threats") or []}
    for tid in sorted(set(bt) - set(at)):
        out.append(f"  - Угроза снята [{tid}]: {bt[tid].get('description')}")
    for tid in sorted(set(at) - set(bt)):
        t = at[tid]
        out.append(
            f"  - Новая угроза [{tid}] ({t.get('urgency')}, loc={t.get('location_id')}): "
            f"{t.get('description')}"
        )

    return out


def format_room_summary_text(
    state: GameState,
    turns: list[dict[str, Any]],
    *,
    epilogue: EpilogueOutput | None = None,
) -> str:
    """Format the complete Russian text report of a game room for logging/analysis."""
    final_state = state.model_dump()
    ep_data = epilogue.model_dump() if epilogue is not None else None
    code = state.room_code

    lines: list[str] = []
    sep = "=" * 88
    subsep = "-" * 88

    reason = final_state.get("epilogue_reason")
    reason_str = EPILOGUE_REASON_RU.get(reason, str(reason)) if reason else "нет"
    target_desc = (
        f"{final_state.get('target_years', 0)} г. / "
        f"{final_state.get('target_months', 0)} мес. / "
        f"{final_state.get('target_days', 0)} дн. "
        f"({final_state.get('target_hours', 0)} ч)"
    )

    lines.append(sep)
    lines.append(f"ПОЛНАЯ СВОДКА ПАРТИИ «ПУСТОЙ МИР» — КОМНАТА {code}")
    lines.append(sep)
    lines.append(f"Итоговая фаза: {final_state.get('phase')}")
    lines.append(f"Завершено ходов: {final_state.get('turn')}")
    lines.append(
        f"Записей в таблице turns: {len(turns)} "
        f"(успешных: {sum(1 for t in turns if t.get('status') == 'completed')}, "
        f"упавших: {sum(1 for t in turns if t.get('status') == 'failed')}, "
        f"откатов: {sum(1 for t in turns if t.get('status') == 'rolled_back')})"
    )
    lines.append(
        f"Цель выживания: {target_desc} | Песочница: {final_state.get('sandbox_mode')} | "
        f"Причина эпилога: {reason_str} | PvP: {final_state.get('pvp_enabled')}"
    )
    lines.append(
        f"Старт игры: {final_state.get('start_datetime')} | "
        f"Файл лога: {final_state.get('log_filename')}"
    )
    lines.append(
        f"Игровое время сейчас: {final_state.get('display_date')} "
        f"(elapsed_hours={final_state.get('elapsed_hours')}ч = "
        f"{round(final_state.get('elapsed_hours', 0) / 24, 2)} дн.)"
    )
    lines.append(
        f"Сезон/регион/погода: {final_state.get('season')} | {final_state.get('region')} | "
        f"{final_state.get('weather')} ({final_state.get('temperature_c')}°C)"
    )
    if final_state.get("prologue_text"):
        lines.append("")
        lines.append("АВТО-ПРОЛОГ:")
        lines.append(final_state["prologue_text"])

    first_before = _load_json(turns[0].get("state_before_json")) if turns else final_state
    if not isinstance(first_before, dict):
        first_before = final_state

    lines.append("")
    lines.append(subsep)
    lines.append("СТАРТОВЫЕ УЧАСТНИКИ (ДО ХОДА 1)")
    lines.append(subsep)
    for p in first_before.get("players") or []:
        lines.append(
            f"- [{p['id']}] {p.get('name')} | пол={p.get('gender')} | "
            f"возраст={p.get('age')} | бот={p.get('is_bot')}"
        )
        lines.append(f"  Навыки: {_fmt_skills(p.get('skills') or {})}")
        lines.append(f"  Стартовые вещи: {p.get('carried')}")
        lines.append(
            f"  HP={p.get('hp')}, стресс={p.get('stress')}, локация={p.get('location_id')}"
        )

    lines.append("")
    lines.append("СТАРТОВЫЕ ЛОКАЦИИ И ТРАНСПОРТ:")
    for loc in first_before.get("locations") or []:
        r = loc.get("resources") or {}
        lines.append(
            f"- [{loc['id']}] «{loc.get('name')}» (type={loc.get('type')}, "
            f"heat={loc.get('heat_source')}, water={loc.get('water_source')}, "
            f"power={loc.get('power_source')}) | "
            f"еда={r.get('food_rations')}, вода={r.get('water_rations')}, "
            f"мед={r.get('meds')} | stash={loc.get('stash')}"
        )
    if not (first_before.get("vehicles") or []):
        lines.append("- Транспорт: отсутствует")
    for v in first_before.get("vehicles") or []:
        lines.append(
            f"- [{v['id']}] {v.get('name')} | {v.get('fuel_type')} | "
            f"{v.get('fuel_pct')}% | {v.get('condition')} | loc={v.get('location_id')}"
        )

    grand_ms = 0
    grand_in = 0
    grand_out = 0
    grand_reasoning = 0
    total_secrets = 0
    total_patch_warnings = 0
    total_json_fallbacks = 0
    total_retries = 0
    crit_fails = 0
    crit_successes = 0
    models_seen: set[str] = set()

    lines.append("")
    lines.append(sep)
    lines.append("ПОДРОБНАЯ ХРОНОЛОГИЯ ВСЕХ ХОДОВ И ПОПЫТОК")
    lines.append(sep)

    for t in turns:
        tid = t.get("id")
        tnum = t.get("turn_number")
        status = str(t.get("status") or "")
        before = _load_json(t.get("state_before_json")) or {}
        after = _load_json(t.get("state_after_json"))
        actions = _load_json(t.get("actions_json")) or {}
        rolls = _load_json(t.get("rolls_json"))
        trace = _load_json(t.get("llm_trace_json")) or {}
        narrative = _load_json(t.get("narrative_json"))

        players_before = {p["id"]: p for p in before.get("players") or []}
        squads = {s["id"]: s for s in actions.get("squads") or []}

        lines.append("")
        lines.append(sep)
        lines.append(
            f"ХОД {tnum} (запись #{tid}) | статус: {status.upper()} | "
            f"шаг: {actions.get('step_hours')}ч | {t.get('created_at')}"
        )
        lines.append(sep)
        lines.append(
            f"Мир ДО хода: {before.get('display_date')} ({before.get('season')}, "
            f"{before.get('weather')}, {before.get('temperature_c')}°C, "
            f"elapsed={before.get('elapsed_hours')}ч)"
        )

        lines.append("")
        lines.append("[1. ОТРЯДЫ И ЗАЯВКИ ИГРОКОВ]")
        if squads:
            for sq in squads.values():
                creator = players_before.get(sq["creator_player_id"], {})
                lines.append(
                    f"  Отряд [{sq['id']}] (создал: {creator.get('name', sq['creator_player_id'])}): "
                    f"«{sq.get('goal_text')}»"
                )
        else:
            lines.append("  Отрядов нет (все действуют соло).")

        subs = actions.get("submissions") or []
        if not subs:
            lines.append("  (Заявок нет)")
        for s in subs:
            pid = s.get("player_id")
            pinfo = players_before.get(pid, {"id": pid, "name": pid})
            sq_tag = f"отряд {s['squad_id']}" if s.get("squad_id") else "СОЛО"
            afk_tag = " | AFK" if pinfo.get("is_afk") else ""
            lines.append(
                f"  - [{pid}] {pinfo.get('name', pid)} ({sq_tag}{afk_tag} | ready={s.get('is_ready')}):"
            )
            lines.append(f"      Действие: {s.get('action_text') or '(пусто)'}")
            if s.get("secret_intent"):
                if status == "completed":
                    total_secrets += 1
                lines.append(f"      СЕКРЕТНОЕ ДЕЙСТВИЕ: {s.get('secret_intent')}")

        if status != "completed":
            lines.append("")
            lines.append("[ОШИБКА / ПРИЧИНА]")
            if isinstance(trace, dict):
                lines.append(f"  {trace.get('error')}")
                ms, pin, pout, preason = _fmt_attempts(trace.get("attempts"), lines, "попытка")
                grand_ms += ms
                grand_in += pin
                grand_out += pout
                grand_reasoning += preason
            else:
                lines.append(f"  {trace}")
            continue

        arb_prompt = trace.get("arbiter_prompt") or {}
        if arb_prompt:
            lines.append("")
            lines.append("[2. СОБЫТИЯ МИРА И РАСХОД ДО АРБИТРА]")
            imm = arb_prompt.get("immediate_world_events") or []
            lines.append(f"  Ощутимые события мира: {imm if imm else 'нет'}")
            rnd = arb_prompt.get("random_event_directive")
            if rnd:
                tone_ru = EVENT_TONE_RU.get(rnd.get("tone", ""), rnd.get("tone", ""))
                lines.append(
                    f"  Случайное событие [{rnd.get('id')}/{tone_ru}]: {rnd.get('directive')}"
                )
            else:
                lines.append("  Случайное событие: не выпало")
            tc = arb_prompt.get("turn_context") or {}
            pre_consumed = tc.get("pre_tick_consumed") or trace.get("pre_consumed") or []
            if pre_consumed:
                lines.append(f"  Списано до Арбитра (pre_tick_consumed): {pre_consumed}")
            pre_w = trace.get("pre_warnings") or tc.get("pre_tick_warnings") or []
            if pre_w:
                lines.append(f"  Предупреждения pre_tick: {pre_w}")
            comp = tc.get("complication_hints") or []
            if comp:
                lines.append(f"  Подсказки осложнений: {comp}")
            infra_ch = trace.get("infra_changes") or []
            if infra_ch:
                lines.append(f"  Переходы инфраструктуры: {infra_ch}")

        lines.append("")
        lines.append("[3. БРОСКИ d100]")
        if rolls:
            for r in rolls.get("public_rolls") or []:
                lines.append(
                    f"  Публичный | {r.get('label')}: {_fmt_roll(r)} | участники={r.get('participant_ids')}"
                )
                if r.get("roll_band") == "critical_fail":
                    crit_fails += 1
                elif r.get("roll_band") == "critical_success":
                    crit_successes += 1
            for pid, r in (rolls.get("secret_rolls") or {}).items():
                lines.append(f"  СЕКРЕТНЫЙ | [{pid}] {r.get('label')}: {_fmt_roll(r)}")
                if r.get("roll_band") == "critical_fail":
                    crit_fails += 1
                elif r.get("roll_band") == "critical_success":
                    crit_successes += 1
            for pid, r in (rolls.get("defense_rolls") or {}).items():
                lines.append(f"  Защита(PvP) | [{pid}]: {_fmt_roll(r)}")
            if not (
                rolls.get("public_rolls")
                or rolls.get("secret_rolls")
                or rolls.get("defense_rolls")
            ):
                lines.append("  (Бросков не было)")

        arb_raw = _load_json(trace.get("arbiter_raw"))
        lines.append("")
        lines.append("[4. ОТВЕТ АРБИТРА]")
        if isinstance(arb_raw, dict):
            lines.append(f"  reasoning_brief: {arb_raw.get('reasoning_brief')}")
            for op_key in ("player_ops", "location_ops", "vehicle_ops", "threat_ops"):
                ops = arb_raw.get(op_key) or []
                if ops:
                    lines.append(f"  {op_key}:")
                    for op in ops:
                        nz = {k: v for k, v in op.items() if v not in (None, 0, [], False)}
                        lines.append(f"    * {nz}")
            if arb_raw.get("environment"):
                lines.append(f"  environment: {arb_raw.get('environment')}")
            if arb_raw.get("add_archives"):
                lines.append(f"  add_archives: {arb_raw.get('add_archives')}")
            if arb_raw.get("add_canon_facts"):
                lines.append(f"  add_canon_facts: {arb_raw.get('add_canon_facts')}")
            if arb_raw.get("facts"):
                lines.append("  facts:")
                for f in arb_raw["facts"]:
                    vis = (
                        "ПУБЛИЧНО"
                        if f.get("visibility") == "public"
                        else f"ПРИВАТНО->{f.get('visible_to_player_ids')}"
                    )
                    lines.append(f"    * [{vis}] {f.get('text')}")
            if arb_raw.get("player_notes"):
                lines.append("  player_notes:")
                for n in arb_raw["player_notes"]:
                    lines.append(f"    * [{n.get('player_id')}] {n.get('note')}")
            lines.append(f"  chronicle_public_entry: {arb_raw.get('chronicle_public_entry')}")
            if arb_raw.get("secret_log_entries"):
                lines.append(f"  secret_log_entries: {arb_raw.get('secret_log_entries')}")
            lines.append(f"  next_turn_hook_idea: {arb_raw.get('next_turn_hook_idea')}")
        else:
            lines.append(f"  {arb_raw}")

        pw = trace.get("patch_warnings") or []
        total_patch_warnings += len(pw)
        lines.append(
            f"  [Патчер] applied={trace.get('applied_ops')} skipped={trace.get('skipped_ops')}"
            + (f" warnings={pw}" if pw else " warnings=нет")
        )

        lines.append("")
        lines.append("[5. ОТВЕТ РАССКАЗЧИКА (ЧТО УВИДЕЛИ НА /host)]")
        if isinstance(narrative, dict):
            summary = narrative.get("public_summary") or ""
            lines.append(f"  Заголовок: {narrative.get('headline')}")
            lines.append(f"  Сводка ({len(summary.split())} слов): {summary}")
            lines.append(f"  Зацепка: {narrative.get('next_turn_hook')}")

        if isinstance(after, dict):
            lines.append("")
            lines.append("[6. ИЗМЕНЕНИЯ ПАРАМЕТРОВ (ДО -> ПОСЛЕ)]")
            diffs = _diff_states(before, after)
            lines.extend(diffs if diffs else ["  (Без изменений)"])

        lines.append("")
        lines.append("[7. ТЕХНИЧЕСКИЕ МЕТРИКИ LLM]")
        am = trace.get("arbiter_model")
        nm = trace.get("narrator_model")
        if am:
            models_seen.add(am)
        if nm:
            models_seen.add(nm)
        af = bool(trace.get("arbiter_fallback_json_object"))
        nf = bool(trace.get("narrator_fallback_json_object"))
        if af:
            total_json_fallbacks += 1
        if nf:
            total_json_fallbacks += 1
        aa = trace.get("arbiter_attempts") or []
        na = trace.get("narrator_attempts") or []
        if len(aa) > 1:
            total_retries += len(aa) - 1
        if len(na) > 1:
            total_retries += len(na) - 1
        lines.append(f"  Арбитр: model={am} json_object_fallback={af}")
        ms1, in1, out1, r1 = _fmt_attempts(aa, lines, "arbiter")
        lines.append(f"  Рассказчик: model={nm} json_object_fallback={nf}")
        ms2, in2, out2, r2 = _fmt_attempts(na, lines, "narrator")
        grand_ms += ms1 + ms2
        grand_in += in1 + in2
        grand_out += out1 + out2
        grand_reasoning += r1 + r2

    lines.append("")
    lines.append(sep)
    lines.append("ТЕКУЩЕЕ / ФИНАЛЬНОЕ СОСТОЯНИЕ МИРА")
    lines.append(sep)
    lines.append("Участники:")
    for p in final_state.get("players") or []:
        lines.append(
            f"- [{p['id']}] {p.get('name')} | status={p.get('status')} | AFK={p.get('is_afk')} | "
            f"HP={p.get('hp')} | stress={p.get('stress')} | loc={p.get('location_id')}"
        )
        lines.append(f"  Навыки: {_fmt_skills(p.get('skills') or {})}")
        lines.append(f"  Травмы: {p.get('injuries')}")
        lines.append(f"  На руках ({len(p.get('carried') or [])}/6): {p.get('carried')}")

    lines.append("")
    lines.append("Инфраструктура:")
    for k, v in (final_state.get("infrastructure") or {}).items():
        lines.append(f"  - {k}: {v}")

    lines.append("")
    lines.append("Локации (точные числа):")
    for loc in final_state.get("locations") or []:
        r = loc.get("resources") or {}
        lines.append(
            f"- [{loc['id']}] «{loc.get('name')}» (base={loc.get('is_base')}, type={loc.get('type')}, "
            f"heat={loc.get('heat_source')}, water={loc.get('water_source')}, "
            f"power={loc.get('power_source')}, dist={loc.get('distance_note')}) | "
            f"еда={r.get('food_rations')}, вода={r.get('water_rations')}, мед={r.get('meds')}"
        )
        if loc.get("features"):
            lines.append(f"  features: {loc.get('features')}")
        if loc.get("stash"):
            lines.append(f"  stash: {loc.get('stash')}")
        if loc.get("notes"):
            lines.append(f"  notes: {loc.get('notes')}")

    lines.append("")
    lines.append("Транспорт:")
    if not (final_state.get("vehicles") or []):
        lines.append("  (нет)")
    for v in final_state.get("vehicles") or []:
        lines.append(
            f"- [{v['id']}] {v.get('name')} | {v.get('fuel_type')} | "
            f"{v.get('fuel_pct')}% | {v.get('condition')} | loc={v.get('location_id')}"
        )

    lines.append("")
    lines.append("Активные угрозы:")
    if not (final_state.get("active_threats") or []):
        lines.append("  (нет)")
    for thr in final_state.get("active_threats") or []:
        lines.append(
            f"- [{thr['id']}] ({thr.get('urgency')}, loc={thr.get('location_id')}): "
            f"{thr.get('description')}"
        )

    lines.append("")
    lines.append(f"knowledge_archives: {final_state.get('knowledge_archives')}")
    lines.append("canon_facts:")
    for f in final_state.get("canon_facts") or []:
        lines.append(f"  - {f}")

    lines.append("")
    lines.append("ПОЛНАЯ ХРОНИКА (archive + recent):")
    for entry in (final_state.get("chronicle_archive") or []) + (
        final_state.get("chronicle_recent") or []
    ):
        lines.append(f"  - {entry}")

    lines.append("")
    lines.append("ПОЛНЫЙ secret_log:")
    for s in final_state.get("secret_log") or []:
        lines.append(f"  - {s}")
    if not (final_state.get("secret_log") or []):
        lines.append("  (пусто)")

    if ep_data:
        lines.append("")
        lines.append(sep)
        lines.append("ЭПИЛОГ")
        lines.append(sep)
        lines.append(f"Причина: {reason_str}")
        lines.append(f"Заголовок: {ep_data.get('title')}")
        lines.append(f"Судьба группы: {ep_data.get('group_fate')}")
        lines.append("Судьбы участников:")
        for pf in ep_data.get("player_fates") or []:
            lines.append(f"  - [{pf.get('player_id')}] {pf.get('name')}: {pf.get('fate')}")
        lines.append("secrets_revealed:")
        for sr in ep_data.get("secrets_revealed") or []:
            lines.append(f"  - {sr}")

    lines.append("")
    lines.append(sep)
    lines.append("СВОДНАЯ СТАТИСТИКА ПАРТИИ")
    lines.append(sep)
    lines.append(f"Модели: {sorted(models_seen)}")
    lines.append(
        f"Суммарное время LLM (включая ретраи и ошибки): {round(grand_ms / 1000, 1)} сек ({grand_ms} ms)"
    )
    lines.append(
        f"Суммарные токены (prompt / completion / reasoning / total): "
        f"{grand_in} / {grand_out} / {grand_reasoning} / {grand_in + grand_out}"
    )
    lines.append(f"Откатов на json_object: {total_json_fallbacks}")
    lines.append(f"Лишних попыток/ретраев на успешных ходах: {total_retries}")
    lines.append(f"Предупреждений патчера (всего): {total_patch_warnings}")
    lines.append(f"Секретных действий на завершённых ходах: {total_secrets}")
    lines.append(f"Крит. провалов / крит. успехов: {crit_fails} / {crit_successes}")

    return "\n".join(lines) + "\n"


def _resolve_log_filename(state: GameState) -> str:
    name = (state.log_filename or "").strip()
    if name:
        return Path(name).name
    return f"{datetime.now().strftime('%Y-%m-%d_%H-%M')}_{state.room_code}.txt"


async def save_room_log(
    db: Database,
    room_code: str,
    *,
    logs_dir: Path | None = None,
) -> Path | None:
    """Persist/overwrite full room text log under <logs_dir>/<log_filename>."""
    loaded = await db.get_room(room_code)
    if loaded is None:
        return None
    state, epilogue = loaded
    turns = await db.list_turns_full(room_code)
    report_text = format_room_summary_text(state, turns, epilogue=epilogue)

    target_dir = logs_dir if logs_dir is not None else (db.db_path.parent / "logs")
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / _resolve_log_filename(state)
    tmp_path = out_path.with_suffix(".tmp")
    tmp_path.write_text(report_text, encoding="utf-8")
    tmp_path.replace(out_path)
    return out_path
