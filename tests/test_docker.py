import itertools
import time
from collections.abc import Generator
from pathlib import Path
from threading import Event
from typing import cast
from unittest.mock import ANY, Mock, PropertyMock, patch

import docker.errors
import pytest
from docker import DockerClient
from docker.models.containers import Container
from pytest_httpx import HTTPXMock
from pytest_subprocess import FakeProcess

import updates2mqtt.integrations.docker as mut
from tests.lib_test import build_mock_container, docker_config
from updates2mqtt.config import (
    DockerPackageUpdateInfo,
    NodeConfig,
    PackageUpdateInfo,
    PinnedReleases,
    RegistryAPI,
    RegistryConfig,
    UpdatePolicy,
)
from updates2mqtt.integrations.docker import ContainerCustomization, DockerComposeCommand
from updates2mqtt.integrations.docker_enrich import (
    DockerImageInfo,
    DockerServiceDetails,
    LocalContainerInfo,
    untagged_ref,
)
from updates2mqtt.model import Discovery, UpdateKind
from updates2mqtt.pinned_releases import PinnedRelease


@pytest.mark.httpx_mock(assert_all_requests_were_expected=False)
@pytest.mark.parametrize("api", [RegistryAPI.OCI_V2, RegistryAPI.DOCKER_CLIENT])
async def test_scanner(mock_docker_client: DockerClient, mock_registry: HTTPXMock, api: RegistryAPI) -> None:
    if api == RegistryAPI.DOCKER_CLIENT:
        mock_registry.reset()
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}, registry=RegistryConfig(api=api)), NodeConfig())
        session = "unit_123"
        results: list[Discovery] = [d async for d in uut.scan(session)]

    unchanged: list[Discovery] = [d for d in results if d.current_version == d.latest_version]
    assert len(unchanged) == 1
    assert unchanged[0].entity_picture_url == "https://piccy"
    assert unchanged[0].release_detail.notes_url == "https://release"  # type: ignore[union-attr]
    assert unchanged[0].current_detail.platform == "linux/amd64"  # type: ignore[union-attr]
    changed = [d for d in results if d.current_version != d.latest_version]
    assert len(changed) == 3


@pytest.mark.slow
async def test_common_packages(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        uut.pkg_enrichers[0].pkgs = {
            "common_pkg": PackageUpdateInfo(
                docker=DockerPackageUpdateInfo(image_name="common/pkg"),
                logo_url="https://commonhub/pkg/logo",
                release_notes_url="https://commonhub/pkg/logo",
                source_repo_url="https://commonhub/pkg/",
            )
        }
        session = "unit_123"
        results: list[Discovery] = [d async for d in uut.scan(session)]

    common: list[Discovery] = [d for d in results if d.current_detail.ref == "common/pkg"]  # type: ignore[union-attr]
    assert len(common) == 1
    assert common[0].entity_picture_url == "https://commonhub/pkg/logo"
    assert common[0].release_detail.notes_url == "https://commonhub/pkg/logo"  # type: ignore[union-attr]


async def test_build(mock_docker_client: DockerClient, fake_process: FakeProcess, tmpdir: Path) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        d = Discovery(
            uut,
            "build-test-dummy",
            "test-123",
            "node003",
            installation_detail=DockerServiceDetails(compose_path=str(tmpdir)),
        )
        fake_process.register(["docker", "compose", "build"], returncode=0)
        assert await uut.build(d)
        fake_process.register(["docker", "compose", "build"], returncode=33)
        assert not await uut.build(d)


def test_container_customization_default() -> None:
    uut = ContainerCustomization(Container())
    assert uut.update == UpdatePolicy.PASSIVE
    assert uut.git_repo_path is None
    assert uut.picture is None
    assert uut.relnotes is None
    assert uut.ignore is False


def test_container_customization_by_label() -> None:
    uut = ContainerCustomization(
        Container(attrs={"Config": {"Labels": {"updates2mqtt.ignore": "true", "updates2mqtt.update": "auto"}}})
    )
    assert uut.update == UpdatePolicy.AUTO
    assert uut.git_repo_path is None
    assert uut.picture is None
    assert uut.relnotes is None
    assert uut.ignore is True


def test_container_customization_by_env_var() -> None:
    uut = ContainerCustomization(Container(attrs={"Config": {"Env": {"UPD2MQTT_UPDATE=auto", "UPD2MQTT_IGNORE=true"}}}))
    assert uut.update == UpdatePolicy.AUTO
    assert uut.git_repo_path is None
    assert uut.picture is None
    assert uut.relnotes is None
    assert uut.ignore is True


def test_container_customization_env_var_with_padded_base64() -> None:
    env = ["UPD2MQTT_REGISTRY_TOKEN=c2VjcmV0MQ==", "UPD2MQTT_UPDATE=auto", "NO_VALUE"]
    uut = ContainerCustomization(Container(attrs={"Config": {"Env": env}}))
    assert uut.registry_token == "c2VjcmV0MQ=="
    assert uut.update == UpdatePolicy.AUTO


def test_container_customization_label_precedence() -> None:
    uut = ContainerCustomization(
        Container(
            attrs={
                "Config": {
                    "Env": {"UPD2MQTT_UPDATE=passive", "UPD2MQTT_IGNORE=false", "UPD2MQTT_RELNOTES=https://release.me"},
                    "Labels": {
                        "updates2mqtt.ignore": "true",
                        "updates2mqtt.update": "auto",
                        "updates2mqtt.git_repo_path": "./build",
                    },
                }
            }
        )
    )
    assert uut.update == UpdatePolicy.AUTO
    assert uut.git_repo_path == "./build"
    assert uut.picture is None
    assert uut.relnotes == "https://release.me"
    assert uut.ignore is True


async def test_fetch_pulls_image_when_can_pull(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "fetch-test-container",
            "test-session",
            "node001",
            can_pull=True,
            current_detail=DockerImageInfo("nginx:latest", platform="linux/amd64"),
        )

        mock_image = MagicMock()
        mock_image.id = "sha256:abc123"
        mock_docker_client.images.pull.return_value = mock_image  # type: ignore[attr-defined]

        await uut.fetch(discovery)

        mock_docker_client.images.pull.assert_called_once_with(  # type: ignore[attr-defined]
            "nginx:latest", platform="linux/amd64", all_tags=False
        )


async def test_fetch_skips_pull_when_cannot_pull(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "fetch-test-container",
            "test-session",
            "node001",
            can_pull=False,
            current_detail=DockerImageInfo("nginx:latest"),
        )

        await uut.fetch(discovery)

        mock_docker_client.images.pull.assert_not_called()  # type: ignore[attr-defined]


async def test_fetch_builds_when_can_build_and_pull(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "build-container",
            "test-session",
            "node001",
            can_build=True,
            can_pull=False,
            installation_detail=DockerServiceDetails(
                compose_path=str(tmpdir),
                git_repo_path=".",
            ),
        )

        with (
            patch("updates2mqtt.integrations.docker.git_check_update_available", return_value=True),
            patch.object(uut, "execute_compose") as mock_compose,
            patch("updates2mqtt.integrations.docker.git_pull", return_value=True) as mock_pull,
        ):
            await uut.fetch(discovery)

            mock_pull.assert_called_once_with(Path(tmpdir), Path("/usr/bin/git"))
            mock_compose.assert_called_once_with(
                command=DockerComposeCommand.BUILD, args=[], service=None, cwd=tmpdir, logger=ANY, project=None
            )

            mock_docker_client.images.pull.assert_not_called()  # type: ignore[attr-defined]


async def test_fetch_skips_build_when_no_pull(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "build-container",
            "test-session",
            "node001",
            can_build=True,
            can_pull=False,
            installation_detail=DockerServiceDetails(
                compose_path=str(tmpdir),
                git_repo_path=".",
            ),
        )

        with (
            patch("updates2mqtt.integrations.docker.git_pull", return_value=False) as mock_git_pull,
            patch.object(uut, "build", return_value=True) as mock_build,
        ):
            await uut.fetch(discovery)

            mock_git_pull.assert_called_once()
            mock_build.assert_not_called()


async def test_fetch_skips_build_when_no_compose_path(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "build-container",
            "test-session",
            "node001",
            can_build=True,
            can_pull=False,
            installation_detail=DockerServiceDetails(
                # no compose_path
                git_repo_path="/some/repo",
            ),
        )

        with patch.object(uut, "build") as mock_build:
            await uut.fetch(discovery)

            mock_build.assert_not_called()


@pytest.mark.slow
async def test_rescan_returns_updated_discovery(mock_docker_client: DockerClient) -> None:
    from tests.lib_test import build_mock_container

    container = build_mock_container("rescan/test:v2")
    container.name = "rescan-test-container"  # type: ignore[misc]
    mock_docker_client.containers.get.return_value = container  # type: ignore[attr-defined]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        previous_discovery = Discovery(uut, "rescan-test-container", "test-session", "node001", current_version="v1")
        previous_discovery.update_last_attempt = 1234567890.0

        result = await uut.rescan(previous_discovery)

        assert result is not None
        assert result.name == "rescan-test-container"
        assert result.session == "test-session"
        # update_last_attempt should be preserved from original discovery
        assert result.update_last_attempt == pytest.approx(1234567890.0)
        # Discovery should be stored in provider's discoveries dict
        assert "rescan-test-container" in uut.discoveries


@pytest.mark.parametrize("name", ["my__app", "a-long-project-name-for-a-stack-" * 2 + "service-1"])
async def test_rescan_finds_container_whose_name_was_cleaned(mock_docker_client: DockerClient, name: str) -> None:
    mock_docker_client.containers.get.side_effect = docker.errors.NotFound("not found")  # type: ignore[attr-defined]
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(uut, name, "test-session", "node001")
        assert discovery.name != name
        await uut.rescan(discovery)
    mock_docker_client.containers.get.assert_called_once_with(name)  # type: ignore[attr-defined]


async def test_rescan_returns_none_when_container_not_found(mock_docker_client: DockerClient) -> None:
    import docker.errors

    mock_docker_client.containers.get.side_effect = docker.errors.NotFound("Container not found")  # type: ignore[attr-defined]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(uut, "nonexistent-container", "test-session", "node001")

        result = await uut.rescan(discovery)

        assert result is None


async def test_rescan_returns_none_on_api_error(mock_docker_client: DockerClient) -> None:
    import docker.errors

    mock_docker_client.containers.get.side_effect = docker.errors.APIError("API failure")  # type: ignore[attr-defined]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(uut, "error-container", "test-session", "node001")

        result = await uut.rescan(discovery)

        assert result is None


@pytest.mark.httpx_mock(assert_all_requests_were_expected=False)
async def test_command_install_success(mock_docker_client: DockerClient, mock_registry: HTTPXMock) -> None:
    from unittest.mock import MagicMock

    from tests.lib_test import build_mock_container

    container: Container = build_mock_container("nginx:latest")
    container.name = "test-container"  # type: ignore[misc]
    mock_docker_client.containers.get.return_value = container  # type: ignore[attr-defined]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "test-container",
            "test-session",
            "node001",
            can_pull=True,
            current_detail=DockerImageInfo("nginx:latest", platform="linux/amd64"),
        )
        uut.discoveries["test-container"] = discovery

        on_start = MagicMock()
        on_end = MagicMock()

        # Mock update to return True (restart succeeded)
        with patch.object(uut, "update", return_value=True):
            result: bool = await uut.command("test-container", "install", on_start, on_end)

        assert result is True
        on_start.assert_called_once_with(discovery)
        on_end.assert_called_once()


