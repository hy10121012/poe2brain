# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from typing import Any

import typer

from poe2brain.cli_commands.common import (
    console,
)
from poe2brain.knowledge.zh_aliases import (
    BuildLanguage,
)


def _display_effective_dps(stats: dict[str, Any]) -> str:
    labels = {"full_dps": "FullDPS", "player": "Player skill DPS", "minion": "Minion skill DPS"}
    label = labels.get(stats.get("effective_dps_source"), "Effective DPS")
    return f"{label} {stats['effective_dps']:,.1f}"


def _display_pob_selection(stats: dict[str, Any], lang: BuildLanguage = "en") -> str:
    if lang == "zh":
        line = (
            f"PoB 计算使用武器组 {stats['weapon_set'] or '?'}、"
            f"技能组 {stats['calculated_skill_group'] or '?'}"
            f"（{stats['main_skill'] or '未知技能'}）"
        )
        if stats["source_skill_group"] != stats["calculated_skill_group"]:
            line += (
                f"，存档选择技能组 {stats['source_skill_group']}"
                f"（{stats['source_main_skill'] or '未知技能'}）"
            )
        if stats["item_tab_weapon_set"] != stats["weapon_set"]:
            line += f"，装备页选择武器组 {stats['item_tab_weapon_set']}"
        return line
    line = (
        f"PoB2 calculated skill group #{stats['calculated_skill_group'] or '?'} "
        f"({stats['main_skill'] or 'unknown skill'}), Weapon Set {stats['weapon_set'] or '?'}"
    )
    if stats["source_skill_group"] != stats["calculated_skill_group"]:
        line += f" | Saved group #{stats['source_skill_group']} ({stats['source_main_skill']})"
    if stats["item_tab_weapon_set"] != stats["weapon_set"]:
        line += f" | Items tab selected Weapon Set {stats['item_tab_weapon_set']}"
    return line


def _render_audited_spirit(audit: dict[str, Any]) -> None:
    active = audit["sustainable_pinnacle_stats"]
    if active["spirit_calculated"]:
        console.print(
            f"  Spirit on Weapon Set {active['weapon_set']}: "
            f"{active['spirit_reserved']}/{active['spirit_total']} reserved "
            f"({active['spirit_unreserved']:+d} free)"
        )
    swap = audit.get("weapon_swap_audit")
    if swap and swap["alternate_spirit_calculated"]:
        console.print(
            f"  Spirit on Weapon Set {swap['alternate_set']}, skill group "
            f"#{swap['alternate_skill_group']} ({swap['alternate_main_skill']}): "
            f"{swap['alternate_spirit_reserved']}/{swap['alternate_spirit_total']} reserved "
            f"({swap['alternate_spirit_unreserved']:+d} free)",
            markup=False,
        )


def _render_build_stats(
    data: dict[str, Any], title: str = "PoB2 Build Stats", lang: BuildLanguage = "en"
) -> None:
    if lang == "zh":
        cls = " / ".join(filter(None, (data["class_name"], data["ascendancy_name"])))
        typer.echo(f"{data['level']} 级 {cls}（{data.get('slot', 'main')}）")
        typer.echo(_display_pob_selection(data, lang))
        typer.echo(f"有效每秒伤害 {data['effective_dps']:,.1f}，有效生命 {data['total_ehp']:,.1f}")
        typer.echo(
            f"生命 {data['life']:,.0f}，能量护盾 {data['energy_shield']:,.0f}，"
            f"魔力 {data['mana']:,.0f}"
        )
        if data["spirit_calculated"]:
            typer.echo(
                f"精魂保留 {data['spirit_reserved']}/{data['spirit_total']}，"
                f"剩余 {data['spirit_unreserved']}"
            )
        else:
            typer.echo("精魂尚无计算结果")
        chaos = "免疫" if data["chaos_immune"] else f"{data['chaos_resist']:.0f}%"
        typer.echo(
            f"抗性　火焰 {data['fire_resist']:.0f}%　冰霜 {data['cold_resist']:.0f}%　"
            f"闪电 {data['lightning_resist']:.0f}%　混沌 {chaos}"
        )
        if data["active_skills"]:
            typer.echo("主动技能　" + "、".join(data["active_skills"]))
        if data["keystones"]:
            typer.echo("核心天赋　" + "、".join(data["keystones"]))
        if data["ascendancy_notables"]:
            typer.echo("升华天赋　" + "、".join(data["ascendancy_notables"]))
        return
    cls_str = f"{data.get('class_name') or 'Unknown'}/{data.get('ascendancy_name') or 'None'}"
    console.print(
        f"[bold cyan]{title}[/bold cyan] [{data.get('slot', 'main')}] — "
        f"Lv{data.get('level')} {cls_str}"
    )
    console.print(_display_pob_selection(data), markup=False)
    console.print(
        f"  [bold green]{_display_effective_dps(data)}[/bold green] | "
        f"Player TotalDPS: {data['total_dps']:,.1f} | "
        f"TotalEHP: [bold]{data['total_ehp']:,.1f}[/bold]"
    )
    spirit = (
        f"{data['spirit_reserved']}/{data['spirit_total']} reserved "
        f"({data['spirit_unreserved']:+d} free)"
        if data["spirit_calculated"]
        else "unavailable"
    )
    console.print(
        f"  Pools  : Life {data['life']:,.0f} | ES {data['energy_shield']:,.0f} | "
        f"Mana {data['mana']:,.0f} | Spirit {spirit}"
    )
    chaos_lbl = "Immune (CI)" if data.get("chaos_immune") else f"{data['chaos_resist']:.0f}%"
    console.print(
        f"  Resists: Fire {data['fire_resist']:.0f}% | Cold {data['cold_resist']:.0f}% | "
        f"Light {data['lightning_resist']:.0f}% | Chaos {chaos_lbl}"
    )
    console.print(
        f"  Mitig. : Block {data['block_chance']:.1f}% | "
        f"Deflect {data['deflection_chance']:.1f}% | "
        f"Evasion {data['evasion']:,.0f} | Armour {data['armour']:,.0f}"
    )
    ms_mod = data.get("movement_speed_mod")
    ms_skill = data.get("movement_speed_while_using_skill")
    atk_spd = data.get("attack_cast_speed")
    if ms_mod or atk_spd:
        parts = []
        if ms_mod:
            parts.append(f"Move {ms_mod:.2f}x")
        if ms_skill:
            parts.append(f"WhileSkill {ms_skill:.2f}x")
        if atk_spd:
            parts.append(f"Speed {atk_spd:.2f}/s")
        console.print(f"  Tempo  : {' | '.join(parts)}")
