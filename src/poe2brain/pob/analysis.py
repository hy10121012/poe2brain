# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from poe2brain.models.builds import (
    CalcBreakdownReport,
    CalcModProvenanceRow,
    CalcSourceTotal,
    CalcStatMatch,
    RadiusJewelCandidate,
    RadiusJewelRankingReport,
    SupportGemCandidate,
    SupportGemRankingReport,
)

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


def explain_calc(
    self: BuildService,
    query: str,
    *,
    slot: str = "main",
    skill_group: int | None = None,
    max_mods: int = 40,
) -> CalcBreakdownReport:
    """Return full PoB2 calculation breakdown & modifier provenance (`BASE`/`INC`/`MORE`/`FLAG`)
    for any stat or damage/defense mechanic on `slot`.
    """
    params: dict[str, Any] = {
        "slot": slot,
        "query": query,
        "limit": max_mods,
    }
    if skill_group is not None:
        params["skillGroup"] = int(skill_group)

    res = self.bridge.call("calc_breakdown", params)
    breakdown_by_key: dict[str, Mapping[str, Any]] = {
        str(fb.get("key")): fb
        for fb in (res.get("formulaBreakdowns") or [])
        if isinstance(fb, Mapping) and fb.get("key")
    }
    matched_map: dict[str, CalcStatMatch] = {}
    for mo in res.get("matchedOutputs") or []:
        if not isinstance(mo, Mapping) or not mo.get("key"):
            continue
        k = str(mo["key"])
        fb = breakdown_by_key.get(k, {})
        matched_map[k] = CalcStatMatch(
            key=k,
            value=mo.get("value"),
            lines=[str(ln) for ln in (fb.get("lines") or [])],
            slots=[dict(s) for s in (fb.get("slots") or []) if isinstance(s, Mapping)],
            reservations=[
                dict(r) for r in (fb.get("reservations") or []) if isinstance(r, Mapping)
            ],
        )
    for k, fb in breakdown_by_key.items():
        if k not in matched_map:
            matched_map[k] = CalcStatMatch(
                key=k,
                value=fb.get("outputValue"),
                lines=[str(ln) for ln in (fb.get("lines") or [])],
                slots=[dict(s) for s in (fb.get("slots") or []) if isinstance(s, Mapping)],
                reservations=[
                    dict(r) for r in (fb.get("reservations") or []) if isinstance(r, Mapping)
                ],
            )

    src_totals: list[CalcSourceTotal] = []
    raw_src_totals = res.get("sourceTotals")
    if isinstance(raw_src_totals, Mapping):
        for s_type, bucket in sorted(raw_src_totals.items()):
            if not isinstance(bucket, Mapping):
                continue
            src_totals.append(
                CalcSourceTotal(
                    source_type=str(s_type),
                    base_total=round(float(bucket.get("BASE") or 0.0), 4),
                    inc_total=round(float(bucket.get("INC") or 0.0), 2),
                    more_pct=round(float(bucket.get("MORE_PCT") or 0.0), 2),
                    mod_count=int(bucket.get("count") or 0),
                )
            )

    mods = [
        CalcModProvenanceRow(
            stat_name=str(row.get("statName") or ""),
            mod_type=str(row.get("modType") or "BASE"),
            value=row.get("value"),
            source_type=str(row.get("sourceType") or "Other"),
            source_label=str(row.get("sourceLabel") or ""),
            flags=str(row.get("flags") or ""),
        )
        for row in (res.get("modifiers") or [])
        if isinstance(row, Mapping)
    ]
    return CalcBreakdownReport(
        slot=str(res.get("slot") or slot),
        query=str(res.get("query") or query),
        skill_group=int(res.get("skillGroup") or 1),
        active_skill_name=str(res.get("activeSkillName") or "None"),
        matched_stats=list(matched_map.values()),
        modifier_count_total=int(res.get("modifierCountTotal") or len(mods)),
        source_totals=src_totals,
        modifiers=mods,
        warnings=[str(w) for w in (res.get("warnings") or [])],
    )