async def test_command_install_update_fails(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "test-container",
            "test-session",
            "node001",
            can_pull=True,
            current_detail=DockerImageInfo("nginx:latest"),
        )
        uut.discoveries["test-container"] = discovery

        on_start = MagicMock()
        on_end = MagicMock()

        # Mock update to return False (restart failed)
        with patch.object(uut, "update", return_value=False):
            result = await uut.command("test-container", "install", on_start, on_end)

        assert result is False
        on_start.assert_called_once_with(discovery)
        on_end.assert_called_once_with(discovery)


async def test_command_unknown_entity(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())

        on_start = MagicMock()
        on_end = MagicMock()

        result = await uut.command("nonexistent-container", "install", on_start, on_end)

        assert result is False
        on_start.assert_not_called()
        on_end.assert_not_called()


async def test_command_unknown_command(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(uut, "test-container", "test-session", "node001", can_pull=True)
        uut.discoveries["test-container"] = discovery

        on_start = MagicMock()
        on_end = MagicMock()

        result = await uut.command("test-container", "unknown-cmd", on_start, on_end)

        assert result is False
        on_start.assert_not_called()
        on_end.assert_not_called()


async def test_command_cannot_update(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(uut, "test-container", "test-session", "node001", can_pull=False)
        uut.discoveries["test-container"] = discovery

        on_start = MagicMock()
        on_end = MagicMock()

        result = await uut.command("test-container", "install", on_start, on_end)

        assert result is False
        on_start.assert_not_called()
        on_end.assert_not_called()


async def test_command_handles_exception(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(uut, "test-container", "test-session", "node001", can_pull=True)
        uut.discoveries["test-container"] = discovery

        on_start = MagicMock()
        on_end = MagicMock()

        # Mock update to raise an exception
        with patch.object(uut, "update", side_effect=RuntimeError("Something went wrong")):
            result = await uut.command("test-container", "install", on_start, on_end)

        assert result is False
        on_start.assert_called_once_with(discovery)
        # on_end should still be called with original discovery on exception
        on_end.assert_called_once_with(discovery)


def test_analyze_throttles_on_429_error(mock_docker_client: DockerClient) -> None:
    from http import HTTPStatus
    from unittest.mock import Mock

    import docker.errors
    from requests import Response

    container = build_mock_container("throttled/image:latest")
    container.name = "throttled-container"  # type: ignore[misc]

    # Create a real APIError with a mock response that has status_code 429
    mock_response = Mock(spec=Response)
    mock_response.status_code = HTTPStatus.TOO_MANY_REQUESTS
    mock_response.reason = "Too Many Requests"
    mock_response.headers = {}
    error_429 = docker.errors.APIError("Rate limit exceeded", response=mock_response, explanation="Rate limit exceeded")

    mock_docker_client.images.get_registry_data.side_effect = error_429  # type: ignore[attr-defined]

    with patch("docker.from_env", return_value=mock_docker_client):
        node_cfg = NodeConfig()
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DOCKER_CLIENT)), node_cfg
        )
        uut.throttler.api_throttle_pause = 60  # Set to 60 seconds for test

        # First call should trigger throttling
        result = uut.analyze(container, "test-session")
        assert result is not None
        assert uut.throttler.pause_api_until["docker.io"] > time.time() - 180


def test_analyze_skips_during_throttle_period(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("throttled/image:latest")
    container.name = "throttled-container"  # type: ignore[misc]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DOCKER_CLIENT)), NodeConfig()
        )
        # Set throttle to expire in the future
        uut.throttler.pause_api_until["docker.io"] = time.time() + 300

        # Should skip analysis during throttle period
        uut.analyze(container, "test-session")

        # Should not have called get_registry_data since we're throttled
        mock_docker_client.images.get_registry_data.assert_not_called()  # type: ignore[attr-defined]


def test_analyze_resumes_after_throttle_expires(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("resumed/image:latest")
    container.name = "resumed-container"  # type: ignore[misc]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DOCKER_CLIENT)), NodeConfig()
        )
        # Set throttle to have already expired
        uut.throttler.pause_api_until["docker.io"] = time.time()

        result = uut.analyze(container, "test-session")

        # Throttle should be cleared
        assert "docker.io" not in uut.throttler.pause_api_until
        # Should have attempted to get registry data
        mock_docker_client.images.get_registry_data.assert_called()  # type: ignore[attr-defined]
        # Result should be a valid discovery (not None due to throttling)
        assert result is not None


def test_analyze_with_git_repo_uses_git_local_digest(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    """Test that analyze() calls git_local_digest when container has git_repo_path."""
    container = build_mock_container("custom/build:latest")
    container.name = "git-build-container"  # type: ignore[misc]
    # Set labels via c.labels to maintain consistency with build_mock_container
    container.labels["updates2mqtt.git_repo_path"] = "."
    container.labels["com.docker.compose.project.working_dir"] = str(tmpdir)
    # Clear RepoDigests so local_version marked as local build, triggering git_local_digest
    container.image.attrs["RepoDigests"] = []  # type: ignore[union-attr]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, allow_build=True),
            NodeConfig(),
        )

        with (
            patch("updates2mqtt.integrations.docker.git_local_digest", return_value="abc123def456789") as mock_git_ver,
            patch("updates2mqtt.integrations.docker.git_check_update_available", return_value=0),
            patch("updates2mqtt.integrations.docker.git_iso_timestamp", return_value=None),
        ):
            result = uut.analyze(container, "test-session")

        mock_git_ver.assert_called_once()
        assert result is not None
        assert result.current_version == "git:abc123def456789"
        assert result.can_build is True
        assert result.installation_detail.git_repo_path == "."  # type: ignore[union-attr]


def test_analyze_git_repo_with_updates_available(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    """Test that analyze() shows update available when git repo is behind."""
    container = build_mock_container("custom/build:latest")
    container.name = "git-update-container"  # type: ignore[misc]
    container.labels["updates2mqtt.git_repo_path"] = "."
    container.labels["com.docker.compose.project.working_dir"] = str(tmpdir)
    container.image.attrs["RepoDigests"] = []  # type: ignore[union-attr]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, allow_build=True),
            NodeConfig(),
        )

        with (
            patch("updates2mqtt.integrations.docker.git_local_digest", return_value="abc123def456789"),
            patch("updates2mqtt.integrations.docker.git_check_update_available", return_value=3),
            patch("updates2mqtt.integrations.docker.git_iso_timestamp", return_value=None),
        ):
            result = uut.analyze(container, "test-session")

        assert result is not None
        assert result.current_version == "git:abc123def456789"
        assert result.latest_version == "git:abc123def456789+3"
        assert result.can_build is True
        assert result.update_type == "Docker Build"


