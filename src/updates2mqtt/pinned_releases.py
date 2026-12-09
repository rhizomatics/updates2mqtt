"""Newer releases for containers pinned to a version, see issue #229

A container run from `frigate:0.18.3`, or `frigate:0.18.3@sha256:...`, never sees `0.18.4` by checking its own tag,
since that tag only ever points at 0.18.3. The registry's tag list is searched instead, for newer tags of the same
shape, so `1.2.3-alpine` is followed by `1.2.4-alpine`, never by `1.3`, `latest`, `1.2.4` or `1.2.4-rc1-alpine`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from updates2mqtt.config import PinnedReleases, StrKeyedDict

# an optional v, numbers, then an optional suffix such as -alpine, -ls45 or -rc1
VERSION_TAG_RE = re.compile(r"(?P<prefix>[vV]?)(?P<numbers>\d+(?:\.\d+)*)(?P<suffix>[-_][0-9A-Za-z._-]*)?")
NUMBER_RE = re.compile(r"\d+")
# leading numbers kept the same by each level, MAJOR keeps none
LEVEL_KEEPS: dict[PinnedReleases, int] = {PinnedReleases.PATCH: 2, PinnedReleases.MINOR: 1, PinnedReleases.MAJOR: 0}
# a tag with at least major, minor and patch names one release, fewer, like `2` or `3.19`, follows a line of releases
RELEASE_TAG_NUMBERS = 3


@dataclass(frozen=True)
class VersionTag:
    """An image tag that names a version, e.g. `v1.2.3`, `0.18`, `1.2.3-alpine` or `4.5.6-ls45`"""

    tag: str
    prefix: str
    numbers: tuple[int, ...]
    suffix: str

    @classmethod
    def parse(cls, tag: str | None) -> VersionTag | None:
        match: re.Match[str] | None = VERSION_TAG_RE.fullmatch(tag) if tag else None
        if match is None or tag is None:
            return None
        return cls(tag, match["prefix"], tuple(int(n) for n in match["numbers"].split(".")), match["suffix"] or "")

    @property
    def shape(self) -> tuple[str, int, str]:
        """Tags in one line of releases share a shape: the prefix, how many numbers, and the suffix less its numbers"""
        return self.prefix, len(self.numbers), NUMBER_RE.sub("#", self.suffix)

    @property
    def order(self) -> tuple[tuple[int, ...], tuple[int, ...]]:
        """Version numbers, then the suffix's numbers, so `1.2.3-ls46` follows `1.2.3-ls45`"""
        return self.numbers, tuple(int(n) for n in NUMBER_RE.findall(self.suffix))

    @property
    def version(self) -> str:
        """The version without its suffix, as a source repo would tag the release, e.g. `v1.2.3` for `v1.2.3-alpine`"""
        return f"{self.prefix}{'.'.join(str(n) for n in self.numbers)}"

    @property
    def is_release(self) -> bool:
        """Names one release, e.g. `1.2.3`, rather than following the latest of a line, as `1` or `1.2` do"""
        return len(self.numbers) >= RELEASE_TAG_NUMBERS

    def within(self, other: VersionTag, level: PinnedReleases) -> bool:
        """This is no more than `level` of change from `other`"""
        keep: int | None = LEVEL_KEEPS.get(level)
        return keep is not None and self.numbers[:keep] == other.numbers[:keep]


def newer_release(current: VersionTag, tags: Iterable[str], level: PinnedReleases) -> VersionTag | None:
    """The newest tag of the same shape as `current`, up to `level` of change, or None if there's none newer"""
    candidates: list[VersionTag] = [
        candidate
        for candidate in (VersionTag.parse(tag) for tag in tags)
        if candidate is not None
        and candidate.shape == current.shape
        and candidate.order > current.order
        and candidate.within(current, level)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda candidate: candidate.order)


@dataclass
class PinnedRelease:
    """A newer release than the version a container is pinned to"""

    installed: str
    """The version the container is pinned to, its tag, or for a digest the image's version label"""
    latest: str
    """The newest release's tag"""
    level: str
    """The level of change looked for, `PATCH`, `MINOR` or `MAJOR`"""
    image_ref: str
    """What to change the image to in the compose file, with the new digest if the old was pinned to one"""
    digest: str | None = None
    """Registry digest of the newest release's tag"""
    same_content: bool = False
    """The newest release has the same image as the installed one, for this platform, so only the tag has changed"""
    advised: bool = False
    """Shown as the latest version, as there's no installable update, so the update can't be installed from here"""

    def note(self) -> str:
        """Markdown for the release summary, as the update can't be installed from Home Assistant"""
        if self.same_content:
            return (
                f"**No change to the image.** {self.latest} has the same image as the installed {self.installed} "
                "for this platform, so there's nothing new to run. To follow the newer tag anyway, change the image "
                f"to `{self.image_ref}` in the compose file, then recreate the container."
            )
        return (
            f"**Pinned to {self.installed}.** To update, change the image to `{self.image_ref}` "
            "in the compose file, then recreate the container."
        )

    def as_dict(self) -> StrKeyedDict:
        return {
            "installed": self.installed,
            "latest": self.latest,
            "level": self.level,
            "image_ref": self.image_ref,
            "digest": self.digest,
            "same_content": self.same_content,
            "advised": self.advised,
        }
