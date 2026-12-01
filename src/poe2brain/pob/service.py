# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import atexit
import re
import uuid
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

from poe2brain.http import Poe2HttpClient
from poe2brain.models.builds import (
    BuildStats,
    GoldRespecEstimate,
)
from poe2brain.pob import (
    analysis,
    audit,
    compare,
    experiments,
    hc_audit,
    item_upgrades,
    passives,
    runes,
)
from poe2brain.pob.audit import (
    _detect_conditional_support_padding as _detect_conditional_support_padding,
)
from poe2brain.pob.bridge import (
    Pob2Bridge,
    close_default_pob2_bridge,
    get_default_pob2_bridge,
)
from poe2brain.pob.item_upgrades import LiveSlotUpgradeReport, LiveUpgradeCandidate
from poe2brain.pob.local_sync import build_input_file
from poe2brain.pob.passives import (
    ASCENDANCY_RESPEC_MULTIPLIER_0_5_5,
    ATLAS_PASSIVE_RESPEC_GOLD_0_5_5,
    GOLD_RESPEC_PRICES_0_5_5,
    LIQUID_EMOTION_BY_RECIPE_TOKEN,
    AnointSsfTier,
    PassiveNodeUpgrade,
    PassiveTreeSearchReport,
    estimate_poe2_gold_respec,
)
from poe2brain.pob.runes import _rewrite_item_runes as _rewrite_item_runes
from poe2brain.pob.stats import _to_build_stats

__all__ = [
    "ASCENDANCY_RESPEC_MULTIPLIER_0_5_5",
    "ATLAS_PASSIVE_RESPEC_GOLD_0_5_5",
    "GOLD_RESPEC_PRICES_0_5_5",
    "LIQUID_EMOTION_BY_RECIPE_TOKEN",
    "AnointSsfTier",
    "BuildService",
    "LiveSlotUpgradeReport",
    "LiveUpgradeCandidate",
    "PassiveNodeUpgrade",
    "PassiveTreeSearchReport",
    "estimate_poe2_gold_respec",
    "get_default_build_service",
]

_POBBIN_URL_RE = re.compile(
    r"^https?://(?:www\.)?pobb\.in/(?:u/[^/]+/)?([A-Za-z0-9_-]+)(?:/raw)?/?$"
)


def _format_gem_paste_line(raw_gem: str) -> str:
    trimmed = raw_gem.strip()
    if not trimmed:
        return ""
    # Already in PoB socket-group format ("Spark 20/20  1" or "Slot: Amulet")
    if trimmed.lower().startswith("slot:") or re.search(r"\d+/\d+\s+\d+$", trimmed):
        return trimmed
    # Match optional trailing "20/20" or "Lv20"
    m = re.match(r"^(.*?)\s+(\d+)/(\d+)$", trimmed)
    if m:
        return f"{m.group(1).strip()} {m.group(2)}/{m.group(3)}  1"
    m_lvl = re.match(r"^(.*?)\s+(?:lv|lvl|level)\s*(\d+)$", trimmed, flags=re.IGNORECASE)
    if m_lvl:
        return f"{m_lvl.group(1).strip()} {m_lvl.group(2)}/0  1"
    return f"{trimmed} 20/0  1"