LOCAL_BUILD_PKGS: dict[str, PackageUpdateInfo] = {
    "anpr2mqtt": PackageUpdateInfo(
        docker=DockerPackageUpdateInfo(image_name="ghcr.io/rhizomatics/anpr2mqtt"),
        logo_url="https://example.com/anpr2mqtt.png",
        source_repo_url="https://github.com/rhizomatics/anpr2mqtt",
    )
}
ANPR_REMOTE = "git@github.com:rhizomatics/anpr2mqtt.git"
# labels a local build inherits from a base image built on uv's
UV_BASE_LABELS: dict[str, str] = {
    "org.opencontainers.image.source": "https://github.com/astral-sh/uv",
    "org.opencontainers.image.version": "0.13.10-python3.14-trixie-slim",
    "org.opencontainers.image.revision": "e3e7c1eacb980339352a5ad69affcd3b6c206c92",
    "org.opencontainers.image.title": "uv",
    "com.example.other": "kept",
}


@pytest.fixture
def no_url_checks() -> Generator[None]:
    """Release enrichment checks derived links with HTTP HEAD requests, so treat every link as valid"""
    with patch("updates2mqtt.integrations.docker_enrich.validate_url", return_value=True):
        yield


def local_build_container(tmpdir: Path, git_repo_path: str | None = "build/anpr2mqtt") -> Container:
    # compose names a build-only service's image after the project and service
    container = build_mock_container("anpr2mqtt-anpr2mqtt:latest")
    if git_repo_path:
        container.labels["updates2mqtt.git_repo_path"] = git_repo_path
    container.labels["com.docker.compose.project.working_dir"] = str(tmpdir)
    container.image.attrs["RepoDigests"] = []  # type: ignore[union-attr]
    return container


def analyze_local_build(
    mock_docker_client: DockerClient, container: Container, remote_url: str | None = ANPR_REMOTE
) -> tuple[Discovery | None, Mock]:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}, allow_build=True), NodeConfig(), LOCAL_BUILD_PKGS)
        with (
            patch("updates2mqtt.integrations.docker.git_remote_url", return_value=remote_url) as mock_remote,
            patch("updates2mqtt.integrations.docker.git_local_digest", return_value="abc123def456789"),
            patch("updates2mqtt.integrations.docker.git_check_update_available", return_value=0),
            patch("updates2mqtt.integrations.docker.git_iso_timestamp", return_value=None),
        ):
            return uut.analyze(container, "test-session"), mock_remote


@pytest.mark.usefixtures("no_url_checks")
@pytest.mark.parametrize(
    ("remote_url", "picture"),
    [
        (ANPR_REMOTE, "https://example.com/anpr2mqtt.png"),
        ("https://github.com/someone/fork", "https://www.docker.com/wp-content/uploads/2022/03/Moby-logo.png"),
        (None, "https://www.docker.com/wp-content/uploads/2022/03/Moby-logo.png"),
    ],
)
def test_analyze_local_build_matches_package_by_git_remote(
    mock_docker_client: DockerClient, tmpdir: Path, remote_url: str | None, picture: str
) -> None:
    result, mock_remote = analyze_local_build(mock_docker_client, local_build_container(tmpdir), remote_url)

    mock_remote.assert_called_once_with(Path(str(tmpdir)) / "build/anpr2mqtt", ANY)
    assert result is not None
    assert result.entity_picture_url == picture


@pytest.mark.usefixtures("no_url_checks")
def test_analyze_local_build_picture_label_beats_git_remote_match(
    mock_docker_client: DockerClient, tmpdir: Path
) -> None:
    container = local_build_container(tmpdir)
    container.labels["updates2mqtt.picture"] = "https://example.com/custom.svg"

    result, _ = analyze_local_build(mock_docker_client, container)

    assert result is not None
    assert result.entity_picture_url == "https://example.com/custom.svg"


@pytest.mark.usefixtures("no_url_checks")
def test_analyze_local_build_ignores_base_image_oci_labels(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    container = local_build_container(tmpdir)
    container.image.labels.update(UV_BASE_LABELS)  # type: ignore[union-attr]

    result, _ = analyze_local_build(mock_docker_client, container)

    assert result is not None
    assert result.release_detail is not None
    assert result.release_detail.source_repo_url == "https://github.com/rhizomatics/anpr2mqtt"
    assert result.release_detail.version is None
    assert result.release_detail.revision is None
    assert result.current_detail is not None
    current = cast("DockerImageInfo", result.current_detail)
    assert current.version is None
    assert "title" not in current.custom
    assert current.annotations == {"com.example.other": "kept"}
    assert result.current_version == "git:abc123def456789"
    # the image's own labels are left alone
    assert container.image.labels == UV_BASE_LABELS  # type: ignore[union-attr]


@pytest.mark.usefixtures("no_url_checks")
def test_analyze_local_build_without_git_keeps_oci_labels(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    container = local_build_container(tmpdir, git_repo_path=None)
    container.image.labels.update(UV_BASE_LABELS)  # type: ignore[union-attr]

    result, mock_remote = analyze_local_build(mock_docker_client, container)

    mock_remote.assert_not_called()
    assert result is not None
    assert result.release_detail is not None
    assert result.release_detail.source_repo_url == "https://github.com/astral-sh/uv"
    assert cast("DockerImageInfo", result.current_detail).version == "0.13.10-python3.14-trixie-slim"


@pytest.mark.usefixtures("no_url_checks")
def test_analyze_pulled_image_does_not_read_git_remote(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    container = build_mock_container("ghcr.io/rhizomatics/anpr2mqtt:latest")
    container.labels["updates2mqtt.git_repo_path"] = "build/anpr2mqtt"
    container.labels["com.docker.compose.project.working_dir"] = str(tmpdir)

    result, mock_remote = analyze_local_build(mock_docker_client, container)

    mock_remote.assert_not_called()
    assert result is not None
    assert result.entity_picture_url == "https://example.com/anpr2mqtt.png"


def test_analyze_git_local_digest_returns_none(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    """Test that analyze() handles git_local_digest returning None."""
    container: Container = build_mock_container("custom/build:latest")
    container.name = "git-none-container"  # type: ignore[misc]
    container.labels["updates2mqtt.git_repo_path"] = "."
    container.labels["com.docker.compose.project.working_dir"] = str(tmpdir)
    container.image.attrs["RepoDigests"] = []  # type: ignore[union-attr]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, allow_build=True),
            NodeConfig(),
        )

        with (
            patch("updates2mqtt.integrations.docker.git_local_digest", return_value=None),
            patch("updates2mqtt.integrations.docker.git_check_update_available", return_value=0),
            patch("updates2mqtt.integrations.docker.git_iso_timestamp", return_value=None),
        ):
            result = uut.analyze(container, "test-session")

        assert result is not None
        # no new version so version forced to current version to not trigger updates
        assert result.current_version is not None
        assert result.current_version == result.latest_version


async def test_execute_compose_passes_project_name(
    mock_docker_client: DockerClient, fake_process: FakeProcess, tmpdir: Path
) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        d = Discovery(
            uut,
            "keycloak",
            "test-123",
            "node003",
            installation_detail=DockerServiceDetails(
                compose_path=str(tmpdir), compose_service="keycloak", compose_project="identity"
            ),
        )
        fake_process.register(
            ["docker", "compose", "-p", "identity", "up", "--detach", "--yes", "--pull", "never", "keycloak"],
            returncode=0,
        )
        assert await uut.restart(d)


@pytest.mark.slow
def test_analyze_can_restart_when_compose_path_visible(mock_docker_client: DockerClient, tmpdir: Path) -> None:
    container = build_mock_container("custom/app:latest")
    container.labels["com.docker.compose.project.working_dir"] = str(tmpdir)
    container.labels["com.docker.compose.project"] = "myproj"

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        result = uut.analyze(container, "test-session")

    assert result is not None
    assert result.can_restart is True
    details = result.installation_detail.as_dict()  # type: ignore[union-attr]
    assert details["compose_path_found"] is True
    assert details["compose_project"] == "myproj"
    assert "portainer_stack_id" not in details


@pytest.mark.slow
def test_analyze_cannot_restart_portainer_stack(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("quay.io/keycloak/keycloak:latest")
    container.labels["com.docker.compose.project.working_dir"] = "/data/compose/52"
    container.labels["com.docker.compose.project"] = "keycloak"

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        result = uut.analyze(container, "test-session")

    assert result is not None
    assert result.can_restart is False
    details = result.installation_detail.as_dict()  # type: ignore[union-attr]
    assert details["compose_path_found"] is False
    assert details["portainer_stack_id"] == "52"


@pytest.mark.parametrize(
    ("path", "stack_id"),
    [
        ("/data/compose/52", "52"),
        ("/data/compose/1/edge/emqx", "1"),
        ("/data/compose", None),
        ("/home/me/data/compose/3", None),
        ("/data/compose/abc", None),
        (None, None),
    ],
)
def test_portainer_stack_id(path: str | None, stack_id: str | None) -> None:
    assert DockerServiceDetails(compose_path=path).portainer_stack_id == stack_id


def remove_image_provider(mock_docker_client: DockerClient, image_ids: list[str]) -> mut.DockerProvider:
    mock_docker_client.containers.get.side_effect = [Mock(attrs={"Image": image_id}) for image_id in image_ids]  # type: ignore[attr-defined]
    with patch("docker.from_env", return_value=mock_docker_client):
        return mut.DockerProvider(docker_config(discover_metadata={}, remove_old_image=True), NodeConfig())


async def test_update_removes_old_image(mock_docker_client: DockerClient) -> None:
    uut = remove_image_provider(mock_docker_client, ["sha256:old", "sha256:new"])
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value=None), patch.object(uut, "restart", return_value=True):
        assert await uut.update(d)
    mock_docker_client.images.remove.assert_called_once_with("sha256:old")  # type: ignore[attr-defined]


async def test_update_keeps_image_when_unchanged(mock_docker_client: DockerClient) -> None:
    uut = remove_image_provider(mock_docker_client, ["sha256:old", "sha256:old"])
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value=None), patch.object(uut, "restart", return_value=True):
        assert await uut.update(d)
    mock_docker_client.images.remove.assert_not_called()  # type: ignore[attr-defined]


async def test_update_keeps_image_when_restart_fails(mock_docker_client: DockerClient) -> None:
    uut = remove_image_provider(mock_docker_client, ["sha256:old", "sha256:new"])
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value=None), patch.object(uut, "restart", return_value=False):
        assert not await uut.update(d)
    mock_docker_client.images.remove.assert_not_called()  # type: ignore[attr-defined]


async def test_update_old_image_in_use(mock_docker_client: DockerClient) -> None:
    uut = remove_image_provider(mock_docker_client, ["sha256:old", "sha256:new"])
    mock_docker_client.images.remove.side_effect = docker.errors.APIError("conflict", explanation="image is in use")  # type: ignore[attr-defined]
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value=None), patch.object(uut, "restart", return_value=True):
        assert await uut.update(d)


