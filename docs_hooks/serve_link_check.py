"""Turn the htmlproofer link checker off for `properdocs serve`.

The link checker checks every external link on every build, and under `serve` that's
every save, so GitHub and other sites start turning it away as too many requests, and
then fail the real build too. It's off for `serve`, and still checks everything in
`build`. Properdocs loads a hook once a session, so what `on_startup` is told lasts
through every rebuild, while htmlproofer is made afresh for each, so `on_config` turns
it off each time. Properdocs' own check of links between pages still runs.

Shared by every properdocs site (policies/docs_toolchain.md): kept in rhizomatics/hq
admin/templates/properdocs/ and copied into each repo by sync-admin, so change it
there, not here. It passes every repo's lint and type checks as it stands, without
properdocs installed: hence the Protocols below rather than properdocs' own types.
"""

from __future__ import annotations

from typing import Protocol

LINK_CHECKER = "htmlproofer"

_session = {"serving": False}


class _Options(Protocol):
    def __setitem__(self, key: str, value: object) -> None: ...


class _Plugin(Protocol):
    config: _Options


class _Plugins(Protocol):
    def get(self, name: str) -> _Plugin | None: ...


class _Config(Protocol):
    plugins: _Plugins


def on_startup(*, command: str, **_: object) -> None:
    """Properdocs hook, noting whether the site is being served"""
    _session["serving"] = command == "serve"


def on_config(config: _Config) -> None:
    """Properdocs hook, turning the link checker off while serving"""
    checker = config.plugins.get(LINK_CHECKER)
    if _session["serving"] and checker is not None:
        checker.config["enabled"] = False
