import asyncio
import dataclasses
import json
import re
import ssl
import sys
import typing
from collections.abc import AsyncGenerator
from pathlib import Path

import structlog
from docker.errors import DockerException
from omegaconf import MISSING, DictConfig, MissingMandatoryValue, OmegaConf, ValidationError
from omegaconf.errors import InterpolationResolutionError
from rich import print_json
from rich.console import Console

from updates2mqtt.app import CONF_FILE
from updates2mqtt.config import (
    Config,
    DockerConfig,
    GitHubConfig,
    HomeAssistantConfig,
    MqttConfig,
    NodeConfig,
    RegistryAPI,
    RegistryConfig,
    TlsMode,
    convert_switches,
)
from updates2mqtt.integrations.docker import DockerProvider, DockerUnavailableError
from updates2mqtt.model import Discovery
from updates2mqtt.mqtt import MqttPublisher, SubscriptionState
from updates2mqtt.oci import (
    AuthenticationError,
    DockerConfigCredentials,
    InvalidReferenceError,
    Manifest,
    OCIError,
    RateLimitedError,
    Reference,
    RegistryClient,
)
from updates2mqtt.oci.transports.httpx_transport import HttpxTransport

log = structlog.get_logger()


class CLIError(Exception):
    """Expected CLI input or state failure, reported cleanly with notes and exit status 1"""


CLI_COMMANDS: tuple[str, ...] = ("container", "dump", "blob", "manifest", "tags", "referrers", "mqtt")
DUMP_FORMATS: tuple[str, ...] = ("csv", "json")
REGISTRY_DOC_TYPES: tuple[str, ...] = ("blob", "manifest", "tags", "referrers")
CLI_ARG_KEYS: frozenset[str] = frozenset(
    (*CLI_COMMANDS, "help", "--help", "log_level", "github_token", "api", "config")
)


def unrecognised_cli_keys(cli_conf: DictConfig) -> list[str]:
    """Keys in `key=value` arguments that aren't used by u2m-cli, usually typos"""
    return sorted(str(k) for k in cli_conf if k not in CLI_ARG_KEYS)


def _command_summary(cli_conf: DictConfig) -> str:
    """Safe command description for exception notes, never including argument values like github_token"""
    summary: str = ", ".join(k for k in CLI_COMMANDS if k in cli_conf) or "help"
    if cli_conf.get("config"):
        summary += f", config={cli_conf['config']}"
    return summary


def _log_notes(exc: BaseException) -> None:
    for note in getattr(exc, "__notes__", ()):
        log.error("%s", note)


HELP = """
Super simple CLI

Command can be `container`,`dump`,`tags`,`manifest`,`blob`,`referrers` or `mqtt`

* `container=container-name`
* `container=hash`
* `dump=csv`
* `dump=json`
* `dump=json container=frigate`
* `tags=ghcr.io/
* `blob=mcr.microsoft.com/dotnet/sdk:latest`
* `tags=quay.io/linuxserver.io/babybuddy`
* `blob=ghcr.io/blakeblackshear/frigate@sha256:759c36ee869e3e60258350a2e221eae1a4ba1018613e0334f1bc84eb09c4bbbc`
* `referrers=ghcr.io/rhizomatics/updates2mqtt:latest` to list signatures, SBOMs and other attached artifacts
* `mqtt=check` to show MQTT, Portainer and image removal settings, and test the broker connection, optionally with `config=path/to/config.yaml`

In addition, a `log_level=DEBUG` or other level can be added, `github_token` to try a personal access
token for GitHub release info retrieval, or `api=docker_client` to use the older API (defaults to `api=OCI_V2`)


"""


