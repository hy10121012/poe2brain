# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from typing import Annotated, Any

import typer
from rich.table import Table

from poe2brain.cli_commands.common import (
    JsonOpt,
    _run_cli,
    console,
)
from poe2brain.config import DEFAULT_LEAGUE
from poe2brain.knowledge.zh_aliases import (
    require_text_for_socket_query,
)
from poe2brain.mcp_server import (
    execute_scan_arbitrage,
    get_economy_service,
)

econ_app = typer.Typer(
    help="Pillar 3a: Live PoE2 currency & unique economy (Exalted = 1.0).", no_args_is_help=True
)


@econ_app.command("price")
def econ_price_cmd(
    query: Annotated[
        str, typer.Argument(help="Currency, Omen, Essence, Bone, Rune, Gem, or Unique name/slug.")
    ],
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    category: Annotated[
        str | None, typer.Option("--category", help="Optional category filter.")
    ] = None,
    json_output: JsonOpt = False,
) -> None:
    """Look up live PoE2 CurrencyQuote normalized to {exalted, chaos, divine} (Exalted = 1.0)."""

    def _compute() -> dict[str, Any]:
        require_text_for_socket_query(query)
        econ = get_economy_service()
        rates = econ.get_reference_rates(league)
        quote = econ.get_price(query, league=league, category=category)
        if quote is None:
            matches = econ.search_prices(query, league=league, category=category, limit=5)
            if not matches:
                raise KeyError(f"No quote found for {query!r} in {league!r}.")
            quote = matches[0]
        out = quote.model_dump(mode="json")
        out["reference_rates"] = {
            "exalted": 1.0,
            "chaos_exalted": rates.chaos_exalted,
            "divine_exalted": rates.divine_exalted,
        }
        return out

    def _render(data: dict[str, Any]) -> None:
        div_str = f"{data['divine']:.4f} Div" if data.get("divine") is not None else "-"
        chg_str = f"{data['change_7d_pct']:+.1f}%" if data.get("change_7d_pct") is not None else "-"
        console.print(
            f"[bold cyan]{data['name']}[/bold cyan] ({data['league']} | {data['category']}): "
            f"[bold green]{data['exalted']:,.2f} Ex[/bold green] "
            f"({div_str} | 7d: {chg_str} | src: {data['source']})"
        )

    _run_cli(json_output, _compute, _render)


@econ_app.command("rates")
def econ_rates_cmd(
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
) -> None:
    """Show live Exalted / Chaos / Divine reference ratios and active PoE2 leagues."""

    def _compute() -> dict[str, Any]:
        econ = get_economy_service()
        rates = econ.get_reference_rates(league)
        leagues = econ.list_leagues()
        return {
            "rates": rates.model_dump(mode="json"),
            "leagues": [lg.model_dump(mode="json") for lg in leagues],
        }

    def _render(data: dict[str, Any]) -> None:
        r = data["rates"]
        console.print(
            f"[bold cyan]{r['league']} Reference Rates[/bold cyan] (Base: Exalted = 1.0): "
            f"1 Divine = [bold green]{r['divine_exalted']:.1f} Ex[/bold green] "
            f"({r['chaos_per_divine']:.2f} Chaos) | "
            f"1 Chaos = [bold]{r['chaos_exalted']:.2f} Ex[/bold]"
        )

    _run_cli(json_output, _compute, _render)


