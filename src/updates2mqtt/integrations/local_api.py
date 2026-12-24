"""Detecting container engines that have no integration yet, so the heartbeat can say they were found

Incus and Podman each serve an HTTP API on a local unix socket. Until they're supported, finding one
is only reported, so the integrations are stubs, checked for when Docker isn't available.
"""

import os
from abc import abstractmethod
from collections.abc import AsyncGenerator, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from updates2mqtt.config import NodeConfig
from updates2mqtt.model import Discovery, ReleaseProvider, UpdateTrigger

PROBE_TIMEOUT: float = 5.0


@dataclass
class LocalApiProbe:
    """A unix socket found where a container engine serves its API, and what it said when asked its version"""

    socket_path: Path
    body: Any = None
    """The decoded JSON response"""
    version: str | None = None
    error: str | None = None


def unix_socket_path(url: str | None) -> Path | None:
    """The socket path of a `unix://` URL, or None for any other scheme, e.g. ssh or tcp to another host"""
    if url and url.startswith("unix://"):
        return Path(url.removeprefix("unix://"))
    return None


def probe_unix_socket(socket_path: Path, url_path: str, timeout: float | None = None) -> LocalApiProbe | None:
    """GET `url_path` from the API on a unix socket, or None if there's no socket there"""
    if not socket_path.exists():
        return None
    probe = LocalApiProbe(socket_path)
    if not os.access(socket_path, os.R_OK | os.W_OK):
        probe.error = f"no permission to use the socket (gid {socket_path.stat().st_gid})"
        return probe
    try:
        with httpx.Client(
            transport=httpx.HTTPTransport(uds=str(socket_path)), timeout=timeout or PROBE_TIMEOUT
        ) as client:
            response: httpx.Response = client.get(f"http://localhost{url_path}")
            response.raise_for_status()
            probe.body = response.json()
    except (httpx.HTTPError, ValueError) as e:
        probe.error = f"not answering ({e})"
    return probe


class PlannedProvider(ReleaseProvider):
    """Stub for a container engine not supported yet: finds its local API and reports it, but scans nothing"""

    product: str = "unknown"
    """Name of the container engine, as shown in logs and the heartbeat"""
    issue_url: str = "https://github.com/rhizomatics/updates2mqtt/issues"
    """Where its support is planned"""
    version_path: str = "/"
    """API path that reports the engine's version"""

    def __init__(self, node_cfg: NodeConfig, source_type: str) -> None:
        super().__init__(node_cfg, source_type)
        self.probe: LocalApiProbe | None = None
        self.diagnosis = f"{self.product} not checked for"

    @abstractmethod
    def socket_candidates(self) -> list[Path]:
        """Where the engine's API socket may be, most specific first"""

    @abstractmethod
    def version_of(self, body: Any) -> str | None:
        """The engine's version, from the response to `version_path`"""

    def find(self) -> str | None:
        """Look for the engine's local API, returning what was found, or None"""
        candidates: list[Path] = self.socket_candidates()
        for socket_path in dict.fromkeys(candidates):
            self.probe = probe_unix_socket(socket_path, self.version_path)
            if self.probe is not None:
                break
        if self.probe is None:
            self.log.debug("No %s API found", self.product, checked=[str(p) for p in candidates])
            return None
        if self.probe.error:
            return f"{self.product} API socket found at {self.probe.socket_path}, but {self.probe.error}"
        try:
            self.probe.version = self.version_of(self.probe.body)
        except (AttributeError, TypeError) as e:
            self.log.debug("Unexpected %s version response: %s", self.product, e)
        version: str = f" {self.probe.version}" if self.probe.version else ""
        return f"{self.product}{version} API found at {self.probe.socket_path}"

    def detect(self) -> bool:
        """Report the engine's local API if found, with a note that support is planned"""
        found: str | None = self.find()
        if found is None:
            self.diagnosis = f"No {self.product} API found"
            return False
        self.diagnosis = f"{found}. {self.next_step()}"
        self.log.info(self.diagnosis)
        return True

    def next_step(self) -> str:
        """What to do about the engine having been found, added to the diagnosis"""
        return f"{self.product} isn't supported yet, support is planned, see {self.issue_url}"

    def status(self) -> dict[str, Any]:
        status: dict[str, Any] = super().status()
        if self.probe is not None:
            status["api"] = str(self.probe.socket_path)
            status["version"] = self.probe.version
        return status

    async def scan(self, session: str) -> AsyncGenerator[Discovery]:
        """Nothing to scan until supported"""
        if False:
            yield  # type: ignore[unreachable]

    async def update(self, discovery: Discovery, trigger: UpdateTrigger = UpdateTrigger.COMMAND) -> bool:
        return False

    async def rescan(self, discovery: Discovery) -> Discovery | None:
        return None

    async def command(
        self,
        discovery_name: str,
        command: str,
        on_update_start: Callable[[Discovery], None],
        on_update_end: Callable[[Discovery], None],
        trigger: UpdateTrigger = UpdateTrigger.COMMAND,
    ) -> bool:
        return False

    def resolve(self, discovery_name: str) -> Discovery | None:
        return None
