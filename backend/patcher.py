from __future__ import annotations

import math
import re

from backend.models import (
    ActiveThreat,
    ArbiterOutput,
    FactItem,
    GameState,
    Injury,
    Location,
    PatchReport,
    Player,
    PlayerTurnDelta,
    Vehicle,
)

CARRIED_LIMIT = 8
MIN_SKILL_UP_HOURS = 168  # 1 week
CANON_FACTS_LIMIT = 35
CHRONICLE_RECENT_LIMIT = 5
FREE_WATER_SOURCES = frozenset({"well", "river", "rain_filter"})

_TURN_PREFIX_RE = re.compile(r"^(?:\[Ход\s+\d+\]\s*)+", re.IGNORECASE)

_DEFAULT_INJURY_HOURS = {
    "minor": 24,
    "major": 72,
    "critical": 168,
}


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def strip_turn_prefixes(text: str) -> str:
    """Strip any leading [Ход N] prefixes echoed by the LLM."""
    return _TURN_PREFIX_RE.sub("", text.strip()).strip()


def _remove_item_fuzzy(items: list[str], query: str) -> str | None:
    """Case-insensitive exact-first, then substring removal (removes first match)."""
    needle = query.strip().lower()
    if not needle:
        return None
    for idx, item in enumerate(items):
        if item.strip().lower() == needle:
            return items.pop(idx)
    for idx, item in enumerate(items):
        if needle in item.lower():
            return items.pop(idx)
    return None


def _remove_injury_fuzzy(injuries: list[Injury], query: str) -> Injury | None:
    """Case-insensitive exact-first, then substring removal of an injury by name."""
    needle = query.strip().lower()
    if not needle:
        return None
    for idx, inj in enumerate(injuries):
        if inj.name.strip().lower() == needle:
            return injuries.pop(idx)
    for idx, inj in enumerate(injuries):
        if needle in inj.name.lower():
            return injuries.pop(idx)
    return None


def _next_injury_id(player: Player) -> str:
    existing = {inj.id for inj in player.injuries}
    n = 1
    while f"inj_{n}" in existing:
        n += 1
    return f"inj_{n}"


def _sync_player_status_from_hp(player: Player) -> None:
    player.hp = _clamp(player.hp, 0, 100)
    player.stress = _clamp(player.stress, 0, 100)
    if player.hp <= 0 or player.status == "dead":
        player.status = "dead"
        player.hp = 0
        player.injuries = []
    elif player.hp <= 15:
        player.status = "incapacitated"


def apply_pre_arbiter_tick(
    state: GameState,
    step_hours: int,
    *,
    healed_out: dict[str, list[str]] | None = None,
    consumed_out: list[str] | None = None,
) -> list[str]:
    """Deterministically consume resources and tick injury timers BEFORE calling Arbiter."""
    warnings: list[str] = []
    if step_hours <= 0:
        return warnings

    daily_units = math.ceil(step_hours / 24)
    locations_by_id = {loc.id: loc for loc in state.locations}

    # Count active players per location (AFK players still consume resources in their location)
    players_by_loc: dict[str, int] = {}
    for player in state.players:
        if player.status == "active":
            players_by_loc[player.location_id] = players_by_loc.get(player.location_id, 0) + 1

    for loc_id, count in players_by_loc.items():
        loc = locations_by_id.get(loc_id)
        if loc is None:
            warnings.append(f"pre_tick: location '{loc_id}' not found for resource consumption")
            continue

        food_needed = count * daily_units
        food_taken = min(loc.resources.food_rations, food_needed)
        if loc.resources.food_rations < food_needed:
            warnings.append(
                f"pre_tick: food shortage at '{loc.id}' "
                f"(needed {food_needed}, had {loc.resources.food_rations})"
            )
        loc.resources.food_rations = max(0, loc.resources.food_rations - food_needed)

        if loc.water_source in FREE_WATER_SOURCES:
            water_taken = 0
            water_note = f"вода: 0 (бесплатный источник: {loc.water_source})"
        else:
            water_needed = count * daily_units
            water_taken = min(loc.resources.water_rations, water_needed)
            if loc.resources.water_rations < water_needed:
                warnings.append(
                    f"pre_tick: water shortage at '{loc.id}' "
                    f"(needed {water_needed}, had {loc.resources.water_rations})"
                )
            loc.resources.water_rations = max(0, loc.resources.water_rations - water_needed)
            water_note = f"воды: {water_taken}"

        if consumed_out is not None:
            consumed_out.append(
                f"{loc.name} ({loc.id}): списано еды: {food_taken}, {water_note} "
                f"(за {count} чел., {daily_units} сут.)"
            )

    # Tick injury timers and sync status
    for player in state.players:
        if player.status == "dead":
            player.injuries = []
            continue

        remaining: list[Injury] = []
        healed_names: list[str] = []
        for injury in player.injuries:
            injury.hours_remaining -= step_hours
            if injury.hours_remaining > 0:
                remaining.append(injury)
            else:
                healed_names.append(injury.name)
        player.injuries = remaining
        if healed_out is not None and healed_names:
            healed_out.setdefault(player.id, []).extend(healed_names)
        _sync_player_status_from_hp(player)

    return warnings


