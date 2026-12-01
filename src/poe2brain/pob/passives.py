# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import quote as url_quote

from pydantic import Field

from poe2brain.config import (
    DEFAULT_LEAGUE,
    GGG_TRADE2_WEB_BASE_URL,
    require_international,
)
from poe2brain.models.builds import (
    GoldRespecEstimate,
    MegalomaniacCombo,
    MegalomaniacSearchReport,
)
from poe2brain.models.common import Poe2Model

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


# Exact PoE2 Patch 0.5.5 GoldRespecPrices.dat (Levels 1..100) from PoB2 v0.23.1 Data/Misc.lua.
GOLD_RESPEC_PRICES_0_5_5: tuple[int, ...] = (
    15,
    19,
    25,
    31,
    39,
    46,
    60,
    73,
    85,
    98,
    113,
    128,
    145,
    163,
    182,
    211,
    225,
    241,
    257,
    273,
    290,
    308,
    326,
    344,
    364,
    384,
    404,
    425,
    447,
    470,
    493,
    517,
    542,
    567,
    593,
    620,
    648,
    676,
    706,
    736,
    767,
    799,
    832,
    866,
    900,
    936,
    973,
    1010,
    1049,
    1089,
    1130,
    1172,
    1215,
    1259,
    1304,
    1351,
    1399,
    1448,
    1498,
    1550,
    1603,
    1657,
    1713,
    1770,
    1829,
    1889,
    1950,
    2014,
    2078,
    2145,
    2213,
    2282,
    2354,
    2427,
    2502,
    2578,
    2657,
    2737,
    2820,
    2904,
    3089,
    3281,
    3480,
    3686,
    3899,
    4120,
    4349,
    4585,
    4829,
    5081,
    5509,
    5952,
    6412,
    6889,
    7383,
    7895,
    8425,
    8974,
    9542,
    10129,
)

ASCENDANCY_RESPEC_MULTIPLIER_0_5_5: int = 5
ATLAS_PASSIVE_RESPEC_GOLD_0_5_5: int = 5000

AnointSsfTier = Literal["farmable_delirium", "concentrated_high_tier", "endgame_simulacrum"]

LIQUID_EMOTION_BY_RECIPE_TOKEN: dict[str, tuple[str, AnointSsfTier]] = {
    "Ire": ("Diluted Liquid Ire", "farmable_delirium"),
    "Guilt": ("Diluted Liquid Guilt", "farmable_delirium"),
    "Greed": ("Diluted Liquid Greed", "farmable_delirium"),
    "Paranoia": ("Liquid Paranoia", "farmable_delirium"),
    "Envy": ("Liquid Envy", "farmable_delirium"),
    "Disgust": ("Liquid Disgust", "farmable_delirium"),
    "Despair": ("Liquid Despair", "farmable_delirium"),
    "Fear": ("Concentrated Liquid Fear", "concentrated_high_tier"),
    "Suffering": ("Concentrated Liquid Suffering", "concentrated_high_tier"),
    "Isolation": ("Concentrated Liquid Isolation", "concentrated_high_tier"),
    "Melancholy": ("Potent Liquid Melancholy", "endgame_simulacrum"),
    "Ferocity": ("Potent Liquid Ferocity", "endgame_simulacrum"),
    "Contempt": ("Potent Liquid Contempt", "endgame_simulacrum"),
}


def estimate_poe2_gold_respec(
    level: int,
    *,
    refunded_passives: int = 0,
    refunded_ascendancy: int = 0,
    allocated_new: int = 0,
) -> GoldRespecEstimate:
    """Compute exact PoE2 Patch 0.5.5 Gold respec cost (Orbs of Regret do not exist in PoE2)."""
    clamped_lvl = max(1, min(100, int(level)))
    per_passive = GOLD_RESPEC_PRICES_0_5_5[clamped_lvl - 1]
    per_asc = per_passive * ASCENDANCY_RESPEC_MULTIPLIER_0_5_5
    ref_p = max(0, int(refunded_passives))
    ref_a = max(0, int(refunded_ascendancy))
    alloc_n = max(0, int(allocated_new))
    total_gold = ref_p * per_passive + ref_a * per_asc
    note = (
        f"Level {clamped_lvl}: {per_passive:,} Gold/passive refund, "
        f"{per_asc:,} Gold/Ascendancy refund (5x); allocating unspent points costs 0 Gold "
        "(Orbs of Regret do not exist in PoE2 0.5.5)."
    )
    return GoldRespecEstimate(
        character_level=clamped_lvl,
        gold_per_passive_point=per_passive,
        gold_per_ascendancy_point=per_asc,
        refunded_passive_points=ref_p,
        refunded_ascendancy_points=ref_a,
        allocated_new_points=alloc_n,
        total_gold_cost=total_gold,
        atlas_respec_gold_per_point=ATLAS_PASSIVE_RESPEC_GOLD_0_5_5,
        note=note,
    )


