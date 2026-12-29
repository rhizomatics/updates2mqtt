"""Property tests, of what the docs and outside specifications promise for any input

Each `@example` is one that used to fail. Runs are repeatable, so a failure in CI can be reproduced.
"""

import base64
import re
from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from unittest.mock import Mock

import pytest
from docker.models.containers import Container
from hypothesis import assume, example, given, settings
from hypothesis import strategies as st
from omegaconf import OmegaConf

from updates2mqtt.config import (
    DockerPackageUpdateInfo,
    HomeAssistantConfig,
    MqttConfig,
    NodeConfig,
    PackageUpdateInfo,
    VersionPolicy,
)
from updates2mqtt.integrations.docker import ContainerCustomization, select_versions
from updates2mqtt.integrations.docker_enrich import DockerImageInfo, PackageEnricher
from updates2mqtt.model import Discovery
from updates2mqtt.mqtt import MqttPublisher
from updates2mqtt.oci import Reference
from updates2mqtt.oci.auth import Challenge, parse_go_duration, parse_www_authenticate

settings.register_profile("repeatable", derandomize=True, database=None, max_examples=100, deadline=None)
settings.load_profile("repeatable")

digests = st.text("0123456789abcdef", min_size=64, max_size=64).map(lambda h: f"sha256:{h}")


# === MQTT topics ===

# Docker's own rule for container names
container_names = st.from_regex(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,80}", fullmatch=True)
# free text, from config or NODE_NAME, less the wildcards MQTT doesn't allow in a topic
node_names = st.text("abcXYZ019 -_.()[]|&'ü", min_size=1, max_size=20)


def published(node: str, *names: str) -> tuple[MqttPublisher, list[Discovery]]:
    node_cfg = OmegaConf.structured(NodeConfig)
    node_cfg.name = node
    publisher = MqttPublisher(OmegaConf.structured(MqttConfig), node_cfg, OmegaConf.structured(HomeAssistantConfig))
    provider = Mock(source_type="docker", discoveries={})
    publisher.providers_by_type["docker"] = provider
    discoveries = [Discovery(provider, name, session="s", node=node) for name in names]
    provider.discoveries.update({d.name: d for d in discoveries})
    return publisher, discoveries


@given(node_names, container_names)
@example("nuc", "my.app")
@example("nas.lan", "web")
def test_config_topic_accepted_by_home_assistant(node: str, name: str) -> None:
    """https://www.home-assistant.io/integrations/mqtt/#discovery-topic"""
    publisher, (discovery,) = published(node, name)
    topic = publisher.config_topic(discovery)
    assert re.fullmatch(r"homeassistant/update/([a-zA-Z0-9_-]+/)?[a-zA-Z0-9_-]+/config", topic)
    if re.fullmatch(r"[a-zA-Z0-9_-]+", node + discovery.name):
        # an entity that already worked stays where it was
        assert topic == f"homeassistant/update/{node}_docker_{discovery.name}/update/config"


@given(node_names, container_names, container_names)
@example("nas (1)", "web", "db")
@example("nuc", "my.app", "my_app")
def test_topics_lead_back_to_their_own_container(node: str, first: str, second: str) -> None:
    """Topics that don't are deleted from the broker after each scan"""
    publisher, discoveries = published(node, first, second)
    assume(discoveries[0].name != discoveries[1].name)
    for d in discoveries:
        assert publisher.reverse_config_topic(publisher.config_topic(d), "docker") is d
        assert publisher.reverse_state_topic(publisher.state_topic(d), "docker") is d
        assert publisher.reverse_general_topic(publisher.general_topic(d), "docker") is d


# === image references: https://github.com/distribution/reference/blob/main/reference.go ===

components = st.from_regex(r"[a-z0-9]{1,8}((\.|_|__|-{1,2})[a-z0-9]{1,6}){0,2}", fullmatch=True)
tags = st.from_regex(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,20}", fullmatch=True)
registries = st.sampled_from(["docker.io", "ghcr.io", "localhost:1", "nas:5000", "192.168.1.10:443"])


@given(registries, st.lists(components, min_size=1, max_size=3), st.none() | tags, st.none() | digests)
@example("localhost:1", ["0"], "0", None)
def test_image_reference_split_the_same_everywhere(
    registry: str, path: list[str], tag: str | None, digest: str | None
) -> None:
    untagged = "/".join([registry, *path])
    ref = untagged + (f":{tag}" if tag else "") + (f"@{digest}" if digest else "")
    parsed, info = Reference.parse(ref), DockerImageInfo(ref)
    assert (info.index_name, info.name) == (parsed.registry, parsed.repository)
    assert (parsed.tag, parsed.digest) == (tag, digest)
    # Docker's default tag applies only where there's neither tag nor digest
    assert (info.tag, info.pinned_digest) == (tag or (None if digest else "latest"), digest)
    pkg = PackageUpdateInfo(DockerPackageUpdateInfo(untagged), logo_url="https://example.com/logo.svg")
    assert PackageEnricher(Mock(), {"pkg": pkg}).enrich(info) is pkg


# === registry responses ===

