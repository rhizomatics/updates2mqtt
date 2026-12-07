"""Replace a `{{ child_pills }}` marker with a pill per child page.

Each pill shows the page's icon, title and description.

Shared by every properdocs site (policies/docs.md): kept in rhizomatics/hq
admin/templates/properdocs/ and copied into each repo by sync-admin, so change it
there, not here. It passes every repo's lint and type checks as it stands, without
properdocs installed: hence the Protocols below rather than properdocs' own types.
"""

from __future__ import annotations

import re
from html import escape
from importlib import import_module
from typing import Protocol

MARKER = re.compile(r"(<p>)?\{\{\s*child_pills\s*\}\}(</p>)?")


class _Template(Protocol):
    def render(self) -> str: ...


class _Env(Protocol):
    loader: object

    def get_template(self, name: str) -> _Template: ...


class _Theme(Protocol):
    def get_env(self) -> _Env: ...


class _Config(Protocol):
    theme: _Theme


class _File(Protocol):
    content_string: str

    def url_relative_to(self, other: _File) -> str: ...


class _Item(Protocol):
    """A page or section in the nav."""

    is_page: bool
    is_section: bool
    is_index: bool
    title: str | None
    meta: dict[str, object]
    file: _File
    parent: _Item | None
    children: list[_Item]


def _icon(name: str, config: _Config) -> str:
    # same `icon` front matter and .icons lookup the theme uses for nav icons
    env = config.theme.get_env()
    if not name or not env.loader:
        return ""
    return env.get_template(f".icons/{name}.svg").render()


def _description(page: _Item) -> str:
    # the page's own front matter, whole: the meta-descriptions plugin fills
    # page.meta from the first paragraph of pages without a description
    get_data = import_module("properdocs.utils.meta").get_data
    meta = get_data(page.file.content_string)[1]
    return str(meta.get("description") or "")


def _pill(child: _Item, page: _Item, config: _Config) -> str:
    href = escape(child.file.url_relative_to(page.file))
    icon = _icon(str(child.meta.get("icon") or ""), config)
    title = escape(str(child.title or ""))
    description = escape(_description(child))
    span = f"<span>{description}</span>" if description else ""
    body = f"<div><strong>{title}</strong>{span}</div>"
    return f'<a class="child-pill" href="{href}">{icon}{body}</a>'


def _index(item: _Item) -> _Item | None:
    # a subsection is represented by its index page
    if item.is_section:
        return next((c for c in item.children if c.is_page and c.is_index), None)
    return item if item.is_page else None


def on_post_page(output: str, page: _Item, config: _Config) -> str:
    """Fill in the pills, after every page is read so their front matter is there."""
    if not page.parent or not MARKER.search(output):
        return output
    children = [c for c in map(_index, page.parent.children) if c and c is not page]
    pills = "".join(_pill(child, page, config) for child in children)
    return MARKER.sub(f'<div class="child-pills">{pills}</div>', output, count=1)
