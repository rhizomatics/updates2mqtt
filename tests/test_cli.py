import json
from collections.abc import AsyncGenerator, Generator
from typing import Any
from unittest.mock import AsyncMock, Mock, PropertyMock, patch

import pytest
from omegaconf import DictConfig, OmegaConf
from omegaconf.errors import ValidationError

from tests.oci.fake_registry import REGISTRY, FakeRegistry
from updates2mqtt.cli import (
    CLIError,
    dump,
    dump_url,
    load_config_section,
    load_docker_config,
    load_mqtt_config,
    main,
    report_settings,
)
from updates2mqtt.config import RegistryAPI
from updates2mqtt.model import Discovery
from updates2mqtt.oci import StaticCredentials
from updates2mqtt.oci import media_types as mt


def _conf(**kwargs: Any) -> DictConfig:
    return OmegaConf.create({"log_level": "ERROR", **kwargs})


def _make_scanner(*discoveries: Discovery) -> Mock:
    """Return a mock DockerProvider whose scan() yields the given discoveries."""
    scanner = Mock()

    async def _scan(*_args: Any) -> AsyncGenerator[Discovery, Any]:
        for d in discoveries:
            yield d

    scanner.scan = _scan
    return scanner


def _make_discovery() -> tuple[Mock, Discovery]:
    provider = Mock()
    provider.source_type = "docker"
    disc = Discovery(provider, "testpkg", "sess", "node", current_version="1.0", latest_version="2.0")
    # Provide current_detail so CSV rendering doesn't crash
    disc.as_dict = Mock(  # type:ignore [method-assign]
        return_value={
            "name": "testpkg",
            "current_detail": {"image_ref": "ghcr.io/org/repo:latest", "index_name": "ghcr.io"},
            "installed_version": "1.0",
            "latest_version": "2.0",
            "version_basis": "semver",
            "title": "Test Package",
            "can_update": True,
            "can_build": False,
            "can_restart": False,
            "update_type": "INSTALL",
            "release": {"source": None},
            "last_scan": {"throttled": False},
        }
    )
    return provider, disc


# === dump_url ===

REPO = "org/repo"


@pytest.fixture
def fake_registry() -> Generator[FakeRegistry]:
    fake = FakeRegistry()
    fake.add_image(REPO, "latest", labels={"v": "1"})
    with (
        patch("updates2mqtt.cli.HttpxTransport", return_value=fake.transport()),
        patch("updates2mqtt.cli.DockerConfigCredentials", return_value=StaticCredentials({})),
    ):
        yield fake


