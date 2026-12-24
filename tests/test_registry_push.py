"""When a registry says a tag was pushed, and its effect on cooldowns, see RFC 0002"""

import datetime as dt
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import pytest
from docker import DockerClient
from docker.models.containers import Container
from pytest_httpx import HTTPXMock

import updates2mqtt.integrations.docker as mut
from tests.lib_test import docker_config
from updates2mqtt.config import NodeConfig
from updates2mqtt.integrations.docker_enrich import DockerImageInfo
from updates2mqtt.integrations.registry_push import registry_push_time
from updates2mqtt.supply_chain import (
    RELEASE_TIME_FIRST_SEEN,
    RELEASE_TIME_PUBLISHED,
    RELEASE_TIME_PUSHED,
    CooldownStatus,
    ReleaseHistory,
    evaluate_cooldown,
    utcnow,
)

T0 = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC)
DAY = dt.timedelta(days=1)
DIGEST, OTHER = "sha256:" + "a" * 64, "sha256:" + "b" * 64
HUB_URL = "https://hub.docker.com/v2/repositories/library/nginx/tags/latest"
QUAY_URL = "https://quay.io/api/v1/repository/org/app/tag/?specificTag=latest&onlyActiveTags=true"


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ({"digest": DIGEST, "tag_last_pushed": "2026-12-01T12:00:00.000000Z"}, T0),
        ({"digest": OTHER, "tag_last_pushed": "2026-12-01T12:00:00.000000Z"}, None),
        ({"digest": DIGEST, "tag_last_pushed": None}, None),
        ({"digest": DIGEST, "tag_last_pushed": "yesterday"}, None),
        # single platform image, with no index
        ({"images": [{"digest": DIGEST}], "tag_last_pushed": "2026-12-01T12:00:00Z"}, T0),
        ({"images": [{"digest": DIGEST}, {"digest": OTHER}], "tag_last_pushed": "2026-12-01T12:00:00Z"}, None),
        ({}, None),
        ([], None),
    ],
)
def test_docker_hub(httpx_mock: HTTPXMock, content: Any, expected: dt.datetime | None) -> None:
    httpx_mock.add_response(url=HUB_URL, json=content)
    assert registry_push_time("docker.io", "library/nginx", "latest", DIGEST) == expected


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ({"tags": [{"manifest_digest": DIGEST, "start_ts": int(T0.timestamp())}]}, T0),
        ({"tags": [{"manifest_digest": OTHER, "start_ts": int(T0.timestamp())}]}, None),
        ({"tags": [{"manifest_digest": DIGEST, "start_ts": "soon"}]}, None),
        ({"tags": []}, None),
    ],
)
def test_quay(httpx_mock: HTTPXMock, content: Any, expected: dt.datetime | None) -> None:
    httpx_mock.add_response(url=QUAY_URL, json=content)
    assert registry_push_time("quay.io", "org/app", "latest", DIGEST) == expected


def test_registry_unavailable(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(url=HUB_URL, status_code=429)
    assert registry_push_time("docker.io", "library/nginx", "latest", DIGEST) is None


@pytest.mark.parametrize(
    ("index_name", "name", "tag"),
    [("ghcr.io", "org/app", "latest"), ("docker.io", None, "latest"), ("docker.io", "org/app", None), (None, "a", "b")],
)
def test_not_asked(httpx_mock: HTTPXMock, index_name: str | None, name: str | None, tag: str | None) -> None:
    assert registry_push_time(index_name, name, tag, DIGEST) is None
    assert not httpx_mock.get_requests()


@pytest.mark.parametrize(
    ("pushed", "published", "expected", "source"),
    [
        (T0 - 5 * DAY, None, T0 - 5 * DAY, RELEASE_TIME_PUSHED),
        # the same image pushed again
        (T0 + DAY, None, T0, RELEASE_TIME_FIRST_SEEN),
        # what the publisher says can only make it later
        (T0 - 5 * DAY, T0 - 9 * DAY, T0 - 5 * DAY, RELEASE_TIME_PUSHED),
        (T0 - 5 * DAY, T0 - 2 * DAY, T0 - 2 * DAY, RELEASE_TIME_PUBLISHED),
        (None, T0 - 9 * DAY, T0, RELEASE_TIME_FIRST_SEEN),
    ],
)
def test_cooldown_runs_from_push(
    pushed: dt.datetime | None, published: dt.datetime | None, expected: dt.datetime, source: str
) -> None:
    uut = evaluate_cooldown("3d", 3 * DAY, T0, published, pushed=pushed)
    assert uut.release_time == expected
    assert uut.release_time_source == source


def test_note_says_pushed() -> None:
    assert "only pushed to the registry on" in evaluate_cooldown("3d", 3 * DAY, T0, pushed=T0 - DAY).note()


def test_push_time_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    ReleaseHistory(path).record_push_time("docker.io/library/nginx", "latest", DIGEST, T0)
    uut = ReleaseHistory(path)
    assert uut.push_time("docker.io/library/nginx", "latest", DIGEST) == T0
    # a tag moved to an image that's been there for a while under another tag has a time of its own
    assert uut.push_time("docker.io/library/nginx", "stable", DIGEST) is None
    assert uut.push_time("docker.io/library/redis", "latest", DIGEST) is None


def test_asked_once_then_remembered(mock_docker_client: DockerClient) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
    local, latest = DockerImageInfo("nginx:latest"), DockerImageInfo("nginx:latest")
    latest.image_digest, latest.origin = DIGEST, "OCI_V2"

    def check() -> CooldownStatus:
        cooldown, _ = uut.supply_chain_checks(
            mut.ContainerCustomization(Container()), local, latest, None, True, Mock(), enforce=True
        )
        assert cooldown is not None
        return cooldown

    with patch.object(mut, "registry_push_time", return_value=None) as lookup:
        assert check().active()
        lookup.return_value = utcnow() - 4 * DAY
        assert not check().active()
        # so an update already offered isn't held again if the registry can't be reached
        lookup.return_value = None
        assert not check().active()
        assert lookup.call_count == 2