def rank_support_gems(
    self: BuildService,
    *,
    slot: str = "main",
    group_index: int | None = None,
    replace_gem_slot: int | None = None,
    replace_gem: str | None = None,
    best_swap: bool = False,
    dewater: bool = False,
    max_tier: int | None = None,
    include_lineage: bool = True,
    exclude_lineage_conflicts: bool = False,
    top_n: int = 15,
) -> SupportGemRankingReport:
    """Rank every compatible PoE2 0.5.5 Support Gem (Tier I-III + Lineage) for `group_index`,
    returning DPS/EHP deltas alongside Mana sustain, Spirit reservation, and Lineage conflicts.
    """
    params: dict[str, Any] = {
        "slot": slot,
        "includeLineage": include_lineage,
        "excludeLineageConflicts": exclude_lineage_conflicts,
        "bestSwap": best_swap,
        "rankByDps": True,
        "topN": top_n,
    }
    if group_index is not None:
        params["groupIndex"] = int(group_index)
    if replace_gem_slot is not None:
        params["gemSlot"] = int(replace_gem_slot)
    if replace_gem:
        params["replaceGem"] = str(replace_gem)
    if max_tier is not None:
        params["maxTier"] = int(max_tier)

    timeout_s = max(self.bridge.request_timeout, 120.0)
    if dewater:
        with self._scratch_slot(
            slot, prefix="supp_dewater", dewater=True, restore_slot=slot
        ) as dewater_slot:
            params["slot"] = dewater_slot
            res = self.bridge.call("list_valid_supports", params, timeout=timeout_s)
    else:
        res = self.bridge.call("list_valid_supports", params, timeout=timeout_s)

    cands: list[SupportGemCandidate] = []
    for row in res.get("supports") or []:
        if not isinstance(row, Mapping):
            continue
        tier_val = row.get("supportTier")
        sp_before = int(row.get("spiritUnreservedBefore") or 0)
        cands.append(
            SupportGemCandidate(
                gem_id=str(row.get("gemId") or ""),
                name=str(row.get("name") or ""),
                gem_family=str(row["gemFamily"]) if row.get("gemFamily") else None,
                support_tier=int(tier_val) if isinstance(tier_val, (int, float)) else None,
                is_lineage=bool(row.get("isLineage")),
                lineage_conflict_skill=(
                    str(row["lineageConflictSkill"]) if row.get("lineageConflictSkill") else None
                ),
                replaces_gem=str(row["replacesGem"]) if row.get("replacesGem") else None,
                already_socketed=bool(row.get("alreadySocketed")),
                dps_before=float(row.get("dpsBefore") or 0.0),
                dps_after=float(row.get("dpsAfter") or 0.0),
                dps_delta=float(row.get("dpsDelta") or 0.0),
                dps_pct=float(row.get("dpsPct") or 0.0),
                ehp_delta=float(row.get("ehpDelta") or 0.0),
                mana_cost_before=float(row.get("manaCostBefore") or 0.0),
                mana_cost_after=float(row.get("manaCostAfter") or 0.0),
                mana_sustainable_after=bool(row.get("manaSustainableAfter", True)),
                spirit_unreserved_before=sp_before,
                spirit_unreserved_after=int(row.get("spiritUnreservedAfter") or 0),
                spirit_already_overflowing=bool(row.get("spiritAlreadyOverflowing", sp_before < 0)),
                spirit_overflow=bool(row.get("spiritOverflow")),
                attributes_met_after=bool(row.get("attributesMetAfter", True)),
            )
        )
    current_supports = [
        str(g.get("name"))
        for g in (res.get("socketedGems") or [])
        if isinstance(g, Mapping) and g.get("isSupport") and g.get("name")
    ]
    supports_full = bool(res.get("supportsFull", len(current_supports) >= 5))
    hypothetical_extra = bool(
        res.get(
            "hypotheticalExtraSocket",
            supports_full and replace_gem_slot is None and not replace_gem and not best_swap,
        )
    )
    return SupportGemRankingReport(
        slot=slot,
        group_index=int(res.get("groupIndex") or (group_index or 1)),
        replace_gem_slot=(
            int(res["replacedSupportSlot"])
            if isinstance(res.get("replacedSupportSlot"), (int, float))
            else replace_gem_slot
        ),
        active_skill_label=str(res.get("activeSkillName") or ""),
        current_supports=current_supports,
        max_support_sockets=5,
        supports_full=supports_full,
        hypothetical_extra_socket=hypothetical_extra,
        best_swap=best_swap,
        dewatered=dewater,
        max_tier=max_tier,
        include_lineage=include_lineage,
        total_valid=int(res.get("totalValid") or res.get("count") or len(cands)),
        candidates=cands,
        warnings=[str(w) for w in (res.get("warnings") or [])],
    )