def dump_url(doc_type: str, img_ref: str, cli_conf: DictConfig) -> None:
    """Print a registry document, using `docker login` credentials where the registry needs them"""
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(cli_conf.get("log_level", "ERROR")))
    try:
        ref: Reference = Reference.parse(img_ref)
    except InvalidReferenceError as e:
        err = CLIError(f"Unable to parse image reference {img_ref!r}: {e}")
        err.add_note("Image references look like registry/repository:tag or registry/repository@sha256:...")
        raise err from e

    content: str
    with RegistryClient(HttpxTransport(), credentials=DockerConfigCredentials()) as client:
        try:
            if doc_type == "blob":
                if not ref.digest:
                    err = CLIError(f"No digest found in {img_ref}")
                    err.add_note("Use name@sha256:... for blob=, or manifest= to resolve a tag")
                    raise err
                content = client.get_blob(ref, ref.digest).content.decode(errors="replace")
            elif doc_type == "manifest":
                manifest: Manifest = client.get_manifest(ref)
                log.debug("Manifest %s, digest %s", manifest.media_type, manifest.digest)
                content = manifest.raw.decode(errors="replace")
            elif doc_type == "tags":
                content = json.dumps(client.list_tags(ref))
            elif doc_type == "referrers":
                digest: str | None = ref.digest or client.head_manifest(ref)
                if not digest:
                    raise CLIError(f"No digest found for {img_ref}")
                content = json.dumps([dataclasses.asdict(d) for d in client.list_referrers(ref, digest)])
            else:
                err = CLIError(f"Unsupported registry document type {doc_type!r}")
                err.add_note(f"Supported types: {', '.join(REGISTRY_DOC_TYPES)}")
                raise err
        except OCIError as e:
            err = CLIError(f"{img_ref}: {e}")
            err.add_note(f"Command: {doc_type}={img_ref}")
            if isinstance(e, AuthenticationError):
                err.add_note("Private registries need `docker login` credentials visible to u2m-cli")
            elif isinstance(e, RateLimitedError) and e.retry_after:
                err.add_note(f"Registry asked to retry after {e.retry_after:g}s")
            raise err from e
    print_json(content)


def docker_provider(cli_conf: DictConfig) -> DockerProvider:
    api_value: str = str(cli_conf.get("api", "OCI_V2"))
    try:
        api = RegistryAPI[api_value]
    except KeyError as e:
        err = CLIError(f"Invalid api value {api_value!r}")
        for note in getattr(e, "__notes__", ()):
            err.add_note(note)
        raise err from e
    docker_scanner = DockerProvider(
        typing.cast(
            "DockerConfig",
            OmegaConf.structured(DockerConfig(registry=RegistryConfig(api=api))),
        ),
        NodeConfig(),
        packages={},
        github_cfg=GitHubConfig(access_token=cli_conf.get("github_token")),
        self_bounce=None,
    )
    docker_scanner.initialize()
    return docker_scanner


def _as_dict(value: object) -> dict[str, typing.Any]:
    return value if isinstance(value, dict) else {}


def require_docker(docker_scanner: DockerProvider) -> None:
    """A scan without Docker finds nothing, which would look the same as there being no containers"""
    if not docker_scanner.available:
        raise DockerUnavailableError(docker_scanner.diagnosis)


