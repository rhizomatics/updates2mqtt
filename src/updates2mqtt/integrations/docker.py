import asyncio
import copy
import datetime as dt
import os
import random
import re
import socket
import time
import typing
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from functools import partial
from pathlib import Path
from threading import Event
from typing import Any, ClassVar, cast

import docker
import docker.errors
import structlog
from docker.models.containers import Container

from updates2mqtt.config import (
    SEMVER_RE,
    SOURCE_PLATFORM_GITHUB,
    UNKNOWN_VERSION,
    VERSION_RE,
    DockerConfig,
    GitHubConfig,
    NodeConfig,
    PackageUpdateInfo,
    PinnedReleases,
    PublishPolicy,
    RegistryAPI,
    UpdatePolicy,
    VersionPolicy,
)
from updates2mqtt.helpers import ProcessResult, Selection, Throttler, run_process
from updates2mqtt.integrations.docker_enrich import (
    CommonPackageEnricher,
    ContainerDistributionAPIVersionLookup,
    DefaultPackageEnricher,
    DockerClientVersionLookup,
    DockerImageInfo,
    DockerServiceDetails,
    HotioPackageEnricher,
    LinuxServerIOPackageEnricher,
    LocalContainerInfo,
    PackageEnricher,
    SourceReleaseEnricher,
    untagged_ref,
)
from updates2mqtt.integrations.github_enrich import GithubReleaseEnricher
from updates2mqtt.integrations.portainer import PortainerClient, is_portainer_image
from updates2mqtt.integrations.registry_push import registry_push_time
from updates2mqtt.integrations.signatures import SignatureChecker
from updates2mqtt.model import (
    COMMAND_INSTALL,
    COMMAND_ROLLBACK,
    Discovery,
    ReleaseDetail,
    ReleaseProvider,
    UpdateKind,
    UpdateTrigger,
)
from updates2mqtt.pinned_releases import PinnedRelease, VersionTag
from updates2mqtt.supply_chain import (
    CooldownStatus,
    Hold,
    HoldReason,
    ReleaseHistory,
    Sighting,
    SignatureChange,
    SignatureReport,
    SignatureResult,
    TagMove,
    evaluate_cooldown,
    iso,
    parse_duration,
    parse_timestamp,
    utcnow,
)
from updates2mqtt.update_history import AuditLog, RollbackPoint, RolledBack, UpdateHistory

from .git_utils import (
    git_check_update_available,
    git_iso_timestamp,
    git_local_digest,
    git_pull,
    git_remote_url,
    git_repo_allowed,
)

if typing.TYPE_CHECKING:
    from docker.models.images import Image

# distinguish docker build from docker pull?

log = structlog.get_logger()


class DockerComposeCommand(Enum):
    BUILD = "build"
    UP = "up"


# Seconds to wait before recreating ourselves on self-bounce, giving the in-flight
# update command time to finish and publish its final (non in-progress) state.
SELF_BOUNCE_DELAY = 5
# Longest to wait on self-bounce for other in-flight updates to finish, since stopping
# this container would kill their compose or git subprocesses part way through
SELF_BOUNCE_DRAIN_TIMEOUT = 600
SELF_BOUNCE_DRAIN_INTERVAL = 1
# Label marking the short-lived container that recreates this one, so scans ignore it
SELF_BOUNCE_HELPER_LABEL = "updates2mqtt.self_update_helper"
# Environment passed to the self-bounce helper, so its docker CLI reaches the same engine
DOCKER_CLIENT_ENV_VARS = ("DOCKER_HOST", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "DOCKER_CONTEXT", "DOCKER_CONFIG")
DEFAULT_MAX_CONCURRENT_UPDATES = 3
# Generous, since a compose build can compile a whole image
COMPOSE_TIMEOUT = 60 * 60
# Images are pulled by digest beforehand, so compose mustn't pull the tag again, as it would for a
# service with `pull_policy: always`, and install something other than what was checked
COMPOSE_UP_ARGS: tuple[str, ...] = ("--detach", "--yes", "--pull", "never")
# answers compose's prompts, such as to recreate a changed volume, but older compose, e.g. 2.26 as
# packaged in Debian 13, has neither the prompts nor the flag, and rejects it
COMPOSE_YES = "--yes"
# Docker writes per-container files under .../containers/<id>/, bind mounted into the container
CONTAINER_ID_RE = re.compile(r"/containers/([0-9a-f]{64})/")
# Recreation may complete after the restart call returns, e.g. Portainer redeploy,
# so wait for the container to move off the old image before rescanning
RECREATE_WAIT_TIMEOUT = 60
RECREATE_WAIT_INTERVAL = 2
# Warn if updates have been held for this many cooldowns, as the tag must be moving faster than its cooldown
LONG_HOLD_COOLDOWNS = 3


def safe_json_dt(t: float | None) -> str | None:
    return time.strftime("%Y-%m-%dT%H:%M:%S.0000", time.gmtime(t)) if t else None


# lookups that report the digest the tag points to in the registry, so it can be pulled by digest
PULLABLE_DIGEST_ORIGINS: frozenset[str] = frozenset(("OCI_V2", "OCI_V2_MINIMAL", "DOCKER_CLIENT"))


def approved_digest(latest_info: DockerImageInfo | None) -> str | None:
    """The registry digest the last scan found for the tag, which an update should install"""
    if latest_info is None or latest_info.origin not in PULLABLE_DIGEST_ORIGINS or latest_info.throttled:
        return None
    digest: str | None = latest_info.image_digest
    return digest if digest and digest.startswith("sha256:") else None


# an image ref is literal, anything that looks like a pattern is refused rather than guessed at
IMAGE_REF_PATTERN_CHARS = frozenset("*?[]{}()^$|+\\ ")


def trusted_image_refs(refs: Any, logger: Any) -> frozenset[str]:
    """Image refs whose own settings are trusted, dropping, with a warning, any that aren't a plain ref"""
    trusted: set[str] = set()
    for ref in refs or []:
        ref = str(ref).strip()
        if not ref or IMAGE_REF_PATTERN_CHARS.intersection(ref) or ".*" in ref:
            logger.warning("Ignoring trust_image_settings entry %r, wildcards and patterns are not accepted", ref)
            continue
        trusted.add(ref)
    return frozenset(trusted)


def is_trusted_image(image_ref: str | None, trusted: frozenset[str]) -> bool:
    """An entry with a tag or digest matches only that exact ref, one without matches the image at any tag"""
    if not image_ref or not trusted:
        return False
    return image_ref in trusted or untagged_ref(image_ref) in trusted


class ContainerCustomization:
    """Local customization of a Docker container, by label or env var"""

    label_prefix: str = "updates2mqtt."
    env_prefix: str = "UPD2MQTT_"
    # labels and env vars with the Updates2MQTT prefixes that aren't recognised, so only warned once per container
    warned_unrecognised: ClassVar[set[tuple[str, str]]] = set()
    # the only settings an image may supply for itself, as they're presentational. The rest decide what gets
    # updated, when, and which paths commands run in, so have to be set on the container, by whoever runs it,
    # otherwise an image could opt itself into automatic updates, or out of cooldowns and update checks
    image_settable: ClassVar[frozenset[str]] = frozenset(("picture", "relnotes", "name"))
    url_settings: ClassVar[frozenset[str]] = frozenset(("picture", "relnotes"))
    secret_settings: ClassVar[frozenset[str]] = frozenset(("registry_token",))

    def __init__(self, container: Container, trust_image: bool = False) -> None:
        """All settings are taken from the image too if `trust_image`, for images listed in `trust_image_settings`"""
        self.update: UpdatePolicy = UpdatePolicy.PASSIVE  # was known as UPD2MQTT_UPDATE before policies and labels
        self.git_repo_path: str | None = None
        self.picture: str | None = None
        self.relnotes: str | None = None
        self.ignore: bool = False
        self.version_policy: VersionPolicy | None = None
        self.registry_token: str | None = None
        self.name: str | None = None  # display name in Home Assistant
        self.cooldown: str | None = None  # overrides the docker cooldown, e.g. 72h, 3d, or 0 for none
        self.pinned_releases: PinnedReleases | None = None  # overrides the docker pinned_releases level
        self.hold_passive: bool | None = None  # overrides whether Passive updates wait for the cooldown

        if not container.attrs or container.attrs.get("Config") is None:
            return
        env_pairs: list[str] = container.attrs.get("Config", {}).get("Env")
        if env_pairs:
            c_env: dict[str, str] = dict(env.split("=", maxsplit=1) for env in env_pairs if "=" in env)
        else:
            c_env = {}

        self.warn_unrecognised(container, c_env)
        image_labels, image_env = self.image_settings(container)

        for attr in list(vars(self)):
            if "__" not in attr:
                label = f"{self.label_prefix}{attr.lower()}"
                env_var = f"{self.env_prefix}{attr.upper()}"
                v: Any = None
                # precedence to labels
                for source, key, values, image_values in (
                    ("label", label, container.labels or {}, image_labels),
                    ("env var", env_var, c_env, image_env),
                ):
                    if key not in values:
                        continue
                    candidate: Any = values.get(key)
                    if not trust_image and attr not in self.image_settable and image_values.get(key) == candidate:
                        self.warn_once(
                            container,
                            f"image:{key}",
                            "Ignoring container setting supplied by the image, set it on the container to use it",
                            key,
                        )
                        continue
                    if attr in self.url_settings and not str(candidate).lower().startswith(("http://", "https://")):
                        self.warn_once(
                            container, f"url:{key}", "Ignoring container setting that isn't an http(s) URL", key
                        )
                        continue
                    v = candidate
                    log.debug(
                        "%s set from %s %s=%s",
                        attr,
                        source,
                        key,
                        "*****" if attr in self.secret_settings else v,
                        integration="docker",
                        container=container.name,
                        action="customize",
                    )
                    break
                if v is not None:
                    if isinstance(getattr(self, attr), bool):
                        setattr(self, attr, v.upper() in ("TRUE", "YES", "1"))
                    elif attr == "version_policy":
                        # defaults to None, so the type can't be inferred from the current value
                        setattr(self, attr, VersionPolicy[v.upper()])
                    elif attr == "pinned_releases":
                        if str(v).upper() in PinnedReleases.__members__:
                            setattr(self, attr, PinnedReleases[str(v).upper()])
                        else:
                            self.warn_once(
                                container,
                                f"invalid:{attr}",
                                "Ignoring container setting, expected OFF, PATCH, MINOR or MAJOR",
                                attr,
                            )
                    elif attr == "hold_passive":
                        # defaults to None, and a mistake mustn't be taken as false, which would drop the protection
                        if str(v).upper() in ("TRUE", "YES", "1", "FALSE", "NO", "0"):
                            setattr(self, attr, str(v).upper() in ("TRUE", "YES", "1"))
                        else:
                            self.warn_once(
                                container, f"invalid:{attr}", "Ignoring container setting, expected true or false", attr
                            )
                    elif isinstance(getattr(self, attr), UpdatePolicy):
                        setattr(self, attr, UpdatePolicy[v.upper()])
                    else:
                        setattr(self, attr, v)

    @staticmethod
    def image_settings(container: Container) -> tuple[dict[str, str], dict[str, str]]:
        """Labels and env vars the container inherited from its image, rather than being given when it was created"""
        try:
            image: Any = container.image
            labels: Any = image.labels if image else None
            attrs: Any = image.attrs if image else None
        except Exception:
            # image since removed, or no image recorded for the container, so nothing to compare with
            return {}, {}
        env_pairs: Any = (attrs.get("Config") or {}).get("Env") if isinstance(attrs, dict) else None
        env: dict[str, str] = {}
        if isinstance(env_pairs, list):
            env = dict(pair.split("=", maxsplit=1) for pair in env_pairs if isinstance(pair, str) and "=" in pair)
        return (dict(labels) if isinstance(labels, dict) else {}), env

    def warn_once(self, container: Container, warning_key: str, message: str, setting: str) -> None:
        if (container.name or "", warning_key) not in self.warned_unrecognised:
            self.warned_unrecognised.add((container.name or "", warning_key))
            log.warning(message, setting=setting, integration="docker", container=container.name, action="customize")

    def warn_unrecognised(self, container: Container, c_env: dict[str, str]) -> None:
        """Flag prefixed labels or env vars that do nothing, such as typos or settings copied from out of date guides"""
        known: set[str] = {f"{self.label_prefix}{attr.lower()}" for attr in vars(self)}
        known.update(f"{self.env_prefix}{attr.upper()}" for attr in vars(self))
        known.add(SELF_BOUNCE_HELPER_LABEL)
        candidates: list[str] = [label for label in container.labels or {} if label.startswith(self.label_prefix)]
        candidates.extend(env_var for env_var in c_env if env_var.startswith(self.env_prefix))
        candidates = [key for key in candidates if key not in known]
        for key in candidates:
            if (container.name or "", key) not in self.warned_unrecognised:
                self.warned_unrecognised.add((container.name or "", key))
                log.warning(
                    "Ignoring unrecognised container setting, see "
                    "https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/",
                    setting=key,
                    integration="docker",
                    container=container.name,
                    action="customize",
                )