def _resolve_anoint_emotions(
    raw_recipe: Sequence[Any] | None,
) -> tuple[list[str], AnointSsfTier | None]:
    if not raw_recipe:
        return [], None
    emotions: list[str] = []
    tier_rank = 0
    rank_to_tier: dict[int, AnointSsfTier] = {
        1: "farmable_delirium",
        2: "concentrated_high_tier",
        3: "endgame_simulacrum",
    }
    tier_to_rank: dict[AnointSsfTier, int] = {
        "farmable_delirium": 1,
        "concentrated_high_tier": 2,
        "endgame_simulacrum": 3,
    }
    for tok in raw_recipe:
        key = str(tok).strip()
        if not key:
            continue
        mapped = LIQUID_EMOTION_BY_RECIPE_TOKEN.get(key)
        if mapped is not None:
            emotions.append(mapped[0])
            tier_rank = max(tier_rank, tier_to_rank[mapped[1]])
        else:
            emotions.append(key if "Liquid" in key else f"Liquid {key}")
            tier_rank = max(tier_rank, 1)
    return emotions, rank_to_tier.get(tier_rank)


class PassiveNodeUpgrade(Poe2Model):
    node_id: int
    string_id: str | None = None
    name: str
    node_type: str = "Notable"
    stats: list[str] = Field(default_factory=list)
    path_dist: int | None = None
    path_node_ids: list[int] = Field(default_factory=list)
    single_node_delta: float = 0.0
    single_node_pct: float = 0.0
    full_path_delta: float = 0.0
    full_path_pct: float = 0.0
    per_point_delta: float = 0.0
    per_point_pct: float = 0.0
    anoint_emotions: list[str] = Field(default_factory=list)
    ssf_anoint_tier: AnointSsfTier | None = None
    respec_gold_if_swapped: int | None = None


class PassiveTreeSearchReport(Poe2Model):
    slot: str = "main"
    query: str
    resolved_query: str
    matches: list[PassiveNodeUpgrade] = Field(default_factory=list)
    planned_notables: list[str] = Field(default_factory=list)
    planned_path_node_ids: list[int] = Field(default_factory=list)
    points_used: int = 0
    dps_delta: float = 0.0
    ehp_delta: float = 0.0




def rank_passive_upgrades(
    self: BuildService,
    slot: str = "main",
    *,
    mode: Literal["perPoint", "total", "anoint"] = "perPoint",
    stat: str = "FullDPS",
    max_path_dist: int = 8,
    top_n: int = 15,
    include_keystones: bool = False,
) -> list[PassiveNodeUpgrade]:
    res = self.bridge.call(
        "rank_passive_notables",
        {
            "slot": slot,
            "sortBy": mode,
            "stat": stat,
            "maxPathDist": max_path_dist,
            "topN": top_n,
            "includeKeystones": include_keystones,
        },
        timeout=max(self.bridge.request_timeout, 120.0),
    )
    cur_level = self.get_stats(slot=slot).level
    gold_per_pt = estimate_poe2_gold_respec(cur_level).gold_per_passive_point
    out: list[PassiveNodeUpgrade] = []
    for row in res.get("notables") or []:
        if not isinstance(row, Mapping):
            continue
        p_dist = int(row["pathDist"]) if isinstance(row.get("pathDist"), int) else None
        emotions, ssf_tier = _resolve_anoint_emotions(row.get("recipe"))
        respec_swap_gold = (
            (p_dist * gold_per_pt) if (mode != "anoint" and p_dist is not None) else None
        )
        out.append(
            PassiveNodeUpgrade(
                node_id=int(row["nodeId"]),
                string_id=str(row["stringId"]) if row.get("stringId") else None,
                name=str(row.get("name") or ""),
                node_type=str(row.get("type") or "Notable"),
                stats=[str(s) for s in (row.get("stats") or [])],
                path_dist=p_dist,
                path_node_ids=[int(pid) for pid in (row.get("pathNodeIds") or [])],
                single_node_delta=float(row.get("singleNodeDelta") or 0.0),
                single_node_pct=float(row.get("singleNodePct") or 0.0),
                full_path_delta=float(row.get("fullPathDelta") or 0.0),
                full_path_pct=float(row.get("fullPathPct") or 0.0),
                per_point_delta=float(row.get("perPointDelta") or 0.0),
                per_point_pct=float(row.get("perPointPct") or 0.0),
                anoint_emotions=emotions,
                ssf_anoint_tier=ssf_tier,
                respec_gold_if_swapped=respec_swap_gold,
            )
        )
    return out