printable = st.text(st.characters(min_codepoint=0x20, max_codepoint=0x7E), max_size=20)
challenges = st.one_of(
    st.builds(
        Challenge,
        st.sampled_from(["bearer", "basic"]),
        st.dictionaries(st.sampled_from(["realm", "service", "scope"]), printable, min_size=1),
    ),
    st.builds(Challenge, st.sampled_from(["negotiate", "ntlm"])),
)


def challenge_header(challenge: Challenge, comma: str) -> str:
    params = [f'{k}="{re.sub(r"([\\\"])", r"\\\1", v)}"' for k, v in challenge.params.items()]
    return f"{challenge.scheme.title()} {comma.join(params)}".strip()


@given(st.lists(challenges, min_size=1, max_size=3), st.sampled_from([",", ", ", " , "]))
@example([Challenge("negotiate"), Challenge("basic", {"realm": "registry"})], ", ")
def test_challenges_parsed_from_one_header_or_several(expected: list[Challenge], comma: str) -> None:
    """RFC 9110 11.6.1"""
    headers = [challenge_header(c, comma) for c in expected]
    assert parse_www_authenticate(*headers) == expected
    assert parse_www_authenticate(comma.join(headers)) == expected


def go_duration(nanos: int) -> str:
    """As Go's `time.Duration.String()` has it, e.g. `1h0m1.5s` or `22.232µs`"""
    for unit, size in (("ns", 1), ("µs", 1_000), ("ms", 1_000_000)):
        if nanos < size * 1000:
            return f"{nanos // size}.{nanos % size:0{len(str(size)) - 1}d}".rstrip("0").rstrip(".") + unit
    minutes, rest = divmod(nanos, 60 * 10**9)
    secs = f"{rest // 10**9}.{rest % 10**9:09d}".rstrip("0").rstrip(".") + "s"
    hours, mins = divmod(minutes, 60)
    return (f"{hours}h" if hours else "") + (f"{mins}m" if minutes else "") + secs


@given(st.integers(0, 10**4) | st.integers(0, 10**14))
@example(22_232)
def test_go_durations_parsed(nanos: int) -> None:
    assert parse_go_duration(go_duration(nanos)) == pytest.approx(nanos / 10**9)


# === container settings ===

settings_values = st.fixed_dictionaries(
    {},
    optional={
        "update": st.sampled_from(["Passive", "Auto", "AUTO"]),
        "relnotes": st.sampled_from(["https://example.com/notes", "https://example.com/?q=a==&v=2"]),
        "ignore": st.sampled_from(["True", "true", "False", "0"]),
        "version_policy": st.sampled_from(["Auto", "Version_Digest", "Timestamp"]),
        "registry_token": st.binary(min_size=1, max_size=9).map(lambda b: base64.b64encode(b).decode()),
        "name": printable.filter(bool),
    },
)


def customize(env: dict[str, str], labels: dict[str, str]) -> dict[str, Any]:
    env_pairs = [f"UPD2MQTT_{k.upper()}={v}" for k, v in env.items()]
    label_values = {f"updates2mqtt.{k}": v for k, v in labels.items()}
    return vars(ContainerCustomization(Container(attrs={"Config": {"Env": env_pairs, "Labels": label_values}})))


@given(settings_values, settings_values)
@example({"registry_token": "c2VjcmV0MQ=="}, {})
def test_env_vars_same_as_labels_which_win(env: dict[str, str], labels: dict[str, str]) -> None:
    assert customize(env, labels) == customize({}, env | labels)


# === version choice ===


@st.composite
def created_times(draw: st.DrawFn) -> tuple[datetime, str]:
    """RFC 3339 as in image configs, with any UTC offset, and trailing zeros dropped by Go"""
    millis = draw(st.integers(0, 86_400_000))
    when = datetime(2024, 5, 1, tzinfo=UTC) + timedelta(milliseconds=millis)
    local = when.astimezone(timezone(timedelta(minutes=draw(st.sampled_from([0, 330, -480])))))
    fraction = f".{local.microsecond:06d}".rstrip("0").rstrip(".")
    offset = local.strftime("%:z").replace("+00:00", "Z")
    return when, f"{local:%Y-%m-%dT%H:%M:%S}{fraction}{offset}"


@given(created_times(), created_times(), digests, digests)
@example(
    (datetime(2024, 5, 1, tzinfo=UTC), "2024-05-01T00:00:00Z"),
    (datetime(2024, 5, 1, 0, 0, 0, 500_000, tzinfo=UTC), "2024-05-01T00:00:00.5Z"),
    "sha256:" + "a" * 64,
    "sha256:" + "b" * 64,
)
def test_timestamp_policy_shows_timestamps_of_a_newer_image(
    before: tuple[datetime, str], after: tuple[datetime, str], old: str, new: str
) -> None:
    assume(before[0] < after[0] and old[7:19] != new[7:19])
    installed = DockerImageInfo("ghcr.io/org/app", image_digest=old, created=before[1])
    latest = DockerImageInfo("ghcr.io/org/app", image_digest=new, created=after[1])
    assert select_versions(VersionPolicy.TIMESTAMP, installed, latest)[:2] == (before[1], after[1])
