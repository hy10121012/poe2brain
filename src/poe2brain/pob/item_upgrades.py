# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal

import httpx
from pydantic import Field

from poe2brain.config import (
    DEFAULT_LEAGUE,
)
from poe2brain.models.builds import (
    ItemUpgradeDiff,
    SlotStatWeights,
    StatWeightEntry,
)
from poe2brain.models.common import Poe2Model
from poe2brain.models.trade import TradeListing
from poe2brain.pob.bridge import (
    Pob2BridgeError,
)

if TYPE_CHECKING:
    from poe2brain.pob.service import BuildService


class LiveUpgradeCandidate(Poe2Model):
    rank: int
    listing: TradeListing
    trade_url: str
    upgrade_diff: ItemUpgradeDiff
    raw_full_dps_delta: float | None = None
    raw_total_ehp_delta: float | None = None
    top_off_applied: list[str] = Field(default_factory=list)
    top_off_cost_exalted: float = 0.0
    effective_total_cost_exalted: float | None = None
    dps_gain_per_exalted: float | None = None
    ehp_gain_per_exalted: float | None = None
    warnings: list[str] = Field(default_factory=list)


class LiveSlotUpgradeReport(Poe2Model):
    league: str = DEFAULT_LEAGUE
    build_slot: str = "main"
    equipment_slot: str
    metric: str = "FullDPS"
    max_price_exalted: float | None = None
    securable_only: bool = True
    normalize_craft_topoff: bool = True
    query_id: str | None = None
    trade_url: str | None = None
    total_market_matches: int = 0
    slot_weights: SlotStatWeights
    candidates: list[LiveUpgradeCandidate] = Field(default_factory=list)


def _to_item_upgrade_diff(
    raw: Mapping[str, Any],
    *,
    item_text: str | None = None,
    price_exalted: float | None = None,
) -> ItemUpgradeDiff:
    before = raw.get("before") or {}
    after = raw.get("after") or {}
    delta = raw.get("delta") or {}
    pct = raw.get("pctChange") or {}

    full_before = float(before["EffectiveDPS"])
    full_after = float(after["EffectiveDPS"])
    full_delta = full_after - full_before
    full_pct = float(pct["EffectiveDPS"])

    ehp_delta = float(delta.get("TotalEHP") or 0.0)
    dps_per_ex: float | None = None
    ehp_per_ex: float | None = None
    if price_exalted is not None and price_exalted > 0:
        dps_per_ex = round(full_delta / price_exalted, 4)
        ehp_per_ex = round(ehp_delta / price_exalted, 4)

    cand_info = raw.get("candidate") or {}
    label = raw.get("label") or cand_info.get("name") or raw.get("id")

    return ItemUpgradeDiff(
        equipment_slot=str(raw.get("targetSlot") or "Unknown"),
        candidate_label=str(label) if label else None,
        candidate_item_text=item_text,
        price_exalted=price_exalted,
        full_dps_before=full_before,
        full_dps_after=full_after,
        full_dps_delta=full_delta,
        full_dps_pct=full_pct,
        total_dps_before=float(before.get("TotalDPS") or 0.0),
        total_dps_after=float(after.get("TotalDPS") or 0.0),
        total_dps_pct=float(pct.get("TotalDPS") or 0.0),
        total_ehp_before=float(before.get("TotalEHP") or 0.0),
        total_ehp_after=float(after.get("TotalEHP") or 0.0),
        total_ehp_delta=ehp_delta,
        total_ehp_pct=float(pct.get("TotalEHP") or 0.0),
        life_delta=float(delta.get("Life") or 0.0),
        es_delta=float(delta.get("EnergyShield") or 0.0),
        mana_delta=float(delta.get("Mana") or 0.0),
        spirit_unreserved_delta=int(round(float(delta.get("SpiritUnreserved") or 0.0))),
        phys_max_hit_delta=float(delta.get("PhysicalMaximumHitTaken") or 0.0),
        elemental_max_hit_delta=float(delta.get("ElementalMaximumHitTaken") or 0.0),
        chaos_max_hit_delta=float(delta.get("ChaosMaximumHitTaken") or 0.0),
        resist_deltas={
            "fire": float(delta.get("FireResist") or 0.0),
            "cold": float(delta.get("ColdResist") or 0.0),
            "lightning": float(delta.get("LightningResist") or 0.0),
            "chaos": float(delta.get("ChaosResist") or 0.0),
        },
        dps_per_exalted=dps_per_ex,
        ehp_per_exalted=ehp_per_ex,
    )


