"""Holding updates, rolling back, keeping replaced images and the audit log, see RFC 0002 phase 2"""

import datetime as dt
import json
from pathlib import Path
from threading import Event
from typing import Any, cast
from unittest.mock import Mock, patch

import docker.errors
import pytest
from docker import DockerClient

import updates2mqtt.integrations.docker as mut
from tests.lib_test import build_mock_container, docker_config
from updates2mqtt.config import NodeConfig
from updates2mqtt.hass_formatter import hass_format_state
from updates2mqtt.integrations.docker_enrich import DockerImageInfo
from updates2mqtt.model import Discovery, ReleaseDetail, UpdateTrigger
from updates2mqtt.supply_chain import CooldownStatus, Hold, HoldReason, evaluate_cooldown, utcnow
from updates2mqtt.update_history import AuditLog, RollbackPoint, UpdateHistory

T0 = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC)
OLD, NEW = "sha256:old-id", "sha256:new-id"
OLD_DIGEST, NEW_DIGEST = "sha256:" + "a" * 64, "sha256:" + "b" * 64


def point(**kwargs: Any) -> RollbackPoint:
    values: dict[str, Any] = {
        "image_ref": "nginx:latest",
        "tag": "latest",
        "image_id": NEW,
        "digest": NEW_DIGEST,
        "version": "2",
        "previous_image_id": OLD,
        "previous_digest": OLD_DIGEST,
        "previous_version": "1",
        "updated": T0.isoformat(),
    }
    return RollbackPoint(**(values | kwargs))


def cooldown(age_days: float = 0, days: float = 3, enforced: bool = True) -> CooldownStatus:
    seen = utcnow() - dt.timedelta(days=age_days)
    return evaluate_cooldown(f"{days}d", dt.timedelta(days=days), seen, enforced=enforced)


class Engine:
    """Enough of a Docker engine to follow which image a container runs, and which a tag points at"""

    def __init__(self, client: DockerClient, *present: str) -> None:
        self.client = cast("Any", client)
        self.running: str = present[0]
        self.tagged: str = present[0]
        self.images: dict[str, Mock] = {}
        self.removed: list[str] = []
        for image_id in present:
            self.add(image_id)
        self.client.containers.get.side_effect = lambda _name: Mock(attrs={"Image": self.running})
        self.client.images.get.side_effect = self.get
        self.client.images.pull.side_effect = self.pull
        self.client.images.remove.side_effect = self.removed.append

    def add(self, image_id: str) -> Mock:
        def tag(_repository: str, _tag: str) -> bool:
            if self.tagged != image_id and self.tagged in self.images:
                # as with Docker's containerd image store
                self.images[self.tagged].attrs["RepoDigests"] = []
            self.tagged = image_id
            return True

        digest = OLD_DIGEST if image_id == OLD else NEW_DIGEST
        image = Mock(id=image_id, attrs={"RepoDigests": [f"other@{'c' * 9}", f"nginx@{digest}"]})
        image.tag.side_effect = tag
        self.images[image_id] = image
        return image

    def get(self, image_id: str) -> Mock:
        if image_id not in self.images:
            raise docker.errors.ImageNotFound("no such image")
        return self.images[image_id]

    def pull(self, ref: str, **_kwargs: Any) -> Mock:
        return self.add(OLD if ref.endswith(OLD_DIGEST) else NEW)

    async def restart(self, discovery: Discovery) -> bool:
        self.running = self.tagged
        return True


@pytest.fixture
def engine(mock_docker_client: DockerClient) -> Engine:
    return Engine(mock_docker_client, OLD)


def provider(engine: Engine, tmp_path: Path, **cfg: Any) -> mut.DockerProvider:
    with patch("docker.from_env", return_value=engine.client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, **cfg),
            NodeConfig(),
            self_bounce=Event(),
            update_history=UpdateHistory(tmp_path / "update_history.json"),
            audit_log=AuditLog(tmp_path / "audit.jsonl"),
        )
    uut.restart = engine.restart  # type: ignore[method-assign]  # ty: ignore[invalid-assignment]
    return uut


