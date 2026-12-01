# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import sys
from pathlib import Path
from typing import Annotated, Any

import typer

from poe2brain.cli_commands.auth import auth_app
from poe2brain.cli_commands.common import (
    JsonOpt,
    _choose_first_realm,
    _emit_json,
    _prompt_realm,
    _run_cli,
    console,
    set_open_browser,
)
from poe2brain.cli_commands.craft import craft_app
from poe2brain.cli_commands.econ import econ_app
from poe2brain.cli_commands.filter import filter_app
from poe2brain.cli_commands.ninja import ninja_app
from poe2brain.cli_commands.pob import pob_app
from poe2brain.cli_commands.trade import trade_app
from poe2brain.cli_commands.wiki import wiki_app
from poe2brain.config import GameRealm
from poe2brain.mcp_server import (
    collect_engine_status,
    poe2_init,
    run_bootstrap_script,
    run_sync_gamedata,
    run_with_service_cleanup,
)

app = typer.Typer(
    name="poe2",
    help="poe2brain — Path of Exile 2 (0.5.5 / Forbidden Rites) intelligence CLI.",
    invoke_without_command=True,
)

sync_app = typer.Typer(
    help="Rebuild bundled deterministic PoE2 gamedata artifacts.", no_args_is_help=True
)
bootstrap_app = typer.Typer(help="Bootstrap local headless runtimes.", no_args_is_help=True)

app.add_typer(wiki_app, name="wiki")
app.add_typer(pob_app, name="pob")
app.add_typer(econ_app, name="econ")
app.add_typer(trade_app, name="trade")
app.add_typer(craft_app, name="craft")
app.add_typer(ninja_app, name="ninja")
app.add_typer(filter_app, name="filter")
app.add_typer(auth_app, name="auth")
app.add_typer(sync_app, name="sync")
app.add_typer(bootstrap_app, name="bootstrap")


@app.command("init")
def init_cmd(
    realm: Annotated[
        GameRealm | None, typer.Argument(help="Game realm: cn (国服) or international (国际服).")
    ] = None,
    json_output: JsonOpt = False,
) -> None:
    """Choose or switch the game realm shared by the CLI and MCP."""
    if realm is None:
        if not sys.stdin.isatty() or json_output:
            raise typer.BadParameter("Specify cn (国服) or international (国际服).")
        realm = _prompt_realm()
    result = poe2_init(realm)
    if json_output:
        _emit_json(result)
    else:
        typer.echo(f"Game realm / 游戏服务器: {realm.value}")


def _version_flag_callback(value: bool) -> None:
    if value:
        from poe2brain import ATTRIBUTION, LICENSE_SUMMARY, __version__

        typer.echo(f"poe2brain {__version__}")
        typer.echo(ATTRIBUTION)
        typer.echo(f"License: {LICENSE_SUMMARY}")
        raise typer.Exit()


@app.callback()
def _root_callback(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            callback=_version_flag_callback,
            is_eager=True,
            help="Show version, attribution, and license notice and exit.",
        ),
    ] = False,
    open_browser: Annotated[
        bool,
        typer.Option(
            "--open-browser",
            help="Open the verification URL in the system browser if Cloudflare challenges a call.",
        ),
    ] = False,
) -> None:
    """Path of Exile 2 intelligence engine for AI agents and power users."""
    set_open_browser(open_browser)
    if ctx.invoked_subcommand is None:
        _choose_first_realm()
        typer.echo(ctx.get_help())


@app.command("version")
@app.command("status")
def version_cmd(json_output: JsonOpt = False) -> None:
    """Show poe2brain version, target PoE2 patch, default league, and runtime readiness."""

    def _render(status: Any) -> None:
        from poe2brain.setup_tools import mark_update_notified

        commit_tag = f" ({status.pob2_commit[:10]})" if status.pob2_commit else ""
        if not status.pob2_runtime_ready:
            pob_label = "missing (run poe2 bootstrap pob2)"
        elif status.pob2_commit_matches_pinned is False:
            pob_label = f"outdated{commit_tag} (run poe2 update)"
        else:
            pob_label = f"ready{commit_tag}"
        db_label = "ready" if status.gamedata_db_ready else "missing (run poe2 sync gamedata)"
        console.print(
            f"[bold cyan]poe2brain[/bold cyan] v{status.version} (PoE2 [bold]{status.patch}[/bold])"
        )
        console.print(f"  Game realm   : {status.game_realm or 'unset (poe2 init)'}")
        if status.default_league:
            console.print(f"  Intl. league : {status.default_league}")
        console.print(f"  {status.attribution}")
        console.print(f"  License      : {status.license} (see ATTRIBUTION.md)")
        console.print(f"  PoB2 runtime : {pob_label}")
        console.print(f"  Gamedata DB  : {db_label}")
        imp_label = "enabled" if status.browser_impersonation else "disabled"
        console.print(f"  CF bypass    : {imp_label} (third-party hosts)")
        console.print(f"  Cache dir    : {status.cache_dir}")
        upd = status.update
        if upd is not None:
            if upd.patch_outdated:
                live = upd.live_poe2_patch or upd.latest_poe2_patch
                console.print(
                    f"  [bold yellow]! Update     : PoE2 {live} is live — "
                    f"run `{upd.upgrade_command}`[/bold yellow]"
                )
            elif upd.update_available and upd.latest_version:
                console.print(
                    f"  [yellow]Update       : v{upd.latest_version} available — "
                    f"run `{upd.upgrade_command}`[/yellow]"
                )
                mark_update_notified(upd.latest_version)
        if status.pob2_runtime_ready and status.gamedata_db_ready:
            console.print("  Connect your AI / 接入客户端（在项目目录执行）")
            console.print("    Cherry Studio")
            console.print("      uv run poe2 setup-mcp --client cherry --profile core --copy")
            console.print("    Trae: uv run poe2 setup-mcp --client trae --profile core")
            console.print(
                "    Windows 中文教程: https://cn.poe2brain.clifan.com/windows.html#clients"
            )

    _run_cli(json_output, collect_engine_status, _render, suppress_update_notice=True)


