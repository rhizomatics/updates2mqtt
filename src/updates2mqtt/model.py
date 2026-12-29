from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from abc import abstractmethod
from collections.abc import AsyncGenerator, Callable, Coroutine
from enum import StrEnum
from threading import Event
from typing import Any

import structlog
from tzlocal import get_localzone

from updates2mqtt.config import NodeConfig, PublishPolicy, StrKeyedDict, UpdatePolicy, VersionPolicy
from updates2mqtt.helpers import sanitize_name, timestamp
from updates2mqtt.pinned_releases import PinnedRelease
from updates2mqtt.supply_chain import CooldownStatus, Hold, SignatureReport, TagMove
from updates2mqtt.update_history import RollbackPoint

COMMAND_INSTALL = "install"
COMMAND_ROLLBACK = "rollback"


class UpdateTrigger(StrEnum):
    """What asked for an update or rollback"""

    COMMAND = "command"
    """An MQTT command, from Home Assistant or anything else that can publish to the command topic"""
    AUTO = "auto"
    """The container's *Auto* update policy"""


class UpdateKind(StrEnum):
    """What sort of update is available"""

    NONE = "none"
    """Up to date"""
    FLOATING_TAG = "floating_tag"
    """New image for a tag that follows releases, e.g. `latest`, `stable` or `2`"""
    REBUILD = "rebuild"
    """New image for a tag that names one release, e.g. `1.2.3`, so a rebuild rather than a new release"""
    PINNED_RELEASE = "pinned_release"
    """Newer release than the version the container is pinned to, which needs the compose file changing"""
    PINNED_RELEASE_SAME_IMAGE = "pinned_release_same_image"
    """Newer release tag than the pinned version, for the same image as installed on this platform, so nothing new
    to run, only a tag to follow, which needs the compose file changing"""
    BUILD = "build"
    """New commits for a local build"""


class DiscoveryDetail:
    def __init__(self) -> None:
        self.captured: dt.datetime = dt.datetime.now(tz=get_localzone())

    @abstractmethod
    def as_dict(self) -> StrKeyedDict:
        return {}

    def __str__(self) -> str:
        """Log friendly"""
        return ",".join(f"{k}:{v}" for k, v in self.as_dict().items())


class DiscoveryArtefactDetail(DiscoveryDetail):
    """Provider specific detail"""

    def __init__(self) -> None:
        super().__init__()


class DiscoveryInstallationDetail(DiscoveryDetail):
    """Provider specific detail"""

    def __init__(self) -> None:
        super().__init__()


class ReleaseDetail(DiscoveryDetail):
    """The artefact source details

    Note this may be an actual software package, or the source details of the wrapping of it
    For example, some Docker images report the main source repo, and others where the Dockerfile deploy project lives
    """

    def __init__(
        self,
        name: str | None = None,
        notes_url: str | None = None,
        summary: str | None = None,
        source_repo_url: str | None = None,
    ) -> None:
        super().__init__()
        self.name = name
        self.source_platform: str | None = None
        self.source_repo_url: str | None = source_repo_url
        self.source_url: str | None = None
        self.version: str | None = None
        self.revision: str | None = None
        self.diff_url: str | None = None
        self.notes_url: str | None = notes_url
        self.title: str | None = None
        self.summary: str | None = summary
        self.net_score: int | None = None
        self.published: str | None = None  # when the source release was published, ISO 8601

    def as_dict(self) -> StrKeyedDict:
        if not self.summary and self.diff_url:
            summary: str | None = f"<a href='{self.diff_url}'>{self.version or self.revision} Diff</a>"
        else:
            summary = self.summary

        return {
            "captured": self.captured.isoformat(),
            "title": self.title,
            "version": self.version,
            "source_platform": self.source_platform,
            "source_repo": self.source_repo_url,
            "source": self.source_url,
            "revision": self.revision,
            "diff_url": self.diff_url,
            "notes_url": self.notes_url,
            "summary": summary,
            "net_score": str(self.net_score) if self.net_score is not None else None,
            "published": self.published,
        }