async def dump(fmt: str, cli_conf: DictConfig) -> None:
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(cli_conf.get("log_level", "ERROR")))
    if fmt not in DUMP_FORMATS:
        err = CLIError(f"Unsupported dump format {fmt!r}")
        err.add_note(f"Supported formats: {', '.join(DUMP_FORMATS)}")
        raise err
    console = Console()
    docker_scanner: DockerProvider = docker_provider(cli_conf)
    try:
        require_docker(docker_scanner)
        if cli_conf.get("container"):

            async def single_discovery() -> AsyncGenerator[Discovery]:
                result = await docker_scanner.rescan(Discovery(docker_scanner, cli_conf["container"], "cli", "manual"))
                if not result:
                    err = CLIError(f"No discovery for container {cli_conf['container']}")
                    err.add_note("Check the container name with `docker ps`, and try `log_level=DEBUG`")
                    raise err
                yield result

            source: AsyncGenerator[Discovery] = single_discovery()
        else:
            source = docker_scanner.scan("cli", False)

        if fmt == "csv":
            console.print(
                ",".join(
                    f'"{v}"'
                    for v in (
                        "name",
                        "ref",
                        "registry",
                        "installed_version",
                        "latest_version",
                        "version_basis",
                        "title",
                        "can_update",
                        "can_build",
                        "can_restart",
                        "update_type",
                        "source",
                        "throttled",
                    )
                ),
                style="bold white on black",
            )
            async for discovery in source:
                v = discovery.as_dict()
                current: dict[str, typing.Any] = _as_dict(v.get("current_detail"))
                release: dict[str, typing.Any] = _as_dict(v.get("release"))
                last_scan: dict[str, typing.Any] = _as_dict(v.get("last_scan"))
                console.print(
                    ",".join(
                        f'"{field}"'
                        for field in (
                            v["name"],
                            current.get("image_ref"),
                            current.get("index_name"),
                            v["installed_version"],
                            v["latest_version"],
                            v["version_basis"],
                            v["title"],
                            v["can_update"],
                            v["can_build"],
                            v["can_restart"],
                            v["update_type"],
                            release.get("source"),
                            last_scan.get("throttled"),
                        )
                    )
                )
        else:
            found: list[dict[str, typing.Any]] = [v.as_dict() async for v in source]
            require_docker(docker_scanner)
            print_json(json.dumps(found))
        # in case the connection was lost since the start
        require_docker(docker_scanner)
    finally:
        docker_scanner.close()


MQTT_SECRETS: tuple[str, ...] = ("password", "client_key_password")
MQTT_FILES: tuple[str, ...] = ("ca_certs", "client_cert", "client_key")


DOCKER_SETTINGS: tuple[str, ...] = (
    "allow_pull",
    "allow_restart",
    "allow_build",
    "remove_old_image",
    "max_concurrent_updates",
    "cooldown",
    "hold_passive",
    "check_signatures",
)
MQTT_REQUIRED: tuple[str, ...] = ("user",)
PORTAINER_SECRETS: tuple[str, ...] = ("api_key",)
PORTAINER_FILES: tuple[str, ...] = ("ca_certs",)


def load_config_section(conf_file_path: Path, *keys: str) -> DictConfig | None:
    if not conf_file_path.exists():
        return None
    try:
        section: typing.Any = OmegaConf.load(conf_file_path)
        convert_switches(section, Config)
    except Exception as e:
        e.add_note(f"Config file: {conf_file_path}")
        raise
    for key in keys:
        section = section.get(key) if isinstance(section, DictConfig) else None
    return section if isinstance(section, DictConfig) else None


def load_mqtt_config(conf_file_path: Path) -> DictConfig:
    mqtt_cfg: DictConfig = OmegaConf.structured(MqttConfig)
    if conf_file_path.exists():
        log.info(f"Using MQTT settings from {conf_file_path} and environment")
        try:
            file_mqtt: DictConfig | None = load_config_section(conf_file_path, "mqtt")
            if file_mqtt:
                mqtt_cfg = typing.cast("DictConfig", OmegaConf.merge(mqtt_cfg, file_mqtt))
        except Exception as e:
            e.add_note(f"Check the mqtt section of {conf_file_path} or the MQTT_* / U2M_* environment variables")
            raise
    else:
        log.info(f"No config file at {conf_file_path}, using environment and defaults only")
    return mqtt_cfg


def load_docker_config(conf_file_path: Path) -> DictConfig:
    docker_cfg: DictConfig = OmegaConf.structured(DockerConfig)
    try:
        file_docker: DictConfig | None = load_config_section(conf_file_path, "docker")
        if file_docker:
            docker_cfg = typing.cast("DictConfig", OmegaConf.merge(docker_cfg, file_docker))
    except Exception as e:
        e.add_note(f"Check the docker section of {conf_file_path} or the U2M_* environment variables")
        raise
    return docker_cfg