def _classify_topoff_slot_profile(
    equipment_slot: str,
    base_type: str,
) -> tuple[int, str | None, str | None]:
    """Return `(max_artificer_sockets, quality_currency, greater_iron_rune_mod_line)`."""
    low_slot = equipment_slot.strip().lower()
    low_base = base_type.strip().lower()

    if any(
        tok in low_slot or tok in low_base
        for tok in ("ring", "amulet", "belt", "quiver", "flask", "charm", "jewel", "sceptre")
    ):
        return 0, None, None

    if "body" in low_slot:
        return 2, "Armourer's Scrap", "18% increased Armour, Evasion and Energy Shield"

    if any(tok in low_slot for tok in ("helmet", "gloves", "boots")) or any(
        tok in low_base for tok in ("shield", "buckler", "focus", "targe", "crest")
    ):
        return 1, "Armourer's Scrap", "18% increased Armour, Evasion and Energy Shield"

    if "quarterstaff" in low_base or any(
        tok in low_base
        for tok in (
            "bow",
            "crossbow",
            "greathammer",
            "greatmace",
            "two hand",
            "maul",
            "greatsword",
            "longsword",
            "greataxe",
            "poleaxe",
        )
    ):
        return 2, "Blacksmith's Whetstone", "18% increased Physical Damage"

    if "staff" in low_base:
        return 2, None, "30% increased Spell Damage"

    if "wand" in low_base:
        return 1, None, "30% increased Spell Damage"

    if "weapon" in low_slot or any(
        tok in low_base
        for tok in ("mace", "spear", "sword", "axe", "dagger", "claw", "flail", "talon")
    ):
        return 1, "Blacksmith's Whetstone", "18% increased Physical Damage"

    return 0, None, None