class Discovery:
    """Discovered component from a scan"""

    def __init__(
        self,
        provider: ReleaseProvider,
        name: str,
        session: str,
        node: str,
        entity_picture_url: str | None = None,
        current_version: str | None = None,
        latest_version: str | None = None,
        can_build: bool = False,
        can_restart: bool = False,
        can_pull: bool = False,
        status: str = "on",
        publish_policy: PublishPolicy = PublishPolicy.HOMEASSISTANT,
        update_type: str | None = "Update",
        update_policy: UpdatePolicy = UpdatePolicy.PASSIVE,
        version_policy: VersionPolicy = VersionPolicy.AUTO,
        version_basis: str | None = None,
        title_template: str = "{discovery.name} {discovery.update_type} on {discovery.node}",
        display_name: str | None = None,
        device_icon: str | None = None,
        custom: dict[str, Any] | None = None,
        throttled: bool = False,
        unchecked: bool = False,
        previous: Discovery | None = None,
        release_detail: ReleaseDetail | None = None,
        installation_detail: DiscoveryInstallationDetail | None = None,
        current_detail: DiscoveryArtefactDetail | None = None,
        latest_detail: DiscoveryArtefactDetail | None = None,
        cooldown: CooldownStatus | None = None,
        tag_move: TagMove | None = None,
        pinned_release: PinnedRelease | None = None,
        update_kind: UpdateKind | None = None,
        hold: Hold | None = None,
        rollback: RollbackPoint | None = None,
        signature: SignatureReport | None = None,
    ) -> None:
        self.provider: ReleaseProvider = provider
        self.source_type: str = provider.source_type
        self.session: str = session
        self.source_name: str = name  # as the provider knows it, e.g. to find the container in Docker
        self.name: str = sanitize_name(name)  # as published, and used in commands
        self.node: str = node
        self.entity_picture_url: str | None = entity_picture_url
        self.current_version: str | None = current_version
        self.latest_version: str | None = latest_version
        self.can_pull: bool = can_pull
        self.can_build: bool = can_build
        self.can_restart: bool = can_restart
        self.title_template: str | None = title_template
        self.display_name: str | None = display_name
        self.device_icon: str | None = device_icon
        self.update_type: str | None = update_type
        self.status: str = status
        self.publish_policy: PublishPolicy = publish_policy
        self.update_policy: UpdatePolicy = update_policy
        self.version_policy: VersionPolicy = version_policy
        self.version_basis: str | None = version_basis
        self.update_last_attempt: float | None = None
        self.custom: dict[str, Any] = custom or {}
        self.throttled: bool = throttled
        # the latest version wasn't confirmed by this scan, so may be the one found by an earlier scan
        self.unchecked: bool = unchecked
        self.scan_count: int
        self.first_timestamp: float
        self.last_timestamp: float = time.time()
        self.check_timestamp: float | None = time.time()
        self.release_detail: ReleaseDetail | None = release_detail
        self.current_detail: DiscoveryArtefactDetail | None = current_detail
        self.latest_detail: DiscoveryArtefactDetail | None = latest_detail
        self.installation_detail: DiscoveryInstallationDetail | None = installation_detail
        self.cooldown: CooldownStatus | None = cooldown  # supply chain cooldown for the latest version, RFC 0002
        self.tag_move: TagMove | None = tag_move  # versioned tag seen pointing at a different digest
        self.pinned_release: PinnedRelease | None = pinned_release  # newer release than a pinned version
        self.update_kind: UpdateKind | None = update_kind
        self.hold: Hold | None = hold  # why the latest version isn't offered or installed automatically
        self.rollback: RollbackPoint | None = rollback  # the last update, if it can be undone
        self.signature: SignatureReport | None = signature  # only if signatures are checked

        if previous:
            self.update_last_attempt = previous.update_last_attempt
            self.first_timestamp = previous.first_timestamp
            self.scan_count = previous.scan_count + 1
        else:
            self.first_timestamp = time.time()
            self.scan_count = 1
        if throttled and previous:
            # roll forward last non-throttled check
            self.check_timestamp = previous.check_timestamp
        elif not throttled:
            self.check_timestamp = time.time()

    def __repr__(self) -> str:
        """Build a custom string representation"""
        return (
            f"Discovery('{self.name}','{self.source_type}',current={self.current_version},latest={self.latest_version})"
        )

    def __str__(self) -> str:
        """Dump the attrs"""

        def stringify(v: Any) -> str | int | float | bool:
            return str(v) if not isinstance(v, (str, int, float, bool)) else v

        dump = {k: stringify(v) for k, v in self.__dict__.items()}
        return json.dumps(dump)

    @property
    def latest_digest(self) -> str | None:
        """Digest of the latest release found by the scan, where the provider has one, e.g. `sha256:...`"""
        return getattr(self.latest_detail, "image_digest", None)

    def command_digest(self, command: str) -> str | None:
        """Digest of the release a command would install"""
        if command == COMMAND_ROLLBACK:
            return self.rollback.previous_digest if self.rollback else None
        return self.latest_digest

    @property
    def needs_compose_change(self) -> bool:
        """The latest version shown is another tag, which only a change to the compose file can install

        Updates2MQTT never edits compose files, so this update can't be installed from here
        """
        return self.pinned_release is not None and self.pinned_release.advised

    @property
    def can_update(self) -> bool:
        if self.needs_compose_change:
            return False
        return self.can_pull or self.can_build or self.can_restart

    @property
    def features(self) -> list[str]:
        results = []
        if self.can_update:
            # public install-neutral capabilities and Home Assistant features
            results.append("INSTALL")
            results.append("PROGRESS")
        if self.release_detail and self.release_detail.notes_url:
            results.append("RELEASE_NOTES")
        return results

    @property
    def title(self) -> str:
        if self.display_name:
            return self.display_name
        if self.title_template:
            return self.title_template.format(discovery=self)
        return self.name

    def as_dict(self) -> StrKeyedDict:
        results: StrKeyedDict = {
            "name": self.name,
            "node": self.node,
            "provider": {"source_type": self.provider.source_type},
            "first_scan": {"timestamp": timestamp(self.first_timestamp)},
            "last_scan": {
                "timestamp": timestamp(self.last_timestamp),
                "session": self.session,
                "throttled": self.throttled,
            },
            "scan_count": self.scan_count,
            "installed_version": self.current_version,
            "latest_version": self.latest_version,
            "version_basis": self.version_basis,
            "update_kind": str(self.update_kind) if self.update_kind else None,
            "title": self.title,
            "can_update": self.can_update,
            "can_build": self.can_build,
            "can_restart": self.can_restart,
            "device_icon": self.device_icon,
            "update_type": self.update_type,
            "status": self.status,
            "features": self.features,
            "entity_picture_url": self.entity_picture_url,
            "update_policy": str(self.update_policy),
            "publish_policy": str(self.publish_policy),
            "version_policy": str(self.version_policy),
            "update": {"last_attempt": timestamp(self.update_last_attempt), "in_progress": False},
            "installation_detail": self.installation_detail.as_dict() if self.installation_detail else None,
            "current_detail": self.current_detail.as_dict() if self.current_detail else None,
            "latest_detail": self.latest_detail.as_dict() if self.latest_detail else None,
        }
        if self.release_detail:
            results["release"] = self.release_detail.as_dict() if self.release_detail else None
        if self.custom:
            results[self.source_type] = self.custom
        results["cooldown"] = self.cooldown.as_dict() if self.cooldown else None
        results["held"] = self.hold.as_dict() if self.hold else None
        results["rollback"] = self.rollback.as_dict() if self.rollback else None
        results["tag_moved"] = self.tag_move.as_dict() if self.tag_move else None
        results["signature"] = self.signature.as_dict() if self.signature else None
        results["pinned_release"] = self.pinned_release.as_dict() if self.pinned_release else None
        return results


