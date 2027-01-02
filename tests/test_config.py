import os
import re
import tempfile
import uuid
from collections import namedtuple
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from omegaconf import OmegaConf
from omegaconf.errors import ValidationError

from updates2mqtt.config import (
    Config,
    LogLevel,
    MqttConfig,
    PinnedReleases,
    RegistryAPI,
    RegistryConfig,
    TlsMode,
    VersionPolicy,
    load_app_config,
)

EXAMPLES_ROOT = "examples"
examples = [str(p.name) for p in Path(EXAMPLES_ROOT).iterdir() if p.name.startswith("config")]


def test_envvar_config(monkeypatch: pytest.MonkeyPatch) -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        monkeypatch.setenv("MQTT_HOST", "193.11.55.12")
        monkeypatch.setenv("MQTT_USER", "tester")
        monkeypatch.setenv("MQTT_PASS", uuid.uuid4().hex)
        monkeypatch.setenv("MQTT_PORT", "1824")
        conf_path: Path = Path(tmpdir) / "config-test-env.yaml"
        validated_config = load_app_config(conf_path, return_invalid=True)
        assert validated_config is not None
        assert validated_config.node.git_path == "/usr/bin/git"
        assert validated_config.mqtt.port == 1824
        assert validated_config.mqtt.host == "193.11.55.12"
        assert validated_config.mqtt.user == "tester"