def report_settings(
    cfg: DictConfig,
    prefix: str = "",
    keys: tuple[str, ...] | None = None,
    secrets: tuple[str, ...] = (),
    files: tuple[str, ...] = (),
    required: tuple[str, ...] = (),
) -> bool:
    """Log each setting with its env var, if any, returning False if any are invalid"""
    raw: dict[str, typing.Any] = typing.cast("dict[str, typing.Any]", OmegaConf.to_container(cfg, resolve=False))
    valid = True
    for key, raw_value in raw.items():
        if keys is not None and key not in keys:
            continue
        env_match = re.search(r"oc\.env:(\w+)", str(raw_value))
        source: str = f"{prefix}{key}" + (f" (env {env_match.group(1)})" if env_match else "")
        try:
            value = cfg[key]
        except (MissingMandatoryValue, ValidationError, InterpolationResolutionError) as e:
            log.error(f"{source}: invalid or missing - {e}")
            valid = False
            continue
        if value == MISSING or (key in required and value in (None, "")):
            log.error(f"{source}: required but not set")
            valid = False
            continue
        if key in files and value and not Path(value).is_file():
            log.error(f"{source}: file not found at {value}")
            valid = False
            continue
        if key in secrets:
            display = "<set>" if value else "<not set>"
        elif isinstance(value, int) and key == "cert_reqs":
            try:
                display = ssl.VerifyMode(value).name
            except ValueError:
                log.error(f"{source}: {value} is not a valid ssl.VerifyMode value")
                valid = False
                continue
        else:
            display = value if value not in (None, "") else "<not set>"
        log.info(f"{source}: {display}")
    return valid


def check_docker_settings(conf_file_path: Path) -> bool:
    """Update settings aren't needed for the broker connection, but checked here so env and file values can be verified"""
    docker_cfg: DictConfig = load_docker_config(conf_file_path)
    valid: bool = report_settings(docker_cfg, prefix="docker.", keys=DOCKER_SETTINGS)
    portainer_cfg: DictConfig = docker_cfg.portainer
    valid = (
        report_settings(portainer_cfg, prefix="docker.portainer.", secrets=PORTAINER_SECRETS, files=PORTAINER_FILES)
        and valid
    )
    if portainer_cfg.url and not portainer_cfg.api_key:
        log.warning("docker.portainer.url set without api_key, Portainer redeploy disabled")
    return valid


def check_mqtt(cli_conf: DictConfig) -> bool:
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(cli_conf.get("log_level", "INFO")))
    conf_file_path = Path(cli_conf.get("config", CONF_FILE))
    mqtt_cfg: DictConfig = load_mqtt_config(conf_file_path)
    valid: bool = report_settings(mqtt_cfg, secrets=MQTT_SECRETS, files=MQTT_FILES, required=MQTT_REQUIRED)
    docker_valid: bool = check_docker_settings(conf_file_path)

    if not valid:
        log.error("MQTT configuration is invalid, not attempting broker connection")
        return False
    cfg: MqttConfig = typing.cast("MqttConfig", mqtt_cfg)
    if cfg.tls_mode == TlsMode.OFF and cfg.port == 8883:
        log.warning("Port 8883 is normally used for TLS, but tls_mode is off")

    # separate client id so a running updates2mqtt instance isn't disconnected by the broker
    publisher = MqttPublisher(cfg, NodeConfig(name=f"{NodeConfig().name}-cli-check"), HomeAssistantConfig())
    log.info(f"Connecting to {cfg.host}:{cfg.port} as {cfg.user}, timeout {cfg.connect_timeout}s")
    try:
        publisher.start(asyncio.new_event_loop())
    except OSError as e:
        log.error(f"Broker connection failed: {e}")
        return False
    try:
        if publisher.connected.is_set():
            log.info(f"Broker connection to {cfg.host}:{cfg.port} succeeded")
            # the running instance's command topic, as this check connects under its own node name
            file_node: DictConfig | None = load_config_section(conf_file_path, "node")
            node_name: str = str(file_node.get("name") or NodeConfig().name) if file_node else NodeConfig().name
            command_topic: str = f"{cfg.topic_root}/{node_name}/docker"
            subscription: SubscriptionState = publisher.check_subscription(command_topic)
            if subscription == SubscriptionState.REFUSED:
                log.error(
                    f"Broker refused subscription to the command topic {command_topic}, so updates asked for from "
                    "Home Assistant wouldn't be received, check its authorization rules for this user"
                )
                return False
            if subscription == SubscriptionState.PENDING:
                log.warning(f"No answer from the broker to subscribing to the command topic {command_topic}")
            else:
                log.info(f"Broker accepted subscription to the command topic {command_topic}")
            if not docker_valid:
                log.error("Docker configuration is invalid")
            return docker_valid
        if publisher.fatal_failure.is_set():
            log.error("Broker rejected credentials")
        else:
            log.error(f"No successful broker connection within {cfg.connect_timeout}s")
        return False
    finally:
        publisher.stop()