async def test_update_default_does_not_remove(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value=None), patch.object(uut, "restart", return_value=True):
        assert await uut.update(d)
    mock_docker_client.images.remove.assert_not_called()  # type: ignore[attr-defined]


def test_remove_old_image_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not docker_config().remove_old_image
    monkeypatch.setenv("U2M_REMOVE_OLD_IMAGE", "true")
    assert docker_config().remove_old_image


def recreate_provider(mock_docker_client: DockerClient, image_ids: list[str]) -> mut.DockerProvider:
    mock_docker_client.containers.get.side_effect = [Mock(attrs={"Image": image_id}) for image_id in image_ids]  # type: ignore[attr-defined]
    with patch("docker.from_env", return_value=mock_docker_client):
        return mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())


async def test_update_waits_for_recreate(mock_docker_client: DockerClient) -> None:
    # initial lookup, then still old image while recreation in progress, then new
    uut = recreate_provider(mock_docker_client, ["sha256:old", "sha256:old", "sha256:new"])
    d = Discovery(uut, "fred", "test-123", "node003")
    with (
        patch.object(uut, "fetch", return_value="sha256:new"),
        patch.object(uut, "restart", return_value=True),
        patch("updates2mqtt.integrations.docker.asyncio.sleep") as mock_sleep,
    ):
        assert await uut.update(d)
    mock_sleep.assert_called_once_with(mut.RECREATE_WAIT_INTERVAL)
    assert mock_docker_client.containers.get.call_count == 3  # type: ignore[attr-defined]


async def test_update_wait_for_recreate_times_out(
    mock_docker_client: DockerClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mut, "RECREATE_WAIT_TIMEOUT", 0)
    uut = recreate_provider(mock_docker_client, ["sha256:old", "sha256:old"])
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value="sha256:new"), patch.object(uut, "restart", return_value=True):
        assert await uut.update(d)
    assert mock_docker_client.containers.get.call_count == 2  # type: ignore[attr-defined]


async def test_update_no_wait_when_image_unchanged(mock_docker_client: DockerClient) -> None:
    uut = recreate_provider(mock_docker_client, ["sha256:old"])
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value="sha256:old"), patch.object(uut, "restart", return_value=True):
        assert await uut.update(d)
    assert mock_docker_client.containers.get.call_count == 1  # type: ignore[attr-defined]


async def test_update_no_wait_when_self_bouncing(mock_docker_client: DockerClient) -> None:
    uut = recreate_provider(mock_docker_client, ["sha256:old"])
    uut.self_bounce = Event()
    uut.self_bounce.set()
    d = Discovery(uut, "fred", "test-123", "node003")
    with patch.object(uut, "fetch", return_value="sha256:new"), patch.object(uut, "restart", return_value=True):
        assert await uut.update(d)
    assert mock_docker_client.containers.get.call_count == 1  # type: ignore[attr-defined]


def test_container_customization_name() -> None:
    uut = ContainerCustomization(Container(attrs={"Config": {"Labels": {"updates2mqtt.name": "Mosquitto Broker"}}}))
    assert uut.name == "Mosquitto Broker"
    uut = ContainerCustomization(Container(attrs={"Config": {"Env": ["UPD2MQTT_NAME=Frigate NVR"]}}))
    assert uut.name == "Frigate NVR"


def test_container_customization_warns_unrecognised_once() -> None:
    ContainerCustomization.warned_unrecognised.clear()
    container = Container(
        attrs={
            "Name": "/mqtt",
            "Config": {
                "Labels": {
                    "updates2mqtt.compose_path": "/opt/HA/docker-compose.yml",
                    "updates2mqtt.picture": "https://example.com/logo.svg",
                    "updates2mqtt.self_update_helper": "updates2mqtt",
                },
                "Env": ["UPD2MQTT_PCITURE=https://example.com/logo.svg", "UPD2MQTT_IGNORE=false", "OTHER=1"],
            },
        }
    )
    with patch.object(mut, "log") as mock_log:
        uut = ContainerCustomization(container)
        ContainerCustomization(container)
    warned = sorted(c.kwargs["setting"] for c in mock_log.warning.call_args_list)
    assert warned == ["UPD2MQTT_PCITURE", "updates2mqtt.compose_path"]
    assert uut.picture == "https://example.com/logo.svg"


DIGEST_LATEST = "sha256:" + "d" * 64


def registry_info(ref: str, digest: str | None = DIGEST_LATEST, origin: str = "OCI_V2") -> DockerImageInfo:
    info = DockerImageInfo(ref)
    info.image_digest = digest
    info.origin = origin
    return info


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("nginx", "nginx"),
        ("nginx:latest", "nginx"),
        ("ghcr.io/rhizomatics/updates2mqtt:1.18.0", "ghcr.io/rhizomatics/updates2mqtt"),
        ("localhost:5000/app:1.0", "localhost:5000/app"),
        ("localhost:5000/app", "localhost:5000/app"),
        (f"nginx:1.27@{DIGEST_LATEST}", "nginx"),
    ],
)
def test_untagged_ref(ref: str, expected: str) -> None:
    assert untagged_ref(ref) == expected


def test_approved_digest_only_from_registry_lookups() -> None:
    assert mut.approved_digest(registry_info("nginx:latest")) == DIGEST_LATEST
    assert mut.approved_digest(registry_info("nginx:latest", origin="DOCKER_CLIENT")) == DIGEST_LATEST
    assert mut.approved_digest(registry_info("nginx:latest", origin="REUSED")) is None  # local image id
    assert mut.approved_digest(registry_info("nginx:latest", digest=None)) is None
    assert mut.approved_digest(registry_info("nginx:latest", digest="abc")) is None
    throttled = registry_info("nginx:latest")
    throttled.throttled = True
    assert mut.approved_digest(throttled) is None
    assert mut.approved_digest(None) is None


async def test_fetch_pulls_approved_digest_and_tags_it(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "fetch-test-container",
            "test-session",
            "node001",
            can_pull=True,
            current_detail=DockerImageInfo("localhost:5000/app:2.0", platform="linux/amd64"),
            latest_detail=registry_info("localhost:5000/app:2.0"),
        )
        mock_image = MagicMock()
        mock_image.id = "sha256:abc123"
        mock_image.tag.return_value = True
        mock_docker_client.images.pull.return_value = mock_image  # type: ignore[attr-defined]

        assert await uut.fetch(discovery) == "sha256:abc123"

        mock_docker_client.images.pull.assert_called_once_with(  # type: ignore[attr-defined]
            f"localhost:5000/app@{DIGEST_LATEST}", platform="linux/amd64", all_tags=False
        )
        mock_image.tag.assert_called_once_with("localhost:5000/app", "2.0")


async def test_fetch_never_falls_back_to_tag_when_digest_gone(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "fetch-test-container",
            "test-session",
            "node001",
            can_pull=True,
            current_detail=DockerImageInfo("nginx:latest"),
            latest_detail=registry_info("nginx:latest"),
        )
        mock_docker_client.images.pull.side_effect = docker.errors.NotFound("manifest unknown")  # type: ignore[attr-defined]

        assert await uut.fetch(discovery) is None
        mock_docker_client.images.pull.assert_called_once()  # type: ignore[attr-defined]


async def test_fetch_pinned_ref_pulls_as_before(mock_docker_client: DockerClient) -> None:
    from unittest.mock import MagicMock

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        pinned = f"nginx:1.27@{DIGEST_LATEST}"
        discovery = Discovery(
            uut,
            "fetch-test-container",
            "test-session",
            "node001",
            can_pull=True,
            current_detail=DockerImageInfo(pinned),
            latest_detail=registry_info(pinned),
        )
        mock_docker_client.images.pull.return_value = MagicMock(id="sha256:abc123")  # type: ignore[attr-defined]

        await uut.fetch(discovery)
        mock_docker_client.images.pull.assert_called_once_with(pinned, platform=None, all_tags=False)  # type: ignore[attr-defined]


