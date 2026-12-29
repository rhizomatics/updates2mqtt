import asyncio
import contextlib
import logging
import os
import platform
import signal
import sys
import tempfile
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from typing import Any

import structlog
import structlog.dev
from omegaconf import OmegaConf
from omegaconf.errors import OmegaConfBaseException

import updates2mqtt
from updates2mqtt.model import Discovery, ReleaseProvider

from .config import Config, LogConfig, PublishPolicy, UpdatePolicy, load_app_config
from .integrations.docker import DockerProvider
from .integrations.incus import IncusProvider
from .integrations.local_api import PlannedProvider
from .integrations.podman import PodmanProvider
from .mqtt import MqttPublisher
from .supply_chain import ReleaseHistory
from .update_history import AuditLog, UpdateHistory

log = structlog.get_logger()

CONF_FILE = Path("conf/config.yaml")
# kept with the config, as conf is always a mounted volume, so survives container recreation
RELEASE_HISTORY_FILE = CONF_FILE.parent / "release_history.json"
UPDATE_HISTORY_FILE = CONF_FILE.parent / "update_history.json"
AUDIT_LOG_FILE = CONF_FILE.parent / "update_audit.jsonl"
UPDATE_INTERVAL = 60 * 60 * 4
# Docker allows 10s after SIGTERM before killing, so leave time for the offline publish
SHUTDOWN_TASK_TIMEOUT = 5
EXIT_SIGTERM = 143
EXIT_SIGINT = 130

# #TODO:
#  - Set install in progress
#  - Support apt
#  - Retry on registry fetch fail
#  - Fetcher in subproc or thread
#  - Clear command message after install
#  - use git hash as alt to img ref for builds, or daily builds


