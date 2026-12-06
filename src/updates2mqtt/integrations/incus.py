"""Incus, stub until supported: reports a local Incus API when Docker isn't available"""

import os
from pathlib import Path
from typing import Any

from updates2mqtt.config import IncusConfig, NodeConfig
from updates2mqtt.integrations.local_api import PlannedProvider

# the daemon's own default, then where newer systemd packaging puts it
INCUS_DIRS: tuple[str, ...] = ("/var/lib/incus", "/run/incus")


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

    def version_of(self, body: Any) -> str | None:
        """`server_version` is only given to trusted clients, which local socket users are"""
        version: Any = body.get("metadata", {}).get("environment", {}).get("server_version")
        return str(version) if version is not None else None