@pytest.mark.parametrize("config_name", examples)
def test_config(config_name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MQTT_USER", "tester")
    monkeypatch.setenv("MQTT_PASS", uuid.uuid4().hex)
    config_path: Path = Path(EXAMPLES_ROOT) / config_name
    validated_config = load_app_config(config_path)
    assert validated_config is not None
    assert validated_config.node.git_path == "/usr/bin/git"
    assert isinstance(validated_config.docker.version_policy, VersionPolicy)
    for pkg in validated_config.packages.values():
        assert pkg.source_repo_url is None or not None
        if pkg.docker:
            assert isinstance(pkg.docker.version_policy, VersionPolicy)


def test_minimal_example_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MQTT_USER", "tester")
    monkeypatch.setenv("MQTT_PASS", uuid.uuid4().hex)
    config_path: Path = Path(EXAMPLES_ROOT) / "config.yaml.minimal"
    validated_config = load_app_config(config_path)
    assert validated_config is not None
    assert validated_config.mqtt.host == "127.0.0.1"
    assert validated_config.mqtt.port == 1883
    assert validated_config.mqtt.user == "tester"
    assert validated_config.mqtt.keepalive == 30
    assert validated_config.node.name == "dockernuc"
    assert validated_config.docker.enabled is True
    assert validated_config.homeassistant.discovery.enabled is True


def test_maximal_example_config() -> None:
    config_path: Path = Path(EXAMPLES_ROOT) / "config.yaml.maximal"
    validated_config = load_app_config(config_path)
    assert validated_config is not None
    assert validated_config.log.level == LogLevel.INFO
    assert validated_config.node.name == "mydockerpc"
    assert validated_config.node.healthcheck.interval == 300
    assert validated_config.mqtt.host == "localhost"
    assert validated_config.mqtt.user == "mymqttuser"
    assert validated_config.mqtt.password == "mysecret"
    assert validated_config.mqtt.protocol == "5"
    assert validated_config.mqtt.keepalive == 30
    assert validated_config.homeassistant.area == "Server Room"
    assert validated_config.docker.compose_version == "v2"
    assert validated_config.docker.version_policy == VersionPolicy.VERSION_DIGEST
    assert validated_config.docker.image_ref_select.exclude == [".*dev", ".*nightly"]
    assert validated_config.scan_interval == 10800
    assert validated_config.github.access_token is not None
    assert re.match(r"github_pat_\d{28}", validated_config.github.access_token)
    assert "my_custom_pkg" in validated_config.packages
    pkg = validated_config.packages["my_custom_pkg"]
    assert pkg.docker is not None
    assert pkg.docker.image_name == "ghcr.io/dummy/my_custom"
    assert pkg.docker.version_policy == VersionPolicy.DIGEST


def test_round_trip_config() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        conf_path: Path = Path(tmpdir) / "config-test.yaml"
        generated_config = load_app_config(conf_path, return_invalid=True)
        assert conf_path.exists()
        assert generated_config is not None
        # set mandatory values
        OmegaConf.set_readonly(generated_config, False)  # type: ignore[arg-type]
        generated_config.mqtt = MqttConfig(
            host=generated_config.mqtt.host,
            user="myuser",
            password=uuid.uuid4().hex,
            port=generated_config.mqtt.port,
            topic_root=generated_config.mqtt.topic_root,
        )
        conf_path.write_text(OmegaConf.to_yaml(generated_config))
        reloaded_config = load_app_config(conf_path)
        assert reloaded_config is not None
        assert reloaded_config.mqtt.user == "myuser"


uname = namedtuple("uname", ["nodename"])


@patch.dict(
    os.environ,
    {
        "MQTT_HOST": "192.168.3.4",
        "MQTT_PORT": "2883",
        "MQTT_USER": "u2macct",
        "MQTT_PASS": "toosecret123!",
        "U2M_LOG_LEVEL": "WARNING",
        "U2M_AUTOGEN_CONFIG": "0",
    },
    clear=True,
)
@patch("os.uname", Mock(return_value=uname("xunit003a.local")))
def test_env_only_config() -> None:
    generated_config = load_app_config(Path("no_such_dir/no_such_file.yaml"))
    assert generated_config is not None
    assert generated_config.mqtt.host == "192.168.3.4"
    assert generated_config.mqtt.port == 2883
    assert generated_config.mqtt.user == "u2macct"
    assert generated_config.mqtt.password == "toosecret123!"
    assert generated_config.node.name == "xunit003a"
    assert generated_config.log.level == LogLevel.WARNING
    assert not Path("no_such_dir").exists()


@patch.dict(
    os.environ,
    {"MQTT_USER": "u2macct", "MQTT_PASS": "toosecret123!", "NODE_NAME": "xunit003b", "U2M_AUTOGEN_CONFIG": "0"},
    clear=True,
)
def test_nodename_from_env() -> None:
    generated_config = load_app_config(Path("no_such_dir/no_such_file.yaml"))
    assert generated_config is not None
    assert generated_config.node.name == "xunit003b"
    assert not Path("no_such_dir").exists()


@pytest.mark.parametrize("user", ["${oc.env:MQTT_USER,???}", "${oc.env:MQTT_USER,''}", "${oc.env:MQTT_USER}", "???"])
def test_file_with_user_from_env(user: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Config files generated before 1.22.0 have a `???` default, and the examples have none"""
    conf_path: Path = tmp_path / "config.yaml"
    conf_path.write_text(f"mqtt:\n  user: {user}\n  port: ${{oc.decode:${{oc.env:MQTT_PORT,1883}}}}\n")
    assert load_app_config(conf_path) is None
    assert load_app_config(conf_path, return_invalid=True) is not None

    monkeypatch.setenv("MQTT_USER", "u2macct")
    config = load_app_config(conf_path)
    assert config is not None
    assert config.mqtt.user == "u2macct"
    assert config.mqtt.port == 1883


def test_generated_config_without_user(tmp_path: Path) -> None:
    conf_path: Path = tmp_path / "config.yaml"
    assert load_app_config(conf_path) is None
    assert "???" not in conf_path.read_text()
    assert load_app_config(conf_path) is None  # and when read back


@pytest.mark.parametrize(
    ("env", "generated"),
    [
        ({}, True),
        ({"MQTT_USER": "u2macct"}, True),
        ({"MQTT_USER": "u2macct", "MQTT_PASS": "toosecret123!"}, False),
        ({"MQTT_USER": "u2macct", "MQTT_PASS": "toosecret123!", "U2M_AUTOGEN_CONFIG": "1"}, True),
        ({"MQTT_USER": "u2macct", "MQTT_PASS": "toosecret123!", "U2M_AUTOGEN_CONFIG": "true"}, True),
        ({"U2M_AUTOGEN_CONFIG": "0"}, False),
        ({"U2M_AUTOGEN_CONFIG": "off"}, False),
        ({"U2M_AUTOGEN_CONFIG": "False"}, False),
    ],
)
def test_autogen_config(env: dict[str, str], generated: bool) -> None:
    with tempfile.TemporaryDirectory() as tmpdir, patch.dict(os.environ, env, clear=True):
        conf_path: Path = Path(tmpdir) / "conf" / "config.yaml"
        load_app_config(conf_path, return_invalid=True)
        assert conf_path.exists() == generated


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("DOCKER_CLIENT", RegistryAPI.DOCKER_CLIENT),
        ("docker_client", RegistryAPI.DOCKER_CLIENT),
        ("oci_v2", RegistryAPI.OCI_V2),
        ("OCI_V2_MINIMAL", RegistryAPI.OCI_V2_MINIMAL),
        ("disabled", RegistryAPI.DISABLED),
    ],
)
def test_registry_api_case_insensitive(value: str, expected: RegistryAPI) -> None:
    cfg = OmegaConf.merge(OmegaConf.structured(RegistryConfig), {"api": value})
    assert cfg.api == expected


def test_registry_api_minimal_distinct_from_oci_v2() -> None:
    assert len({RegistryAPI.OCI_V2_MINIMAL, RegistryAPI.OCI_V2}) == 2
    assert len(RegistryAPI) == 4


def test_generated_config_is_owner_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("U2M_AUTOGEN_CONFIG", "true")
    conf_path = tmp_path / "conf" / "config.yaml"
    load_app_config(conf_path, return_invalid=True)
    assert conf_path.exists()
    assert conf_path.stat().st_mode & 0o077 == 0


def test_load_app_config_merge_error_has_file_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("U2M_AUTOGEN_CONFIG", "0")
    conf_path = tmp_path / "config.yaml"
    conf_path.write_text("mqtt:\n  port: not_an_int\n")

    with pytest.raises(ValidationError) as exc:
        load_app_config(conf_path)

    assert any(str(conf_path) in n for n in exc.value.__notes__)


@pytest.mark.parametrize(
    ("content", "mode", "warned"),
    [
        ("mqtt:\n  user: u\n  password: hunter2\n", 0o644, True),
        ("mqtt:\n  user: u\n  password: hunter2\n", 0o600, False),
        ("mqtt:\n  user: u\n  password: ${oc.env:MQTT_PASS}\n", 0o644, False),
        ("mqtt:\n  user: u\ngithub:\n  access_token: ghp_abc\n", 0o644, True),
        ("mqtt:\n  user: u\n", 0o644, False),
    ],
)
def test_warns_when_config_with_secrets_is_world_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str, mode: int, warned: bool
) -> None:
    import updates2mqtt.config as config_module

    monkeypatch.setenv("MQTT_PASS", "from-env")
    conf_path = tmp_path / "config.yaml"
    conf_path.write_text(content)
    conf_path.chmod(mode)
    mock_log = Mock()
    monkeypatch.setattr(config_module, "log", mock_log)
    assert load_app_config(conf_path) is not None
    warnings = [str(c) for c in mock_log.warning.mock_calls]
    assert any("readable by all users" in w for w in warnings) is warned
    # the secret itself is never logged
    assert "hunter2" not in str(mock_log.mock_calls)
    assert "ghp_abc" not in str(mock_log.mock_calls)


def _load(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: str) -> Config:
    monkeypatch.setenv("MQTT_USER", "tester")
    monkeypatch.setenv("MQTT_PASS", uuid.uuid4().hex)
    conf_path: Path = tmp_path / "config.yaml"
    conf_path.write_text(content)
    config: Config | None = load_app_config(conf_path)
    assert config is not None
    return config


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("on", TlsMode.ON),
        ("ON", TlsMode.ON),
        ("yes", TlsMode.ON),
        ("true", TlsMode.ON),
        ('"on"', TlsMode.ON),
        ('"true"', TlsMode.ON),
        ("off", TlsMode.OFF),
        ("no", TlsMode.OFF),
        ("false", TlsMode.OFF),
        ('"OFF"', TlsMode.OFF),
        ("insecure", TlsMode.INSECURE),
    ],
)
def test_tls_mode_accepts_yaml_booleans(
    value: str, expected: TlsMode, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _load(tmp_path, monkeypatch, f"mqtt:\n  tls_mode: {value}\n").mqtt.tls_mode is expected


@pytest.mark.parametrize(
    ("value", "expected"), [("true", TlsMode.ON), ("1", TlsMode.ON), ("False", TlsMode.OFF), ("On", TlsMode.ON)]
)
@pytest.mark.parametrize("content", ["", "mqtt:\n  tls_mode: ${oc.env:MQTT_TLS_MODE}\n"])
def test_tls_mode_env_var_accepts_booleans(
    content: str, value: str, expected: TlsMode, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MQTT_TLS_MODE", value)
    assert _load(tmp_path, monkeypatch, content).mqtt.tls_mode is expected


@pytest.mark.parametrize("value", ["off", "OFF", "no", "false", '"off"'])
def test_pinned_releases_accepts_false_as_off(value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config: Config = _load(tmp_path, monkeypatch, f"docker:\n  pinned_releases: {value}\n")
    assert config.docker.pinned_releases is PinnedReleases.OFF


@pytest.mark.parametrize("value", ["on", "true", '"on"'])
def test_pinned_releases_refuses_true(value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValidationError, match=r"OFF, PATCH, MINOR, MAJOR[\s\S]*docker.pinned_releases"):
        _load(tmp_path, monkeypatch, f"docker:\n  pinned_releases: {value}\n")


def test_placeholder_section_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config: Config = _load(tmp_path, monkeypatch, "node: ???\nmqtt:\n  tls_mode: on\n")
    assert config.mqtt.tls_mode is TlsMode.ON


def test_autogenerated_config_reloads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("U2M_AUTOGEN_CONFIG", "1")
    monkeypatch.setenv("MQTT_USER", "tester")
    conf_path: Path = tmp_path / "config.yaml"
    load_app_config(conf_path)
    assert "pinned_releases" in conf_path.read_text()
    config: Config | None = load_app_config(conf_path)
    assert config is not None
    assert config.docker.pinned_releases is PinnedReleases.OFF
    assert config.mqtt.tls_mode is TlsMode.OFF
