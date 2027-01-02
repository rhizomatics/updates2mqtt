"""Supply chain controls for updates, see RFC 0002

- Release history: when each image digest was first seen on this host, persisted so a restart,
  or an update of Updates2MQTT itself, doesn't reset the clock
- Tag moves: a versioned tag, such as `2.0.18`, found pointing at a different digest than before
- Cooldown: how long a release has to be known before it's eligible to update
- Signatures: who signed each image, and whether that's changed since the installed one

The image's own `created` timestamp is set by whoever built it, so can't be trusted as a release
time. The first sighting here is the default. When the registry says the tag was pushed is used instead
if known, as the registry sets that, not the publisher. Other sources can only make a cooldown longer.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import structlog

from updates2mqtt.config import FALSE_WORDS
from updates2mqtt.helpers import write_json_atomic

log: Any = structlog.get_logger()

HISTORY_FORMAT_VERSION = 1
# per image, enough to cover a few months of a busy floating tag without the file growing unbounded
MAX_DIGESTS_PER_IMAGE = 50
MAX_TAGS_PER_IMAGE = 50

RELEASE_TIME_FIRST_SEEN = "first_seen"
RELEASE_TIME_PUBLISHED = "release_published"
RELEASE_TIME_PUSHED = "registry_pushed"

# full x.y.z versions are expected to stay put, shorter ones like `3.13` or `16` roll forward with patch releases
VERSIONED_TAG_RE = re.compile(r"[vV]?\d+\.\d+\.\d+([._+-][0-9A-Za-z._+-]*)?")
DURATION_RE = re.compile(r"\s*(\d+(?:\.\d+)?)\s*([smhdw]?)\s*", re.IGNORECASE)
DURATION_UNITS: dict[str, str] = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks", "": "hours"}


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def is_versioned_tag(tag: str | None) -> bool:
    """A full version tag, which ought to be immutable, unlike `latest`, `stable` or rolling `3.13`"""
    return bool(tag and VERSIONED_TAG_RE.fullmatch(tag))


def parse_duration(value: str | float | None) -> dt.timedelta | None:
    """Parse `72h`, `3d`, `1w`, `90m` or `0`, with a plain number taken as hours; None if invalid

    `off`, and `false` as YAML reads a bare `off`, are the same as `0`. `on` and `true` are invalid, as they don't say
    how long.
    """
    if value is None:
        return None
    if str(value).strip().upper() in FALSE_WORDS:
        return dt.timedelta(0)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return dt.timedelta(hours=value) if value >= 0 else None
    match = DURATION_RE.fullmatch(value)
    if not match:
        return None
    return dt.timedelta(**{DURATION_UNITS[match.group(2).lower()]: float(match.group(1))})


def parse_timestamp(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed: dt.datetime = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)


def iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat(timespec="seconds") if value else None


@dataclass
class TagMove:
    tag: str
    previous_digest: str
    digest: str
    moved: dt.datetime

    def as_dict(self) -> dict[str, Any]:
        return {
            "tag": self.tag,
            "previous_digest": self.previous_digest,
            "digest": self.digest,
            "moved": iso(self.moved),
        }


@dataclass
class Sighting:
    """What the release history knows about a digest"""

    digest: str
    first_seen: dt.datetime
    tag_move: TagMove | None = None


class SignatureStatus(StrEnum):
    """What's known about an image's signatures"""

    VERIFIED = "verified"
    """At least one valid signature, made by the signers listed, which doesn't show that the image is safe"""
    UNSIGNED = "unsigned"
    """No signature found in the registry"""
    UNVERIFIED = "unverified"
    """There are signatures, but none could be verified, e.g. invalid, or made with a key rather than an identity"""
    UNKNOWN = "unknown"
    """Couldn't be checked, e.g. the registry is rate limiting"""


class SignatureChange(StrEnum):
    """How a new image's signatures compare with the installed one's"""

    SIGNER_CHANGED = "signer_changed"
    """A signer of the installed image hasn't signed the new one, though others have"""
    MISSING = "missing"
    """The installed image is signed, and the new one isn't"""
    UNVERIFIED = "unverified"
    """The installed image's signature was verified, and the new one's can't be"""


