"""Point a translated page's links at the English page when that page isn't translated.

A site with translations keeps each in a folder, the `link` of its `extra.alternate` entry
(de/, ja/, ...), and translates some pages only: de/index.md including README.de.md, whose
links are written as in the English one. A link from a translated page that resolves to a
file missing from the translation's folder, de/installation.md, goes to the English file,
installation.md, if there is one; once the page is translated, the link goes to the
translation with no change. A site with no `extra.alternate` is left as it is.

It runs as a Markdown treeprocessor, after the inline processor has made the links (priority
20) and before properdocs resolves `.md` links to page URLs (priority 0), so links from
snippets are covered too, and properdocs checks the rewritten ones like any other.

Shared by every properdocs site (policies/docs_toolchain.md): kept in rhizomatics/hq
admin/templates/properdocs/ and copied into each repo by sync-admin, so change it
there, not here. It passes every repo's lint and type checks as it stands, without
properdocs installed: hence the Protocols below rather than properdocs' own types, and
Markdown's Extension found when the site is built rather than imported.
"""

from __future__ import annotations

import posixpath
from importlib import import_module
from typing import TYPE_CHECKING, Any, Protocol
from urllib.parse import urlsplit, urlunsplit

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

LINK_ATTRIBUTES = {"a": "href", "img": "src"}
PRIORITY = 5  # between Markdown's inline processor, 20, and properdocs' link resolution, 0


class _Config(Protocol):
    extra: Mapping[str, Any]
    markdown_extensions: list[object]


class _File(Protocol):
    src_uri: str


class _Page(Protocol):
    file: _File


class _Element(Protocol):
    tag: str

    def get(self, key: str) -> str | None: ...
    def set(self, key: str, value: str) -> None: ...
    def iter(self) -> Iterator[_Element]: ...


class _Registry(Protocol):
    def register(self, item: object, name: str, priority: float) -> None: ...


class _Markdown(Protocol):
    treeprocessors: _Registry


class _Site:
    languages: frozenset[str] = frozenset()
    files: frozenset[str] = frozenset()
    page: str | None = None  # src_uri of the page being rendered


_site = _Site()


def _fallback(link: str, page: str) -> str | None:
    """Return the link to the English file, when the translated one it names is missing."""
    url = urlsplit(link)
    if url.scheme or url.netloc or not url.path or url.path.startswith("/"):
        return None  # leaves the site, an anchor on this page, or absolute
    base = posixpath.dirname(page)
    target = posixpath.normpath(posixpath.join(base, url.path))
    language, _, english = target.partition("/")
    if target in _site.files or language not in _site.languages or english not in _site.files:
        return None
    return urlunsplit(("", "", posixpath.relpath(english, base), url.query, url.fragment))


class _Fallback:
    """The treeprocessor: Markdown calls `run` with the page's element tree."""

    def run(self, root: _Element) -> None:
        page = _site.page
        if page is None or page.partition("/")[0] not in _site.languages:
            return
        for element in root.iter():
            attribute = LINK_ATTRIBUTES.get(element.tag)
            link = element.get(attribute) if attribute else None
            if attribute and link and (english := _fallback(link, page)):
                element.set(attribute, english)


def _extend(_extension: object, md: _Markdown) -> None:
    md.treeprocessors.register(_Fallback(), "translation_fallback", PRIORITY)


def on_config(config: _Config, **_: object) -> _Config:
    """Properdocs hook, adding the treeprocessor when the site has translations"""
    alternates = config.extra.get("alternate") or []
    _site.languages = frozenset(posixpath.normpath(alt["link"]) for alt in alternates) - {"."}
    if _site.languages:
        extension = import_module("markdown.extensions").Extension
        config.markdown_extensions.append(type("TranslationFallback", (extension,), {"extendMarkdown": _extend})())
    return config


def on_files(files: Iterable[_File], **_: object) -> Iterable[_File]:
    """Properdocs hook, noting every file of the site"""
    _site.files = frozenset(file.src_uri for file in files)
    return files


def on_page_markdown(markdown: str, page: _Page, **_: object) -> str:
    """Properdocs hook, noting the page about to be rendered"""
    _site.page = page.file.src_uri
    return markdown