def _synthesize_topoff_pob_item_text(
    pob_text: str,
    *,
    equipment_slot: str,
    base_type: str,
    corrupted: bool,
) -> tuple[str, list[str], dict[str, int]]:
    """Virtually top off an uncorrupted (or empty-socket corrupted) PoB2 item with
    `Quality: 20` and `Greater Iron Rune` sockets so raw market listings compete fairly
    against pre-qualitied/pre-socketed listings.
    """
    if not pob_text.strip():
        return pob_text, [], {}

    max_sockets, qual_currency, rune_mod_line = _classify_topoff_slot_profile(
        equipment_slot, base_type
    )
    if max_sockets == 0 and qual_currency is None:
        return pob_text, [], {}

    lines = pob_text.splitlines()
    cur_quality = 0
    quality_line_idx: int | None = None
    cur_sockets = 0
    sockets_line_idx: int | None = None
    implicits_line_idx: int | None = None
    implicits_count = 0
    rune_spec_indices: list[int] = []
    rune_mod_count = 0

    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("Quality:"):
            quality_line_idx = idx
            m_q = re.search(r"\d+", stripped)
            if m_q:
                cur_quality = int(m_q.group(0))
        elif stripped.startswith("Sockets:"):
            sockets_line_idx = idx
            cur_sockets = stripped.split(":", 1)[1].count("S")
        elif stripped.startswith("Rune:"):
            rune_spec_indices.append(idx)
        elif stripped.startswith("Implicits:"):
            implicits_line_idx = idx
            m_imp = re.search(r"\d+", stripped)
            if m_imp:
                implicits_count = int(m_imp.group(0))
        elif stripped.startswith("{rune}"):
            rune_mod_count += 1

    existing_filled_runes = max(len(rune_spec_indices), rune_mod_count)
    applied: list[str] = []
    materials: dict[str, int] = {}
    out_lines = list(lines)

    header_insert_idx = (
        implicits_line_idx if implicits_line_idx is not None else min(3, len(out_lines))
    )

    if not corrupted and qual_currency is not None and cur_quality < 20:
        qual_needed = 20 - cur_quality
        if quality_line_idx is not None:
            out_lines[quality_line_idx] = "Quality: 20"
        else:
            out_lines.insert(header_insert_idx, "Quality: 20")
            header_insert_idx += 1
            if sockets_line_idx is not None and sockets_line_idx >= header_insert_idx - 1:
                sockets_line_idx += 1
            if implicits_line_idx is not None:
                implicits_line_idx += 1
            rune_spec_indices = [
                ri + 1 if ri >= header_insert_idx - 1 else ri for ri in rune_spec_indices
            ]
        materials[qual_currency] = qual_needed
        applied.append(f"Quality {cur_quality}% -> 20% ({qual_needed}x {qual_currency})")

    target_sockets = cur_sockets if corrupted else max(cur_sockets, max_sockets)
    artificers_needed = 0 if corrupted else max(0, target_sockets - cur_sockets)
    empty_rune_slots = max(0, target_sockets - existing_filled_runes) if rune_mod_line else 0

    if artificers_needed > 0:
        materials["Artificer's Orb"] = artificers_needed
        applied.append(f"+{artificers_needed}x Artificer's Orb")

    if empty_rune_slots > 0 and rune_mod_line:
        sock_line = "Sockets: " + " ".join(["S"] * target_sockets)
        if sockets_line_idx is not None:
            out_lines[sockets_line_idx] = sock_line
            rune_insert_at = (
                rune_spec_indices[-1] + 1 if rune_spec_indices else sockets_line_idx + 1
            )
        else:
            ins_at = implicits_line_idx if implicits_line_idx is not None else header_insert_idx
            out_lines.insert(ins_at, sock_line)
            if implicits_line_idx is not None:
                implicits_line_idx += 1
            rune_insert_at = ins_at + 1

        if rune_mod_count > 0 and not rune_spec_indices and implicits_line_idx is not None:
            out_lines[implicits_line_idx] = f"Implicits: {implicits_count + empty_rune_slots}"
            for _ in range(empty_rune_slots):
                out_lines.insert(implicits_line_idx + 1, f"{{rune}}{rune_mod_line}")
        else:
            for _ in range(empty_rune_slots):
                out_lines.insert(rune_insert_at, "Rune: Greater Iron Rune")
                rune_insert_at += 1

        materials["Greater Iron Rune"] = empty_rune_slots
        applied.append(f"+{empty_rune_slots}x Greater Iron Rune ({rune_mod_line})")

    return "\n".join(out_lines), applied, materials


def diff_item(
    self: BuildService,
    item_text: str,
    *,
    target_slot: str | None = None,
    slot: str = "main",
    label: str | None = None,
    price_exalted: float | None = None,
) -> ItemUpgradeDiff:
    params: dict[str, Any] = {"slot": slot, "itemText": item_text}
    if target_slot is not None:
        params["targetSlot"] = target_slot
    if label is not None:
        params["label"] = label
    raw = self.bridge.call("diff_item", params)
    return _to_item_upgrade_diff(raw, item_text=item_text, price_exalted=price_exalted)