@sync_app.command("gamedata")
def sync_gamedata_cmd(
    out: Annotated[Path | None, typer.Option("--out", help="Output SQLite database path.")] = None,
    json_output: JsonOpt = False,
) -> None:
    """Compile deterministic PoE2 0.5.5 SQLite + FTS5 gamedata database."""
    _run_cli(
        json_output,
        lambda: run_sync_gamedata(out_path=out),
        lambda d: console.print(
            f"[green]Built gamedata DB:[/green] {d['db_path']} ({d['size_bytes']:,} bytes)"
        ),
    )


@bootstrap_app.command("pob2")
def bootstrap_pob2_cmd(
    force: Annotated[
        bool, typer.Option("--force", help="Force re-seed/rebuild of LuaJIT + PathOfBuilding-PoE2.")
    ] = False,
    cn: Annotated[
        bool,
        typer.Option("--cn", help="Prefer China GitHub mirrors before falling back to github.com."),
    ] = False,
    mirror: Annotated[
        str | None,
        typer.Option(
            "--mirror", help="Custom GitHub mirror prefix URL (e.g. https://ghfast.top/)."
        ),
    ] = None,
    json_output: JsonOpt = False,
) -> None:
    """Bootstrap local headless LuaJIT + PathOfBuilding-PoE2 runtime."""
    _run_cli(
        json_output,
        lambda: run_bootstrap_script(force=force, cn=cn, mirror=mirror),
        lambda d: console.print(d["output"]),
    )


