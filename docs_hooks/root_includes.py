"""Include README.md, CHANGELOG.md or another file from the repository root in a page.

A page that is only a root file on the site, such as the home page, is a wrapper holding the site's front matter
around a snippet line, so the root file has no front matter for GitHub to show as a table:

    ---
    title: ...
    description: ...
    ---

    --8<-- "README.md"

The root file links to other pages as from the repository root, `docs/usage/index.md`, so its links work on GitHub.
This hook puts the file in place of the snippet line before pymdownx.snippets sees it, with those links made relative
to the page, so properdocs resolves and checks them like any other. A snippet line naming anything other than a
Markdown file at the repository root is left to pymdownx.snippets.

Shared by every properdocs site (policies/docs_toolchain.md): kept in rhizomatics/hq
admin/templates/properdocs/ and copied into each repo by sync-admin, so change it
there, not here. It passes every repo's lint and type checks as it stands, without
properdocs installed: hence the Protocols below rather than properdocs' own types.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

# a whole line naming a file with no folder, such as --8<-- "README.md"
SNIPPET = re.compile(r'^[ \t]*--8<--[ \t]+"([^"/\\:;]+\.md)"[ \t]*$', re.MULTILINE)
# an inline link, ](docs/..., or a reference definition, [name]: docs/...
ROOT_LINK = re.compile(r"(\]\(|^[ \t]*\[[^\]\n]+\]:[ \t]*)docs/", re.MULTILINE)


class _Config(Protocol):
    config_file_path: str


class _File(Protocol):
    src_uri: str


class _Page(Protocol):
    file: _File


def _include(match: re.Match[str], root: Path, to_docs: str) -> str:
    path = root / match.group(1)
    if not path.is_file():
        return match.group(0)
    return ROOT_LINK.sub(lambda link: link.group(1) + to_docs, path.read_text(encoding="utf-8"))


def on_page_markdown(markdown: str, page: _Page, config: _Config, **_: object) -> str:
    """Properdocs hook, putting root files in place of their snippet lines, links made right for the page"""
    root = Path(config.config_file_path).parent
    to_docs = "../" * page.file.src_uri.count("/")
    return SNIPPET.sub(lambda match: _include(match, root, to_docs), markdown)