DEFAULT_DOCKER_HOST = "unix:///var/run/docker.sock"


def is_unknown_flag(stderr: str, flag: str) -> bool:
    """Compose rejected `flag`, as v2 (`unknown flag: --yes`) or v1 (`No such option: --yes`) word it"""
    lowered: str = stderr.lower()
    return f"unknown flag: {flag}" in lowered or f"no such option: {flag}" in lowered


class DockerUnavailableError(docker.errors.DockerException):
    """The Docker daemon can't be reached, so there's nothing to scan or update"""


def diagnose_docker_connection(error: Exception, docker_host: str | None = None) -> str:
    """Explain why the Docker daemon couldn't be reached, and what to do about it, without a stack trace"""
    host: str = docker_host or os.environ.get("DOCKER_HOST") or DEFAULT_DOCKER_HOST
    disable_hint = "or set `docker: enabled: false` in config if this host has no Docker"
    if host.startswith("unix://"):
        socket_path = Path(host.removeprefix("unix://"))
        if not socket_path.exists():
            return (
                f"No Docker socket at {socket_path}: if running in a container, mount the host's socket as a volume, "
                f"or set DOCKER_HOST to where the Docker API is, {disable_hint}"
            )
        if not os.access(socket_path, os.R_OK | os.W_OK):
            return (
                f"No permission to use the Docker socket at {socket_path}: run as root or as a member of the socket's group "
                f"(gid {socket_path.stat().st_gid}), {disable_hint}"
            )
        return f"Docker socket at {socket_path} not answering, is the Docker daemon running? ({error})"
    return f"Unable to reach the Docker API at {host}, is the Docker daemon running and reachable? ({error})"


@dataclass
class RegistryAnswer:
    """What the registry last said about a container's image"""

    ref: str | None
    image_id: str | None  # as installed at the time
    pinned_level: PinnedReleases
    latest: DockerImageInfo
    newer: DockerImageInfo | None = None