def rank_radius_jewels(
    self: BuildService,
    jewel_name: str = "Controlled Metamorphosis",
    *,
    slot: str = "main",
    stat: str = "FullDPS",
    max_path_dist: int = 10,
    top_n: int = 10,
) -> RadiusJewelRankingReport:
    """Rank every Passive Tree jewel socket x radius ring for a PoE2 radius jewel
    (`Controlled Metamorphosis` or `Against the Darkness`).
    """
    from poe2brain.knowledge.zh_aliases import translate_zh_query

    resolved_jewel = translate_zh_query(jewel_name.strip())
    j_low = resolved_jewel.lower()
    if j_low in ("from nothing", "prism of belief"):
        raise ValueError(
            f"{resolved_jewel!r} depends on its rolled keystone or +Skill modifier. "
            "Paste the exact jewel item text (Ctrl+C) into `poe2_pob_eval_item` "
            "(or `poe2 pob eval-item --equip-slot 'Jewel 1' --item-text ...`) to measure it "
            "in PoB2, or inspect its mechanics via `poe2_inspect_unique`."
        )
    res = self.bridge.call(
        "rank_radius_jewel_sockets",
        {
            "slot": slot,
            "jewelName": resolved_jewel,
            "stat": stat,
            "maxPathDist": max_path_dist,
            "topN": top_n,
        },
        timeout=max(self.bridge.request_timeout, 120.0),
    )
    cands: list[RadiusJewelCandidate] = []
    for idx, row in enumerate(res.get("candidates") or [], start=1):
        if not isinstance(row, Mapping):
            continue
        cands.append(
            RadiusJewelCandidate(
                rank=idx,
                jewel_name=str(row.get("jewelName") or jewel_name),
                socket_node_id=int(row.get("socketNodeId") or 0),
                socket_name=str(row.get("socketName") or "Jewel Socket"),
                socket_allocated=bool(row.get("socketAllocated")),
                socket_path_dist=int(row.get("socketPathDist") or 0),
                ring_index=int(row.get("ringIndex") or 1),
                ring_label=str(row.get("ringLabel") or ""),
                allocated_notables_in_radius=int(row.get("allocatedNotablesInRadius") or 0),
                allocated_smalls_in_radius=int(row.get("allocatedSmallsInRadius") or 0),
                ring_notables=[str(n) for n in (row.get("ringNotables") or [])],
                nearby_unallocated_notables=[
                    str(n) for n in (row.get("nearbyUnallocatedNotables") or [])
                ],
                total_points_spent=int(row.get("totalPointsSpent") or 1),
                normal_points_saved=int(row.get("normalPointsSaved") or 0),
                stat=str(row.get("stat") or stat),
                before=float(row.get("before") or 0.0),
                after=float(row.get("after") or 0.0),
                delta=float(row.get("delta") or 0.0),
                pct=float(row.get("pct") or 0.0),
                per_point_delta=float(row.get("perPointDelta") or 0.0),
                per_point_pct=float(row.get("perPointPct") or 0.0),
            )
        )
    return RadiusJewelRankingReport(
        slot=str(res.get("slot") or slot),
        jewel_name=str(res.get("jewelName") or jewel_name),
        stat=str(res.get("stat") or stat),
        base_value=float(res.get("baseValue") or 0.0),
        measurement="example_jewel_swap" if res.get("sampleRolls") else "passive_allocation",
        sample_rolls=res.get("sampleRolls") or [],
        candidates=cands,
    )