def apply_arbiter_output(
    state: GameState,
    output: ArbiterOutput,
    step_hours: int,
    *,
    pre_healed_injuries: dict[str, list[str]] | None = None,
) -> PatchReport:
    """Safely apply ArbiterOutput with isolated ops, injury healing, FIFO canon_facts, and PlayerTurnDelta."""
    warnings: list[str] = []
    applied_ops = 0
    skipped_ops = 0
    newly_dead_player_ids: list[str] = []

    locations_by_id = {loc.id: loc for loc in state.locations}
    vehicles_by_id = {veh.id: veh for veh in state.vehicles}
    players_by_id = {p.id: p for p in state.players}
    threats_by_id = {t.id: t for t in state.active_threats}

    before_hp = {p.id: p.hp for p in state.players}
    before_stress = {p.id: p.stress for p in state.players}
    before_loc = {p.id: p.location_id for p in state.players}
    deltas: dict[str, PlayerTurnDelta] = {
        p.id: PlayerTurnDelta(
            hp_after=p.hp,
            stress_after=p.stress,
            injuries_healed=list((pre_healed_injuries or {}).get(p.id, [])),
        )
        for p in state.players
    }

    # 1. Location ops first (so new locations exist for player/vehicle moves)
    for op in output.location_ops:
        try:
            loc = locations_by_id.get(op.location_id)
            if op.is_new:
                if loc is not None:
                    warnings.append(
                        f"location_op: '{op.location_id}' already exists (is_new=True); updating instead"
                    )
                else:
                    loc = Location(
                        id=op.location_id,
                        name=op.name or op.location_id,
                        type=op.type or "urban",
                        distance_note=op.distance_note or "",
                        is_base=op.is_base if op.is_base is not None else False,
                        heat_source=op.heat_source or "none",
                        water_source=op.water_source or "none",
                        power_source=op.power_source or "none",
                        notes=op.notes or "",
                    )
                    state.locations.append(loc)
                    locations_by_id[loc.id] = loc
            elif loc is None:
                warnings.append(f"location_op: unknown location_id '{op.location_id}', skipped")
                skipped_ops += 1
                continue

            if op.name is not None:
                loc.name = op.name
            if op.type is not None:
                loc.type = op.type
            if op.distance_note is not None:
                loc.distance_note = op.distance_note
            if op.is_base is not None:
                loc.is_base = op.is_base
            if op.heat_source is not None:
                loc.heat_source = op.heat_source
            if op.water_source is not None:
                loc.water_source = op.water_source
            if op.power_source is not None:
                loc.power_source = op.power_source
            if op.notes is not None:
                loc.notes = op.notes

            loc.resources.food_rations = max(0, loc.resources.food_rations + op.food_delta)
            loc.resources.water_rations = max(0, loc.resources.water_rations + op.water_delta)
            loc.resources.meds = max(0, loc.resources.meds + op.meds_delta)

            for query in op.remove_stash:
                if _remove_item_fuzzy(loc.stash, query) is None:
                    warnings.append(
                        f"location_op '{loc.id}': remove_stash '{query}' not found"
                    )

            existing_stash = {item.strip().lower() for item in loc.stash}
            for item in op.add_stash:
                cleaned = item.strip()
                if cleaned and cleaned.lower() not in existing_stash:
                    loc.stash.append(cleaned)
                    existing_stash.add(cleaned.lower())

            if op.clear_features:
                loc.features = []

            existing_features = {f.lower() for f in loc.features}
            for feat in op.add_features:
                cleaned = feat.strip()
                if cleaned and cleaned.lower() not in existing_features:
                    loc.features.append(cleaned)
                    existing_features.add(cleaned.lower())

            applied_ops += 1
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"location_op '{op.location_id}' failed: {exc}")
            skipped_ops += 1

    # 2. Vehicle ops
    for op in output.vehicle_ops:
        try:
            veh = vehicles_by_id.get(op.vehicle_id)
            if op.is_new:
                if veh is not None:
                    warnings.append(
                        f"vehicle_op: '{op.vehicle_id}' already exists (is_new=True); updating instead"
                    )
                else:
                    if not op.location_id or op.location_id not in locations_by_id:
                        warnings.append(
                            f"vehicle_op '{op.vehicle_id}': invalid location_id '{op.location_id}', skipped"
                        )
                        skipped_ops += 1
                        continue
                    veh = Vehicle(
                        id=op.vehicle_id,
                        name=op.name or op.vehicle_id,
                        fuel_type=op.fuel_type or "gasoline",
                        fuel_pct=_clamp(op.fuel_pct if op.fuel_pct is not None else 50, 0, 100),
                        condition=op.condition or "ok",
                        location_id=op.location_id,
                    )
                    state.vehicles.append(veh)
                    vehicles_by_id[veh.id] = veh
                    applied_ops += 1
                    continue
            elif veh is None:
                warnings.append(f"vehicle_op: unknown vehicle_id '{op.vehicle_id}', skipped")
                skipped_ops += 1
                continue

            if op.name is not None:
                veh.name = op.name
            if op.fuel_type is not None:
                veh.fuel_type = op.fuel_type
            if op.fuel_pct is not None:
                veh.fuel_pct = _clamp(op.fuel_pct, 0, 100)
            if op.condition is not None:
                veh.condition = op.condition
            if op.location_id is not None:
                if op.location_id in locations_by_id:
                    veh.location_id = op.location_id
                else:
                    warnings.append(
                        f"vehicle_op '{veh.id}': unknown location_id '{op.location_id}', move ignored"
                    )
            applied_ops += 1
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"vehicle_op '{op.vehicle_id}' failed: {exc}")
            skipped_ops += 1

    # 3. Player ops
    upgraded_players: set[str] = set()
    for op in output.player_ops:
        try:
            player = players_by_id.get(op.player_id)
            if player is None:
                warnings.append(f"player_op: unknown player_id '{op.player_id}', skipped")
                skipped_ops += 1
                continue

            if player.status == "dead":
                player.injuries = []
                warnings.append(f"player_op: '{player.id}' is already dead, op skipped")
                skipped_ops += 1
                continue

            delta = deltas[player.id]

            # Move
            if op.move_to_location_id is not None:
                if op.move_to_location_id in locations_by_id:
                    player.location_id = op.move_to_location_id
                else:
                    warnings.append(
                        f"player_op '{player.id}': unknown move_to_location_id "
                        f"'{op.move_to_location_id}', move ignored"
                    )

            # Stats
            was_dead = player.status == "dead"
            player.hp = _clamp(player.hp + op.hp_delta, 0, 100)
            player.stress = _clamp(player.stress + op.stress_delta, 0, 100)

            current_loc = locations_by_id.get(player.location_id)

            # Inventory: remove_carried -> drop_carried -> add_carried (6-slot cap)
            for query in op.remove_carried:
                removed = _remove_item_fuzzy(player.carried, query)
                if removed is None:
                    warnings.append(
                        f"player_op '{player.id}': remove_carried '{query}' not found"
                    )
                else:
                    delta.items_removed.append(removed)

            for query in op.drop_carried:
                dropped = _remove_item_fuzzy(player.carried, query)
                if dropped is None:
                    warnings.append(
                        f"player_op '{player.id}': drop_carried '{query}' not found"
                    )
                else:
                    if current_loc is not None:
                        current_loc.stash.append(dropped)
                        delta.items_dropped.append(dropped)
                    else:
                        warnings.append(
                            f"player_op '{player.id}': drop_carried '{dropped}' location "
                            f"'{player.location_id}' missing"
                        )
                        delta.items_dropped.append(dropped)

            for item in op.add_carried:
                cleaned = item.strip()
                if not cleaned:
                    continue
                if len(player.carried) < CARRIED_LIMIT:
                    player.carried.append(cleaned)
                    delta.items_added.append(cleaned)
                elif current_loc is not None:
                    current_loc.stash.append(cleaned)
                    overflow_note = f"{cleaned} (оставлен в: {current_loc.name})"
                    delta.items_overflowed.append(overflow_note)
                    warnings.append(
                        f"player_op '{player.id}': carried limit ({CARRIED_LIMIT}) reached, "
                        f"'{cleaned}' moved to stash at '{current_loc.id}'"
                    )
                else:
                    delta.items_overflowed.append(cleaned)
                    warnings.append(
                        f"player_op '{player.id}': carried limit ({CARRIED_LIMIT}) reached "
                        f"and location '{player.location_id}' missing; '{cleaned}' dropped"
                    )

            # Heal injuries (explicit fuzzy removal)
            for query in op.heal_injuries:
                healed_inj = _remove_injury_fuzzy(player.injuries, query)
                if healed_inj is None:
                    warnings.append(
                        f"player_op '{player.id}': heal_injuries '{query}' not found"
                    )
                else:
                    delta.injuries_healed.append(healed_inj.name)

            # Reduce hours_remaining on all current injuries
            if op.reduce_injury_hours > 0:
                still_active: list[Injury] = []
                for inj in player.injuries:
                    inj.hours_remaining -= op.reduce_injury_hours
                    if inj.hours_remaining <= 0:
                        delta.injuries_healed.append(inj.name)
                    else:
                        still_active.append(inj)
                player.injuries = still_active
            elif op.reduce_injury_hours < 0:
                warnings.append(
                    f"player_op '{player.id}': ignored negative reduce_injury_hours={op.reduce_injury_hours}"
                )

            # Add new injury
            if op.add_injury_name and op.add_injury_severity:
                hours = op.add_injury_hours
                if hours is None or hours <= 0:
                    hours = _DEFAULT_INJURY_HOURS[op.add_injury_severity]
                inj_name = op.add_injury_name.strip()
                player.injuries.append(
                    Injury(
                        id=_next_injury_id(player),
                        name=inj_name,
                        severity=op.add_injury_severity,
                        hours_remaining=hours,
                    )
                )
                delta.injuries_added.append(inj_name)

            # Skill up: strictly forbidden if step_hours < 168, max +1 per turn, capped at 3
            if op.skill_up is not None:
                if step_hours < MIN_SKILL_UP_HOURS:
                    warnings.append(
                        f"player_op '{player.id}': blocked skill_up='{op.skill_up}' "
                        f"(step_hours={step_hours} < {MIN_SKILL_UP_HOURS})"
                    )
                elif player.id in upgraded_players:
                    warnings.append(
                        f"player_op '{player.id}': blocked duplicate skill_up='{op.skill_up}' in same turn"
                    )
                else:
                    cur_val = getattr(player.skills, op.skill_up)
                    if cur_val >= 3:
                        warnings.append(
                            f"player_op '{player.id}': skill '{op.skill_up}' already at max (3)"
                        )
                    else:
                        setattr(player.skills, op.skill_up, cur_val + 1)
                        upgraded_players.add(player.id)
                        delta.skills_upgraded.append(op.skill_up)

            # Status + HP consistency (clear injuries on death!)
            if op.set_status is not None:
                player.status = op.set_status
            if player.hp <= 0 or player.status == "dead":
                player.status = "dead"
                player.hp = 0
                player.injuries = []
                if not was_dead:
                    newly_dead_player_ids.append(player.id)
            elif player.hp <= 15:
                player.status = "incapacitated"
            elif player.status == "incapacitated" and op.set_status is None and player.hp > 15:
                player.status = "active"

            applied_ops += 1
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"player_op '{op.player_id}' failed: {exc}")
            skipped_ops += 1

    # Finalize PlayerTurnDelta for every player
    for p in state.players:
        d = deltas[p.id]
        d.hp_delta = p.hp - before_hp[p.id]
        d.hp_after = p.hp
        d.stress_delta = p.stress - before_stress[p.id]
        d.stress_after = p.stress
        if p.location_id != before_loc[p.id]:
            dest = locations_by_id.get(p.location_id)
            d.moved_to_name = dest.name if dest else p.location_id
    state.last_player_deltas = deltas

    # 4. Threat ops
    for op in output.threat_ops:
        try:
            if op.action == "resolve":
                threat = threats_by_id.pop(op.threat_id, None)
                if threat is None:
                    warnings.append(
                        f"threat_op: unknown threat_id '{op.threat_id}' for resolve, skipped"
                    )
                    skipped_ops += 1
                    continue
                state.active_threats = [t for t in state.active_threats if t.id != op.threat_id]
                applied_ops += 1
            else:
                if not op.description:
                    warnings.append(
                        f"threat_op '{op.threat_id}': missing description for add, skipped"
                    )
                    skipped_ops += 1
                    continue
                loc_id = op.location_id
                if loc_id is not None and loc_id not in locations_by_id:
                    warnings.append(
                        f"threat_op '{op.threat_id}': unknown location_id '{loc_id}', set to None"
                    )
                    loc_id = None
                existing = threats_by_id.get(op.threat_id)
                if existing is not None:
                    existing.description = op.description
                    existing.urgency = op.urgency or existing.urgency
                    existing.location_id = loc_id
                else:
                    threat = ActiveThreat(
                        id=op.threat_id,
                        description=op.description,
                        urgency=op.urgency or "medium",
                        location_id=loc_id,
                    )
                    state.active_threats.append(threat)
                    threats_by_id[threat.id] = threat
                applied_ops += 1
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"threat_op '{op.threat_id}' failed: {exc}")
            skipped_ops += 1

    # 5. Environment
    if output.environment is not None:
        env = output.environment
        if env.region is not None and env.region.strip():
            state.region = env.region.strip()
        if env.weather is not None and env.weather.strip():
            state.weather = env.weather.strip()
        if env.temperature_c is not None:
            state.temperature_c = _clamp(env.temperature_c, -70, 60)

    # 6. Archives & canon facts (deduplicated; FIFO rotation at limit 35)
    existing_archives = {a.lower() for a in state.knowledge_archives}
    for entry in output.add_archives:
        cleaned = entry.strip()
        if cleaned and cleaned.lower() not in existing_archives:
            state.knowledge_archives.append(cleaned)
            existing_archives.add(cleaned.lower())

    existing_canon = {c.lower() for c in state.canon_facts}
    for fact in output.add_canon_facts:
        cleaned = fact.strip()
        if not cleaned or cleaned.lower() in existing_canon:
            continue
        while len(state.canon_facts) >= CANON_FACTS_LIMIT:
            evicted = state.canon_facts.pop(0)
            existing_canon.discard(evicted.lower())
        state.canon_facts.append(cleaned)
        existing_canon.add(cleaned.lower())

    # 7. Public chronicle (strip echoed [Ход N] prefixes; keep last 5 detailed)
    chronicle_entry = strip_turn_prefixes(output.chronicle_public_entry)
    if chronicle_entry:
        state.chronicle_recent.append(f"[Ход {state.turn}] {chronicle_entry}")
        while len(state.chronicle_recent) > CHRONICLE_RECENT_LIMIT:
            state.chronicle_archive.append(state.chronicle_recent.pop(0))

    # 8. Secret log (strip echoed [Ход N] prefixes; never sent to /host or Narrator)
    for secret in output.secret_log_entries:
        cleaned = strip_turn_prefixes(secret)
        if cleaned:
            state.secret_log.append(f"[Ход {state.turn}] {cleaned}")

    # 9. Private player notes
    state.last_player_notes = {}
    for pnote in output.player_notes:
        if pnote.player_id not in players_by_id:
            warnings.append(f"player_note: unknown player_id '{pnote.player_id}', ignored")
            continue
        cleaned = pnote.note.strip()
        if cleaned:
            state.last_player_notes[pnote.player_id] = cleaned

    # 10. Partition facts strictly by visibility
    public_facts: list[FactItem] = [f for f in output.facts if f.visibility == "public"]
    private_facts: list[FactItem] = [f for f in output.facts if f.visibility == "private"]

    return PatchReport(
        warnings=warnings,
        applied_ops=applied_ops,
        skipped_ops=skipped_ops,
        newly_dead_player_ids=newly_dead_player_ids,
        public_facts=public_facts,
        private_facts=private_facts,
        player_deltas=deltas,
    )


def all_players_dead(state: GameState) -> bool:
    """Return True if there are players in the party and every player is dead."""
    if not state.players:
        return False
    return all(p.status == "dead" for p in state.players)
