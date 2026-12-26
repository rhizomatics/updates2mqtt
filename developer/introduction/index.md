# Introduction

Updates2MQTT is a long-running Python daemon that watches **running Docker containers** (including `docker compose` services, Portainer stacks, and locally built images from Git repos) for newer versions, and publishes update offers over **MQTT**. Home Assistant is the primary consumer via its MQTT *Update* entity discovery, but the general MQTT topics are documented and usable by scripts too. When asked — by Home Assistant’s *Install* button, an MQTT command, or an `Auto` policy — it can actually apply the update: pull the approved image digest, rebuild from Git, recreate the container via `docker compose` or Portainer, and optionally roll back.

A strong theme throughout the codebase is **supply-chain safety**: digest-pinned installs (pull the exact digest scanned, not whatever the tag points at now), release cooldowns, first-seen release history, tag-move detection, Sigstore signature checks, and audit/rollback history. See [Design Principles](https://updates2mqtt.rhizomatics.org.uk/developer/design_principles/index.md) and [RFC 0002](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0002-cyber_security/index.md) for the reasoning behind these choices.

It ships as a PyPI package and a Docker image on GHCR. The only runtime data it keeps is a few JSON/JSONL files next to `conf/config.yaml` plus an atomic heartbeat file in the temp dir.

## Top-level layout and how it’s built and run

| Path                                                                        | Role                                                                                                                                                                                                                                                                                                                                                                                                                       |
| --------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/updates2mqtt/`                                                         | The entire application (`src` layout)                                                                                                                                                                                                                                                                                                                                                                                      |
| `tests/`                                                                    | Mostly mocked unit tests; `tests/oci/` and `tests/integration/`                                                                                                                                                                                                                                                                                                                                                            |
| `docs/`, `README.md`                                                        | English documentation sources (ProperDocs / MkDocs MaterialX); `README.<lang>.md` and `docs/<lang>/` are translations                                                                                                                                                                                                                                                                                                      |
| `docs/developer/`                                                           | This introduction, the [interface reference](https://updates2mqtt.rhizomatics.org.uk/developer/interface_reference/index.md), [configuration reference](https://updates2mqtt.rhizomatics.org.uk/developer/configuration_reference/index.md), [design principles](https://updates2mqtt.rhizomatics.org.uk/developer/design_principles/index.md) and [RFCs](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/index.md) |
| `common_packages.yaml`                                                      | Built-in catalogue of logo / release-notes / source-repo / image-name metadata for well-known packages                                                                                                                                                                                                                                                                                                                     |
| `examples/`, `scripts/healthcheck.sh`, `Dockerfile`                         | Example configs, container healthcheck, multi-stage image build                                                                                                                                                                                                                                                                                                                                                            |
| `mise.toml`, `.pre-commit-config.yaml`, `.github/workflows/`, `docs_hooks/` | Tool pins, `prek` hooks, CI/release pipelines, docs build hooks                                                                                                                                                                                                                                                                                                                                                            |

**Two entry points**, declared in `pyproject.toml`:

- `updates2mqtt` / `python -m updates2mqtt` → `updates2mqtt.app:run`, the daemon.
- `u2m-cli` → `updates2mqtt.cli:main`, an OmegaConf `key=value` diagnostic CLI: `container=foo`, `dump=json|csv`, `tags=`, `manifest=`, `blob=`, `referrers=`, `mqtt=check`.

**Build and checks** (uv, Python ≥3.13; CI tests 3.13–3.15):

```bash
uv sync --locked --all-extras --dev
uv run pytest                        # unit tests (Docker/MQTT/HTTP/subprocesses mocked)
uv run pytest tests --integration    # disposable docker-in-docker engine
uv run pytest tests --runslow        # live registry/API calls
uv run ruff check --fix && uv run ruff format
uv run ty check                      # what CI runs; prek also runs mypy
prek run                             # all hooks on staged files
uv run --group docs properdocs build
```

The `Dockerfile` builds a locked venv with the `signatures` extra, copies in the Docker CLI/buildx/compose binaries, `healthcheck.sh` and `common_packages.yaml`, and sets `ENTRYPOINT ["python", "-m", "updates2mqtt"]`. See `BUILD.md` at the repository root for the test tiers and release process, and [Contributing](https://updates2mqtt.rhizomatics.org.uk/developer/contributing/index.md) for the project’s policies.

## Main parts

### Application core

- `app.py` — `App`: loads config, configures `structlog`, constructs `MqttPublisher` and `DockerProvider`(s), installs signal handlers, runs the scan/heartbeat loop, and handles shutdown and the heartbeat file. Persistent state paths (`conf/release_history.json`, `conf/update_history.json`, `conf/update_audit.jsonl`) are defined here.
- `config.py` — typed dataclasses for the whole config tree (`Config`, `MqttConfig`, `DockerConfig`, `RegistryConfig`, `NodeConfig`, `HomeAssistantConfig`, …), OmegaConf `${oc.env:...}` interpolation, policies/enums (`UpdatePolicy`, `PublishPolicy`, `RegistryAPI`, `VersionPolicy`, `PinnedReleases`), env-var typo and secret-permission warnings, and auto-generation of `conf/config.yaml` (mode `0600`). The [configuration reference](https://updates2mqtt.rhizomatics.org.uk/developer/configuration_reference/index.md) is generated from these classes.
- `model.py` — the shared vocabulary: `Discovery` (one scanned component, with `as_dict()` for the general MQTT topic), `ReleaseProvider` (abstract `scan`, `update`, `rescan`, `command`, `resolve`, `initialize`, `stop`, `close`), and `UpdateTrigger` / `UpdateKind`.

### MQTT / Home Assistant boundary

- `mqtt.py` — `MqttPublisher`: Paho client lifecycle, availability and last will, retained topic publishing, command topic subscription (with subscription-state tracking and retries), `clean_topics()` startup/per-scan stale-topic cleanup, `validate_command()`, `execute_command()`, and `local_message()` used to route `Auto` updates through the same command path.
- `hass_formatter.py` — builds the HA MQTT discovery config (`hass_format_config`) and state payload (`hass_format_state`), including hiding held updates from `latest_version` and truncating release notes. See [Home Assistant Integration](https://updates2mqtt.rhizomatics.org.uk/home_assistant/index.md) and the [interface reference](https://updates2mqtt.rhizomatics.org.uk/developer/interface_reference/index.md).

### Docker integration (the bulk of the logic)

- `integrations/docker.py` — `DockerProvider`: connects to the Docker daemon, scans containers (`scan`, `analyze_off_loop`, `analyze`), decides versions/capabilities/update kind, applies updates (`command`, `update`, `fetch`, `pull_approved`, `build`, `restart`, `rollback`, `self_bounce_recreate`), and contains `ContainerCustomization` for per-container `UPD2MQTT_*` env vars / `updates2mqtt.*` labels. This is the largest module (~2000 lines).
- `integrations/docker_enrich.py` — `DockerImageInfo`, `DockerServiceDetails`, `LocalContainerInfo`, the `PackageEnricher` chain (`CommonPackageEnricher`, `LinuxServerIOPackageEnricher`, `HotioPackageEnricher`, `DefaultPackageEnricher`), `SourceReleaseEnricher`, plus the version lookups: `ContainerDistributionAPIVersionLookup` (OCI v2, hishel caching, throttling, `newer_release` for pinned tags) and `DockerClientVersionLookup`.
- Supporting integrations: `git_utils.py` (safe local-repo checks and Git commands), `github_enrich.py` (GitHub release notes), `portainer.py` (stack redeploy), `signatures.py` (Sigstore verification), `registry_push.py` (registry push timestamps), `local_api.py` + `incus.py` + `podman.py` (stub providers that only *detect* other local container engines and report them in the heartbeat).

### Self-contained OCI client

- `oci/` — a read-only OCI Distribution v2 client (`RegistryClient` / `AsyncRegistryClient`) designed to be spun out as its own library, per [RFC 0001](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0001-oci_client/index.md). Protocol operations are generator flows yielding `HttpRequest`/receiving `HttpResponse` with no I/O; `oci/auth.py` handles challenges/tokens, `oci/reference.py` parses image refs, `oci/models.py` holds manifests/descriptors/digests, and `oci/transports/` holds the only HTTP-library imports (`httpx`, `niquests`). `tests/oci/test_boundary.py` enforces that nothing in `oci` imports the rest of `updates2mqtt` and that core modules are stdlib-only.

### Safety and utility logic

- `supply_chain.py` — `ReleaseHistory` (first-seen digests), cooldown evaluation, `TagMove`, `Hold`, signature report types (RFC 0002).
- `update_history.py` — `UpdateHistory` (rollback points, holds, retired images pending removal) and append-only `AuditLog`.
- `pinned_releases.py` — finds newer version tags for containers pinned to a specific version and formats the “change your compose file” advice.
- `helpers.py` — `Selection` (include/exclude regex filters), `Throttler`, `APIStatsCounter`, `fetch_url` with hishel cache, `sanitize_name`, `write_json_atomic`, and async subprocess helpers.

## How it fits together

```
flowchart TD
    startup["Startup  
App loads config, connects MQTT, publishes online (also last will),  
subscribes to updates2mqtt/<node>/docker, cleans stale retained topics"]
    scan["Scan  
DockerProvider.scan() lists containers; analyze() runs in a worker  
thread under analysis_lock: labels/env, local image info, OCI registry,  
release notes, supply-chain checks -> Discovery"]
    publish["Publish  
App.on_discovery() -> MqttPublisher: general topic,  
HA state /state, HA discovery config.  
Auto + eligible updates inject a local install command"]
    command["Command  
HA Install publishes docker|<name>|install[|<digest>].  
Paho callback hands it to the asyncio loop; validate_command checks  
source type, duplicate in-progress commands and optional digest"]
    apply["Apply  
DockerProvider.command() publishes in_progress, acquires update_slots  
and a per-project lock, then update(): fetch approved digest (or git pull  
+ compose build) and restart via compose or Portainer"]
    finish["Rescan and republish  
Audit, record rollback point, retire old image,  
rescan(), republish final state (in_progress: false)"]
    health["Health  
Periodic retained heartbeat JSON + atomic heartbeat file  
read by scripts/healthcheck.sh (no second MQTT connection)"]

    startup --> scan --> publish --> command --> apply --> finish
    finish -. next scan .-> scan
    startup -. periodic .-> health
```

Two details of that flow are easy to miss:

- **Thread boundary.** Paho runs its own network thread; `handle_message` uses `event_loop.call_soon_threadsafe`, and all blocking work (Docker SDK, registry HTTP, Git/compose subprocesses) is offloaded with `asyncio.to_thread`. `analysis_lock` serializes `analyze()` calls because the enrichers, throttler and API counters aren’t thread-safe; `update_slots` caps parallel updates and `project_locks` serializes compose/Portainer operations on the same project.
- **Self-update.** When the container being updated is Updates2MQTT itself, `restart()` sets `self_bounce` and defers recreation via a short-lived helper container, so the in-flight command can finish its final publish and other updates can drain first.

## Conventions worth knowing

- **Provider abstraction:** `ReleaseProvider` in `model.py` is the extension point; `source_type` (e.g. `docker`) becomes part of topic names and command payloads. Incus and Podman are deliberately *planned* providers — detected on local sockets and reported in the heartbeat, not scanned.
- **Configuration layers:** dataclass defaults with `${oc.env:...}` → optional `conf/config.yaml` → per-container `UPD2MQTT_` env vars / `updates2mqtt.` labels (labels win over env). An important security rule in `ContainerCustomization`: images may only set `picture`, `relnotes` and `name` for themselves unless listed in `docker.trust_image_settings`, so an image can’t opt itself into `Auto` updates or disable cooldowns. Env vars starting `U2M_` or `UPDATES2MQTT_` that aren’t recognised trigger warnings.
- **MQTT as the public contract:** topics are retained JSON (QoS 1) except commands, which must *not* be retained (retained commands are ignored). `availability` and MQTT last will make entities show unavailable when the app is down, including during its own update.
- **Docs and decisions:** the [interface reference](https://updates2mqtt.rhizomatics.org.uk/developer/interface_reference/index.md), [design principles](https://updates2mqtt.rhizomatics.org.uk/developer/design_principles/index.md) and [RFCs](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/index.md) record the architecture and decisions; `AGENTS.md` carries HQ-wide policies. `README.md` and `docs/` are English sources with translations maintained separately.
- **Tests and typing:** strict typing (`mypy strict`, `ty check`), Ruff, codespell, `prek`. `tests/conftest.py` clears `MQTT_*`, `PORTAINER_*`, `U2M_*`, `NODE_NAME` before each test and auto-closes registry lookup caches; `tests/lib_test.py` provides mock containers/Docker objects.

## Where to start

1. **Understand the external contract first:** [interface reference](https://updates2mqtt.rhizomatics.org.uk/developer/interface_reference/index.md) and [RFC 0002](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0002-cyber_security/index.md) explain *what* the system promises before you dive into code.
1. **Follow the spine in order:** `app.py` (`App.run_loop`, `scan`, `on_discovery`) → `model.py` (`Discovery`, `ReleaseProvider`) → `mqtt.py` (`handle_message`, `publish_hass_config`) → `integrations/docker.py` (`analyze`, `command`, `update`).
1. **Use the CLI for local exploration:** `u2m-cli dump=json`, `u2m-cli container=<name>`, or `u2m-cli tags=<image>` exercises the same enrichment/OCI machinery without MQTT.
1. **For a first change:** config additions go in `config.py` (and `docs/developer/configuration_reference/` is generated from it); metadata enrichment goes in `integrations/docker_enrich.py`; new provider support starts by subclassing `ReleaseProvider` and wiring it in `App`. If you touch `oci/`, run `uv run pytest tests/oci/test_boundary.py` to keep the separable-client boundary intact.