@dataclass(frozen=True, order=True)
class Signer:
    """Who signed an image"""

    identity: str  # usually the URL of a CI workflow, less the branch or tag it ran for, or an email address
    issuer: str | None = None  # the login provider that vouched for them

    def as_dict(self) -> dict[str, str | None]:
        return {"identity": self.identity, "issuer": self.issuer}


@dataclass(frozen=True)
class SignatureResult:
    status: SignatureStatus
    signers: frozenset[Signer] = frozenset()
    settled: bool = False  # known for long enough that its publisher should have finished signing it

    def signer_dicts(self) -> list[dict[str, str | None]]:
        return [s.as_dict() for s in sorted(self.signers, key=lambda s: (s.identity, s.issuer or ""))]


@dataclass
class SignatureReport:
    """Signatures of the latest image, and of the installed one if there's an update"""

    latest: SignatureResult
    installed: SignatureResult | None = None

    @property
    def change(self) -> SignatureChange | None:
        """Only once the publisher has had time to sign the new image"""
        if self.installed is None or not self.installed.signers or not self.latest.settled:
            return None
        if self.latest.status == SignatureStatus.UNSIGNED:
            return SignatureChange.MISSING
        if self.latest.status == SignatureStatus.UNVERIFIED:
            return SignatureChange.UNVERIFIED
        if self.latest.status == SignatureStatus.VERIFIED and not self.installed.signers <= self.latest.signers:
            return SignatureChange.SIGNER_CHANGED
        return None

    def as_dict(self) -> dict[str, Any]:
        change: SignatureChange | None = self.change
        return {
            "status": str(self.latest.status),
            "signers": self.latest.signer_dicts(),
            "installed_status": str(self.installed.status) if self.installed else None,
            "installed_signers": self.installed.signer_dicts() if self.installed else None,
            "change": str(change) if change else None,
        }


@dataclass
class ImageHistory:
    digests: dict[str, str] = field(default_factory=dict)  # digest -> first seen, iso format
    tags: dict[str, dict[str, str]] = field(default_factory=dict)  # versioned tag -> digest, since, previous, moved
    pushed: dict[str, str] = field(default_factory=dict)  # tag@digest -> when the registry says it was pushed
    signatures: dict[str, dict[str, Any]] = field(default_factory=dict)  # digest -> status, signers, settled, checked