class ReleaseProvider:
    """Abstract base class for release providers, such as container scanners or package managers API calls"""

    def __init__(self, node_cfg: NodeConfig, source_type: str = "base") -> None:
        self.source_type: str = source_type
        self.discoveries: dict[str, Discovery] = {}
        self.node_cfg: NodeConfig = node_cfg
        self.log: Any = structlog.get_logger().bind(integration=self.source_type)
        self.stopped = Event()
        # strong references, as the event loop only keeps weak ones to tasks
        self.background_tasks: set[asyncio.Task[Any]] = set()
        # why the provider can't reach what it scans, e.g. no Docker daemon, or None while it can
        self.diagnosis: str | None = None

    @property
    def available(self) -> bool:
        """False while the provider can't reach what it scans, so it has nothing to scan or update"""
        return self.diagnosis is None

    def status(self) -> dict[str, Any]:
        """Summary for the node's heartbeat"""
        return {"available": self.available, "diagnosis": self.diagnosis}

    def initialize(self) -> None:
        """Initialize any loops or background tasks, make any startup API calls"""

    def stop(self) -> None:
        """Stop any loops or background tasks"""
        self.log.info("Asking release provider to stop", source_type=self.source_type)
        self.stopped.set()

    def close(self) -> None:
        """Release held resources, e.g. connections, once no scan or update can still be running"""

    def spawn(self, coro: Coroutine[Any, Any, Any], name: str) -> asyncio.Task[Any]:
        """Run in the background, holding a reference so the task isn't garbage collected"""
        task: asyncio.Task[Any] = asyncio.create_task(coro, name=name)
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    @property
    def updating(self) -> bool:
        """True while an update is being applied, which may restart the MQTT broker itself"""
        return False

    def __str__(self) -> str:
        """Stringify"""
        return f"{self.source_type} Discovery"

    @abstractmethod
    async def update(self, discovery: Discovery, trigger: UpdateTrigger = UpdateTrigger.COMMAND) -> bool:
        """Attempt to update the component version

        Runs on the event loop alongside other updates, so blocking work must be offloaded
        to a subprocess or thread
        """

    @abstractmethod
    async def rescan(self, discovery: Discovery) -> Discovery | None:
        """Rescan a previously discovered component"""

    @abstractmethod
    async def scan(self, session: str) -> AsyncGenerator[Discovery]:
        """Scan for components to monitor"""
        # force recognition as an async generator
        if False:
            yield 0  # type: ignore[unreachable]

    @abstractmethod
    async def command(
        self,
        discovery_name: str,
        command: str,
        on_update_start: Callable[[Discovery], None],
        on_update_end: Callable[[Discovery], None],
        trigger: UpdateTrigger = UpdateTrigger.COMMAND,
    ) -> bool:
        """Execute a command on a discovered component"""

    @abstractmethod
    def resolve(self, discovery_name: str) -> Discovery | None:
        """Resolve a discovered component by name"""