class DockerProvider(ReleaseProvider):
    def __init__(
        self,
        cfg: DockerConfig,
        node_cfg: NodeConfig,
        packages: dict[str, PackageUpdateInfo] | None = None,
        github_cfg: GitHubConfig | None = None,
        self_bounce: Event | None = None,
        release_history: ReleaseHistory | None = None,
        update_history: UpdateHistory | None = None,
        audit_log: AuditLog | None = None,
    ) -> None:
        super().__init__(node_cfg, "docker")
        self._client: docker.DockerClient | None = None
        self.cfg: DockerConfig = cfg
        # first sightings of each digest, in memory only unless given a persistent one
        self.release_history: ReleaseHistory = release_history or ReleaseHistory()
        self.update_history: UpdateHistory = update_history or UpdateHistory()
        self.audit_log: AuditLog = audit_log or AuditLog()
        self.warned_cooldowns: set[str] = set()
        self.warned_long_holds: set[str] = set()
        self.logged_holds: dict[str, str] = {}  # container name to the last held digest logged
        self.warned_repo_paths: set[str] = set()
        self.trusted_images: frozenset[str] = trusted_image_refs(self.cfg.trust_image_settings, self.log)
        # asyncio primitives bind to the running loop on first use, so safe to create here
        self.update_slots: asyncio.Semaphore = asyncio.Semaphore(self.max_concurrent_updates())
        # compose and Portainer act on a whole project/stack, so serialize those per project
        self.project_locks: dict[str, asyncio.Lock] = {}
        self.active_updates: set[str] = set()
        # container name to the last answer from the registry, for when it can't be asked
        self.last_answers: dict[str, RegistryAnswer] = {}
        self.analysis_lock: asyncio.Lock = asyncio.Lock()
        # until compose is found to be too old for it
        self.compose_yes: bool = True

        # TODO: refresh discovered packages periodically
        self.throttler = Throttler(self.cfg.default_api_backoff, self.log, self.stopped)
        self.self_bounce: Event | None = self_bounce
        self.portainer: PortainerClient | None = PortainerClient(self.cfg.portainer) if self.cfg.portainer.url else None
        if self.portainer and not self.portainer.enabled:
            self.log.warning("Portainer url configured without api_key, Portainer redeploy disabled")
            self.portainer = None
        if self.portainer and self.cfg.portainer.ca_certs and not Path(self.cfg.portainer.ca_certs).is_file():
            self.log.warning("Portainer ca_certs file not found at %s", self.cfg.portainer.ca_certs)

        self.pkg_enrichers: list[PackageEnricher] = [
            CommonPackageEnricher(self.cfg, packages),
            LinuxServerIOPackageEnricher(self.cfg),
            HotioPackageEnricher(self.cfg),
            DefaultPackageEnricher(self.cfg),
        ]
        self.docker_client_image_lookup = DockerClientVersionLookup(
            None, self.throttler, self.cfg.registry, self.cfg.default_api_backoff
        )
        self.registry_image_lookup = ContainerDistributionAPIVersionLookup(self.throttler, self.cfg.registry)
        self.logged_signature_changes: set[str] = set()  # container name and digest
        self.signature_checker: SignatureChecker | None = self.create_signature_checker()
        self.release_enricher = SourceReleaseEnricher()
        if github_cfg:
            self.github_enricher: GithubReleaseEnricher | None = GithubReleaseEnricher(github_cfg)
        else:
            self.github_enricher = None
        self.local_info_builder = LocalContainerInfo()
        self.connect()

    def create_signature_checker(self) -> SignatureChecker | None:
        if not self.cfg.check_signatures:
            return None
        try:
            return SignatureChecker(self.registry_image_lookup, self.release_history)
        except ImportError as e:
            self.log.warning(
                "Image signatures won't be checked, as `check_signatures` is on but Sigstore isn't installed, "
                "use `updates2mqtt[signatures]` to install it: %s",
                e,
            )
            return None

    @property
    def client(self) -> docker.DockerClient:
        if self._client is None:
            raise DockerUnavailableError(self.diagnosis or "Docker daemon not connected")
        return self._client

    def connect(self) -> bool:
        """Connect to the Docker daemon if not already, so a daemon started, or a socket mounted, later is picked up

        Logs a warning with a diagnosis, rather than a stack trace, when the daemon can't be reached, and only
        when that changes, as this is retried on every scan
        """
        if self._client is not None:
            return True
        try:
            client: docker.DockerClient = docker.from_env()
        except docker.errors.DockerException as e:
            diagnosis: str = diagnose_docker_connection(e)
            if diagnosis != self.diagnosis:
                self.log.warning("Docker unavailable, containers not scanned: %s", diagnosis)
            self.diagnosis = diagnosis
            return False
        if self.diagnosis is not None:
            self.log.info("Docker now available")
        self._client = client
        self.docker_client_image_lookup.client = client
        self.diagnosis = None
        return True

    def disconnected(self, error: Exception) -> None:
        """The daemon stopped answering, e.g. restarted or the socket went away, so reconnect on the next scan"""
        self._client = None
        self.docker_client_image_lookup.client = None
        self.diagnosis = diagnose_docker_connection(error)
        self.log.warning("Docker connection lost, containers not scanned: %s", self.diagnosis)

    def log_cooldown_default(self) -> None:
        """So it's clear from the log whether, and for how long, updates wait"""
        policy: str = str(self.cfg.cooldown)
        duration: dt.timedelta | None = parse_duration(policy)
        if duration is None:
            self.log.warning("Invalid default cooldown %s, expected e.g. 72h, 3d or 0, so no cooldown applies", policy)
        elif not duration:
            self.log.info("Default cooldown is off, so updates don't wait once found", cooldown=policy)
        else:
            self.log.info(
                "Default cooldown %s, updates wait until a release has been known this long"
                if self.cfg.hold_passive
                else "Default cooldown %s, Auto updates wait until a release has been known this long, "
                "Passive ones are offered straight away with a warning",
                policy,
                cooldown=policy,
                hold_passive=self.cfg.hold_passive,
                remove_old_image=self.cfg.remove_old_image,
            )

    def initialize(self) -> None:
        self.log_cooldown_default()
        for enricher in self.pkg_enrichers:
            enricher.initialize()
        if self.available:
            self.clean_self_bounce_helpers()

    def close(self) -> None:
        self.registry_image_lookup.close()
        self.log.debug("Docker provider initialized")

    def max_concurrent_updates(self) -> int:
        try:
            return max(1, int(self.cfg.max_concurrent_updates))
        except (TypeError, ValueError):
            self.log.warning(
                "Invalid max_concurrent_updates %s, using %s",
                self.cfg.max_concurrent_updates,
                DEFAULT_MAX_CONCURRENT_UPDATES,
            )
            return DEFAULT_MAX_CONCURRENT_UPDATES

    @property
    def updating(self) -> bool:
        return bool(self.active_updates)

    def is_self_bouncing(self) -> bool:
        return self.self_bounce is not None and self.self_bounce.is_set()

    def project_lock(self, service_info: DockerServiceDetails) -> asyncio.Lock:
        """Compose and Portainer act on the whole project, so concurrent runs on one project could collide"""
        key: str = service_info.compose_project or service_info.compose_path or service_info.container_name or ""
        return self.project_locks.setdefault(key, asyncio.Lock())

    async def update(self, discovery: Discovery, trigger: UpdateTrigger = UpdateTrigger.COMMAND) -> bool:
        logger: Any = self.log.bind(container=discovery.name, action="update")
        if discovery.update_last_attempt:
            logger.info("Updating - last at %s", discovery.update_last_attempt)
        else:
            logger.info("Updating - first this session")
        discovery.update_last_attempt = time.time()
        old_image_id: str | None = self.container_image_id(discovery.source_name)
        image_ref: str | None = getattr(discovery.current_detail, "ref", None)
        # now, as the image can lose its registry digest once the tag moves to the new one
        old_digest: str | None = self.registry_digest(old_image_id, image_ref) if old_image_id and image_ref else None
        new_image_id: str | None = None
        restarted: bool = False
        try:
            new_image_id = await self.fetch(discovery)
            if new_image_id is None and discovery.can_pull and image_ref:
                logger.warning("Update abandoned, as there's no new image to install")
                return False
            restarted = await self.restart(discovery)
        finally:
            self.audit(COMMAND_INSTALL, discovery, trigger, restarted, old_image_id, new_image_id)
        if restarted and old_image_id and new_image_id and new_image_id != old_image_id:
            # before waiting, as a self-update is about to stop this container
            self.record_update(discovery, old_image_id, old_digest, new_image_id)
        if restarted and old_image_id and new_image_id and new_image_id != old_image_id and not self.is_self_bouncing():
            await self.wait_for_recreate(discovery.source_name, old_image_id)
        if restarted and old_image_id:
            keep: dt.timedelta = discovery.cooldown.duration if discovery.cooldown else dt.timedelta(0)
            await self.retire_image(discovery.source_name, old_image_id, keep)
        logger.info("Updated - recorded at %s", discovery.update_last_attempt)
        return restarted

    def registry_digest(self, image_id: str, image_ref: str) -> str | None:
        """Digest to pull a local image by, if it came from a registry"""
        try:
            repo_digests: Any = self.client.images.get(image_id).attrs.get("RepoDigests")
        except docker.errors.APIError as e:
            self.log.debug("Unable to find registry digest of image: %s", e, image_id=image_id)
            return None
        # Docker shortens Docker Hub refs, so compare the end of the name only
        name: str = untagged_ref(image_ref).rpartition("/")[2]
        for repo_digest in repo_digests if isinstance(repo_digests, list) else []:
            repository, _, digest = str(repo_digest).partition("@")
            if repository.rpartition("/")[2] == name and digest:
                return digest
        return None

    def record_update(self, discovery: Discovery, old_image_id: str, old_digest: str | None, new_image_id: str) -> None:
        """Remember what an update replaced, so it can be rolled back"""
        installed_info: DockerImageInfo | None = cast("DockerImageInfo|None", discovery.current_detail)
        if installed_info is None or not installed_info.ref or not installed_info.tag or installed_info.pinned_digest:
            # rolling back is done by moving the tag, so can't change a container pinned to a digest
            return
        self.update_history.updated(
            discovery.source_name,
            RollbackPoint(
                image_ref=installed_info.ref,
                tag=installed_info.tag,
                image_id=new_image_id,
                digest=approved_digest(cast("DockerImageInfo|None", discovery.latest_detail))
                or self.registry_digest(new_image_id, installed_info.ref),
                version=discovery.latest_version,
                previous_image_id=old_image_id,
                previous_digest=old_digest,
                previous_version=discovery.current_version,
                updated=iso(utcnow()) or "",
                keep_seconds=discovery.cooldown.duration.total_seconds() if discovery.cooldown else 0,
            ),
        )

    def audit(
        self,
        action: str,
        discovery: Discovery,
        trigger: UpdateTrigger,
        succeeded: bool,
        old_image_id: str | None,
        new_image_id: str | None,
        point: RollbackPoint | None = None,
    ) -> None:
        """Log an update, or the rollback of the update at `point`"""
        result: str = "ok" if succeeded else "failed"
        if succeeded and self.is_self_bouncing():
            result = "started"  # this container is replaced after a delay, so the outcome isn't known here
        cooldown: CooldownStatus | None = discovery.cooldown if point is None else None
        self.audit_log.record(
            node=discovery.node,
            container=discovery.source_name,
            action=action,
            trigger=str(trigger),
            result=result,
            image_ref=point.image_ref if point else getattr(discovery.current_detail, "ref", None),
            from_version=point.version if point else discovery.current_version,
            from_image_id=old_image_id,
            to_version=point.previous_version if point else discovery.latest_version,
            to_digest=point.previous_digest if point else discovery.latest_digest,
            to_image_id=new_image_id,
            cooldown_until=iso(cooldown.until) if cooldown else None,
            during_cooldown=cooldown.active() if cooldown else False,
        )

    async def rollback(self, discovery: Discovery, trigger: UpdateTrigger = UpdateTrigger.COMMAND) -> bool:
        """Go back to the image the last update replaced, and don't install the newer one again automatically"""
        logger: Any = self.log.bind(container=discovery.name, action="rollback")
        current_image_id: str | None = self.container_image_id(discovery.source_name)
        point: RollbackPoint | None = self.update_history.rollback_point(discovery.source_name, current_image_id)
        if point is None or current_image_id is None:
            logger.warning("Nothing to roll back to, as the container isn't running an image from a recorded update")
            return False
        logger.info("Rolling back", from_version=point.version, to_version=point.previous_version)
        restored_image_id: str | None = None
        recreated: bool = False
        try:
            restored_image_id = await self.restore_previous_image(discovery, point, logger)
            if restored_image_id is None:
                return False
            if point.digest:
                # first, so that however the rollback goes, the release isn't automatically installed again
                self.update_history.reject(discovery.source_name, point.digest, point.version)
            recreated = await self.restart(discovery)
            if recreated and not self.is_self_bouncing():
                recreated = await self.wait_for_recreate(discovery.source_name, current_image_id)
            elif not recreated:
                # otherwise the next `docker compose up` would change the image without being asked
                await asyncio.to_thread(self.tag_image, current_image_id, point, logger)
        finally:
            self.audit(COMMAND_ROLLBACK, discovery, trigger, recreated, current_image_id, restored_image_id, point)
        if recreated:
            self.update_history.rolled_back(discovery.source_name)
            await self.retire_image(discovery.source_name, current_image_id, dt.timedelta(seconds=point.keep_seconds))
            logger.info("Rolled back")
        else:
            logger.warning("Rollback failed")
        return recreated

    async def restore_previous_image(self, discovery: Discovery, point: RollbackPoint, logger: Any) -> str | None:
        """Point the tag back at the previous image, pulling it by digest if it's no longer here"""
        if await asyncio.to_thread(self.tag_image, point.previous_image_id, point, logger):
            return point.previous_image_id
        if point.previous_digest is None:
            logger.warning("Previous image has been removed, and has no registry digest to pull it by")
            return None
        platform: str | None = getattr(discovery.current_detail, "platform", None)
        return await self.pull_approved(point.image_ref, point.tag, point.previous_digest, platform, logger)

    def tag_image(self, image_id: str, point: RollbackPoint, logger: Any) -> bool:
        try:
            return bool(self.client.images.get(image_id).tag(untagged_ref(point.image_ref), point.tag))
        except docker.errors.APIError as e:
            logger.info("Unable to tag local image: %s", e, image_id=image_id, tag=point.tag)
            return False

    async def retire_image(self, container_name: str, image_id: str, keep: dt.timedelta) -> None:
        """Remove a replaced image if configured to, after keeping it for a while for rollback"""
        if not self.cfg.remove_old_image:
            return
        if keep:
            self.update_history.retire(container_name, image_id, keep)
        else:
            await asyncio.to_thread(self.remove_old_image, container_name, image_id)

    def remove_retired_images(self) -> None:
        """Remove replaced images that have been kept for long enough"""
        for image in self.update_history.due_for_removal():
            if self.cfg.remove_old_image:
                self.remove_old_image(image.container, image.image_id)
            # tried once only, as before, so one still in use by another container is left alone
            self.update_history.forget_retired(image)

    def container_image_id(self, container_name: str) -> str | None:
        try:
            return self.client.containers.get(container_name).attrs.get("Image")
        except docker.errors.APIError as e:
            self.log.warning("Unable to find image for container: %s", e, container=container_name)
            return None

    async def wait_for_recreate(self, container_name: str, old_image_id: str) -> bool:
        """Wait for the container to be recreated from a new image, so a rescan doesn't see the old one"""
        logger: Any = self.log.bind(container=container_name, action="wait_for_recreate")
        deadline: float = time.monotonic() + RECREATE_WAIT_TIMEOUT
        while True:
            current_image_id: str | None = self.container_image_id(container_name)
            if current_image_id is not None and current_image_id != old_image_id:
                logger.debug("Container recreated with new image %s", current_image_id)
                return True
            if time.monotonic() >= deadline or self.stopped.is_set():
                logger.warning("Container not recreated with new image after %ss", RECREATE_WAIT_TIMEOUT)
                return False
            await asyncio.sleep(RECREATE_WAIT_INTERVAL)

    def remove_old_image(self, container_name: str, old_image_id: str) -> None:
        """Remove the replaced image, left alone if still in use by any container"""
        logger: Any = self.log.bind(container=container_name, action="remove_old_image", image_id=old_image_id)
        current_image_id: str | None = self.container_image_id(container_name)
        if current_image_id is None or current_image_id == old_image_id:
            # includes self-bounce, where recreation is deferred
            logger.debug("Container not yet using a new image, old image kept")
            return
        try:
            self.client.images.remove(old_image_id)
            logger.info("Removed old image")
        except docker.errors.APIError as e:
            logger.info("Old image not removed: %s", e.explanation or e)

    async def fetch(self, discovery: Discovery) -> str | None:
        """Pull or build the update, returning the id of a newly pulled image"""
        logger = self.log.bind(container=discovery.name, action="fetch")
        installed_info: DockerImageInfo | None = cast("DockerImageInfo|None", discovery.current_detail)
        service_info: DockerServiceDetails | None = cast("DockerServiceDetails|None", discovery.installation_detail)

        image_ref: str | None = installed_info.ref if installed_info else None
        platform: str | None = installed_info.platform if installed_info else None
        digest: str | None = approved_digest(cast("DockerImageInfo|None", discovery.latest_detail))
        if (
            discovery.can_pull
            and image_ref
            and installed_info
            and digest
            and installed_info.tag
            and not installed_info.pinned_digest
        ):
            return await self.pull_approved(image_ref, installed_info.tag, digest, platform, logger)
        if discovery.can_pull and image_ref:
            if not (installed_info and installed_info.pinned_digest):
                # nothing from the last scan to pull by digest, e.g. registry throttled or lookups disabled
                if discovery.update_policy == UpdatePolicy.AUTO:
                    logger.warning(
                        "No registry digest from the last scan, automatic update skipped rather than pulling an unchecked tag",
                        image_ref=image_ref,
                    )
                    return None
                logger.warning(
                    "No registry digest from the last scan, pulling the tag as it is now", image_ref=image_ref
                )
            logger.info("Pulling", image_ref=image_ref, platform=platform)
            # Docker SDK is blocking, so pull in a worker thread to leave the event loop free
            image: Image = await asyncio.to_thread(self.pull_image, image_ref, platform)
            if image:
                logger.info("Pulled", image_id=image.id, image_ref=image_ref, platform=platform)
                return image.id
            logger.warning("Unable to pull", image_ref=image_ref, platform=platform)
        elif discovery.can_build and service_info:
            compose_path: str | None = service_info.compose_path
            git_repo_path: str | None = service_info.git_repo_path
            logger.debug("can_build check", git_repo=git_repo_path)
            if not compose_path or not git_repo_path:
                logger.warning("No compose path or git repo path configured, skipped build")
                return None

            full_repo_path: Path = self.full_repo_path(compose_path, git_repo_path)
            # services in one project often share a repo, so don't pull and build concurrently
            async with self.project_lock(service_info):
                if await git_pull(full_repo_path, Path(self.node_cfg.git_path)):
                    await self.build(discovery)
                else:
                    logger.debug("Skipping git_pull, no update")
        return None

    async def pull_approved(
        self, image_ref: str, tag: str, digest: str, platform: str | None, logger: Any
    ) -> str | None:
        """Pull exactly the digest found by the last scan, then tag it locally so compose and Portainer use it

        Pulling the tag instead would take whatever the registry serves at install time, which may not be what
        was checked. If the digest has gone, the update fails rather than falling back to the tag.
        """
        repository: str = untagged_ref(image_ref)
        pull_ref: str = f"{repository}@{digest}"
        logger.info("Pulling approved digest", image_ref=pull_ref, tag=tag, platform=platform)
        try:
            image: Image = await asyncio.to_thread(self.pull_image, pull_ref, platform)
        except docker.errors.APIError as e:
            logger.warning(
                "Approved digest not pulled, update abandoned rather than pulling the tag: %s", e, image_ref=pull_ref
            )
            return None
        if not image:
            logger.warning("Unable to pull approved digest", image_ref=pull_ref, platform=platform)
            return None
        if not await asyncio.to_thread(image.tag, repository, tag):
            logger.warning("Pulled approved digest but unable to tag it", image_ref=pull_ref, tag=tag)
            return None
        logger.info("Pulled", image_id=image.id, image_ref=pull_ref, tag=tag, platform=platform)
        return image.id

    def supply_chain_checks(
        self,
        customization: ContainerCustomization,
        local_info: DockerImageInfo,
        latest_info: DockerImageInfo,
        release_info: ReleaseDetail | None,
        update_available: bool,
        logger: Any,
        enforce: bool = False,
    ) -> tuple[CooldownStatus | None, TagMove | None]:
        """Record the latest digest, report a moved versioned tag, and the cooldown if there's an update"""
        digest: str | None = approved_digest(latest_info)
        if digest is None or local_info.pinned_digest:
            return None, None
        image: str = f"{local_info.index_name}/{local_info.name}"
        sighting: Sighting = self.release_history.observe(image, digest, tag=local_info.tag)
        if not update_available:
            return None, sighting.tag_move

        policy: str = str(customization.cooldown or self.cfg.cooldown)
        duration: dt.timedelta | None = parse_duration(policy)
        if duration is None:
            if policy not in self.warned_cooldowns:
                self.warned_cooldowns.add(policy)
                logger.warning("Invalid cooldown %s, expected e.g. 72h, 3d or 0, using %s", policy, self.cfg.cooldown)
            policy = str(self.cfg.cooldown)
            duration = parse_duration(policy)
        if not duration:
            return None, sighting.tag_move
        published: dt.datetime | None = parse_timestamp(release_info.published if release_info else None)
        cooldown: CooldownStatus = evaluate_cooldown(policy, duration, sighting.first_seen, published, enforced=enforce)
        if cooldown.active():
            # only asked for if it could make a difference
            pushed: dt.datetime | None = self.push_time(image, local_info, digest)
            cooldown = evaluate_cooldown(
                policy, duration, sighting.first_seen, published, enforced=enforce, pushed=pushed
            )
        return cooldown, sighting.tag_move

    def push_time(self, image: str, local_info: DockerImageInfo, digest: str) -> dt.datetime | None:
        """When the registry says the tag was pushed with this digest, asking it only until it's known"""
        if not local_info.tag:
            return None
        pushed: dt.datetime | None = self.release_history.push_time(image, local_info.tag, digest)
        if pushed is None:
            pushed = registry_push_time(
                local_info.index_name,
                local_info.name,
                local_info.tag,
                digest,
                cache_ttl=self.cfg.registry.mutable_cache_ttl,
            )
            if pushed is not None:
                self.release_history.record_push_time(image, local_info.tag, digest, pushed)
        return pushed

    def check_signature(
        self,
        name: str,
        image_id: str | None,
        local_info: DockerImageInfo,
        latest_info: DockerImageInfo,
        update_available: bool,
        token: str | None,
        logger: Any,
    ) -> SignatureReport | None:
        """Who signed the image, and with an update, whether that's changed. Only reported, so holds nothing back

        Compared with the installed image, so there's no more warning once a change has been accepted by updating
        """
        if self.signature_checker is None or local_info.local_build:
            return None
        if not local_info.index_name or not local_info.name:
            return None
        installed_digest: str | None = local_info.pinned_digest
        if installed_digest is None and image_id:
            installed_digest = self.registry_digest(image_id, local_info.ref)
        installed: SignatureResult | None = None
        if installed_digest:
            installed = self.signature_checker.check(
                local_info.index_name, local_info.name, installed_digest, token=token
            )
        if not update_available or local_info.pinned_digest:
            return SignatureReport(installed, installed) if installed else None
        latest_digest: str | None = approved_digest(latest_info)
        if latest_digest is None:
            return None
        report = SignatureReport(
            self.signature_checker.check(local_info.index_name, local_info.name, latest_digest, token=token), installed
        )
        if report.change:
            self.log_signature_change(name, latest_digest, report, logger)
        return report

    def log_signature_change(self, name: str, digest: str, report: SignatureReport, logger: Any) -> None:
        """Once for each new image, rather than at every scan"""
        if f"{name}@{digest}" in self.logged_signature_changes:
            return
        self.logged_signature_changes.add(f"{name}@{digest}")
        message: str = {
            SignatureChange.MISSING: "New image isn't signed, though the installed one is",
            SignatureChange.UNVERIFIED: "Signature of new image can't be verified, though the installed one's was",
        }.get(cast("SignatureChange", report.change), "New image isn't signed by the same signer as the installed one")
        logger.warning(
            f"{message}. The publisher may have changed how they build it, so check with them before updating",
            digest=digest,
            signers=[s["identity"] for s in report.latest.signer_dicts()],
            installed_signers=[s["identity"] for s in report.installed.signer_dicts()] if report.installed else [],
        )

    def check_hold(
        self, name: str, digest: str | None, update_available: bool, cooldown: CooldownStatus | None, logger: Any
    ) -> Hold | None:
        """Whether an update has to wait, for containers on Auto, and on Passive unless `hold_passive` is off

        Only the tag's current digest is ever considered. One it has already moved on from isn't installed when its
        own cooldown ends, as a release replaced that quickly may well have been withdrawn.
        """
        if digest is None:
            # nothing learned from the registry this time, and without a digest there's no update to hold
            return None
        rejected: RolledBack | None = self.update_history.rejected(name, digest)
        if update_available and rejected:
            self.update_history.release_hold(name)
            return Hold(HoldReason.ROLLED_BACK, since=parse_timestamp(rejected.when))
        if not update_available or cooldown is None or not cooldown.enforced or not cooldown.active():
            self.update_history.release_hold(name)
            return None
        since: dt.datetime = self.update_history.hold(name)
        if utcnow() - since > cooldown.duration * LONG_HOLD_COOLDOWNS and name not in self.warned_long_holds:
            self.warned_long_holds.add(name)
            logger.warning(
                "Updates held since %s, as new images keep arriving within the %s cooldown. "
                "Set a shorter `updates2mqtt.cooldown` on this container, or use a tag that changes less often",
                iso(since),
                cooldown.policy,
            )
        return Hold(HoldReason.COOLDOWN, since=since, until=cooldown.until)

    def log_hold(self, name: str, hold: Hold, latest_info: DockerImageInfo, version: str, logger: Any) -> None:
        """Say that a new image was found but not installed, once for each image rather than at every scan"""
        digest: str | None = approved_digest(latest_info)
        if digest is None or self.logged_holds.get(name) == digest:
            return
        self.logged_holds[name] = digest
        if hold.reason == HoldReason.COOLDOWN:
            logger.info(
                "New image found, held by cooldown until %s",
                iso(hold.until),
                version=version,
                digest=digest,
            )
        else:
            logger.info(
                "Image was rolled back before, so held until there's a newer one", version=version, digest=digest
            )

    def pull_image(self, image_ref: str, platform: str | None) -> "Image":
        return self.client.images.pull(image_ref, platform=platform, all_tags=False)

    def full_repo_path(self, compose_path: str | None, git_repo_path: str | None) -> Path:
        if compose_path is None or git_repo_path is None:
            raise ValueError("Unexpected null paths")
        if compose_path and not Path(git_repo_path).is_absolute():
            return Path(compose_path) / git_repo_path
        return Path(git_repo_path)

    async def build(self, discovery: Discovery) -> bool:
        logger = self.log.bind(container=discovery.name, action="build")
        service_info: DockerServiceDetails | None = cast("DockerServiceDetails|None", discovery.installation_detail)

        if not service_info or not service_info.compose_path:
            logger.warning("No service_info available on compose")
            return False
        logger.info("Building", compose_path=service_info.compose_path, service=service_info.compose_service)
        return await self.execute_compose(
            command=DockerComposeCommand.BUILD,
            args=[],
            service=service_info.compose_service,
            cwd=service_info.compose_path,
            logger=logger,
            project=service_info.compose_project,
        )

    def compose_up_args(self) -> list[str]:
        return [arg for arg in COMPOSE_UP_ARGS if self.compose_yes or arg != COMPOSE_YES]

    def compose_args(
        self, command: DockerComposeCommand, args: list[str], service: str | None, project: str | None = None
    ) -> list[str]:
        cmd: list[str] = ["docker-compose"] if self.cfg.compose_version == "v1" else ["docker", "compose"]
        if project:
            # project name may differ from directory name, e.g. `-p` or Portainer stacks
            cmd.extend(["-p", project])
        cmd.append(command.value)
        cmd.extend(args)
        if service:
            cmd.append(service)
        return cmd

    async def execute_compose(
        self,
        command: DockerComposeCommand,
        args: list[str],
        service: str | None,
        cwd: str | None,
        logger: structlog.BoundLogger,
        project: str | None = None,
    ) -> bool:
        if not cwd or not Path(cwd).is_dir():
            logger.warning("Compose path %s not visible in this container, skipped %s", cwd, command)
            return False

        cmd: list[str] = self.compose_args(command, args, service, project)
        logger.info("Executing %s", " ".join(cmd))
        result: ProcessResult = await run_process(cmd, cwd=cwd, timeout=COMPOSE_TIMEOUT)
        if result.ok:
            logger.info(f"{command.value} via compose successful")
            logger.debug("compose output", stdout=result.stdout, stderr=result.stderr)
            return True
        if self.cfg.compose_version != "v1" and (
            "unknown command: docker compose" in result.stderr or "'compose' is not a docker command" in result.stderr
        ):
            logger.warning("docker compose set to wrong version, seems like v1 installed")
            self.cfg.compose_version = "v1"
        elif COMPOSE_YES in args and is_unknown_flag(result.stderr, COMPOSE_YES):
            logger.info("Compose too old for %s, retrying without it", COMPOSE_YES)
            self.compose_yes = False
            return await self.execute_compose(
                command, [arg for arg in args if arg != COMPOSE_YES], service, cwd, logger, project=project
            )
        logger.warning(f"{command.value} failed: %s", result.returncode, stderr=result.stderr[-2000:])
        return False

    async def restart(self, discovery: Discovery) -> bool:
        logger = self.log.bind(container=discovery.name, action="restart")
        installed_info: DockerImageInfo | None = cast("DockerImageInfo|None", discovery.current_detail)
        service_info: DockerServiceDetails | None = cast("DockerServiceDetails|None", discovery.installation_detail)

        if service_info is None:
            return False

        recreate: Callable[[], Awaitable[bool]]
        via_portainer: bool = False
        portainer: PortainerClient | None = self.portainer
        stack_id: str | None = service_info.portainer_stack_id
        if self.use_portainer(service_info, installed_info) and portainer and stack_id:
            logger.info("Recreating via Portainer stack %s", stack_id)
            via_portainer = True

            async def redeploy() -> bool:
                # Portainer client is blocking, and waits for the deployment to finish
                return await asyncio.to_thread(portainer.redeploy, stack_id)

            recreate = redeploy
        else:
            recreate = partial(
                self.execute_compose,
                command=DockerComposeCommand.UP,
                args=self.compose_up_args(),
                service=service_info.compose_service,
                cwd=service_info.compose_path,
                logger=logger,
                project=service_info.compose_project,
            )

        if self.is_self(installed_info, service_info) and self.self_bounce is not None:
            logger.warning("Attempting to self-bounce, deferring recreation by %ss", SELF_BOUNCE_DELAY)
            self.self_bounce.set()
            # Deferred so that the in-flight command handling can finish and publish
            # the final (non in-progress) state before this container is stopped/replaced.
            self.spawn(
                self.self_bounce_recreate(discovery.name, service_info, recreate, via_portainer), name="self-bounce"
            )
            return True

        async with self.project_lock(service_info):
            return await recreate()

    def is_self(self, installed_info: DockerImageInfo | None, service_info: DockerServiceDetails) -> bool:
        return bool(
            installed_info
            and (
                "ghcr.io/rhizomatics/updates2mqtt" in installed_info.ref
                or (service_info.git_repo_path and service_info.git_repo_path.endswith("updates2mqtt"))
            )
        )

    async def self_bounce_recreate(
        self,
        container_name: str,
        service_info: DockerServiceDetails,
        recreate: Callable[[], Awaitable[bool]],
        via_portainer: bool,
    ) -> None:
        """Recreate this app's own container, from somewhere that survives this container being stopped

        Compose run in this container is killed when compose stops the container, before the replacement
        is started, so a short-lived helper container runs it instead. Portainer redeploys server side.
        """
        logger: Any = self.log.bind(container=container_name, action="self_bounce")
        recreated: bool = False
        try:
            await asyncio.sleep(SELF_BOUNCE_DELAY)
            await self.drain_other_updates(container_name, logger)
            async with self.project_lock(service_info):
                if via_portainer:
                    logger.info("Recreating self via Portainer")
                    recreated = await recreate()
                else:
                    helper: Container | None = await asyncio.to_thread(
                        self.launch_self_bounce_helper, service_info, logger
                    )
                    if helper is not None:
                        await self.wait_for_self_bounce_helper(helper, logger)
                    else:
                        logger.warning(
                            "Recreating from inside this container, which may be interrupted as it is stopped"
                        )
                        recreated = await recreate()
            if recreated:
                # the replacement container may already be up, and this one is about to be stopped
                return
            logger.error("Self-bounce did not recreate this container, continuing on current version")
        except asyncio.CancelledError:
            # normally shutdown as the helper or Portainer stops this container
            raise
        except Exception as e:
            e.add_note("Self-bounce of the updates2mqtt container")
            logger.exception("Self-bounce failed, continuing on current version")
        if self.self_bounce is not None:
            self.self_bounce.clear()

    async def drain_other_updates(self, container_name: str, logger: Any) -> None:
        """Wait for other in-flight updates, which would be killed part way through as this container stops"""
        deadline: float = time.monotonic() + SELF_BOUNCE_DRAIN_TIMEOUT
        others: set[str] = self.active_updates - {container_name}
        if others:
            logger.info("Waiting for %s other updates to finish before self-bounce: %s", len(others), sorted(others))
        while others:
            if time.monotonic() >= deadline or self.stopped.is_set():
                logger.warning("Self-bounce proceeding with updates still in progress: %s", sorted(others))
                return
            await asyncio.sleep(SELF_BOUNCE_DRAIN_INTERVAL)
            others = self.active_updates - {container_name}

    def own_container(self) -> Container | None:
        """The container this app is running in, if any"""
        candidates: list[str] = []
        try:
            candidates.extend(CONTAINER_ID_RE.findall(Path("/proc/self/mountinfo").read_text()))
        except OSError:
            pass
        if Path("/.dockerenv").exists():
            # hostname defaults to the short container id, unless overridden in compose
            candidates.append(socket.gethostname())
        for candidate in dict.fromkeys(candidates):
            try:
                return self.client.containers.get(candidate)
            except docker.errors.APIError:
                continue
        return None

    def launch_self_bounce_helper(self, service_info: DockerServiceDetails, logger: Any) -> Container | None:
        """Start a detached container, from this one's image and mounts, to run `compose up` on this service"""
        if not service_info.compose_path_found:
            logger.info("Compose path not visible, no helper can recreate this container")
            return None
        own: Container | None = self.own_container()
        if own is None or not own.attrs:
            logger.info("Unable to identify this container, no helper can recreate it")
            return None
        host_config: dict[str, Any] = own.attrs.get("HostConfig") or {}
        config: dict[str, Any] = own.attrs.get("Config") or {}
        image_id: str | None = own.attrs.get("Image")
        if not image_id or not own.id:
            logger.info("No image found for this container, no helper can recreate it")
            return None
        own_name: str = own.name or own.id[:12]
        cmd: list[str] = self.compose_args(
            DockerComposeCommand.UP, self.compose_up_args(), service_info.compose_service, service_info.compose_project
        )
        try:
            helper: Container = self.client.containers.run(
                image_id,
                entrypoint=cmd[:1],
                command=cmd[1:],
                working_dir=service_info.compose_path,
                # same docker socket, compose and git paths as this container
                volumes_from=[own.id],
                environment={k: v for k in DOCKER_CLIENT_ENV_VARS if (v := os.environ.get(k))},
                network_mode=host_config.get("NetworkMode") or None,
                user=config.get("User") or None,
                group_add=host_config.get("GroupAdd") or None,
                labels={SELF_BOUNCE_HELPER_LABEL: own_name, "updates2mqtt.ignore": "true"},
                name=f"{own_name}_self_update_{int(time.time())}",
                detach=True,
            )
        except docker.errors.APIError as e:
            logger.warning("Unable to start self-bounce helper container: %s", e)
            return None
        logger.info("Started helper container %s to recreate this container: %s", helper.name, " ".join(cmd))
        return helper

    async def wait_for_self_bounce_helper(self, helper: Container, logger: Any) -> None:
        """Only returns if this container survives the helper, i.e. it wasn't recreated"""
        deadline: float = time.monotonic() + COMPOSE_TIMEOUT
        while time.monotonic() < deadline:
            await asyncio.sleep(RECREATE_WAIT_INTERVAL)
            try:
                await asyncio.to_thread(helper.reload)
            except docker.errors.NotFound:
                logger.warning("Self-bounce helper container removed before finishing")
                return
            if helper.status in ("exited", "dead"):
                await asyncio.to_thread(self.report_self_bounce_helper, helper)
                return
        logger.warning("Self-bounce helper still running after %ss", COMPOSE_TIMEOUT)

    def report_self_bounce_helper(self, helper: Container) -> None:
        """Log the result of a finished helper, and remove it"""
        logger: Any = self.log.bind(action="self_bounce", helper=helper.name)
        exit_code: int | None = (helper.attrs.get("State") or {}).get("ExitCode")
        output: str = ""
        try:
            output = helper.logs(tail=50).decode("utf-8", errors="replace")
        except docker.errors.APIError:
            pass
        if exit_code == 0:
            logger.info("Self-bounce helper completed", exit_code=exit_code)
            logger.debug("Self-bounce helper output", output=output)
        else:
            logger.warning("Self-bounce helper failed", exit_code=exit_code, output=output)
        try:
            helper.remove()
        except docker.errors.APIError as e:
            logger.debug("Unable to remove helper: %s", e)

    def clean_self_bounce_helpers(self) -> None:
        """Report and remove helpers left behind by a previous instance recreating itself"""
        try:
            helpers: list[Container] = self.client.containers.list(
                all=True, filters={"label": SELF_BOUNCE_HELPER_LABEL, "status": "exited"}
            )
        except docker.errors.APIError as e:
            self.log.debug("Unable to list self-bounce helpers: %s", e)
            return
        for helper in helpers:
            self.report_self_bounce_helper(helper)

    def use_portainer(self, service_info: DockerServiceDetails, installed_info: DockerImageInfo | None) -> bool:
        """Portainer redeploy only when compose can't be run directly"""
        return (
            self.portainer is not None
            and not service_info.compose_path_found
            and service_info.portainer_stack_id is not None
            and not is_portainer_image(installed_info.ref if installed_info else None)
        )

    async def rescan(self, discovery: Discovery) -> Discovery | None:
        logger: Any = self.log.bind(container=discovery.name, action="rescan")
        try:
            c: Container = await asyncio.to_thread(self.client.containers.get, discovery.source_name)
            if c:
                rediscovery: Discovery | None = await self.analyze_off_loop(
                    c, discovery.session, previous_discovery=discovery
                )
                if rediscovery and not rediscovery.throttled:
                    self.discoveries[rediscovery.name] = rediscovery
                    return rediscovery
            logger.warning("Unable to find container for rescan")
        except docker.errors.NotFound:
            logger.warning("Container not found in Docker")
        except docker.errors.APIError as e:
            e.add_note(f"Container: {discovery.name}")
            logger.exception("Docker API error retrieving container")
        return None

    async def analyze_off_loop(
        self, c: Container, session: str, previous_discovery: Discovery | None = None
    ) -> Discovery | None:
        """Analysis makes blocking registry, GitHub, Docker and git calls, so runs in a worker thread

        One at a time, as the enrichers, throttler and API stats aren't safe to share across threads
        """
        async with self.analysis_lock:
            return await asyncio.to_thread(self.analyze, c, session, previous_discovery)

    def analyze(self, c: Container, session: str, previous_discovery: Discovery | None = None) -> Discovery | None:
        logger = self.log.bind(container=c.name, action="analyze")

        if c.attrs is None or not c.attrs:
            logger.warning("No container attributes found, discovery rejected")
            return None
        if c.name is None:
            logger.warning("No container name found, discovery rejected")
            return None

        if not Selection(self.cfg.container_select, c.name):
            logger.debug("Container ignored by container_select")
            return None

        image_ref: str | None = (c.attrs.get("Config") or {}).get("Image")
        try:
            _ = c.image  # looked up in Docker each time
        except docker.errors.ImageNotFound:
            # without it, there's no telling which labels and env vars came from the image, so can't be trusted
            logger.warning(
                "Container skipped, as its image has been removed or rebuilt. Recreate the container to check it again",
                image=image_ref,
            )
            return None
        customization: ContainerCustomization = ContainerCustomization(
            c, trust_image=is_trusted_image(image_ref, self.trusted_images)
        )
        if customization.ignore:
            logger.info("Container ignored due to UPD2MQTT_IGNORE setting")
            return None

        if customization.update == UpdatePolicy.AUTO:
            logger.debug("Auto update policy detected")
        update_policy: UpdatePolicy = customization.update or UpdatePolicy.PASSIVE

        local_info: DockerImageInfo
        service_info: DockerServiceDetails

        try:
            local_info, service_info = self.local_info_builder.build_image_info(c)
            service_info.git_repo_path = customization.git_repo_path
            if (
                service_info.git_repo_path
                and service_info.compose_path
                and not git_repo_allowed(
                    self.full_repo_path(service_info.compose_path, service_info.git_repo_path), self.cfg.git_repo_roots
                )
            ):
                if c.name not in self.warned_repo_paths:
                    self.warned_repo_paths.add(c.name)
                    logger.warning(
                        "Git repo path %s is outside the configured git_repo_roots, ignored", service_info.git_repo_path
                    )
                service_info.git_repo_path = None

            if local_info.local_build and service_info.git_repo_path:
                local_info.forget_oci_labels()
            pkg_info: PackageUpdateInfo = self.package_metadata(local_info, service_info)

            version_policy: VersionPolicy
            if customization.version_policy:
                logger.debug("Overriding version_policy to local customization: %s", customization.version_policy)
                version_policy = customization.version_policy
            elif self.cfg.version_policy == VersionPolicy.AUTO and pkg_info.docker:
                logger.debug(
                    "Version policy, pkg level %s, config level: %s",
                    pkg_info.docker.version_policy,
                    self.cfg.version_policy,
                )
                version_policy = pkg_info.docker.version_policy or self.cfg.version_policy
            else:
                logger.debug("Version policy, fixed config level: %s", self.cfg.version_policy)
                version_policy = self.cfg.version_policy

            registry_selection = Selection(self.cfg.registry_select, local_info.index_name)
            latest_info: DockerImageInfo
            if local_info.pinned:
                logger.debug("Skipping registry fetch for local pinned image, %s", local_info.ref)
                latest_info = local_info.reuse()
            elif registry_selection and local_info.ref and not local_info.local_build:
                if self.cfg.registry.api == RegistryAPI.DOCKER_CLIENT:
                    latest_info = self.docker_client_image_lookup.lookup(local_info)
                elif self.cfg.registry.api == RegistryAPI.OCI_V2:
                    latest_info = self.registry_image_lookup.lookup(local_info, token=customization.registry_token)
                elif self.cfg.registry.api == RegistryAPI.OCI_V2_MINIMAL:
                    latest_info = self.registry_image_lookup.lookup(
                        local_info, token=customization.registry_token, minimal=True
                    )
                else:  # assuming RegistryAPI.DISABLED
                    logger.debug(f"Skipping registry check, disabled in config {self.cfg.registry.api}")
                    latest_info = local_info.reuse()
            elif local_info.local_build:
                # assume its a locally built image if no RepoDigests available
                latest_info = local_info.reuse()
                latest_info.short_digest = None
                latest_info.image_digest = None
                latest_info.config_digest = None
            else:
                logger.debug("Registry selection rules suppressed metadata lookup")
                latest_info = local_info.reuse()

            pinned_level: PinnedReleases = customization.pinned_releases or self.cfg.pinned_releases
            throttled: bool = latest_info.throttled
            unchecked: bool = latest_info.unchecked
            last_answer: RegistryAnswer | None = self.last_answers.get(c.name)
            if last_answer and (last_answer.ref, last_answer.image_id, last_answer.pinned_level) != (
                local_info.ref,
                c.attrs.get("Image"),
                pinned_level,
            ):
                # another image is installed since, which may be this update, or newer than it
                last_answer = None
            if unchecked and last_answer:
                # an update already found is most likely still there, so isn't withdrawn
                logger.debug("Registry not available, using its last answer", image_ref=local_info.ref)
                error: str | None = latest_info.error
                latest_info = copy.copy(last_answer.latest)
                latest_info.error = error

            release_info: ReleaseDetail | None = self.release_detail(latest_info, pkg_info, customization, logger)
            newer_info: DockerImageInfo | None = None
            if (
                pinned_level != PinnedReleases.OFF
                and registry_selection
                and not local_info.local_build
                and self.cfg.registry.api in (RegistryAPI.OCI_V2, RegistryAPI.OCI_V2_MINIMAL)
            ):
                newer_info = self.registry_image_lookup.newer_release(
                    local_info,
                    pinned_level,
                    token=customization.registry_token,
                    minimal=self.cfg.registry.api == RegistryAPI.OCI_V2_MINIMAL,
                    known=last_answer.newer if last_answer else None,
                )
            if not unchecked:
                self.last_answers[c.name] = RegistryAnswer(
                    local_info.ref, c.attrs.get("Image"), pinned_level, latest_info, newer_info
                )

            if self.cfg.allow_build and service_info.git_repo_path and service_info.compose_path:
                # git reads the repo's own config, so only run it where local builds are wanted
                full_repo_path: Path = self.full_repo_path(service_info.compose_path, service_info.git_repo_path)
                service_info.git_local_timestamp = git_iso_timestamp(full_repo_path, Path(self.node_cfg.git_path))

            can_pull: bool = (
                self.cfg.allow_pull
                and not local_info.local_build
                and local_info.ref is not None
                and local_info.ref != ""
                and (local_info.short_digest is not None or latest_info.short_digest is not None)
            )
            if self.cfg.allow_pull and not can_pull:
                logger.debug(
                    f"Pull unavailable, ref:{local_info.ref},local:{local_info.short_digest},latest:{latest_info.short_digest}"
                )

            can_build: bool = False
            if self.cfg.allow_build:
                can_build = service_info.git_repo_path is not None and service_info.compose_path is not None
                if not can_build:
                    if service_info.git_repo_path is not None:
                        logger.debug(
                            "Local build ignored for git_repo_path=%s because no compose_path",
                            service_info.git_repo_path,
                        )
                else:
                    full_repo_path = self.full_repo_path(service_info.compose_path, service_info.git_repo_path)
                    if local_info.local_build and full_repo_path:
                        git_versionish = git_local_digest(full_repo_path, Path(self.node_cfg.git_path))
                        if git_versionish:
                            local_info.git_digest = git_versionish
                            logger.debug("Git digest for local code %s", git_versionish)

                            behind_count: int = git_check_update_available(full_repo_path, Path(self.node_cfg.git_path))
                            if behind_count > 0:
                                latest_info.git_digest = f"{git_versionish}+{behind_count}"
                                logger.info("Git update available, generating version %s", latest_info.git_digest)
                            else:
                                logger.debug(f"Git update not available, local repo:{full_repo_path}")
                                latest_info.git_digest = git_versionish

            can_restart: bool = self.cfg.allow_restart and (
                service_info.compose_path_found or self.use_portainer(service_info, local_info)
            )
            if self.cfg.allow_restart and service_info.compose_path and not can_restart and previous_discovery is None:
                if service_info.portainer_stack_id:
                    logger.warning(
                        "Compose path %s is inside Portainer's data volume (stack %s), "
                        "configure Portainer API access to allow restart",
                        service_info.compose_path,
                        service_info.portainer_stack_id,
                    )
                else:
                    logger.warning(
                        "Compose path %s not visible in this container, map it as a volume to allow restart",
                        service_info.compose_path,
                    )

            if can_pull:
                update_type = "Docker Image"
            elif can_build:
                update_type = "Docker Build"
            else:
                update_type = "Unavailable"

            # can_pull,can_build etc are only info flags
            # the HASS update process is driven by comparing current and available versions

            public_installed_version: str
            public_latest_version: str
            version_basis: str
            public_installed_version, public_latest_version, version_basis = select_versions(
                version_policy, local_info, latest_info
            )

            hold_passive: bool = (
                self.cfg.hold_passive if customization.hold_passive is None else customization.hold_passive
            )
            hold_updates: bool = update_policy == UpdatePolicy.AUTO or hold_passive
            cooldown, tag_move = self.supply_chain_checks(
                customization,
                local_info,
                latest_info,
                release_info,
                public_installed_version != public_latest_version,
                logger,
                enforce=hold_updates,
            )
            name: str = c.name
            hold: Hold | None = None
            if hold_updates and not local_info.pinned_digest:
                hold = self.check_hold(
                    name,
                    approved_digest(latest_info),
                    public_installed_version != public_latest_version,
                    cooldown,
                    logger,
                )
                if hold is not None:
                    self.log_hold(name, hold, latest_info, public_latest_version, logger)

            signature: SignatureReport | None = None
            if registry_selection and self.cfg.registry.api != RegistryAPI.DISABLED:
                signature = self.check_signature(
                    name,
                    c.attrs.get("Image"),
                    local_info,
                    latest_info,
                    public_installed_version != public_latest_version,
                    customization.registry_token,
                    logger,
                )

            pinned_release: PinnedRelease | None = None
            if newer_info is not None:
                pinned_release = pinned_release_of(local_info, newer_info, pinned_level)
            if pinned_release is not None and public_installed_version == public_latest_version:
                # nothing to install, so the newer release is shown, though only a compose file change can install it
                pinned_release.advised = True
                public_installed_version, public_latest_version = pinned_release.installed, pinned_release.latest
                version_basis = "pinned-release"
                release_info = self.release_detail(cast("DockerImageInfo", newer_info), pkg_info, customization, logger)
                if release_info is None:
                    release_info = ReleaseDetail(local_info.name)
                release_info.summary = "\n\n".join(filter(None, [pinned_release.note(), release_info.summary]))
                logger.info(
                    "Newer release than pinned version", pinned=pinned_release.installed, newer=pinned_release.latest
                )

            update_kind: UpdateKind = classify_update(
                local_info, pinned_release, public_installed_version != public_latest_version
            )
            if update_kind == UpdateKind.REBUILD:
                if release_info is None:
                    release_info = ReleaseDetail(local_info.name)
                release_info.summary = "\n\n".join(filter(None, [rebuild_note(local_info), release_info.summary]))

            publish_policy: PublishPolicy = PublishPolicy.HOMEASSISTANT
            img_ref_selection = Selection(self.cfg.image_ref_select, local_info.ref)
            version_selection = Selection(self.cfg.version_select, latest_info.version)
            if not img_ref_selection or not version_selection:
                self.log.info(
                    "Excluding from HA Discovery for include/exclude rule: %s, %s", local_info.ref, latest_info.version
                )
                publish_policy = PublishPolicy.MQTT

            discovery: Discovery = Discovery(
                self,
                c.name,
                session,
                node=self.node_cfg.name,
                entity_picture_url=customization.picture or pkg_info.logo_url,
                display_name=customization.name,
                current_version=public_installed_version,
                publish_policy=publish_policy,
                update_policy=update_policy,
                version_policy=version_policy,
                version_basis=version_basis,
                latest_version=public_latest_version,
                device_icon=self.cfg.device_icon,
                can_pull=can_pull,
                update_type=update_type,
                can_build=can_build,
                can_restart=can_restart,
                status=(c.status == "running" and "on") or "off",
                throttled=throttled,
                unchecked=unchecked,
                previous=previous_discovery,
                release_detail=release_info,
                installation_detail=service_info,
                current_detail=local_info,
                latest_detail=latest_info,
                cooldown=cooldown,
                tag_move=tag_move,
                pinned_release=pinned_release,
                update_kind=update_kind,
                hold=hold,
                rollback=self.update_history.rollback_point(name, c.attrs.get("Image")),
                signature=signature,
            )
            logger.debug("Analyze generated discovery: %s", discovery)
            return discovery
        except Exception as e:
            # not the container attrs, which hold its environment, and so often other services' secrets
            image_ref = (c.attrs.get("Config") or {}).get("Image")
            e.add_note(f"Container: {c.name}, image_ref: {image_ref}")
            logger.exception("Docker Discovery Failure", image_ref=image_ref)
        logger.debug("Analyze returned empty discovery")
        return None

    def release_detail(
        self,
        image_info: DockerImageInfo,
        pkg_info: PackageUpdateInfo,
        customization: ContainerCustomization,
        logger: Any,
    ) -> ReleaseDetail | None:
        """Source and release notes for an image from the registry"""
        release_info: ReleaseDetail | None = self.release_enricher.enrich(
            image_info,
            source_repo_url=pkg_info.source_repo_url,
            notes_url=customization.relnotes or pkg_info.release_notes_url,
        )
        logger.debug("Enriched release info: %s", release_info)

        if image_info.image_digest and release_info:
            if self.github_enricher and release_info.source_platform == SOURCE_PLATFORM_GITHUB:
                self.github_enricher.enrich(image_info, release_info)
            else:
                self.log.debug("Not a github release or no github configured")
        return release_info

    # def version(self, c: Container, version_type: str):
    #    metadata_version: str = c.labels.get("org.opencontainers.image.version")
    #    metadata_revision: str = c.labels.get("org.opencontainers.image.revision")

    async def scan(self, session: str, shuffle: bool = True) -> AsyncGenerator[Discovery]:
        logger = self.log.bind(session=session, action="scan", source=self.source_type)
        containers: int = 0
        results: int = 0
        throttled: int = 0

        if not await asyncio.to_thread(self.connect):
            logger.info("Skipping scan, Docker unavailable", diagnosis=self.diagnosis)
            return
        try:
            targets: list[Container] = await asyncio.to_thread(self.client.containers.list, ignore_removed=True)
        except docker.errors.APIError:
            raise
        except (docker.errors.DockerException, OSError) as e:
            # not an API error, so the daemon itself couldn't be reached, e.g. a requests ConnectionError
            self.disconnected(e)
            return
        if shuffle:
            random.shuffle(targets)
        logger.debug("Starting scanning %s containers", len(targets))
        for c in targets:
            logger.debug("Analyzing container", container=c.name)
            if self.stopped.is_set():
                logger.info(f"Shutdown detected, aborting scan at {c}")
                break
            if is_compose_recreate_name(c):
                logger.debug("Skipping container being recreated by compose", container=c.name)
                continue
            containers = containers + 1
            result: Discovery | None = await self.analyze_off_loop(c, session)
            if result:
                logger.debug("Analyzed container", result_name=result.name, throttled=result.throttled)
                self.discoveries[result.name] = result
                results = results + 1
                throttled += 1 if result.throttled else 0
                yield result
            else:
                logger.debug("No result from analysis", container=c.name)
        if not self.stopped.is_set():
            await self.forget_removed_containers({c.name for c in targets})
        await asyncio.to_thread(self.remove_retired_images)
        logger.info("Completed", container_count=containers, throttled_count=throttled, result_count=results)

    async def forget_removed_containers(self, scanned: set[str | None]) -> None:
        """Drop containers that no longer exist, so that their topics are cleaned away after the scan

        One that's only stopped is kept, although it isn't scanned, as it's still there to be started again
        """
        missing: list[Discovery] = [d for d in self.discoveries.values() if d.source_name not in scanned]
        if not missing:
            return
        try:
            existing: list[Container] = await asyncio.to_thread(
                self.client.containers.list, all=True, ignore_removed=True
            )
        except (docker.errors.DockerException, OSError) as e:
            self.log.warning("Unable to check for removed containers, keeping them until the next scan: %s", e)
            return
        names: set[str] = {
            # part way through being recreated by compose, so about to be back
            c.name.split("_", 1)[1] if is_compose_recreate_name(c) else c.name
            for c in existing
            if c.name
        }
        for discovery in missing:
            # an update removes the container before creating its replacement
            if discovery.source_name not in names and discovery.name not in self.active_updates:
                self.log.info("Container no longer exists, removing its topics", container=discovery.source_name)
                self.discoveries.pop(discovery.name, None)
                self.last_answers.pop(discovery.source_name, None)

    async def command(
        self,
        discovery_name: str,
        command: str,
        on_update_start: Callable[[Discovery], None],
        on_update_end: Callable[[Discovery], None],
        trigger: UpdateTrigger = UpdateTrigger.COMMAND,
    ) -> bool:
        logger = self.log.bind(container=discovery_name, action="command", command=command)
        logger.info("Executing Command")
        discovery: Discovery | None = None
        updated: bool = False
        in_progress: Discovery | None = None
        try:
            discovery = self.resolve(discovery_name)
            if not discovery:
                logger.warning("Unknown entity", entity=discovery_name)
            elif command not in (COMMAND_INSTALL, COMMAND_ROLLBACK):
                logger.warning("Unknown command")
            elif self.is_self_bouncing():
                # this container is about to be replaced, which would kill the update part way through
                logger.warning("Self update pending, command ignored")
            elif not self.available:
                logger.warning("Docker unavailable, command ignored", diagnosis=self.diagnosis)
            elif command == COMMAND_ROLLBACK and discovery.rollback is None:
                logger.warning("No update to roll back")
            elif trigger == UpdateTrigger.AUTO and discovery.hold is not None:
                logger.info("Automatic update held, command ignored", **discovery.hold.as_dict())
            elif command == COMMAND_ROLLBACK or discovery.can_update:
                rediscovery: Discovery | None = None
                # shown as installing while queued for a free update slot
                on_update_start(discovery)
                in_progress = discovery
                self.active_updates.add(discovery_name)
                try:
                    async with self.update_slots:
                        logger.info("Starting %s ...", command)
                        apply = self.rollback if command == COMMAND_ROLLBACK else self.update
                        if await apply(discovery, trigger):
                            logger.debug("Rescanning ...")
                            rediscovery = await self.rescan(discovery)
                            updated = rediscovery is not None and not rediscovery.throttled
                            logger.info("Rescanned, updated:%s", updated)
                        else:
                            logger.info("Rescan with no result")
                finally:
                    self.active_updates.discard(discovery_name)
                in_progress = rediscovery or discovery
                on_update_end(in_progress)
                in_progress = None
            else:
                logger.warning("Update not supported for this container")
        except Exception as e:
            e.add_note(f"Container: {discovery_name}, command: {command}")
            logger.exception("Failed to handle", discovery_name=discovery_name, command=command)
        finally:
            if in_progress:
                on_update_end(in_progress)
        return updated

    def resolve(self, discovery_name: str) -> Discovery | None:
        return self.discoveries.get(discovery_name)

    def package_metadata(self, image_info: DockerImageInfo, service_info: DockerServiceDetails) -> PackageUpdateInfo:
        """Package metadata, for a local build from the git remote it was built from, otherwise from the image name

        A local build's image is named by compose, e.g. `anpr2mqtt-anpr2mqtt`, so won't match a package's image name
        """
        if (
            self.cfg.allow_build
            and image_info.local_build
            and service_info.git_repo_path is not None
            and service_info.compose_path is not None
        ):
            # git reads the repo's own config, so only run it where local builds are wanted
            repo_path: Path = self.full_repo_path(service_info.compose_path, service_info.git_repo_path)
            remote_url: str | None = git_remote_url(repo_path, Path(self.node_cfg.git_path))
            if remote_url:
                for enricher in self.pkg_enrichers:
                    pkg_info: PackageUpdateInfo | None = enricher.enrich_from_source(remote_url)
                    if pkg_info is not None:
                        return pkg_info
        return self.default_metadata(image_info)

    def default_metadata(self, image_info: DockerImageInfo) -> PackageUpdateInfo:
        for enricher in self.pkg_enrichers:
            pkg_info: PackageUpdateInfo | None = enricher.enrich(image_info)
            if pkg_info is not None:
                return pkg_info
        raise ValueError("No enricher could provide metadata, not even default enricher")