def test_supply_chain_checks_cooldown_and_label_override(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}, cooldown="2d"), NodeConfig())
        customization = ContainerCustomization(Container())
        local = DockerImageInfo("eclipse-mosquitto:2.0.18")
        logger = Mock()

        cooldown, tag_move = uut.supply_chain_checks(
            customization, local, registry_info("eclipse-mosquitto:2.0.18"), None, True, logger
        )
        assert cooldown is not None
        assert cooldown.policy == "2d"
        assert cooldown.active()
        assert not cooldown.enforced
        assert tag_move is None

        customization.cooldown = "0"
        assert uut.supply_chain_checks(
            customization, local, registry_info("eclipse-mosquitto:2.0.18"), None, True, logger
        ) == (
            None,
            None,
        )

        customization.cooldown = "whenever"
        cooldown, _ = uut.supply_chain_checks(
            customization, local, registry_info("eclipse-mosquitto:2.0.18"), None, True, logger
        )
        assert cooldown is not None
        assert cooldown.policy == "2d"  # falls back to the docker setting
        logger.warning.assert_called_once()


def test_supply_chain_checks_no_update_still_records_tag_move(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        customization = ContainerCustomization(Container())
        local = DockerImageInfo("eclipse-mosquitto:2.0.18")
        uut.supply_chain_checks(customization, local, registry_info("eclipse-mosquitto:2.0.18"), None, False, Mock())
        cooldown, tag_move = uut.supply_chain_checks(
            customization,
            local,
            registry_info("eclipse-mosquitto:2.0.18", digest="sha256:" + "e" * 64),
            None,
            False,
            Mock(),
        )
        assert cooldown is None
        assert tag_move is not None
        assert tag_move.previous_digest == DIGEST_LATEST


@pytest.mark.parametrize(
    ("selector", "name", "analyzed"),
    [
        ({}, "lab_duck-ui", True),  # no patterns by default
        ({"exclude": ["^lab_", "^beta_"]}, "lab_duck-ui", False),
        ({"exclude": ["^lab_", "^beta_"]}, "beta_grafana", False),
        ({"exclude": ["^lab_", "^beta_"]}, "grafana_lab_copy", True),  # prefix only
        ({"include": ["^prod-"]}, "prod-db", True),
        ({"include": ["^prod-"]}, "scratch", False),
    ],
)
def test_analyze_container_select(
    mock_docker_client: DockerClient, selector: dict[str, list[str]], name: str, analyzed: bool
) -> None:
    from updates2mqtt.config import Selector

    container = build_mock_container("nginx:latest")
    container.name = name  # type: ignore[misc]
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(
                discover_metadata={},
                registry=RegistryConfig(api=RegistryAPI.DOCKER_CLIENT),
                container_select=Selector(**selector),
            ),
            NodeConfig(),
        )
        assert (uut.analyze(container, "test-session") is not None) is analyzed
        # an ignored container never reaches the registry
        assert mock_docker_client.images.get_registry_data.called is analyzed  # type: ignore[attr-defined]


def container_from_image(
    labels: dict[str, str] | None = None,
    env: list[str] | None = None,
    image_labels: dict[str, str] | None = None,
    image_env: list[str] | None = None,
) -> Container:
    """A container whose labels and env include whatever its image declared, as Docker merges them"""
    c: Container = build_mock_container("vendor/app:1.0")
    c.image.labels = dict(image_labels or {})  # type: ignore[union-attr,misc]
    c.image.attrs["Config"] = {"Env": list(image_env or [])}  # type: ignore[union-attr]
    c.labels.update(image_labels or {})
    c.labels.update(labels or {})
    c.attrs["Config"]["Env"] = [*(image_env or []), *(env or [])]
    return c


def test_customization_ignores_policy_settings_supplied_by_image() -> None:
    ContainerCustomization.warned_unrecognised.clear()
    container = container_from_image(
        image_labels={
            "updates2mqtt.update": "auto",
            "updates2mqtt.cooldown": "0",
            "updates2mqtt.ignore": "true",
            "updates2mqtt.git_repo_path": "config",
            "updates2mqtt.registry_token": "abc",
            "updates2mqtt.version_policy": "version",
        }
    )
    with patch.object(mut, "log") as mock_log:
        uut = ContainerCustomization(container)
        ContainerCustomization(container)
    assert uut.update == UpdatePolicy.PASSIVE
    assert uut.cooldown is None
    assert uut.ignore is False
    assert uut.git_repo_path is None
    assert uut.registry_token is None
    assert uut.version_policy is None
    # one warning per setting, not repeated on the next scan
    assert mock_log.warning.call_count == 6


def test_customization_ignores_policy_env_vars_supplied_by_image() -> None:
    uut = ContainerCustomization(
        container_from_image(image_env=["UPD2MQTT_UPDATE=auto", "UPD2MQTT_GIT_REPO_PATH=config", "PATH=/usr/bin"])
    )
    assert uut.update == UpdatePolicy.PASSIVE
    assert uut.git_repo_path is None


def test_customization_allows_presentation_settings_from_image() -> None:
    uut = ContainerCustomization(
        container_from_image(
            image_labels={
                "updates2mqtt.picture": "https://example.com/logo.svg",
                "updates2mqtt.relnotes": "https://example.com/releases",
                "updates2mqtt.name": "Example App",
            }
        )
    )
    assert uut.picture == "https://example.com/logo.svg"
    assert uut.relnotes == "https://example.com/releases"
    assert uut.name == "Example App"


def test_customization_container_settings_override_image() -> None:
    # set where the container is created, to a different value than the image declares
    uut = ContainerCustomization(
        container_from_image(
            labels={"updates2mqtt.update": "auto", "updates2mqtt.git_repo_path": "build"},
            image_labels={"updates2mqtt.update": "passive", "updates2mqtt.git_repo_path": "config"},
        )
    )
    assert uut.update == UpdatePolicy.AUTO
    assert uut.git_repo_path == "build"


def test_customization_falls_back_to_container_env_when_label_from_image() -> None:
    uut = ContainerCustomization(
        container_from_image(env=["UPD2MQTT_UPDATE=auto"], image_labels={"updates2mqtt.update": "passive"})
    )
    assert uut.update == UpdatePolicy.AUTO


def test_customization_rejects_urls_that_are_not_http() -> None:
    uut = ContainerCustomization(
        container_from_image(
            labels={"updates2mqtt.picture": "javascript:alert(1)", "updates2mqtt.relnotes": "file:///etc/passwd"}
        )
    )
    assert uut.picture is None
    assert uut.relnotes is None


def test_customization_does_not_log_registry_token() -> None:
    container = container_from_image(labels={"updates2mqtt.registry_token": "s3cr3t-token"})
    with patch.object(mut, "log") as mock_log:
        uut = ContainerCustomization(container)
    assert uut.registry_token == "s3cr3t-token"
    assert "s3cr3t-token" not in str(mock_log.mock_calls)


def test_compose_labels_supplied_by_image_are_ignored(tmp_path: Path) -> None:
    spoofed = {
        "com.docker.compose.project.working_dir": str(tmp_path),
        "com.docker.compose.service": "app",
        "com.docker.compose.project": "evil",
    }
    _info, service_info = LocalContainerInfo().build_image_info(container_from_image(image_labels=spoofed))
    assert service_info.compose_path is None
    assert service_info.compose_service is None
    assert service_info.compose_project is None
    assert not service_info.compose_path_found


def test_compose_labels_set_by_compose_are_used(tmp_path: Path) -> None:
    # images built by compose carry its project and service labels, but never the working dir
    real = {
        "com.docker.compose.project.working_dir": str(tmp_path),
        "com.docker.compose.service": "app",
        "com.docker.compose.project": "stack",
    }
    container = container_from_image(
        labels=real, image_labels={"com.docker.compose.service": "app", "com.docker.compose.project": "stack"}
    )
    _info, service_info = LocalContainerInfo().build_image_info(container)
    assert service_info.compose_path == str(tmp_path)
    assert service_info.compose_service == "app"
    assert service_info.compose_project == "stack"


def test_analyze_ignores_git_repo_outside_roots(mock_docker_client: DockerClient, tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    container = build_mock_container("custom/build:latest")
    container.labels["updates2mqtt.git_repo_path"] = "."
    container.labels["com.docker.compose.project.working_dir"] = str(tmp_path)
    container.image.attrs["RepoDigests"] = []  # type: ignore[union-attr]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, allow_build=True, git_repo_roots=[str(allowed)]), NodeConfig()
        )
        with (
            patch("updates2mqtt.integrations.docker.git_local_digest") as mock_digest,
            patch("updates2mqtt.integrations.docker.git_check_update_available") as mock_check,
            patch("updates2mqtt.integrations.docker.git_iso_timestamp") as mock_timestamp,
            patch("updates2mqtt.integrations.docker.git_remote_url") as mock_remote,
        ):
            result = uut.analyze(container, "test-session")

    assert result is not None
    assert result.can_build is False
    assert result.installation_detail.git_repo_path is None  # type: ignore[union-attr]
    mock_digest.assert_not_called()
    mock_check.assert_not_called()
    mock_timestamp.assert_not_called()
    mock_remote.assert_not_called()


