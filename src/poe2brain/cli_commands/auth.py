# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 lifan-builds. poe2brain; Section 7 attribution terms in ATTRIBUTION.md.
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

import typer

from poe2brain.cli_commands.common import (
    JsonOpt,
    _run_cli,
    console,
)

auth_app = typer.Typer(
    help="Official GGG OAuth 2.1 PKCE login for private/Day-1 PoE2 character imports.",
    no_args_is_help=True,
)


@auth_app.command("login")
def auth_login_cmd(
    timeout: Annotated[
        float, typer.Option("--timeout", help="Seconds to wait for browser OAuth callback.")
    ] = 120.0,
    no_browser: Annotated[
        bool, typer.Option("--no-browser", help="Print authorize URL without opening a browser.")
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Authenticate with GGG's official OAuth 2.1 PKCE portal (no POESESSID)."""
    from poe2brain.pob.oauth import GggOAuthClient

    _run_cli(
        json_output,
        lambda: (
            GggOAuthClient()
            .login(timeout=timeout, open_browser=not no_browser)
            .model_dump(mode="json")
        ),
        lambda d: console.print(
            f"[bold green]GGG OAuth authenticated[/bold green] "
            f"(client={d['client_id']}, scopes={', '.join(d.get('scopes', []))})"
        ),
    )


@auth_app.command("status")
def auth_status_cmd(json_output: JsonOpt = False) -> None:
    """Show current GGG OAuth 2.1 login status and token expiry."""
    from poe2brain.pob.oauth import GggOAuthClient

    def _render(d: dict[str, Any]) -> None:
        state = (
            "[green]authenticated[/green]"
            if d["authenticated"]
            else "[yellow]not logged in[/yellow]"
        )
        console.print(f"GGG OAuth 2.1: {state} (client_id={d['client_id']})")
        if d.get("note"):
            console.print(f"  {d['note']}")

    _run_cli(
        json_output,
        lambda: GggOAuthClient().status().model_dump(mode="json"),
        _render,
    )


@auth_app.command("start")
def auth_start_cmd(
    redirect_uri: Annotated[
        str,
        typer.Option("--redirect-uri", help="Registered OAuth redirect URI."),
    ] = "http://localhost:45781/callback",
    state_file: Annotated[
        Path | None,
        typer.Option("--state-file", help="Optional pending PKCE state file path."),
    ] = None,
    open_browser: Annotated[
        bool,
        typer.Option("--open-browser", help="Open the authorize URL in the system browser."),
    ] = False,
    json_output: JsonOpt = False,
) -> None:
    """Start a non-blocking two-step GGG OAuth 2.1 PKCE login."""
    from poe2brain.pob.oauth import GggOAuthClient

    def _render(d: dict[str, Any]) -> None:
        console.print("[bold cyan]GGG OAuth 2.1 pending session started[/bold cyan]")
        console.print(f"  Authorize URL : {d['authorize_url']}")
        console.print(f"  State file    : {d['state_path']}")
        console.print('  Next step     : poe2 auth complete "<redirect_url_or_code>"')

    _run_cli(
        json_output,
        lambda: (
            GggOAuthClient()
            .start_login(
                redirect_uri=redirect_uri,
                state_path=state_file,
                open_browser=open_browser,
            )
            .model_dump(mode="json")
        ),
        _render,
    )


@auth_app.command("complete")
def auth_complete_cmd(
    callback_url_or_code: Annotated[
        str,
        typer.Argument(help="Full redirected callback URL or authorization code."),
    ],
    state: Annotated[
        str | None,
        typer.Option("--state", help="Optional state value when passing a raw code."),
    ] = None,
    state_file: Annotated[
        Path | None,
        typer.Option("--state-file", help="Optional pending PKCE state file path."),
    ] = None,
    json_output: JsonOpt = False,
) -> None:
    """Complete a two-step GGG OAuth 2.1 PKCE login using the callback URL or code."""
    from poe2brain.pob.oauth import GggOAuthClient

    _run_cli(
        json_output,
        lambda: (
            GggOAuthClient()
            .complete_login(callback_url_or_code, state=state, state_path=state_file)
            .model_dump(mode="json")
        ),
        lambda d: console.print(
            f"[bold green]GGG OAuth authenticated[/bold green] "
            f"(client={d['client_id']}, scopes={', '.join(d.get('scopes', []))})"
        ),
    )


@auth_app.command("logout")
def auth_logout_cmd(json_output: JsonOpt = False) -> None:
    """Delete locally stored GGG OAuth 2.1 tokens."""
    from poe2brain.pob.oauth import GggOAuthClient

    _run_cli(
        json_output,
        lambda: GggOAuthClient().logout(),
        lambda d: console.print(f"Logged out (removed token file: {d['had_saved_token']})."),
    )


@auth_app.command("exchange")
def auth_exchange_cmd(
    realm: Annotated[str, typer.Option("--realm", help="PoE realm (poe2 or pc).")] = "poe2",
    cursor_id: Annotated[
        str | None, typer.Option("--cursor", help="Optional hourly change cursor ID.")
    ] = None,
    json_output: JsonOpt = False,
) -> None:
    """Fetch official GGG hourly Currency Exchange digest (requires service:cxapi scope)."""
    from poe2brain.pob.oauth import GggOAuthClient

    _run_cli(
        json_output,
        lambda: GggOAuthClient().fetch_currency_exchange(realm=realm, cursor_id=cursor_id),
        lambda d: console.print(
            f"GGG Currency Exchange: {len(d.get('markets', []))} markets "
            f"(next_change_id={d.get('next_change_id')})"
        ),
    )
