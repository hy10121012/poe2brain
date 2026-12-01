# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from rich.table import Table

from poe2brain.cli_commands.common import (
    BuildLangOpt,
    JsonOpt,
    _read_item_input,
    _run_cli,
    console,
)
from poe2brain.cli_commands.pob_render import (
    _display_effective_dps,
    _display_pob_selection,
    _render_audited_spirit,
)
from poe2brain.config import DEFAULT_LEAGUE
from poe2brain.knowledge.zh_aliases import (
    format_audit_zh,
)
from poe2brain.mcp_server import (
    ensure_pob_slot_loaded,
    execute_pob_calc_breakdown,
    execute_pob_compare,
    execute_pob_hc_audit,
    execute_pob_radius_jewels,
    execute_pob_supports,
    execute_pob_what_if,
    get_build_service,
    normalize_item_text_for_pob2,
    normalize_pob_objective,
    save_pob_slot_snapshot,
)


def pob_audit_cmd(
    source: Annotated[
        str | None, typer.Argument(help="Optional build code/URL/file to load before auditing.")
    ] = None,
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    apply_dewater: Annotated[
        bool,
        typer.Option("--apply", help="Persistently strip inflated PoB-warrior flags on the slot."),
    ] = False,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Dewatering audit: strip unsustainable config inflation vs Pinnacle Boss baseline."""

    def _compute() -> dict[str, Any]:
        svc = get_build_service()
        if source:
            svc.load_build(source, slot=slot)
            save_pob_slot_snapshot(svc, slot)
        else:
            ensure_pob_slot_loaded(svc, slot=slot, require_existing=True)
        audit = svc.audit_build(slot=slot, apply_dewater=apply_dewater)
        if apply_dewater:
            save_pob_slot_snapshot(svc, slot)
        return audit.model_dump(mode="json")

    def _render(data: dict[str, Any]) -> None:
        raw_s = data["raw_stats"]
        sus_s = data["sustainable_pinnacle_stats"]
        console.print(_display_pob_selection(sus_s, lang), markup=False)
        if lang == "zh":
            typer.echo(format_audit_zh(data))
            return
        console.print(
            f"[bold cyan]Dewatering Audit[/bold cyan] ({data['slot_name']}) "
            f"Enemy {data['configured_boss']} -> {data['audited_boss']} | "
            f"{_display_effective_dps(raw_s)} -> "
            f"[bold green]{_display_effective_dps(sus_s)}[/bold green] "
            f"(inflation {data['dps_inflation_pct']:+.1f}%) | "
            f"TotalEHP {raw_s['total_ehp']:,.1f} -> [bold]{sus_s['total_ehp']:,.1f}[/bold] "
            f"(inflation {data['ehp_inflation_pct']:+.1f}%)"
        )
        _render_audited_spirit(data)
        for sf in data.get("stripped_flags", []):
            value = sf["sustainable_value"]
            target = repr(value) if value is not None else "default"
            console.print(
                f"  • {sf['flag']} {sf['raw_value']!r} -> {target} "
                f"({sf['dps_inflation_pct']:+.1f}% DPS, {sf['ehp_inflation_pct']:+.1f}% EHP)",
                markup=False,
            )
        for mod in data["unparsed_modifiers"]:
            source = mod["source"] + (f" ({mod['item_name']})" if mod["item_name"] else "")
            console.print(f"  {source} — unparsed modifier “{mod['line']}”", markup=False)
        for w in data.get("warnings", []):
            console.print(f"  [yellow]Warning:[/yellow] {w}")
        for bn in data.get("bottlenecks", []):
            console.print(f"  [magenta]Bottleneck:[/magenta] {bn}")

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_compare_cmd(
    slot_a: Annotated[
        str, typer.Option("--slot-a", help="Baseline/earlier persisted PoB2 slot name.")
    ] = "early",
    slot_b: Annotated[
        str, typer.Option("--slot-b", help="Target/current persisted PoB2 slot name.")
    ] = "main",
    dewater: Annotated[
        bool,
        typer.Option("--dewater", help="Compare sustainable Pinnacle Boss dewatered stats."),
    ] = False,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Compare two persisted PoB2 slots across DPS/EHP, gear, skills, passives, and Gold respec."""

    def _compute() -> dict[str, Any]:
        return execute_pob_compare(slot_a=slot_a, slot_b=slot_b, dewater=dewater)

    def _render(data: dict[str, Any]) -> None:
        respec = data["respec_estimate"]
        console.print(
            f"[bold cyan]PoB2 Slot Comparison[/bold cyan]  {data['slot_a']} -> {data['slot_b']} "
            f"(Lv Δ={data['level_delta']:+d} | dewatered={data['dewatered']})"
        )
        console.print(
            f"  Effective DPS : {data['effective_dps_before']:,.1f} -> "
            f"[bold green]{data['effective_dps_after']:,.1f}[/bold green] "
            f"({data['effective_dps_pct']:+.1f}%)"
        )
        console.print(
            f"  Total EHP     : {data['total_ehp_before']:,.1f} -> "
            f"[bold]{data['total_ehp_after']:,.1f}[/bold] ({data['total_ehp_pct']:+.1f}%)"
        )
        changed_gear = [
            f"{change['equipment_slot']} ({change['change_type']})"
            for change in data["equipment_changes"]
            if change["change_type"] != "unchanged"
        ]
        if changed_gear:
            console.print("  Gear  " + ", ".join(changed_gear), markup=False)
        if data.get("added_uniques"):
            console.print(f"  Added Uniques : {', '.join(data['added_uniques'])}")
        console.print(
            f"  Gold Respec   : [yellow]{respec['total_gold_cost']:,} Gold[/yellow] "
            f"({respec['refunded_passive_points']} passives, "
            f"{respec['refunded_ascendancy_points']} Ascendancy)"
        )

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_hc_audit_cmd(
    source: Annotated[
        str | None, typer.Argument(help="Optional build code/URL/file to load before HC auditing.")
    ] = None,
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    top_nodes: Annotated[
        int, typer.Option("--top-nodes", help="Top defensive EHP passive clusters to rank.")
    ] = 5,
    apply_dewater: Annotated[
        bool,
        typer.Option("--apply", help="Persistently strip inflated PoB-warrior flags on the slot."),
    ] = False,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Audit HC Pinnacle Boss Max Hits, Bleed/Poison ES bypass, Chaos 2x ES, & Gold respecs."""

    def _compute() -> dict[str, Any]:
        return execute_pob_hc_audit(
            source=source,
            slot=slot,
            top_nodes=top_nodes,
            apply_dewater=apply_dewater,
        )

    def _render(data: dict[str, Any]) -> None:
        mh = data["max_hits"]
        ready_lbl = (
            "[bold green]READY[/bold green]"
            if data["pinnacle_ready"]
            else "[bold red]AT RISK[/bold red]"
        )
        console.print(
            f"[bold cyan]HC Pinnacle Rip Audit[/bold cyan] [{data['slot_name']}]: {ready_lbl} "
            f"(Phys={mh.get('physical', 0):,.0f} | Chaos={mh.get('chaos', 0):,.0f} | "
            f"Light={mh.get('lightning', 0):,.0f})"
        )
        for r in data.get("rip_risks", []):
            col = "red" if r["severity"] in ("critical", "high") else "yellow"
            console.print(
                f"  [{col}][{r['severity'].upper()}][/{col}] {r['title']} — {r['summary']}"
            )
        for nd in data.get("top_defensive_passives", []):
            console.print(
                f"  • Respec -> [bold]{nd['name']}[/bold] ({nd['path_dist']} pts, "
                f"{nd['ehp_pct']:+.2f}% EHP, {nd['respec_gold_cost']:,} Gold)"
            )

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_eval_item_cmd(
    equip_slot: Annotated[
        str,
        typer.Option(
            "--equip-slot", help="PoB2 equipment slot (e.g. 'Weapon 1', 'Body Armour', 'Ring 1')."
        ),
    ],
    item_text: Annotated[
        str | None, typer.Option("--item-text", help="Candidate PoB2 or Ctrl+C item text.")
    ] = None,
    file_path: Annotated[
        Path | None, typer.Option("--file", help="Path to candidate item text file.")
    ] = None,
    price_exalted: Annotated[
        float | None,
        typer.Option("--price-exalted", help="Optional price in Exalted for DPS/Ex ROI."),
    ] = None,
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    json_output: JsonOpt = False,
) -> None:
    """Evaluate a candidate item non-destructively via PoB2 GetMiscCalculator()."""

    def _compute() -> dict[str, Any]:
        svc = get_build_service()
        ensure_pob_slot_loaded(svc, slot=slot, require_existing=True)
        raw_txt = _read_item_input(file_path=file_path, text=item_text)
        assert raw_txt is not None
        pob_txt = normalize_item_text_for_pob2(raw_txt)
        diff = svc.diff_item(
            pob_txt,
            target_slot=equip_slot,
            slot=slot,
            price_exalted=price_exalted,
        )
        return diff.model_dump(mode="json")

    def _render(data: dict[str, Any]) -> None:
        console.print(
            f"[bold cyan]Item Swap ({data['equipment_slot']})[/bold cyan]: "
            f"Effective DPS {data['full_dps_before']:,.1f} -> {data['full_dps_after']:,.1f} "
            f"({data['full_dps_pct']:+.1f}%) | "
            f"TotalEHP {data['total_ehp_before']:,.1f} -> {data['total_ehp_after']:,.1f} "
            f"({data['total_ehp_pct']:+.1f}%) | "
            f"Spirit Δ={data['spirit_unreserved_delta']:+d}"
        )

    _run_cli(json_output, _compute, _render)


def pob_weights_cmd(
    equip_slot: Annotated[
        str, typer.Option("--equip-slot", help="PoB2 equipment slot (e.g. 'Weapon 1', 'Amulet').")
    ],
    objective: Annotated[
        str, typer.Option("--objective", help="Weighting objective: balanced, dps, or ehp.")
    ] = "balanced",
    max_exalted: Annotated[
        float | None,
        typer.Option("--max-exalted", help="Optional max Exalted budget in trade2 filter."),
    ] = None,
    securable_only: Annotated[
        bool,
        typer.Option(
            "--securable-only/--include-whisper",
            help="Query buyout listings by default (pass --include-whisper to include whispers).",
        ),
    ] = True,
    league: Annotated[str, typer.Option("--league", help="Target PoE2 league.")] = DEFAULT_LEAGUE,
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    json_output: JsonOpt = False,
) -> None:
    """Compute marginal PoB2 stat weights for an equipment slot and generate a trade2 filter."""

    def _compute() -> dict[str, Any]:
        svc = get_build_service()
        ensure_pob_slot_loaded(svc, slot=slot, require_existing=True)
        metric = normalize_pob_objective(objective)
        weights = svc.compute_slot_trade_weights(
            equip_slot,
            build_slot=slot,
            metric=metric,
            league=league,
            max_price_exalted=max_exalted,
            securable_only=securable_only,
        )
        return weights.model_dump(mode="json")

    def _render(data: dict[str, Any]) -> None:
        table = Table(
            title=f"Marginal Stat Weights — {data['equipment_slot']} ({data['objective']})"
        )
        table.add_column("Stat ID", style="dim")
        table.add_column("Stat")
        table.add_column("Weight", justify="right")
        table.add_column("DPS/unit", justify="right")
        table.add_column("EHP/unit", justify="right")
        for w in data.get("weights", [])[:15]:
            table.add_row(
                w["stat_id"],
                w["stat_label"],
                f"{w['weight']:.3f}",
                f"{w['dps_per_unit']:.2f}",
                f"{w['ehp_per_unit']:.2f}",
            )
        console.print(table)

    _run_cli(json_output, _compute, _render)


def pob_nodes_cmd(
    mode: Annotated[
        str,
        typer.Option(
            "--mode",
            help="Ranking mode: perPoint, total, anoint, megalomaniac, or search.",
        ),
    ] = "perPoint",
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    top: Annotated[
        int, typer.Option("--top", help="Number of top notables/anoints/combos to return.")
    ] = 10,
    stat: Annotated[
        str, typer.Option("--stat", help="Target PoB2 stat (FullDPS or TotalEHP).")
    ] = "FullDPS",
    max_dist: Annotated[
        int, typer.Option("--max-dist", help="Max passive pathing distance for perPoint/total.")
    ] = 8,
    include_keystones: Annotated[
        bool, typer.Option("--include-keystones", help="Include Keystones in ranking.")
    ] = False,
    query: Annotated[
        str | None,
        typer.Option("--query", help="Stat or notable search query (for --mode search)."),
    ] = None,
    budget_points: Annotated[
        int,
        typer.Option("--budget-points", help="Passive point budget for multi-cluster pathing."),
    ] = 0,
    max_exalted: Annotated[
        float | None,
        typer.Option("--max-exalted", help="Optional max price in Exalted (megalomaniac mode)."),
    ] = None,
    securable_only: Annotated[
        bool,
        typer.Option(
            "--securable-only/--include-whisper",
            help="Query buyout listings by default in megalomaniac mode.",
        ),
    ] = True,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Rank reachable notables, anoints, Megalomaniac combos, or search/path the passive tree."""

    def _compute() -> dict[str, Any]:
        if mode not in ("perPoint", "total", "anoint", "megalomaniac", "search"):
            raise ValueError(
                f"Invalid --mode {mode!r}; expected perPoint, total, anoint, "
                "megalomaniac, or search."
            )
        svc = get_build_service()
        ensure_pob_slot_loaded(svc, slot=slot, require_existing=True)
        if mode == "search" or query:
            if not query:
                raise ValueError(
                    "Pass --query (e.g. 'Chaos Resistance' or '格挡') with --mode search."
                )
            rep = svc.search_passive_tree(
                query,
                slot=slot,
                max_path_dist=max(max_dist, 30),
                top_n=top,
                budget_points=budget_points,
            )
            out = rep.model_dump(mode="json")
            out["mode"] = "search"
            return out
        if mode == "megalomaniac":
            rep = svc.find_megalomaniac_upgrades(
                slot=slot,
                stat=stat,
                top_notables=max(top, 15),
                top_combos=top,
                max_exalted=max_exalted,
                securable_only=securable_only,
                league=league,
            )
            out = rep.model_dump(mode="json")
            out["mode"] = "megalomaniac"
            return out
        nodes = svc.rank_passive_upgrades(
            slot=slot,
            mode=mode,  # type: ignore[arg-type]
            stat=stat,
            max_path_dist=max_dist,
            top_n=top,
            include_keystones=include_keystones,
        )
        return {
            "slot": slot,
            "mode": mode,
            "stat": stat,
            "count": len(nodes),
            "upgrades": [n.model_dump(mode="json") for n in nodes],
        }

    def _render(data: dict[str, Any]) -> None:
        if data.get("mode") == "search":
            table = Table(title=f"Passive Tree Search ({data.get('resolved_query')})")
            table.add_column("Notable", style="bold cyan")
            table.add_column("Dist", justify="right")
            table.add_column("DPS Δ", justify="right")
            for n in data.get("matches", []):
                dist = "-" if n["path_dist"] is None else str(n["path_dist"])
                table.add_row(n["name"], dist, f"{n['full_path_delta']:+,.1f}")
            console.print(table)
            if data.get("planned_notables"):
                console.print(
                    f"[green]Planned Path ({data['points_used']} pts)[/green]: "
                    + " -> ".join(data["planned_notables"])
                )
            return
        if data.get("mode") == "megalomaniac":
            table = Table(title=f"Top Megalomaniac 2-Notable Combos ({data['stat']})")
            table.add_column("Notables", style="bold cyan")
            table.add_column("Est Δ", justify="right")
            table.add_column("Est %", justify="right")
            for c in data.get("top_2_notable_combos", [])[:10]:
                table.add_row(
                    " + ".join(c["notables"]),
                    f"{c['combined_delta']:+,.1f}",
                    f"{c['combined_pct']:+.2f}%",
                )
            console.print(table)
            if data.get("trade_url"):
                console.print(f"[green]Trade2 URL[/green]: {data['trade_url']}")
            return
        table = Table(title=f"Top Passive Upgrades ({data['mode']} | {data['stat']})")
        table.add_column("Notable", style="bold cyan")
        table.add_column("Dist", justify="right")
        table.add_column("Full Δ", justify="right")
        table.add_column("Per-Pt %", justify="right")
        for n in data.get("upgrades", []):
            dist = "-" if n["path_dist"] is None else str(n["path_dist"])
            table.add_row(
                n["name"], dist, f"{n['full_path_delta']:+,.1f}", f"{n['per_point_pct']:+.2f}%"
            )
        console.print(table)

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_runes_cmd(
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    objective: Annotated[
        str,
        typer.Option("--objective", help="Socket priority: balanced, dps, ehp, spirit, rarity."),
    ] = "balanced",
    max_budget: Annotated[
        float | None,
        typer.Option("--max-budget", help="Optional max Exalted budget for Runes/Soul Cores."),
    ] = None,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    offline_prices: Annotated[
        bool, typer.Option("--offline-prices", help="Skip live economy quotes.")
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Solve Resist Tetris & optimal Armour/Weapon Rune and Soul Core sockets in PoB2."""

    def _compute() -> dict[str, Any]:
        if objective not in ("balanced", "dps", "ehp", "spirit", "rarity"):
            raise ValueError(
                f"Invalid --objective {objective!r}; "
                "expected balanced, dps, ehp, spirit, or rarity."
            )
        svc = get_build_service()
        ensure_pob_slot_loaded(svc, slot=slot, require_existing=True)
        return svc.optimize_rune_sockets(
            slot=slot,
            objective=objective,  # type: ignore[arg-type]
            max_budget_exalted=max_budget,
            league=league,
            offline_prices=offline_prices,
        ).model_dump(mode="json")

    def _render(data: dict[str, Any]) -> None:
        table = Table(
            title=f"Rune & Soul Core Socket Plan ({data['slot_name']} | {data['objective']})"
        )
        table.add_column("Slot", style="cyan")
        table.add_column("Augment", style="bold")
        table.add_column("Qty", justify="right")
        table.add_column("Purpose")
        table.add_column("Est Ex", justify="right")
        for r in data.get("recommendations", []):
            cost_s = (
                f"{r['total_cost_exalted']:,.1f}"
                if r.get("total_cost_exalted") is not None
                else "-"
            )
            table.add_row(
                r["equipment_slot"],
                r["augment_name"],
                str(r["sockets_allocated"]),
                r["purpose"],
                cost_s,
            )
        console.print(table)
        cost_val = data.get("estimated_total_cost_exalted")
        cost_str = f"{cost_val:,.1f} ex" if isinstance(cost_val, (int, float)) else "unavailable"
        console.print(
            f"PoB2 Verified Δ: DPS {data['pob_verified_dps_delta']:+,.1f} | "
            f"EHP {data['pob_verified_ehp_delta']:+,.1f} | "
            f"Est Cost: {cost_str}"
        )

    _run_cli(json_output, _compute, _render)


def pob_calc_breakdown_cmd(
    query: Annotated[
        str,
        typer.Argument(
            help="PoB2 stat or alias (e.g. FullDPS, ManaCost, EnergyShield, CritChance, Spirit)."
        ),
    ] = "FullDPS",
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    skill_group: Annotated[
        int | None,
        typer.Option("--skill-group", help="Optional 1-based socket group override."),
    ] = None,
    max_mods: Annotated[
        int, typer.Option("--max-mods", help="Maximum modifier provenance rows to return.")
    ] = 40,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Explain exact PoB2 calculation formulas & modifier provenance (BASE/INC/MORE/FLAG)."""

    def _compute() -> dict[str, Any]:
        return execute_pob_calc_breakdown(
            query=query,
            slot=slot,
            skill_group=skill_group,
            max_mods=max_mods,
        )

    def _render(data: dict[str, Any]) -> None:
        console.print(
            f"[bold cyan]PoB2 Calc Breakdown — {data['query']}[/bold cyan] "
            f"[{data['slot']} | Group #{data['skill_group']}: {data['active_skill_name']} | "
            f"mods={data['modifier_count_total']}]"
        )
        for w in data.get("warnings", []):
            console.print(f"  [yellow]Warning:[/yellow] {w}")
        for bn in data.get("bottlenecks", []):
            console.print(f"  [magenta]Bottleneck:[/magenta] {bn}")
        for st in data.get("matched_stats", [])[:6]:
            console.print(f"  • [bold]{st['key']}[/bold] = {st['value']}")
            for ln in st.get("lines", [])[:4]:
                console.print(f"      {ln}")
        if data.get("source_totals"):
            table = Table(title="Modifier Totals by Source")
            table.add_column("Source", style="bold cyan")
            table.add_column("Count", justify="right")
            table.add_column("BASE", justify="right")
            table.add_column("INC %", justify="right")
            table.add_column("MORE %", justify="right")
            for s in data["source_totals"]:
                table.add_row(
                    s["source_type"],
                    str(s["mod_count"]),
                    f"{s['base_total']:,.2f}",
                    f"{s['inc_total']:+.1f}%",
                    f"{s['more_pct']:+.2f}%",
                )
            console.print(table)

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_supports_cmd(
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    group_index: Annotated[
        int | None,
        typer.Option("--group", help="1-based socket group index (defaults to mainSkill)."),
    ] = None,
    replace_gem_slot: Annotated[
        int | None,
        typer.Option(
            "--replace-slot",
            help="1-based support ordinal to replace instead of appending.",
        ),
    ] = None,
    replace_gem: Annotated[
        str | None,
        typer.Option("--replace-gem", help="Existing support gem name substring to swap out."),
    ] = None,
    best_swap: Annotated[
        bool,
        typer.Option(
            "--best-swap",
            help="When 5/5 supports are filled, auto-replace the weakest socketed support.",
        ),
    ] = False,
    dewater: Annotated[
        bool,
        typer.Option(
            "--dewater",
            help="Rank supports against dewatered sustainable Pinnacle config (non-destructive).",
        ),
    ] = False,
    max_tier: Annotated[
        int | None,
        typer.Option("--max-tier", help="Maximum Uncut Support Gem Tier (1-5)."),
    ] = None,
    include_lineage: Annotated[
        bool,
        typer.Option("--lineage/--no-lineage", help="Include PoE2 Lineage Support Gems."),
    ] = True,
    exclude_lineage_conflicts: Annotated[
        bool,
        typer.Option(
            "--exclude-conflicts",
            help="Hide Lineage Supports already socketed in another skill group (copy=1).",
        ),
    ] = False,
    top: Annotated[
        int, typer.Option("--top", help="Number of top support gem candidates to return.")
    ] = 15,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Rank compatible PoE2 0.5.5 Support Gems (Tier I-III + Lineage) with Mana/Spirit checks."""

    def _compute() -> dict[str, Any]:
        return execute_pob_supports(
            slot=slot,
            group_index=group_index,
            replace_gem_slot=replace_gem_slot,
            replace_gem=replace_gem,
            best_swap=best_swap,
            dewater=dewater,
            max_tier=max_tier,
            include_lineage=include_lineage,
            exclude_lineage_conflicts=exclude_lineage_conflicts,
            top_n=top,
        )

    def _render(data: dict[str, Any]) -> None:
        for w in data.get("warnings", []):
            console.print(f"[yellow]Warning:[/yellow] {w}")
        cur_supps = ", ".join(data.get("current_supports", [])) or "none"
        table = Table(
            title=(
                f"Support Gem Ranking — {data['active_skill_label']} "
                f"(Group #{data['group_index']} | current={cur_supps})"
            )
        )
        table.add_column("Support Gem", style="bold cyan")
        table.add_column("Tier", justify="right")
        table.add_column("DPS %", justify="right")
        table.add_column("Mana", justify="right")
        table.add_column("Notes")
        for c in data.get("candidates", []):
            t_lbl = "Lineage" if c["is_lineage"] else f"T{c['support_tier'] or '?'}"
            notes: list[str] = []
            if c.get("already_socketed"):
                notes.append("equipped")
            if c.get("replaces_gem"):
                notes.append(f"replaces {c['replaces_gem']}")
            if c.get("lineage_conflict_skill"):
                notes.append(f"CONFLICT:{c['lineage_conflict_skill']}")
            if not c.get("mana_sustainable_after", True):
                notes.append("mana-unsustainable")
            if c.get("spirit_overflow"):
                notes.append("spirit-overflow")
            elif c.get("spirit_already_overflowing"):
                notes.append("spirit-already-over")
            if not c.get("attributes_met_after", True):
                notes.append("attr-short")
            table.add_row(
                c["name"],
                t_lbl,
                f"{c['dps_pct']:+.2f}%",
                f"{c['mana_cost_after']:.1f}",
                ", ".join(notes) or "ok",
            )
        console.print(table)

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_radius_jewels_cmd(
    jewel_name: Annotated[
        str,
        typer.Option(
            "--jewel",
            help="Radius jewel type ('Controlled Metamorphosis' or 'Against the Darkness').",
        ),
    ] = "Controlled Metamorphosis",
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    stat: Annotated[
        str, typer.Option("--stat", help="Target PoB2 stat (FullDPS or TotalEHP).")
    ] = "FullDPS",
    max_dist: Annotated[
        int,
        typer.Option(
            "--max-dist",
            help="Maximum passive pathing distance to unallocated sockets.",
        ),
    ] = 10,
    top: Annotated[
        int, typer.Option("--top", help="Number of top socket × ring combinations to return.")
    ] = 10,
    json_output: JsonOpt = False,
) -> None:
    """Rank Passive Tree Jewel Sockets & rings for Controlled Metamorphosis / Against Darkness."""

    def _compute() -> dict[str, Any]:
        return execute_pob_radius_jewels(
            jewel_name=jewel_name,
            slot=slot,
            stat=stat,
            max_path_dist=max_dist,
            top_n=top,
        )

    def _render(data: dict[str, Any]) -> None:
        if data["measurement"] == "passive_allocation":
            console.print(
                "Projected gain from the listed passives, before replacing the socketed jewel."
            )
        for roll in data["sample_rolls"]:
            console.print(f"Sample roll: {roll}")
        table = Table(title=f"Radius Jewel Optimizer — {data['jewel_name']} ({data['stat']})")
        table.add_column("Socket", style="bold cyan")
        table.add_column("Ring")
        table.add_column("Pts", justify="right")
        table.add_column("Gain %", justify="right")
        table.add_column("%/Pt", justify="right")
        table.add_column("Notables")
        for c in data.get("candidates", []):
            table.add_row(
                f"#{c['socket_node_id']}{' (alloc)' if c['socket_allocated'] else ''}",
                c["ring_label"],
                str(c["total_points_spent"]),
                f"{c['pct']:+.2f}%",
                f"{c['per_point_pct']:+.2f}%",
                ", ".join(c.get("ring_notables", [])[:4]),
            )
        console.print(table)

    _run_cli(json_output, _compute, _render)


def pob_what_if_cmd(
    slot: Annotated[str, typer.Option("--slot", help="Target PoB2 build slot.")] = "main",
    equip: Annotated[
        list[str] | None,
        typer.Option(
            "--equip",
            help="Equip override as 'Slot=ItemTextOrFilePath' (repeatable across multiple slots).",
        ),
    ] = None,
    edit_slot: Annotated[
        str | None,
        typer.Option("--edit-slot", help="Existing equipped slot to edit in place."),
    ] = None,
    add_mod: Annotated[
        list[str] | None,
        typer.Option(
            "--add-mod",
            help="Explicit modifier line to append to --edit-slot (repeatable).",
        ),
    ] = None,
    remove_mod: Annotated[
        list[str] | None,
        typer.Option(
            "--remove-mod",
            help="Substring of explicit mod line(s) to strip on --edit-slot.",
        ),
    ] = None,
    set_quality: Annotated[
        int | None,
        typer.Option("--set-quality", help="Override Quality % on --edit-slot."),
    ] = None,
    alloc_node: Annotated[
        list[int] | None,
        typer.Option("--alloc-node", help="Passive node ID to allocate (repeatable)."),
    ] = None,
    dealloc_node: Annotated[
        list[int] | None,
        typer.Option("--dealloc-node", help="Passive node ID to deallocate (repeatable)."),
    ] = None,
    config_kv: Annotated[
        list[str] | None,
        typer.Option("--config", help="Config key=value override (repeatable)."),
    ] = None,
    borrow_from: Annotated[
        str | None,
        typer.Option("--borrow-from", help="Reference PoB2 slot to transplant pieces from."),
    ] = None,
    borrow_slot: Annotated[
        list[str] | None,
        typer.Option(
            "--borrow-slot",
            help="Equipment slot to transplant from --borrow-from (repeatable).",
        ),
    ] = None,
    borrow_main_skill: Annotated[
        bool,
        typer.Option(
            "--borrow-main-skill",
            help="Also transplant mainSkill gem links from --borrow-from.",
        ),
    ] = False,
    scenario_matrix: Annotated[
        bool,
        typer.Option(
            "--scenario-matrix",
            help="Evaluate across configured, sustainable_pinnacle, and mapping_clear scenarios.",
        ),
    ] = False,
    apply: Annotated[
        bool,
        typer.Option("--apply", help="Persistently commit the simulated changes to --slot."),
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Run compound PoB2 what-if simulations (multi-slot, mod edits, passives, ref borrowing)."""

    def _compute() -> dict[str, Any]:
        return execute_pob_what_if(
            slot=slot,
            equip_items=equip,
            edit_slot=edit_slot,
            add_mod_lines=add_mod,
            remove_mod_substrings=remove_mod,
            set_quality=set_quality,
            alloc_node_ids=alloc_node,
            dealloc_node_ids=dealloc_node,
            set_config=config_kv,
            borrow_from_slot=borrow_from,
            borrow_slots=borrow_slot,
            borrow_main_skill=borrow_main_skill,
            include_scenario_matrix=scenario_matrix,
            apply=apply,
        )

    def _render(data: dict[str, Any]) -> None:
        base_st = data["baseline_stats"]
        after_st = data["after_stats"]
        sp_delta = int(after_st["spirit_unreserved"]) - int(base_st["spirit_unreserved"])
        console.print(
            f"[bold cyan]PoB2 What-If Simulation[/bold cyan] "
            f" {data['slot']} ({'applied' if data['applied'] else 'preview'})"
        )
        console.print(
            f"  Effective DPS  {base_st['effective_dps']:,.1f} -> "
            f"[bold green]{after_st['effective_dps']:,.1f}[/bold green] "
            f"({data['effective_dps_pct']:+.2f}%)"
        )
        console.print(
            f"  Total EHP  {base_st['total_ehp']:,.1f} -> "
            f"[bold]{after_st['total_ehp']:,.1f}[/bold] "
            f"({data['total_ehp_pct']:+.2f}%) | Spirit Δ={sp_delta:+d}"
        )
        for attr in data.get("piece_attributions", []):
            console.print(
                f"    • {attr['label']} alone  DPS {attr['effective_dps_pct']:+.2f}%, "
                f"EHP {attr['total_ehp_pct']:+.2f}%"
            )
        if data["interaction_effective_dps_delta"] is not None:
            console.print(
                f"  Interaction  DPS {data['interaction_effective_dps_delta']:+,.2f}, "
                f"EHP {data['interaction_total_ehp_delta']:+,.2f}"
            )
        for warning in data["warnings"]:
            console.print(warning, markup=False)
        for sc in data.get("scenario_matrix", []):
            console.print(
                f"    {sc['scenario']}  DPS={sc['effective_dps']:,.1f} | EHP={sc['total_ehp']:,.1f}"
            )

    _run_cli(json_output, _compute, _render)
