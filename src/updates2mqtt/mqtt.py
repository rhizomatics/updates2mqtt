import asyncio
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from threading import Event, RLock
from typing import Any, Literal, cast

import paho.mqtt.client as mqtt
import structlog
from paho.mqtt.client import MQTT_CLEAN_START_FIRST_ONLY, MQTTMessage, MQTTMessageInfo
from paho.mqtt.enums import CallbackAPIVersion, MQTTErrorCode, MQTTProtocolVersion
from paho.mqtt.properties import Properties
from paho.mqtt.reasoncodes import ReasonCode

from updates2mqtt.model import COMMAND_INSTALL, COMMAND_ROLLBACK, Discovery, ReleaseProvider, UpdateTrigger

from .config import HomeAssistantConfig, MqttConfig, NodeConfig, PublishPolicy, TlsMode
from .hass_formatter import hass_format_config, hass_format_state

log = structlog.get_logger()

MQTT_NAME = r"[A-Za-z0-9_\-\.]+"
AVAILABILITY_ONLINE = "online"  # Home Assistant default payload_available
AVAILABILITY_OFFLINE = "offline"  # Home Assistant default payload_not_available
OFFLINE_PUBLISH_TIMEOUT = 2.0
# brokers reached without leaving this host, where an unencrypted connection isn't exposed to the network
LOCAL_BROKER_HOSTS: frozenset[str] = frozenset(("localhost", "127.0.0.1", "::1"))


class SubscriptionState(StrEnum):
    """Whether the broker has accepted a subscription"""

    PENDING = "pending"
    """Requested, with no answer from the broker yet, or not sent as the connection is down"""
    SUBSCRIBED = "subscribed"
    REFUSED = "refused"
    """The broker refused it, e.g. not authorized, so nothing is received for it"""


@dataclass
class LocalMessage:
    topic: str | None = field(default=None)
    payload: str | None = field(default=None)