class ReleaseHistory:
    """First sightings of image digests, and which digest each versioned tag had, persisted as JSON

    A missing, unreadable or corrupt file is safe, every digest is then treated as new so cooldowns start again.
    Saved only when something changes, by writing a temporary file and renaming it over the old one.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path: Path | None = path
        self.images: dict[str, ImageHistory] = {}
        self.lock = threading.Lock()  # analysis runs in worker threads
        self.save_failed: bool = False
        self.load()

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw: Any = json.loads(self.path.read_text())
            if not isinstance(raw, dict) or raw.get("version") != HISTORY_FORMAT_VERSION:
                raise ValueError(f"unsupported format version {raw.get('version') if isinstance(raw, dict) else raw}")
            for image, entry in (raw.get("images") or {}).items():
                self.images[image] = ImageHistory(
                    digests=dict(entry.get("digests") or {}),
                    tags={k: dict(v) for k, v in (entry.get("tags") or {}).items()},
                    pushed=dict(entry.get("pushed") or {}),
                    signatures={k: dict(v) for k, v in (entry.get("signatures") or {}).items()},
                )
            log.debug("Loaded release history", path=str(self.path), images=len(self.images))
        except Exception as e:
            log.warning("Release history unreadable, starting afresh so cooldowns restart: %s", e, path=str(self.path))
            self.images = {}

    def save(self) -> None:
        if self.path is None:
            return
        payload: dict[str, Any] = {
            "version": HISTORY_FORMAT_VERSION,
            "images": {
                k: {"digests": v.digests, "tags": v.tags}
                | ({"pushed": v.pushed} if v.pushed else {})
                | ({"signatures": v.signatures} if v.signatures else {})
                for k, v in sorted(self.images.items())
            },
        }
        try:
            write_json_atomic(self.path, payload)
            self.save_failed = False
        except Exception as e:
            if not self.save_failed:
                log.warning(
                    "Unable to save release history, cooldowns will restart after a restart: %s", e, path=str(self.path)
                )
            self.save_failed = True

    def observe(self, image: str, digest: str, tag: str | None = None, now: dt.datetime | None = None) -> Sighting:
        """Record a digest seen for an image, and for a versioned tag, whether it moved"""
        now = now or utcnow()
        changed: bool = False
        with self.lock:
            entry: ImageHistory = self.images.setdefault(image, ImageHistory())
            first_seen: dt.datetime | None = parse_timestamp(entry.digests.get(digest))
            if first_seen is None:
                first_seen = now
                entry.digests[digest] = iso(now) or ""
                changed = True
                self.prune(entry.digests, MAX_DIGESTS_PER_IMAGE)

            tag_move: TagMove | None = None
            if is_versioned_tag(tag) and tag is not None:
                tag_entry: dict[str, str] | None = entry.tags.get(tag)
                if tag_entry is None:
                    entry.tags[tag] = {"digest": digest, "since": iso(now) or ""}
                    changed = True
                    self.prune(entry.tags, MAX_TAGS_PER_IMAGE, key="since")
                elif tag_entry.get("digest") != digest:
                    previous: str = tag_entry.get("digest", "")
                    entry.tags[tag] = {
                        "digest": digest,
                        "since": iso(now) or "",
                        "previous": previous,
                        "moved": iso(now) or "",
                    }
                    changed = True
                    log.info(
                        "Versioned tag now points to a different digest",
                        image=image,
                        tag=tag,
                        previous=previous,
                        digest=digest,
                    )
                if entry.tags[tag].get("previous"):
                    tag_move = TagMove(
                        tag=tag,
                        previous_digest=entry.tags[tag]["previous"],
                        digest=entry.tags[tag]["digest"],
                        moved=parse_timestamp(entry.tags[tag].get("moved")) or now,
                    )
            if changed:
                self.save()
        return Sighting(digest=digest, first_seen=first_seen, tag_move=tag_move)

    def push_time(self, image: str, tag: str, digest: str) -> dt.datetime | None:
        with self.lock:
            entry: ImageHistory | None = self.images.get(image)
            return parse_timestamp(entry.pushed.get(f"{tag}@{digest}")) if entry else None

    def record_push_time(self, image: str, tag: str, digest: str, pushed: dt.datetime) -> None:
        """Kept, so an update already offered isn't held again if the registry can't be asked next time"""
        with self.lock:
            entry: ImageHistory = self.images.setdefault(image, ImageHistory())
            entry.pushed[f"{tag}@{digest}"] = iso(pushed) or ""
            self.prune(entry.pushed, MAX_DIGESTS_PER_IMAGE)
            self.save()

    def first_seen(self, image: str, digest: str) -> dt.datetime | None:
        with self.lock:
            entry: ImageHistory | None = self.images.get(image)
            return parse_timestamp(entry.digests.get(digest)) if entry else None

    def signature(self, image: str, digest: str) -> SignatureResult | None:
        with self.lock:
            entry: ImageHistory | None = self.images.get(image)
            found: dict[str, Any] | None = entry.signatures.get(digest) if entry else None
        if not found:
            return None
        try:
            return SignatureResult(
                SignatureStatus(found["status"]),
                frozenset(Signer(s["identity"], s.get("issuer")) for s in found["signers"]),
                settled=found["settled"] is True,
            )
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            log.debug("Unusable signature in release history, so checking again: %s", e, image=image, digest=digest)
            return None

    def record_signature(
        self, image: str, digest: str, result: SignatureResult, now: dt.datetime | None = None
    ) -> None:
        """Kept, so an installed image's signers are still known if its signature is later taken out of the registry"""
        if self.signature(image, digest) == result:
            return
        with self.lock:
            entry: ImageHistory = self.images.setdefault(image, ImageHistory())
            entry.signatures[digest] = {
                "status": str(result.status),
                "signers": result.signer_dicts(),
                "settled": result.settled,
                "checked": iso(now or utcnow()) or "",
            }
            self.prune(entry.signatures, MAX_DIGESTS_PER_IMAGE, key="checked")
            self.save()

    @staticmethod
    def prune(entries: dict[str, Any], limit: int, key: str | None = None) -> None:
        """Drop the oldest entries beyond the limit"""
        if len(entries) <= limit:
            return

        def when(item: tuple[str, Any]) -> str:
            return str(item[1].get(key, "") if key else item[1])

        for name, _ in sorted(entries.items(), key=when)[: len(entries) - limit]:
            del entries[name]