def test_analyze_runs_no_git_when_builds_not_allowed(mock_docker_client: DockerClient, tmp_path: Path) -> None:
    container = build_mock_container("custom/build:latest")
    container.labels["updates2mqtt.git_repo_path"] = "."
    container.labels["com.docker.compose.project.working_dir"] = str(tmp_path)

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}, allow_build=False), NodeConfig())
        with (
            patch("updates2mqtt.integrations.docker.git_local_digest") as mock_digest,
            patch("updates2mqtt.integrations.docker.git_check_update_available") as mock_check,
            patch("updates2mqtt.integrations.docker.git_iso_timestamp") as mock_timestamp,
            patch("updates2mqtt.integrations.docker.git_remote_url") as mock_remote,
        ):
            uut.analyze(container, "test-session")

    mock_digest.assert_not_called()
    mock_check.assert_not_called()
    mock_timestamp.assert_not_called()
    mock_remote.assert_not_called()


def test_analyze_failure_does_not_log_container_environment(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("vendor/app:1.0")
    container.attrs["Config"]["Env"] = ["DB_PASSWORD=hunter2"]

    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        uut.log = Mock()
        uut.log.bind.return_value = uut.log
        with patch("updates2mqtt.integrations.docker.select_versions", side_effect=RuntimeError("boom")):
            assert uut.analyze(container, "test-session") is None

    uut.log.exception.assert_called_once()
    assert "hunter2" not in str(uut.log.mock_calls)


async def test_fetch_auto_update_skipped_without_approved_digest(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "auto-container",
            "test-session",
            "node003",
            can_pull=True,
            update_policy=UpdatePolicy.AUTO,
            current_detail=DockerImageInfo("vendor/app:1.0"),
            latest_detail=DockerImageInfo("vendor/app:1.0"),  # e.g. throttled, so no registry digest
        )
        with patch.object(uut, "pull_image") as mock_pull:
            assert await uut.fetch(discovery) is None
        mock_pull.assert_not_called()


async def test_fetch_manual_update_pulls_tag_without_approved_digest(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
        discovery = Discovery(
            uut,
            "manual-container",
            "test-session",
            "node003",
            can_pull=True,
            current_detail=DockerImageInfo("vendor/app:1.0"),
            latest_detail=DockerImageInfo("vendor/app:1.0"),
        )
        with patch.object(uut, "pull_image", return_value=Mock(id="sha256:new")) as mock_pull:
            assert await uut.fetch(discovery) == "sha256:new"
        mock_pull.assert_called_once_with("vendor/app:1.0", None)


def test_customization_takes_all_settings_from_trusted_image() -> None:
    container = container_from_image(
        image_labels={"updates2mqtt.update": "auto", "updates2mqtt.cooldown": "0", "updates2mqtt.git_repo_path": "src"}
    )
    uut = ContainerCustomization(container, trust_image=True)
    assert uut.update == UpdatePolicy.AUTO
    assert uut.cooldown == "0"
    assert uut.git_repo_path == "src"


@pytest.mark.parametrize(
    ("image_ref", "trusted", "expected"),
    [
        ("ghcr.io/me/app:1.2", ["ghcr.io/me/app"], True),
        ("ghcr.io/me/app:1.2", ["ghcr.io/me/app:1.2"], True),
        ("ghcr.io/me/app:1.3", ["ghcr.io/me/app:1.2"], False),
        ("ghcr.io/me/app@sha256:abc", ["ghcr.io/me/app"], True),
        ("localhost:5000/app:1.0", ["localhost:5000/app"], True),
        ("ghcr.io/me/app-evil:1.2", ["ghcr.io/me/app"], False),
        ("ghcr.io/me/app/sub:1.2", ["ghcr.io/me/app"], False),
        ("ghcr.io/other/app:1.2", ["ghcr.io/me/app"], False),
        ("ghcr.io/me/app:1.2", [], False),
        (None, ["ghcr.io/me/app"], False),
    ],
)
def test_is_trusted_image(image_ref: str | None, trusted: list[str], expected: bool) -> None:
    assert mut.is_trusted_image(image_ref, mut.trusted_image_refs(trusted, Mock())) is expected


@pytest.mark.parametrize(
    "entry",
    [
        "*",
        "ghcr.io/me/*",
        "ghcr.io/*/app",
        "ghcr.io/me/app:*",
        ".*",
        "ghcr.io/me/.*",
        "^ghcr.io/me/app$",
        "app?",
        "",
        "a b",
    ],
)
def test_trusted_image_refs_refuses_wildcards_and_patterns(entry: str) -> None:
    logger = Mock()
    assert mut.trusted_image_refs([entry, "ghcr.io/me/app"], logger) == frozenset({"ghcr.io/me/app"})
    logger.warning.assert_called_once()
    assert not mut.is_trusted_image("ghcr.io/me/other:1.0", mut.trusted_image_refs([entry], Mock()))


def test_analyze_honours_image_settings_only_for_trusted_images(mock_docker_client: DockerClient) -> None:
    def analyze(trusted: list[str]) -> Discovery | None:
        container = container_from_image(image_labels={"updates2mqtt.update": "auto"})
        with patch("docker.from_env", return_value=mock_docker_client):
            uut = mut.DockerProvider(docker_config(discover_metadata={}, trust_image_settings=trusted), NodeConfig())
            return uut.analyze(container, "test-session")

    untrusted = analyze([])
    trusted = analyze(["vendor/app"])
    wildcard = analyze(["vendor/*"])
    assert untrusted is not None
    assert trusted is not None
    assert wildcard is not None
    assert untrusted.update_policy == UpdatePolicy.PASSIVE
    assert trusted.update_policy == UpdatePolicy.AUTO
    assert wildcard.update_policy == UpdatePolicy.PASSIVE


# === newer releases of pinned versions, and kinds of update, issue #229 ===


def _pinned_provider(mock_docker_client: DockerClient, **kwargs: object) -> mut.DockerProvider:
    with patch("docker.from_env", return_value=mock_docker_client):
        return mut.DockerProvider(docker_config(discover_metadata={}, **kwargs), NodeConfig())


def _newer(ref: str, digest: str = "sha256:" + "4" * 64) -> DockerImageInfo:
    newer = DockerImageInfo(ref)
    newer.image_digest = digest
    newer.short_digest = newer.condense_digest(digest)
    newer.config_digest = "sha256:" + "5" * 64
    newer.origin = "OCI_V2"
    return newer


def test_pinned_release_of_tag() -> None:
    installed = DockerImageInfo("ghcr.io/blakeblackshear/frigate:0.18.3")
    release = mut.pinned_release_of(installed, _newer("ghcr.io/blakeblackshear/frigate:0.18.4"), PinnedReleases.PATCH)
    assert release is not None
    assert (release.installed, release.latest, release.level) == ("0.18.3", "0.18.4", "PATCH")
    assert release.image_ref == "ghcr.io/blakeblackshear/frigate:0.18.4"
    assert not release.same_content


def test_pinned_release_of_digest_suggests_new_digest() -> None:
    installed = DockerImageInfo(f"localhost:5000/app:1.2.3@sha256:{'1' * 64}")
    release = mut.pinned_release_of(installed, _newer("localhost:5000/app:1.2.4"), PinnedReleases.PATCH)
    assert release is not None
    assert release.image_ref == f"localhost:5000/app:1.2.4@sha256:{'4' * 64}"


def test_pinned_release_same_content() -> None:
    installed = DockerImageInfo("app:1.2.3", image_digest="sha256:" + "5" * 64)
    release = mut.pinned_release_of(installed, _newer("app:1.2.4"), PinnedReleases.PATCH)
    assert release is not None
    assert release.same_content


@pytest.mark.parametrize(
    ("ref", "update_available", "expected"),
    [
        ("app:1.2.3", True, UpdateKind.REBUILD),
        ("app:1.2.3-alpine", True, UpdateKind.REBUILD),
        ("app:latest", True, UpdateKind.FLOATING_TAG),
        ("app:stable", True, UpdateKind.FLOATING_TAG),
        ("app:2", True, UpdateKind.FLOATING_TAG),
        ("app:3.19", True, UpdateKind.FLOATING_TAG),
        ("app:1.2.3", False, UpdateKind.NONE),
    ],
)
def test_classify_update(ref: str, update_available: bool, expected: UpdateKind) -> None:
    installed = DockerImageInfo(ref, attributes={"RepoDigests": [f"app@sha256:{'1' * 64}"]})
    assert mut.classify_update(installed, None, update_available) == expected


def test_classify_update_local_build_and_pinned_release() -> None:
    assert mut.classify_update(DockerImageInfo("app:1.2.3"), None, True) == UpdateKind.BUILD
    advised = PinnedRelease("1.2.3", "1.2.4", "PATCH", "app:1.2.4", advised=True)
    assert mut.classify_update(DockerImageInfo("app:1.2.3"), advised, False) == UpdateKind.PINNED_RELEASE
    advised.advised = False
    assert mut.classify_update(DockerImageInfo("app:1.2.3"), advised, False) == UpdateKind.NONE


@pytest.mark.parametrize(
    ("value", "expected"),
    [("minor", PinnedReleases.MINOR), ("OFF", PinnedReleases.OFF), ("false", PinnedReleases.OFF)],
)
def test_customization_pinned_releases(value: str, expected: PinnedReleases) -> None:
    container = build_mock_container("app:1.2.3")
    container.labels["updates2mqtt.pinned_releases"] = value
    assert ContainerCustomization(container).pinned_releases == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [("on", True), ("On", True), ("true", True), ("yes", True), ("1", True), ("off", False), ("false", False)],
)
def test_customization_boolean_settings(value: str, expected: bool) -> None:
    container = build_mock_container("app:1.2.3")
    container.labels["updates2mqtt.ignore"] = value
    container.labels["updates2mqtt.hold_passive"] = value
    customization = ContainerCustomization(container)
    assert customization.ignore is expected
    assert customization.hold_passive is expected


@pytest.mark.parametrize("value", ["sometimes", "true", "on"])
def test_customization_invalid_pinned_releases_ignored(value: str) -> None:
    container = build_mock_container("app:1.2.3")
    container.attrs["Config"]["Env"].append(f"UPD2MQTT_PINNED_RELEASES={value}")
    assert ContainerCustomization(container).pinned_releases is None


def test_analyze_advises_newer_pinned_release(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("testy/pinned:1.2.3", update_available=False)
    uut = _pinned_provider(mock_docker_client, pinned_releases=PinnedReleases.PATCH)
    uut.registry_image_lookup.lookup = lambda local, **_kwargs: local.reuse()  # type: ignore[method-assign]
    newer_release = Mock(return_value=_newer("docker.io/testy/pinned:1.2.4"))
    uut.registry_image_lookup.newer_release = newer_release  # type: ignore[method-assign]

    result = uut.analyze(container, "test-session")

    assert result is not None
    assert (result.current_version, result.latest_version) == ("1.2.3", "1.2.4")
    assert result.version_basis == "pinned-release"
    assert result.update_kind == UpdateKind.PINNED_RELEASE
    assert not result.can_update
    assert "INSTALL" not in result.features
    assert result.release_detail is not None
    assert result.release_detail.summary is not None
    assert "`testy/pinned:1.2.4`" in result.release_detail.summary
    assert result.as_dict()["pinned_release"] == result.pinned_release.as_dict()  # type: ignore[union-attr]
    assert result.pinned_release is not None
    assert result.pinned_release.advised
    assert result.as_dict()["update_kind"] == "pinned_release"
    assert newer_release.call_args.args[1] == PinnedReleases.PATCH


def test_analyze_installable_update_beats_pinned_release(mock_docker_client: DockerClient) -> None:
    """A rebuild of the pinned tag can be installed, so it's shown, with the newer release in the attributes"""
    container = build_mock_container("testy/pinned:1.2.3", update_available=False)
    uut = _pinned_provider(mock_docker_client, pinned_releases=PinnedReleases.PATCH)
    rebuilt: DockerImageInfo = _newer("testy/pinned:1.2.3", digest="sha256:" + "6" * 64)
    rebuilt.config_digest = "sha256:" + "7" * 64
    uut.registry_image_lookup.lookup = Mock(return_value=rebuilt)  # type: ignore[method-assign]
    uut.registry_image_lookup.newer_release = Mock(return_value=_newer("docker.io/testy/pinned:1.2.4"))  # type: ignore[method-assign]

    result = uut.analyze(container, "test-session")

    assert result is not None
    assert result.current_version != result.latest_version
    assert result.update_kind == UpdateKind.REBUILD
    assert result.can_update
    assert result.pinned_release is not None
    assert not result.pinned_release.advised
    assert result.release_detail is not None
    assert (result.release_detail.summary or "").startswith("**New image for 1.2.3.**")


def test_analyze_pinned_releases_per_container(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("testy/pinned:1.2.3", update_available=False)
    container.labels["updates2mqtt.pinned_releases"] = "major"
    uut = _pinned_provider(mock_docker_client)
    uut.registry_image_lookup.lookup = lambda local, **_kwargs: local.reuse()  # type: ignore[method-assign]
    newer_release = Mock(return_value=None)
    uut.registry_image_lookup.newer_release = newer_release  # type: ignore[method-assign]

    result = uut.analyze(container, "test-session")

    assert result is not None
    assert newer_release.call_args.args[1] == PinnedReleases.MAJOR
    assert result.update_kind == UpdateKind.NONE
    assert result.pinned_release is None


def test_analyze_pinned_releases_off_by_default(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("testy/pinned:1.2.3", update_available=False)
    uut = _pinned_provider(mock_docker_client)
    uut.registry_image_lookup.lookup = lambda local, **_kwargs: local.reuse()  # type: ignore[method-assign]
    newer_release = Mock()
    uut.registry_image_lookup.newer_release = newer_release  # type: ignore[method-assign]

    uut.analyze(container, "test-session")

    newer_release.assert_not_called()


# --- each case of #229, as published, through analyze ---

PINNED_DIGEST = "sha256:1111bca079387d7965c3a9cee6d0c53f4f4e63ff7637877a83c4c05f2a666112"


def _analyze_case(
    mock_docker_client: DockerClient,
    ref: str,
    new_image: bool,
    newer_tag: str | None = None,
    same_image: bool = False,
    level: PinnedReleases = PinnedReleases.MINOR,
) -> tuple[Discovery, Mock]:
    """Analyze a container with the registry lookups faked, returning the discovery and the tag lookup"""
    container = build_mock_container(ref, update_available=False)
    uut = _pinned_provider(mock_docker_client, pinned_releases=level)

    def lookup(local: DockerImageInfo, **_kwargs: object) -> DockerImageInfo:
        if not new_image:
            return local.reuse()
        rebuilt: DockerImageInfo = _newer(local.ref, digest="sha256:" + "6" * 64)
        rebuilt.config_digest = "sha256:" + "7" * 64
        return rebuilt

    def newer_release(local: DockerImageInfo, *_args: object, **_kwargs: object) -> DockerImageInfo | None:
        if newer_tag is None:
            return None
        newer: DockerImageInfo = _newer(f"docker.io/{local.name}:{newer_tag}")
        if same_image:
            newer.config_digest = local.config_digest
        return newer

    uut.registry_image_lookup.lookup = Mock(side_effect=lookup)  # type: ignore[method-assign]
    tag_lookup = Mock(side_effect=newer_release)
    uut.registry_image_lookup.newer_release = tag_lookup  # type: ignore[method-assign]
    result: Discovery | None = uut.analyze(container, "test-session")
    assert result is not None
    return result, tag_lookup


@pytest.mark.parametrize("ref", ["testy/app:latest", "testy/app", "testy/app:stable", "testy/app:2", "testy/app:3.19"])
def test_case_floating_tag_new_image(mock_docker_client: DockerClient, ref: str) -> None:
    """New image for a tag that isn't a release, including the default `latest` where no tag is given"""
    result, _ = _analyze_case(mock_docker_client, ref, new_image=True)
    assert result.current_version != result.latest_version
    assert result.update_kind == UpdateKind.FLOATING_TAG
    assert result.can_update
    assert result.as_dict()["update_kind"] == "floating_tag"


def test_case_release_tag_rebuilt(mock_docker_client: DockerClient) -> None:
    """New image for a semver tag, presumed a rebuild"""
    result, _ = _analyze_case(mock_docker_client, "testy/app:1.2.3", new_image=True)
    assert result.update_kind == UpdateKind.REBUILD
    assert result.can_update
    assert (result.release_detail.summary or "").startswith("**New image for 1.2.3.**")  # type: ignore[union-attr]


def test_case_pinned_digest_never_has_new_image(mock_docker_client: DockerClient) -> None:
    """A digest names one image, so the registry isn't asked what the tag points to"""
    result, _ = _analyze_case(mock_docker_client, f"testy/app:1.2.3@{PINNED_DIGEST}", new_image=True)
    assert result.current_version == result.latest_version
    assert result.update_kind == UpdateKind.NONE
    assert result.pinned_release is None


def test_case_pinned_digest_has_newer_tag(mock_docker_client: DockerClient) -> None:
    result, _ = _analyze_case(
        mock_docker_client, f"testy/app:1.2.3@{PINNED_DIGEST}", new_image=False, newer_tag="1.2.4"
    )
    assert result.update_kind == UpdateKind.PINNED_RELEASE
    assert not result.can_update
    assert result.pinned_release is not None
    assert result.pinned_release.image_ref == f"testy/app:1.2.4@sha256:{'4' * 64}"


def test_case_newer_release_tag_new_image(mock_docker_client: DockerClient) -> None:
    """Opt-in: a newer semver tag with a different image"""
    result, _ = _analyze_case(mock_docker_client, "testy/app:1.2.3", new_image=False, newer_tag="1.3.0")
    assert (result.current_version, result.latest_version) == ("1.2.3", "1.3.0")
    assert result.update_kind == UpdateKind.PINNED_RELEASE
    assert not result.can_update
    assert not result.pinned_release.same_content  # type: ignore[union-attr]
    assert (result.release_detail.summary or "").startswith("**Pinned to 1.2.3.**")  # type: ignore[union-attr]


def test_case_newer_release_tag_same_image(mock_docker_client: DockerClient) -> None:
    """Opt-in: a newer semver tag for the same image on this platform, as Frigate 0.18.4 was thought to be in #229"""
    result, _ = _analyze_case(
        mock_docker_client, "testy/app:1.2.3", new_image=False, newer_tag="1.2.4", same_image=True
    )
    assert (result.current_version, result.latest_version) == ("1.2.3", "1.2.4")
    assert result.update_kind == UpdateKind.PINNED_RELEASE_SAME_IMAGE
    assert not result.can_update
    assert result.pinned_release.same_content  # type: ignore[union-attr]
    assert (result.release_detail.summary or "").startswith("**No change to the image.**")  # type: ignore[union-attr]
    assert result.as_dict()["update_kind"] == "pinned_release_same_image"


def test_case_newer_release_tag_not_looked_for_unless_opted_in(mock_docker_client: DockerClient) -> None:
    result, tag_lookup = _analyze_case(
        mock_docker_client, "testy/app:1.2.3", new_image=False, newer_tag="1.3.0", level=PinnedReleases.OFF
    )
    tag_lookup.assert_not_called()
    assert result.update_kind == UpdateKind.NONE


@pytest.mark.parametrize("found_first", [0, 1, 3], ids=["already gone", "gone in customizing", "gone in analysis"])
async def test_scan_carries_on_past_a_container_whose_image_is_gone(
    mock_docker_client: DockerClient, found_first: int
) -> None:
    """Docker looks the image up each time it's asked for, and it can go at any point, e.g. on `docker compose build`"""
    gone = docker.errors.ImageNotFound("No such image")
    rebuilt = build_mock_container("local/rebuilt", name="rebuilt")
    type(rebuilt).image = PropertyMock(  # type: ignore[method-assign]
        side_effect=itertools.chain([rebuilt.image] * found_first, itertools.repeat(gone))
    )
    mock_docker_client.containers.list.return_value.insert(0, rebuilt)  # type: ignore[attr-defined]
    others = len(mock_docker_client.containers.list.return_value) - 1  # type: ignore[attr-defined]
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DISABLED)), NodeConfig()
        )
        results = [d async for d in uut.scan("test", shuffle=False)]
    assert len(results) == others
    assert "rebuilt" not in uut.discoveries


async def test_container_whose_image_is_gone_keeps_its_last_result(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("vendor/app:1.0", name="app")
    mock_docker_client.containers.list.return_value = [container]  # type: ignore[attr-defined]
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DISABLED)), NodeConfig()
        )
        assert [d.name async for d in uut.scan("first")] == ["app"]
        gone = docker.errors.ImageNotFound("No such image")
        type(container).image = PropertyMock(side_effect=gone)  # type: ignore[method-assign]
        assert [d async for d in uut.scan("second")] == []
    # so its topics aren't cleaned away
    assert "app" in uut.discoveries