@econ_app.command("scan")
def econ_scan_cmd(
    category: Annotated[
        str | None,
        typer.Option(
            "--category",
            help="Optional category filter (ritual, essences, abyss, runes, unique, etc.).",
        ),
    ] = None,
    min_volume_divine: Annotated[
        float, typer.Option("--min-volume-divine", help="Minimum exchange liquidity in Divines.")
    ] = 5.0,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Max opportunities to return.")] = 20,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
) -> None:
    """Scan high-liquidity PoE2 exchange movers, cross-source spreads, and chanceable Uniques."""

    def _compute() -> dict[str, Any]:
        econ = get_economy_service()
        rates = econ.get_reference_rates(league)
        opps = econ.scan_market_opportunities(
            league=league,
            category=category,
            min_volume_divine=min_volume_divine,
            limit=limit,
        )
        return {
            "league": league,
            "category": category,
            "min_volume_divine": min_volume_divine,
            "divine_exalted": rates.divine_exalted,
            "chaos_exalted": rates.chaos_exalted,
            "count": len(opps),
            "opportunities": [o.model_dump(mode="json") for o in opps],
        }

    def _render(data: dict[str, Any]) -> None:
        min_vol = data["min_volume_divine"]
        table = Table(title=f"Market Opportunities — {data['league']} (min vol={min_vol} Div)")
        table.add_column("Kind", style="cyan")
        table.add_column("Item", style="bold")
        table.add_column("Price (Ex)", justify="right")
        table.add_column("Vol (Div)", justify="right")
        table.add_column("7d %", justify="right")
        for opp in data.get("opportunities", []):
            vol_s = f"{opp['volume_divine']:.1f}" if opp.get("volume_divine") is not None else "-"
            chg_s = f"{opp['change_7d_pct']:+.1f}%" if opp.get("change_7d_pct") is not None else "-"
            table.add_row(opp["kind"], opp["name"], f"{opp['exalted']:,.1f}", vol_s, chg_s)
        console.print(table)

    _run_cli(json_output, _compute, _render)