@patch("updates2mqtt.cli.print_json")
def test_dump_url_tags(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    dump_url("tags", f"{REGISTRY}/{REPO}:latest", _conf())
    assert json.loads(mock_print_json.call_args[0][0]) == ["latest"]
    assert fake_registry.registry_requests[-1].path == f"/v2/{REPO}/tags/list"


@patch("updates2mqtt.cli.print_json")
def test_dump_url_manifest(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    dump_url("manifest", f"{REGISTRY}/{REPO}:latest", _conf())
    assert json.loads(mock_print_json.call_args[0][0])["mediaType"] == mt.OCI_MANIFEST


@patch("updates2mqtt.cli.print_json")
def test_dump_url_blob(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    digest: str = next(iter(fake_registry.blobs))
    dump_url("blob", f"{REGISTRY}/{REPO}@{digest}", _conf())
    assert json.loads(mock_print_json.call_args[0][0])["config"]["Labels"] == {"v": "1"}


@patch("updates2mqtt.cli.print_json")
def test_dump_url_referrers(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    dump_url("referrers", f"{REGISTRY}/{REPO}:latest", _conf())
    assert json.loads(mock_print_json.call_args[0][0]) == []
    # digest resolved from the tag first
    assert fake_registry.registry_requests[-2].method == "HEAD"


@patch("updates2mqtt.cli.print_json")
def test_dump_url_blob_without_digest_fails(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    with pytest.raises(CLIError, match="No digest found") as exc:
        dump_url("blob", f"{REGISTRY}/{REPO}:latest", _conf())
    assert any("name@sha256" in n for n in exc.value.__notes__)
    mock_print_json.assert_not_called()
    assert fake_registry.requests == []


@patch("updates2mqtt.cli.print_json")
def test_dump_url_unknown_type(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    with pytest.raises(CLIError, match="Unsupported registry document type") as exc:
        dump_url("unknown_type", f"{REGISTRY}/{REPO}:latest", _conf())
    assert any("blob, manifest, tags, referrers" in n for n in exc.value.__notes__)
    mock_print_json.assert_not_called()
    assert fake_registry.requests == []


@patch("updates2mqtt.cli.print_json")
def test_dump_url_invalid_ref(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    with pytest.raises(CLIError, match="Unable to parse image reference") as exc:
        dump_url("tags", "Not A Ref", _conf())
    assert any("registry/repository:tag" in n for n in exc.value.__notes__)
    mock_print_json.assert_not_called()


@patch("updates2mqtt.cli.print_json")
def test_dump_url_error_response_skips_print(mock_print_json: Mock, fake_registry: FakeRegistry) -> None:
    with pytest.raises(CLIError, match="404") as exc:
        dump_url("manifest", f"{REGISTRY}/{REPO}:missing", _conf())
    assert any("manifest=" in n for n in exc.value.__notes__)
    mock_print_json.assert_not_called()


# === dump (async) ===


@pytest.mark.asyncio
@patch("updates2mqtt.cli.print_json")
@patch("updates2mqtt.cli.docker_provider")
async def test_dump_json_format(mock_dp: Mock, mock_print_json: Mock) -> None:
    _, disc = _make_discovery()
    mock_dp.return_value = _make_scanner(disc)

    await dump("json", _conf())

    mock_print_json.assert_called_once()
    data = json.loads(mock_print_json.call_args[0][0])
    assert len(data) == 1
    assert data[0]["name"] == "testpkg"


@pytest.mark.asyncio
@patch("updates2mqtt.cli.Console")
@patch("updates2mqtt.cli.docker_provider")
async def test_dump_csv_format(mock_dp: Mock, mock_console_cls: Mock) -> None:
    _, disc = _make_discovery()
    mock_dp.return_value = _make_scanner(disc)
    mock_console = Mock()
    mock_console_cls.return_value = mock_console

    await dump("csv", _conf())

    # header row + at least one data row
    assert mock_console.print.call_count >= 2


@pytest.mark.asyncio
@patch("updates2mqtt.cli.print_json")
@patch("updates2mqtt.cli.docker_provider")
async def test_dump_json_single_container(mock_dp: Mock, mock_print_json: Mock) -> None:
    _, disc = _make_discovery()
    mock_scanner = Mock()
    mock_scanner.rescan = AsyncMock(return_value=disc)
    mock_dp.return_value = mock_scanner

    await dump("json", _conf(container="mycontainer"))

    mock_scanner.rescan.assert_called_once()
    mock_print_json.assert_called_once()
    data = json.loads(mock_print_json.call_args[0][0])
    assert len(data) == 1


@pytest.mark.asyncio
@patch("updates2mqtt.cli.docker_provider")
async def test_dump_json_single_container_none_result(mock_dp: Mock) -> None:
    mock_scanner = Mock()
    mock_scanner.rescan = AsyncMock(return_value=None)
    mock_dp.return_value = mock_scanner

    with patch("updates2mqtt.cli.print_json") as mock_pj:
        with pytest.raises(CLIError, match="No discovery for container missing"):
            await dump("json", _conf(container="missing"))
        mock_pj.assert_not_called()


@pytest.mark.parametrize("fmt", ["csv", "json"])
@pytest.mark.parametrize("available", [[False], [True, False]], ids=["from the start", "lost during the scan"])
@patch("updates2mqtt.cli.OmegaConf.from_cli")
@patch("updates2mqtt.cli.docker_provider")
def test_dump_without_docker_exits_with_error(
    mock_dp: Mock, mock_from_cli: Mock, available: list[bool], fmt: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rather than an empty list, which looks like there are no containers"""
    _, disc = _make_discovery()
    scanner = _make_scanner(disc)
    scanner.diagnosis = "No Docker socket"
    type(scanner).available = PropertyMock(side_effect=available)
    mock_dp.return_value = scanner
    mock_from_cli.return_value = _conf(dump=fmt)

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 1
    assert "[]" not in capsys.readouterr().out
    scanner.close.assert_called_once()


@pytest.mark.asyncio
@patch("updates2mqtt.cli.docker_provider")
async def test_dump_unknown_format_fails(mock_dp: Mock) -> None:
    with pytest.raises(CLIError, match="Unsupported dump format") as exc:
        await dump("xml", _conf())
    assert any("csv, json" in n for n in exc.value.__notes__)
    mock_dp.assert_not_called()


# === main dispatching ===


@patch("updates2mqtt.cli.OmegaConf")
def test_main_help_flag(mock_oc: Mock) -> None:
    mock_oc.from_cli.return_value = OmegaConf.create({"help": True})
    main()  # should not raise


@patch("updates2mqtt.cli.dump_url")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_dispatches_blob(mock_oc: Mock, mock_dump_url: Mock) -> None:
    conf = OmegaConf.create({"blob": "ghcr.io/org/repo@sha256:abc"})
    mock_oc.from_cli.return_value = conf

    main()

    mock_dump_url.assert_called_once_with("blob", "ghcr.io/org/repo@sha256:abc", conf)


@patch("updates2mqtt.cli.dump_url")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_dispatches_manifest(mock_oc: Mock, mock_dump_url: Mock) -> None:
    conf = OmegaConf.create({"manifest": "ghcr.io/org/repo:latest"})
    mock_oc.from_cli.return_value = conf

    main()

    mock_dump_url.assert_called_once_with("manifest", "ghcr.io/org/repo:latest", conf)


@patch("updates2mqtt.cli.dump_url")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_dispatches_tags(mock_oc: Mock, mock_dump_url: Mock) -> None:
    conf = OmegaConf.create({"tags": "ghcr.io/org/repo"})
    mock_oc.from_cli.return_value = conf

    main()

    mock_dump_url.assert_called_once_with("tags", "ghcr.io/org/repo", conf)


@patch("asyncio.run")
@patch("updates2mqtt.cli.dump")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_dispatches_dump(mock_oc: Mock, mock_dump: Mock, mock_asyncio_run: Mock) -> None:
    conf = OmegaConf.create({"dump": "json"})
    mock_oc.from_cli.return_value = conf

    main()

    mock_dump.assert_called_once_with("json", conf)
    mock_asyncio_run.assert_called_once()
    # dump is async, so patched as an AsyncMock, and the mocked asyncio.run never awaits its coroutine
    mock_asyncio_run.call_args.args[0].close()


@patch("updates2mqtt.cli.docker_provider")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_default_rescans_container(mock_oc: Mock, mock_dp: Mock) -> None:
    conf = OmegaConf.create({"container": "frigate"})
    mock_oc.from_cli.return_value = conf
    _, disc = _make_discovery()
    mock_scanner = Mock()
    mock_scanner.rescan = AsyncMock(return_value=disc)
    mock_dp.return_value = mock_scanner

    main()

    mock_scanner.rescan.assert_called_once()


@patch("updates2mqtt.cli.docker_provider")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_default_no_discovery_result(mock_oc: Mock, mock_dp: Mock) -> None:
    conf = OmegaConf.create({"container": "frigate"})
    mock_oc.from_cli.return_value = conf
    mock_scanner = Mock()
    mock_scanner.rescan = AsyncMock(return_value=None)
    mock_dp.return_value = mock_scanner

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1


@patch("updates2mqtt.cli.docker_provider")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_no_args_shows_help_without_docker(mock_oc: Mock, mock_dp: Mock) -> None:
    mock_oc.from_cli.return_value = OmegaConf.create({})

    main()

    mock_dp.assert_not_called()


@patch("updates2mqtt.cli.docker_provider")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_docker_unavailable_exits_cleanly(mock_oc: Mock, mock_dp: Mock) -> None:
    from docker.errors import DockerException

    mock_oc.from_cli.return_value = OmegaConf.create({"container": "frigate"})
    mock_dp.side_effect = DockerException("Error while fetching server API version")

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 1


@patch("updates2mqtt.cli.DockerProvider")
def test_docker_provider_api_case_insensitive(mock_provider: Mock) -> None:
    from omegaconf import OmegaConf

    from updates2mqtt.cli import docker_provider
    from updates2mqtt.config import RegistryAPI

    docker_provider(OmegaConf.create({"api": "docker_client"}))
    assert mock_provider.call_args.args[0].registry.api == RegistryAPI.DOCKER_CLIENT


# === mqtt check ===


def _mqtt_env(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    for k in (
        "MQTT_HOST",
        "MQTT_USER",
        "MQTT_PASS",
        "MQTT_PORT",
        "MQTT_TLS_MODE",
        "MQTT_CA_CERTS",
        "PORTAINER_URL",
        "PORTAINER_API_KEY",
        "PORTAINER_VERIFY_SSL",
        "PORTAINER_CA_CERTS",
        "U2M_REMOVE_OLD_IMAGE",
        "U2M_COOLDOWN",
        "U2M_HOLD_PASSIVE",
        "U2M_CHECK_SIGNATURES",
    ):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_connects(mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m", MQTT_PASS="s3cret", MQTT_HOST="broker.local")
    mock_pub_cls.return_value.connected.is_set.return_value = True

    assert check_mqtt(_conf(config=str(tmp_path / "none.yaml"), log_level="INFO")) is True

    cfg = mock_pub_cls.call_args.args[0]
    assert cfg.host == "broker.local"
    assert mock_pub_cls.call_args.args[1].name.endswith("-cli-check")
    mock_pub_cls.return_value.stop.assert_called_once()


@patch("updates2mqtt.cli.log")
@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_masks_secrets(
    mock_pub_cls: Mock, mock_log: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m", MQTT_PASS="s3cret")
    mock_pub_cls.return_value.connected.is_set.return_value = True

    check_mqtt(_conf(config=str(tmp_path / "none.yaml")))

    logged = " ".join(str(c) for c in mock_log.mock_calls)
    assert "s3cret" not in logged
    assert "password (env MQTT_PASS): <set>" in logged


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_missing_user_skips_connect(
    mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch)

    assert check_mqtt(_conf(config=str(tmp_path / "none.yaml"))) is False
    mock_pub_cls.assert_not_called()


@patch("updates2mqtt.cli.log")
@patch("updates2mqtt.cli.MqttPublisher")
@pytest.mark.parametrize("user", ["${oc.env:MQTT_USER,???}", "${oc.env:MQTT_USER}", "''"])
def test_check_mqtt_missing_user_in_file(
    mock_pub_cls: Mock, mock_log: Mock, user: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch)
    conf_file = tmp_path / "config.yaml"
    conf_file.write_text(f"mqtt:\n  user: {user}\n")

    assert check_mqtt(_conf(config=str(conf_file))) is False
    mock_pub_cls.assert_not_called()
    assert any(str(c.args[0]).startswith("user") for c in mock_log.error.call_args_list)


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_missing_cert_file_skips_connect(
    mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m", MQTT_TLS_MODE="on", MQTT_CA_CERTS=str(tmp_path / "ca.pem"))

    assert check_mqtt(_conf(config=str(tmp_path / "none.yaml"))) is False
    mock_pub_cls.assert_not_called()


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_uses_config_file(mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m")
    conf_file = tmp_path / "config.yaml"
    conf_file.write_text("mqtt:\n  host: from-file\n  port: 1884\n")
    mock_pub_cls.return_value.connected.is_set.return_value = True

    assert check_mqtt(_conf(config=str(conf_file))) is True
    cfg = mock_pub_cls.call_args.args[0]
    assert (cfg.host, cfg.port) == ("from-file", 1884)


def test_config_sections_accept_yaml_booleans(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from updates2mqtt.cli import load_docker_config, load_mqtt_config

    _mqtt_env(monkeypatch, MQTT_USER="u2m")
    conf_file = tmp_path / "config.yaml"
    conf_file.write_text("mqtt:\n  tls_mode: on\ndocker:\n  pinned_releases: off\n")

    assert load_mqtt_config(conf_file).tls_mode == "on"
    assert load_docker_config(conf_file).pinned_releases == "OFF"


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_rejected_credentials(mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m")
    mock_pub_cls.return_value.connected.is_set.return_value = False
    mock_pub_cls.return_value.fatal_failure.is_set.return_value = True

    assert check_mqtt(_conf(config=str(tmp_path / "none.yaml"))) is False
    mock_pub_cls.return_value.stop.assert_called_once()


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_connection_error(mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m")
    mock_pub_cls.return_value.start.side_effect = OSError("Connection refused")

    assert check_mqtt(_conf(config=str(tmp_path / "none.yaml"))) is False


@patch("updates2mqtt.cli.check_mqtt", return_value=False)
@patch("updates2mqtt.cli.OmegaConf")
def test_main_mqtt_check_failure_exits(mock_oc: Mock, _mock_check: Mock) -> None:
    mock_oc.from_cli.return_value = OmegaConf.create({"mqtt": "check"})

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 1


@patch("updates2mqtt.cli.log")
@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_reports_docker_env(
    mock_pub_cls: Mock, mock_log: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from updates2mqtt.cli import check_mqtt

    ca_file = tmp_path / "root_ca.pem"
    ca_file.write_text("cert")
    _mqtt_env(
        monkeypatch,
        MQTT_USER="u2m",
        PORTAINER_URL="https://nas.lan:9443",
        PORTAINER_API_KEY="ptr_secret",
        PORTAINER_VERIFY_SSL="false",
        PORTAINER_CA_CERTS=str(ca_file),
        U2M_REMOVE_OLD_IMAGE="true",
        U2M_COOLDOWN="12h",
        U2M_HOLD_PASSIVE="false",
        U2M_CHECK_SIGNATURES="true",
    )
    mock_pub_cls.return_value.connected.is_set.return_value = True

    assert check_mqtt(_conf(config=str(tmp_path / "none.yaml"))) is True

    logged = " ".join(str(c) for c in mock_log.mock_calls)
    assert "ptr_secret" not in logged
    assert "docker.remove_old_image (env U2M_REMOVE_OLD_IMAGE): True" in logged
    assert "docker.cooldown (env U2M_COOLDOWN): 12h" in logged
    assert "docker.hold_passive (env U2M_HOLD_PASSIVE): False" in logged
    assert "docker.check_signatures (env U2M_CHECK_SIGNATURES): True" in logged
    assert "docker.portainer.url (env PORTAINER_URL): https://nas.lan:9443" in logged
    assert "docker.portainer.api_key (env PORTAINER_API_KEY): <set>" in logged
    assert "docker.portainer.verify_ssl (env PORTAINER_VERIFY_SSL): False" in logged
    assert f"docker.portainer.ca_certs (env PORTAINER_CA_CERTS): {ca_file}" in logged


@patch("updates2mqtt.cli.log")
@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_reports_docker_config_file(
    mock_pub_cls: Mock, mock_log: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m", U2M_REMOVE_OLD_IMAGE="false")
    conf_file = tmp_path / "config.yaml"
    conf_file.write_text("docker:\n  remove_old_image: true\n  portainer:\n    url: https://from-file:9443\n")
    mock_pub_cls.return_value.connected.is_set.return_value = True

    assert check_mqtt(_conf(config=str(conf_file))) is True

    logged = " ".join(str(c) for c in mock_log.mock_calls)
    assert "docker.remove_old_image: True" in logged
    assert "docker.portainer.url: https://from-file:9443" in logged
    assert "without api_key" in logged


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_missing_portainer_ca_certs(
    mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    from updates2mqtt.cli import check_mqtt

    _mqtt_env(monkeypatch, MQTT_USER="u2m", PORTAINER_CA_CERTS=str(tmp_path / "missing.pem"))
    mock_pub_cls.return_value.connected.is_set.return_value = True

    # broker still checked, but overall result fails
    assert check_mqtt(_conf(config=str(tmp_path / "none.yaml"))) is False
    mock_pub_cls.assert_called_once()


@patch("updates2mqtt.cli.MqttPublisher")
def test_check_mqtt_refused_command_topic(mock_pub_cls: Mock, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Issue #238: connected, but the broker won't let this user subscribe to the command topic"""
    from updates2mqtt.cli import check_mqtt
    from updates2mqtt.mqtt import SubscriptionState

    _mqtt_env(monkeypatch, MQTT_USER="u2m")
    conf_file = tmp_path / "config.yaml"
    conf_file.write_text("node:\n  name: dockernuc\n")
    mock_pub_cls.return_value.connected.is_set.return_value = True
    mock_pub_cls.return_value.check_subscription.return_value = SubscriptionState.REFUSED

    assert check_mqtt(_conf(config=str(conf_file))) is False
    mock_pub_cls.return_value.check_subscription.assert_called_once_with("updates2mqtt/dockernuc/docker")
    mock_pub_cls.return_value.stop.assert_called_once()


# === fault barriers and input validation ===


@patch("updates2mqtt.cli.log")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_invalid_api_reports_valid_values(mock_oc: Mock, mock_log: Mock) -> None:
    mock_oc.from_cli.return_value = OmegaConf.create({"dump": "json", "api": "bogus"})

    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    logged = " ".join(str(c) for c in mock_log.mock_calls)
    assert "Invalid api value 'bogus'" in logged
    assert "OCI_V2, OCI_V2_MINIMAL, DOCKER_CLIENT, DISABLED" in logged


@patch("updates2mqtt.cli.log")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_rejects_only_unrecognised_cli_keys(mock_oc: Mock, mock_log: Mock) -> None:
    mock_oc.from_cli.return_value = OmegaConf.create({"unknown_arg": "frigate"})

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 1
    assert any("unknown_arg" in str(c) for c in mock_log.warning.call_args_list)
    assert any("Supported arguments:" in str(c) for c in mock_log.error.call_args_list)


@patch("updates2mqtt.cli.log")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_warns_on_unrecognised_key_alongside_command(mock_oc: Mock, mock_log: Mock) -> None:
    mock_oc.from_cli.return_value = OmegaConf.create({"help": True, "unknown_arg": "frigate"})

    main()

    assert any("unknown_arg" in str(c) for c in mock_log.warning.call_args_list)
    assert not mock_log.error.called


@patch("updates2mqtt.cli.run_command")
@patch("updates2mqtt.cli.OmegaConf")
def test_main_adds_command_note_to_unexpected_error(mock_oc: Mock, mock_run: Mock) -> None:
    mock_oc.from_cli.return_value = OmegaConf.create(
        {"mqtt": "check", "config": "/tmp/opencode/cfg.yaml", "github_token": "s3cret"}
    )
    mock_run.side_effect = RuntimeError("boom")

    with pytest.raises(RuntimeError) as exc:
        main()

    assert any("u2m-cli command: mqtt, config=/tmp/opencode/cfg.yaml" in n for n in exc.value.__notes__)
    assert not any("s3cret" in n for n in exc.value.__notes__)


@patch("updates2mqtt.cli.OmegaConf")
def test_main_bad_cli_syntax_has_note(mock_oc: Mock) -> None:
    mock_oc.from_cli.side_effect = ValueError("bad dotlist")

    with pytest.raises(ValueError) as exc:
        main()

    assert any("key=value arguments" in n for n in exc.value.__notes__)


def test_load_config_section_bad_yaml_has_file_note(tmp_path: Any) -> None:
    conf_file = tmp_path / "bad.yaml"
    conf_file.write_text("mqtt:\n  user: [unclosed\n")

    with pytest.raises(Exception) as exc:
        load_config_section(conf_file, "mqtt")

    assert any(str(conf_file) in n for n in exc.value.__notes__)


def test_load_mqtt_config_bad_type_has_file_note(tmp_path: Any) -> None:
    conf_file = tmp_path / "config.yaml"
    conf_file.write_text("mqtt:\n  port: not_an_int\n")

    with pytest.raises(ValidationError) as exc:
        load_mqtt_config(conf_file)

    assert any(str(conf_file) in n for n in exc.value.__notes__)
    assert any("MQTT_*" in n for n in exc.value.__notes__)


def test_load_docker_config_bad_type_has_file_note(tmp_path: Any) -> None:
    conf_file = tmp_path / "config.yaml"
    conf_file.write_text("docker:\n  cooldown: [1, 2]\n")

    with pytest.raises(ValidationError) as exc:
        load_docker_config(conf_file)

    assert any(str(conf_file) in n for n in exc.value.__notes__)


@patch("updates2mqtt.cli.log")
def test_report_settings_invalid_cert_reqs(mock_log: Mock) -> None:
    assert report_settings(OmegaConf.create({"cert_reqs": 99})) is False
    assert any("not a valid ssl.VerifyMode value" in str(c) for c in mock_log.error.call_args_list)


def test_case_insensitive_enum_invalid_value_has_note() -> None:
    with pytest.raises(KeyError) as exc:
        RegistryAPI["bogus"]

    assert any("OCI_V2" in n and "DISABLED" in n for n in exc.value.__notes__)