def is_compose_recreate_name(container: Container) -> bool:
    """Compose renames the old container to `<12 char id>_<name>` while recreating it"""
    name: Any = container.name
    container_id: Any = container.id
    if not isinstance(name, str) or not isinstance(container_id, str) or len(container_id) < 12:
        return False
    return name.startswith(f"{container_id[:12]}_")


def comparable_digests(installed: DockerImageInfo, latest: DockerImageInfo) -> tuple[str | None, str | None]:
    """Short digests of the same kind for installed and latest

    A local image id is its config digest, while a registry lookup's image digest is its manifest digest,
    so compare config digests where both are known, otherwise the short digests
    """
    if installed.config_digest and latest.config_digest:
        return installed.condense_digest(installed.config_digest), latest.condense_digest(latest.config_digest)
    return installed.short_digest, latest.short_digest


def pinned_release_of(
    installed: DockerImageInfo, newer: DockerImageInfo, level: PinnedReleases
) -> PinnedRelease | None:
    """Describe a newer release than the installed pinned version, with the image ref to change the compose file to"""
    current: VersionTag | None = installed.pinned_version
    if current is None or newer.tag is None:
        return None
    image_ref: str = f"{untagged_ref(installed.ref)}:{newer.tag}"
    if installed.pinned_digest and newer.image_digest:
        image_ref = f"{image_ref}@{newer.image_digest}"
    installed_digest, newer_digest = comparable_digests(installed, newer)
    return PinnedRelease(
        installed=current.tag,
        latest=newer.tag,
        level=str(level),
        image_ref=image_ref,
        digest=newer.image_digest,
        same_content=installed_digest is not None and installed_digest == newer_digest,
    )


