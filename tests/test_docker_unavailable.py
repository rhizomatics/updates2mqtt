"""Docker enabled, but no daemon to reach: diagnose it, keep running, and report it in the heartbeat"""

import os
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import Mock, patch

import docker.errors
import pytest
import requests.exceptions
from docker import DockerClient

import updates2mqtt.integrations.docker as mut
from tests.lib_test import docker_config
from updates2mqtt.app import App
from updates2mqtt.config import NodeConfig, RegistryAPI, RegistryConfig
from updates2mqtt.model import Discovery

NO_DAEMON = docker.errors.DockerException(
    "Error while fetching server API version: ('Connection aborted.', FileNotFoundError(2, 'No such file or directory'))"
)


def unconnected_provider(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> mut.DockerProvider:
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path / 'docker.sock'}")
    with patch("docker.from_env", side_effect=NO_DAEMON):
        return mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DOCKER_CLIENT)),
            NodeConfig(),
            self_bounce=Event(),
        )


async def scan_all(uut: mut.DockerProvider) -> list[Discovery]:
    return [d async for d in uut.scan("test-session", shuffle=False)]


# === diagnosis ===


def test_diagnose_missing_socket(tmp_path: Path) -> None:
    diagnosis: str = mut.diagnose_docker_connection(NO_DAEMON, f"unix://{tmp_path / 'docker.sock'}")
    assert diagnosis.startswith(f"No Docker socket at {tmp_path / 'docker.sock'}")
    assert "DOCKER_HOST" in diagnosis
    assert "enabled: false" in diagnosis


def test_diagnose_default_host_when_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    with patch("pathlib.Path.exists", return_value=False):
        assert "/var/run/docker.sock" in mut.diagnose_docker_connection(NO_DAEMON)


@pytest.mark.skipif(os.geteuid() == 0, reason="root can use any socket")
def test_diagnose_socket_permission(tmp_path: Path) -> None:
    sock: Path = tmp_path / "docker.sock"
    sock.touch(mode=0o000)
    diagnosis: str = mut.diagnose_docker_connection(NO_DAEMON, f"unix://{sock}")
    assert diagnosis.startswith(f"No permission to use the Docker socket at {sock}")
    assert f"gid {sock.stat().st_gid}" in diagnosis


def test_diagnose_socket_not_answering(tmp_path: Path) -> None:
    sock: Path = tmp_path / "docker.sock"
    sock.touch()
    assert "is the Docker daemon running?" in mut.diagnose_docker_connection(NO_DAEMON, f"unix://{sock}")


def test_diagnose_remote_host() -> None:
    diagnosis: str = mut.diagnose_docker_connection(NO_DAEMON, "tcp://docker-proxy:2375")
    assert diagnosis.startswith("Unable to reach the Docker API at tcp://docker-proxy:2375")


# === provider ===


def test_provider_created_without_daemon(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    uut: mut.DockerProvider = unconnected_provider(monkeypatch, tmp_path)
    assert not uut.available
    assert uut.diagnosis is not None
    assert uut.diagnosis.startswith("No Docker socket")
    assert uut.status() == {"available": False, "diagnosis": uut.diagnosis}
    with pytest.raises(mut.DockerUnavailableError):
        _ = uut.client
    uut.initialize()  # no self-bounce helper cleanup to attempt


async def test_scan_without_daemon_finds_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    uut: mut.DockerProvider = unconnected_provider(monkeypatch, tmp_path)
    with patch("docker.from_env", side_effect=NO_DAEMON):
        assert await scan_all(uut) == []
    assert not uut.available


async def test_warning_logged_once_while_unavailable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    uut: mut.DockerProvider = unconnected_provider(monkeypatch, tmp_path)
    uut.log = Mock()
    with patch("docker.from_env", side_effect=NO_DAEMON):
        await scan_all(uut)
        await scan_all(uut)
    uut.log.warning.assert_not_called()


async def test_scan_connects_once_daemon_reachable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mock_docker_client: DockerClient
) -> None:
    uut: mut.DockerProvider = unconnected_provider(monkeypatch, tmp_path)
    monkeypatch.setattr(uut, "analyze", lambda c, session, *_args: Discovery(uut, c.name, session, "node001"))
    with patch("docker.from_env", return_value=mock_docker_client):
        discoveries: list[Discovery] = await scan_all(uut)
    assert uut.available
    assert uut.status() == {"available": True, "diagnosis": None}
    assert len(discoveries) == len(mock_docker_client.containers.list())
    assert uut.docker_client_image_lookup.client is mock_docker_client


async def test_scan_lost_connection_marks_unavailable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mock_docker_client: DockerClient
) -> None:
    monkeypatch.setenv("DOCKER_HOST", f"unix://{tmp_path / 'docker.sock'}")
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig(), self_bounce=Event())
    assert uut.available
    monkeypatch.setattr(
        mock_docker_client.containers,
        "list",
        Mock(side_effect=requests.exceptions.ConnectionError("Connection aborted.")),
    )

    assert await scan_all(uut) == []

    assert uut.status()["available"] is False
    assert uut.docker_client_image_lookup.client is None


async def test_scan_api_error_still_raised(monkeypatch: pytest.MonkeyPatch, mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig(), self_bounce=Event())
    monkeypatch.setattr(mock_docker_client.containers, "list", Mock(side_effect=docker.errors.APIError("server error")))
    with pytest.raises(docker.errors.APIError):
        await scan_all(uut)
    assert uut.available


async def test_command_ignored_while_unavailable(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    uut: mut.DockerProvider = unconnected_provider(monkeypatch, tmp_path)
    uut.discoveries["app"] = Discovery(uut, "app", "test-session", "node001", can_pull=True)
    on_start = Mock()
    assert not await uut.command("app", "install", on_start, Mock())
    on_start.assert_not_called()


def test_registry_lookup_without_client() -> None:
    from updates2mqtt.helpers import Throttler
    from updates2mqtt.integrations.docker_enrich import DockerClientVersionLookup, DockerImageInfo

    uut = DockerClientVersionLookup(None, Throttler(), RegistryConfig())
    result: DockerImageInfo = uut.lookup(DockerImageInfo("nginx:latest"))
    assert result.error == "Docker daemon not connected"


# === app ===


async def test_app_scan_keeps_entities_while_unavailable(app_with_mocked_external_dependencies: App) -> None:
    uut: App = app_with_mocked_external_dependencies
    scanner: Any = uut.scanners[0]
    scanner.available = False

    async def nothing(*_args: Any) -> Any:
        if False:
            yield  # type: ignore[unreachable]

    scanner.scan = nothing
    await uut.scan()

    uut.publisher.clean_topics.assert_not_called()  # type: ignore[attr-defined]
    assert uut.scan_count == 0


async def test_app_heartbeat_on_availability_change(app_with_mocked_external_dependencies: App) -> None:
    uut: App = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]
    scanner: Any = uut.scanners[0]
    scanner.status.return_value = {"available": False, "diagnosis": "No Docker socket at /var/run/docker.sock"}

    async def lose_daemon(*_args: Any) -> Any:
        scanner.available = False
        if False:
            yield  # type: ignore[unreachable]

    scanner.scan = lose_daemon
    await uut.scan()

    uut.publisher.publish_confirmed.assert_called_once()  # type: ignore[attr-defined]
    _topic, payload = uut.publisher.publish_confirmed.call_args.args  # type: ignore[attr-defined]
    assert payload["providers"] == {
        "unit_test": {"available": False, "diagnosis": "No Docker socket at /var/run/docker.sock"}
    }