def search_passive_tree(
    self: BuildService,
    query: str,
    *,
    slot: str = "main",
    max_path_dist: int = 30,
    top_n: int = 12,
    budget_points: int = 0,
) -> PassiveTreeSearchReport:
    from poe2brain.knowledge.zh_aliases import translate_zh_query

    resolved_q = translate_zh_query(query.strip())
    res = self.bridge.call(
        "search_passive_tree",
        {
            "slot": slot,
            "query": resolved_q,
            "maxPathDist": max_path_dist,
            "topN": top_n,
            "budgetPoints": budget_points,
        },
        timeout=max(self.bridge.request_timeout, 90.0),
    )
    cur_level = self.get_stats(slot=slot).level
    gold_per_pt = estimate_poe2_gold_respec(cur_level).gold_per_passive_point
    matches: list[PassiveNodeUpgrade] = []
    for row in res.get("matches") or []:
        if not isinstance(row, Mapping):
            continue
        p_dist = int(row["pathDist"]) if isinstance(row.get("pathDist"), int) else None
        emotions, ssf_tier = _resolve_anoint_emotions(row.get("recipe"))
        matches.append(
            PassiveNodeUpgrade(
                node_id=int(row["nodeId"]),
                string_id=str(row["stringId"]) if row.get("stringId") else None,
                name=str(row["name"] or ""),
                node_type=str(row.get("type") or "Notable"),
                stats=[str(s) for s in (row.get("stats") or [])],
                path_dist=p_dist,
                path_node_ids=[int(pid) for pid in (row.get("pathNodeIds") or [])],
                single_node_delta=float(row.get("singleNodeDelta") or 0.0),
                single_node_pct=float(row.get("singleNodePct") or 0.0),
                full_path_delta=float(row.get("fullPathDelta") or 0.0),
                full_path_pct=float(row.get("fullPathPct") or 0.0),
                per_point_delta=float(row.get("perPointDelta") or 0.0),
                per_point_pct=float(row.get("perPointPct") or 0.0),
                anoint_emotions=emotions,
                ssf_anoint_tier=ssf_tier,
                respec_gold_if_swapped=(p_dist * gold_per_pt) if p_dist is not None else None,
            )
        )
    return PassiveTreeSearchReport(
        slot=slot,
        query=query,
        resolved_query=resolved_q,
        matches=matches,
        planned_notables=[str(x) for x in (res.get("plannedNotables") or [])],
        planned_path_node_ids=[int(x) for x in (res.get("plannedPathNodeIds") or [])],
        points_used=int(res.get("pointsUsed") or 0),
        dps_delta=round(float(res.get("dpsDelta") or 0.0), 2),
        ehp_delta=round(float(res.get("ehpDelta") or 0.0), 2),
    )


def diff_passive_nodes(
    self: BuildService,
    *,
    add_node_ids: Sequence[int] | None = None,
    remove_node_ids: Sequence[int] | None = None,
    slot: str = "main",
    include_path: bool = False,
    include_dependents: bool = False,
) -> dict[str, Any]:
    return dict(
        self.bridge.call(
            "diff_passive_nodes",
            {
                "slot": slot,
                "addNodeIds": [int(n) for n in (add_node_ids or [])],
                "removeNodeIds": [int(n) for n in (remove_node_ids or [])],
                "includePath": include_path,
                "includeDependents": include_dependents,
            },
        )
    )