def diff_items_batch(
    self: BuildService,
    items: Sequence[Mapping[str, Any] | str],
    *,
    target_slot: str | None = None,
    slot: str = "main",
) -> list[ItemUpgradeDiff]:
    normalized: list[dict[str, Any]] = []
    prices_by_idx: dict[int, float | None] = {}
    texts_by_idx: dict[int, str] = {}

    for idx, entry in enumerate(items, start=1):
        if isinstance(entry, str):
            item_txt = entry
            req: dict[str, Any] = {"id": str(idx), "itemText": item_txt}
            if target_slot is not None:
                req["targetSlot"] = target_slot
            prices_by_idx[idx] = None
            texts_by_idx[idx] = item_txt
        else:
            item_txt = str(
                entry.get("itemText") or entry.get("item_text") or entry.get("pob_item_text") or ""
            )
            req = {
                "id": str(entry.get("id") or idx),
                "itemText": item_txt,
            }
            lbl = entry.get("label") or entry.get("candidate_label")
            if lbl is not None:
                req["label"] = str(lbl)
            tslot = entry.get("targetSlot") or entry.get("target_slot") or target_slot
            if tslot is not None:
                req["targetSlot"] = str(tslot)
            raw_price = entry.get("price_exalted")
            prices_by_idx[idx] = float(raw_price) if raw_price is not None else None
            texts_by_idx[idx] = item_txt
        normalized.append(req)

    res = self.bridge.call("diff_items_batch", {"slot": slot, "items": normalized})
    diffs: list[ItemUpgradeDiff] = []
    for idx, r in enumerate(res.get("results") or [], start=1):
        if not isinstance(r, Mapping) or not r.get("ok"):
            continue
        diffs.append(
            _to_item_upgrade_diff(
                r,
                item_text=texts_by_idx.get(idx),
                price_exalted=prices_by_idx.get(idx),
            )
        )
    return diffs


def slot_resistance_floors(
    self: BuildService, target_slot: str, *, build_slot: str
) -> dict[str, int]:
    """Resistance needed from a replacement to preserve this build's effective resistances."""
    floors = self.bridge.call(
        "slot_resistance_floors", {"slot": build_slot, "targetSlot": target_slot}
    )
    return {element: amount for element, amount in floors.items() if amount > 0}


