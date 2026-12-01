# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from pydantic import TypeAdapter
from rich.table import Table

from poe2brain.cli_commands.common import (
    JsonOpt,
    _read_item_input,
    _run_cli,
    console,
)
from poe2brain.config import DEFAULT_LEAGUE
from poe2brain.knowledge.zh_aliases import (
    require_text_for_socket_query,
)
from poe2brain.mcp_server import (
    execute_find_upgrades,
    execute_plan_upgrades,
    execute_triage_dump,
    get_trade_advisor,
)
from poe2brain.pob.budget import BudgetObjective, BudgetOffer
from poe2brain.trade import parse_clipboard_item, parsed_item_to_pob2_text

trade_app = typer.Typer(
    help="Pillar 3b: PoE2 Ctrl+C item parser, price-checker, and live upgrade finder.",
    no_args_is_help=True,
)


@trade_app.command("parse")
def trade_parse_cmd(
    positional: Annotated[str | None, typer.Argument(help="Optional path or Ctrl+C text.")] = None,
    file_path: Annotated[
        Path | None, typer.Option("--file", "-f", help="Path to PoE2 Ctrl+C item file.")
    ] = None,
    text: Annotated[
        str | None, typer.Option("--text", "-t", help="Raw PoE2 Ctrl+C / Ctrl+Alt+C item text.")
    ] = None,
    json_output: JsonOpt = False,
) -> None:
    """Parse PoE2 Ctrl+C / Ctrl+Alt+C clipboard text into ParsedItem and PoB2 text."""

    def _compute() -> dict[str, Any]:
        raw_txt = _read_item_input(file_path=file_path, text=text, positional=positional)
        assert raw_txt is not None
        parsed = parse_clipboard_item(raw_txt)
        out = parsed.model_dump(mode="json")
        out["pob_item_text"] = parsed_item_to_pob2_text(parsed)
        return out

    def _render(data: dict[str, Any]) -> None:
        title = (
            f"{data['name']} {data['base_type']}".strip() if data.get("name") else data["base_type"]
        )
        console.print(
            f"[bold cyan]{title}[/bold cyan] [{data['rarity']}] "
            f"(Class: {data.get('item_class')} | ilvl: {data.get('item_level')} | "
            f"Rune Sockets: {data.get('rune_sockets')})"
        )
        for m in data.get("mods", []):
            console.print(f"  [{m['domain']}] {m['raw_text']}")

    _run_cli(json_output, _compute, _render)


@trade_app.command("check")
def trade_check_cmd(
    positional: Annotated[str | None, typer.Argument(help="Optional path or Ctrl+C text.")] = None,
    file_path: Annotated[
        Path | None, typer.Option("--file", "-f", help="Path to PoE2 Ctrl+C item file.")
    ] = None,
    text: Annotated[
        str | None, typer.Option("--text", "-t", help="Raw PoE2 Ctrl+C / Ctrl+Alt+C item text.")
    ] = None,
    securable_only: Annotated[
        bool,
        typer.Option(
            "--securable-only/--include-whisper",
            help="Query buyout listings by default (pass --include-whisper to include whispers).",
        ),
    ] = True,
    roll_tolerance: Annotated[
        float, typer.Option("--roll-tolerance", help="Minimum affix roll fraction (0.0..1.0).")
    ] = 0.9,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
) -> None:
    """Price-check a PoE2 item across live exchange and trade2 listings."""

    def _compute() -> dict[str, Any]:
        raw_txt = _read_item_input(file_path=file_path, text=text, positional=positional)
        assert raw_txt is not None
        require_text_for_socket_query(raw_txt)
        res = get_trade_advisor().price_check_item(
            raw_txt,
            league=league,
            roll_tolerance=roll_tolerance,
            securable_only=securable_only,
        )
        return res.model_dump(mode="json")

    def _render(data: dict[str, Any]) -> None:
        dist = data["distribution"]
        console.print(
            f"[bold cyan]Price Check ({data['league']})[/bold cyan] — "
            f"Est: [bold green]{data.get('estimated_exalted')} Ex[/bold green] "
            f"({data['total_matches']} total matches)"
        )
        min_ex = dist.get("securable_min_exalted") or dist.get("min_exalted")
        med_ex = dist.get("securable_median_exalted") or dist.get("median_exalted")
        n_list = dist["count_securable"] or dist["count_total"]
        console.print(f"  Market range: min={min_ex} Ex | median={med_ex} Ex ({n_list} listings)")
        console.print(f"  Valued: {data['valued_at']}")
        for listing in data["listings"]:
            if listing["indexed_at"]:
                console.print(
                    f"  {listing['price_amount']:g} {listing['price_currency']} | "
                    f"Indexed: {listing['indexed_at']}",
                    markup=False,
                )
        if dist.get("count_whisper", 0) > 0:
            console.print(
                f"  Including whispers: min={dist.get('min_exalted')} Ex | "
                f"median={dist.get('median_exalted')} Ex ({dist['count_whisper']} whisper)"
            )
        if data.get("trade_url"):
            console.print(f"  Trade URL: {data['trade_url']}")
        for w in data.get("fixer_warnings", []):
            console.print(f"  [yellow]Fixer Warning:[/yellow] {w}")

    _run_cli(json_output, _compute, _render)


