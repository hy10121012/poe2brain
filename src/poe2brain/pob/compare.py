# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

from poe2brain.models.builds import (
    BuildSlotComparison,
    BuildStats,
    EquipmentSlotDiff,
    SkillGroupDiff,
)
from poe2brain.pob.passives import estimate_poe2_gold_respec

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


def compare_slots(
    self: BuildService,
    slot_a: str,
    slot_b: str,
    *,
    dewater: bool = False,
) -> BuildSlotComparison:
    """Compare two loaded PoB2 slots (e.g. early league vs current) across stats, gear,
    skills/supports, passives/keystones, and exact PoE2 0.5.5 Gold respec cost.
    """
    insp_a = self.inspect_build(slot_a, include_item_raw=True)
    insp_b = self.inspect_build(slot_b, include_item_raw=True)

    stats_a: BuildStats = insp_a["stats"]
    stats_b: BuildStats = insp_b["stats"]
    if dewater:
        stats_a = self.audit_build(slot_a, apply_dewater=False).sustainable_pinnacle_stats
        stats_b = self.audit_build(slot_b, apply_dewater=False).sustainable_pinnacle_stats

    eff_a = stats_a.full_dps if stats_a.full_dps > 0 else stats_a.effective_dps
    eff_b = stats_b.full_dps if stats_b.full_dps > 0 else stats_b.effective_dps
    eff_delta = round(eff_b - eff_a, 2)
    eff_pct = round((eff_delta / eff_a) * 100.0, 2) if eff_a > 0 else (100.0 if eff_b > 0 else 0.0)

    ehp_a = stats_a.total_ehp
    ehp_b = stats_b.total_ehp
    ehp_delta = round(ehp_b - ehp_a, 2)
    ehp_pct = round((ehp_delta / ehp_a) * 100.0, 2) if ehp_a > 0 else (100.0 if ehp_b > 0 else 0.0)

    stat_deltas = {
        "life": round(stats_b.life - stats_a.life, 2),
        "energy_shield": round(stats_b.energy_shield - stats_a.energy_shield, 2),
        "mana": round(stats_b.mana - stats_a.mana, 2),
        "mana_regen": round(stats_b.mana_regen - stats_a.mana_regen, 2),
        "spirit_total": float(stats_b.spirit_total - stats_a.spirit_total),
        "spirit_unreserved": float(stats_b.spirit_unreserved - stats_a.spirit_unreserved),
        "phys_max_hit": round(stats_b.phys_max_hit - stats_a.phys_max_hit, 2),
        "fire_max_hit": round(stats_b.fire_max_hit - stats_a.fire_max_hit, 2),
        "cold_max_hit": round(stats_b.cold_max_hit - stats_a.cold_max_hit, 2),
        "lightning_max_hit": round(stats_b.lightning_max_hit - stats_a.lightning_max_hit, 2),
        "chaos_max_hit": round(stats_b.chaos_max_hit - stats_a.chaos_max_hit, 2),
        "armour": round(stats_b.armour - stats_a.armour, 2),
        "evasion": round(stats_b.evasion - stats_a.evasion, 2),
        "evade_chance": round(stats_b.evade_chance - stats_a.evade_chance, 2),
        "deflect_chance": round(stats_b.deflect_chance - stats_a.deflect_chance, 2),
        "effective_block_chance": round(
            stats_b.effective_block_chance - stats_a.effective_block_chance, 2
        ),
    }

    # Equipment & Unique diffs
    items_a = {
        str(it["slot"]): it for it in insp_a["items"] if isinstance(it, Mapping) and it.get("slot")
    }
    items_b = {
        str(it["slot"]): it for it in insp_b["items"] if isinstance(it, Mapping) and it.get("slot")
    }
    all_eq_slots = list(dict.fromkeys([*items_a.keys(), *items_b.keys()]))

    def _clean_item_title(it: Mapping[str, Any]) -> str:
        raw_nm = str(it.get("title") or it.get("name") or "").strip()
        base_nm = str(it.get("baseName") or "").strip()
        if raw_nm and base_nm and raw_nm.endswith(f", {base_nm}"):
            return raw_nm[: -(len(base_nm) + 2)].strip()
        return raw_nm or base_nm

    def _item_lines(item: Mapping[str, Any]) -> list[str]:
        return [line for line in item["raw"].splitlines() if not line.startswith("Unique ID:")]

    uniques_a = {
        _clean_item_title(it)
        for it in items_a.values()
        if str(it.get("rarity") or "").upper() == "UNIQUE" and _clean_item_title(it)
    }
    uniques_b = {
        _clean_item_title(it)
        for it in items_b.values()
        if str(it.get("rarity") or "").upper() == "UNIQUE" and _clean_item_title(it)
    }
    added_uniques = sorted(uniques_b - uniques_a)
    removed_uniques = sorted(uniques_a - uniques_b)

    equipment_changes: list[EquipmentSlotDiff] = []
    for eq_slot in all_eq_slots:
        ia = items_a.get(eq_slot)
        ib = items_b.get(eq_slot)
        if ia is None and ib is not None:
            equipment_changes.append(
                EquipmentSlotDiff(
                    equipment_slot=eq_slot,
                    after_name=str(ib.get("name") or "") or None,
                    after_base=str(ib.get("baseName") or "") or None,
                    after_rarity=str(ib.get("rarity") or "") or None,
                    change_type="added",
                )
            )
        elif ia is not None and ib is None:
            equipment_changes.append(
                EquipmentSlotDiff(
                    equipment_slot=eq_slot,
                    before_name=str(ia.get("name") or "") or None,
                    before_base=str(ia.get("baseName") or "") or None,
                    before_rarity=str(ia.get("rarity") or "") or None,
                    change_type="removed",
                )
            )
        elif ia is not None and ib is not None:
            sig_a = (ia.get("name"), ia.get("baseName"), ia.get("rarity"))
            sig_b = (ib.get("name"), ib.get("baseName"), ib.get("rarity"))
            change_type: Literal["replaced", "modified", "unchanged"] = "replaced"
            if sig_a == sig_b:
                change_type = "modified" if _item_lines(ia) != _item_lines(ib) else "unchanged"
            equipment_changes.append(
                EquipmentSlotDiff(
                    equipment_slot=eq_slot,
                    before_name=str(ia.get("name") or "") or None,
                    before_base=str(ia.get("baseName") or "") or None,
                    before_rarity=str(ia.get("rarity") or "") or None,
                    after_name=str(ib.get("name") or "") or None,
                    after_base=str(ib.get("baseName") or "") or None,
                    after_rarity=str(ib.get("rarity") or "") or None,
                    change_type=change_type,
                )
            )

    # Skill & Support diffs
    def _index_skill_groups(
        skills_blk: Mapping[str, Any],
    ) -> dict[str, tuple[int | None, set[str]]]:
        out_map: dict[str, tuple[int | None, set[str]]] = {}
        for grp in skills_blk.get("socketGroups") or []:
            if not isinstance(grp, Mapping) or not grp.get("enabled", True):
                continue
            gems = [
                g
                for g in (grp.get("gems") or [])
                if isinstance(g, Mapping) and g.get("enabled", True)
            ]
            act_name = grp.get("mainActiveSkillName")
            act_lvl: int | None = None
            supps: set[str] = set()
            for g in gems:
                g_nm = str(g.get("name") or "").strip()
                if not g_nm:
                    continue
                if g.get("isSupport"):
                    supps.add(g_nm)
                elif act_lvl is None:
                    if not act_name:
                        act_name = g_nm
                    act_lvl = int(g.get("level") or 1)
            if isinstance(act_name, str) and act_name:
                prev = out_map.get(act_name)
                if prev is None:
                    out_map[act_name] = (act_lvl, supps)
                else:
                    out_map[act_name] = (
                        max(act_lvl or 0, prev[0] or 0) or None,
                        prev[1] | supps,
                    )
        return out_map

    sk_a = _index_skill_groups(insp_a["skills"])
    sk_b = _index_skill_groups(insp_b["skills"])
    added_skills = sorted(set(sk_b) - set(sk_a))
    removed_skills = sorted(set(sk_a) - set(sk_b))
    skill_changes: list[SkillGroupDiff] = []
    for sk_nm in dict.fromkeys([*sk_a.keys(), *sk_b.keys()]):
        if sk_nm in sk_b and sk_nm not in sk_a:
            lvl_b, sup_b = sk_b[sk_nm]
            skill_changes.append(
                SkillGroupDiff(
                    active_skill=sk_nm,
                    change_type="added",
                    added_supports=sorted(sup_b),
                    level_after=lvl_b,
                )
            )
        elif sk_nm in sk_a and sk_nm not in sk_b:
            lvl_a, sup_a = sk_a[sk_nm]
            skill_changes.append(
                SkillGroupDiff(
                    active_skill=sk_nm,
                    change_type="removed",
                    removed_supports=sorted(sup_a),
                    level_before=lvl_a,
                )
            )
        else:
            lvl_a, sup_a = sk_a[sk_nm]
            lvl_b, sup_b = sk_b[sk_nm]
            add_s = sorted(sup_b - sup_a)
            rem_s = sorted(sup_a - sup_b)
            changed = bool(add_s or rem_s or lvl_a != lvl_b)
            skill_changes.append(
                SkillGroupDiff(
                    active_skill=sk_nm,
                    change_type="modified" if changed else "unchanged",
                    added_supports=add_s,
                    removed_supports=rem_s,
                    level_before=lvl_a,
                    level_after=lvl_b,
                )
            )

    # Tree / Keystone / Notable / Ascendancy / Gold Respec diff
    tree_a = insp_a["tree"]
    tree_b = insp_b["tree"]
    ks_a = {
        str(n["name"])
        for n in (tree_a.get("keystones") or [])
        if isinstance(n, Mapping) and n.get("name")
    }
    ks_b = {
        str(n["name"])
        for n in (tree_b.get("keystones") or [])
        if isinstance(n, Mapping) and n.get("name")
    }
    not_a = {
        str(n["name"])
        for n in (tree_a.get("notables") or [])
        if isinstance(n, Mapping) and n.get("name")
    }
    not_b = {
        str(n["name"])
        for n in (tree_b.get("notables") or [])
        if isinstance(n, Mapping) and n.get("name")
    }

    asc_map_a = {
        int(n["id"]): str(n.get("name") or "")
        for n in (tree_a.get("ascendancyNodes") or [])
        if isinstance(n, Mapping)
        and isinstance(n.get("id"), int)
        and n.get("type") != "AscendClassStart"
    }
    asc_map_b = {
        int(n["id"]): str(n.get("name") or "")
        for n in (tree_b.get("ascendancyNodes") or [])
        if isinstance(n, Mapping)
        and isinstance(n.get("id"), int)
        and n.get("type") != "AscendClassStart"
    }
    asc_names_a = {nm for nm in asc_map_a.values() if nm}
    asc_names_b = {nm for nm in asc_map_b.values() if nm}

    alloc_ids_a = {int(nid) for nid in (tree_a.get("allocatedNodeIds") or []) if int(nid) < 65536}
    alloc_ids_b = {int(nid) for nid in (tree_b.get("allocatedNodeIds") or []) if int(nid) < 65536}
    removed_ids = alloc_ids_a - alloc_ids_b
    added_ids = alloc_ids_b - alloc_ids_a
    refunded_asc = len(removed_ids & set(asc_map_a.keys()))
    refunded_passives = max(0, len(removed_ids) - refunded_asc)

    respec_est = estimate_poe2_gold_respec(
        max(stats_a.level, stats_b.level),
        refunded_passives=refunded_passives,
        refunded_ascendancy=refunded_asc,
        allocated_new=len(added_ids),
    )

    return BuildSlotComparison(
        slot_a=slot_a,
        slot_b=slot_b,
        dewatered=dewater,
        stats_a=stats_a,
        stats_b=stats_b,
        level_delta=stats_b.level - stats_a.level,
        effective_dps_before=round(eff_a, 2),
        effective_dps_after=round(eff_b, 2),
        effective_dps_delta=eff_delta,
        effective_dps_pct=eff_pct,
        total_ehp_before=round(ehp_a, 2),
        total_ehp_after=round(ehp_b, 2),
        total_ehp_delta=ehp_delta,
        total_ehp_pct=ehp_pct,
        stat_deltas=stat_deltas,
        added_uniques=added_uniques,
        removed_uniques=removed_uniques,
        equipment_changes=equipment_changes,
        added_skills=added_skills,
        removed_skills=removed_skills,
        skill_changes=skill_changes,
        added_keystones=sorted(ks_b - ks_a),
        removed_keystones=sorted(ks_a - ks_b),
        added_notables=sorted(not_b - not_a),
        removed_notables=sorted(not_a - not_b),
        added_ascendancy_nodes=sorted(asc_names_b - asc_names_a),
        removed_ascendancy_nodes=sorted(asc_names_a - asc_names_b),
        passive_nodes_added_count=len(added_ids),
        passive_nodes_removed_count=len(removed_ids),
        respec_estimate=respec_est,
    )
