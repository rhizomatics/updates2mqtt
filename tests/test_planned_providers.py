"""Incus and Podman stubs: found when Docker isn't, and reported with a note that support is planned"""

import json
import os
import shutil
import socketserver
import tempfile
import threading
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any

import pytest

import updates2mqtt.app
from updates2mqtt.app import App
from updates2mqtt.config import IncusConfig, NodeConfig, PodmanConfig
from updates2mqtt.integrations.incus import IncusProvider
from updates2mqtt.integrations.local_api import PlannedProvider, probe_unix_socket, unix_socket_path
from updates2mqtt.integrations.podman import PodmanProvider, is_rootless_socket

INCUS_VERSION_BODY: dict[str, Any] = {"metadata": {"environment": {"server_version": "6.0.5"}}}
INCUS_GUEST_BODY: dict[str, Any] = {
    "state": "Started",
    "api_version": "1.0",
    "instance_type": "container",
    "location": "incushost",
}
PODMAN_VERSION_BODY: dict[str, Any] = {"Version": "5.4.2", "ApiVersion": "1.41"}


class UnixHTTPServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


@pytest.fixture
def short_dir() -> Iterator[Path]:
    """Unix socket paths are limited to about 100 characters, which pytest's tmp_path can exceed"""
    path = Path(tempfile.mkdtemp(prefix="u2m", dir="/tmp" if Path("/tmp").is_dir() else None))
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def api_server(short_dir: Path) -> Iterator[Callable[[str, bytes], Path]]:
    """Serve one fixed response on a unix socket, as a container engine's API would"""
    servers: list[UnixHTTPServer] = []

    def serve(name: str, body: bytes) -> Path:
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args: Any) -> None:
                pass

            def address_string(self) -> str:
                return "unix"

        socket_path: Path = short_dir / name
        server = UnixHTTPServer(str(socket_path), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return socket_path

    yield serve
    for server in servers:
        server.shutdown()
        server.server_close()


def incus_at(monkeypatch: pytest.MonkeyPatch, socket_path: Path, guest_socket: Path | None = None) -> IncusProvider:
    """Incus API only at `socket_path`, and the guest API only at `guest_socket`"""
    monkeypatch.setenv("INCUS_SOCKET", str(socket_path))
    monkeypatch.setattr("updates2mqtt.integrations.incus.INCUS_DIRS", ())
    monkeypatch.setattr(
        "updates2mqtt.integrations.incus.GUEST_API_SOCKET", str(guest_socket or socket_path.with_name("no-guest.sock"))
    )
    monkeypatch.delenv("INCUS_DIR", raising=False)
    return IncusProvider(IncusConfig(), NodeConfig())


# === probe ===


def test_unix_socket_path() -> None:
    assert unix_socket_path("unix:///run/podman/podman.sock") == Path("/run/podman/podman.sock")
    assert unix_socket_path("ssh://core@host/run/podman/podman.sock") is None
    assert unix_socket_path(None) is None


def test_probe_no_socket(short_dir: Path) -> None:
    assert probe_unix_socket(short_dir / "none.sock", "/version") is None


def test_probe_reads_version(api_server: Callable[[str, bytes], Path]) -> None:
    socket_path: Path = api_server("podman.sock", json.dumps(PODMAN_VERSION_BODY).encode())
    probe = probe_unix_socket(socket_path, "/version")
    assert probe is not None
    assert probe.body == PODMAN_VERSION_BODY
    assert probe.error is None


def test_probe_unexpected_response(api_server: Callable[[str, bytes], Path]) -> None:
    socket_path: Path = api_server("odd.sock", b"not json")
    probe = probe_unix_socket(socket_path, "/version")
    assert probe is not None
    assert probe.body is None
    assert probe.error is not None
    assert probe.error.startswith("not answering")


def test_probe_nothing_listening(short_dir: Path) -> None:
    stale: Path = short_dir / "stale.sock"
    stale.touch()
    probe = probe_unix_socket(stale, "/version", timeout=1)
    assert probe is not None
    assert probe.error is not None
    assert probe.error.startswith("not answering")


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any socket")
def test_probe_no_permission(short_dir: Path) -> None:
    locked: Path = short_dir / "locked.sock"
    locked.touch(mode=0o000)
    probe = probe_unix_socket(locked, "/version")
    assert probe is not None
    assert probe.error == f"no permission to use the socket (gid {locked.stat().st_gid})"


# === socket locations ===


def test_incus_socket_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INCUS_SOCKET", "/custom/incus.sock")
    monkeypatch.setenv("INCUS_DIR", "/srv/incus")
    assert IncusProvider(IncusConfig(), NodeConfig()).socket_candidates() == [
        Path("/custom/incus.sock"),
        Path("/srv/incus/unix.socket"),
        Path("/var/lib/incus/unix.socket"),
        Path("/run/incus/unix.socket"),
    ]


def test_incus_socket_candidates_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("INCUS_SOCKET", raising=False)
    monkeypatch.delenv("INCUS_DIR", raising=False)
    assert IncusProvider(IncusConfig(), NodeConfig()).socket_candidates() == [
        Path("/var/lib/incus/unix.socket"),
        Path("/run/incus/unix.socket"),
    ]


def test_podman_socket_candidates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTAINER_HOST", "unix:///custom/podman.sock")
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    assert PodmanProvider(PodmanConfig(), NodeConfig()).socket_candidates() == [
        Path("/custom/podman.sock"),
        Path("/run/podman/podman.sock"),
        Path("/run/user/1000/podman/podman.sock"),
    ]


def test_podman_socket_candidates_remote_host_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTAINER_HOST", "ssh://core@podman-host/run/podman/podman.sock")
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert PodmanProvider(PodmanConfig(), NodeConfig()).socket_candidates() == [
        Path("/run/podman/podman.sock"),
        Path(f"/run/user/{os.getuid()}/podman/podman.sock"),
    ]


# === detection ===


def test_incus_detected(monkeypatch: pytest.MonkeyPatch, api_server: Callable[[str, bytes], Path]) -> None:
    socket_path: Path = api_server("incus.sock", json.dumps(INCUS_VERSION_BODY).encode())
    uut: IncusProvider = incus_at(monkeypatch, socket_path)
    assert uut.detect()
    assert uut.diagnosis == (
        f"Incus 6.0.5 API found at {socket_path}. Incus isn't supported yet, support is planned, "
        "see https://github.com/rhizomatics/updates2mqtt/issues/230"
    )
    assert uut.status() == {"available": False, "diagnosis": uut.diagnosis, "api": str(socket_path), "version": "6.0.5"}


def test_podman_detected(monkeypatch: pytest.MonkeyPatch, api_server: Callable[[str, bytes], Path]) -> None:
    socket_path: Path = api_server("podman.sock", json.dumps(PODMAN_VERSION_BODY).encode())
    monkeypatch.setenv("CONTAINER_HOST", f"unix://{socket_path}")
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)  # so the socket counts as rootful
    uut = PodmanProvider(PodmanConfig(), NodeConfig())
    assert uut.detect()
    assert uut.diagnosis is not None
    assert uut.diagnosis == (
        f"Podman 5.4.2 API found at {socket_path}. To use it through the Docker integration, in beta, "
        f"set DOCKER_HOST=unix://{socket_path}, see https://updates2mqtt.rhizomatics.org.uk/configuration/podman/"
    )