@trade_app.command("upgrades")
def trade_upgrades_cmd(
    equip_slot: Annotated[
        str,
        typer.Option(
            "--equip-slot", help="Equipment slot (e.g. 'Weapon 1', 'Body Armour', 'Amulet')."
        ),
    ],
    max_exalted: Annotated[
        float | None, typer.Option("--max-exalted", help="Maximum budget in Exalted Orbs.")
    ] = 50.0,
    min_spirit: Annotated[
        int, typer.Option("--min-spirit", help="Minimum required Spirit on candidate items.")
    ] = 0,
    securable_only: Annotated[
        bool,
        typer.Option(
            "--securable-only/--include-whisper",
            help="Query buyout listings by default (pass --include-whisper to include whispers).",
        ),
    ] = True,
    slot: Annotated[str, typer.Option("--slot", help="Loaded PoB2 build slot name.")] = "main",
    build: Annotated[
        str | None,
        typer.Option("--build", help="Optional PoB2 code/URL/file to load into --slot first."),
    ] = None,
    objective: Annotated[
        str,
        typer.Option(
            "--objective", help="PoB2 ranking objective: FullDPS/dps, TotalEHP/ehp, or balanced."
        ),
    ] = "FullDPS",
    stat: Annotated[
        list[str] | None,
        typer.Option(
            "--stat",
            help="Required item stat, e.g. 'movement speed >= 25' or '+80 to maximum Life'.",
        ),
    ] = None,
    no_pob: Annotated[
        bool,
        typer.Option(
            "--no-pob", help="Skip headless PoB2 ranking and return raw trade2 candidates."
        ),
    ] = False,
    normalize_topoff: Annotated[
        bool,
        typer.Option(
            "--normalize-topoff/--no-normalize-topoff",
            help="Normalize uncrafted listings to +20% Quality & open Rune sockets.",
        ),
    ] = True,
    limit: Annotated[
        int, typer.Option("--limit", "-n", help="Max ranked listings to return.")
    ] = 10,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
) -> None:
    """Query live trade2 for slot upgrades and rank candidates via PoB2 GetMiscCalculator()."""

    def _compute() -> dict[str, Any]:
        return execute_find_upgrades(
            equip_slot=equip_slot,
            max_exalted=max_exalted,
            min_spirit=min_spirit,
            securable_only=securable_only,
            slot=slot,
            build_source=build,
            objective=objective,
            stat_filters=stat,
            no_pob=no_pob,
            normalize_craft_topoff=normalize_topoff,
            limit=limit,
            league=league,
        )

    def _render(data: dict[str, Any]) -> None:
        if "candidates" in data:
            max_ex = data.get("max_price_exalted")
            tot_m = data["total_market_matches"]
            console.print(
                f"[bold cyan]Live PoB2 Upgrades — {data['equipment_slot']}[/bold cyan] "
                f"(budget <= {max_ex} Ex | broad search matches={tot_m})"
            )
            if data.get("trade_url"):
                console.print(f"  Trade URL: {data['trade_url']}")
            for cand in data["candidates"]:
                lst = cand["listing"]
                diff = cand["upgrade_diff"]
                fee_s = f", Gold fee={lst['fee']}" if lst.get("fee") is not None else ""
                item_lbl = f"{lst.get('item_name') or ''} {lst['base_type']}".strip()
                topoff_s = ""
                if cand.get("top_off_applied"):
                    all_in = cand.get("effective_total_cost_exalted")
                    steps = ", ".join(cand["top_off_applied"])
                    topoff_s = f" | Top-off ({steps}) @ {all_in} Ex"
                console.print(
                    f"  #{cand['rank']} [{lst['sale_type']}] {item_lbl} — "
                    f"[bold green]{lst['price_exalted']} Ex[/bold green]{fee_s} | "
                    f"Effective DPS {diff['full_dps_pct']:+.1f}% "
                    f"({diff['full_dps_delta']:+,.1f}) | "
                    f"EHP {diff['total_ehp_pct']:+.1f}%{topoff_s}"
                )
                if cand["trade_url"] != data["trade_url"]:
                    console.print(f"     {cand['trade_url']}")
        else:
            console.print(
                f"[bold cyan]Trade Candidates — {data.get('equipment_slot')}[/bold cyan] "
                f"({len(data.get('listings', []))} fetched, url={data.get('trade_url')})"
            )
            for lst in data.get("listings", [])[:10]:
                item_lbl = f"{lst.get('item_name') or ''} {lst['base_type']}".strip()
                console.print(f"  • [{lst['sale_type']}] {item_lbl} — {lst['price_exalted']} Ex")

    _run_cli(json_output, _compute, _render)