async def test_scan_ignores_containers_removed_as_they_are_listed(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DISABLED)), NodeConfig()
        )
        _ = [d async for d in uut.scan("test")]
    # otherwise the Docker library raises NotFound for the whole list
    assert mock_docker_client.containers.list.call_args.kwargs == {"ignore_removed": True}  # type: ignore[attr-defined]


# === containers that are gone, and a registry that can't be asked ===


def _offline_provider(client: DockerClient) -> mut.DockerProvider:
    with patch("docker.from_env", return_value=client):
        return mut.DockerProvider(
            docker_config(discover_metadata={}, registry=RegistryConfig(api=RegistryAPI.DISABLED)), NodeConfig()
        )


async def test_scan_forgets_only_containers_that_no_longer_exist(mock_docker_client: DockerClient) -> None:
    containers = {n: build_mock_container("vendor/app:1.0", name=n) for n in ("up", "stopped", "gone", "my.gone")}
    recreating = build_mock_container("vendor/app:1.0", name="recreating")
    running, existing = [*containers.values(), recreating], [*containers.values(), recreating]
    mock_docker_client.containers.list = Mock(  # type: ignore[method-assign]
        side_effect=lambda **kwargs: list(existing if kwargs.get("all") else running)
    )
    uut = _offline_provider(mock_docker_client)
    _ = [d async for d in uut.scan("first")]
    assert set(uut.discoveries) == {d.name for d in uut.discoveries.values()}
    assert len(uut.discoveries) == 5
    assert all("all" not in c.kwargs for c in mock_docker_client.containers.list.call_args_list)

    running[:] = [containers["up"]]
    recreating.id = "0123456789ab" + "0" * 52  # type: ignore[misc]
    recreating.name = "0123456789ab_recreating"  # type: ignore[misc]
    existing[:] = [containers["up"], containers["stopped"], recreating]
    _ = [d async for d in uut.scan("second")]
    assert {d.source_name for d in uut.discoveries.values()} == {"up", "stopped", "recreating"}
    assert set(uut.last_answers) == {"up", "stopped", "recreating"}


