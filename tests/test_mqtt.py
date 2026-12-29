import asyncio
import json
import ssl
import sys
import threading
import time
from unittest import mock
from unittest.mock import Mock, patch

import paho.mqtt.client
import pytest
from omegaconf import OmegaConf
from paho.mqtt.client import MQTTMessage
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode

from updates2mqtt.config import HomeAssistantConfig, MqttConfig, NodeConfig, TlsMode
from updates2mqtt.model import Discovery, ReleaseProvider, UpdateTrigger
from updates2mqtt.mqtt import MqttPublisher


@pytest.mark.parametrize("protocol", ["3", "3.1", "5", "?"])
def test_publish(mock_mqtt_client: Mock, protocol: str, node_cfg: NodeConfig) -> None:
    config = MqttConfig(protocol=protocol)
    hass_config = HomeAssistantConfig()

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_cfg, hass_config)
        uut.start()

        uut.publish("test.topic.123", {"foo": "a8", "bar": False})
        mock_mqtt_client.connect.assert_called_once()
        mock_mqtt_client.publish.assert_called_with(
            "test.topic.123", payload='{"foo": "a8", "bar": false}', qos=1, retain=True
        )


def test_start_configures_tls_ca_certs_only(mock_mqtt_client: Mock, node_cfg: NodeConfig) -> None:
    config = OmegaConf.structured(MqttConfig)
    config.ca_certs = "ssl/ca_cert.crt"
    config.client_cert = None
    config.client_key = None
    config.tls_mode = TlsMode.ON
    hass_config = HomeAssistantConfig()

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_cfg, hass_config)
        uut.start()

    mock_mqtt_client.tls_set.assert_called_once_with(
        ca_certs="ssl/ca_cert.crt",
        certfile=None,
        keyfile=None,
        keyfile_password=None,
        cert_reqs=ssl.CERT_REQUIRED,
    )
    mock_mqtt_client.tls_insecure_set.assert_not_called()


def test_start_configures_tls_with_client_certs(mock_mqtt_client: Mock, node_cfg: NodeConfig) -> None:
    config = OmegaConf.structured(MqttConfig)
    config.ca_certs = "ssl/ca_cert.crt"
    config.client_cert = "ssl/client_cert.pem"
    config.client_key = "ssl/client_key.pem"
    config.cert_reqs = ssl.CERT_OPTIONAL
    config.tls_mode = TlsMode.ON
    hass_config = HomeAssistantConfig()

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_cfg, hass_config)
        uut.start()

    mock_mqtt_client.tls_set.assert_called_once_with(
        ca_certs="ssl/ca_cert.crt",
        certfile="ssl/client_cert.pem",
        keyfile="ssl/client_key.pem",
        keyfile_password=None,
        cert_reqs=ssl.CERT_OPTIONAL,
    )
    mock_mqtt_client.tls_insecure_set.assert_not_called()


def test_start_configures_insecure_tls(mock_mqtt_client: Mock, node_cfg: NodeConfig) -> None:
    config = OmegaConf.structured(MqttConfig)
    config.tls_mode = TlsMode.INSECURE
    hass_config = HomeAssistantConfig()

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_cfg, hass_config)
        uut.start()

    mock_mqtt_client.tls_set.assert_called_once_with(
        ca_certs=None,
        certfile=None,
        keyfile=None,
        keyfile_password=None,
        cert_reqs=ssl.CERT_REQUIRED,
    )
    mock_mqtt_client.tls_insecure_set.assert_called_once_with(True)