@trade_app.command("plan")
def trade_plan_cmd(
    budget: Annotated[
        list[str],
        typer.Option("--budget", help="Exalted or Divine ('500d') budget. Repeat for each cap."),
    ],
    offers: Annotated[
        Path | None, typer.Option("--offers", help="File containing a JSON array of priced offers.")
    ] = None,
    equip_slot: Annotated[
        list[str] | None,
        typer.Option("--equip-slot", help="Live trade slot. Repeat for up to ten."),
    ] = None,
    slot: Annotated[str, typer.Option("--slot", help="Saved PoB2 build slot.")] = "main",
    objective: Annotated[
        BudgetObjective, typer.Option("--objective", help="Maximize effective DPS or EHP.")
    ] = "dps",
    league: Annotated[
        str, typer.Option("--league", help="League for live international listings.")
    ] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
) -> None:
    """Find the best PoB2 gear combination from the sampled offers for each budget."""

    def _compute() -> dict[str, Any]:
        supplied = (
            TypeAdapter(list[BudgetOffer]).validate_json(offers.read_bytes()) if offers else None
        )
        return execute_plan_upgrades(
            slot=slot,
            offers=supplied,
            equip_slots=equip_slot,
            budgets=budget,
            objective=objective,
            league=league,
        )

    def _render(data: dict[str, Any]) -> None:
        source = data["offer_source"]
        if source["kind"] == "international_trade2":
            console.print(f"International buyout sample in {source['league']}", markup=False)
            for search in source["searches"]:
                count = f"{search['market_matches']:,}" + (
                    "+" if search["market_matches_inexact"] else ""
                )
                console.print(
                    f"  {search['slot']}  {search['offers_sampled']} sampled from {count} matches",
                    markup=False,
                )
        else:
            console.print(f"{data['offers_received']} supplied offers")
        for plan in data["plans"]:
            console.print(
                f"[bold]{plan['budget_exalted']:g} Ex budget[/bold]  "
                f"{plan['spent_exalted']:g} Ex spent  "
                f"DPS {plan['effective_dps']:,.1f} ({plan['dps_delta']:+,.1f})  "
                f"EHP {plan['total_ehp']:,.1f} ({plan['ehp_delta']:+,.1f})"
            )
            if not plan["picks"]:
                console.print("  Keep the current equipment.")
            for pick in plan["picks"]:
                fee = f", {pick['gold_fee']:,} Gold" if pick["gold_fee"] is not None else ""
                price = f"{pick['price_exalted']:g} Ex"
                if pick["price_amount"] is not None and pick["price_currency"] not in (
                    None,
                    "exalted",
                ):
                    price = f"{pick['price_amount']:g} {pick['price_currency']} ({price})"
                console.print(
                    f"  {pick['slot']}  {pick['label'] or pick['listing_id']}  "
                    f"{price}{fee}  [{pick['listing_id']}]",
                    markup=False,
                )
                if pick["trade_url"]:
                    console.print(f"    {pick['trade_url']}", markup=False, soft_wrap=True)

    _run_cli(json_output, _compute, _render)


