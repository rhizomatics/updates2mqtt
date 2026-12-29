"""Docker enrichment edge paths: malformed digests and listings, unusable references, registry errors"""

from unittest.mock import Mock

import docker.errors
import pytest
import structlog
from pytest_httpx import HTTPXMock

from tests.lib_test import docker_config
from tests.oci.fake_registry import REGISTRY, FakeRegistry
from updates2mqtt.config import MetadataSourceConfig, PinnedReleases, RegistryConfig
from updates2mqtt.helpers import Throttler
from updates2mqtt.integrations.docker_enrich import (
    HOTIO_SITE_TREE_URL,
    ContainerDistributionAPIVersionLookup,
    DockerClientVersionLookup,
    DockerImageInfo,
    DockerServiceDetails,
    HotioPackageEnricher,
    cherrypick_annotations,
)
from updates2mqtt.oci import AuthenticationError, RateLimitedError, TransportError
from updates2mqtt.oci.errors import DigestMismatchError, NotFoundError, RegistryError


def test_condense_digest_tolerates_garbage() -> None:
    info = DockerImageInfo("nginx")
    assert info.condense_digest(12345) is None  # type: ignore[arg-type]


def test_service_details_include_git_fields() -> None:
    details = DockerServiceDetails(compose_path="/compose", git_repo_path="repo")
    details.git_local_timestamp = "2024-01-01T00:00:00"
    result = details.as_dict()
    assert result["git_repo_path"] == "repo"
    assert result["git_local_timestamp"] == "2024-01-01T00:00:00"


UBUNTU_BASE_ANNOTATIONS = {"org.opencontainers.image.ref.name": "ubuntu", "org.opencontainers.image.version": "24.04"}


def test_ubuntu_base_version_not_taken_as_image_version() -> None:
    # as seen with greptime/greptimedb, built on an ubuntu base image
    local = DockerImageInfo("greptime/greptimedb:latest", annotations=UBUNTU_BASE_ANNOTATIONS)
    assert "image_version" not in cherrypick_annotations(local, None)
    assert cherrypick_annotations(local, None)["ref_name"] == "ubuntu"


def test_ubuntu_own_version_kept() -> None:
    for ref in ("ubuntu:24.04", "docker.io/library/ubuntu:24.04"):
        local = DockerImageInfo(ref, annotations=UBUNTU_BASE_ANNOTATIONS)
        assert cherrypick_annotations(local, None)["image_version"] == "24.04"


def test_hotio_enricher_unparseable_listing(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=HOTIO_SITE_TREE_URL, content=b"not json", headers={"content-type": "application/json"})
    uut = HotioPackageEnricher(docker_config(discover_metadata={"hotio.dev": MetadataSourceConfig(cache_ttl=0)}))
    uut.initialize()
    assert uut.containers == set()


def test_registry_lookup_needs_name_and_index() -> None:
    uut = ContainerDistributionAPIVersionLookup(Throttler(), RegistryConfig(), transport=Mock())
    local = DockerImageInfo("nginx")
    local.index_name = None
    assert uut.lookup(local).short_digest is None


def test_registry_lookup_invalid_reference() -> None:
    uut = ContainerDistributionAPIVersionLookup(Throttler(), RegistryConfig(), transport=Mock())
    local = DockerImageInfo("nginx:latest")
    local.name = "UPPER/Case"
    result = uut.lookup(local)
    assert result.error is not None
    assert not result.throttled


@pytest.mark.parametrize(("strict", "warned"), [(False, True), (True, False)])
def test_registry_lookup_warns_when_not_strict(monkeypatch: pytest.MonkeyPatch, strict: bool, warned: bool) -> None:
    mock_log = Mock()
    monkeypatch.setattr(structlog, "get_logger", Mock(return_value=mock_log))
    ContainerDistributionAPIVersionLookup(Throttler(), RegistryConfig(strict=strict), transport=Mock())
    warnings = [str(c) for c in mock_log.bind.return_value.warning.mock_calls]
    assert any("strict mode is off" in w for w in warnings) is warned


def test_registry_lookup_verification_failure_reported() -> None:
    fake = FakeRegistry()
    fake.add_image("org/app", "latest")
    fake.digest_headers["org/app", "latest"] = "sha256:" + "f" * 64
    uut = ContainerDistributionAPIVersionLookup(Throttler(), RegistryConfig(strict=True), transport=fake.transport())
    local = DockerImageInfo(f"{REGISTRY}/org/app:latest")
    result = uut.lookup(local)
    assert result.error is not None
    assert "doesn't match" in result.error
    assert result.image_digest is None
    assert not result.throttled


def test_docker_client_lookup_retries_server_errors() -> None:
    client = Mock()
    error = docker.errors.APIError("boom", response=Mock(status_code=500))
    client.images.get_registry_data.side_effect = error
    uut = DockerClientVersionLookup(client, Throttler(), RegistryConfig())
    result = uut.lookup(DockerImageInfo("nginx:latest"), retries=2)
    assert client.images.get_registry_data.call_count == 2
    assert result.error is not None
    assert not result.throttled


def test_docker_client_lookup_gives_up_on_client_error() -> None:
    client = Mock()
    client.images.get_registry_data.side_effect = docker.errors.APIError("nope", response=Mock(status_code=404))
    uut = DockerClientVersionLookup(client, Throttler(), RegistryConfig())
    result = uut.lookup(DockerImageInfo("nginx:latest"), retries=3)
    assert result.error is not None


@pytest.mark.parametrize(
    ("error", "unreachable"),
    [
        (TransportError("connection refused"), True),
        (RegistryError("bad gateway", 502), True),
        (RegistryError("bad request", 400), False),
        (NotFoundError("no such tag", 404), False),
        (AuthenticationError("denied", 401), False),
        (DigestMismatchError("tampered"), False),
    ],
    ids=lambda v: type(v).__name__ if isinstance(v, Exception) else None,
)
def test_known_release_is_kept_only_if_registry_gives_no_answer(error: Exception, unreachable: bool) -> None:
    uut = ContainerDistributionAPIVersionLookup(Throttler(), RegistryConfig(), transport=Mock())
    uut.client = Mock()
    uut.client.resolve.side_effect = error
    uut.client.list_tags.side_effect = error
    local = DockerImageInfo("ghcr.io/vendor/app:1.2.3")
    known = DockerImageInfo("ghcr.io/vendor/app:1.2.4")

    result = uut.lookup(local)
    assert result.error == str(error)
    assert result.unchecked is unreachable
    assert uut.newer_release(local, PinnedReleases.PATCH, known=known) is (known if unreachable else None)

    # the tags may be answered from the cache, and then the release not found
    uut.client.list_tags.side_effect = None
    uut.client.list_tags.return_value = ["1.2.3", "1.2.4"]
    assert uut.newer_release(local, PinnedReleases.PATCH, known=known) is (known if unreachable else None)


def test_known_release_is_kept_while_rate_limited() -> None:
    uut = ContainerDistributionAPIVersionLookup(Throttler(), RegistryConfig(), transport=Mock())
    uut.client = Mock()
    uut.client.list_tags.side_effect = RateLimitedError("slow down", retry_after=60)
    known = DockerImageInfo("ghcr.io/vendor/app:1.2.4")
    for _ in ("limited", "still waiting"):
        assert (
            uut.newer_release(DockerImageInfo("ghcr.io/vendor/app:1.2.3"), PinnedReleases.PATCH, known=known) is known
        )
    uut.client.list_tags.assert_called_once()
