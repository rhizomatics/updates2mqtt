# python
import asyncio
import json
import logging
import os
import re
import secrets
import signal
import sys
import time
from collections.abc import AsyncGenerator
from pathlib import Path
from unittest.mock import ANY, AsyncMock, Mock, PropertyMock, call, patch

import pytest

from updates2mqtt.app import EXIT_SIGTERM, App, repeated_call, run
from updates2mqtt.model import Discovery


async def test_scan(
    app_with_mocked_external_dependencies: App,
    mock_discoveries: list[Discovery],
    mock_discovery_generator: AsyncGenerator[Discovery],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uut: App = app_with_mocked_external_dependencies
    monkeypatch.setattr(uut.scanners[0], "scan", mock_discovery_generator)
    await uut.scan()
    uut.publisher.clean_topics.assert_has_calls(  # type: ignore[attr-defined]
        [call(uut.scanners[0])]
    )
    uut.publisher.publish_hass_state.assert_has_calls([call(d) for d in mock_discoveries])  # type: ignore[attr-defined]


async def test_main_loop(
    app_with_mocked_external_dependencies: App,
    mock_discovery_generator: AsyncGenerator[Discovery],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uut: App = app_with_mocked_external_dependencies
    monkeypatch.setattr(uut.scanners[0], "scan", mock_discovery_generator)
    start_time = time.time()
    monkeypatch.setattr(uut.publisher, "is_available", lambda: time.time() > start_time + 3)

    # MQTT unavailable ends the loop as a fatal error
    assert await uut.main_loop() == 1
    uut.publisher.assert_has_calls(  # type: ignore[attr-defined]
        [
            call.start(ANY),
            call.subscribe_hass_command(uut.scanners[0]),
            call.clean_topics(uut.scanners[0], initial=True),
            call.stop(),
        ]
    )  # pyright: ignore[reportAttributeAccessIssue]


async def test_main_loop_stop_wakes_sleep_between_scans(
    app_with_mocked_external_dependencies: App,
    mock_discovery_generator: AsyncGenerator[Discovery],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uut: App = app_with_mocked_external_dependencies
    uut.cfg.scan_interval = 3600
    monkeypatch.setattr(uut.scanners[0], "scan", mock_discovery_generator)
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]

    running = asyncio.create_task(uut.main_loop())
    await asyncio.sleep(0.2)
    uut.request_stop()
    assert await asyncio.wait_for(running, timeout=5) == EXIT_SIGTERM
    assert uut.stopped.is_set()
    uut.scanners[0].stop.assert_called_once()  # type: ignore[attr-defined]
    uut.publisher.stop.assert_called_once()  # type: ignore[attr-defined]


async def test_main_loop_stops_on_sigterm(
    app_with_mocked_external_dependencies: App,
    mock_discovery_generator: AsyncGenerator[Discovery],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uut: App = app_with_mocked_external_dependencies
    uut.cfg.scan_interval = 3600
    monkeypatch.setattr(uut.scanners[0], "scan", mock_discovery_generator)
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]

    running = asyncio.create_task(uut.main_loop())
    await asyncio.sleep(0.2)
    os.kill(os.getpid(), signal.SIGTERM)
    assert await asyncio.wait_for(running, timeout=5) == EXIT_SIGTERM
    # handlers removed again, so later signals get default handling
    assert not asyncio.get_running_loop().remove_signal_handler(signal.SIGTERM)


async def test_shutdown_tasks_cancels_background_work(app_with_mocked_external_dependencies: App) -> None:
    uut: App = app_with_mocked_external_dependencies
    command = asyncio.create_task(asyncio.sleep(3600))
    uut.publisher.command_tasks.add(command)
    background = asyncio.create_task(asyncio.sleep(3600))
    uut.scanners[0].background_tasks.add(background)
    unrelated = asyncio.create_task(asyncio.sleep(3600))
    await uut.shutdown_tasks()
    assert command.cancelled()
    assert background.cancelled()
    # only tasks the app owns are cancelled
    assert not unrelated.done()
    unrelated.cancel()
    uut.publisher.stop.assert_called_once()  # type: ignore[attr-defined]
    # with nothing left running, connections can be closed
    uut.scanners[0].close.assert_called_once()  # type: ignore[attr-defined]


def test_run_exits_with_main_loop_code(monkeypatch: pytest.MonkeyPatch) -> None:

    class DummyApp:
        async def main_loop(self) -> int:
            return 143

    monkeypatch.setattr("updates2mqtt.app.App", DummyApp)
    with pytest.raises(SystemExit) as exc_info:
        run()
    assert exc_info.value.code == 143


async def test_repeated_call_survives_errors_and_cancels() -> None:
    calls: int = 0

    async def flaky() -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("boom")

    task = asyncio.create_task(repeated_call(flaky, interval=0))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls > 1


# === on_discovery policy branches ===


async def test_on_discovery_mqtt_policy(
    app_with_mocked_external_dependencies: App,
    mock_discoveries: list[Discovery],
) -> None:
    """MQTT publish policy skips hass-specific publishes but calls publish_discovery."""
    from updates2mqtt.config import PublishPolicy

    uut = app_with_mocked_external_dependencies
    discovery = mock_discoveries[0]
    discovery.publish_policy = PublishPolicy.MQTT

    await uut.on_discovery(discovery)

    uut.publisher.publish_hass_config.assert_not_called()  # type: ignore[attr-defined]
    uut.publisher.publish_hass_state.assert_not_called()  # type: ignore[attr-defined]
    uut.publisher.publish_discovery.assert_called_once_with(discovery)  # type: ignore[attr-defined]


def _auto_update_discovery(update_last_attempt: float | None) -> Mock:
    """Build a mock Discovery configured for AUTO update testing."""
    from updates2mqtt.config import PublishPolicy, UpdatePolicy

    disc = Mock(spec=Discovery)
    disc.name = "testpkg"
    disc.publish_policy = PublishPolicy.HOMEASSISTANT
    disc.update_policy = UpdatePolicy.AUTO
    type(disc).can_update = PropertyMock(return_value=True)
    disc.latest_version = "2.0.0"
    disc.current_version = "1.0.0"
    disc.hold = None
    disc.unchecked = False
    disc.update_last_attempt = update_last_attempt
    return disc


async def test_on_discovery_auto_update_triggered(
    app_with_mocked_external_dependencies: App,
) -> None:
    """AUTO update policy with a version diff and no prior attempt triggers local_message."""
    uut = app_with_mocked_external_dependencies
    discovery = _auto_update_discovery(update_last_attempt=None)

    await uut.on_discovery(discovery)

    uut.publisher.local_message.assert_called_once_with(discovery, "install")  # type: ignore[attr-defined]


async def test_on_discovery_auto_update_held(app_with_mocked_external_dependencies: App) -> None:
    """AUTO update waits while held, though still published"""
    from updates2mqtt.supply_chain import Hold, HoldReason

    uut = app_with_mocked_external_dependencies
    discovery = _auto_update_discovery(update_last_attempt=None)
    discovery.hold = Hold(HoldReason.COOLDOWN)

    await uut.on_discovery(discovery)

    uut.publisher.local_message.assert_not_called()  # type: ignore[attr-defined]
    uut.publisher.publish_discovery.assert_called_once_with(discovery)  # type: ignore[attr-defined]


async def test_on_discovery_auto_update_skipped_when_recent(
    app_with_mocked_external_dependencies: App,
) -> None:
    """AUTO update skips install when last attempt was recent (< UPDATE_INTERVAL)."""
    uut = app_with_mocked_external_dependencies
    discovery = _auto_update_discovery(update_last_attempt=time.time())

    await uut.on_discovery(discovery)

    uut.publisher.local_message.assert_not_called()  # type: ignore[attr-defined]


# === heartbeat ===


def read_heartbeat_file(app: App) -> tuple[int, int, int]:
    alive, mqtt_acked, commands_subscribed = Path(app.cfg.node.healthcheck.heartbeat_file).read_text().split()
    return int(alive), int(mqtt_acked), int(commands_subscribed)


async def test_heartbeat_publishes_and_records_acknowledgement(
    app_with_mocked_external_dependencies: App,
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]
    uut.publisher.publish_confirmed.return_value = True  # type: ignore[attr-defined]

    await uut.heartbeat()

    uut.publisher.publish_confirmed.assert_called_once()  # type: ignore[attr-defined]
    topic, payload = uut.publisher.publish_confirmed.call_args.args  # type: ignore[attr-defined]
    assert topic == uut.heartbeat_topic
    assert "heartbeat_raw" in payload
    alive, mqtt_acked, _commands = read_heartbeat_file(uut)
    assert alive == pytest.approx(time.time(), abs=5)
    assert mqtt_acked == pytest.approx(time.time(), abs=5)


async def test_heartbeat_unacknowledged_keeps_last_acknowledgement(
    app_with_mocked_external_dependencies: App,
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]
    uut.publisher.publish_confirmed.return_value = False  # type: ignore[attr-defined]
    uut.last_mqtt_heartbeat = 1000.0

    await uut.heartbeat()

    alive, mqtt_acked, _commands = read_heartbeat_file(uut)
    assert alive == pytest.approx(time.time(), abs=5)
    assert mqtt_acked == 1000  # so the healthcheck sees the broker connection going stale


async def test_heartbeat_still_marks_alive_when_publisher_unavailable(
    app_with_mocked_external_dependencies: App,
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = False  # type: ignore[attr-defined]

    await uut.heartbeat()

    uut.publisher.publish_confirmed.assert_not_called()  # type: ignore[attr-defined]
    assert read_heartbeat_file(uut)[1] == 0  # never acknowledged


async def test_heartbeat_file_failure_logged_once_then_not_retried(
    app_with_mocked_external_dependencies: App, tmp_path: Path
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = False  # type: ignore[attr-defined]
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("")
    uut.cfg.node.healthcheck.heartbeat_file = str(blocker / "updates2mqtt.heartbeat")

    with (
        patch("updates2mqtt.app.log") as mock_log,
        patch("updates2mqtt.app.tempfile.mkstemp", side_effect=OSError("read-only file system")) as mkstemp,
    ):
        await uut.heartbeat()
        await uut.heartbeat()
        await uut.heartbeat()

    assert mock_log.warning.call_count == 1
    assert mkstemp.call_count == 1  # not retried for the rest of the run
    assert uut.heartbeat_file_failed


async def test_heartbeat_file_leaves_no_temporary_files(app_with_mocked_external_dependencies: App) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = False  # type: ignore[attr-defined]
    await uut.heartbeat()
    await uut.heartbeat()
    heartbeat_file = Path(uut.cfg.node.healthcheck.heartbeat_file)
    assert [p.name for p in heartbeat_file.parent.iterdir()] == [heartbeat_file.name]


async def test_heartbeat_file_disabled(app_with_mocked_external_dependencies: App) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = False  # type: ignore[attr-defined]
    heartbeat_file = Path(uut.cfg.node.healthcheck.heartbeat_file)
    uut.cfg.node.healthcheck.heartbeat_file = ""

    await uut.heartbeat()

    assert not heartbeat_file.exists()


# === shutdown ===


async def test_request_stop_with_self_bounce_uses_exit_code_1(
    app_with_mocked_external_dependencies: App,
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.self_bounce.set()

    uut.request_stop()

    assert uut.exit_code == 1
    assert uut.stopped.is_set()


async def test_request_stop_default_exit_code(app_with_mocked_external_dependencies: App) -> None:
    uut = app_with_mocked_external_dependencies
    uut.request_stop()
    assert uut.exit_code == EXIT_SIGTERM


def test_route_stdlib_logging(capsys: pytest.CaptureFixture[str]) -> None:
    import logging

    import structlog

    from updates2mqtt.app import route_stdlib_logging

    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    try:
        route_stdlib_logging("DEBUG", [structlog.processors.JSONRenderer()], logger_name="updates2mqtt.test_routing")
        logging.getLogger("updates2mqtt.test_routing.child").debug("hello %s", "registry")
        line = capsys.readouterr().out.strip().splitlines()[-1]
        assert '"event": "hello registry"' in line
        assert '"level": "debug"' in line

        # third party loggers get a level too, but only from WARNING up
        logging.getLogger("test_third_party").info("chatter")
        logging.getLogger("test_third_party").warning("trouble")
        lines = capsys.readouterr().out.strip().splitlines()
        assert len(lines) == 1
        assert '"event": "trouble"' in lines[0]
        assert '"level": "warning"' in lines[0]
        assert '"logger": "test_third_party"' in lines[0]
    finally:
        root.handlers, root.level = saved_handlers, saved_level
        logging.getLogger("updates2mqtt.test_routing").setLevel(logging.NOTSET)


# === startup and edge paths ===


def test_app_exits_on_invalid_config(monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.setattr("updates2mqtt.app.load_app_config", lambda *_args, **_kwargs: None)
    with pytest.raises(SystemExit) as exc_info:
        App()
    assert exc_info.value.code == 1


def test_app_json_logging_when_not_a_terminal(
    monkeypatch: pytest.MonkeyPatch, mock_provider_class: type, mock_publisher_class: type
) -> None:
    import structlog
    from omegaconf import OmegaConf

    from updates2mqtt.config import Config

    cfg = OmegaConf.structured(Config)
    cfg.log.json = True
    cfg.docker.enabled = False
    monkeypatch.setattr("updates2mqtt.app.load_app_config", lambda *_args, **_kwargs: cfg)
    monkeypatch.setattr("updates2mqtt.app.MqttPublisher", mock_publisher_class)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: False)
    try:
        uut = App()
        assert uut.scanners == []
        processors = structlog.get_config()["processors"]
        assert any(isinstance(p, structlog.processors.JSONRenderer) for p in processors)
    finally:
        structlog.reset_defaults()


def test_json_env_var_applies_from_the_first_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path, mock_publisher_class: type
) -> None:
    import structlog

    # new loggers, as other tests leave these ones cached with their own settings
    monkeypatch.setattr("updates2mqtt.app.log", structlog.get_logger())
    monkeypatch.setattr("updates2mqtt.config.log", structlog.get_logger())
    monkeypatch.setenv("U2M_LOG_JSON", "true")
    monkeypatch.setenv("MQTT_USER", "u")
    monkeypatch.setenv("MQTT_PASS", "p")
    monkeypatch.setenv("UPDATES2MQTT_TYPO", "1")  # warned of while the config is read
    config = tmp_path / "config.yaml"
    config.write_text("docker: {enabled: false}")
    monkeypatch.setattr("updates2mqtt.app.CONF_FILE", config)
    monkeypatch.setattr("updates2mqtt.app.MqttPublisher", mock_publisher_class)
    monkeypatch.setattr("updates2mqtt.app.App.main_loop", AsyncMock(return_value=0))
    monkeypatch.setattr(sys.stderr, "isatty", lambda: False)
    try:
        with pytest.raises(SystemExit):
            run()
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert lines[0]["event"].startswith("Starting updates2mqtt")
        assert any(line.get("env_var") == "UPDATES2MQTT_TYPO" for line in lines)
        assert lines[-1]["event"] == "App configured"
    finally:
        structlog.reset_defaults()


def test_wrong_json_env_var_is_reported_when_the_config_is_loaded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from omegaconf.errors import OmegaConfBaseException

    monkeypatch.setenv("U2M_LOG_JSON", "perhaps")
    monkeypatch.setenv("MQTT_USER", "u")
    monkeypatch.setenv("MQTT_PASS", "p")
    monkeypatch.setattr("updates2mqtt.app.CONF_FILE", tmp_path / "config.yaml")
    with pytest.raises(OmegaConfBaseException, match="perhaps"):
        run()


@pytest.mark.parametrize(("json_log", "tty"), [(True, False), (False, False), (False, True)])
def test_tracebacks_leave_out_local_variables(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    mock_publisher_class: type,
    json_log: bool,
    tty: bool,
) -> None:
    import structlog
    from omegaconf import OmegaConf

    from updates2mqtt.config import Config

    def fail(password: str) -> None:
        raise ValueError(f"failed with {len(password)} characters")

    cfg = OmegaConf.structured(Config)
    cfg.log.json = json_log
    cfg.docker.enabled = False
    monkeypatch.setattr("updates2mqtt.app.load_app_config", lambda *_args, **_kwargs: cfg)
    monkeypatch.setattr("updates2mqtt.app.MqttPublisher", mock_publisher_class)
    monkeypatch.setattr(sys.stderr, "isatty", lambda: tty)
    try:
        App()
        secret = secrets.token_hex(8)
        try:
            fail(secret)
        except ValueError:
            structlog.get_logger().exception("It failed")
            logging.getLogger("httpx").exception("It failed")
        out = re.sub(r"\x1b\[[0-9;]*m", "", capsys.readouterr().out)
        assert out.count("failed with 16 characters") >= 2
        assert secret not in out
    finally:
        structlog.reset_defaults()


def test_main_module_runs_app(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy

    ran = Mock()
    monkeypatch.setattr("updates2mqtt.app.run", ran)
    runpy.run_module("updates2mqtt", run_name="__main__")
    ran.assert_called_once()
    # importing it doesn't start the app
    runpy.run_module("updates2mqtt.__main__", run_name="updates2mqtt.__main__")
    ran.assert_called_once()


async def test_scan_skipped_when_already_stopped(app_with_mocked_external_dependencies: App) -> None:
    uut = app_with_mocked_external_dependencies
    uut.stopped.set()
    await uut.scan()
    uut.scanners[0].scan.assert_not_called()  # type: ignore[attr-defined]
    assert uut.scan_count == 0
    assert uut.last_scan_timestamp is not None


async def test_scan_stops_mid_scan_without_cleaning(
    app_with_mocked_external_dependencies: App, monkeypatch: pytest.MonkeyPatch, mock_discoveries: list[Discovery]
) -> None:
    uut = app_with_mocked_external_dependencies

    async def stop_during_scan(*_args: object) -> AsyncGenerator[Discovery]:
        yield mock_discoveries[0]
        uut.stopped.set()

    monkeypatch.setattr(uut.scanners[0], "scan", stop_during_scan)
    await uut.scan()
    uut.publisher.clean_topics.assert_not_called()  # type: ignore[attr-defined]
    assert uut.scan_count == 0


async def test_main_loop_external_cancel_propagates(
    app_with_mocked_external_dependencies: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    uut = app_with_mocked_external_dependencies

    async def hang(_loop: asyncio.AbstractEventLoop) -> None:
        await asyncio.sleep(3600)

    monkeypatch.setattr(uut, "run_loop", hang)
    running = asyncio.create_task(uut.main_loop())
    await asyncio.sleep(0.05)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    # still shuts down cleanly
    uut.publisher.stop.assert_called_once()  # type: ignore[attr-defined]


async def test_run_loop_skips_sleep_when_stopped_during_scan(
    app_with_mocked_external_dependencies: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.cfg.node.healthcheck.enabled = False
    uut.cfg.scan_interval = 3600
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]

    async def scan_then_stop() -> None:
        uut.stopped.set()

    monkeypatch.setattr(uut, "scan", scan_then_stop)
    await asyncio.wait_for(uut.run_loop(asyncio.get_running_loop()), timeout=5)
    assert uut.exit_code == 0


def test_signal_handlers_tolerate_unsupported_loop(app_with_mocked_external_dependencies: App) -> None:
    loop = Mock()
    loop.add_signal_handler.side_effect = NotImplementedError
    loop.remove_signal_handler.side_effect = RuntimeError
    app_with_mocked_external_dependencies.add_signal_handlers(loop)
    app_with_mocked_external_dependencies.remove_signal_handlers(loop)
    assert loop.add_signal_handler.call_count == 2
    assert loop.remove_signal_handler.call_count == 2


@pytest.mark.parametrize("error", [RuntimeError("publish failed"), asyncio.CancelledError()])
async def test_on_discovery_reraises_errors(
    app_with_mocked_external_dependencies: App, mock_discoveries: list[Discovery], error: BaseException
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.publish_hass_state.side_effect = error  # type: ignore[attr-defined]
    with pytest.raises(type(error)):
        await uut.on_discovery(mock_discoveries[0])


async def test_request_stop_is_idempotent(app_with_mocked_external_dependencies: App) -> None:
    uut = app_with_mocked_external_dependencies
    uut.request_stop()
    uut.request_stop(exit_code=130)
    assert uut.exit_code == 130
    uut.scanners[0].stop.assert_called_once()  # type: ignore[attr-defined]


async def test_shutdown_tasks_reports_tasks_ignoring_cancel(
    app_with_mocked_external_dependencies: App, monkeypatch: pytest.MonkeyPatch
) -> None:

    uut = app_with_mocked_external_dependencies
    monkeypatch.setattr("updates2mqtt.app.SHUTDOWN_TASK_TIMEOUT", 0.05)
    release = asyncio.Event()

    async def stubborn() -> None:
        while not release.is_set():
            try:
                await release.wait()
            except asyncio.CancelledError:
                continue

    task = asyncio.create_task(stubborn(), name="stubborn")
    uut.scanners[0].background_tasks.add(task)
    await asyncio.sleep(0)
    await uut.shutdown_tasks()
    assert not task.done()
    # a task still running could use the registry connection, so it stays open
    uut.scanners[0].close.assert_not_called()  # type: ignore[attr-defined]
    release.set()
    await task


async def test_heartbeat_reports_refused_command_subscription(app_with_mocked_external_dependencies: App) -> None:
    """Issue #238: a refused command topic shows in the heartbeat and makes the healthcheck fail, and is retried"""
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]
    uut.publisher.publish_confirmed.return_value = True  # type: ignore[attr-defined]
    uut.publisher.command_subscriptions.return_value = {"updates2mqtt/node/docker": "refused"}  # type: ignore[attr-defined]
    uut.publisher.commands_refused.return_value = ["updates2mqtt/node/docker"]  # type: ignore[attr-defined]

    await uut.heartbeat()

    _topic, payload = uut.publisher.publish_confirmed.call_args.args  # type: ignore[attr-defined]
    assert payload["command_subscriptions"] == {"updates2mqtt/node/docker": "refused"}
    assert read_heartbeat_file(uut)[2] == 0
    uut.publisher.retry_refused_subscriptions.assert_called_once()  # type: ignore[attr-defined]


async def test_heartbeat_file_commands_subscribed(app_with_mocked_external_dependencies: App) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.is_available.return_value = True  # type: ignore[attr-defined]

    await uut.heartbeat()

    assert read_heartbeat_file(uut)[2] == 1


async def test_repeated_call_adds_periodic_task_note() -> None:
    raised: list[Exception] = []

    async def bad() -> None:
        try:
            raise ValueError("boom")
        except ValueError as e:
            raised.append(e)
            raise

    with (
        patch("updates2mqtt.app.asyncio.sleep", side_effect=asyncio.CancelledError),
        pytest.raises(asyncio.CancelledError),
    ):
        await repeated_call(bad)

    assert any("Periodic task bad" in n for n in raised[0].__notes__)


async def test_on_discovery_adds_discovery_note(
    app_with_mocked_external_dependencies: App, mock_discoveries: list[Discovery]
) -> None:
    uut = app_with_mocked_external_dependencies
    uut.publisher.publish_hass_config.side_effect = RuntimeError("publish failed")  # type: ignore[attr-defined]

    with pytest.raises(RuntimeError) as exc:
        await uut.on_discovery(mock_discoveries[0])

    assert any("thing-1" in n and "unit_test" in n and "testbed01" in n for n in exc.value.__notes__)


async def test_on_discovery_auto_update_waits_for_registry(app_with_mocked_external_dependencies: App) -> None:
    """An update found by an earlier scan is shown, but not installed until the registry can confirm it"""
    uut = app_with_mocked_external_dependencies
    discovery = _auto_update_discovery(update_last_attempt=None)
    discovery.unchecked = True
    await uut.on_discovery(discovery)
    uut.publisher.publish_discovery.assert_called_once()  # type: ignore[attr-defined]
    uut.publisher.local_message.assert_not_called()  # type: ignore[attr-defined]