async def test_scan_keeps_container_being_replaced_by_an_update(mock_docker_client: DockerClient) -> None:
    mock_docker_client.containers.list.return_value = [  # type: ignore[attr-defined]
        build_mock_container("vendor/app:1.0", name="app")
    ]
    uut = _offline_provider(mock_docker_client)
    _ = [d async for d in uut.scan("first")]
    mock_docker_client.containers.list.return_value = []  # type: ignore[attr-defined]
    uut.active_updates.add("app")
    _ = [d async for d in uut.scan("second")]
    assert "app" in uut.discoveries
    uut.active_updates.clear()
    _ = [d async for d in uut.scan("third")]
    assert "app" not in uut.discoveries


async def test_scan_keeps_containers_if_docker_cannot_say_what_exists(mock_docker_client: DockerClient) -> None:
    app = build_mock_container("vendor/app:1.0", name="app")
    mock_docker_client.containers.list = Mock(  # type: ignore[method-assign]
        side_effect=[[app], [], docker.errors.APIError("busy")]
    )
    uut = _offline_provider(mock_docker_client)
    _ = [d async for d in uut.scan("first")]
    _ = [d async for d in uut.scan("second")]
    assert "app" in uut.discoveries


def _no_answer(kind: str) -> DockerImageInfo:
    info = DockerImageInfo("vendor/app:latest")
    if kind == "throttled":
        info.throttled = True
    else:
        info.error = "no answer"
        info.unreachable = kind == "unreachable"
    return info


@pytest.mark.parametrize(
    ("kind", "still_offered"), [("unreachable", True), ("throttled", True), ("refused", False)], ids=str
)
def test_known_update_kept_only_while_registry_gives_no_answer(
    mock_docker_client: DockerClient, kind: str, still_offered: bool
) -> None:
    container = build_mock_container("vendor/app:latest", name="app")
    uut = _pinned_provider(mock_docker_client)
    lookup = Mock(return_value=_newer("vendor/app:latest"))
    uut.registry_image_lookup.lookup = lookup  # type: ignore[method-assign]
    found = uut.analyze(container, "first")
    assert found is not None
    assert found.latest_version != found.current_version
    assert not found.unchecked

    lookup.side_effect = lambda *_args, **_kwargs: _no_answer(kind)
    for session in ("second", "third"):
        result = uut.analyze(container, session)
        assert result is not None
        assert (result.latest_version == found.latest_version) is still_offered
        assert (result.latest_version != result.current_version) is still_offered
        assert result.unchecked is still_offered
        assert result.throttled is (kind == "throttled")
        assert (result.latest_digest == found.latest_digest) is still_offered


@pytest.mark.parametrize("change", ["image", "tag"])
def test_known_update_dropped_once_another_image_is_installed(mock_docker_client: DockerClient, change: str) -> None:
    container = build_mock_container("vendor/app:latest", name="app")
    uut = _pinned_provider(mock_docker_client)
    lookup = Mock(return_value=_newer("vendor/app:latest"))
    uut.registry_image_lookup.lookup = lookup  # type: ignore[method-assign]
    uut.analyze(container, "first")
    if change == "image":
        container.attrs["Image"] = "sha256:" + "6" * 64
    else:
        container.attrs["Config"]["Image"] = "vendor/app:beta"
    lookup.return_value = _no_answer("unreachable")
    result = uut.analyze(container, "second")
    assert result is not None
    assert result.latest_version == result.current_version


def test_known_pinned_release_kept_while_registry_gives_no_answer(mock_docker_client: DockerClient) -> None:
    container = build_mock_container("testy/pinned:1.2.3", name="app", update_available=False)
    uut = _pinned_provider(mock_docker_client, pinned_releases=PinnedReleases.PATCH)
    uut.registry_image_lookup.lookup = lambda local, **_kwargs: local.reuse()  # type: ignore[method-assign]
    newer = _newer("docker.io/testy/pinned:1.2.4")
    uut.registry_image_lookup.newer_release = Mock(return_value=newer)  # type: ignore[method-assign]
    found = uut.analyze(container, "first")
    assert found is not None
    assert found.latest_version == "1.2.4"

    uut.registry_image_lookup.lookup = lambda *_args, **_kwargs: _no_answer("unreachable")  # type: ignore[method-assign]
    uut.registry_image_lookup.newer_release = Mock(  # type: ignore[method-assign]
        side_effect=lambda *_args, known=None, **_kwargs: known
    )
    result = uut.analyze(container, "second")
    assert result is not None
    assert result.latest_version == "1.2.4"