def classify_update(
    installed: DockerImageInfo, pinned_release: PinnedRelease | None, update_available: bool
) -> UpdateKind:
    """Tell a new image for the same tag, release or floating, from a newer release under another tag"""
    if pinned_release is not None and pinned_release.advised:
        return UpdateKind.PINNED_RELEASE_SAME_IMAGE if pinned_release.same_content else UpdateKind.PINNED_RELEASE
    if not update_available:
        return UpdateKind.NONE
    if installed.local_build:
        return UpdateKind.BUILD
    version: VersionTag | None = VersionTag.parse(installed.tag)
    if version is not None and version.is_release:
        return UpdateKind.REBUILD
    return UpdateKind.FLOATING_TAG


def rebuild_note(installed: DockerImageInfo) -> str:
    """Markdown for the release summary, as the version shown may not change, only the digest"""
    return f"**New image for {installed.tag}.** The same release rebuilt, for example with a newer base image."


def select_versions(
    version_policy: VersionPolicy, installed: DockerImageInfo, latest: DockerImageInfo
) -> tuple[str, str, str]:
    """Pick the best version string to display based on the version policy and available data

    Ensures that both local installed and remote latest versions are derived in same way
    Falls back to digest if version not reliable or not consistent with current/available version
    """
    phase: int = 0
    shortcircuit: str | None = None

    def basis(rule: str) -> str:
        return f"{rule}-{phase}" if not shortcircuit else f"{rule}-{phase}-{shortcircuit}"

    #
    # Detect No Update Available
    # --------------------------
    #
    # shortcircuit the logic if there's nothing to compare
    #
    installed_digest, latest_digest = comparable_digests(installed, latest)
    if latest.throttled:
        log.debug("Flattening versions for throttled update %s", installed.ref)
        shortcircuit = "THR"
        latest = installed
    elif not any((latest.short_digest, latest.repo_digest, latest.git_digest, latest.version)):
        log.debug("Flattening versions for empty update %s", installed.ref)
        shortcircuit = "NUP"
        latest = installed
    elif latest_digest is not None and latest_digest == installed_digest:
        log.debug("Flattening versions for identical update %s", installed.ref)
        shortcircuit = "SDM"
        latest = installed
    elif installed.image_digest in latest.repo_digests:
        # TODO: avoid this by better adaptations for different registries and single/multi manifests
        log.debug(
            "Matching new repo_digest against installed image digest for %s image %s",
            installed.index_name,
            installed.name,
        )
        shortcircuit = "FGA"
        latest = installed
    elif latest.image_digest in installed.repo_digests:
        # TODO: avoid this by better adaptations for different registries and single/multi manifests
        log.debug(
            "Matching new image_digest against installed repo digest for %s image %s",
            installed.index_name,
            installed.name,
        )
        shortcircuit = "FGB"
        latest = installed

    #
    # Explicit Policy Choice
    # ----------------------
    #

    if version_policy == VersionPolicy.VERSION and installed.version and latest.version:
        return installed.version, latest.version, basis("version")

    installed_digest, latest_digest = comparable_digests(installed, latest)
    installed_digest_available: bool = installed_digest is not None and installed_digest != ""
    latest_digest_available: bool = latest_digest is not None and latest_digest != ""
    matching_digest: bool = installed_digest_available and latest_digest_available and installed_digest == latest_digest
    changed_digest: bool = installed_digest_available and latest_digest_available and installed_digest != latest_digest

    # as times, since the text can be in any timezone, and with or without fractions of a second
    installed_created, latest_created = parse_timestamp(installed.created), parse_timestamp(latest.created)
    consistent_timestamps: bool = (
        installed_created is not None
        and latest_created is not None
        and (
            (latest_created > installed_created and changed_digest)
            or (latest_created == installed_created and matching_digest)
        )
    )

    if version_policy == VersionPolicy.DIGEST and installed_digest_available and latest_digest_available:
        return installed_digest, latest_digest, basis("digest")  # type: ignore[return-value]
    if (
        version_policy == VersionPolicy.VERSION_DIGEST
        and installed.version
        and latest.version
        and installed_digest_available
        and latest_digest_available
    ):
        return (
            f"{installed.version}:{installed_digest}",
            f"{latest.version}:{latest_digest}",
            basis("version-digest"),
        )

    if version_policy == VersionPolicy.TIMESTAMP and installed.created and latest.created and consistent_timestamps:
        return installed.created, latest.created, basis("timestamp")

    #
    # Auto Policy - Humane Versions
    # -----------------------------
    #
    phase = 1
    if (
        version_policy == VersionPolicy.AUTO
        and installed.version
        and latest.version
        and (
            (installed.version == latest.version and matching_digest)
            or (installed.version != latest.version and changed_digest)
        )
    ):
        # detect semver, or v semver (e.g. v1.030)
        # only use this if both version and digest are consistently agreeing or disagreeing
        # if the strict conditions work, people see nice version numbers on screen rather than hashes
        if re.fullmatch(SEMVER_RE, installed.version or "") and re.fullmatch(SEMVER_RE, latest.version or ""):
            # Smells like semver, override if not using version_policy
            return installed.version, latest.version, basis("semver")
        if re.fullmatch(VERSION_RE, installed.version or "") and re.fullmatch(VERSION_RE, latest.version or ""):
            # Smells like casual semver, override if not using version_policy
            return installed.version, latest.version, basis("casualver")

    if (
        version_policy == VersionPolicy.AUTO
        and installed.tag
        and latest.tag
        and ((installed.tag == latest.tag and matching_digest) or (installed.tag != latest.tag and changed_digest))
    ):
        if re.fullmatch(SEMVER_RE, installed.tag) and re.fullmatch(SEMVER_RE, latest.tag):
            return installed.tag, latest.tag, basis("semver-tag")
        if re.fullmatch(SEMVER_RE, installed.tag) and re.fullmatch(SEMVER_RE, latest.tag):
            return installed.tag, latest.tag, basis("semver-tag")

    #
    # Local Builds
    # ------------
    #
    phase = 2
    if installed.git_digest and latest.git_digest:
        return f"git:{installed.git_digest}", f"git:{latest.git_digest}", basis("git")

    #
    #  Fall Back - Qualified Versions
    # --------------------------------
    #
    phase = 3
    if (
        installed.version
        and latest.version
        and (
            # same version with a changed digest is a rebuild, the digest qualifier shows it
            (installed.version == latest.version and (matching_digest or changed_digest))
            or (installed.version != latest.version and changed_digest)
        )
    ):
        return (
            f"{installed.version}:{installed_digest}",
            f"{latest.version}:{latest_digest}",
            basis("version-digest"),
        )

    #
    # Fall Back - Timestamp, Digest, Version
    # --------------------------------------

    phase = 4
    if installed.created and latest.created and consistent_timestamps:
        return installed.created, latest.created, basis("timestamp")
    if installed_digest_available and latest_digest_available:
        return installed_digest, latest_digest, basis("digest")  # type: ignore[return-value]
    if installed.version and not latest.version and not latest.short_digest and not latest.repo_digest:
        return installed.version, installed.version, basis("version")

    #
    # Fall Back - Missing Digests
    # ---------------------------
    phase = 5
    if not installed_digest_available and latest_digest_available:
        # odd condition if local image has no identity, even out versions so no update alert
        return latest_digest, latest_digest, basis("digest")  # type: ignore[return-value]

    #
    # Fall Back - Repo Digests
    # ---------------------------
    phase = 6

    def condense_repo_id(i: DockerImageInfo) -> str:
        v: str | None = i.condense_digest(i.repo_digest) if i.repo_digest else None
        return v or ""

    if installed.repo_digest and latest.repo_digest:
        # where the image digest isn't available, fall back to a repo digest
        return condense_repo_id(installed), condense_repo_id(latest), basis("repo-digest")

    phase = 7
    if latest.repo_digest and latest.repo_digest in installed.repo_digests:
        # installed has multiple RepoDigests from multiple pulls and one of them matches latest current repo digest
        return condense_repo_id(latest), condense_repo_id(latest), basis("repo-digest")

    if installed_digest_available and not latest_digest_available:
        # no new digest, so latest is the current
        return installed_digest, installed_digest, basis("digest")  # type: ignore[return-value]

    #
    # Failure to Find Any Version
    # ---------------------------
    #
    log.warning("No versions can be determined for %s", installed.ref)
    phase = 999
    return UNKNOWN_VERSION, UNKNOWN_VERSION, basis("failure")