class App:
    def __init__(self) -> None:
        self.startup_timestamp: str = datetime.now(UTC).isoformat()
        self.last_scan_timestamp: str | None = None
        app_config: Config | None = load_app_config(CONF_FILE)
        if app_config is None:
            log.error(f"Invalid configuration at {CONF_FILE}")
            log.error("Edit config to fix missing or invalid values and restart")
            log.error("Alternately supply correct MQTT_HOST,MQTT_USER,MQTT_PASS environment variables")
            log.error("Exiting app")
            sys.exit(1)
        self.cfg: Config = app_config
        self.self_bounce: Event = Event()

        configure_logging(self.cfg.log)
        log.debug("Logging initialized", level=self.cfg.log.level, json=self.cfg.log.json, tty=sys.stderr.isatty())

        self.publisher = MqttPublisher(self.cfg.mqtt, self.cfg.node, self.cfg.homeassistant)

        self.scanners: list[ReleaseProvider] = []
        self.scan_count: int = 0
        self.last_scan: str | None = None
        if self.cfg.docker.enabled:
            self.scanners.append(
                DockerProvider(
                    self.cfg.docker,
                    self.cfg.node,
                    packages=self.cfg.packages,
                    github_cfg=self.cfg.github,
                    self_bounce=self.self_bounce,
                    release_history=ReleaseHistory(RELEASE_HISTORY_FILE),
                    update_history=UpdateHistory(UPDATE_HISTORY_FILE),
                    audit_log=AuditLog(AUDIT_LOG_FILE),
                )
            )
        # found, but not supported yet, so only reported in the heartbeat, not scanned
        self.planned_providers: list[PlannedProvider] = self.detect_planned_providers()
        self.stopped = Event()
        self.exit_code: int = 0
        self.main_task: asyncio.Task[Any] | None = None
        self.heartbeat_loop_task: asyncio.Task[None] | None = None
        self.last_mqtt_heartbeat: float | None = None
        self.heartbeat_file_failed: bool = False
        self.heartbeat_topic = self.cfg.node.healthcheck.topic_template.format(node_name=self.cfg.node.name)

        log.info(
            "App configured",
            node=self.cfg.node.name,
            scan_interval=self.cfg.scan_interval,
            heartbeat_topic=self.heartbeat_topic,
        )

    def detect_planned_providers(self) -> list[PlannedProvider]:
        """Look for container engines not supported yet, unless disabled, by default only if Docker isn't there"""
        docker_found: bool = any(scanner.source_type == "docker" and scanner.available for scanner in self.scanners)
        found: list[PlannedProvider] = []
        candidates: list[tuple[bool | None, Callable[[], PlannedProvider]]] = [
            (self.cfg.incus.enabled, lambda: IncusProvider(self.cfg.incus, self.cfg.node)),
            (self.cfg.podman.enabled, lambda: PodmanProvider(self.cfg.podman, self.cfg.node)),
        ]
        for enabled, provider in candidates:
            if enabled is False or (enabled is None and docker_found):
                continue
            planned: PlannedProvider = provider()
            if planned.detect():
                found.append(planned)
        return found

    async def scan(self) -> None:
        session = uuid.uuid4().hex
        for scanner in self.scanners:
            slog = log.bind(source_type=scanner.source_type, session=session)
            if self.stopped.is_set():
                break
            was_available: bool = scanner.available
            slog.info("Scanning ...")
            async for discovery in scanner.scan(session):
                await self.on_discovery(discovery)
            if self.stopped.is_set():
                slog.debug("Breaking scan loop on stopped event")
                break
            if scanner.available:
                await self.publisher.clean_topics(scanner)
                self.scan_count += 1
                slog.info(f"Scan #{self.scan_count} complete")
            else:
                # nothing was discovered, so cleaning would remove every entity this provider published
                slog.info("Scan skipped, provider unavailable, keeping its published entities")
            if scanner.available != was_available and self.cfg.node.healthcheck.enabled:
                # report the change now rather than at the next heartbeat
                await self.heartbeat()
        self.last_scan_timestamp = datetime.now(UTC).isoformat()

    async def main_loop(self) -> int:
        """Run until stopped by a signal or a fatal MQTT error, returning the process exit code"""
        log.debug("Starting run loop")
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
        self.main_task = asyncio.current_task()
        self.add_signal_handlers(loop)
        try:
            await self.run_loop(loop)
        except asyncio.CancelledError:
            if not self.stopped.is_set():
                raise
            # cancelled by our own stop request, so finish normally with the exit code
            if self.main_task is not None:
                self.main_task.uncancel()
            log.info("Run loop interrupted for shutdown")
        finally:
            await self.shutdown_tasks()
            self.remove_signal_handlers(loop)
        log.debug("Exiting run loop", exit_code=self.exit_code)
        return self.exit_code

    async def run_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        # connection waits for the broker, so keep it off the event loop
        await asyncio.to_thread(self.publisher.start, loop)

        if self.cfg.node.healthcheck.enabled:
            await self.heartbeat()  # initial eager heartbeat
            log.info(
                f"Setting up heartbeat every {self.cfg.node.healthcheck.interval} seconds to topic {self.heartbeat_topic}"
            )
            self.heartbeat_loop_task = asyncio.create_task(
                repeated_call(self.heartbeat, interval=self.cfg.node.healthcheck.interval), name="heartbeat"
            )

        for scanner in self.scanners:
            await asyncio.to_thread(scanner.initialize)
            self.publisher.subscribe_hass_command(scanner)
            await self.publisher.clean_topics(scanner, initial=True)

        while not self.stopped.is_set() and self.publisher.is_available():
            await self.scan()
            if not self.stopped.is_set() and self.publisher.is_available():
                await asyncio.sleep(self.cfg.scan_interval)
            else:
                log.info("Stop requested, exiting run loop and skipping sleep")

        if not self.publisher.is_available() and not self.stopped.is_set():
            log.error("MQTT fatal connection error - check host,port,user,password in config")
            self.exit_code = 1

    def add_signal_handlers(self, loop: asyncio.AbstractEventLoop) -> None:
        for sig, exit_code in ((signal.SIGTERM, EXIT_SIGTERM), (signal.SIGINT, EXIT_SIGINT)):
            try:
                loop.add_signal_handler(sig, self.request_stop, exit_code)
            except (NotImplementedError, RuntimeError, ValueError):
                # not supported on this platform, or not the main thread
                log.debug("Unable to add signal handler for %s", sig)

    def remove_signal_handlers(self, loop: asyncio.AbstractEventLoop) -> None:
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.remove_signal_handler(sig)
            except (NotImplementedError, RuntimeError, ValueError):
                pass

    async def on_discovery(self, discovery: Discovery) -> None:
        dlog = log.bind(name=discovery.name)
        try:
            if discovery.publish_policy == PublishPolicy.HOMEASSISTANT and self.cfg.homeassistant.discovery.enabled:
                # Switch off MQTT discovery if not Home Assistant enabled
                self.publisher.publish_hass_config(discovery)
            if discovery.publish_policy == PublishPolicy.HOMEASSISTANT:
                self.publisher.publish_hass_state(discovery)
            if discovery.publish_policy in (PublishPolicy.HOMEASSISTANT, PublishPolicy.MQTT):
                self.publisher.publish_discovery(discovery)
            if (
                discovery.update_policy == UpdatePolicy.AUTO
                and discovery.can_update
                and discovery.latest_version != discovery.current_version
                and discovery.hold is not None
            ):
                # logged as info by the provider, once for each new image
                dlog.debug("Auto update held", **discovery.hold.as_dict())
            elif discovery.update_policy == UpdatePolicy.AUTO and discovery.unchecked:
                dlog.debug("Auto update waiting for the registry to be available")
            elif (
                discovery.update_policy == UpdatePolicy.AUTO
                and discovery.can_update
                and discovery.latest_version != discovery.current_version
            ):
                # TODO: review auto update, trigger by version, use update interval as throttle
                elapsed: float = (
                    time.time() - discovery.update_last_attempt if discovery.update_last_attempt is not None else -1
                )
                if elapsed == -1 or elapsed > UPDATE_INTERVAL:
                    dlog.info(
                        "Initiate auto update (last:%s, elapsed:%s, max:%s)",
                        discovery.update_last_attempt,
                        elapsed,
                        UPDATE_INTERVAL,
                    )
                    self.publisher.local_message(discovery, "install")
                else:
                    dlog.info("Skipping auto update")
        except asyncio.CancelledError:
            dlog.info("Discovery handling cancelled")
            raise
        except Exception as e:
            e.add_note(f"Discovery {discovery.name} ({discovery.source_type}) on node {discovery.node}")
            dlog.exception("Discovery handling failed")
            raise

    def request_stop(self, exit_code: int = EXIT_SIGTERM) -> None:
        """Signal handler, run on the event loop, so the run loop and tasks can wind down in order"""
        if self.self_bounce.is_set():
            exit_code = 1
            log.info("Self bouncing, overriding exit_code: %s", exit_code)
        else:
            log.info("Shutting down, exit_code: %s", exit_code)
        self.exit_code = exit_code
        if self.stopped.is_set():
            return
        self.stopped.set()
        for scanner in self.scanners:
            scanner.stop()
        if self.main_task is not None and not self.main_task.done():
            # wakes the run loop from a scan or the sleep between scans
            self.main_task.cancel()

    async def shutdown_tasks(self) -> None:
        """Cancel background tasks, e.g. heartbeat and in-flight updates, then mark the node offline"""
        tasks: list[asyncio.Task[Any]] = [*self.publisher.command_tasks]
        for scanner in self.scanners:
            tasks.extend(scanner.background_tasks)
        if self.heartbeat_loop_task is not None:
            tasks.append(self.heartbeat_loop_task)
        tasks = [t for t in tasks if not t.done()]
        log.info(f"Cancelling {len(tasks)} tasks")
        for t in tasks:
            log.debug("Cancelling task", task=t.get_name())
            t.cancel()
        pending: set[asyncio.Task[Any]] = set()
        if tasks:
            _done, pending = await asyncio.wait(tasks, timeout=SHUTDOWN_TASK_TIMEOUT)
            if pending:
                log.warning("Tasks still running at shutdown: %s", [t.get_name() for t in pending])
        # a task still running could be mid registry lookup, so leave connections for process exit
        if not pending:
            for scanner in self.scanners:
                scanner.close()
        # waits for the offline availability publish to be acknowledged
        await asyncio.to_thread(self.publisher.stop)
        log.info("Shutdown handling complete")

    async def heartbeat(self) -> None:
        """Publish the heartbeat, and record in the heartbeat file that the app is running, and if the broker got it"""
        if self.publisher.is_available():
            heartbeat_stamp: str = datetime.now(UTC).isoformat()
            log.debug("Publishing health check", heartbeat_stamp=heartbeat_stamp)
            payload: dict[str, Any] = {
                "version": updates2mqtt.version,  # pyright: ignore[reportAttributeAccessIssue]
                "node": self.cfg.node.name,
                "heartbeat_raw": time.time(),
                "heartbeat_stamp": heartbeat_stamp,
                "startup_stamp": self.startup_timestamp,
                "last_scan_stamp": self.last_scan_timestamp,
                "scan_count": self.scan_count,
                # e.g. {"docker": {"available": false, "diagnosis": "No Docker socket at ..."}}
                "providers": {
                    provider.source_type: provider.status() for provider in [*self.scanners, *self.planned_providers]
                },
                # e.g. {"updates2mqtt/nuc/docker": "refused"}, as nothing else shows commands aren't being received
                "command_subscriptions": self.publisher.command_subscriptions(),
            }
            # worker thread, as waiting for the broker's acknowledgement blocks
            if await asyncio.to_thread(self.publisher.publish_confirmed, self.heartbeat_topic, payload):
                self.last_mqtt_heartbeat = time.time()
            else:
                log.debug("Heartbeat not acknowledged by broker")
        self.write_heartbeat_file()
        # after reporting, so a refusal shows until a retry is accepted
        self.publisher.retry_refused_subscriptions()

    def write_heartbeat_file(self) -> None:
        """`<alive epoch> <mqtt acknowledged epoch> <commands subscribed>`, read by healthcheck.sh

        The acknowledged epoch is 0 if never acknowledged, and commands subscribed is 0 if the broker refused a
        command topic subscription, otherwise 1
        """
        path_name: str = self.cfg.node.healthcheck.heartbeat_file
        if not path_name or self.heartbeat_file_failed:
            # once a write has failed, don't keep trying, or logging, for the rest of this run
            return
        path = Path(path_name)
        try:
            # unpredictable temporary name, then an atomic rename, so the healthcheck never reads a partial
            # file, and a planted symlink in a shared temp dir can't redirect the write
            fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
            with os.fdopen(fd, "w") as f:
                commands_subscribed: int = 0 if self.publisher.commands_refused() else 1
                f.write(f"{int(time.time())} {int(self.last_mqtt_heartbeat or 0)} {commands_subscribed}\n")
            Path(tmp_name).replace(path)
        except OSError as e:
            log.warning(
                "Unable to write heartbeat file for healthcheck, not trying again until restart: %s", e, path=path_name
            )
            self.heartbeat_file_failed = True


