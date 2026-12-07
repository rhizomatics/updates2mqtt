"""Mark each link that leaves the site with the `external` class.

shared.css shows an icon before each one. Absolute links back to the site itself
(under `site_url`) aren't marked: README.md is written with them so its links work on
GitHub too, and on the site they go nowhere else. Links around an image only, such
as shields, aren't marked.

Shared by every properdocs site (policies/docs.md): kept in rhizomatics/hq
admin/templates/properdocs/ and copied into each repo by sync-admin, so change it
there, not here. It passes every repo's lint and type checks as it stands, without
properdocs installed: hence the Protocol below rather than properdocs' own types.
"""

from __future__ import annotations

import re
from typing import Protocol
from urllib.parse import urlsplit

LINK = re.compile(r"<a\s([^>]*)>(.*?)</a>", re.DOTALL)
HREF = re.compile(r'\bhref="([^"]*)"')
CLASS = re.compile(r'\bclass="([^"]*)"')
TAG = re.compile(r"<[^>]+>")


class _Config(Protocol):
    site_url: str | None


def _leaves(href: str, site_host: str, site_path: str) -> bool:
    url = urlsplit(href)
    if url.scheme not in ("http", "https"):
        return False  # relative, an anchor, mailto: and the like
    if site_host and (url.hostname or "") == site_host:
        return not (url.path or "/").startswith(site_path)
    return True


def _add_class(attrs: str) -> str:
    if CLASS.search(attrs):
        return CLASS.sub(lambda c: f'class="{c.group(1)} external"', attrs, count=1)
    return f'{attrs} class="external"'


def on_page_content(html: str, config: _Config, **_: object) -> str:
    """Mark the page's links that leave the site (properdocs passes page and files too)."""
    site = urlsplit(config.site_url or "")
    site_host = site.hostname or ""
    site_path = site.path or "/"

    def mark(link: re.Match[str]) -> str:
        attrs, inner = link.group(1), link.group(2)
        href = HREF.search(attrs)
        if not href or not _leaves(href.group(1), site_host, site_path):
            return link.group(0)
        if not TAG.sub("", inner).strip():
            return link.group(0)  # an image only
        return f"<a {_add_class(attrs)}>{inner}</a>"

    return LINK.sub(mark, html)
