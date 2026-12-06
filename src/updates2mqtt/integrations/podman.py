"""Podman, stub until supported: reports a local Podman API when Docker isn't available

Podman's API is Docker compatible, so the Docker integration already works with it once pointed at
the socket, and finding one is reported with how to do that
"""

import os
from pathlib import Path
from typing import Any

from updates2mqtt.config import NodeConfig, PodmanConfig
from updates2mqtt.integrations.local_api import PlannedProvider, unix_socket_path

ROOTFUL_SOCKET = "/run/podman/podman.sock"
DOCS_URL = "https://updates2mqtt.rhizomatics.org.uk/configuration/podman/"


def is_rootless_socket(socket_path: Path) -> bool:
    """Rootless Podman serves its API from the user's runtime dir, rootful Podman from /run/podman"""
    runtime_dir: str | None = os.environ.get("XDG_RUNTIME_DIR")
    return socket_path.is_relative_to("/run/user") or bool(runtime_dir and socket_path.is_relative_to(runtime_dir))


class PodmanProvider(PlannedProvider):
    product = "Podman"
    issue_url = "https://github.com/rhizomatics/updates2mqtt/issues/17"
    # Docker compatible endpoint, answered by every Podman API version
    version_path = "/version"

    def __init__(self, cfg: PodmanConfig, node_cfg: NodeConfig) -> None:
        self.cfg: PodmanConfig = cfg
        super().__init__(node_cfg, "podman")

    def socket_candidates(self) -> list[Path]:
        """As podman looks: a unix `CONTAINER_HOST`, then the rootful socket, then this user's rootless one"""
        candidates: list[Path] = []
        container_host: Path | None = unix_socket_path(os.environ.get("CONTAINER_HOST"))
        if container_host:
            candidates.append(container_host)
        candidates.append(Path(ROOTFUL_SOCKET))
        runtime_dir: str = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        candidates.append(Path(runtime_dir) / "podman" / "podman.sock")
        return candidates

    def next_step(self) -> str:
        if self.probe is not None and is_rootless_socket(self.probe.socket_path):
            return f"Rootless Podman isn't supported yet, only rootful Podman, in beta, see {DOCS_URL}"
        if self.probe is None or self.probe.error:
            return f"Rootful Podman works, in beta, through its Docker compatible API, see {DOCS_URL}"
        return (
            f"To use it through the Docker integration, in beta, set DOCKER_HOST=unix://{self.probe.socket_path}, "
            f"see {DOCS_URL}"
        )

    def version_of(self, body: Any) -> str | None:
        version: Any = body.get("Version")
        return str(version) if version is not None else None
