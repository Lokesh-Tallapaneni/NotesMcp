"""``--setup``: the setup screen's questions in a terminal, for a server with no browser.

The browser setup page answers only on this computer by design; on a remote server you are in a
terminal already. It writes the same things: the sign-in password, who can reach NotesMCP
(``config.toml``, through ``services.reach``) and, if wanted, a first key shown once.
"""

from __future__ import annotations

import asyncio
import getpass
from collections.abc import Callable
from dataclasses import replace
from typing import Final, cast

from notesmcp.bootstrap import cache_for
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings, config_toml_path
from notesmcp.core.errors import ValidationError
from notesmcp.credentials.master_key import load_or_generate
from notesmcp.desktop.caddy import install_caddy
from notesmcp.security import api_keys
from notesmcp.security.settings_store import AppSettingsStore
from notesmcp.services import connect_phone
from notesmcp.services.reach import (
    InternetVia,
    ReachMode,
    check_reach,
    internet_options,
    prepare_domain,
    write_reach,
)
from notesmcp.services.settings import PasswordRefused, check_new_password

Ask = Callable[[str], str]
Say = Callable[[str], None]

_MODES: Final[tuple[tuple[ReachMode, str], ...]] = (
    ("local", "This computer only. Programs here need no key."),
    ("home", "My home network. Phones and computers on it connect with a key."),
    ("internet", "The internet. Needs an https address and a key or a sign-in."),
)
_KEYS: Final[tuple[tuple[str, str, str], ...]] = (
    ("person", "Set up in the terminal", "for the NotesMCP phone app or an app you use yourself"),
    ("agent", "AI tool (set up in the terminal)", "for an AI tool; its changes wait in Review"),
)


def _choose(ask: Ask, say: Say, question: str, options: list[str], default: int) -> int:
    """Ask until the answer is one of the numbered options; Enter takes the default."""
    for number, label in enumerate(options, start=1):
        say(f"  {number}) {label}")
    numbers = ", ".join(str(n) for n in range(1, len(options) + 1))
    while True:
        answer = ask(f"{question} ({numbers}) [{default}]: ").strip() or str(default)
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer)
        say(f"Type one of {numbers}.")


async def _password(store: AppSettingsStore, ask: Ask, secret: Ask, say: Say, key: str) -> None:
    if await store.password_hash() is not None:
        keep = ask("A sign-in password is set. Keep it? [Y/n]: ").strip().lower()
        if keep in ("", "y", "yes"):
            return
    while True:
        new = secret("New sign-in password (at least 10 characters): ")
        again = secret("Repeat it: ")
        try:
            encoded = check_new_password(
                existing_hash=None, current="", new_password=new, confirm=again, master_key=key
            )
        except PasswordRefused as refused:
            say(f"Password not set. {refused}")
            continue
        await store.set_password_hash(encoded)
        # A server has no "anyone on this computer": every page asks to sign in.
        snapshot = await store.snapshot()
        await store.save(replace(snapshot, require_master_key_for_dashboard=True))
        say("Sign-in password set.")
        return


def _reach(ask: Ask, say: Say) -> tuple[ReachMode, InternetVia | None, str | None]:
    offered = internet_options()
    say("Who can reach this NotesMCP?")
    mode = _MODES[_choose(ask, say, "Choose", [text for _, text in _MODES], 1) - 1][0]
    via: InternetVia | None = None
    if mode == "internet":
        labels = {"domain": "My own domain (NotesMCP gets the certificate)", "tunnel": "A tunnel"}
        picked = (
            1
            if len(offered) == 1
            else _choose(ask, say, "Through", [labels[o] for o in offered], 2)
        )
        via = cast("InternetVia", offered[picked - 1])
    while True:
        public_url = (
            ask("Its https address (like https://notes.example.com): ").strip()
            if mode == "internet"
            else None
        )
        try:
            return mode, via, check_reach(mode, via=via, public_url=public_url)
        except ValidationError as refused:
            say(f"Not saved: {refused.reason}.")
            if mode != "internet":
                raise


async def _reach_ready(
    ask: Ask, say: Say, settings: Settings
) -> tuple[ReachMode, InternetVia | None, str | None]:
    """The reach choice; an own domain must resolve and get Caddy before it is kept."""
    while True:
        mode, via, address = _reach(ask, say)
        if via != "domain" or address is None:
            return mode, via, address
        say("Setting up HTTPS (this downloads Caddy once)...")
        try:
            await prepare_domain(address, settings.sqlite_path.parent, install_caddy)
        except ValidationError as refused:
            say(f"Not saved: {refused.reason}.")
            continue
        return mode, via, address


async def _first_key(cache: UnifiedCache, ask: Ask, say: Say) -> str | None:
    say("Make a key now?")
    options = [text for _, _, text in _KEYS] + ["Not now"]
    picked = _choose(ask, say, "Choose", options, len(options))
    if picked == len(options):
        return None
    kind, label, _ = _KEYS[picked - 1]
    return (await api_keys.mint(cache, label=label, scope="write", kind=kind)).token


async def _setup(ask: Ask, secret: Ask, say: Say, *, as_service: bool) -> None:
    settings = Settings()
    master = load_or_generate()
    cache = cache_for(settings)
    await cache.open()
    try:
        await cache.migrate()
        await _password(AppSettingsStore(cache=cache), ask, secret, say, master.value)
        mode, via, address = await _reach_ready(ask, say, settings)
        write_reach(mode, via=via, address=address)
        token = await _first_key(cache, ask, say) if mode != "local" else None
    finally:
        await cache.close()
    if token is not None:
        say(f"Key (shown only now): {token}")
    if mode == "home":
        found = await connect_phone.local_addresses()
        if found:
            say(
                "Connect from your phone or another computer at: "
                + ", ".join(f"http://{ip}:{settings.web_port}" for ip in found)
            )
    elif mode == "internet" and address:
        say(f"Connect from anywhere at: {address}")
    if as_service:
        say(f"Saved to {config_toml_path()}.")
    else:
        say(
            f"Saved to {config_toml_path()}. Start NotesMCP with --serve, "
            "or run it as a service with --install-service."
        )


def run_terminal_setup(
    *,
    input_fn: Ask = input,
    getpass_fn: Ask = getpass.getpass,
    out: Say = print,
    as_service: bool = False,
) -> None:
    """Ask the setup questions in this terminal and save the answers."""
    asyncio.run(_setup(input_fn, getpass_fn, out, as_service=as_service))


__all__ = ["run_terminal_setup"]