def main() -> None:
    # will be a proper cli someday
    try:
        cli_conf: DictConfig = OmegaConf.from_cli()
    except Exception as e:
        e.add_note("u2m-cli expects key=value arguments, e.g. `u2m-cli mqtt=check config=conf/config.yaml`")
        raise
    unknown: list[str] = unrecognised_cli_keys(cli_conf)
    if unknown:
        log.warning("Ignoring unrecognised CLI argument(s): %s; see u2m-cli help", ", ".join(unknown))

    try:
        if unknown and not any(k in cli_conf for k in (*CLI_COMMANDS, "help", "--help")):
            err = CLIError(f"Unrecognised CLI argument(s): {', '.join(unknown)}")
            err.add_note(f"Supported arguments: {', '.join(sorted(CLI_ARG_KEYS))}")
            raise err
        run_command(cli_conf)
    except DockerException as e:
        log.error(f"Unable to connect to Docker, check it is running and accessible: {e}")
        sys.exit(1)
    except CLIError as e:
        log.error("%s", e)
        _log_notes(e)
        sys.exit(1)
    except Exception as e:
        e.add_note(f"u2m-cli command: {_command_summary(cli_conf)}")
        raise


def run_command(cli_conf: DictConfig) -> None:
    if "help" in cli_conf or "--help" in cli_conf:
        log.info(HELP)
    elif cli_conf.get("blob"):
        dump_url("blob", cli_conf.get("blob"), cli_conf)
    elif cli_conf.get("manifest"):
        dump_url("manifest", cli_conf.get("manifest"), cli_conf)
    elif cli_conf.get("tags"):
        dump_url("tags", cli_conf.get("tags"), cli_conf)
    elif cli_conf.get("referrers"):
        dump_url("referrers", cli_conf.get("referrers"), cli_conf)
    elif cli_conf.get("mqtt"):
        if not check_mqtt(cli_conf):
            sys.exit(1)
    elif cli_conf.get("dump"):
        asyncio.run(dump(cli_conf.get("dump"), cli_conf))
    elif cli_conf.get("container"):
        structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(cli_conf.get("log_level", "INFO")))

        docker_scanner = docker_provider(cli_conf)
        try:
            discovery: Discovery | None = asyncio.run(
                docker_scanner.rescan(Discovery(docker_scanner, cli_conf.get("container"), "cli", "manual"))
            )
        finally:
            docker_scanner.close()
        if discovery:
            log.info(discovery.as_dict())
        else:
            err = CLIError(f"No discovery for container {cli_conf['container']}")
            err.add_note("Check the container name with `docker ps`, and try `log_level=DEBUG`")
            raise err
    else:
        log.info(HELP)


if __name__ == "__main__":
    main()