@econ_app.command("bosses")
def econ_bosses_cmd(
    encounter: Annotated[
        str | None,
        typer.Option(
            "--encounter",
            help="Optional filter (arbiter, xesht, simulacrum, king, olroth, sekhema, chaos).",
        ),
    ] = None,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    force_refresh: Annotated[
        bool, typer.Option("--refresh", help="Force live economy refresh.")
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Compare live PoE2 0.5.5 Pinnacle Boss & Trial entry costs against chase unique drops."""

    def _compute() -> dict[str, Any]:
        econ = get_economy_service()
        return econ.compare_boss_ev(
            league=league,
            encounter=encounter,
            force_refresh=force_refresh,
        )

    def _render(data: dict[str, Any]) -> None:
        div_ex = data["divine_exalted"]
        table = Table(
            title=f"Pinnacle Boss & Trial Ticket EV — {data['league']} (1 Div = {div_ex:.0f} ex)"
        )
        table.add_column("Encounter", style="bold cyan")
        table.add_column("Entry (Div)", justify="right")
        table.add_column("Top Drop", style="green")
        table.add_column("Drop (Div)", justify="right")
        table.add_column("Ratio", justify="right")
        table.add_column("Variance")
        for enc in data.get("encounters", []):
            ent_s = (
                f"{enc['entry_cost_divine']:.2f}"
                if enc.get("entry_cost_divine") is not None
                else "N/A"
            )
            drp_s = (
                f"{enc['top_standard_drop_divine']:.2f}"
                if enc.get("top_standard_drop_divine") is not None
                else "-"
            )
            rat_s = (
                f"{enc['jackpot_to_ticket_ratio']:.1f}x"
                if enc.get("jackpot_to_ticket_ratio") is not None
                else "-"
            )
            table.add_row(
                enc["name"],
                ent_s,
                enc.get("top_standard_drop") or "-",
                drp_s,
                rat_s,
                enc["variance"],
            )
        console.print(table)

    _run_cli(json_output, _compute, _render)


@econ_app.command("farming")
def econ_farming_cmd(
    stage: Annotated[
        str,
        typer.Option(
            "--stage",
            help="League progression stage: day1 | early | mid | endgame.",
        ),
    ] = "early",
    budget: Annotated[
        str | None,
        typer.Option(
            "--budget",
            help="Optional starting capital in Exalted or Divines (e.g. '100', '5d').",
        ),
    ] = None,
    focus: Annotated[
        str,
        typer.Option(
            "--focus",
            help="Farming preference: balanced | steady | jackpot | speed.",
        ),
    ] = "balanced",
    slot: Annotated[
        str | None,
        typer.Option(
            "--slot",
            help="Optional persisted PoB2 slot (e.g. 'main') to score build fit, IIR, and safety.",
        ),
    ] = None,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    force_refresh: Annotated[
        bool, typer.Option("--refresh", help="Force live economy refresh.")
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Rank Patch 0.5.5 league-start & Atlas farming loops with live prices & optional PoB2 fit."""

    def _compute() -> dict[str, Any]:
        from poe2brain.mcp_server import execute_farming_strategy

        return execute_farming_strategy(
            stage=stage,
            budget=budget,
            focus=focus,
            slot=slot,
            league=league,
            force_refresh=force_refresh,
        )

    def _render(data: dict[str, Any]) -> None:
        div_ex = data["divine_exalted"]
        bp = data.get("build_profile")
        if bp:
            console.print(
                f"[bold cyan]Build Fit Profile ({bp['slot']}):[/bold cyan] "
                f"{bp['ascendancy']} Lv{bp['level']} {bp['main_skill']} | "
                f"DPS={bp['effective_dps']:,.0f} | EHP={bp['total_ehp']:,.0f} | "
                f"PhysMH={bp['phys_max_hit']:,.0f} | MS={bp['movement_speed_mod']:.2f}x | "
                f"IIR={bp['item_rarity_pct']:+.0f}%"
            )
        table = Table(
            title=(
                f"PoE2 0.5.5 Farming Strategies — {data['league']} "
                f"(stage={data['stage']} | focus={data['focus']} | 1 Div = {div_ex:.0f} ex)"
            )
        )
        table.add_column("#", justify="right")
        table.add_column("Strategy", style="bold cyan")
        table.add_column("Score", justify="right", style="green")
        table.add_column("Atlas Master", style="yellow")
        table.add_column("Top Drop", style="magenta")
        table.add_column("Variance")
        for s in data.get("strategies", []):
            top_drop = (
                f"{s['top_payout_item']} ({s['top_payout_divine']:.1f}d)"
                if s.get("top_payout_item") and s.get("top_payout_divine") is not None
                else "-"
            )
            table.add_row(
                str(s["rank"]),
                s["name"],
                f"{s['score']:.1f}",
                s["atlas_master"],
                top_drop,
                s["variance"],
            )
        console.print(table)

    _run_cli(json_output, _compute, _render)


@econ_app.command("arbitrage")
def econ_arbitrage_cmd(
    budget: Annotated[
        str | None,
        typer.Option(
            "--budget",
            help=(
                "Unified capital budget: e.g. '500' (Exalted) or '5d' (Divines). "
                "Caps scan investment or sets starting bankroll in ladder mode."
            ),
        ),
    ] = None,
    gold: Annotated[
        int | None,
        typer.Option(
            "--gold",
            help="Unified Gold cap (max/cycle in scan mode, or total Gold in ladder mode).",
        ),
    ] = None,
    min_volume_divine: Annotated[
        float,
        typer.Option("--min-volume-divine", help="Minimum leg liquidity in Divines."),
    ] = 2.0,
    min_roi_pct: Annotated[
        float, typer.Option("--min-roi-pct", help="Minimum gross ROI percentage.")
    ] = 5.0,
    max_investment_divine: Annotated[
        float | None,
        typer.Option("--max-investment-divine", help="Maximum per-cycle capital in Divines."),
    ] = None,
    max_gold: Annotated[
        int | None,
        typer.Option("--max-gold", help="Maximum Alva Gold tax per cycle."),
    ] = None,
    ladder_start_exalted: Annotated[
        float | None,
        typer.Option(
            "--ladder-start-exalted",
            help="Build a multi-rung compounding ladder starting from this Exalted bankroll.",
        ),
    ] = None,
    gold_budget: Annotated[
        int | None,
        typer.Option("--gold-budget", help="Total Gold budget for compounding ladder mode."),
    ] = None,
    ladder_target_divine: Annotated[
        float | None,
        typer.Option("--ladder-target-divine", help="Target bankroll in Divines for ladder mode."),
    ] = None,
    live_books: Annotated[
        bool,
        typer.Option(
            "--live-books/--no-live-books",
            help="Probe live online /api/trade2/exchange order books and triangular cycles.",
        ),
    ] = True,
    encounter_gated: Annotated[
        bool,
        typer.Option(
            "--encounter-gated/--no-encounter-gated",
            help="Include encounter-gated Kalguuran Remnant recipes alongside hideout plays.",
        ),
    ] = True,
    limit: Annotated[
        int, typer.Option("--limit", "-n", help="Maximum arbitrage opportunities to return.")
    ] = 25,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
) -> None:
    """Scan PoE2 0.5.5 conversions/spreads or build a Gold-disciplined compounding ladder."""

    def _compute() -> dict[str, Any]:
        return execute_scan_arbitrage(
            budget=budget,
            gold=gold,
            min_volume_divine=min_volume_divine,
            min_roi_pct=min_roi_pct,
            max_investment_divine=max_investment_divine,
            max_gold_per_cycle=max_gold,
            starting_exalted=ladder_start_exalted,
            gold_budget=gold_budget,
            target_divine=ladder_target_divine,
            live_books=live_books,
            include_encounter_gated=encounter_gated,
            limit=limit,
            league=league,
        )

    def _render(data: dict[str, Any]) -> None:
        if "rungs" in data:
            table = Table(
                title=(
                    f"PoE2 Compounding Ladder — {data['league']} "
                    f"({data['starting_exalted']:.0f} Ex -> "
                    f"{data['final_bankroll_divine']:.2f} Div | "
                    f"Gold {data['total_gold_spent']:,}/{data['gold_budget']:,})"
                )
            )
            table.add_column("Rung", justify="right", style="cyan")
            table.add_column("Play", style="bold")
            table.add_column("Cycles", justify="right")
            table.add_column("End (Div)", justify="right", style="green")
            table.add_column("Gold Used", justify="right")
            for rg in data.get("rungs", []):
                table.add_row(
                    str(rg["rung_index"]),
                    str(rg["title"])[:60],
                    f"{rg['cycles_executed']}x",
                    f"{rg['ending_bankroll_divine']:.2f}",
                    f"{rg['gold_spent_on_rung']:,}",
                )
            console.print(table)
            return

        table = Table(
            title=(
                f"PoE2 Arbitrage Scanner — {data['league']} "
                f"(1 Div = {data['divine_exalted']:.1f} Ex, "
                f"1 Chaos = {data['chaos_exalted']:.2f} Ex)"
            )
        )
        table.add_column("Mechanism", style="cyan")
        table.add_column("Title", style="bold")
        table.add_column("Profit (Div)", justify="right", style="green")
        table.add_column("ROI %", justify="right")
        table.add_column("Ex / 10k Gold", justify="right")
        for opp in data.get("opportunities", [])[:15]:
            table.add_row(
                str(opp["mechanism"]),
                str(opp["title"])[:64],
                f"{opp['gross_profit_divine']:+.2f}",
                f"{opp['roi_pct']:+.1f}%",
                f"{opp['profit_ex_per_10k_gold']:,.1f}",
            )
        console.print(table)
        for trap in data.get("trap_warnings", [])[:5]:
            console.print(
                f"  [yellow]Trap ({trap['kind']} — {trap['item_or_pair']}):[/yellow] "
                f"{trap['explanation']}"
            )

    _run_cli(json_output, _compute, _render)