@trade_app.command("triage")
def trade_triage_cmd(
    positional: Annotated[
        str | None, typer.Argument(help="Optional path or multi-item Ctrl+C dump text.")
    ] = None,
    file_path: Annotated[
        Path | None, typer.Option("--file", "-f", help="Path to multi-item PoE2 Ctrl+C dump file.")
    ] = None,
    text: Annotated[
        str | None, typer.Option("--text", "-t", help="Multi-item PoE2 Ctrl+C clipboard dump text.")
    ] = None,
    min_exalted: Annotated[
        float,
        typer.Option("--min-exalted", help="Minimum Exalted threshold before salvage/vendor."),
    ] = 5.0,
    securable_only: Annotated[
        bool,
        typer.Option(
            "--securable-only/--include-whisper",
            help="Query buyout listings by default (pass --include-whisper to include whispers).",
        ),
    ] = True,
    live_trade: Annotated[
        bool,
        typer.Option(
            "--live-trade/--no-live-trade",
            help="Query live trade2 for non-currency equipment/gems/tablets.",
        ),
    ] = True,
    roll_tolerance: Annotated[
        float, typer.Option("--roll-tolerance", help="Minimum affix roll fraction (0.0..1.0).")
    ] = 0.9,
    league: Annotated[str, typer.Option("--league", help="PoE2 league name.")] = DEFAULT_LEAGUE,
    json_output: JsonOpt = False,
) -> None:
    """Batch price-check & classify a dump tab of mixed PoE2 Ctrl+C items into 4 action buckets."""

    def _compute() -> dict[str, Any]:
        raw_dump = _read_item_input(file_path=file_path, text=text, positional=positional)
        assert raw_dump is not None
        return execute_triage_dump(
            items=raw_dump,
            min_exalted=min_exalted,
            roll_tolerance=roll_tolerance,
            securable_only=securable_only,
            live_trade=live_trade,
            league=league,
        )

    def _render(data: dict[str, Any]) -> None:
        div_lbl = (
            f" (~{data['total_estimated_divine']:.2f} Div)"
            if data.get("total_estimated_divine") is not None
            else ""
        )
        table = Table(
            title=(
                f"Quad-Tab Dump Triage — {data['league']} "
                f"({data['total_items']} items | "
                f"Total Est: {data['total_estimated_exalted']:,.1f} Ex{div_lbl})"
            )
        )
        table.add_column("#", justify="right", style="dim")
        table.add_column("Bucket", style="cyan")
        table.add_column("Item", style="bold")
        table.add_column("Est (Ex)", justify="right", style="green")
        table.add_column("Next Step")
        for ent in data.get("entries", []):
            est_s = (
                f"{ent['estimated_total_exalted']:,.1f}"
                if ent.get("estimated_total_exalted") is not None
                else "-"
            )
            table.add_row(
                str(ent["index"] + 1),
                str(ent["bucket"]),
                str(ent["item_label"])[:46],
                est_s,
                str(ent["recommended_next_step"])[:72],
            )
        console.print(table)

    _run_cli(json_output, _compute, _render)