@pytest.mark.asyncio
async def test_handler(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "testing"
    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start(event_loop=asyncio.get_running_loop())

        provider = Mock(spec=ReleaseProvider)
        provider.source_type = "unit_test"
        discovery = Discovery(provider, "qux", "test-mqtt-123", "node004")
        provider.command.return_value = discovery

        topic_name = uut.subscribe_hass_command(provider)
        mock_message = Mock()
        mock_message.topic = topic_name
        mock_message.payload = f"{provider.source_type}|qux|install"
        uut.handle_message(mock_message)

        cutoff = time.time() + 10
        while time.time() <= cutoff and not provider.command.called:
            await asyncio.sleep(0.5)

        provider.command.assert_called_with("qux", "install", mock.ANY, mock.ANY, trigger=UpdateTrigger.COMMAND)


async def test_execute_command_remote(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "TESTBED"

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.providers_by_topic = {}
        uut.start(event_loop=asyncio.get_running_loop())

        uut.subscribe_hass_command(mock_provider)

        mqtt_bytes_msg = MQTTMessage(topic=b"updates2mqtt/TESTBED/unit_test")
        mqtt_bytes_msg.payload = b"unit_test|fooey|install"
        parsed = uut.validate_command(mqtt_bytes_msg)
        assert parsed is not None
        provider, comp_name, command = parsed
        await uut.execute_command(provider, comp_name, command, Mock(), Mock())

        mock_mqtt_client.publish.assert_called_with(
            "updates2mqtt/TESTBED/unit_test/fooey/state",
            payload=json.dumps(
                {
                    "installed_version": "v2",
                    "latest_version": "v2",
                    "title": "fooey Update on node002",
                    "in_progress": False,
                    "release_summary": "",
                }
            ),
            qos=1,
            retain=True,
        )


@pytest.mark.asyncio
async def test_execute_command_ignores_duplicate_in_progress(
    mock_mqtt_client: Mock, mock_provider: ReleaseProvider
) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "TESTBED"

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.providers_by_topic = {}
        uut.start(event_loop=asyncio.get_running_loop())

        uut.subscribe_hass_command(mock_provider)

        mqtt_bytes_msg = MQTTMessage(topic=b"updates2mqtt/TESTBED/unit_test")
        mqtt_bytes_msg.payload = b"unit_test|fooey|install"

        uut.commands_in_progress.add(("unit_test", "fooey"))
        parsed = uut.validate_command(mqtt_bytes_msg)

        assert parsed is None
        mock_provider.command.assert_not_called()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_execute_command_local(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "TESTBED"

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)

        uut.start(event_loop=asyncio.get_running_loop())

        uut.subscribe_hass_command(mock_provider)

        discovery = mock_provider.resolve("test")
        assert discovery is not None
        uut.local_message(discovery, "install")
        await asyncio.sleep(1)

        mock_mqtt_client.publish.assert_called_with(
            "updates2mqtt/TESTBED/unit_test/fooey/state",
            payload=json.dumps(
                {
                    "installed_version": "v2",
                    "latest_version": "v2",
                    "title": "fooey Update on node002",
                    "in_progress": False,
                    "release_summary": "",
                }
            ),
            qos=1,
            retain=True,
        )


@pytest.mark.asyncio
async def test_stop(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)

        uut.start(event_loop=asyncio.get_running_loop())

        uut.subscribe_hass_command(mock_provider)

        uut.stop()
        await asyncio.sleep(1)
        mock_mqtt_client.loop_stop.assert_called()
        mock_mqtt_client.disconnect.assert_called()


def test_is_available_when_connected(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

        assert uut.is_available() is True


def test_is_available_when_not_started() -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    assert uut.is_available() is False


def test_is_available_when_fatal_failure(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        uut.fatal_failure.set()

        assert uut.is_available() is False


def test_on_connect_success(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        uut.subscribe_hass_command(mock_provider)

        # Reset mock to track resubscription
        mock_mqtt_client.subscribe.reset_mock()

        rc = ReasonCode(PacketTypes.CONNACK, "Success")
        uut.on_connect(mock_mqtt_client, None, Mock(), rc, None)

        # Should resubscribe to all topics
        mock_mqtt_client.subscribe.assert_called()


def test_on_connect_not_authorized(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

        rc = ReasonCode(PacketTypes.CONNACK, "Not authorized")
        uut.on_connect(mock_mqtt_client, None, Mock(), rc, None)

        assert uut.fatal_failure.is_set()


def test_on_disconnect_success(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

        rc = ReasonCode(PacketTypes.DISCONNECT, "Success")
        # Should not raise
        uut.on_disconnect(mock_mqtt_client, None, Mock(), rc, None)


def test_on_message_known_topic(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "testnode"

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start(event_loop=asyncio.new_event_loop())

        topic = uut.subscribe_hass_command(mock_provider)

        msg = Mock()
        msg.topic = topic
        msg.payload = b"unit_test|comp|install"
        msg.mid = 1
        msg.retain = False

        with patch.object(uut, "handle_message") as mock_handle:
            uut.on_message(mock_mqtt_client, None, msg)
            mock_handle.assert_called_once_with(msg)

        # a retained command would be redelivered on every reconnect, so is never acted on
        msg.retain = True
        with patch.object(uut, "handle_message") as mock_handle:
            uut.on_message(mock_mqtt_client, None, msg)
            mock_handle.assert_not_called()


def test_on_message_unknown_topic(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start(event_loop=asyncio.new_event_loop())

        msg = Mock()
        msg.topic = "unknown/topic"
        msg.payload = b"some payload"
        msg.mid = 1

        with patch.object(uut, "handle_message") as mock_handle:
            uut.on_message(mock_mqtt_client, None, msg)
            mock_handle.assert_not_called()


def test_safe_json_decode_valid() -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    result = uut.safe_json_decode('{"key": "value", "num": 42}')
    assert result == {"key": "value", "num": 42}


def test_safe_json_decode_bytes() -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    result = uut.safe_json_decode(b'{"key": "value"}')
    assert result == {"key": "value"}


def test_safe_json_decode_none() -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    result = uut.safe_json_decode(None)
    assert result == {}


def test_safe_json_decode_invalid() -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    result = uut.safe_json_decode("not valid json")
    assert result == {}


def test_topic_generation(mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "mynode"

    uut = MqttPublisher(config, node_config, hass_config)
    discovery = Discovery(mock_provider, "mycontainer", "session123", "mynode")

    assert uut.config_topic(discovery) == "homeassistant/update/mynode_unit_test_mycontainer/update/config"
    assert uut.state_topic(discovery) == "updates2mqtt/mynode/unit_test/mycontainer/state"
    assert uut.general_topic(discovery) == "updates2mqtt/mynode/unit_test/mycontainer"
    assert uut.command_topic(mock_provider) == "updates2mqtt/mynode/unit_test"


def test_publish_hass_state(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "statenode"

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

        discovery = Discovery(
            mock_provider,
            "testpkg",
            "sess001",
            "statenode",
            current_version="1.0",
            latest_version="2.0",
        )

        uut.publish_hass_state(discovery, in_progress=True)

        mock_mqtt_client.publish.assert_called()
        call_args = mock_mqtt_client.publish.call_args
        assert call_args[0][0] == "updates2mqtt/statenode/unit_test/testpkg/state"
        payload = json.loads(call_args[1]["payload"])
        assert payload["in_progress"] is True


def test_publish_hass_config(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "confignode"

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

        discovery = Discovery(
            mock_provider,
            "mypkg",
            "sess002",
            "confignode",
            current_version="1.0",
            latest_version="2.0",
        )

        uut.publish_hass_config(discovery)

        mock_mqtt_client.publish.assert_called()
        call_args = mock_mqtt_client.publish.call_args
        assert call_args[0][0] == "homeassistant/update/confignode_unit_test_mypkg/update/config"


def test_loop_once(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

        uut.loop_once()

        mock_mqtt_client.loop.assert_called_once()


def test_loop_once_no_client() -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    # Should not raise when client is None
    uut.loop_once()


def test_start_connection_failure() -> None:
    config = OmegaConf.structured(MqttConfig)
    config.host = "invalid.host.example"
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    with pytest.raises(OSError, match="Connection Failure"):
        uut.start()


def test_subscribe_skips_duplicate(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

        # First subscription
        topic1 = uut.subscribe_hass_command(mock_provider)
        call_count_after_first = mock_mqtt_client.subscribe.call_count

        # Second subscription should be skipped
        topic2 = uut.subscribe_hass_command(mock_provider)

        assert topic1 == topic2
        assert mock_mqtt_client.subscribe.call_count == call_count_after_first


def test_publish_no_client() -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)

    # Should not raise when client is None
    uut.publish("test/topic", {"key": "value"})


@pytest.mark.asyncio
async def test_execute_command_invalid_payload(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "testnode"

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start(event_loop=asyncio.get_running_loop())
        uut.subscribe_hass_command(mock_provider)

        # Message without proper pipe-separated format
        msg = MQTTMessage(topic=b"updates2mqtt/testnode/unit_test")
        msg.payload = b"invalid_payload_no_pipes"

        parsed = uut.validate_command(msg)

        # Should not call provider.command with invalid payload
        assert parsed is None
        mock_provider.command.assert_not_called()  # type: ignore[attr-defined]


@pytest.mark.asyncio
async def test_execute_command_wrong_source_type(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "testnode"

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start(event_loop=asyncio.get_running_loop())
        uut.subscribe_hass_command(mock_provider)

        # Message with wrong source type
        msg = MQTTMessage(topic=b"updates2mqtt/testnode/unit_test")
        msg.payload = b"wrong_source|comp|install"

        parsed = uut.validate_command(msg)

        assert parsed is None
        mock_provider.command.assert_not_called()  # type: ignore[attr-defined]


# === clean_topics Tests ===


@pytest.mark.asyncio
async def test_clean_topics_exits_on_fatal_failure(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    """clean_topics should return immediately if fatal_failure is set"""
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "cleannode"

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        uut.fatal_failure.set()
        await uut.clean_topics(mock_provider, wait_time=1)
        mock_mqtt_client.message_callback_add.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["3.11", "5"])
async def test_clean_topics_subscribes_on_main_client(
    mock_mqtt_client: Mock, mock_provider: ReleaseProvider, protocol: str
) -> None:
    """Cleaning subscribes on the main connection, without noLocal, which would hide our own retained topics"""
    config = OmegaConf.structured(MqttConfig)
    config.protocol = protocol
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "cleannode"

    with patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        await uut.clean_topics(mock_provider, wait_time=0)

    subscribed = {c.args[0]: c.kwargs for c in mock_mqtt_client.subscribe.call_args_list}
    assert set(subscribed) >= {"homeassistant/update/#", f"updates2mqtt/cleannode/{mock_provider.source_type}/+/#"}
    assert "options" not in subscribed["homeassistant/update/#"]
    assert "options" not in subscribed[f"updates2mqtt/cleannode/{mock_provider.source_type}/+/#"]


# === missing branch coverage ===


def test_stop_when_client_is_none() -> None:
    """stop() with no client should be a no-op."""
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)
    assert uut.client is None
    uut.stop()  # should not raise
    assert uut.client is None


def test_on_disconnect_non_zero_rc_logs_warning(mock_mqtt_client: Mock) -> None:
    """on_disconnect with non-zero rc should log a warning without raising."""
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

    rc = ReasonCode(PacketTypes.DISCONNECT, "Session taken over")
    uut.on_disconnect(mock_mqtt_client, None, Mock(), rc, None)  # should not raise


def test_on_connect_when_client_is_none() -> None:
    """on_connect called before start() (client is None) should log and return."""
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    uut = MqttPublisher(config, node_config, hass_config)
    rc = ReasonCode(PacketTypes.CONNACK, "Success")
    uut.on_connect(Mock(), None, Mock(), rc, None)  # should not raise even with no client


def test_on_connect_non_zero_non_auth_rc_logs_warning(mock_mqtt_client: Mock) -> None:
    """on_connect with a non-zero rc that isn't 'Not authorized' should log a warning."""
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

    rc = Mock()
    rc.getName.return_value = "Server unavailable"
    rc.__ne__ = Mock(return_value=True)  # type:ignore [method-assign]
    rc.__eq__ = Mock(return_value=False)  # type:ignore [method-assign]
    uut.on_connect(mock_mqtt_client, None, Mock(), rc, None)  # should log warning, not raise


def test_publish_logs_debug_on_success(mock_mqtt_client: Mock) -> None:
    """publish() logs debug (not warning) when rc == MQTT_ERR_SUCCESS."""
    from paho.mqtt.enums import MQTTErrorCode

    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    success_info = Mock()
    success_info.rc = MQTTErrorCode.MQTT_ERR_SUCCESS
    success_info.mid = 1
    success_info.is_published.return_value = True
    mock_mqtt_client.publish.return_value = success_info

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
    mock_mqtt_client.publish.reset_mock()  # ignore the availability publish on connect

    uut.publish("test/topic", {"key": "value"})
    mock_mqtt_client.publish.assert_called_once()


# === availability ===


def test_start_sets_retained_offline_will_before_connect(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "willnode"

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

    mock_mqtt_client.will_set.assert_called_once_with(
        "updates2mqtt/willnode/availability", payload="offline", qos=1, retain=True
    )
    call_names = [c[0] for c in mock_mqtt_client.method_calls]
    assert call_names.index("will_set") < call_names.index("connect")


def test_on_connect_publishes_online(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "onnode"

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()  # mock loop_start fires on_connect
        mock_mqtt_client.publish.assert_called_once_with(
            "updates2mqtt/onnode/availability", payload="online", qos=1, retain=True
        )

        # and again on reconnect
        mock_mqtt_client.publish.reset_mock()
        uut.on_connect(mock_mqtt_client, None, Mock(), ReasonCode(PacketTypes.CONNACK, "Success"), None)
        mock_mqtt_client.publish.assert_called_once_with(
            "updates2mqtt/onnode/availability", payload="online", qos=1, retain=True
        )


def test_on_connect_failure_does_not_publish_online(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        mock_mqtt_client.publish.reset_mock()
        rc = Mock()
        rc.getName.return_value = "Not authorized"
        uut.on_connect(mock_mqtt_client, None, Mock(), rc, None)

    mock_mqtt_client.publish.assert_not_called()


def test_stop_publishes_offline_before_disconnect(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "offnode"

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        mock_mqtt_client.reset_mock()
        uut.stop()

    mock_mqtt_client.publish.assert_called_once_with(
        "updates2mqtt/offnode/availability", payload="offline", qos=1, retain=True
    )
    mock_mqtt_client.publish.return_value.wait_for_publish.assert_called_once()
    call_names = [c[0] for c in mock_mqtt_client.method_calls]
    assert call_names.index("publish") < call_names.index("disconnect") < call_names.index("loop_stop")
    assert uut.client is None


def test_stop_when_not_connected_relies_on_will(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        uut.connected.clear()
        mock_mqtt_client.reset_mock()
        uut.stop()

    mock_mqtt_client.publish.assert_not_called()
    mock_mqtt_client.disconnect.assert_called_once()


def test_stop_survives_offline_publish_timeout(mock_mqtt_client: Mock) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        mock_mqtt_client.publish.return_value.wait_for_publish.side_effect = RuntimeError("queue full")
        uut.stop()

    mock_mqtt_client.disconnect.assert_called_once()
    assert uut.client is None


def test_publish_hass_config_includes_availability(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = "availnode"

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()
        discovery = Discovery(
            mock_provider, "mypkg", "sess003", "availnode", current_version="1.0", latest_version="2.0"
        )
        uut.publish_hass_config(discovery)

    payload = json.loads(mock_mqtt_client.publish.call_args[1]["payload"])
    assert payload["availability_topic"] == "updates2mqtt/availnode/availability"
    # Home Assistant defaults of online/offline are used, so no payload overrides
    assert "payload_available" not in payload
    assert "payload_not_available" not in payload


@pytest.mark.parametrize(("updating", "level"), [(True, "info"), (False, "warning")])
def test_on_disconnect_failure_during_update(mock_mqtt_client: Mock, updating: bool, level: str) -> None:
    """A broker drop while an update runs is expected when the broker itself is being recreated"""
    config = OmegaConf.structured(MqttConfig)
    hass_config = OmegaConf.structured(HomeAssistantConfig)
    node_config = OmegaConf.structured(NodeConfig)

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(config, node_config, hass_config)
        uut.start()

    provider = Mock(spec=ReleaseProvider)
    provider.updating = updating
    uut.providers_by_type["docker"] = provider
    uut.log = Mock()
    uut.on_disconnect(mock_mqtt_client, None, Mock(), ReasonCode(PacketTypes.DISCONNECT, "Unspecified error"), None)
    assert getattr(uut.log, level).called


# === refused subscriptions, issue #238 ===


def _started(mock_mqtt_client: Mock, node_name: str = "subnode") -> MqttPublisher:
    node_config = OmegaConf.structured(NodeConfig)
    node_config.name = node_name
    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
    ):
        uut = MqttPublisher(OmegaConf.structured(MqttConfig), node_config, OmegaConf.structured(HomeAssistantConfig))
        uut.start()
    return uut


def suback(code: int) -> ReasonCode:
    return ReasonCode(PacketTypes.SUBACK, identifier=code)


@pytest.mark.parametrize("refusal", [0x80, 0x87])  # MQTT 3.1.1 failure, MQTT 5 not authorized
def test_refused_command_subscription_reported(
    mock_mqtt_client: Mock, mock_provider: ReleaseProvider, refusal: int
) -> None:
    uut = _started(mock_mqtt_client)
    topic: str = uut.subscribe_hass_command(mock_provider)
    mid: int = next(m for m, topics in uut.pending_subscriptions.items() if topic in topics)
    assert uut.command_subscriptions() == {topic: "pending"}

    with patch.object(uut, "log") as mock_log:
        uut.on_subscribe(mock_mqtt_client, None, mid, [suback(refusal)])

    assert uut.command_subscriptions() == {topic: "refused"}
    assert uut.commands_refused() == [topic]
    mock_log.error.assert_called_once()
    assert mock_log.error.call_args.kwargs["topic"] == topic
    assert mid not in uut.pending_subscriptions


def test_accepted_command_subscription(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    uut = _started(mock_mqtt_client)
    topic: str = uut.subscribe_hass_command(mock_provider)
    mid: int = next(m for m, topics in uut.pending_subscriptions.items() if topic in topics)

    uut.on_subscribe(mock_mqtt_client, None, mid, [suback(1)])

    assert uut.command_subscriptions() == {topic: "subscribed"}
    assert uut.commands_refused() == []


def test_unknown_subscription_answer_ignored(mock_mqtt_client: Mock) -> None:
    uut = _started(mock_mqtt_client)
    uut.on_subscribe(mock_mqtt_client, None, 999, [suback(0x87)])
    assert uut.subscriptions == {}


def test_retry_refused_subscription_until_accepted(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    uut = _started(mock_mqtt_client)
    topic: str = uut.subscribe_hass_command(mock_provider)
    uut.on_subscribe(mock_mqtt_client, None, max(uut.pending_subscriptions), [suback(0x87)])
    mock_mqtt_client.subscribe.reset_mock()

    uut.retry_refused_subscriptions()

    mock_mqtt_client.subscribe.assert_called_once_with(topic)
    assert uut.command_subscriptions() == {topic: "pending"}
    uut.on_subscribe(mock_mqtt_client, None, max(uut.pending_subscriptions), [suback(0)])
    assert uut.command_subscriptions() == {topic: "subscribed"}
    mock_mqtt_client.subscribe.reset_mock()
    uut.retry_refused_subscriptions()
    mock_mqtt_client.subscribe.assert_not_called()


def test_retry_waits_for_connection(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    uut = _started(mock_mqtt_client)
    uut.subscribe_hass_command(mock_provider)
    uut.on_subscribe(mock_mqtt_client, None, max(uut.pending_subscriptions), [suback(0x87)])
    uut.connected.clear()
    mock_mqtt_client.subscribe.reset_mock()

    uut.retry_refused_subscriptions()

    mock_mqtt_client.subscribe.assert_not_called()


def test_subscription_not_sent_stays_pending(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    uut = _started(mock_mqtt_client)
    mock_mqtt_client.subscribe.side_effect = None
    mock_mqtt_client.subscribe.return_value = (paho.mqtt.client.MQTT_ERR_NO_CONN, None)

    topic: str = uut.subscribe_hass_command(mock_provider)

    assert uut.command_subscriptions() == {topic: "pending"}
    assert uut.pending_subscriptions == {}


def test_reconnect_resubscribes_refused_topic(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    uut = _started(mock_mqtt_client)
    topic: str = uut.subscribe_hass_command(mock_provider)
    uut.on_subscribe(mock_mqtt_client, None, max(uut.pending_subscriptions), [suback(0x87)])

    uut.on_connect(mock_mqtt_client, None, Mock(), ReasonCode(PacketTypes.CONNACK, "Success"), None)

    assert uut.command_subscriptions() == {topic: "pending"}


async def test_clean_topics_reports_refused_filter(mock_mqtt_client: Mock, mock_provider: ReleaseProvider) -> None:
    uut = _started(mock_mqtt_client, node_name="cleannode")

    def refuse_hass_filter(topic: str) -> tuple[int, int]:
        mid: int = 100 + len(uut.pending_subscriptions)
        if topic == "homeassistant/update/#":
            # answered once the request is recorded, as the broker's answer arrives on the network thread
            asyncio.get_event_loop().call_soon(uut.on_subscribe, mock_mqtt_client, None, mid, [suback(0x87)])
        return paho.mqtt.client.MQTT_ERR_SUCCESS, mid

    mock_mqtt_client.subscribe.side_effect = refuse_hass_filter
    with patch.object(uut, "log") as mock_log:
        mock_log.bind.return_value = mock_log
        await uut.clean_topics(mock_provider, wait_time=1)

    warning: str = str(mock_log.warning.call_args)
    assert "homeassistant/update/#" in warning
    assert "weren't checked" in warning
    # the clean subscriptions are gone afterwards, so not reported as the instance's state
    assert uut.subscriptions == {}


def test_check_subscription_waits_for_broker(mock_mqtt_client: Mock) -> None:
    uut = _started(mock_mqtt_client)

    def answer(topic: str) -> tuple[int, int]:
        threading.Timer(0.05, uut.on_subscribe, (mock_mqtt_client, None, 7, [suback(0x87)])).start()
        return paho.mqtt.client.MQTT_ERR_SUCCESS, 7

    mock_mqtt_client.subscribe.side_effect = answer

    assert uut.check_subscription("updates2mqtt/subnode/docker", timeout=2) == "refused"
    mock_mqtt_client.unsubscribe.assert_called_once_with("updates2mqtt/subnode/docker")
    assert uut.subscriptions == {}


def test_check_subscription_times_out(mock_mqtt_client: Mock) -> None:
    uut = _started(mock_mqtt_client)
    assert uut.check_subscription("updates2mqtt/subnode/docker", timeout=0.2) == "pending"


def test_start_connection_failure_adds_settings_note(mock_mqtt_client: Mock, node_cfg: NodeConfig) -> None:
    mock_mqtt_client.connect.side_effect = OSError("connection refused")
    uut = MqttPublisher(OmegaConf.structured(MqttConfig), node_cfg, HomeAssistantConfig())

    with (
        patch.object(paho.mqtt.client.Client, "__new__", lambda *_args, **_kwargs: mock_mqtt_client),
        patch("asyncio.get_event_loop"),
        pytest.raises(OSError) as exc,
    ):
        uut.start()

    assert any("mqtt.host, mqtt.port, mqtt.user, mqtt.password and mqtt.tls_mode" in n for n in exc.value.__notes__)


async def test_execute_command_adds_command_note(mock_provider: Mock) -> None:
    uut = MqttPublisher(OmegaConf.structured(MqttConfig), NodeConfig(), HomeAssistantConfig())
    mock_provider.source_type = "unit_test"
    mock_provider.command = mock.AsyncMock(side_effect=RuntimeError("command failed"))
    seen: list[BaseException] = []

    def record_exception(*_args: object, **_kwargs: object) -> None:
        exc = sys.exc_info()[1]
        assert exc is not None
        seen.append(exc)

    logger = Mock()
    logger.bind.return_value = logger
    logger.exception.side_effect = record_exception
    uut.log = logger

    await uut.execute_command(mock_provider, "thing-1", "install", Mock(), Mock())

    assert len(seen) == 1
    assert any("install" in n and "thing-1" in n and "unit_test" in n for n in seen[0].__notes__)