def compute_slot_trade_weights(
    self: BuildService,
    slot_name: str,
    *,
    build_slot: str = "main",
    metric: Literal["FullDPS", "TotalEHP", "balanced"] = "FullDPS",
    league: str = DEFAULT_LEAGUE,
    max_price_exalted: float | None = None,
    securable_only: bool = True,
    min_rune_sockets: int = 0,
    top_n: int = 35,
) -> SlotStatWeights:
    from poe2brain.trade.stat_matcher import validate_trade_budget

    validate_trade_budget(max_price_exalted)
    if metric == "FullDPS":
        stat_weights = [{"stat": "FullDPS", "weightMult": 1.0}]
    elif metric == "TotalEHP":
        stat_weights = [{"stat": "TotalEHP", "weightMult": 1.0}]
    elif metric == "balanced":
        stat_weights = [
            {"stat": "FullDPS", "weightMult": 1.0},
            {"stat": "TotalEHP", "weightMult": 0.6},
        ]
    else:
        raise ValueError(f"Unsupported metric {metric!r} (expected FullDPS, TotalEHP, balanced)")

    params: dict[str, Any] = {
        "slot": build_slot,
        "targetSlot": slot_name,
        "statWeights": stat_weights,
        "statusOption": "securable" if securable_only else "available",
        "sockets": min_rune_sockets,
        "topN": top_n,
    }
    if max_price_exalted is not None:
        params["maxPrice"] = max_price_exalted

    res = self.bridge.call("slot_stat_weights", params)

    entries: list[StatWeightEntry] = []
    count_filters: list[dict[str, Any]] = []
    raw_weights = [w for w in (res.get("weights") or []) if isinstance(w, Mapping)]
    for w in raw_weights:
        wt = float(w.get("weight") or 0.0)
        mean_diff = float(w.get("meanStatDiff") or 0.0)
        stat_id = str(w["tradeModId"])
        entries.append(
            StatWeightEntry(
                stat_id=stat_id,
                stat_label=str(w.get("text") or stat_id),
                weight=round(wt, 4),
                roll_min=w.get("rollMin"),
                roll_max=w.get("rollMax"),
                dps_per_unit=round(w["dpsPerUnit"], 3),
                ehp_per_unit=round(w["ehpPerUnit"], 3),
            )
        )
        if wt > 0 and len(count_filters) < 8:
            midpoint = abs(mean_diff / wt) if abs(wt) > 1e-6 else 1.0
            min_roll = max(1, int(round(midpoint * 0.55)))
            count_filters.append({"id": stat_id, "value": {"min": min_roll}})

    # Note: GGG's unauthenticated trade2 API rejects `type: "weight"` (complexity >= 54
    # requires POESESSID login), whereas `type: "count"` with PoB2-derived midpoint min
    # thresholds succeeds with HTTP 200 unauthenticated and feeds real candidates into
    # PoB2's exact GetMiscCalculator() ranker.
    raw_payload = res.get("trade2Payload")
    raw_query = (
        dict(raw_payload["query"])
        if isinstance(raw_payload, Mapping) and isinstance(raw_payload.get("query"), Mapping)
        else {}
    )
    raw_filters = dict(raw_query.get("filters") or {})
    clean_filters = {
        k: v
        for k, v in raw_filters.items()
        if k in ("type_filters", "trade_filters", "equipment_filters", "req_filters")
    }
    min_count = 3 if len(count_filters) >= 5 else (2 if len(count_filters) >= 2 else 1)
    sort_spec = {"price": "desc" if max_price_exalted is not None else "asc"}
    unauth_trade2_payload: dict[str, Any] = (
        {
            "query": {
                "status": raw_query.get(
                    "status",
                    {"option": "securable" if securable_only else "available"},
                ),
                "filters": clean_filters,
                "stats": (
                    [
                        {
                            "type": "count",
                            "value": {"min": min_count},
                            "filters": count_filters,
                        }
                    ]
                    if count_filters
                    else []
                ),
            },
            "sort": sort_spec,
        }
        if raw_query
        else {}
    )

    return SlotStatWeights(
        equipment_slot=slot_name,
        objective=metric,
        equipped_physical_dps=res.get("equippedPhysicalDps"),
        weights=entries,
        trade2_weighted_filter=unauth_trade2_payload,
    )


def _resolve_currency_to_exalted(
    self: BuildService, currency: str, amount: float, league: str
) -> float | None:
    try:
        return self._economy_service.convert_to_exalted(amount, currency, league=league)
    except (httpx.HTTPError, OSError):
        return None