def find_megalomaniac_upgrades(
    self: BuildService,
    slot: str = "main",
    *,
    stat: str = "FullDPS",
    top_notables: int = 20,
    top_combos: int = 10,
    min_match_count: int = 2,
    max_exalted: float | None = None,
    securable_only: bool = True,
    league: str = DEFAULT_LEAGUE,
) -> MegalomaniacSearchReport:
    """Rank unallocated Notables for a Megalomaniac Jewel and compile a Trade2 search."""
    from poe2brain.trade.ee2_bundle import get_default_bundle

    require_international("Megalomaniac trade search")
    ranked = self.rank_passive_upgrades(
        slot=slot,
        mode="anoint",
        stat=stat,
        top_n=max(top_notables, 25),
    )
    positive = [n for n in ranked if n.single_node_delta > 0]
    picked = positive[:top_notables]

    # Resolve `Allocates <Notable>` official Trade2 explicit stat IDs
    bundle = get_default_bundle()
    explicit_map = bundle.official_stats_by_domain.get("explicit") or {}
    enchant_map = bundle.official_stats_by_domain.get("enchant") or {}

    stat_filters: list[dict[str, Any]] = []
    top_notable_rows: list[dict[str, Any]] = []
    for n in picked:
        alloc_text = f"Allocates {n.name}"
        stat_ids = explicit_map.get(alloc_text) or enchant_map.get(alloc_text) or []
        stat_id = stat_ids[0] if stat_ids else None
        if stat_id:
            stat_filters.append({"id": stat_id})
        top_notable_rows.append(
            {
                "name": n.name,
                "node_id": n.node_id,
                "single_node_delta": round(n.single_node_delta, 2),
                "single_node_pct": round(n.single_node_pct, 2),
                "stats": n.stats[:3],
                "trade2_stat_id": stat_id,
            }
        )

    pool_for_combos = picked[: min(12, len(picked))]
    combos_2: list[MegalomaniacCombo] = []
    for i in range(len(pool_for_combos)):
        for j in range(i + 1, len(pool_for_combos)):
            a, b = pool_for_combos[i], pool_for_combos[j]
            combos_2.append(
                MegalomaniacCombo(
                    notables=[a.name, b.name],
                    combined_delta=round(a.single_node_delta + b.single_node_delta, 2),
                    combined_pct=round(a.single_node_pct + b.single_node_pct, 2),
                    note="Additive estimate of two independent unallocated Notables.",
                )
            )
    combos_2.sort(key=lambda c: c.combined_delta, reverse=True)

    combos_3: list[MegalomaniacCombo] = []
    top_triple = picked[: min(8, len(picked))]
    for i in range(len(top_triple)):
        for j in range(i + 1, len(top_triple)):
            for k in range(j + 1, len(top_triple)):
                a, b, c = top_triple[i], top_triple[j], top_triple[k]
                combos_3.append(
                    MegalomaniacCombo(
                        notables=[a.name, b.name, c.name],
                        combined_delta=round(
                            a.single_node_delta + b.single_node_delta + c.single_node_delta, 2
                        ),
                        combined_pct=round(
                            a.single_node_pct + b.single_node_pct + c.single_node_pct, 2
                        ),
                        note="3-notable chase Megalomaniac combination.",
                    )
                )
    combos_3.sort(key=lambda c: c.combined_delta, reverse=True)

    trade_filters: dict[str, Any] = {}
    if max_exalted is not None and max_exalted > 0:
        trade_filters["trade_filters"] = {
            "filters": {
                "price": {"option": "exalted", "max": int(max_exalted)},
            }
        }
    # Unauth GGG trade2 allows up to 35 filters cleanly in a single `count` group
    capped_filters = stat_filters[:30]
    trade2_query: dict[str, Any] = {
        "query": {
            "status": {"option": "securable" if securable_only else "available"},
            "name": "Megalomaniac",
            "type": "Diamond",
            "stats": (
                [
                    {
                        "type": "count",
                        "value": {"min": max(1, min(min_match_count, len(capped_filters)))},
                        "filters": capped_filters,
                    }
                ]
                if capped_filters
                else []
            ),
            **({"filters": trade_filters} if trade_filters else {}),
        },
        "sort": {"price": "asc"},
    }
    enc_league = url_quote(league, safe="")
    q_encoded = url_quote(json.dumps(trade2_query, separators=(",", ":")), safe="")
    trade_url = f"{GGG_TRADE2_WEB_BASE_URL}/{enc_league}?q={q_encoded}"

    return MegalomaniacSearchReport(
        slot_name=slot,
        stat=stat,
        league=league,
        top_notables=top_notable_rows,
        top_2_notable_combos=combos_2[:top_combos],
        top_3_notable_combos=combos_3[: min(top_combos, 6)],
        matched_trade2_stat_count=len(capped_filters),
        trade2_query=trade2_query,
        trade_url=trade_url,
        usage_note=(
            f"Open trade_url to list live Megalomaniac Diamonds matching at least "
            f"{min_match_count} of your build's top {len(capped_filters)} unallocated "
            f"{stat} Notables; paste promising hits into `poe2 pob eval-item --equip-slot "
            '"Jewel 1"` to verify exact synergistic DPS/EHP.'
        ),
    )
