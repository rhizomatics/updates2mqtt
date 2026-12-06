"""Incus, stub until supported: reports a local Incus API when Docker isn't available"""

import os
from pathlib import Path
from typing import Any

from updates2mqtt.config import IncusConfig, NodeConfig
from updates2mqtt.integrations.local_api import LocalApiProbe, PlannedProvider, probe_unix_socket

# the daemon's own default, then where newer systemd packaging puts it
INCUS_DIRS: tuple[str, ...] = ("/var/lib/incus", "/run/incus")
# every Incus instance has this, unless `security.guestapi` is off, but it can't manage instances
GUEST_API_SOCKET = "/dev/incus/sock"


class IncusProvider(PlannedProvider):
    product = "Incus"
    issue_url = "https://github.com/rhizomatics/updates2mqtt/issues/230"
    version_path = "/1.0"

    def __init__(self, cfg: IncusConfig, node_cfg: NodeConfig) -> None:
        self.cfg: IncusConfig = cfg
        super().__init__(node_cfg, "incus")

    def socket_candidates(self) -> list[Path]:
        """As the incus client looks: `INCUS_SOCKET`, then `unix.socket` in `INCUS_DIR`, then the default dirs"""
        candidates: list[Path] = []
        if os.environ.get("INCUS_SOCKET"):
            candidates.append(Path(os.environ["INCUS_SOCKET"]))
        if os.environ.get("INCUS_DIR"):
            candidates.append(Path(os.environ["INCUS_DIR"]) / "unix.socket")
        candidates.extend(Path(incus_dir) / "unix.socket" for incus_dir in INCUS_DIRS)
        return candidates

    def find(self) -> str | None:
        """The host's Incus API, or failing that, the guest API seen when running in an Incus instance

        The host's API socket is only inside an instance if passed in as a device, so running in an
        Incus container, as an OCI app container usually is, the guest API is all there is to find
        """
        found: str | None = super().find()
        if found is not None:
            return found
        guest: LocalApiProbe | None = probe_unix_socket(Path(GUEST_API_SOCKET), "/1.0")
        if guest is None:
            return None
        self.probe = guest
        if guest.error:
            return f"Incus guest API socket found at {guest.socket_path}, but {guest.error}"
        body: Any = guest.body if isinstance(guest.body, dict) else {}
        instance_type: str = body.get("instance_type") or "instance"
        location: str = f" on {body['location']}" if body.get("location") else ""
        return (
            f"Running in an Incus {instance_type}{location}, found from the guest API at {guest.socket_path}, "
            "which can't list or update instances"
        )

    def version_of(self, body: Any) -> str | None:
        """`server_version` is only given to trusted clients, which local socket users are"""
        version: Any = body.get("metadata", {}).get("environment", {}).get("server_version")
        return str(version) if version is not None else None
