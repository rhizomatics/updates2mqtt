"""What was updated on this host, so it can be undone and audited, see RFC 0002

- Update history: for each container, the image its last update replaced, any release rolled back from,
  how long updates have been held, and replaced images waiting to be removed
- Audit log: an append-only record of every update and rollback, one JSON object to a line
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import structlog

from updates2mqtt.helpers import write_json_atomic
from updates2mqtt.supply_chain import iso, parse_timestamp, utcnow

log: Any = structlog.get_logger()

HISTORY_FORMAT_VERSION = 1


@dataclass
class RollbackPoint:
    """The last update of a container, and the image it replaced"""

    image_ref: str
    tag: str
    image_id: str  # installed by the update
    digest: str | None
    version: str | None
    previous_image_id: str
    previous_digest: str | None  # to pull the previous image again if it's since been removed
    previous_version: str | None
    updated: str
    keep_seconds: float = 0  # how long replaced images are kept, the cooldown when updated

    def as_dict(self) -> dict[str, Any]:
        """What a rollback would restore, as published"""
        return {"version": self.previous_version, "digest": self.previous_digest, "updated": self.updated}


@dataclass
class RolledBack:
    """A release rolled back from, so not to be installed again automatically"""

    digest: str
    version: str | None
    when: str


@dataclass
class RetiredImage:
    """A replaced image, to remove once the container has moved on from it for long enough"""

    container: str
    image_id: str
    remove_after: str


@dataclass
class HistoryState:
    updates: dict[str, RollbackPoint] = field(default_factory=dict)
    rolled_back: dict[str, RolledBack] = field(default_factory=dict)
    held_since: dict[str, str] = field(default_factory=dict)
    retired: list[RetiredImage] = field(default_factory=list)


class UpdateHistory:
    """State keyed by container name, persisted as JSON so it survives restarts and self-updates

    If the file is lost, there's nothing to roll back to until the next update, a rolled back release is no longer
    held, and replaced images aren't removed. Cooldowns aren't affected, as they come from the release history.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path: Path | None = path
        self.state: HistoryState = HistoryState()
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
            self.state = HistoryState(
                updates={k: RollbackPoint(**v) for k, v in raw["updates"].items()},
                rolled_back={k: RolledBack(**v) for k, v in raw["rolled_back"].items()},
                held_since=dict(raw["held_since"]),
                retired=[RetiredImage(**v) for v in raw["retired"]],
            )
        except Exception as e:
            log.warning(
                "Update history unreadable, starting afresh with nothing to roll back to: %s", e, path=str(self.path)
            )
            self.state = HistoryState()

    def save(self) -> None:
        if self.path is None:
            return
        try:
            write_json_atomic(self.path, {"version": HISTORY_FORMAT_VERSION, **asdict(self.state)})
            self.save_failed = False
        except Exception as e:
            if not self.save_failed:
                log.warning(
                    "Unable to save update history, rollback won't work after a restart: %s", e, path=str(self.path)
                )
            self.save_failed = True

    def updated(self, container: str, point: RollbackPoint) -> None:
        """Record an update, which also accepts the release if it had been rolled back from before"""
        with self.lock:
            self.state.updates[container] = point
            rejected: RolledBack | None = self.state.rolled_back.get(container)
            if rejected and rejected.digest == point.digest:
                del self.state.rolled_back[container]
            self.save()

    def rollback_point(self, container: str, current_image_id: str | None) -> RollbackPoint | None:
        """The image to go back to, only if the container still runs what the recorded update installed"""
        point: RollbackPoint | None = self.state.updates.get(container)
        return point if point and current_image_id and point.image_id == current_image_id else None

    def reject(self, container: str, digest: str, version: str | None) -> None:
        """Mark a release as rolled back from"""
        with self.lock:
            self.state.rolled_back[container] = RolledBack(digest, version, iso(utcnow()) or "")
            self.save()

    def rejected(self, container: str, digest: str | None) -> RolledBack | None:
        entry: RolledBack | None = self.state.rolled_back.get(container)
        return entry if entry and digest and entry.digest == digest else None

    def rolled_back(self, container: str) -> None:
        """The rollback is done, so there's nothing further back to go to, and the restored image is wanted again"""
        with self.lock:
            point: RollbackPoint | None = self.state.updates.pop(container, None)
            if point:
                self.state.retired = [
                    r
                    for r in self.state.retired
                    if not (r.container == container and r.image_id == point.previous_image_id)
                ]
            self.save()

    def hold(self, container: str, now: dt.datetime | None = None) -> dt.datetime:
        """When this container's updates started being held, carried over if the tag moves to a newer release"""
        now = now or utcnow()
        since: dt.datetime | None = parse_timestamp(self.state.held_since.get(container))
        if since is not None:
            return since
        with self.lock:
            self.state.held_since[container] = iso(now) or ""
            self.save()
        return now

    def release_hold(self, container: str) -> None:
        if container in self.state.held_since:
            with self.lock:
                self.state.held_since.pop(container, None)
                self.save()

    def retire(self, container: str, image_id: str, keep: dt.timedelta, now: dt.datetime | None = None) -> None:
        with self.lock:
            self.state.retired.append(RetiredImage(container, image_id, iso((now or utcnow()) + keep) or ""))
            self.save()

    def due_for_removal(self, now: dt.datetime | None = None) -> list[RetiredImage]:
        now = now or utcnow()
        # one with an unreadable time is never due, so an image is kept rather than removed early
        return [r for r in self.state.retired if (due := parse_timestamp(r.remove_after)) is not None and due <= now]

    def forget_retired(self, image: RetiredImage) -> None:
        with self.lock:
            self.state.retired = [r for r in self.state.retired if r != image]
            self.save()


class AuditLog:
    """Append-only log of updates and rollbacks, in JSON Lines"""

    def __init__(self, path: Path | None = None) -> None:
        self.path: Path | None = path
        self.write_failed: bool = False

    def record(self, **entry: Any) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a") as f:
                f.write(json.dumps({"time": iso(utcnow()), **entry}) + "\n")
            self.write_failed = False
        except Exception as e:
            if not self.write_failed:
                log.warning("Unable to write audit log: %s", e, path=str(self.path))
            self.write_failed = True