class MqttPublisher:
    def __init__(self, cfg: MqttConfig, node_cfg: NodeConfig, hass_cfg: HomeAssistantConfig) -> None:
        self.cfg: MqttConfig = cfg
        self.node_cfg: NodeConfig = node_cfg
        self.hass_cfg: HomeAssistantConfig = hass_cfg
        self.providers_by_topic: dict[str, ReleaseProvider] = {}
        self.providers_by_type: dict[str, ReleaseProvider] = {}
        self.event_loop: asyncio.AbstractEventLoop | None = None
        self.client: mqtt.Client | None = None
        self.fatal_failure = Event()
        self.connected = Event()
        # lets long running work, e.g. topic cleaning, finish early on shutdown
        self.stopping = Event()
        self.commands_in_progress: set[tuple[str, str]] = set()
        # strong references to running commands, as the event loop only keeps weak ones
        self.command_tasks: set[asyncio.Task[None]] = set()
        # topic filters by the mid of their subscribe request, until the broker answers, and their state after
        self.subscription_lock = RLock()
        self.pending_subscriptions: dict[int, list[str]] = {}
        self.subscriptions: dict[str, SubscriptionState] = {}
        self.log = structlog.get_logger().bind(host=cfg.host, integration="mqtt")

    def start(self, event_loop: asyncio.AbstractEventLoop | None = None) -> None:
        logger = self.log.bind(action="start")
        try:
            protocol: MQTTProtocolVersion
            if self.cfg.protocol in ("3", "3.11"):
                protocol = MQTTProtocolVersion.MQTTv311
            elif self.cfg.protocol == "3.1":
                protocol = MQTTProtocolVersion.MQTTv31
            elif self.cfg.protocol in ("5", "5.0"):
                protocol = MQTTProtocolVersion.MQTTv5
            else:
                logger.info("No valid MQTT protocol version found (%s), setting to default v3.11", self.cfg.protocol)
                protocol = MQTTProtocolVersion.MQTTv311
            logger.debug("MQTT protocol set to %r", protocol)

            self.event_loop = event_loop or asyncio.get_event_loop()
            self.client = mqtt.Client(
                callback_api_version=CallbackAPIVersion.VERSION2,
                client_id=f"updates2mqtt_{self.node_cfg.name}",
                clean_session=True if protocol != MQTTProtocolVersion.MQTTv5 else None,
                protocol=protocol,
                transport=cast(Literal["tcp", "websockets", "unix"], self.cfg.transport),
            )
            self.client.username_pw_set(self.cfg.user, password=self.cfg.password)
            # broker publishes this if the connection drops without a clean disconnect, e.g. a crash or kill
            self.client.will_set(self.availability_topic(), payload=AVAILABILITY_OFFLINE, qos=1, retain=True)

            if self.cfg.tls_mode != TlsMode.OFF:
                logger.debug("Configuring TLS, ca_certs=%s,cert_reqs=%s", self.cfg.ca_certs, self.cfg.cert_reqs)
                # https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html#paho.mqtt.client.Client.tls_set
                self.client.tls_set(
                    ca_certs=self.cfg.ca_certs or None,
                    certfile=self.cfg.client_cert or None,
                    keyfile=self.cfg.client_key or None,
                    keyfile_password=self.cfg.client_key_password or None,
                    cert_reqs=self.cfg.cert_reqs or None,
                )
                if self.cfg.tls_mode == TlsMode.INSECURE:
                    self.client.tls_insecure_set(True)
                    logger.warning(
                        "TLS set to insecure mode, broker host name will not be validated, do not use for production."
                    )
            elif self.cfg.transport != "unix" and str(self.cfg.host).lower() not in LOCAL_BROKER_HOSTS:
                logger.warning(
                    "MQTT connection is not encrypted, so the password and update commands cross the network in clear, "
                    "set tls_mode to protect them, see https://updates2mqtt.rhizomatics.org.uk/configuration/security/"
                )
            rc: MQTTErrorCode = self.client.connect(
                host=self.cfg.host,
                port=self.cfg.port,
                keepalive=self.cfg.keepalive,
                clean_start=MQTT_CLEAN_START_FIRST_ONLY,
            )
            logger.info("Client connection requested", result_code=rc)

            self.client.on_connect = self.on_connect
            self.client.on_disconnect = self.on_disconnect
            self.client.on_message = self.on_message
            self.client.on_subscribe = self.on_subscribe
            self.client.on_unsubscribe = self.on_unsubscribe

            self.client.loop_start()

            # poll so a credentials rejection ends the wait early rather than running to timeout
            deadline: float = time.monotonic() + self.cfg.connect_timeout
            while (
                not self.connected.wait(timeout=0.1) and not self.fatal_failure.is_set() and time.monotonic() < deadline
            ):
                pass
            if not self.connected.is_set() and not self.fatal_failure.is_set():
                logger.warning(
                    "Timed out waiting for broker connection, continuing anyway", timeout=self.cfg.connect_timeout
                )

            logger.debug("MQTT Publisher loop started", host=self.cfg.host, port=self.cfg.port)
        except Exception as e:
            logger.error("Failed to connect to broker", host=self.cfg.host, port=self.cfg.port, error=str(e))
            raise OSError(f"Connection Failure to {self.cfg.host}:{self.cfg.port} as {self.cfg.user} -- {e}") from e

    def stop(self) -> None:
        self.stopping.set()
        if self.client:
            if self.connected.is_set():
                # a clean disconnect doesn't trigger the will, so mark offline explicitly
                info: MQTTMessageInfo = self.publish_availability(online=False)
                try:
                    info.wait_for_publish(timeout=OFFLINE_PUBLISH_TIMEOUT)
                except Exception as e:
                    self.log.warning("Unable to confirm offline availability published: %s", e)
            self.client.disconnect()
            self.client.loop_stop()
            self.client = None
        self.connected.clear()

    def availability_topic(self) -> str:
        return f"{self.cfg.topic_root}/{self.node_cfg.name}/availability"

    def publish_availability(self, online: bool) -> MQTTMessageInfo:
        """Retained plain string payload, as expected by Home Assistant availability_topic"""
        if self.client is None:
            raise ValueError("No MQTT client")
        payload: str = AVAILABILITY_ONLINE if online else AVAILABILITY_OFFLINE
        self.log.debug("Publishing availability %s to %s", payload, self.availability_topic())
        return self.client.publish(self.availability_topic(), payload=payload, qos=1, retain=True)

    def is_available(self) -> bool:
        return self.client is not None and not self.fatal_failure.is_set()

    def on_connect(
        self, _client: mqtt.Client, _userdata: Any, _flags: mqtt.ConnectFlags, rc: ReasonCode, _props: Properties | None
    ) -> None:
        if not self.client or self.fatal_failure.is_set():
            self.log.warning("No client, check if started and authorized")
            return
        if str(rc) == "Not authorized":
            self.fatal_failure.set()
            log.error("Invalid MQTT credentials", result_code=rc)
            return
        if rc != 0:
            self.log.warning("Connection failed to broker", result_code=rc)
        else:
            self.log.debug("Connected successfully to MQTT broker")
            self.connected.set()
            self.publish_availability(online=True)
            for topic, provider in self.providers_by_topic.items():
                self.log.debug("(Re)subscribing", topic=topic, provider=provider.source_type)
                self.subscribe(topic)

    def on_disconnect(
        self,
        _client: mqtt.Client,
        _userdata: Any,
        _disconnect_flags: mqtt.DisconnectFlags,
        rc: ReasonCode,
        _props: Properties | None,
    ) -> None:
        self.connected.clear()
        if rc == 0:
            self.log.debug("Disconnected from broker", result_code=rc)
        elif any(provider.updating for provider in self.providers_by_type.values()):
            # expected when the update being applied recreates the broker container, reconnects automatically
            self.log.info("Disconnected from broker during update, will reconnect", result_code=rc)
        else:
            self.log.warning("Disconnect failure from broker", result_code=rc)

    async def clean_topics(
        self, provider: ReleaseProvider, wait_time: int = 5, max_time: int = 120, initial: bool = False
    ) -> None:
        """Remove stale retained topics for this node, reading them through the main connection

        A second connection under the same MQTT username would take over the main session on brokers set to use the
        username as the client id, such as EMQX with `use_username_as_clientid`, so cleaning shares the main client,
        with per-topic callbacks so retained messages don't reach the command handler
        """
        logger = self.log.bind(action="clean")
        client: mqtt.Client | None = self.client
        if self.fatal_failure.is_set() or client is None:
            return
        if not self.connected.is_set():
            logger.info("Not connected to broker, clean cycle skipped")
            return

        results: dict[str, Any] = {
            "cleaned": 0,
            "matched": 0,
            "discovered": 0,
            "ignored": 0,
            "last_timestamp": time.time(),
        }
        # below the command topic, so commands arriving while cleaning still reach on_message
        filters: list[str] = [
            f"{self.hass_cfg.discovery.prefix}/update/#",
            f"{self.cfg.topic_root}/{self.node_cfg.name}/{provider.source_type}/+/#",
        ]
        handler: Callable[[mqtt.Client, Any, mqtt.MQTTMessage], None] = self.cleanup_handler(
            provider, initial, results, logger
        )
        try:
            logger.info("Starting clean cycle, wait time: %s, max time: %s, initial: %s", wait_time, max_time, initial)
            cutoff_time: float = time.time() + max_time
            for topic_filter in filters:
                client.message_callback_add(topic_filter, handler)
            for topic_filter in filters:
                # no MQTT v5 noLocal, as brokers such as EMQX apply it to retained messages by their original
                # publisher's client id, which is this client's own id across restarts, so it would hide every
                # topic to be cleaned; echoes of our own deletes are empty, and skipped by the handler
                self.subscribe(topic_filter)

            while (
                time.time() - results["last_timestamp"] <= wait_time
                and time.time() <= cutoff_time
                and not self.stopping.is_set()
            ):
                await asyncio.sleep(0.5)

            refused: list[str] = [f for f in filters if self.subscriptions.get(f) == SubscriptionState.REFUSED]
            if refused:
                logger.warning(
                    "Broker refused clean subscriptions, so their topics weren't checked, and nothing was removed: %s",
                    ", ".join(refused),
                )
            logger.info(
                f"Cleaned - discovered:{results['discovered']}, matched:{results['matched']}, cleaned:{results['cleaned']}, "
                f"ignored:{results['ignored']}"
            )
        except Exception:
            logger.exception("Cleaning topics of stale entries failed")
        finally:
            for topic_filter in filters:
                try:
                    if self.client is client:
                        client.unsubscribe(topic_filter)
                    client.message_callback_remove(topic_filter)
                    with self.subscription_lock:
                        self.subscriptions.pop(topic_filter, None)
                except Exception as e:
                    logger.debug("Unable to remove clean subscription %s: %s", topic_filter, e)

    def cleanup_handler(
        self, provider: ReleaseProvider, initial: bool, results: dict[str, Any], logger: Any
    ) -> Callable[[mqtt.Client, Any, mqtt.MQTTMessage], None]:
        """Callback for retained messages seen while cleaning, run on the MQTT network thread"""

        def cleanup(client: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
            if not msg.payload:
                # an already deleted topic, including the echo of our own deletes, so nothing to clean
                return
            discovery: Discovery | None = None
            if msg.topic.startswith(
                f"{self.hass_cfg.discovery.prefix}/update/{self.node_cfg.name}_{provider.source_type}_"
            ):
                discovery = self.reverse_config_topic(msg.topic, provider.source_type)
            elif msg.topic.startswith(
                f"{self.cfg.topic_root}/{self.node_cfg.name}/{provider.source_type}/"
            ) and msg.topic.endswith("/state"):
                discovery = self.reverse_state_topic(msg.topic, provider.source_type)
            elif msg.topic.startswith(f"{self.cfg.topic_root}/{self.node_cfg.name}/{provider.source_type}/"):
                discovery = self.reverse_general_topic(msg.topic, provider.source_type)
            else:
                # e.g. other integrations' update entities, as the subscription can't be narrower
                results["ignored"] += 1
                return
            results["discovered"] += 1
            if not initial and discovery is None:
                logger.debug("Removing unknown discovery", topic=msg.topic)
                client.publish(msg.topic, "", retain=True)
                results["cleaned"] += 1
            elif discovery is not None:
                results["matched"] += 1

            try:
                payload = json.loads(msg.payload)
                update_section = payload.get("update") if isinstance(payload.get("update"), dict) else None
                lingering_in_progress = payload.get("in_progress") or (
                    update_section and update_section.get("in_progress")
                )
                if lingering_in_progress and initial:
                    logger.info("Clearing lingering in-progress state at %s", msg.topic)
                    payload["in_progress"] = False
                    if update_section is not None:
                        update_section["in_progress"] = False
                    client.publish(msg.topic, json.dumps(payload), retain=True)
                    results["cleaned"] += 1
                elif (
                    initial
                    and msg.topic.endswith("/state")
                    and (payload.get("installed_version") is None or payload.get("latest_version") is None)
                ):
                    # Stale/incomplete state message (e.g. from an older schema) leaves HA showing
                    # "unknown" forever, since it has nothing to compare against. Clear it so the
                    # upcoming scan can publish a complete replacement.
                    logger.info("Clearing stale incomplete state at %s", msg.topic)
                    client.publish(msg.topic, "", retain=True)
                    results["cleaned"] += 1
            except Exception as e:
                logger.warning("Invalid payload at %s: %s", msg.topic, e)
                client.publish(msg.topic, "", retain=True)
                results["cleaned"] += 1

            results["last_timestamp"] = time.time()

        return cleanup

    def safe_json_decode(self, jsonish: str | bytes | None) -> Any:
        if jsonish is None:
            return {}
        try:
            return json.loads(jsonish)
        except Exception:
            log.exception("JSON decode fail (%s)", jsonish)
        try:
            return json.loads(jsonish[1:-1])
        except Exception:
            log.exception("JSON decode fail (%s)", jsonish[1:-1])
        return {}

    def validate_command(self, msg: MQTTMessage | LocalMessage) -> tuple[ReleaseProvider, str, str] | None:

        logger = self.log.bind(topic=msg.topic, payload=msg.payload)
        comp_name: str | None = None
        command: str | None = None
        try:
            logger.info("Command received for %s", msg.topic)
            source_type: str | None = None

            payload: str | None = None
            if isinstance(msg.payload, bytes):
                payload = msg.payload.decode("utf-8")
            elif isinstance(msg.payload, str):
                payload = msg.payload
            parts: list[str] = payload.split("|") if payload else []
            if len(parts) not in (3, 4):
                logger.warning(
                    "Invalid command format, expecting `source_type|comp_name|command` with an optional `|digest`"
                )
                return None
            source_type, comp_name, command = parts[:3]
            # optional, so a script or automation can say which release it means to install
            expected_digest: str | None = parts[3] if len(parts) == 4 else None
            logger.debug("Validating %s:%s:%s", source_type, comp_name, command)

            provider: ReleaseProvider | None = self.providers_by_topic.get(msg.topic) if msg.topic else None

            if not provider:
                logger.warning("Unexpected provider type %s", msg.topic)
                return None
            if source_type is None or provider.source_type != source_type:
                logger.warning("Unexpected source type %s", source_type)
                return None
            if command not in (COMMAND_INSTALL, COMMAND_ROLLBACK):
                logger.warning("Unknown command: %s", command)
                return None
            if not comp_name:
                logger.warning("Missing comp_name in command message: %s", msg.payload)
                return None
            if expected_digest is not None:
                discovery: Discovery | None = provider.resolve(comp_name)
                found_digest: str | None = discovery.command_digest(command) if discovery else None
                if not expected_digest or found_digest != expected_digest:
                    logger.warning(
                        "Command is for digest %s, but the latest scan found %s, ignored",
                        expected_digest,
                        found_digest,
                    )
                    return None

            in_progress_key: tuple[str, str] = (source_type, comp_name)
            if in_progress_key in self.commands_in_progress:
                logger.warning("Ignoring duplicate %s command for %s, already in progress", command, comp_name)
            else:
                self.commands_in_progress.add(in_progress_key)
                return (provider, comp_name, command)
        except Exception:
            logger.error("Unexpected error validating command")
        return None

    async def execute_command(
        self,
        provider: ReleaseProvider,
        comp_name: str,
        command: str,
        on_update_start: Callable[[Discovery], None],
        on_update_end: Callable[[Discovery], None],
        trigger: UpdateTrigger = UpdateTrigger.COMMAND,
    ) -> None:
        # TODO: defer handling of commands where repository is throttled
        logger = self.log.bind(source_type=provider.source_type, comp_name=comp_name, command=command)
        try:
            logger.info("Execution starting for %s %s", command, comp_name)

            in_progress_key: tuple[str, str] = (provider.source_type, comp_name)
            logger.info(
                "Passing %s command to %s scanner for %s",
                command,
                provider.source_type,
                comp_name,
            )
            try:
                updated: bool = await provider.command(
                    comp_name, command, on_update_start, on_update_end, trigger=trigger
                )
                discovery = provider.resolve(comp_name)
                if updated and discovery:
                    if discovery.publish_policy == PublishPolicy.HOMEASSISTANT and self.hass_cfg.discovery.enabled:
                        self.publish_hass_config(discovery)
                    if discovery.publish_policy in (PublishPolicy.HOMEASSISTANT, PublishPolicy.MQTT):
                        self.publish_discovery(discovery)
                    if discovery and discovery.publish_policy == PublishPolicy.HOMEASSISTANT:
                        self.publish_hass_state(discovery)
                else:
                    logger.debug("No change to republish after execution")
            finally:
                if in_progress_key in self.commands_in_progress:
                    self.commands_in_progress.discard(in_progress_key)
            logger.info("Execution ended")
        except Exception:
            logger.exception("Execution failed")

    def local_message(self, discovery: Discovery, command: str) -> None:
        """Simulate an incoming MQTT message for local commands"""
        msg = LocalMessage(
            topic=self.command_topic(discovery.provider), payload=f"{discovery.source_type}|{discovery.name}|{command}"
        )
        self.handle_message(msg)

    def subscribe(self, topic: str) -> int | None:
        """Subscribe, tracking the request so the broker's answer can be matched back to the topic, see #238"""
        client: mqtt.Client | None = self.client
        if client is None:
            return None
        with self.subscription_lock:
            # held until the mid is recorded, so the broker's answer can't arrive first. paho calls on_subscribe
            # holding only its in-callback mutex, which subscribe doesn't wait for while the loop thread runs
            result, mid = client.subscribe(topic)
            self.subscriptions[topic] = SubscriptionState.PENDING
            if result != MQTTErrorCode.MQTT_ERR_SUCCESS or mid is None:
                # e.g. not connected, when on_connect subscribes again
                self.log.info("Subscription not sent, will retry: %s", mqtt.error_string(result), topic=topic)
                return None
            self.pending_subscriptions[mid] = [topic]
        return mid

    def on_subscribe(
        self,
        _client: mqtt.Client,
        userdata: Any,
        mid: int,
        reason_code_list: list[ReasonCode],
        properties: Properties | None = None,
    ) -> None:
        self.log.debug(
            "on_subscribe, userdata=%s, mid=%s, reasons=%s, properties=%s", userdata, mid, reason_code_list, properties
        )
        with self.subscription_lock:
            topics: list[str] = self.pending_subscriptions.pop(mid, [])
            for i, reason in enumerate(reason_code_list):
                topic: str | None = topics[i] if i < len(topics) else None
                if reason.is_failure:
                    if topic in self.providers_by_topic:
                        self.log.error(
                            "Broker refused the command topic subscription, so update commands from Home Assistant "
                            "won't be received, check the broker's authorization rules for this user. Retried at each "
                            "heartbeat",
                            topic=topic,
                            reason=str(reason),
                        )
                    else:
                        self.log.warning("Broker refused subscription", topic=topic, reason=str(reason))
                elif topic is not None and self.subscriptions.get(topic) == SubscriptionState.REFUSED:
                    self.log.info("Broker accepted subscription, after refusing it before", topic=topic)
                if topic is not None and topic in self.subscriptions:
                    self.subscriptions[topic] = (
                        SubscriptionState.REFUSED if reason.is_failure else SubscriptionState.SUBSCRIBED
                    )

    def command_subscriptions(self) -> dict[str, str]:
        """State of each command topic subscription, by topic"""
        with self.subscription_lock:
            return {
                topic: str(self.subscriptions.get(topic, SubscriptionState.PENDING))
                for topic in self.providers_by_topic
            }

    def commands_refused(self) -> list[str]:
        """Command topics the broker refused to subscribe to"""
        return [t for t, state in self.command_subscriptions().items() if state == SubscriptionState.REFUSED]

    def retry_refused_subscriptions(self) -> None:
        """Subscribe again to refused command topics, as the broker's rules may have been fixed since"""
        if not self.connected.is_set():
            return
        for topic in self.commands_refused():
            self.log.info("Retrying refused command topic subscription", topic=topic)
            self.subscribe(topic)

    def check_subscription(self, topic: str, timeout: float = 5.0) -> SubscriptionState:
        """Subscribe and wait for the broker's answer, then unsubscribe, for `u2m-cli mqtt=check`"""
        if self.subscribe(topic) is None:
            return SubscriptionState.PENDING
        deadline: float = time.monotonic() + timeout
        while self.subscriptions.get(topic) == SubscriptionState.PENDING and time.monotonic() < deadline:
            time.sleep(0.1)
        state: SubscriptionState = self.subscriptions.get(topic, SubscriptionState.PENDING)
        if self.client is not None:
            self.client.unsubscribe(topic)
        with self.subscription_lock:
            self.subscriptions.pop(topic, None)
        return state

    def on_unsubscribe(
        self,
        _client: mqtt.Client,
        userdata: Any,
        mid: int,
        reason_code_list: list[ReasonCode],
        properties: Properties | None = None,
    ) -> None:
        self.log.debug(
            "on_unsubscribe, userdata=%s, mid=%s, reasons=%s, properties=%s",
            userdata,
            mid,
            reason_code_list,
            properties,
        )

    def on_message(self, _client: mqtt.Client, _userdata: Any, msg: mqtt.MQTTMessage) -> None:
        """Callback for incoming MQTT messages"""
        if msg.retain and msg.topic in self.providers_by_topic:
            # a retained command would be delivered again on every reconnect and restart, repeating the install
            self.log.warning("Ignoring retained command on %s, commands must not be published with retain", msg.topic)
        elif msg.topic in self.providers_by_topic:
            self.handle_message(msg)
        else:
            # apparently the root non-wildcard sub sometimes brings in child topics
            self.log.debug("Unhandled message #%s on %s:%s", msg.mid, msg.topic, msg.payload)

    def handle_message(self, msg: mqtt.MQTTMessage | LocalMessage) -> None:
        def update_start(discovery: Discovery) -> None:
            self.log.debug("on_update_start: %s", topic=msg.topic)
            if discovery.publish_policy == PublishPolicy.HOMEASSISTANT:
                self.publish_hass_state(discovery, in_progress=True)
            if discovery.publish_policy in (PublishPolicy.HOMEASSISTANT, PublishPolicy.MQTT):
                self.publish_discovery(discovery, in_progress=True)

        def update_end(discovery: Discovery) -> None:
            self.log.debug("on_update_end: %s", topic=msg.topic)
            if discovery.publish_policy == PublishPolicy.HOMEASSISTANT:
                self.publish_hass_state(discovery, in_progress=False)
            if discovery.publish_policy in (PublishPolicy.HOMEASSISTANT, PublishPolicy.MQTT):
                self.publish_discovery(discovery, in_progress=False)

        # only the Auto update policy sends local messages
        trigger: UpdateTrigger = UpdateTrigger.AUTO if isinstance(msg, LocalMessage) else UpdateTrigger.COMMAND
        #  TODO: fix double publish on callback and in command exec
        if self.event_loop is not None:
            self.log.debug("Executing command topic", topic=msg.topic)
            parsed: tuple[ReleaseProvider, str, str] | None = self.validate_command(msg=msg)
            if parsed is not None:
                provider, comp_name, command = parsed

                def spawn() -> None:
                    task: asyncio.Task[None] = asyncio.create_task(
                        self.execute_command(
                            provider=provider,
                            comp_name=comp_name,
                            command=command,
                            on_update_start=update_start,
                            on_update_end=update_end,
                            trigger=trigger,
                        ),
                        name=f"command:{provider.source_type}:{comp_name}",
                    )
                    self.command_tasks.add(task)
                    task.add_done_callback(self.command_tasks.discard)

                # called from the paho network thread for MQTT messages, so hand over to the event loop
                self.event_loop.call_soon_threadsafe(spawn)
        else:
            self.log.error("No event loop to handle message", topic=msg.topic)

    def config_topic(self, discovery: Discovery) -> str:
        prefix = self.hass_cfg.discovery.prefix
        return f"{prefix}/update/{self.node_cfg.name}_{discovery.source_type}_{discovery.name}/update/config"

    def reverse_config_topic(self, topic: str, source_type: str) -> Discovery | None:
        match = re.fullmatch(
            f"{self.hass_cfg.discovery.prefix}/update/{self.node_cfg.name}_{source_type}_({MQTT_NAME})/update/config",
            topic,
        )
        if match and len(match.groups()) == 1:
            discovery_name: str = match.group(1)
            if (
                source_type in self.providers_by_type
                and discovery_name in self.providers_by_type[source_type].discoveries
            ):
                return self.providers_by_type[source_type].discoveries[discovery_name]

        self.log.debug("MQTT CONFIG no match for %s", topic)
        return None

    def state_topic(self, discovery: Discovery) -> str:
        return f"{self.cfg.topic_root}/{self.node_cfg.name}/{discovery.source_type}/{discovery.name}/state"

    def reverse_state_topic(self, topic: str, source_type: str) -> Discovery | None:
        match = re.fullmatch(
            f"{self.cfg.topic_root}/{self.node_cfg.name}/{source_type}/({MQTT_NAME})/state",
            topic,
        )
        if match and len(match.groups()) == 1:
            discovery_name: str = match.group(1)
            if discovery_name in self.providers_by_type[source_type].discoveries:
                return self.providers_by_type[source_type].discoveries[discovery_name]

        self.log.debug("MQTT STATE no match for %s", topic)
        return None

    def general_topic(self, discovery: Discovery) -> str:
        return f"{self.cfg.topic_root}/{self.node_cfg.name}/{discovery.source_type}/{discovery.name}"

    def reverse_general_topic(self, topic: str, source_type: str) -> Discovery | None:
        match = re.fullmatch(f"{self.cfg.topic_root}/{self.node_cfg.name}/{source_type}/({MQTT_NAME})", topic)
        if match and len(match.groups()) == 1:
            discovery_name: str = match.group(1)
            if discovery_name in self.providers_by_type[source_type].discoveries:
                return self.providers_by_type[source_type].discoveries[discovery_name]

        self.log.debug("MQTT ATTR no match for %s", topic)
        return None

    def command_topic(self, provider: ReleaseProvider) -> str:
        return f"{self.cfg.topic_root}/{self.node_cfg.name}/{provider.source_type}"

    def publish_discovery(self, discovery: Discovery, in_progress: bool = False) -> None:
        """Comprehensive, non Home Assistant specific, base publication"""
        if discovery.publish_policy not in (PublishPolicy.HOMEASSISTANT, PublishPolicy.MQTT):
            return
        self.log.debug("Discovery publish: %s", discovery)
        payload: dict[str, Any] = discovery.as_dict()
        payload["update"]["in_progress"] = in_progress
        if payload.get("release", {}).get("summary") and self.hass_cfg.release_summary_max_size:
            payload["release"]["summary"] = payload["release"]["summary"][: self.hass_cfg.release_summary_max_size]
        self.publish(self.general_topic(discovery), payload)

    def publish_hass_state(self, discovery: Discovery, in_progress: bool = False) -> None:
        if discovery.publish_policy != PublishPolicy.HOMEASSISTANT:
            return
        self.log.debug("HASS State update, in progress: %s, discovery: %s", in_progress, discovery)
        self.publish(
            self.state_topic(discovery),
            hass_format_state(
                discovery, in_progress=in_progress, release_summary_max_size=self.hass_cfg.release_summary_max_size
            ),
        )

    def publish_hass_config(self, discovery: Discovery) -> None:
        if discovery.publish_policy != PublishPolicy.HOMEASSISTANT:
            return
        object_id = f"{discovery.source_type}_{self.node_cfg.name}_{discovery.name}"
        self.log.debug("HASS Config: %s", object_id)

        self.publish(
            self.config_topic(discovery),
            hass_format_config(
                discovery=discovery,
                object_id=object_id,
                area=self.hass_cfg.area,
                state_topic=self.state_topic(discovery),
                attrs_topic=self.general_topic(discovery) if self.hass_cfg.extra_attributes else None,
                command_topic=self.command_topic(discovery.provider),
                force_command_topic=self.hass_cfg.force_command_topic,
                device_creation=self.hass_cfg.device_creation,
                availability_topic=self.availability_topic(),
            ),
        )

    def subscribe_hass_command(self, provider: ReleaseProvider) -> str:
        topic = self.command_topic(provider)
        if topic in self.providers_by_topic or self.client is None:
            self.log.debug("Skipping subscription", topic=topic)
        else:
            self.log.info("Handler subscribing", topic=topic)
            self.providers_by_topic[topic] = provider
            self.providers_by_type[provider.source_type] = provider
            self.subscribe(topic)
        return topic

    def loop_once(self) -> None:
        if self.client:
            self.client.loop()

    def publish_confirmed(self, topic: str, payload: dict[str, Any], timeout: float = 10.0) -> bool:
        """Publish at QoS 1 and wait for the broker to acknowledge it, so a True proves the connection works"""
        if not self.client:
            return False
        info: MQTTMessageInfo = self.client.publish(topic, payload=json.dumps(payload), qos=1, retain=True)
        if info.rc != MQTTErrorCode.MQTT_ERR_SUCCESS:
            self.log.debug("Confirmed publish to %s not sent, rc: %s", topic, info.rc)
            return False
        try:
            info.wait_for_publish(timeout=timeout)
        except (RuntimeError, ValueError) as e:
            self.log.debug("Confirmed publish to %s not acknowledged: %s", topic, e)
            return False
        return info.is_published()

    def publish(self, topic: str, payload: dict[str, Any], qos: int = 1, retain: bool = True) -> None:
        if self.client:
            info: MQTTMessageInfo = self.client.publish(topic, payload=json.dumps(payload), qos=qos, retain=retain)
            if info.rc == MQTTErrorCode.MQTT_ERR_SUCCESS:
                self.log.debug(
                    "Publish to %s, mid: %s, published: %s, qos: %s, rc: %s",
                    topic,
                    info.mid,
                    info.is_published(),
                    qos,
                    info.rc,
                )
            elif info.rc == MQTTErrorCode.MQTT_ERR_NO_CONN and qos > 0:
                self.log.debug(
                    "Not currently connected, queued for delivery on reconnect: %s, mid: %s, qos: %s",
                    topic,
                    info.mid,
                    qos,
                )
            else:
                self.log.warning("Problem publishing to %s, mid: %s, qos: %s, rc: %s", topic, info.mid, qos, info.rc)
        else:
            self.log.debug("No client to publish at %s", topic)
