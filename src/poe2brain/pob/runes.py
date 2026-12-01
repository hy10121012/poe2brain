# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal

from poe2brain.config import (
    DEFAULT_LEAGUE,
    GameRealm,
    get_game_realm,
    require_international,
)
from poe2brain.models.builds import (
    RuneOptimizationReport,
    RuneSocketRecommendation,
)
from poe2brain.pob.stats import (
    _elemental_resistances,
)

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


def _rewrite_item_runes(raw_text: str, keep_locked: Sequence[str], new_runes: Sequence[str]) -> str:
    """Rewrite overwriteable `Rune:` lines on PoB2 item text while preserving locked runes."""
    final_runes = [*keep_locked, *new_runes]
    out_lines: list[str] = []
    inserted = False
    for ln in raw_text.splitlines():
        stripped = ln.strip()
        if stripped.startswith("Rune:"):
            if not inserted:
                out_lines.extend(f"Rune: {rn}" for rn in final_runes)
                inserted = True
            continue
        if stripped.startswith("{enchant}{rune}"):
            continue
        out_lines.append(ln)
        if not inserted and stripped.startswith("Sockets:"):
            out_lines.extend(f"Rune: {rn}" for rn in final_runes)
            inserted = True
    return "\n".join(out_lines)


def optimize_rune_sockets(
    self: BuildService,
    slot: str = "main",
    *,
    objective: Literal["balanced", "dps", "ehp", "spirit", "rarity"] = "balanced",
    max_budget_exalted: float | None = None,
    league: str = DEFAULT_LEAGUE,
    offline_prices: bool = False,
) -> RuneOptimizationReport:
    """Solve Resist Tetris & optimal Armour/Weapon Rune/Soul Core socket allocation in PoB2."""
    from poe2brain.knowledge.service import KnowledgeService

    stats = self.get_stats(slot=slot)
    summary = self.bridge.call("get_build_summary", {"slot": slot, "includeItemRaw": True})
    items = summary.get("items") or []

    armour_slots = {"Body Armour", "Helmet", "Gloves", "Boots"}
    weapon_slots = {"Weapon 1", "Weapon 2"}

    # Look up verified slot effects & socket-bound status directly from SQLite 0.5.5 augments
    ks = KnowledgeService()
    _aug_cache: dict[str, tuple[dict[str, Any], bool]] = {}

    def _lookup_aug(aug_name: str) -> tuple[dict[str, Any], bool]:
        if aug_name not in _aug_cache:
            eff_map: dict[str, Any] = {}
            overw = True
            try:
                for h in ks.inspect_augment(aug_name, limit=4):
                    if h.name.lower() == aug_name.lower():
                        eff_map = dict(h.slot_effects or {})
                        overw = h.can_overwrite_in_socket and (not h.is_socket_bound)
                        break
            except Exception:
                pass
            _aug_cache[aug_name] = (eff_map, overw)
        return _aug_cache[aug_name]

    # Catalog available overwriteable sockets (skip locked Socket-bound augments!)
    slot_entries: list[tuple[str, str, str, int]] = []
    raw_by_slot: dict[str, str] = {}
    locked_by_slot: dict[str, list[str]] = {}
    locked_notes: list[str] = []
    armour_socks = 0
    weapon_socks = 0
    for it in items:
        if not isinstance(it, Mapping):
            continue
        s_name = str(it.get("slot") or "")
        raw_s_cnt = int(it.get("runeSockets") or 0)
        if raw_s_cnt <= 0:
            continue
        item_type = str(it.get("type") or "").lower()
        item_title = str(it.get("name") or it.get("baseName") or s_name)
        equipped_runes = [str(r) for r in (it.get("runes") or []) if r]
        locked_names = [r for r in equipped_runes if not _lookup_aug(r)[1]]
        s_cnt = max(0, raw_s_cnt - len(locked_names))
        if locked_names:
            locked_by_slot[s_name] = locked_names
            locked_notes.append(
                f"Locked socket-bound augment(s) preserved on {item_title} ({s_name}): "
                f"{', '.join(locked_names)} ({len(locked_names)}/{raw_s_cnt} socket(s) "
                "cannot be overwritten)."
            )
        if s_cnt <= 0:
            continue
        if it.get("raw"):
            raw_by_slot[s_name] = str(it["raw"])
        if s_name in armour_slots:
            cat: Literal["armour", "weapon", "shield", "focus", "other"] = "armour"
            armour_socks += s_cnt
        elif s_name in weapon_slots:
            if "shield" in item_type:
                cat = "shield"
                armour_socks += s_cnt
            elif "focus" in item_type:
                cat = "focus"
                armour_socks += s_cnt
            else:
                cat = "weapon"
                weapon_socks += s_cnt
        else:
            continue
        slot_entries.append((s_name, item_title, cat, s_cnt))

    # Default fallback socket budget if PoB2 item metadata had 0 explicit sockets listed
    if not slot_entries and not locked_notes:
        slot_entries = [
            ("Body Armour", "Body Armour (2 sockets)", "armour", 2),
            ("Helmet", "Helmet (1 socket)", "armour", 1),
            ("Gloves", "Gloves (1 socket)", "armour", 1),
            ("Boots", "Boots (1 socket)", "armour", 1),
            ("Weapon 1", "Weapon 1 (2 sockets)", "weapon", 2),
        ]
        armour_socks = 5
        weapon_socks = 2

    res_deficits = {
        **{rn.lower(): gap for rn, (_, gap) in _elemental_resistances(stats).items()},
        "chaos": (0.0 if stats.chaos_immune else round(max(0.0, 60.0 - stats.chaos_resist), 1)),
    }

    cn = get_game_realm() == GameRealm.CN
    if cn and max_budget_exalted is not None:
        require_international("Rune budget pricing")
    offline_prices = offline_prices or cn
    price_cache: dict[str, float | None] = {}
    econ = None if offline_prices else self._economy_service
    if not offline_prices and econ is None:
        try:
            from poe2brain.trade.economy import EconomyService

            self._economy_service = EconomyService(client=self.http_client)
            econ = self._economy_service
        except Exception:
            econ = None

    def _quote_ex(aug_name: str) -> float | None:
        if aug_name in price_cache:
            return price_cache[aug_name]
        val: float | None = None
        if econ is not None:
            try:
                q = econ.get_price(aug_name, league=league)
                if q is not None and q.exalted > 0:
                    val = round(float(q.exalted), 2)
            except Exception:
                val = None
        price_cache[aug_name] = val
        return val

    def _aug_slot_mod(aug_name: str, slot_keys: tuple[str, ...], fallback: str) -> tuple[str, bool]:
        eff_map, overw = _lookup_aug(aug_name)
        for sk in slot_keys:
            vals = eff_map.get(sk)
            if vals:
                line = vals[0] if isinstance(vals, list) else str(vals)
                return str(line), overw
        return fallback, overw

    # Allocate Armour sockets: 1) cap Fire/Cold/Lightning -> 2) Chaos -> 3) objective
    remaining_deficits = dict(res_deficits)
    recs: list[RuneSocketRecommendation] = []
    custom_mod_lines: list[str] = []
    running_cost = 0.0
    notes: list[str] = list(locked_notes)

    # SQLite-verified Patch 0.5.5 Armour resistance runes (+18% single ele, +13% chaos)
    ele_rune_specs = [
        ("fire", "Greater Desert Rune", 18.0, "+18% to Fire Resistance"),
        ("cold", "Greater Glacial Rune", 18.0, "+18% to Cold Resistance"),
        ("lightning", "Greater Storm Rune", 18.0, "+18% to Lightning Resistance"),
    ]
    is_es_heavy = stats.energy_shield > stats.life * 1.1
    is_caster = any(
        k in " ".join(stats.active_skills).lower()
        for k in ("spark", "comet", "arc", "ball", "orb", "nova", "curse", "totem", "minion")
    )

    def _can_afford(unit_ex: float | None) -> bool:
        if max_budget_exalted is None or unit_ex is None:
            return True
        return (running_cost + unit_ex) <= max_budget_exalted

    for s_name, item_title, cat, s_cnt in slot_entries:
        free_socks = s_cnt
        slot_allocs: dict[tuple[str, str, str], int] = {}

        if cat in ("armour", "shield", "focus"):
            # Priority 1: Cap Elemental Resistances
            for res_key, r_name, gain_pct, fallback_line in ele_rune_specs:
                while free_socks > 0 and remaining_deficits[res_key] > 0:
                    u_cost = _quote_ex(r_name)
                    if not _can_afford(u_cost):
                        break
                    mod_line, _ = _aug_slot_mod(r_name, ("Armour",), fallback_line)
                    slot_allocs[(r_name, mod_line, f"Cap {res_key.title()} Resistance")] = (
                        slot_allocs.get((r_name, mod_line, f"Cap {res_key.title()} Resistance"), 0)
                        + 1
                    )
                    remaining_deficits[res_key] = max(0.0, remaining_deficits[res_key] - gain_pct)
                    custom_mod_lines.append(mod_line)
                    if u_cost is not None:
                        running_cost += u_cost
                    free_socks -= 1

            # Priority 2: Chaos Resistance (+13% Soul Core of Tacati, unless CI)
            while free_socks > 0 and remaining_deficits["chaos"] >= 10.0:
                r_name = "Soul Core of Tacati"
                u_cost = _quote_ex(r_name)
                if not _can_afford(u_cost):
                    break
                mod_line, _ = _aug_slot_mod(r_name, ("Armour",), "+13% to Chaos Resistance")
                slot_allocs[(r_name, mod_line, "Mitigate Chaos 2x ES / Poison hits")] = (
                    slot_allocs.get((r_name, mod_line, "Mitigate Chaos 2x ES / Poison hits"), 0) + 1
                )
                remaining_deficits["chaos"] = max(0.0, remaining_deficits["chaos"] - 13.0)
                custom_mod_lines.append(mod_line)
                if u_cost is not None:
                    running_cost += u_cost
                free_socks -= 1

            # Priority 3: Fill remaining Armour sockets by objective (0.5.5 slot effects)
            while free_socks > 0:
                if objective == "rarity" and s_name == "Gloves":
                    r_name = "Soul Core of Azcapa"
                    mod_line, _ = _aug_slot_mod(
                        r_name,
                        ("Gloves",),
                        "10% increased Quantity of Gold Dropped by Slain Enemies",
                    )
                    purpose = "Scale Gloves Gold / farm utility"
                elif objective == "dps" and s_name == "Helmet" and is_caster:
                    r_name = "Soul Core of Zalatl"
                    mod_line, _ = _aug_slot_mod(r_name, ("Helmet",), "5% increased maximum Mana")
                    purpose = "Scale Caster / Archmage Max Mana"
                elif is_es_heavy:
                    r_name = "Greater Iron Rune"
                    mod_line, _ = _aug_slot_mod(
                        r_name, ("Armour",), "18% increased Armour, Evasion and Energy Shield"
                    )
                    purpose = "Scale global Energy Shield / Defences"
                else:
                    r_name = "Greater Body Rune"
                    mod_line, _ = _aug_slot_mod(r_name, ("Armour",), "+60 to maximum Life")
                    purpose = "Scale Maximum Life EHP"
                u_cost = _quote_ex(r_name)
                if not _can_afford(u_cost):
                    r_name = "Greater Body Rune" if not is_es_heavy else "Greater Iron Rune"
                    mod_line, _ = _aug_slot_mod(
                        r_name,
                        ("Armour",),
                        "+60 to maximum Life"
                        if not is_es_heavy
                        else "18% increased Armour, Evasion and Energy Shield",
                    )
                    u_cost = _quote_ex(r_name)
                slot_allocs[(r_name, mod_line, purpose)] = (
                    slot_allocs.get((r_name, mod_line, purpose), 0) + 1
                )
                custom_mod_lines.append(mod_line)
                if u_cost is not None:
                    running_cost += u_cost
                free_socks -= 1

        elif cat == "weapon":
            is_wand_or_staff = (
                any(k in item_title.lower() for k in ("wand", "staff", "sceptre")) or is_caster
            )
            while free_socks > 0:
                if (objective == "spirit" or stats.spirit_unreserved < 0) and not is_wand_or_staff:
                    r_name = "Soul Core of Azcapa"
                    mod_line, _ = _aug_slot_mod(r_name, ("Martial Weapon",), "+15 to Spirit")
                    purpose = "Add Martial Weapon Spirit headroom"
                elif is_wand_or_staff:
                    r_name = "Greater Iron Rune"
                    mod_line, _ = _aug_slot_mod(
                        r_name, ("Wand or Staff",), "30% increased Spell Damage"
                    )
                    purpose = "Scale Wand/Staff Spell Damage"
                else:
                    r_name = "Greater Iron Rune"
                    mod_line, _ = _aug_slot_mod(
                        r_name, ("Martial Weapon",), "18% increased Physical Damage"
                    )
                    purpose = "Scale Martial Weapon Physical DPS"
                u_cost = _quote_ex(r_name)
                slot_allocs[(r_name, mod_line, purpose)] = (
                    slot_allocs.get((r_name, mod_line, purpose), 0) + 1
                )
                custom_mod_lines.append(mod_line)
                if u_cost is not None:
                    running_cost += u_cost
                free_socks -= 1

        for (r_name, mod_line, purpose), cnt in slot_allocs.items():
            u_cost = _quote_ex(r_name)
            _, overwritable = _aug_slot_mod(
                r_name, ("Armour", "Martial Weapon", "Wand or Staff"), mod_line
            )
            recs.append(
                RuneSocketRecommendation(
                    equipment_slot=s_name,
                    item_name=item_title,
                    socket_category=cat,
                    sockets_allocated=cnt,
                    augment_name=r_name,
                    effect_summary=mod_line,
                    purpose=purpose,
                    unit_cost_exalted=u_cost,
                    total_cost_exalted=round(u_cost * cnt, 2) if u_cost is not None else None,
                    can_overwrite_in_socket=overwritable,
                )
            )

    # Verify exact NET DPS/EHP/Resist outcome inside PoB2 by replacing overwriteable
    # Rune lines on equipped gear (preserving locked Socket-bound runes).
    dps_delta = 0.0
    ehp_delta = 0.0
    res_after = {
        "fire": round(stats.fire_resist, 1),
        "cold": round(stats.cold_resist, 1),
        "lightning": round(stats.lightning_resist, 1),
        "chaos": round(stats.chaos_resist, 1),
    }
    new_runes_by_slot: dict[str, list[str]] = {}
    for rec in recs:
        new_runes_by_slot.setdefault(rec.equipment_slot, []).extend(
            [rec.augment_name] * rec.sockets_allocated
        )
    rewrite_fn = getattr(
        sys.modules.get("poe2brain.pob.service"),
        "_rewrite_item_runes",
        _rewrite_item_runes,
    )
    modified_equip = {
        s_nm: rewrite_fn(raw_by_slot[s_nm], locked_by_slot.get(s_nm, []), r_names)
        for s_nm, r_names in new_runes_by_slot.items()
        if s_nm in raw_by_slot
    }
    fallback_cfg = (
        {
            "customMods": "\n".join(
                "18% increased Global Defences"
                if "increased Armour, Evasion and Energy Shield" in ln
                else ln
                for ln in custom_mod_lines
            )
        }
        if not modified_equip and custom_mod_lines
        else None
    )
    if modified_equip or fallback_cfg:
        try:
            with self._scratch_slot(slot, prefix="runes", restore_slot=slot) as rune_slot:
                for equipment_slot, item_text in modified_equip.items():
                    self.bridge.call(
                        "equip_item",
                        {
                            "slot": rune_slot,
                            "targetSlot": equipment_slot,
                            "itemText": item_text,
                        },
                    )
                if fallback_cfg:
                    self.bridge.call("set_config", {"slot": rune_slot, "values": fallback_cfg})
                after = self.get_stats(slot=rune_slot)
            dps_delta = after.effective_dps - stats.effective_dps
            ehp_delta = after.total_ehp - stats.total_ehp
            res_after = {
                "fire": round(after.fire_resist, 1),
                "cold": round(after.cold_resist, 1),
                "lightning": round(after.lightning_resist, 1),
                "chaos": round(after.chaos_resist, 1),
            }
        except Exception as exc:
            notes.append(f"PoB2 delta verification skipped: {exc}")

    if any(v > 0 for v in remaining_deficits.values()):
        uncapped = ", ".join(
            f"{k.title()} (-{v:.0f}%)" for k, v in remaining_deficits.items() if v > 0
        )
        notes.append(
            f"Remaining resist gaps after socket cap ({uncapped}): add 1 Ring/Boots resist "
            "roll or Artificer's Orb sockets on un-socketed gear."
        )
    notes.append(
        "In PoE2 0.5.5, standard Runes & Soul Cores can be freely overwritten in sockets; "
        "Masterwork / Bonded runes require Shaman Bonded or Verisium Anvil planning."
    )

    priced_recs = [r for r in recs if r.total_cost_exalted is not None]
    est_total_cost: float | None = (
        round(running_cost, 2) if (recs and len(priced_recs) == len(recs)) else None
    )
    if recs and est_total_cost is None:
        notes.append(
            "Rune cost estimate unavailable (offline mode or unquoted augments; omitted rather "
            "than defaulting missing prices to 0.0)."
        )

    if cn:
        notes.append("国服符文价格未接入；推荐基于本地 PoB2 配装。")
    return RuneOptimizationReport(
        slot_name=slot,
        objective=objective,
        league=None if cn else league,
        total_available_sockets=armour_socks + weapon_socks,
        armour_sockets=armour_socks,
        weapon_sockets=weapon_socks,
        resist_deficits_before=res_deficits,
        recommendations=recs,
        estimated_total_cost_exalted=est_total_cost,
        pob_verified_dps_delta=round(dps_delta, 2),
        pob_verified_ehp_delta=round(ehp_delta, 2),
        pob_verified_resists_after=res_after,
        notes=notes,
    )