def find_live_slot_upgrades(
    self: BuildService,
    slot_name: str,
    *,
    build_slot: str = "main",
    metric: Literal["FullDPS", "TotalEHP", "balanced"] = "FullDPS",
    league: str = DEFAULT_LEAGUE,
    max_price_exalted: float | None = None,
    min_spirit: int = 0,
    stat_filters: Sequence[str] | None = None,
    securable_only: bool = True,
    min_rune_sockets: int = 0,
    candidate_limit: int = 10,
    sort_by_value: bool = False,
    normalize_craft_topoff: bool = True,
) -> LiveSlotUpgradeReport:
    from poe2brain.trade.trade2_client import TRADE2_MAX_FETCH_BATCH
    from poe2brain.trade.upgrade_queries import (
        search_upgrade_listings,
        targeted_upgrade_queries,
    )

    slot_weights = self.compute_slot_trade_weights(
        slot_name,
        build_slot=build_slot,
        metric=metric,
        league=league,
        max_price_exalted=max_price_exalted,
        securable_only=securable_only,
        min_rune_sockets=min_rune_sockets,
    )
    payload = slot_weights.trade2_weighted_filter
    if not payload or not payload.get("query"):
        raise Pob2BridgeError(
            f"PoB2 could not generate a weighted trade2 query for slot {slot_name!r}"
        )

    level = self.get_stats(build_slot).level
    filters = payload["query"]["filters"]
    filters.setdefault("req_filters", {"filters": {}})["filters"]["lvl"] = {"max": level}
    required_stats = []
    if min_spirit > 0 or stat_filters:
        from poe2brain.trade.stat_matcher import build_natural_trade_query

        category = filters["type_filters"]["filters"]["category"]["option"]
        required = build_natural_trade_query(
            category=category,
            stat_constraints=stat_filters,
            min_spirit_prop=min_spirit or None,
        )["query"]
        required_stats = [group for group in required["stats"] if group["filters"]]
        properties = required["filters"].get("equipment_filters")
        if properties:
            equipment = filters.setdefault("equipment_filters", {"filters": {}})
            equipment["filters"].update(properties["filters"])
    queries = [("broad", payload), *targeted_upgrade_queries(slot_weights)]
    if required_stats:
        constrained = []
        for strategy, body in queries:
            query = body["query"]
            if len(query["stats"]) + len(required_stats) > 3:
                # The public market accepts three stat groups. Keep all user requirements.
                if strategy != "broad":
                    continue
                query["stats"] = []
            query["stats"].extend(required_stats)
            constrained.append((strategy, body))
        queries = constrained

    pages, url_by_id, fetched, _ = search_upgrade_listings(
        self._trade_client,
        queries,
        league=league,
        securable_only=securable_only,
        fetch_limit=max(TRADE2_MAX_FETCH_BATCH, candidate_limit),
    )
    market = pages[0][2]
    listings = [
        item
        for item in fetched
        if item.listing_id in url_by_id
        and item.price_exalted > 0
        and (not securable_only or item.is_instant_buyout)
        and (max_price_exalted is None or item.price_exalted <= max_price_exalted)
        and (item.required_level is None or item.required_level <= level)
    ]
    if not listings:
        return LiveSlotUpgradeReport(
            league=league,
            build_slot=build_slot,
            equipment_slot=slot_name,
            metric=metric,
            max_price_exalted=max_price_exalted,
            securable_only=securable_only,
            normalize_craft_topoff=normalize_craft_topoff,
            query_id=market.id,
            trade_url=market.trade_url,
            total_market_matches=market.total,
            slot_weights=slot_weights,
            candidates=[],
        )

    batch_inputs: list[dict[str, Any]] = []
    listings_by_id: dict[str, TradeListing] = {}
    topoff_meta_by_id: dict[str, tuple[str, list[str], float]] = {}
    topoff_warnings: dict[str, str] = {}
    unit_price_cache: dict[str, float | None] = {}

    for idx, lst in enumerate(listings, start=1):
        lid = lst.listing_id or f"cand_{idx}"
        listings_by_id[lid] = lst
        cand_label = f"{lst.item_name + ' ' if lst.item_name else ''}{lst.base_type}".strip()
        raw_txt = lst.pob_item_text or ""
        batch_inputs.append(
            {
                "id": lid,
                "label": cand_label,
                "targetSlot": slot_name,
                "itemText": raw_txt,
            }
        )
        if not normalize_craft_topoff:
            continue
        top_txt, top_applied, materials = _synthesize_topoff_pob_item_text(
            raw_txt,
            equipment_slot=slot_name,
            base_type=lst.base_type,
            corrupted=lst.corrupted,
        )
        if not materials:
            continue
        total_cost = 0.0
        for currency, amount in materials.items():
            if currency not in unit_price_cache:
                unit_price_cache[currency] = self._resolve_currency_to_exalted(
                    currency, 1.0, league
                )
            unit_price = unit_price_cache[currency]
            if unit_price is None:
                topoff_warnings[lid] = f"Top-off skipped: No market quote for {currency}."
                break
            total_cost += unit_price * amount
        else:
            topoff_meta_by_id[lid] = (top_txt, top_applied, total_cost)
            batch_inputs.append(
                {
                    "id": f"__topoff__{lid}",
                    "label": f"{cand_label} (20% Qual + Runes)",
                    "targetSlot": slot_name,
                    "itemText": top_txt,
                }
            )

    raw_batch = self.bridge.call(
        "diff_items_batch",
        {"slot": build_slot, "items": batch_inputs},
    )
    results_by_id: dict[str, Mapping[str, Any]] = {}
    for raw_res in raw_batch.get("results") or []:
        if isinstance(raw_res, Mapping) and raw_res.get("ok") and raw_res.get("id"):
            results_by_id[str(raw_res["id"])] = raw_res

    def objective_gain(diff: ItemUpgradeDiff) -> float:
        if metric == "TotalEHP":
            return diff.total_ehp_delta
        if metric == "balanced":
            return diff.full_dps_pct + 0.6 * diff.total_ehp_pct
        return diff.full_dps_delta

    scored: list[tuple[float, LiveUpgradeCandidate]] = []
    for lid, lst in listings_by_id.items():
        raw_res = results_by_id.get(lid)
        if raw_res is None:
            continue
        base_price = lst.price_exalted
        raw_diff = _to_item_upgrade_diff(
            raw_res, item_text=lst.pob_item_text, price_exalted=base_price
        )
        diff_model = raw_diff
        raw_gain = objective_gain(raw_diff)
        score = raw_gain / base_price if sort_by_value else raw_gain
        effective_price_ex = base_price
        chosen_res = raw_res
        top_applied: list[str] = []
        top_cost = 0.0
        top_res = results_by_id.get(f"__topoff__{lid}")
        if top_res is not None:
            top_txt, materials, material_cost = topoff_meta_by_id[lid]
            all_in = round(base_price + material_cost, 4)
            if max_price_exalted is None or all_in <= max_price_exalted:
                top_diff = _to_item_upgrade_diff(top_res, item_text=top_txt, price_exalted=all_in)
                top_gain = objective_gain(top_diff)
                top_score = top_gain / all_in if sort_by_value else top_gain
                if top_gain > raw_gain and top_score > score:
                    diff_model = top_diff
                    chosen_res = top_res
                    score = top_score
                    effective_price_ex = all_in
                    top_applied = materials
                    top_cost = material_cost
        warns = [str(w) for w in (chosen_res.get("warnings") or [])]
        if lid in topoff_warnings:
            warns.append(topoff_warnings[lid])

        scored.append(
            (
                score,
                LiveUpgradeCandidate(
                    rank=0,
                    listing=lst,
                    trade_url=url_by_id[lid],
                    upgrade_diff=diff_model,
                    raw_full_dps_delta=round(raw_diff.full_dps_delta, 2),
                    raw_total_ehp_delta=round(raw_diff.total_ehp_delta, 2),
                    top_off_applied=top_applied,
                    top_off_cost_exalted=top_cost,
                    effective_total_cost_exalted=effective_price_ex,
                    dps_gain_per_exalted=diff_model.dps_per_exalted,
                    ehp_gain_per_exalted=diff_model.ehp_per_exalted,
                    warnings=warns,
                ),
            )
        )

    secondary = "full_dps_delta" if metric == "TotalEHP" else "total_ehp_delta"
    scored.sort(
        key=lambda pair: (
            -pair[0],
            pair[1].effective_total_cost_exalted,
            -getattr(pair[1].upgrade_diff, secondary),
        )
    )
    ranked_candidates: list[LiveUpgradeCandidate] = []
    for rank, (_, cand) in enumerate(scored[:candidate_limit], start=1):
        cand.rank = rank
        ranked_candidates.append(cand)

    return LiveSlotUpgradeReport(
        league=league,
        build_slot=build_slot,
        equipment_slot=slot_name,
        metric=metric,
        max_price_exalted=max_price_exalted,
        securable_only=securable_only,
        normalize_craft_topoff=normalize_craft_topoff,
        query_id=market.id,
        trade_url=market.trade_url,
        total_market_matches=market.total,
        slot_weights=slot_weights,
        candidates=ranked_candidates,
    )
