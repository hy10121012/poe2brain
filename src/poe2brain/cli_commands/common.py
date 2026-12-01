# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import typer
from rich.console import Console

from poe2brain.config import GameRealm, get_game_realm
from poe2brain.knowledge.zh_aliases import (
    BuildLanguage,
    chinese_build_report,
)
from poe2brain.mcp_server import (
    close_pob_services,
    format_domain_error,
    poe2_init,
)

console = Console()
err_console = Console(stderr=True)

JsonOpt = Annotated[
    bool,
    typer.Option("--json", help="Emit structured JSON output."),
]


BuildLangOpt = Annotated[BuildLanguage, typer.Option("--lang", help="Game name language (en, zh).")]

_CLI_OPEN_BROWSER: bool = False


def _emit_json(data: Any) -> None:
    typer.echo(json.dumps(data, ensure_ascii=False, indent=2))


def _maybe_print_tty_update_notice() -> None:
    from poe2brain import __version__
    from poe2brain.config import POE2_PATCH
    from poe2brain.setup_tools import get_update_status, mark_update_notified

    upd = get_update_status(cached_only=True)
    if upd.patch_outdated:
        live = upd.live_poe2_patch or upd.latest_poe2_patch
        err_console.print(
            f"[bold yellow]PoE2 {live} is live (local data targets {POE2_PATCH}). "
            f"Upgrade:[/bold yellow] {upd.upgrade_command}"
        )
    elif upd.should_notify and upd.latest_version:
        err_console.print(
            f"[dim]Update available: poe2brain v{__version__} -> v{upd.latest_version} · "
            f"{upd.upgrade_command}[/dim]"
        )
        mark_update_notified(upd.latest_version)


def _prompt_realm() -> GameRealm:
    return typer.prompt(
        "选择游戏服务器 / Choose your game realm [cn = 国服, international = 国际服]",
        type=GameRealm,
        err=True,
    )


def _choose_first_realm() -> None:
    if sys.stdin.isatty() and sys.stderr.isatty() and get_game_realm() is None:
        cli_mod = sys.modules.get("poe2brain.cli")
        prompt_fn = getattr(cli_mod, "_prompt_realm", _prompt_realm)
        poe2_init(prompt_fn())


def _run_cli(
    json_output: bool,
    compute_fn: Callable[[], Any],
    render_fn: Callable[[Any], None],
    *,
    lang: BuildLanguage = "en",
    suppress_update_notice: bool = False,
) -> None:
    global _CLI_OPEN_BROWSER
    bg_update_thread: Any = None
    if not json_output and not suppress_update_notice and sys.stderr.isatty():
        import threading

        from poe2brain.setup_tools import get_update_status, is_update_check_disabled

        if not is_update_check_disabled():
            bg_update_thread = threading.Thread(target=get_update_status, daemon=True)
            bg_update_thread.start()
    try:
        try:
            if not json_output:
                _choose_first_realm()
            result = compute_fn()
            if lang == "zh":
                result = chinese_build_report(result, display=not json_output)
        except typer.Exit:
            raise
        except Exception as exc:
            err_payload = format_domain_error(
                exc, lang=lang, open_browser=True if _CLI_OPEN_BROWSER else None
            )
            if json_output:
                _emit_json(err_payload)
            else:
                err_console.print(
                    f"[bold red]Error ({err_payload['error_type']}):[/bold red] "
                    f"{err_payload['error']}"
                )
                if "browser_url" in err_payload:
                    suffix = " (opened in browser)" if err_payload.get("browser_opened") else ""
                    typer.echo(f"{err_payload['browser_url']}{suffix}", err=True)
                if err_payload.get("hint"):
                    err_console.print(f"[yellow]Hint:[/yellow] {err_payload['hint']}")
            raise typer.Exit(code=1) from None

        if json_output:
            if hasattr(result, "model_dump"):
                _emit_json(result.model_dump(mode="json"))
            else:
                _emit_json(result)
        else:
            render_fn(result)
            if not suppress_update_notice and sys.stderr.isatty():
                if bg_update_thread is not None:
                    bg_update_thread.join(timeout=0.05)
                _maybe_print_tty_update_notice()
    finally:
        _CLI_OPEN_BROWSER = False
        close_pob_services()


def _read_item_input(
    *,
    file_path: Path | None = None,
    text: str | None = None,
    positional: str | None = None,
    allow_empty: bool = False,
) -> str | None:
    if file_path is not None:
        if not file_path.is_file():
            raise FileNotFoundError(f"Item file not found: {file_path}")
        return file_path.read_text(encoding="utf-8")
    if text is not None and text.strip():
        return text
    if positional is not None and positional.strip():
        pos = positional.strip()
        if pos == "-":
            return sys.stdin.read()
        cand = Path(pos).expanduser()
        if "\n" not in pos and len(pos) < 512 and cand.is_file():
            return cand.read_text(encoding="utf-8")
        return positional
    if allow_empty:
        return None
    raise ValueError('Provide item text via --text "<ctrl_c>" or --file <path>.')


def set_open_browser(open_browser: bool) -> None:
    global _CLI_OPEN_BROWSER
    _CLI_OPEN_BROWSER = open_browser