@app.command("doctor")
def doctor_cmd(
    network: Annotated[
        bool,
        typer.Option("--network", help="Probe GitHub and China mirror (Aliyun/NJU) reachability."),
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Diagnose local poe2brain paths, uv, PoB2 runtime, AI clients, and mirror reachability."""
    from poe2brain.setup_tools import run_doctor

    def _render(d: dict[str, Any]) -> None:
        badge = (
            "[bold green]OK[/bold green]" if d["ok"] else "[bold yellow]ISSUES FOUND[/bold yellow]"
        )
        console.print(
            f"[bold cyan]poe2brain doctor[/bold cyan] — {badge} "
            f"(v{d['version']} · PoE2 {d['patch']})"
        )
        console.print(f"  Game realm   : {d['game_realm'] or 'unset (poe2 init)'}")
        console.print(f"  Repo dir     : {d['repo_dir']}")
        console.print(f"  uv path      : {d['uv_path'] or '[red]missing[/red]'}")
        db_ok = "[green]ready[/green]" if d["gamedata_db_ready"] else "[red]missing[/red]"
        if not d["pob2_runtime_ready"]:
            pob_ok = "[red]missing[/red]"
        elif d.get("pob2_commit_matches_pinned") is False:
            pob_ok = "[yellow]outdated[/yellow]"
        else:
            pob_ok = "[green]ready[/green]"
        console.print(f"  Gamedata DB  : {db_ok}")
        console.print(f"  PoB2 runtime : {pob_ok}")
        console.print(f"  Cache dir    : {d['cache_dir']} ({d['cache_size_mb']} MB)")
        upd = d.get("update") or {}
        if upd.get("update_available") and upd.get("latest_version"):
            console.print(
                f"  Update       : [yellow]v{upd['latest_version']} available[/yellow] "
                f"(`{upd['upgrade_command']}`)"
            )
        detected = [k for k, v in d["clients"].items() if v["detected"]] or ["none"]
        configured = [k for k, v in d["clients"].items() if v["configured"]] or ["none"]
        console.print(f"  AI clients   : detected={detected} | configured={configured}")
        if d.get("network"):
            for k, v in d["network"].items():
                st = (
                    f"[green]OK ({v.get('status')})[/green]"
                    if v["ok"]
                    else f"[red]FAIL ({v.get('error')})[/red]"
                )
                console.print(f"  Net {k:<17}: {st}")
        for issue in d["issues"]:
            console.print(f"  [yellow]! {issue['message']}[/yellow]")
            console.print(f"    Fix: [cyan]{issue['fix']}[/cyan]")

    _run_cli(
        json_output,
        lambda: run_doctor(check_network=network),
        _render,
        suppress_update_notice=True,
    )


@app.command("setup-mcp")
def setup_mcp_cmd(
    client: Annotated[
        list[str] | None,
        typer.Option(
            "--client",
            "-c",
            help="Target AI client(s): cursor, trae, claude, codex, cherry, all. Repeatable.",
        ),
    ] = None,
    profile: Annotated[
        str,
        typer.Option(
            "--profile",
            help="MCP profile: 'full' (48 tools) or 'core' (smaller set for DeepSeek/Qwen).",
        ),
    ] = "full",
    copy: Annotated[
        bool,
        typer.Option(
            "--copy",
            help="Copy generated JSON snippet to system clipboard (great for Cherry Studio).",
        ),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview changes without modifying any config files."),
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Zero-JSON MCP setup wizard for Cursor, Trae, Claude Code, Codex, and Cherry Studio."""
    from poe2brain.setup_tools import setup_mcp_clients

    targets = list(client) if client else ["cursor", "cherry"]

    def _render(d: dict[str, Any]) -> None:
        console.print(
            f"[bold green]MCP setup ready[/bold green] (profile=[cyan]{d['profile']}[/cyan], "
            f"{d['tool_count']} tools, dry_run={d['dry_run']})"
        )
        for name, info in d["clients"].items():
            if name == "cherry":
                clip_note = "（已复制到剪贴板！）" if info.get("copied_to_clipboard") else ""
                console.print(f"  [bold]Cherry Studio[/bold] {clip_note}")
                for step in info["steps_zh"]:
                    console.print(f"    • {step}")
            elif isinstance(info, list):
                for item in info:
                    console.print(
                        f"  [bold]{name}[/bold] -> {item['path']} (written={item['written']})"
                    )
            else:
                console.print(
                    f"  [bold]{name}[/bold] -> {info['path']} (written={info['written']})"
                )
        if "cherry" in d["clients"] or dry_run:
            console.print("\n[dim]JSON snippet:[/dim]")
            console.print(d["json_snippet"])

    _run_cli(
        json_output,
        lambda: setup_mcp_clients(targets, profile=profile, dry_run=dry_run, copy_clipboard=copy),
        _render,
    )


@app.command("update")
def update_cmd(
    cn: Annotated[
        bool,
        typer.Option(
            "--cn", help="Use China mirrors (Aliyun PyPI + NJU Python + GitHub mirror fallback)."
        ),
    ] = False,
    mirror: Annotated[
        str | None,
        typer.Option("--mirror", help="Custom GitHub mirror prefix URL."),
    ] = None,
    force_pob2: Annotated[
        bool,
        typer.Option(
            "--force-pob2",
            help="Force refresh of the headless PoB2 runtime (recommended on 1.0 launch).",
        ),
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """One-command upgrade (git pull + uv sync + bootstrap pob2) for patch updates like 1.0."""
    from poe2brain.setup_tools import run_update

    def _render(d: dict[str, Any]) -> None:
        if d["ok"]:
            console.print(
                f"[bold green]poe2brain updated[/bold green] — "
                f"v{d.get('version')} (PoE2 {d['patch']})"
            )
        else:
            console.print(f"[bold red]Update failed:[/bold red] {d.get('error')}")
        for s in d["steps"]:
            console.print(
                f"  • {s['step']}: {'OK' if s.get('ok') or s.get('skipped') else 'FAILED'}"
            )
        if d["ok"] and d.get("mcp_reload_hint"):
            console.print(f"  [cyan]Next:[/cyan] {d['mcp_reload_hint']}")

    _run_cli(
        json_output,
        lambda: run_update(cn=cn, mirror=mirror, force_pob2=force_pob2),
        _render,
        suppress_update_notice=True,
    )


@app.command("uninstall")
def uninstall_cmd(
    keep_cache: Annotated[
        bool,
        typer.Option("--keep-cache", help="Keep ~/.cache/poe2brain instead of deleting it."),
    ] = False,
    keep_mcp: Annotated[
        bool,
        typer.Option("--keep-mcp", help="Leave MCP entries in AI client configs untouched."),
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Preview what would be removed without deleting anything."),
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Cleanly remove poe2brain MCP entries and local cache (zero Windows registry edits)."""
    from poe2brain.setup_tools import run_uninstall

    def _render(d: dict[str, Any]) -> None:
        prefix = "[DRY RUN] " if d["dry_run"] else ""
        console.print(f"[bold cyan]{prefix}poe2brain uninstall summary[/bold cyan]")
        console.print(f"  MCP configs cleaned : {d['removed_mcp_configs'] or ['none']}")
        console.print(f"  Cache removed       : {d['cache_removed']} ({d['cache_dir']})")
        console.print(
            f"  Final step (delete repo folder): [yellow]{d['final_step_delete_repo']}[/yellow]"
        )

    _run_cli(
        json_output,
        lambda: run_uninstall(
            remove_cache=not keep_cache, remove_mcp=not keep_mcp, dry_run=dry_run
        ),
        _render,
        suppress_update_notice=True,
    )


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    run_with_service_cleanup(app)


if __name__ == "__main__":
    main()