def configure_logging(cfg: LogConfig, final: bool = True) -> None:
    """Set up structured and standard logging, `final` unless it will be set up again once the config is read"""
    if not cfg.json or sys.stderr.isatty():
        # Pretty printing when we run in a terminal session.
        # Automatically prints pretty tracebacks when "rich" is installed
        # Never with local variables, which can hold passwords, tokens and containers' environments
        renderers: list[Any] = [
            structlog.dev.ConsoleRenderer(
                colors=sys.stderr.isatty(),
                exception_formatter=(
                    structlog.dev.RichTracebackFormatter(show_locals=False)
                    if sys.stderr.isatty()
                    else structlog.dev.plain_traceback
                ),
            ),
        ]
    else:
        renderers = [
            structlog.processors.ExceptionRenderer(structlog.tracebacks.ExceptionDictTransformer(show_locals=False)),
            structlog.processors.JSONRenderer(),
        ]
    structlog.configure(
        cache_logger_on_first_use=final,
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, str(cfg.level))),
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="iso"),
            *renderers,
        ],
    )
    route_stdlib_logging(str(cfg.level), renderers)


def route_stdlib_logging(level: str, renderers: list[Any], logger_name: str = "updates2mqtt") -> None:
    """Render all stdlib logging the same way as structlog output, so every line has a level and timestamp

    Our own stdlib loggers, such as the OCI client, log at the configured level; third party libraries
    (httpx, docker, paho, urllib3) only at WARNING or above to keep their request chatter out.
    Without a root handler, their records fall to Python's last resort handler as bare messages.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=[
                structlog.processors.add_log_level,
                structlog.stdlib.add_logger_name,
                structlog.processors.TimeStamper(fmt="iso"),
            ],
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *renderers],
        )
    )
    configured_level: int = getattr(logging, level, logging.INFO)
    root_logger: logging.Logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(max(configured_level, logging.WARNING))
    logging.getLogger(logger_name).setLevel(configured_level)


async def repeated_call(func: Callable[..., Awaitable[Any]], interval: int = 60, *args: Any, **kwargs: Any) -> None:
    """Run a task periodically until cancelled"""
    while True:
        try:
            await func(*args, **kwargs)
        except Exception as e:
            e.add_note(f"Periodic task {getattr(func, '__name__', func)}")
            log.exception("Periodic task failed")
        await asyncio.sleep(interval)


def run() -> None:
    # as the env vars say until the config is read, so the first lines are in the same format as the rest
    with contextlib.suppress(OmegaConfBaseException):  # a wrong value is reported when the config is loaded
        configure_logging(OmegaConf.structured(LogConfig), final=False)
    log.info(f"Starting updates2mqtt v{updates2mqtt.version} on Python {platform.python_version()}")  # pyright: ignore[reportAttributeAccessIssue]
    app = App()
    exit_code: int = asyncio.run(app.main_loop(), debug=False)
    log.debug("App exited", exit_code=exit_code)
    sys.exit(exit_code)


if __name__ == "__main__":
    run()
