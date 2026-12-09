"""scripts/healthcheck.sh, run against heartbeat files as the app writes them"""

import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "healthcheck.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def run_healthcheck(tmp_path: Path, contents: str) -> subprocess.CompletedProcess[str]:
    heartbeat = tmp_path / "updates2mqtt.heartbeat"
    heartbeat.write_text(contents)
    return subprocess.run(
        ["bash", str(SCRIPT), "unused/topic", "480"],
        env={"U2M_HEARTBEAT_FILE": str(heartbeat), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )


def test_healthy(tmp_path: Path) -> None:
    now = int(time.time())
    assert run_healthcheck(tmp_path, f"{now} {now} 1\n").returncode == 0


def test_heartbeat_file_from_before_command_subscriptions_reported(tmp_path: Path) -> None:
    now = int(time.time())
    assert run_healthcheck(tmp_path, f"{now} {now}\n").returncode == 0


def test_refused_command_subscription_unhealthy(tmp_path: Path) -> None:
    """Issue #238: connected and publishing, but update commands from Home Assistant aren't received"""
    now = int(time.time())
    result = run_healthcheck(tmp_path, f"{now} {now} 0\n")
    assert result.returncode == 4
    assert "refused the command topic subscription" in result.stderr


def test_unexpected_commands_field_invalid(tmp_path: Path) -> None:
    now = int(time.time())
    assert run_healthcheck(tmp_path, f"{now} {now} maybe\n").returncode == 3


def test_stale_broker_acknowledgement_reported_before_commands(tmp_path: Path) -> None:
    now = int(time.time())
    assert run_healthcheck(tmp_path, f"{now} {now - 1000} 0\n").returncode == 1