def discovery(uut: mut.DockerProvider, name: str = "web", **kwargs: Any) -> Discovery:
    latest = DockerImageInfo("nginx:latest")
    latest.image_digest, latest.origin = NEW_DIGEST, "OCI_V2"
    d = Discovery(
        uut,
        name,
        "s1",
        "node1",
        can_pull=True,
        current_version="1",
        latest_version="2",
        current_detail=DockerImageInfo("nginx:latest"),
        latest_detail=latest,
        **kwargs,
    )
    uut.discoveries[d.name] = d
    return d


def audited(tmp_path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()]


# === holding ===


@pytest.mark.parametrize(
    ("status", "available", "held"),
    [
        (cooldown(), True, True),
        (cooldown(age_days=4), True, False),
        (cooldown(enforced=False), True, False),
        (cooldown(), False, False),
        (None, True, False),
    ],
)
def test_check_hold(engine: Engine, tmp_path: Path, status: CooldownStatus | None, available: bool, held: bool) -> None:
    hold = provider(engine, tmp_path).check_hold("web", NEW_DIGEST, available, status, Mock())
    assert (hold is not None) == held
    if hold and status:
        assert hold.reason == HoldReason.COOLDOWN
        assert hold.until == status.until


def test_hold_start_survives_tag_moving_on_then_warns_once(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    uut.update_history.hold("web", utcnow() - dt.timedelta(days=10))
    logger = Mock()
    for digest in (OLD_DIGEST, NEW_DIGEST):
        hold = uut.check_hold("web", digest, True, cooldown(), logger)
        assert hold is not None and hold.since is not None
        assert utcnow() - hold.since > dt.timedelta(days=9)
    logger.warning.assert_called_once()

    # a scan that learned nothing leaves it, one with nothing to hold ends it
    assert uut.check_hold("web", None, False, None, logger) is None
    assert "web" in uut.update_history.state.held_since
    assert uut.check_hold("web", NEW_DIGEST, False, None, logger) is None
    assert "web" not in uut.update_history.state.held_since


@pytest.mark.parametrize(
    ("policy", "cfg", "label", "held"),
    [
        ("Auto", {}, None, True),
        ("Auto", {"hold_passive": False}, "false", True),
        ("Passive", {}, None, True),
        ("Passive", {"hold_passive": False}, None, False),
        ("Passive", {}, "false", False),
        ("Passive", {"hold_passive": False}, "true", True),
        ("Passive", {}, "nope", True),
    ],
)
def test_analyze_holds(
    engine: Engine,
    tmp_path: Path,
    mock_registry: Any,
    policy: str,
    cfg: dict[str, Any],
    label: str | None,
    held: bool,
) -> None:
    uut = provider(engine, tmp_path, **cfg)
    container = build_mock_container("testy/mctest:latest")
    container.labels["updates2mqtt.update"] = policy
    if label:
        container.labels["updates2mqtt.hold_passive"] = label
    container.attrs["Config"]["Labels"] = container.labels
    with patch.object(mut, "approved_digest", return_value=NEW_DIGEST):
        found = uut.analyze(container, "s1")
    assert found is not None and found.cooldown is not None
    assert found.latest_version != found.current_version
    assert found.cooldown.active()
    assert found.cooldown.enforced == held
    assert (found.hold is not None) == held
    state = hass_format_state(found)
    assert (state["latest_version"] == state["installed_version"]) == held
    assert ("In cooldown until" in str(state.get("release_summary"))) != held


def test_held_image_logged_once_until_a_newer_one(engine: Engine, tmp_path: Path, mock_registry: Any) -> None:
    uut = provider(engine, tmp_path)
    container = build_mock_container("testy/mctest:latest", name="web")
    container.labels["updates2mqtt.update"] = "Auto"
    container.attrs["Config"]["Labels"] = container.labels
    uut.log = Mock()
    logger = uut.log.bind.return_value

    def held_logs() -> list[str]:
        return [c.kwargs["digest"] for c in logger.info.call_args_list if "held by cooldown" in c.args[0]]

    for digest, expected in (
        (OLD_DIGEST, [OLD_DIGEST]),
        (OLD_DIGEST, [OLD_DIGEST]),
        (NEW_DIGEST, [OLD_DIGEST, NEW_DIGEST]),
        (NEW_DIGEST, [OLD_DIGEST, NEW_DIGEST]),
    ):
        with patch.object(mut, "approved_digest", return_value=digest):
            found = uut.analyze(container, "s1")
        assert found is not None and found.hold is not None
        assert held_logs() == expected


def test_rolled_back_image_logged_once(engine: Engine, tmp_path: Path) -> None:
    uut, logger = provider(engine, tmp_path), Mock()
    latest = DockerImageInfo("nginx:latest")
    latest.image_digest, latest.origin = NEW_DIGEST, "OCI_V2"
    for _ in range(2):
        uut.log_hold("web", Hold(HoldReason.ROLLED_BACK, since=T0), latest, "2", logger)
    logger.info.assert_called_once()
    assert "rolled back" in logger.info.call_args.args[0]


async def test_update_and_rollback_of_container_whose_name_was_cleaned(engine: Engine, tmp_path: Path) -> None:
    def container(name: str) -> Mock:
        if name != "my__app":
            raise docker.errors.NotFound(f"No such container: {name}")
        return Mock(attrs={"Image": engine.running})

    engine.client.containers.get.side_effect = container
    uut = provider(engine, tmp_path, remove_old_image=True)
    d = discovery(uut, "my__app")
    assert await uut.update(d)
    assert engine.removed == [OLD]
    assert uut.update_history.rollback_point("my__app", NEW) is not None
    assert await uut.rollback(d)
    assert engine.running == OLD
    assert [entry["container"] for entry in audited(tmp_path)] == ["my__app", "my__app"]


async def test_held_update_only_installed_by_command(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    discovery(uut, cooldown=cooldown(), hold=Hold(HoldReason.COOLDOWN))
    with patch.object(uut, "rescan", return_value=None):
        await uut.command("web", "install", Mock(), Mock(), trigger=UpdateTrigger.AUTO)
        assert engine.running == OLD
        assert not (tmp_path / "audit.jsonl").exists()
        await uut.command("web", "install", Mock(), Mock())
    assert engine.running == NEW
    (entry,) = audited(tmp_path)
    assert entry["trigger"] == "command"
    assert entry["during_cooldown"] is True


def test_held_update_not_offered_to_home_assistant(engine: Engine, tmp_path: Path) -> None:
    d = discovery(
        provider(engine, tmp_path),
        cooldown=cooldown(),
        hold=Hold(HoldReason.COOLDOWN, since=T0),
        release_detail=ReleaseDetail(notes_url="https://example.com", summary="new"),
    )
    state = hass_format_state(d)
    assert state["latest_version"] == "1"
    # emptied rather than left out, otherwise Home Assistant keeps showing the last one
    assert state["release_summary"] == ""
    assert "release_url" not in state
    assert hass_format_state(d, in_progress=True)["latest_version"] == "2"
    attrs: dict[str, Any] = dict(d.as_dict())
    assert attrs["latest_version"] == "2"
    assert attrs["held"] == {"reason": "cooldown", "since": "2026-12-01T12:00:00+00:00", "until": None}
    d.hold = None
    assert hass_format_state(d)["latest_version"] == "2"


@pytest.mark.parametrize("notes", [None, "What changed"])
def test_warns_in_release_notes_during_cooldown(engine: Engine, tmp_path: Path, notes: str | None) -> None:
    status = evaluate_cooldown("3d", dt.timedelta(days=3), utcnow(), enforced=False)
    detail = ReleaseDetail(notes_url="https://example.com", summary=notes) if notes else None
    d = discovery(provider(engine, tmp_path), cooldown=status, release_detail=detail)
    summary = str(hass_format_state(d)["release_summary"])
    assert summary.startswith("⚠️ **In cooldown until ")
    assert "only first seen on" in summary
    assert summary.endswith(notes or ".")
    # Home Assistant may only keep this much
    assert len(status.note()) < 255
    assert len(str(hass_format_state(d, release_summary_max_size=50)["release_summary"])) == 50

    d.cooldown = cooldown(age_days=4, enforced=False)
    # the warning has to be replaced, even with no notes, otherwise Home Assistant keeps showing it
    assert hass_format_state(d)["release_summary"] == (notes or "")


def test_cooldown_note_says_if_published_later() -> None:
    status = evaluate_cooldown("3d", dt.timedelta(days=3), T0, T0 + dt.timedelta(days=1))
    assert "only published on 2 Dec 2026" in status.note()
    assert "until 5 Dec 2026" in status.note()


@pytest.mark.parametrize(
    ("setting", "hold_passive", "level", "text"),
    [
        ("3d", True, "info", "%s, updates wait until"),
        ("3d", False, "info", "Passive ones are offered straight away"),
        ("0", True, "info", "is off"),
        ("whenever", True, "warning", "no cooldown applies"),
    ],
)
def test_default_cooldown_logged_at_startup(
    engine: Engine, tmp_path: Path, setting: str, hold_passive: bool, level: str, text: str
) -> None:
    uut = provider(engine, tmp_path, cooldown=setting, hold_passive=hold_passive)
    uut.log = Mock()
    uut.initialize()
    assert text in getattr(uut.log, level).call_args_list[0].args[0]


# === update and rollback ===


async def test_update_then_rollback(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    d = discovery(uut)
    assert await uut.update(d, UpdateTrigger.AUTO)
    assert engine.running == NEW

    # a new instance, as after a restart, still knows what to go back to
    uut = provider(engine, tmp_path)
    d = discovery(uut, rollback=uut.update_history.rollback_point("web", NEW))
    assert d.command_digest("rollback") == OLD_DIGEST
    with patch.object(uut, "rescan", return_value=None):
        await uut.command("web", "rollback", Mock(), Mock())
    assert engine.running == OLD
    assert uut.update_history.rollback_point("web", OLD) is None

    # so the Auto policy doesn't put it straight back, even with no cooldown
    hold = uut.check_hold("web", NEW_DIGEST, True, None, Mock())
    assert hold is not None and hold.reason == HoldReason.ROLLED_BACK
    assert uut.check_hold("web", "sha256:" + "c" * 64, True, None, Mock()) is None

    # until asked for
    assert await uut.update(discovery(uut))
    assert uut.update_history.rejected("web", NEW_DIGEST) is None

    assert [
        (e["action"], e["trigger"], e["result"], e["from_version"], e["to_version"]) for e in audited(tmp_path)
    ] == [
        ("install", "auto", "ok", "1", "2"),
        ("rollback", "command", "ok", "2", "1"),
        ("install", "command", "ok", "1", "2"),
    ]


async def test_rollback_pulls_previous_image_if_removed(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    d = discovery(uut)
    assert await uut.update(d)
    del engine.images[OLD]
    assert await uut.rollback(d)
    assert engine.running == OLD
    assert engine.client.images.pull.call_args.args == (f"nginx@{OLD_DIGEST}",)


async def test_rollback_without_image_or_digest(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    engine.running = NEW
    uut.update_history.updated("web", point(previous_digest=None, previous_image_id="gone"))
    assert not await uut.rollback(discovery(uut))
    assert uut.update_history.rejected("web", NEW_DIGEST) is None
    assert audited(tmp_path)[0]["result"] == "failed"


async def test_rollback_refused_if_container_changed_since(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    uut.update_history.updated("web", point(image_id="something-else"))
    assert not await uut.rollback(discovery(uut))
    # and by command, with nothing published to roll back to
    on_start = Mock()
    assert not await uut.command("web", "rollback", on_start, Mock())
    on_start.assert_not_called()


async def test_failed_rollback_leaves_tag_on_running_image(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    d = discovery(uut)
    assert await uut.update(d)
    with patch.object(uut, "restart", return_value=False):
        assert not await uut.rollback(d)
    assert engine.tagged == engine.running == NEW
    assert uut.update_history.rollback_point("web", NEW) is not None  # so it can be tried again


async def test_failed_pull_abandons_update(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    engine.client.images.pull.side_effect = docker.errors.NotFound("manifest unknown")
    with patch.object(uut, "restart") as restart:
        assert not await uut.update(discovery(uut))
    restart.assert_not_called()
    assert audited(tmp_path)[0]["result"] == "failed"
    assert uut.update_history.state.updates == {}


async def test_self_update_recorded_before_container_replaced(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    assert uut.self_bounce is not None
    uut.self_bounce.set()
    with patch.object(uut, "restart", return_value=True):
        assert await uut.update(discovery(uut))
    assert audited(tmp_path)[0]["result"] == "started"
    assert uut.update_history.rollback_point("web", OLD) is None  # not until it has been replaced
    assert uut.update_history.rollback_point("web", NEW) is not None


def test_pinned_digest_has_no_rollback(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path)
    d = discovery(uut)
    d.current_detail = DockerImageInfo(f"nginx:1.27@{OLD_DIGEST}")
    uut.record_update(d, OLD, OLD_DIGEST, NEW)
    assert uut.update_history.state.updates == {}


# === replaced images ===


async def test_replaced_image_kept_for_cooldown(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path, remove_old_image=True)
    assert await uut.update(discovery(uut, cooldown=cooldown(age_days=4)))
    uut.remove_retired_images()
    assert engine.removed == []
    (retired,) = uut.update_history.state.retired
    retired.remove_after = T0.isoformat()
    uut.remove_retired_images()
    assert engine.removed == [OLD]
    assert uut.update_history.state.retired == []


async def test_rollback_keeps_restored_image(engine: Engine, tmp_path: Path) -> None:
    uut = provider(engine, tmp_path, remove_old_image=True)
    d = discovery(uut, cooldown=cooldown(age_days=4))
    assert await uut.update(d)
    assert await uut.rollback(d)
    assert [r.image_id for r in uut.update_history.state.retired] == [NEW]


# === persistence ===


def test_history_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "conf" / "update_history.json"
    uut = UpdateHistory(path)
    uut.updated("web", point())
    uut.reject("db", OLD_DIGEST, "1")
    uut.hold("web", T0)
    uut.retire("web", OLD, dt.timedelta(days=3), T0)
    loaded = UpdateHistory(path)
    assert loaded.state == uut.state
    assert loaded.due_for_removal(T0 + dt.timedelta(days=2)) == []
    assert len(loaded.due_for_removal(T0 + dt.timedelta(days=3))) == 1


@pytest.mark.parametrize("content", ["{", "[]", '{"version": 99}', '{"version": 1, "updates": {"web": {}}}'])
def test_unreadable_history_starts_afresh(tmp_path: Path, content: str) -> None:
    path = tmp_path / "update_history.json"
    path.write_text(content)
    uut = UpdateHistory(path)
    assert uut.state.updates == {}
    uut.updated("web", point())
    assert UpdateHistory(path).state.updates["web"] == point()


def test_unwritable_files_only_warn_once(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("")
    history, audit = UpdateHistory(), AuditLog(blocker / "audit.jsonl")
    history.path = blocker / "history.json"
    with patch("updates2mqtt.update_history.log") as log:
        for _ in range(2):
            history.updated("web", point())
            audit.record(action="install")
    assert log.warning.call_count == 2
    AuditLog().record(action="install")  # nowhere to write, so does nothing