def short_time(when: dt.datetime) -> str:
    """For people to read, in the local timezone, e.g. `27 Dec 2026 12:20 UTC`"""
    local: dt.datetime = when.astimezone()
    return f"{local.day} {local:%b %Y %H:%M %Z}"


@dataclass
class CooldownStatus:
    """How long a release has to wait before it's eligible to update, and whether it's still waiting"""

    policy: str
    duration: dt.timedelta
    release_time: dt.datetime
    release_time_source: str
    enforced: bool = False

    @property
    def until(self) -> dt.datetime:
        return self.release_time + self.duration

    def active(self, now: dt.datetime | None = None) -> bool:
        return (now or utcnow()) < self.until

    def note(self) -> str:
        """Markdown warning for the release summary, short as Home Assistant may cut the summary to 255 characters

        Times rather than how long is left, since it isn't published again until the next scan
        """
        source: str = {RELEASE_TIME_PUBLISHED: "published", RELEASE_TIME_PUSHED: "pushed to the registry"}.get(
            self.release_time_source, "first seen"
        )
        return (
            f"⚠️ **In cooldown until {short_time(self.until)}.** "
            f"This release was only {source} on {short_time(self.release_time)}."
        )

    def as_dict(self, now: dt.datetime | None = None) -> dict[str, Any]:
        return {
            "policy": self.policy,
            "release_time": iso(self.release_time),
            "release_time_source": self.release_time_source,
            "until": iso(self.until),
            "active": self.active(now),
            "enforced": self.enforced,
        }


class HoldReason(StrEnum):
    """Why an update is waiting"""

    COOLDOWN = "cooldown"
    """The release hasn't been known for long enough"""
    ROLLED_BACK = "rolled_back"
    """The release was installed before, and rolled back"""


@dataclass
class Hold:
    """An update that isn't offered in Home Assistant or installed automatically, though it can be by command"""

    reason: HoldReason
    since: dt.datetime | None = None
    until: dt.datetime | None = None  # none if it's until there's a newer release

    def as_dict(self) -> dict[str, Any]:
        return {"reason": str(self.reason), "since": iso(self.since), "until": iso(self.until)}


def evaluate_cooldown(
    policy: str,
    duration: dt.timedelta,
    first_seen: dt.datetime,
    published: dt.datetime | None = None,
    enforced: bool = False,
    pushed: dt.datetime | None = None,
) -> CooldownStatus:
    """Cooldown runs from when the registry says the tag was pushed, if known, or otherwise from first sighting

    Neither is set by the publisher. When they say it was published can only make the cooldown later, never earlier.
    """
    release_time: dt.datetime = first_seen
    source: str = RELEASE_TIME_FIRST_SEEN
    if pushed is not None and pushed < first_seen:
        release_time = pushed
        source = RELEASE_TIME_PUSHED
    if published is not None and published > release_time:
        release_time = published
        source = RELEASE_TIME_PUBLISHED
    return CooldownStatus(
        policy=policy, duration=duration, release_time=release_time, release_time_source=source, enforced=enforced
    )
