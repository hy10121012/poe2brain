# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer
from rich.table import Table

from poe2brain.cli_commands import pob_analysis
from poe2brain.cli_commands.common import (
    BuildLangOpt,
    JsonOpt,
    _read_item_input,
    _run_cli,
    console,
)
from poe2brain.cli_commands.pob_render import (
    _render_build_stats,
)
from poe2brain.mcp_server import (
    delete_pob_slot_snapshot,
    ensure_pob_slot_loaded,
    execute_pob_import_character,
    execute_pob_import_local,
    get_build_service,
    get_pob_slot_snapshot_path,
    normalize_item_text_for_pob2,
    parse_config_kv_pairs,
    poe2_pob_export,
    save_pob_slot_snapshot,
)

pob_app = typer.Typer(
    help="Pillar 2: Headless Path of Building 2 builds, dewatering audits, and upgrades.",
    no_args_is_help=True,
)


def pob_load_cmd(
    source: Annotated[
        str,
        typer.Argument(
            help="PoB2 eN... share code, pobb.in URL, XML file, or GGG .build JSON file."
        ),
    ],
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    level: Annotated[
        int | None,
        typer.Option("--level", help="Optional character level override for GGG .build JSON."),
    ] = None,
    skill_group: Annotated[
        int | None, typer.Option("--skill-group", help="Use this enabled main skill group.")
    ] = None,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Load a PoB2 share code, pobb.in URL, XML, or GGG .build JSON into a persistent named slot."""

    def _compute() -> dict[str, Any]:
        svc = get_build_service()
        stats = svc.load_build(source, slot=slot, level=level, skill_group=skill_group)
        snap = save_pob_slot_snapshot(svc, slot)
        out = stats.model_dump(mode="json")
        out["slot"] = slot
        out["snapshot_path"] = str(snap)
        return out

    _run_cli(
        json_output,
        _compute,
        lambda d: _render_build_stats(d, "Loaded PoB2 Build", lang),
        lang=lang,
    )


def pob_stats_cmd(
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Extract FullDPS, TotalEHP, Life/ES/Mana, Spirit, resistances, Block, and Deflection."""

    def _compute() -> dict[str, Any]:
        svc = get_build_service()
        ensure_pob_slot_loaded(svc, slot=slot, require_existing=True)
        out = svc.get_stats(slot=slot).model_dump(mode="json")
        out["slot"] = slot
        return out

    _run_cli(json_output, _compute, lambda d: _render_build_stats(d, lang=lang), lang=lang)


def pob_import_local_cmd(
    name_or_path: Annotated[
        str | None,
        typer.Argument(
            help="Build name substring or .xml file path (omit to load the newest PoB2 build)."
        ),
    ] = None,
    builds_dir: Annotated[
        Path | None,
        typer.Option("--dir", help="Override local Path of Building (PoE2)/Builds directory."),
    ] = None,
    slot: Annotated[str, typer.Option("--slot", help="Target PoB2 build slot.")] = "main",
    list_only: Annotated[
        bool,
        typer.Option("--list", help="List detected local PoB2 .xml builds without loading."),
    ] = False,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Discover or load saved local Path of Building (PoE2) .xml builds (zero-auth)."""

    def _compute() -> dict[str, Any]:
        return execute_pob_import_local(
            name_or_path=name_or_path,
            builds_dir=str(builds_dir) if builds_dir is not None else None,
            slot=slot,
            list_only=list_only,
        )

    def _render(data: dict[str, Any]) -> None:
        if list_only:
            table = Table(title="Local Path of Building (PoE2) Builds")
            table.add_column("Name", style="bold cyan")
            table.add_column("Class / Ascendancy")
            table.add_column("Lv", justify="right")
            table.add_column("Skill")
            table.add_column("Modified")
            for b in data.get("builds", []):
                asc = b.get("ascendancy_name") or b.get("class_name") or "?"
                table.add_row(
                    str(b["name"]),
                    str(asc),
                    str(b.get("level") or "-"),
                    str(b.get("main_skill") or "-"),
                    str(b["modified_at"])[:19],
                )
            console.print(table)
            return
        st = data["stats"]
        if lang == "zh":
            _render_build_stats({**st, "slot": data["slot"]}, lang=lang)
            return
        console.print(
            f"[bold green]Loaded local PoB2 build[/bold green] {data['build_name']} -> "
            f"[{data['slot']}] ({st.get('ascendancy_name') or st.get('class_name')} "
            f"Lv{st.get('level')}, DPS={st.get('effective_dps', 0):,.1f}, "
            f"EHP={st.get('total_ehp', 0):,.1f})"
        )

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_import_character_cmd(
    character_name: Annotated[
        str | None,
        typer.Argument(help="GGG character name, or 国服 PoE2DB character URL / PoB Code."),
    ] = None,
    realm: Annotated[str, typer.Option("--realm", help="GGG realm (default: poe2).")] = "poe2",
    slot: Annotated[str, typer.Option("--slot", help="Target PoB2 build slot.")] = "main",
    list_only: Annotated[
        bool,
        typer.Option("--list", help="List characters on your GGG OAuth account."),
    ] = False,
    json_output: JsonOpt = False,
    lang: BuildLangOpt = "en",
) -> None:
    """Import a 国服 PoE2DB export or an international GGG account character."""

    def _compute() -> dict[str, Any]:
        return execute_pob_import_character(
            character_name=character_name,
            realm=realm,
            slot=slot,
            list_only=list_only,
        )

    def _render(data: dict[str, Any]) -> None:
        if "instructions" in data:
            typer.echo(data["instructions"])
            return
        if "characters" in data:
            table = Table(title=f"GGG Account Characters ({data['realm']})")
            table.add_column("Name", style="bold cyan")
            table.add_column("Class")
            table.add_column("Lv", justify="right")
            table.add_column("League")
            for c in data["characters"]:
                table.add_row(c["name"], c["class_name"], str(c["level"]), c["league"])
            console.print(table)
            return
        st = data["stats"]
        if lang == "zh":
            _render_build_stats({**st, "slot": data["slot"]}, lang=lang)
            return
        console.print(
            f"[bold green]Imported character[/bold green] ({data['realm']}) -> "
            f"[{data['slot']}] ({st.get('ascendancy_name') or st.get('class_name')} "
            f"Lv{st.get('level')}, DPS={st.get('effective_dps', 0):,.1f}, "
            f"EHP={st.get('total_ehp', 0):,.1f})"
        )

    _run_cli(json_output, _compute, _render, lang=lang)


def pob_export_cmd(
    fmt: Annotated[
        str, typer.Option("--format", "-f", help="Export format: code (eN...), xml, or ggg_json.")
    ] = "code",
    out_file: Annotated[
        Path | None, typer.Option("--out", "-o", help="Optional output file path.")
    ] = None,
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    json_output: JsonOpt = False,
) -> None:
    """Export a PoB2 build slot as an eN... share code, raw XML, or official GGG .build JSON."""

    def _compute() -> dict[str, Any]:
        if fmt not in ("code", "xml", "ggg_json"):
            raise ValueError(f"Unsupported --format {fmt!r}; expected code, xml, or ggg_json.")
        res = poe2_pob_export(slot=slot, fmt=fmt)  # type: ignore[arg-type]
        if res.get("ok") is False:
            raise RuntimeError(res["error"])
        if out_file is not None:
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_text(res["exported"], encoding="utf-8")
            res["out_file"] = str(out_file)
        return res

    def _render(data: dict[str, Any]) -> None:
        if data.get("out_file"):
            console.print(f"Exported [{data['slot']}] ({data['format']}) -> {data['out_file']}")
        else:
            typer.echo(data["exported"])

    _run_cli(json_output, _compute, _render)


def pob_equip_cmd(
    equip_slot: Annotated[
        str,
        typer.Option("--equip-slot", help="PoB2 equipment slot (e.g. 'Weapon 1', 'Body Armour')."),
    ],
    item_text: Annotated[
        str | None, typer.Option("--item-text", help="PoB2 or Ctrl+C item text.")
    ] = None,
    file_path: Annotated[
        Path | None, typer.Option("--file", help="Path to item text file.")
    ] = None,
    slot: Annotated[str, typer.Option("--slot", help="Named PoB2 build slot.")] = "main",
    json_output: JsonOpt = False,
) -> None:
    """Persistently equip an item into a PoB2 build slot and return updated BuildStats."""

    def _compute() -> dict[str, Any]:
        svc = get_build_service()
        ensure_pob_slot_loaded(svc, slot=slot, require_existing=True)
        raw_txt = _read_item_input(file_path=file_path, text=item_text)
        assert raw_txt is not None
        pob_txt = normalize_item_text_for_pob2(raw_txt)
        stats = svc.equip_item(pob_txt, target_slot=equip_slot, slot=slot)
        save_pob_slot_snapshot(svc, slot)
        out = stats.model_dump(mode="json")
        out["slot"] = slot
        out["equipped_slot"] = equip_slot
        return out

    _run_cli(json_output, _compute, lambda d: _render_build_stats(d, f"Equipped {equip_slot}"))


def pob_slots_cmd(
    clone_from: Annotated[
        str | None, typer.Option("--clone-from", help="Source slot to clone.")
    ] = None,
    clone_to: Annotated[
        str | None, typer.Option("--clone-to", help="Target slot for clone.")
    ] = None,
    delete_slot: Annotated[
        str | None, typer.Option("--delete", help="Delete a persisted build slot.")
    ] = None,
    create_slot: Annotated[
        str | None, typer.Option("--create", help="Create/reset a build slot.")
    ] = None,
    class_name: Annotated[
        str | None, typer.Option("--class", help="Class name when creating/resetting a slot.")
    ] = None,
    ascendancy: Annotated[
        str | None,
        typer.Option("--ascendancy", help="Ascendancy name when creating/resetting a slot."),
    ] = None,
    level: Annotated[
        int, typer.Option("--level", help="Character level when creating/resetting a slot.")
    ] = 85,
    gems: Annotated[
        list[str] | None,
        typer.Option("--gems", help="Socket group gem link text to add (repeatable)."),
    ] = None,
    custom_mods: Annotated[
        str | None,
        typer.Option("--custom-mods", help="Custom modifiers string to set on configTab."),
    ] = None,
    config_kv: Annotated[
        list[str] | None,
        typer.Option(
            "--config",
            help="Config key=value override (e.g. useFrenzyCharges=true, overrideShock=50).",
        ),
    ] = None,
    target_slot: Annotated[
        str, typer.Option("--slot", help="Slot for --gems / --custom-mods / --config mutations.")
    ] = "main",
    json_output: JsonOpt = False,
) -> None:
    """List, clone, create, configure, or delete persisted PoB2 build slots."""

    def _compute() -> dict[str, Any]:
        if delete_slot:
            delete_pob_slot_snapshot(None, delete_slot)
            return {"action": "deleted", "slot": delete_slot}

        if (
            not create_slot
            and not (clone_from and clone_to)
            and not gems
            and custom_mods is None
            and not config_kv
        ):
            slots_dir = get_pob_slot_snapshot_path("main").parent
            saved = sorted(p.stem for p in slots_dir.glob("*.xml")) if slots_dir.is_dir() else []
            return {"persisted_slots": saved, "slots_dir": str(slots_dir)}

        svc = get_build_service()

        if create_slot:
            stats = svc.create_character(
                class_name or "Sorceress",
                ascendancy,
                level=level,
                slot=create_slot,
            )
            save_pob_slot_snapshot(svc, create_slot)
            active_target = create_slot
        elif clone_from and clone_to:
            ensure_pob_slot_loaded(svc, slot=clone_from, require_existing=True)
            svc.clone_slot(clone_from, clone_to, activate=False)
            save_pob_slot_snapshot(svc, clone_to)
            active_target = clone_to
        else:
            active_target = target_slot

        if gems or custom_mods is not None or config_kv:
            if not create_slot and not (clone_from and clone_to):
                ensure_pob_slot_loaded(svc, slot=active_target, require_existing=True)
            for idx, gem_group in enumerate(gems or []):
                svc.set_gem_links(
                    gem_group.replace("\\n", "\n"),
                    slot=active_target,
                    include_in_full_dps=True,
                    set_main=(idx == 0),
                )
            cfg_dict = parse_config_kv_pairs(config_kv)
            if cfg_dict or custom_mods is not None:
                svc.set_config(cfg_dict or None, custom_mods=custom_mods, slot=active_target)
            save_pob_slot_snapshot(svc, active_target)
            stats = svc.get_stats(slot=active_target)
            out = stats.model_dump(mode="json")
            out["slot"] = active_target
            return out

        if create_slot or (clone_from and clone_to):
            out = svc.get_stats(slot=active_target).model_dump(mode="json")
            out["slot"] = active_target
            return out

        slots_dir = get_pob_slot_snapshot_path("main").parent
        saved = sorted(p.stem for p in slots_dir.glob("*.xml")) if slots_dir.is_dir() else []
        return {"persisted_slots": saved, "slots_dir": str(slots_dir)}

    def _render(data: dict[str, Any]) -> None:
        if "persisted_slots" in data:
            joined = ", ".join(data["persisted_slots"]) or "(none)"
            console.print(f"Persisted PoB2 slots ({data['slots_dir']}): {joined}")
        elif "action" in data:
            console.print(f"Slot {data['slot']!r}: {data['action']}")
        else:
            _render_build_stats(data, "Updated PoB2 Slot")

    _run_cli(json_output, _compute, _render)


pob_app.command("load")(pob_load_cmd)
pob_app.command("stats")(pob_stats_cmd)
pob_app.command("audit")(pob_analysis.pob_audit_cmd)
pob_app.command("compare")(pob_analysis.pob_compare_cmd)
pob_app.command("hc-audit")(pob_analysis.pob_hc_audit_cmd)
pob_app.command("eval-item")(pob_analysis.pob_eval_item_cmd)
pob_app.command("weights")(pob_analysis.pob_weights_cmd)
pob_app.command("nodes")(pob_analysis.pob_nodes_cmd)
pob_app.command("runes")(pob_analysis.pob_runes_cmd)
pob_app.command("calc-breakdown")(pob_analysis.pob_calc_breakdown_cmd)
pob_app.command("supports")(pob_analysis.pob_supports_cmd)
pob_app.command("radius-jewels")(pob_analysis.pob_radius_jewels_cmd)
pob_app.command("what-if")(pob_analysis.pob_what_if_cmd)
pob_app.command("import-local")(pob_import_local_cmd)
pob_app.command("import-character")(pob_import_character_cmd)
pob_app.command("export")(pob_export_cmd)
pob_app.command("equip")(pob_equip_cmd)
pob_app.command("slots")(pob_slots_cmd)