class BuildService:
    """High-level PoE2 Build & Path of Building 2 intelligence service."""

    def __init__(
        self,
        *,
        bridge: Pob2Bridge | None = None,
        owns_bridge: bool | None = None,
        http_client: Poe2HttpClient | None = None,
        trade_client: Any = None,
        economy_service: Any = None,
    ) -> None:
        self._owns_bridge = False if owns_bridge is None else bool(owns_bridge)
        self.bridge = bridge if bridge is not None else get_default_pob2_bridge()
        self._owns_http = http_client is None
        self.http_client = http_client or Poe2HttpClient()
        from poe2brain.trade.economy import EconomyService
        from poe2brain.trade.trade2_client import Trade2Client

        self._economy_service = economy_service or EconomyService(client=self.http_client)
        self._trade_client = trade_client or Trade2Client(
            http_client=self.http_client, economy=self._economy_service
        )

    def close(self) -> None:
        if self._owns_bridge:
            self.bridge.close()
        if self._owns_http:
            self.http_client.close()

    def __enter__(self) -> BuildService:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # 1. Multi-slot lifecycle
    # ------------------------------------------------------------------

    def list_slots(self) -> dict[str, Any]:
        return dict(self.bridge.call("list_slots"))

    def switch_slot(self, slot: str, *, create_if_missing: bool = True) -> BuildStats:
        self.bridge.call("switch_slot", {"slot": slot, "createIfMissing": create_if_missing})
        return self.get_stats(slot=slot)

    def clone_slot(
        self,
        source: str = "main",
        target: str = "candidate",
        *,
        activate: bool = False,
    ) -> dict[str, Any]:
        return dict(
            self.bridge.call(
                "clone_slot",
                {"source": source, "target": target, "activate": activate},
            )
        )

    def reset_slot(
        self,
        slot: str = "main",
        *,
        class_name: str | None = None,
        ascendancy: str | None = None,
        level: int | None = None,
        name: str | None = None,
    ) -> BuildStats:
        params: dict[str, Any] = {"slot": slot}
        if class_name is not None:
            params["className"] = class_name
        if ascendancy is not None:
            params["ascendancy"] = ascendancy
        if level is not None:
            params["level"] = level
        if name is not None:
            params["name"] = name
        self.bridge.call("reset_slot", params)
        return self.get_stats(slot=slot)

    def delete_slot(self, slot: str) -> dict[str, Any]:
        return dict(self.bridge.call("delete_slot", {"slot": slot}))

    @contextmanager
    def _scratch_slot(
        self,
        source_slot: str,
        *,
        prefix: str = "tmp",
        dewater: bool = False,
        restore_slot: str | None = None,
    ) -> Iterator[str]:
        """Clone `source_slot` into an isolated scratch slot and always clean it up on exit."""
        scratch = f"__{prefix}_{uuid.uuid4().hex[:8]}"
        self.clone_slot(source_slot, scratch, activate=False)
        try:
            if dewater:
                self.audit_build(slot=scratch, apply_dewater=True)
            yield scratch
        finally:
            try:
                if restore_slot is not None:
                    self.bridge.call(
                        "switch_slot", {"slot": restore_slot, "createIfMissing": False}
                    )
            finally:
                try:
                    self.bridge.call("delete_slot", {"slot": scratch})
                except Exception:
                    pass

    def undo(self, slot: str = "main") -> BuildStats:
        self.bridge.call("undo", {"slot": slot})
        return self.get_stats(slot=slot)

    def redo(self, slot: str = "main") -> BuildStats:
        self.bridge.call("redo", {"slot": slot})
        return self.get_stats(slot=slot)

    # ------------------------------------------------------------------
    # 2. Universal build loader & exporter
    # ------------------------------------------------------------------

    def _fetch_pobbin_code(self, url: str) -> str:
        match = _POBBIN_URL_RE.match(url.strip())
        if not match:
            raise ValueError(f"Unsupported pobb.in URL format: {url!r}")
        paste_id = match.group(1)
        raw_url = f"https://pobb.in/{paste_id}/raw"
        resp = self.http_client.get_response(
            raw_url,
            headers={"Accept": "text/plain, */*"},
            browser_url=f"https://pobb.in/{paste_id}",
        )
        resp.raise_for_status()
        code = resp.text.strip()
        if not code:
            raise ValueError(f"Empty share code returned from {raw_url}")
        return code

    def _fetch_remote_poe2_build_xml(self, url: str) -> tuple[str, str | None]:
        import tempfile

        from poe2brain.ninja.service import NinjaBuildsService
        from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml

        is_mocked = self.http_client._sync_transport is not None
        if is_mocked:
            with tempfile.TemporaryDirectory(prefix="poe2brain_mock_url_") as tmp_dir:
                ninja_svc = NinjaBuildsService(
                    http_client=self.http_client,
                    cache_dir=Path(tmp_dir),
                    min_uncached_char_interval_seconds=0.0,
                )
                imp = ninja_svc.fetch_character(url, load_into_pob=False, force_refresh=True)
        else:
            ninja_svc = NinjaBuildsService(http_client=self.http_client)
            imp = ninja_svc.fetch_character(url, load_into_pob=False)
        return decode_pob2_code_to_xml(imp.pob_code), imp.character

    def load_build(
        self,
        source: str | Path,
        *,
        slot: str = "main",
        name: str | None = None,
        level: int | None = None,
        skill_group: int | None = None,
    ) -> BuildStats:
        text: str
        inferred_name = name
        if isinstance(source, Path):
            if not source.is_file():
                raise FileNotFoundError(f"Build file does not exist: {source}")
            text = source.read_text(encoding="utf-8")
            inferred_name = inferred_name or source.stem
        else:
            raw_str = str(source).strip()
            if not raw_str:
                raise ValueError("Build source cannot be empty")
            if _POBBIN_URL_RE.match(raw_str):
                text = self._fetch_pobbin_code(raw_str)
            elif raw_str.lower().startswith(("https://", "http://")):
                text, char_name = self._fetch_remote_poe2_build_xml(raw_str)
                inferred_name = inferred_name or char_name
            elif (p := build_input_file(raw_str)) is not None:
                text = p.read_text(encoding="utf-8")
                inferred_name = inferred_name or p.stem
            else:
                text = raw_str

        stripped = text.strip()
        params: dict[str, Any] = {"slot": slot}
        if skill_group is not None:
            params["skillGroup"] = skill_group
        if stripped.startswith("{"):
            params["json"] = stripped
            if level is not None:
                params["level"] = level
            self.bridge.call("load_ggg_build", params)
        else:
            from poe2brain.ninja.xml_inspector import decode_pob2_code_to_xml
            from poe2brain.pob.cn import normalize_export_item_modifiers

            xml = normalize_export_item_modifiers(decode_pob2_code_to_xml(stripped))
            self.bridge.call("load_build_xml", {**params, "xml": xml, "name": inferred_name})
        return self.get_stats(slot=slot)

    def import_ggg_character_json(
        self,
        character_json: str,
        *,
        slot: str = "main",
        name: str | None = None,
    ) -> BuildStats:
        """Import official GGG OAuth `/character/poe2/{name}` JSON via PoB2 ImportTab."""
        params: dict[str, Any] = {"slot": slot, "characterJson": character_json}
        if name is not None:
            params["name"] = name
        self.bridge.call("import_ggg_character_json", params)
        return self.get_stats(slot=slot)

    def export_build(
        self,
        slot: str = "main",
        *,
        fmt: Literal["code", "xml", "ggg_json"] = "code",
        name: str | None = None,
        author: str | None = None,
    ) -> str:
        if fmt == "code":
            res = self.bridge.call("export_build_code", {"slot": slot})
            return str(res["code"])
        if fmt == "xml":
            res = self.bridge.call("export_build_xml", {"slot": slot})
            return str(res["xml"])
        if fmt == "ggg_json":
            params: dict[str, Any] = {"slot": slot}
            if name is not None:
                params["name"] = name
            if author is not None:
                params["author"] = author
            res = self.bridge.call("export_ggg_build", params)
            return str(res["json"])
        raise ValueError(
            f"Unsupported export format {fmt!r} (expected 'code', 'xml', or 'ggg_json')"
        )

    # ------------------------------------------------------------------
    # 3. Build inspection & editing
    # ------------------------------------------------------------------

    def get_stats(self, slot: str = "main") -> BuildStats:
        summary = self.bridge.call("get_build_summary", {"slot": slot, "includeItemRaw": False})
        return _to_build_stats(
            summary.get("stats") or {},
            character=summary.get("character"),
            skills=summary.get("skills"),
            tree=summary.get("tree"),
        )

    def inspect_build(
        self,
        slot: str = "main",
        *,
        include_item_raw: bool = False,
    ) -> dict[str, Any]:
        raw = self.bridge.call(
            "get_build_summary",
            {"slot": slot, "includeItemRaw": include_item_raw},
        )
        typed_stats = _to_build_stats(
            raw.get("stats") or {},
            character=raw.get("character"),
            skills=raw.get("skills"),
            tree=raw.get("tree"),
        )
        return {
            "slot": raw.get("slot", slot),
            "rev": raw.get("rev", 1),
            "character": raw.get("character") or {},
            "stats": typed_stats,
            "raw_pob_stats": raw.get("stats") or {},
            "skills": raw.get("skills") or {},
            "tree": raw.get("tree") or {},
            "items": raw.get("items") or [],
            "config": raw.get("config") or {},
        }

    def list_classes(self) -> list[dict[str, Any]]:
        res = self.bridge.call("list_classes")
        return list(res.get("classes") or [])

    def create_character(
        self,
        class_name: str,
        ascendancy: str | None = None,
        *,
        level: int = 1,
        slot: str = "main",
        name: str | None = None,
    ) -> BuildStats:
        return self.reset_slot(
            slot=slot,
            class_name=class_name,
            ascendancy=ascendancy,
            level=level,
            name=name,
        )

    def equip_item(
        self,
        item_text: str,
        *,
        target_slot: str | None = None,
        slot: str = "main",
        active: bool | None = None,
    ) -> BuildStats:
        params: dict[str, Any] = {"slot": slot, "itemText": item_text}
        if target_slot is not None:
            params["targetSlot"] = target_slot
        if active is not None:
            params["active"] = active
        self.bridge.call("equip_item", params)
        return self.get_stats(slot=slot)

    def unequip_item(self, target_slot: str, *, slot: str = "main") -> BuildStats:
        self.bridge.call("unequip_item", {"slot": slot, "targetSlot": target_slot})
        return self.get_stats(slot=slot)

    def set_gem_links(
        self,
        gems_or_paste_text: str | Sequence[str],
        *,
        slot: str = "main",
        label: str | None = None,
        slot_name: str | None = None,
        include_in_full_dps: bool = True,
        set_main: bool = True,
    ) -> BuildStats:
        if isinstance(gems_or_paste_text, str):
            lines = [_format_gem_paste_line(ln) for ln in gems_or_paste_text.splitlines()]
        else:
            lines = [_format_gem_paste_line(str(g)) for g in gems_or_paste_text]
        paste_text = "\n".join(ln for ln in lines if ln) + "\n"
        params: dict[str, Any] = {
            "slot": slot,
            "text": paste_text,
            "includeInFullDPS": include_in_full_dps,
            "setMain": set_main,
        }
        if label is not None:
            params["label"] = label
        if slot_name is not None:
            params["slotName"] = slot_name
        self.bridge.call("paste_socket_group", params)
        return self.get_stats(slot=slot)

    def list_valid_supports(
        self,
        slot: str = "main",
        *,
        group_index: int | None = None,
        tier: int | None = None,
        include_lineage: bool = True,
        rank_by_dps: bool = False,
        top_n: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "slot": slot,
            "includeLineage": include_lineage,
            "rankByDps": rank_by_dps,
        }
        if group_index is not None:
            params["groupIndex"] = int(group_index)
        if tier is not None:
            params["tier"] = int(tier)
        if top_n is not None:
            params["topN"] = int(top_n)
        res = self.bridge.call("list_valid_supports", params)
        return list(res.get("supports") or [])

    def estimate_gold_respec_cost(
        self,
        level: int | None = None,
        *,
        refunded_passives: int = 0,
        refunded_ascendancy: int = 0,
        allocated_new: int = 0,
        slot: str = "main",
    ) -> GoldRespecEstimate:
        eff_level = level if level is not None else self.get_stats(slot=slot).level
        return estimate_poe2_gold_respec(
            eff_level,
            refunded_passives=refunded_passives,
            refunded_ascendancy=refunded_ascendancy,
            allocated_new=allocated_new,
        )

    compare_slots = compare.compare_slots

    def set_config(
        self,
        values: Mapping[str, Any] | None = None,
        *,
        custom_mods: str | None = None,
        reset_keys: Sequence[str] | None = None,
        slot: str = "main",
    ) -> BuildStats:
        params: dict[str, Any] = {"slot": slot}
        if values is not None:
            params["values"] = dict(values)
        if custom_mods is not None:
            params["customMods"] = custom_mods
        if reset_keys is not None:
            params["resetKeys"] = list(reset_keys)
        self.bridge.call("set_config", params)
        return self.get_stats(slot=slot)

    def alloc_passive_nodes(
        self,
        node_ids: Sequence[int],
        *,
        slot: str = "main",
        connect_path: bool = True,
    ) -> BuildStats:
        self.bridge.call(
            "alloc_nodes",
            {"slot": slot, "nodeIds": [int(n) for n in node_ids], "connectPath": connect_path},
        )
        return self.get_stats(slot=slot)

    def dealloc_passive_nodes(self, node_ids: Sequence[int], *, slot: str = "main") -> BuildStats:
        self.bridge.call(
            "dealloc_nodes",
            {"slot": slot, "nodeIds": [int(n) for n in node_ids]},
        )
        return self.get_stats(slot=slot)

    def search_passive_nodes(
        self,
        query: str = "",
        *,
        node_type: str | None = None,
        limit: int = 25,
        slot: str = "main",
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"slot": slot, "query": query, "limit": limit}
        if node_type is not None:
            params["nodeType"] = node_type
        res = self.bridge.call("search_nodes", params)
        return list(res.get("nodes") or [])

    # ------------------------------------------------------------------
    # 4. Dewatering / PoB-Warrior Audit
    # ------------------------------------------------------------------

    audit_build = audit.audit_build

    audit_hc_rip_risks = hc_audit.audit_hc_rip_risks

    # ------------------------------------------------------------------
    # 5. Single & Batch Candidate Item Upgrade Diffs
    # ------------------------------------------------------------------

    diff_item = item_upgrades.diff_item

    diff_items_batch = item_upgrades.diff_items_batch

    # ------------------------------------------------------------------
    # 6. Passive Node Diff & Notable / Anoint Ranking
    # ------------------------------------------------------------------

    rank_passive_upgrades = passives.rank_passive_upgrades

    search_passive_tree = passives.search_passive_tree

    diff_passive_nodes = passives.diff_passive_nodes

    # ------------------------------------------------------------------
    # 7. Slot Marginal Stat Weights & Live Closed-Loop Upgrade Finder
    # ------------------------------------------------------------------

    slot_resistance_floors = item_upgrades.slot_resistance_floors

    compute_slot_trade_weights = item_upgrades.compute_slot_trade_weights

    _resolve_currency_to_exalted = item_upgrades._resolve_currency_to_exalted

    find_live_slot_upgrades = item_upgrades.find_live_slot_upgrades

    # ------------------------------------------------------------------
    # 8. Deep Calculation Breakdown, Support Sweeper, Radius Jewels & What-If
    # ------------------------------------------------------------------

    explain_calc = analysis.explain_calc

    rank_support_gems = analysis.rank_support_gems

    rank_radius_jewels = analysis.rank_radius_jewels

    what_if = experiments.what_if

    # ------------------------------------------------------------------
    # 12. Megalomaniac Build-Specific Notable & Trade2 Finder
    # ------------------------------------------------------------------

    find_megalomaniac_upgrades = passives.find_megalomaniac_upgrades

    # ------------------------------------------------------------------
    # 13. Rune & Soul Core Socket "Resist Tetris" Optimizer
    # ------------------------------------------------------------------

    optimize_rune_sockets = runes.optimize_rune_sockets


_DEFAULT_SERVICE: BuildService | None = None


def get_default_build_service() -> BuildService:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is None:
        _DEFAULT_SERVICE = BuildService()
    return _DEFAULT_SERVICE


def _close_default_build_service() -> None:
    global _DEFAULT_SERVICE
    if _DEFAULT_SERVICE is not None:
        try:
            _DEFAULT_SERVICE.close()
        except Exception:
            pass
        _DEFAULT_SERVICE = None
    close_default_pob2_bridge()


atexit.register(_close_default_build_service)