def test_podman_rootless_detected(
    monkeypatch: pytest.MonkeyPatch, api_server: Callable[[str, bytes], Path], short_dir: Path
) -> None:
    """No DOCKER_HOST advice for rootless Podman, which isn't supported yet"""
    socket_path: Path = api_server("podman.sock", json.dumps(PODMAN_VERSION_BODY).encode())
    monkeypatch.setenv("CONTAINER_HOST", f"unix://{socket_path}")
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(short_dir))
    uut = PodmanProvider(PodmanConfig(), NodeConfig())
    assert uut.detect()
    assert uut.diagnosis == (
        f"Podman 5.4.2 API found at {socket_path}. Rootless Podman isn't supported yet, only rootful Podman, in beta, "
        "see https://updates2mqtt.rhizomatics.org.uk/configuration/podman/"
    )


def test_is_rootless_socket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert not is_rootless_socket(Path("/run/podman/podman.sock"))
    assert is_rootless_socket(Path("/run/user/1000/podman/podman.sock"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/var/run/user-1000")
    assert is_rootless_socket(Path("/var/run/user-1000/podman/podman.sock"))


def test_podman_detected_unusable(monkeypatch: pytest.MonkeyPatch, short_dir: Path) -> None:
    """No DOCKER_HOST advice for a socket that can't be used as it is"""
    stale: Path = short_dir / "podman.sock"
    stale.touch()
    monkeypatch.setenv("CONTAINER_HOST", f"unix://{stale}")
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)  # so the socket counts as rootful
    monkeypatch.setattr("updates2mqtt.integrations.local_api.PROBE_TIMEOUT", 1)
    uut = PodmanProvider(PodmanConfig(), NodeConfig())
    assert uut.detect()
    assert uut.diagnosis is not None
    assert uut.diagnosis.startswith(f"Podman API socket found at {stale}, but not answering")
    assert uut.diagnosis.endswith(
        "Rootful Podman works, in beta, through its Docker compatible API, "
        "see https://updates2mqtt.rhizomatics.org.uk/configuration/podman/"
    )


def test_detected_without_version(monkeypatch: pytest.MonkeyPatch, short_dir: Path) -> None:
    stale: Path = short_dir / "incus.sock"
    stale.touch()
    monkeypatch.setattr("updates2mqtt.integrations.local_api.PROBE_TIMEOUT", 1)
    uut: IncusProvider = incus_at(monkeypatch, stale)
    assert uut.detect()
    assert uut.diagnosis is not None
    assert uut.diagnosis.startswith(f"Incus API socket found at {stale}, but not answering")
    assert uut.status()["version"] is None


def test_incus_guest_detected(monkeypatch: pytest.MonkeyPatch, api_server: Callable[[str, bytes], Path]) -> None:
    """Running in an Incus container, only the guest API is there, as in an OCI app container"""
    guest: Path = api_server("guest.sock", json.dumps(INCUS_GUEST_BODY).encode())
    uut: IncusProvider = incus_at(monkeypatch, guest.with_name("none.sock"), guest_socket=guest)
    assert uut.detect()
    assert uut.diagnosis == (
        f"Running in an Incus container on incushost, found from the guest API at {guest}, which can't list or "
        "update instances. Incus isn't supported yet, support is planned, "
        "see https://github.com/rhizomatics/updates2mqtt/issues/230"
    )
    assert uut.status() == {"available": False, "diagnosis": uut.diagnosis, "api": str(guest), "version": None}


def test_incus_host_api_preferred_to_guest(
    monkeypatch: pytest.MonkeyPatch, api_server: Callable[[str, bytes], Path]
) -> None:
    host: Path = api_server("incus.sock", json.dumps(INCUS_VERSION_BODY).encode())
    guest: Path = api_server("guest.sock", json.dumps(INCUS_GUEST_BODY).encode())
    uut: IncusProvider = incus_at(monkeypatch, host, guest_socket=guest)
    assert uut.detect()
    assert uut.status()["api"] == str(host)
    assert uut.status()["version"] == "6.0.5"


def test_incus_guest_unexpected_response(
    monkeypatch: pytest.MonkeyPatch, api_server: Callable[[str, bytes], Path]
) -> None:
    guest: Path = api_server("guest.sock", b"[]")
    uut: IncusProvider = incus_at(monkeypatch, guest.with_name("none.sock"), guest_socket=guest)
    assert uut.detect()
    assert uut.diagnosis is not None
    assert uut.diagnosis.startswith(f"Running in an Incus instance, found from the guest API at {guest}")


def test_incus_guest_not_answering(monkeypatch: pytest.MonkeyPatch, short_dir: Path) -> None:
    guest: Path = short_dir / "guest.sock"
    guest.touch()
    monkeypatch.setattr("updates2mqtt.integrations.local_api.PROBE_TIMEOUT", 1)
    uut: IncusProvider = incus_at(monkeypatch, short_dir / "none.sock", guest_socket=guest)
    assert uut.detect()
    assert uut.diagnosis is not None
    assert uut.diagnosis.startswith(f"Incus guest API socket found at {guest}, but not answering")


def test_version_response_unexpected(monkeypatch: pytest.MonkeyPatch, api_server: Callable[[str, bytes], Path]) -> None:
    socket_path: Path = api_server("incus.sock", b"[1, 2]")
    uut: IncusProvider = incus_at(monkeypatch, socket_path)
    assert uut.detect()
    assert uut.diagnosis is not None
    assert uut.diagnosis.startswith(f"Incus API found at {socket_path}. Incus isn't supported yet")


def test_not_detected(monkeypatch: pytest.MonkeyPatch, short_dir: Path) -> None:
    uut: IncusProvider = incus_at(monkeypatch, short_dir / "none.sock")
    assert not uut.detect()
    assert uut.status() == {"available": False, "diagnosis": "No Incus API found"}


async def test_stub_does_nothing(monkeypatch: pytest.MonkeyPatch, short_dir: Path) -> None:
    uut: IncusProvider = incus_at(monkeypatch, short_dir / "none.sock")
    assert [d async for d in uut.scan("session")] == []
    assert uut.resolve("anything") is None
    assert not await uut.command("anything", "install", lambda _d: None, lambda _d: None)


# === app ===


@pytest.fixture
def detections(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record which engines the app looks for, and find every one it does"""
    checked: list[str] = []

    def detect(self: PlannedProvider) -> bool:
        checked.append(self.source_type)
        self.diagnosis = f"{self.product} API found"
        return True

    monkeypatch.setattr(PlannedProvider, "detect", detect)
    return checked


@pytest.mark.parametrize(
    ("docker_available", "enabled", "checked"),
    [
        (False, None, ["incus", "podman"]),
        (True, None, []),
        (False, False, []),
        (True, True, ["incus", "podman"]),
    ],
)
def test_app_checks_planned_providers(
    app_with_mocked_external_dependencies: App,
    detections: list[str],
    docker_available: bool,
    enabled: bool | None,
    checked: list[str],
) -> None:
    uut: App = app_with_mocked_external_dependencies
    scanner: Any = uut.scanners[0]
    scanner.source_type = "docker"
    scanner.available = docker_available
    uut.cfg.incus.enabled = enabled
    uut.cfg.podman.enabled = enabled
    assert [p.source_type for p in uut.detect_planned_providers()] == checked
    assert detections == checked


def test_app_checks_planned_providers_when_docker_disabled(
    app_with_mocked_external_dependencies: App, detections: list[str]
) -> None:
    uut: App = app_with_mocked_external_dependencies
    uut.scanners = []
    uut.cfg.incus.enabled = None
    uut.cfg.podman.enabled = None
    uut.detect_planned_providers()
    assert detections == ["incus", "podman"]


async def test_app_heartbeat_reports_planned(
    app_with_mocked_external_dependencies: App, detections: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    uut: App = app_with_mocked_external_dependencies
    uut.cfg.incus.enabled = True
    uut.planned_providers = uut.detect_planned_providers()
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]
    monkeypatch.setattr(updates2mqtt.app.App, "write_heartbeat_file", lambda _self: None)

    await uut.heartbeat()

    _topic, payload = uut.publisher.publish_confirmed.call_args.args  # type: ignore[attr-defined]
    assert detections == ["incus"]
    assert payload["providers"]["incus"] == {"available": False, "diagnosis": "Incus API found"}
    assert "unit_test" in payload["providers"]
