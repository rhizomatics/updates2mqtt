# What’s New

# Unreleased

## ✨ Enhancements

- New `U2M_LOG_JSON` env var logs a JSON object per line, for [sending the logs to a log server](https://updates2mqtt.rhizomatics.org.uk/help/troubleshooting/#json-logs), from the very first line. It could only be set by `log.json` in the config file before, which wasn’t documented

## 🐞 Bug Fixes

- `tls_mode: on`, `tls_mode: off` and `pinned_releases: off` now work in the config file without quotes. YAML reads a bare `on` or `off` as a boolean, which stopped Updates2MQTT from starting. `true` and `false` are accepted too, including in the `MQTT_TLS_MODE` env var, and `false` in the `updates2mqtt.pinned_releases` label. Quoted values work as before, and `pinned_releases: on` is still refused, as it needs a level
- `updates2mqtt.ignore: on` now ignores the container, rather than being taken as false, and `updates2mqtt.hold_passive` accepts `on` and `off`, as do their env vars
- `cooldown: off` now means no cooldown, the same as `0`, in the config file, `U2M_COOLDOWN` and container labels. In the config file it had that effect but logged a warning, and for a container it was refused, and the default cooldown used
- `U2M_AUTOGEN_CONFIG=off` now stops a config file being generated, rather than being taken as on

## 📚 Documentation

- Links and images in the README and its translations now work on GitHub and PyPI as well as on the docs site
- The *Using a Config File* and *MQTT TLS* examples now load: `git_path` and `force_command_topic` are named correctly, and `off` and `on` are quoted, as v1.23.1 and before need. The README no longer offers a `Silent` update policy, which doesn’t exist, and *Without a Config File* lists the MQTT TLS and other missing env vars

# 1.23.1

## ✨ Enhancements

- New `U2M_HOLD_PASSIVE` and `U2M_COOLDOWN` env vars set `hold_passive` and `cooldown` for a whole node [without a config file](https://updates2mqtt.rhizomatics.org.uk/configuration/zero_config_file/), and are shown by `u2m-cli mqtt=check`
- New `U2M_CHECK_SIGNATURES` env var to control signature checking instead of config file
- If the MQTT broker can’t be reached at startup, the error lists the settings to check, and one for a wrong or unknown setting in the config file names the file
- Registries that offer `Negotiate` or `NTLM` authentication ahead of `Basic` or `Bearer` in one header can now be logged in to

## 🐞 Bug Fixes

- Updates2MQTT no longer stops, and restarts over and over without checking anything, when the image of a running container has been removed, such as by `docker compose build` without an `up` after it, or `docker rmi -f`. That container is skipped with a warning until it’s recreated, and the rest are checked as usual
- A container removed just as a scan starts no longer stops Updates2MQTT
- Containers that have been removed now go from MQTT and Home Assistant after the next scan, rather than staying until Updates2MQTT restarts. One that’s only stopped stays
- An update that’s been found is no longer withdrawn while its registry can’t be reached, has a server error or is rate limiting. *Auto* updates wait until the registry answers again
- Containers with a dot in their name, such as `my.app`, now show up in Home Assistant, as does every container on a node whose name has a dot, a space or other punctuation.
- Home Assistant ignored their [discovery config topic](https://updates2mqtt.rhizomatics.org.uk/developer/interface_reference/#discovery-config-topic), so it’s changed for these names only, and the old one is removed after the first scan. Entities that already work keep the same topics and ids
- Topics for a node with brackets or other punctuation in its name, such as `nas (1)`, are no longer removed after each scan
- Containers with a double underscore in their name, or a name over 64 characters, are now found again when updated. The update was installed, but still showed as available until the next scan, and couldn’t be rolled back, or its old image removed
- `UPD2MQTT_` env vars with `==` in the value, such as a `UPD2MQTT_REGISTRY_TOKEN` in padded base64, are no longer ignored
- Icons and release notes for known packages are now found for images from a registry with a port, such as `nas:5000/org/app:1.0`
- The `Timestamp` version policy now compares times correctly where they have different timezones or fractions of a second
- Errors in the log no longer include the values of local variables, which could show passwords, registry tokens and the environment of a container. It happened with `log.json` on, or with a terminal attached, such as by `tty: true` in compose
- `u2m-cli` now exits with status 1 when a command fails, such as a registry lookup, an image reference that can’t be parsed, a container that isn’t found, or `dump` with Docker not available, so scripts can tell. Most of these exited with 0 before. It also suggests what to check, and warns about arguments it doesn’t recognise

## 📚 Documentation

- *Interface Reference* corrected on when old topics are removed, and explains when two containers share an entity

# 1.23.0

## ✨ Enhancements

- An update’s cooldown now starts when its tag was pushed, for images on Docker Hub and Quay, rather than when Updates2MQTT first saw it. See [When a cooldown starts](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#when-a-cooldown-starts)
- On a new installation, updates that have been out for longer than the cooldown show straight away
- GHCR and other registries still use when it was first seen
- `release_time_source` in the `cooldown` attribute is `registry_pushed` when this is used
- New `check_signatures` option in the `docker` config section, off by default, reports who signed an image with Sigstore, and logs a warning if a new image has a different signer from the installed one, or isn’t signed when that was. See [Image signatures](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#image-signatures)
- Only reported, in the new `signature` attribute, so nothing is held back and cooldowns aren’t changed
- Most images aren’t signed yet, or not in a way that can be found
- Included in the Docker image, which is 45 MB larger for it, and in the PyPI package as `updates2mqtt[signatures]`

## 🐞 Bug Fixes

- A registry that’s busy, but only asks for a wait of up to a second, as GHCR often does, is now asked again, rather than the image not being checked until the next scan

## 📚 Documentation

- *Supply Chain Protection* and *Improving Security* corrected to say that strict registry checks are on by default

## 📝 Other changes

- Docker image now runs on Python 3.15, from 3.14. The PyPI package still supports Python 3.13 to 3.15

# 1.22.0

Phase 2 of [RFC 0002](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0002-cyber_security/), protecting against supply chain attacks. See [Supply Chain Protection](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/)

## 🚨 Breaking changes

- Updates now wait until a release has been known for its cooldown, 3 days by default, before being offered in Home Assistant, or installed for containers on the *Auto* update policy. The cooldown has been reported, without holding anything back, since 1.18.0
- Set `cooldown: 0` in the `docker` config section to go back to no wait, or the `updates2mqtt.cooldown` label or `UPD2MQTT_COOLDOWN` env var to change it for one container
- Home Assistant isn’t offered the update while it’s held. The new `held` attribute has the reason, and when it ends
- A tag that moves more often than its cooldown may never be updated, as only the image it points to now is ever installed. A warning is logged if that seems to be happening
- Set `hold_passive: false` in the `docker` config section to be offered updates for *Passive* containers during their cooldown, with a warning at the top of the release notes, or the `updates2mqtt.hold_passive` label or `UPD2MQTT_HOLD_PASSIVE` env var for one container
- On a new installation every release has only just been seen, so no updates show in Home Assistant for the first 3 days
- An install command published over MQTT still installs straight away
- The default cooldown is logged at startup, and each new image held back by its cooldown is logged once, when first found
- With `remove_old_image` on, a replaced image is now removed once the new one has run for the container’s cooldown, rather than straight away

## 🔒 Security

- Docker CLI in the image updated to 29.10.2, built with Go 1.27.5, for Go standard library, `golang.org/x/net` and `golang.org/x/crypto` fixes. See the [Docker 29 release notes](https://docs.docker.com/engine/release-notes/29/)
- The CLI now uses a hybrid post-quantum TLS key exchange by default. This only matters with `DOCKER_HOST` set to a TLS address, rather than the usual mounted Docker socket, where an older daemon, or a proxy that intercepts TLS, could refuse the connection

## ✨ Enhancements

- New `rollback` command, `docker|<container>|rollback` on the MQTT command topic, goes back to the image the last update replaced. See [Rolling back](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#rolling-back)
- A release rolled back from isn’t offered in Home Assistant, or installed automatically, again
- The new `rollback` attribute shows what would be restored
- Audit log of every update and rollback, in `update_audit.jsonl` next to `config.yaml`

## 🐞 Bug Fixes

- An update whose image can’t be pulled is now abandoned, rather than going on to run `docker compose up` or a Portainer redeploy, and logging that it had updated
- Release notes from an earlier update no longer stay in Home Assistant when the latest one has none

## 📝 Other changes

- If git can’t read a local build’s repo, it’s now logged once, with git’s reason and how to fix it, rather than as several warnings at every scan. See [Git errors in the log](https://updates2mqtt.rhizomatics.org.uk/local_builds/#git-errors-in-the-log)
- OmegaConf, used to load the configuration, updated to 2.4. Existing config files and env vars work as before
- A setting in the config file taken from an env var that isn’t set, such as `${oc.env:MQTT_USER}`, is now logged as a configuration error, and startup stopped, rather than failing with a stack trace

## 📚 Documentation

- RFC 0002 has a more detailed plan for image scanning, including scanning installed images again when there are new vulnerabilities

# 1.21.2

## 🔒 Security

- `uv`, which comes with the new base image, is removed from the Docker image, as it’s only needed to build it, so it can’t be run there and its advisories no longer show in image scans

# 1.21.1

## 🔒 Security

- The Docker image is now built on Astral’s `uv:python3.14-trixie-slim` image, Debian 13 slim with Python and uv, in place of the official `python:3.14-slim`, so security fixes reach the image sooner
- Its digest is pinned and kept current by Dependabot every week, and the weekly image scan rebuilds the latest release on a newer base once it has been out for a week
- Nothing changes in how the image is run: same entrypoint, healthcheck, tools and root user
- Docker CLI, compose and Python dependencies updated

# 1.21.0

## ✨ Enhancements

- **Pinned releases**: containers pinned to a version tag, such as `frigate:0.18.3`, or a digest, can now be told of newer releases, from the registry’s tags. See [Pinned Releases](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#pinned-releases) and [#229](https://github.com/rhizomatics/updates2mqtt/issues/229)
- Off by default. `pinned_releases` in the `docker` config sets the level of change looked for, `patch`, `minor` or `major`, and the `updates2mqtt.pinned_releases` label or `UPD2MQTT_PINNED_RELEASES` env var sets it for one container
- Only tags of the same form count, so `1.2.3-alpine` is followed by `1.2.4-alpine`, never `latest` or a pre-release, and only once built for the container’s platform
- Shown in Home Assistant as the latest version, but never installable, as Updates2MQTT doesn’t edit compose files: no *Install* button, even with `force_command_topic`, and no automatic update. The release notes start with the image to change the compose file to
- Needs the `OCI_V2` or `OCI_V2_MINIMAL` registry API
- A newer tag with the same image as installed, for the container’s platform, is shown too, with release notes saying there’s nothing new to run
- New `update_kind` attribute tells apart a new image for a floating tag like `latest`, a rebuild of a release tag like `1.2.3`, a newer pinned release, with a new image or the same one, and a local build. A rebuild’s release notes start with a line saying it’s the same release rebuilt. See [Kinds of update](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#kinds-of-update)

## 🐞 Bug Fixes

- A subscription the MQTT broker refuses is no longer ignored. If the command topic subscription was refused, for example by broker authorization rules, Updates2MQTT kept running and publishing, but update commands from Home Assistant did nothing, with nothing logged above debug level, until restarted. See [#238](https://github.com/rhizomatics/updates2mqtt/issues/238) and [Update Commands Not Received](https://updates2mqtt.rhizomatics.org.uk/help/troubleshooting/#update-commands-not-received)
- The refusal is logged as an error, naming the topic
- It’s retried at each heartbeat, so commands are received again once the broker’s rules are fixed, without a restart
- The heartbeat has a new `command_subscriptions` section, and the healthcheck marks the container *unhealthy* while a command topic is refused
- `u2m-cli mqtt=check` tries subscribing to the command topic, and fails if it’s refused
- A topic cleaning subscription that’s refused is logged, saying its topics weren’t checked

## 📚 Documentation

- Documentation improved for help
- New product-specific icon

# 1.20.0

## ✨ Enhancements

- First steps towards Incus and Podman support
- Detects environment, and confirms accessible - for both new platforms
- Podman rootful implemented immediately since it already works with docker API client
- Podman rootless and Incus OCI to follow in future releases
- **Podman, in beta, rootful only**: rootless Podman isn’t supported yet. Containers on rootful Podman hosts are checked and updated through Podman’s Docker compatible API, using the existing Docker integration. See the new [Podman](https://updates2mqtt.rhizomatics.org.uk/configuration/podman/) page and [#17](https://github.com/rhizomatics/updates2mqtt/issues/17)
- Install types that work: Updates2MQTT as a container, with Podman’s socket mounted in place of Docker’s, or on the host, with the `podman-docker` package, or with `DOCKER_HOST` set to Podman’s socket and `compose_version: v1`
- Only containers managed by compose are updated. Containers started with `podman run`, or by Quadlet or systemd units, are checked for updates, but can’t be recreated
- Tested only with rootful Podman 5.4.2 and `docker-compose` 2.26 on Debian 13. `podman-compose`, SELinux hosts, and Updates2MQTT updating its own container on Podman are untested
- When Docker can’t be reached but rootful Podman’s socket is found, the log and heartbeat give the `DOCKER_HOST` setting that would use it. A rootless Podman socket is reported as not supported yet
- **Incus, not supported**: Updates2MQTT only confirms that Incus is there. Nothing in Incus is scanned or updated. See [#230](https://github.com/rhizomatics/updates2mqtt/issues/230)
- When Docker can’t be reached, a local Incus API is reported in the log and heartbeat, with its version
- Running inside an Incus instance, such as an OCI app container, where the host’s Incus API isn’t passed in, the instance’s guest API at `/dev/incus/sock` is reported instead, with the instance type and host, but no version
- New `incus` and `podman` config blocks, each with an `enabled` option for these checks: unset checks only when Docker is disabled or can’t be reached, `true` always checks, `false` never checks

## 🐞 Bug Fixes

- With Docker enabled, which it is by default, but no Docker daemon to reach, such as an Incus host or a container without the Docker socket mounted, the app no longer exits with a stack trace. It logs a warning saying why Docker can’t be reached and what to do about it, keeps running, and connects to Docker on a later scan once it’s there
- Entities already published for Docker containers are kept while Docker is unavailable, rather than removed by the scan that found nothing
- Updates of compose services work with compose older than the `--yes` option, such as 2.26 packaged in Debian 13, rather than failing to recreate the container with `unknown flag: --yes`. Only affects running outside the Updates2MQTT image, which has its own compose

## 📝 Other changes

- The heartbeat message has a `providers` section
- Shows which providers, e.g. Docker, are available, with diagnosis when it isn’t, and updated if becomes available
- See [Interface Reference](https://updates2mqtt.rhizomatics.org.uk/developer/interface_reference/#heartbeat-topic)
- Fixed missing `latest` tag on release images

## 📚 Documentation

- New [Podman](https://updates2mqtt.rhizomatics.org.uk/configuration/podman/) page for the rootful Podman beta: setting up as a container or installed on the host, what’s been tested, and limitations

# 1.19.1

## 🔒 Security

- New `strict` option in the `docker.registry` config section, on by default, refuses registry data that can’t be verified rather than trusting the registry. See [Supply Chain Protection](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#strict-registry-checks)
- The digest a registry reports for a tag has to match the manifest it serves. This is the digest shown in Home Assistant, recorded in the release history and pulled by an update
- Digests in an algorithm that can’t be computed are rejected, rather than trusted
- Image signature checks will be added to this option later, see RFC 0002
- Warning in log if strict mode off
- An image that fails a registry check is shown with no update, and an error is logged

## 🐞 Bug Fixes

- Local builds of common packages now get the package’s logo and release notes, rather than the Docker logo. Compose names a locally built image after the project and service, so it never matched the package’s image name, and is now matched by the git repo’s remote URL against the package’s `source_repo_url` instead. See [Local Builds](https://updates2mqtt.rhizomatics.org.uk/local_builds/#logos-and-release-notes)
- `updates2mqtt` common package given a `source_repo_url`
- Local builds from a git repo no longer report their base image’s version, revision and source repo as their own, as with an app built on the `uv` image. `docker compose build` doesn’t set the OCI `org.opencontainers.image.*` labels, so these are now ignored for local builds, and the git repo used instead

## 📝 Other changes

- Version of Python logged at startup
- Badges and docs are published from main by their own workflow, so CI and the release workflows that call it run with a read-only token
- The weekly image scan runs the scanner without permission to start workflows, which is limited to a separate rebuild job

## 📚 Documentation

- New developer documentation
- *Interface Reference* for the MQTT topics and message schemas
- *Configuration Reference* generated from the configuration classes
- The test coverage report is published on the documentation site again
- *Improving Security* updated for registry strict mode

# 1.19.0

Security hardening, following an audit of how container settings, git, MQTT commands and the build pipeline could be misused. See [Improving Security](https://updates2mqtt.rhizomatics.org.uk/configuration/security/)

## 🚨 Breaking changes

- Labels embedded in images are now ignored unless the image is explicitly trusted, see the *Security* section below.
- `mosquitto` and `jq` removed from images, replaced by the built-in MQTT health check introduced in v1.12.0

## 🔒 Security

### Container settings

- **Breaking:** settings that come from an image’s own labels or environment, rather than being set on the container, are now ignored, apart from the picture, release notes and display name. An image could otherwise opt itself into *Auto* updates, switch off its cooldown, hide itself from update checks, or choose where git is run
- Set `updates2mqtt.*` labels and `UPD2MQTT_*` env vars in the compose file, `.env` file or `docker run` command, as most installs already do
- A setting ignored for this reason is logged once per container
- Docker Compose labels supplied by an image, not by Compose, are ignored, so an image can’t choose the directory `docker compose` runs in
- Picture and release notes settings are only accepted as `http://` or `https://` URLs
- New `trust_image_settings` option in the `docker` config section names images, such as your own, whose settings are all accepted as before. Entries are exact image refs, and wildcards are refused

### Local builds

- Git commands are no longer run through a shell, so a repo path can’t inject commands
- Repos are no longer added to the global git `safe.directory` list. Each git command marks its repo as safe for that command only, and runs with `ext::` remotes, `core.fsmonitor` and hooks switched off
- New `git_repo_roots` option in the `docker` config section limits local build repos to the listed directories
- Git is no longer run during scans when `allow_build` is off

### Installing updates

- `docker compose up` now runs with `--pull never`, so a service with `pull_policy: always` can’t replace the checked image by pulling the tag again
- An *Auto* update is skipped, until the next scan, if there’s no digest from the registry to pull by. Updates asked for from Home Assistant still pull the tag in that case, with a warning

### MQTT

- Retained messages on the command topic are ignored, as they’d repeat the install on every reconnect
- Commands can name the digest they expect, as `docker|<container>|install|sha256:...`, and are ignored if the latest scan found a different one
- A warning is logged at startup if the connection to a broker on another host isn’t encrypted

### Secrets

- Container environment variables are no longer logged when analyzing a container fails, and the `registry_token` setting is masked in debug logs
- A generated `config.yaml` is created readable only by its owner, and a warning is logged for an existing one that holds secrets and is readable by all users
- GitHub release lookups, which send the access token if one is configured, are only made for an exact `https://github.com/owner/repo` source URL

### Docker image

- **Breaking:** `mosquitto-clients` (`mosquitto_sub`, `mosquitto_pub`) and `jq` are no longer in the image, as the healthcheck stopped using them in 1.18.0. Use `u2m-cli mqtt=check` to test the broker connection from inside the container
- Version tags, such as `1.19.0`, are now immutable. Publishing fails if the tag is already in the registry
- The weekly rebuild for base image and system package fixes is published as a revision, `1.19.0-r1`, `1.19.0-r2` and so on, with the floating `1.19` and `release` tags moving to it
- The base image is pinned by digest, which Dependabot moves after its usual cooldown. The weekly rebuild only moves to a newer base image digest once it’s been published for 7 days

## 📝 Other changes

- Pull request documentation builds run in their own read-only CI job, separate from the job that publishes docs from `main`
- The last GitHub Action referenced by tag is now pinned by commit SHA
- The published image is signed with cosign, using the release workflow’s identity, and carries an SBOM attestation
- Linting no longer exempts `shell=True` subprocess calls
- Example compose file sets `no-new-privileges`
- `SECURITY.md` added, with how to report a vulnerability

## 📚 Documentation

- [Improving Security](https://updates2mqtt.rhizomatics.org.uk/configuration/security/) has a new section on the protections that have to be set up by hand, such as running as a non-root user, a read-only filesystem, and other containers that hold the Docker socket, and how to verify the published image
- README healthcheck description brought up to date, in all languages

# 1.18.0

First steps in protecting against supply chain attacks, from [RFC 0002](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0002-cyber_security/), see [Supply Chain Protection](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/)

## ✨ Enhancements

### Supply Chain Protection

- Updates now install exactly the image digest found by the last scan, rather than pulling the tag, so a tag moved between the scan and the install can’t swap in a different image
- The digest is pulled, e.g. `eclipse-mosquitto@sha256:...`, then tagged locally as before, so Docker Compose and Portainer use it unchanged
- If the digest is no longer in the registry, the update is abandoned rather than falling back to the tag, and the next scan finds the new digest
- New release history records when each image digest was first seen, in `release_history.json` next to `config.yaml`, so it survives container recreation and Updates2MQTT updating itself
- A full version tag, such as `2.0.18`, found pointing at a different digest is logged and reported in a new `tag_moved` attribute
- Update cooldown, how long a release has to be known before it’s eligible to install, is calculated and reported in a new `cooldown` attribute, but **not yet enforced**
- Defaults to `3d`, set with `cooldown` in the `docker` config section, or per container with the `updates2mqtt.cooldown` label or `UPD2MQTT_COOLDOWN` env var
- Measured from first sighting, or the GitHub release publication time if that’s later, as an image’s own creation time can’t be trusted
- A future release will hold back *Auto* updates until their cooldown has passed, with notice given first
- GitHub release publication time is captured as `published` in the release attributes

### Container selection

- Easily exclude experimental or one-off containers
- New `container_select` option in the `docker` config section ignores containers completely by name, e.g. experimental ones with `exclude: ["^lab_", "^beta_"]`. No patterns are set by default
- Ignored containers aren’t checked against registries or published, and anything published for them before is cleared at the next topic clean

### Single MQTT connection

- Topic cleaning now runs on the main MQTT connection, rather than opening a second one
- The container healthcheck no longer connects to MQTT. It reads a heartbeat file the app writes, recording when the app last ran its heartbeat, and when the broker last acknowledged one
- A stalled app is still restarted, as before. A broker that hasn’t acknowledged a heartbeat marks the container *unhealthy*, without restart loops while the broker is down
- The file defaults to `updates2mqtt.heartbeat` in the system temp directory. Set `U2M_HEARTBEAT_FILE` to move it, for both the app and the healthcheck, or `heartbeat_file` in the `node.healthcheck` config section for the app alone
- Existing compose healthchecks that pass the heartbeat topic still work, and the topic is no longer needed

## 🐞 Bug Fixes

- Brokers set to use the username as the client id, such as EMQX with *Use Username as Client ID*, no longer take over Updates2MQTT’s session every time topics are cleaned or the healthcheck runs, which showed as repeated `Disconnect failure from broker ... Session taken over` warnings and could cause update commands to be missed
- Topic cleaning no longer reacts to its own deletes, which could keep it deleting until its time limit
- A registry rate-limit response asking for a sub-second wait, such as GHCR’s `retry-after: 22.232µs`, now pauses that registry for 1 second rather than 15 minutes
- The wait is also read from the registry’s error message when there’s no `Retry-After` header, as GHCR does

## 📝 Other changes

- All GitHub Actions in the build and release workflows are now pinned by commit SHA, kept up to date by Dependabot
- `niquests` (http client) moved from dev to primary dependency in `pyproject.toml`

## 📚 Documentation

- [Improving Security](https://updates2mqtt.rhizomatics.org.uk/configuration/security/#docker-api-access) now covers restricting MQTT update commands with a Mosquitto ACL, and limiting Docker API access
- Design docs reorganized into RFCs, with the OCI client as RFC 0001, cyber security as RFC 0002 and configuration as RFC 0003
- [Design Principles](https://updates2mqtt.rhizomatics.org.uk/developer/design_principles/) added

# 1.17.6

## ✨ Enhancements

- New `updates2mqtt.name` container label, or `UPD2MQTT_NAME` env var, to set the title shown in Home Assistant in place of the generated one, e.g. `Mosquitto Broker` rather than `mosquitto Docker Image on nuc`
- Only the title changes, topics and entity ids still come from the container name
- Unrecognised `updates2mqtt.` labels or `UPD2MQTT_` env vars on a container are now logged as a warning, once per container, rather than silently ignored, to catch typos or settings copied from out of date guides
- `UPDATES2MQTT_` env vars, which have never been used, and unknown `U2M_` ones, are logged as a warning at startup

## 🐞 Bug Fixes

- Updating the MQTT broker’s own container no longer logs a `Disconnect failure from broker` warning, since the dropped connection is expected and reconnects, and is logged as information instead

## 📝 Other changes

- New FAQs on labels, compose paths, digests shown instead of versions, removing old images, and updating the broker container
- New *Testing an Update* section for Home Assistant, and a *Community Guides* section in Help
- Fixes to typos and broken links in *Customizing Containers*
- `ty` type check issues in the CLI fixed
- `paho-mqtt` updated from `v2.1.0` to `v2.2.0`, with improvements to keepalive handling and hardening against malformed packets.

# 1.17.5

## 🐞 Bug Fixes

- Warnings and errors from libraries such as `httpx`, `docker` and `paho` are now logged in the same format as the app’s own logs, with a level, timestamp and logger name, rather than as a bare message that log collectors couldn’t parse

# 1.17.4

## 🐞 Bug Fixes

- Rebuilds of an image with an unchanged version label, such as `master` or `nightly`, now show as e.g. `master:967348dc33c5` to `master:84c6c5ee889a` in the update, matching the format used once installed, rather than switching to image timestamps while an update is waiting
- The installed image id and registry image are now compared on their config digests, where previously the registry manifest digest never matched the local image id
- Home Assistant no longer lets the extra attributes topic override the update entity’s own `installed_version`, `latest_version` and `title`, which could briefly show an update as available with identical versions
- Images reused without a registry lookup, e.g. pinned or with registry checks disabled, keep their version and creation timestamp, which were being passed into the wrong fields

# 1.17.3

## ✨ Enhancements

### Docker image

- Docker CLI, `buildx` and `compose` now come from Docker’s own release images rather than its `apt` repository, which lags upstream releases. This picks up current releases with CVEs fixed, e.g. for `compress`
- Versions are pinned in the `Dockerfile`, currently Docker CLI 29.9.3, `buildx` 0.38.2 and `compose` 5.7.0, and kept up to date by Dependabot
- `uv`, used only to build the image, is also pinned rather than taking `latest`
- Weekly image rebuilds no longer count vulnerabilities in the Docker tools, since only a version bump, not a rebuild, can fix those

## 🐞 Bug Fixes

- Registry cache database is now closed at shutdown, once no update is still running

## 📝 Other changes

- Improvements to test stability
- Stricter `mypy` type checking, configured in `pyproject.toml` so editors, `uv run mypy` and pre-commit all agree

# 1.17.2

## 🐞 Bug Fixes

- Container level `updates2mqtt.version_policy` label, or `UPD2MQTT_VERSION_POLICY` env var, now takes effect whatever its case, e.g. `Digest` as documented, where previously only an exact uppercase value worked and others were silently ignored
- The official `ubuntu` image keeps its own version, rather than it being suppressed by the check that stops an Ubuntu base image’s version leaking into images built on it, such as `greptime/greptimedb`
- Test coverage improved, esp for MQTT module

# 1.17.1

## ✨ Enhancements

- Huge update to *Common Packages*, with 85 more common self-hosted images
- `hotio` auto package enrichment

## 📝 Other changes

- `hishel` explicitly capped at `<2.0.0` version for now

# 1.17.0

## ✨ Enhancements

### Home Assistant

- Update entity titles now lead with the container name, e.g. `frigate Docker Image on nuc` rather than `Docker Image for frigate on nuc`, so they read and sort better in Home Assistant

### Container registries

- New registry client, in the self-contained `updates2mqtt.oci` package, ready to publish as a separate library
- Private registries supported, using `docker login` credentials from the Docker config file, including credential helpers and identity tokens
- Logging in to Docker Hub also gets its higher rate limit
- See [Private Registries](https://updates2mqtt.rhizomatics.org.uk/configuration/remote_api_usage/#private-registries)

## 🐞 Bug Fixes

- A container caught mid-recreate by `docker compose`, briefly renamed `<id>_<name>`, is no longer published as an extra update entity
- Topic cleaning no longer logs every other integration’s update topic it skips, giving a count in its summary instead
- Content fetched by digest is checked against it
- Multi-platform images now match the platform variant, e.g. `arm/v7` rather than `arm/v6`

## 📝 Other changes

- Registry authentication now follows each registry’s own challenge, rather than a built in list of token services, so registries not specially known also work
- Image digest now worked out from the content where a registry doesn’t send it
- Local registries on `localhost` are reached over plain http, as Docker does
- One long-lived, cached connection to registries, rather than a new one for each request
- `u2m-cli` adds `referrers=<image>` to list signatures, SBOMs and other artifacts attached to an image
- Registry API stats count the expected first `401` challenge from each registry as an auth challenge, not an error

# 1.16.0

## ✨ Enhancements

### Parallel updates

- Updates now run in parallel, rather than one at a time, up to `max_concurrent_updates` (default 3, or `U2M_MAX_CONCURRENT_UPDATES` env var)
- Further updates show as in progress in Home Assistant while waiting for a free slot
- Compose restarts and builds, and Portainer redeploys, are still one at a time within the same project or stack
- `docker pull`, `git pull`, `docker compose build`/`up` and Portainer redeploys no longer block the service while they run, so heartbeats, scans and other commands carry on
- Container scans, and topic cleaning after a scan, also no longer block the service
- `docker compose` and `git` are now run directly rather than through a shell

### Self update

- When Updates2MQTT updates its own container, a short-lived helper container now runs the `docker compose up`, so the recreation completes even though the old container is stopped part way through
- Other updates in progress finish first, and new update requests are ignored until the restart
- The new container logs the helper’s result and removes it
- Falls back to the previous in-container recreate if the helper can’t be started

## 📝 Other changes

### Shutdown

- SIGTERM and SIGINT now stop the service promptly, including between scans, cancelling in-flight updates and marking the node offline before exiting

### Docker Image Shrink

- Remove build tooling and full docker engine from final Docker image
- Image now smaller, and has fewer things to flag as false positives in an image scan

# 1.15.0

## ✨ Enhancements

### Home Assistant

- Entities now report availability on MQTT broker
- Updates2MQTT publishes
  - `online` to `updates2mqtt/<node>/availability` when it connects
  - `offline` when it shuts down,
  - sets `offline` as its MQTT last will, so the broker publishes it if the service crashes or is killed.
- Every discovery config includes this as its `availability_topic`
- **Behaviour change**: while Updates2MQTT is down, including while it is updating its own container, its update entities in Home Assistant show as *unavailable* rather than keeping their last state. They come back when it reconnects
- See [Home Assistant Integration](https://updates2mqtt.rhizomatics.org.uk/home_assistant/#availability)

# 1.14.4

## 🐞 Bug Fixes

### Security

- Build chain certificate update for eMudhra intermediate ca certs issue
- Container rebuilt with latest `uv` version and os `ca-certificates` for eMudhra issue

## 📝 Other changes

- CI workflow now has a docker container integration test

# 1.14.3

## 🐞 Bug Fixes

### Portainer

- Wait for the stack deployment to complete, using the stack’s deployment status, rather than treating Portainer accepting the redeploy request as success.
- Portainer 2.41+ now deploys in the background, so a failed deployment was previously reported as a successful update. Failures now log Portainer’s error message, and a redeploy requested while another deployment of the stack is in progress waits for that to finish first

## 📝 Other changes

- Added dind test framework to automate integration testing for compose and portainer

# 1.14.2

## ✨ Enhancements

- A default `config.yaml` is no longer auto-generated when `MQTT_USER` and `MQTT_PASS` are set as env vars, since the env vars already fully describe the config, and it can create an unnecessary file. Set `U2M_AUTOGEN_CONFIG=1` to generate it anyway

## 🐞 Bug Fixes

- After an update, Home Assistant could keep showing the old installed version until the next scan or a restart of Updates2MQTT
- Most likely when updating via Portainer, where the redeploy can return before the container is recreated.
- The post-update rescan now waits (up to 60s) for the container to be running the newly pulled image before republishing its state

# 1.14.1

## ✨ Enhancements

### Portainer

- New `PORTAINER_CA_CERTS` env var, or `ca_certs` in config, to verify Portainer with a private root CA
- New `PORTAINER_VERIFY_SSL` env var, as alternative to `verify_ssl` in config

### Docker

- Optionally remove the replaced image after a successful update, using `remove_old_image` in config or `U2M_REMOVE_OLD_IMAGE` env var

### CLI

- `mqtt=check` also reports the update and Portainer settings, with the env var each comes from, and checks the Portainer `ca_certs` file exists

## 🐞 Bug Fixes

- When `PORTAINER_API_KEY` or `PORTAINER_URL` were set, an auto-generated config file copied their values into `config.yaml`, rather than referencing the env vars as for MQTT settings
- [Without a Configuration File](https://updates2mqtt.rhizomatics.org.uk/configuration/zero_config_file/index.md) docs listed `MQTT_PASSWORD` rather than the correct `MQTT_PASS` env var

## 📚 Documentation

- README and translations updated for Portainer support and old image removal

# 1.14.0

## ✨ Enhancements

### Portainer

- Initial API support for Portainer is provided, to bring it up to a similar level of functionality to the Docker Compose
- Instructions and limitations at [Portainer Configuration](https://updates2mqtt.rhizomatics.org.uk/configuration/portainer/index.md)
- This is in Beta at present, so use with caution, and feedback where you have issues

## 📝 Other changes

- Automated testing on every build extended to Py3.15, and backwards to Py3.14
- Omegaconf restricted to `<2.4.0` as [new release](https://github.com/hydra-ecosystem/omegaconf/releases#release-v2.4.0) broke many tests. Reviewing use of `pydantic` instead for config before embarking on upgrade for omegaconf (project has been moribund since 2022)

# 1.13.0

## ✨ Enhancements

### Compose

- Compose project name now passed with `-p` when restarting or building, so projects whose name differs from their directory are recreated in place rather than duplicated
- `can_restart` now only reported when the compose working directory is actually visible inside the Updates2MQTT container
- New `compose_path_found` and `compose_project` attributes in MQTT `installation_detail`, and a warning logged when the compose directory can’t be seen

### Portainer

- Portainer stacks detected from their `/data/compose/<id>` working directory, with a `portainer_stack_id` attribute added
- Containers in Portainer stacks can now be updated from Home Assistant, by redeploying the stack through the Portainer API ( [#18](https://github.com/rhizomatics/updates2mqtt/issues/18) )
- Configure with `PORTAINER_URL` and `PORTAINER_API_KEY` env vars, or a `docker.portainer` section in the config file
- Images are pulled locally first, and the redeploy doesn’t pull, so only the updated containers are recreated
- Web editor and Git stacks supported, Portainer itself and its agents are excluded

# 1.12.0

## ✨ Enhancements

### MQTT TLS

- More MQTT configuration available as environment variables
- `MQTT_TLS_MODE` ( `on`,`off` or `insecure`)
- `MQTT_TRANSPORT` ( `tcp`, `unix` or `websockets`)
- `MQTT_CERT_REQUIRED` ( `CERT_REQUIRED`, `CERT_OPTIONAL`, `CERT_NONE` )

### CLI

- CLI with no arguments now shows help instead of trying to look up a `frigate` container, and a Docker connection failure gives a one line error rather than a stack trace
- New `mqtt=check` CLI command to show MQTT settings (without secrets) and test the broker connection

## 🐞 Bug Fixes

- Rejected MQTT credentials at startup no longer wait for the full connection timeout

## 📝 Other changes

- Debug CLI script renamed from `cli` to `u2m-cli`, so it can be installed with `uv tool install updates2mqtt`

# 1.11.1

## 🐞 Bug Fixes

- Fix for [#175](https://github.com/rhizomatics/updates2mqtt/issues/175) (OCI_V2 lookup never finds an update for single-platform images without an image index)
- OCI_V2_MINIMAL mode now fixed
- CLI fixed for case sensitive API names
- Tag responses could be over-cached, registry `mutable_cache_ttl` now defaults to 1 hour
- Older caches entries will persist until cache directory cleaned out
- Image creation time now read correctly from OCI image config
- Python 3.13 compatibility issue found in config validation and resolved

## 📝 Other changes

- Minor dependency update
- Documentation site generation switched from mkdocs to ProperDocs
- `ty` now also used for type checking, and minor type fixes made

# 1.11.0

## ✨ Enhancements

### MQTT TLS

- `ca_certs` is now optional for TLS, so can default to built-in certificate authorities where broker has a public verified cert
- `tls_mode` can be `on`,`off` or `insecure`
- TLS keyfile password can be set using `client_key_password` in config or `MQTT_CLIENT_KEY_PASS` env var

### MQTT Transport

- The default `tcp` transport can now be overridden by using `transport` in MQTT configuration, for either `websockets` or `unix`

## 📝 Other changes

- Minor dependency update
- Upgraded ruff to `0.16.0` and enabled its huge number of new checks in that version, fixing minor issues identified

# 1.10.0

## ✨ Enhancements

- TLS support for MQTT brokers
- Password is no longer mandatory, to support client-cert auth, or no-auth
- Node name now defaults to $NODE_NAME if set, where no node name in config, failing which back to `os.uname()` as before
- Added more common Docker images, including Valkey, OpenClaw and Vaultwarden

## 📝 Other changes

- Dependency refresh

# 1.9.7

## ✨ Enhancements

- Add configurable MQTT keep alive, defaulting to 30 secs (previously hardcoded to 60s)
- Moved connection log line back to debug
- MQTT QoS changed to 1, so queued messages are resent if there is a disconnect. QoS logged.
- Reduce MQTT login churn where broker keep alive \<= client keep alive

# 1.9.6

## ✨ Enhancements

- MQTT now has a `connect_timeout` defaulting to 10 seconds, and will wait for this before attempting to publish scan updates

## 🐞 Bug Fixes

- Drop duplicate update commands when update for that component already in hand

# 1.9.5

## ✨ Enhancements

- Additional common packages added for logos and repos, including MariaDB and Redis
- Cache age stats easier to understand
- Common packages can have a list of image names
- Improve self-bounce behavior, allow more time for command to complete before exit

## 🐞 Bug Fixes

- Clean up lingering in progress state from previous update

## 📝 Other changes

- Dependencies update
- Replace TaskGroup with simpler `await` usage so MQTT updates appear as they happen rather than in bulk at end of scan

# 1.9.4

## ✨ Enhancements

- More defensive access to linuxserver.io docker image info to handle missing fields, prompted by changes to HomeAssistant image in early May 2026
- Better defensive data access on registry manifests, versions, labels, annotations

## 📝 Other changes

- Improved test coverage

# 1.9.3

## ✨ Enhancements

### Logging

- New option to emit JSON structured logs when running as server (not attached to terminal)

## 📝 Other changes

- Loggers cached as per structlog best practice, and colour switched off for headless tty

## 🐞 Bug Fixes

- Fixed stacktrace logs on server having `rich` library’s box drawing special chars

# 1.9.2

## 🐞 Bug Fixes

- Fix handling of expired Github access token

# 1.9.1

## ✨ Enhancements

- Translations for Dutch, French, German, Hindi, Italian, Japanese, Polish, Portuguese, Simplified Chinese and Spanish
- Vertalingen voor Nederlands, Traductions en français, Übersetzungen auf Deutsch, हिंदी में अनुवाद, Traduzioni in italiano, 日本語の翻訳, Tłumaczenia po polsku, Traduções em português, 简体中文翻译 en traducciones al español

# 1.9.0

## ✨ Enhancements

- Use the GitHub package versions API for GHCR images without a valid tag in image
- CLI improved to allow single container dump
- Github API now has its own `cache_ttl` config

## 📝 Other changes

- Refactor GitHub API code to separate module

# 1.8.5

## ✨ Enhancements

- Initial clean of MQTT topic on startup to remove any hanging in-progress status
- Default max summary size now 6K
- Truncation now logged

# 1.8.4

## ✨ Enhancements

### Release Info

- Default max summary size now 8K, to avoid Home Assistant warnings on state
- This limit can be increased, or removed, if the Update entities are excluded from Home Assistant’s state history

# 1.8.3

## ✨ Enhancements

- Release summaries can now have a max length, using `release_summary_max_size`, default 16k

# 1.8.2

## ✨ Enhancements

### Version Detection

- Tighten up auto and fallback rules for cases where digests don’t match
- Use versions in tag where they are SemVer or casual versions

### CLI

- Added `dump=csv`, `dump=json` and `help` commands

### Common Packages

- Added EMQX, Mosquitto, Plex, Emby, Tailscale, AppWrite, Traefik, Grafana, Prometheus, WhatsUpDocker, Lychee and HomeAssistant

# 1.8.1

## ✨ Enhancements

### Home Assistant

- Re-publish state every scan to ensure fresh
- Main discovery and state message now better in sync on `in_progress` flag
- State not published during update if Home Assistant mode off

### Version Detection

- Version Policy now includes `TIMESTAMP` for image creation date/time, which is also now part of auto version algorithm
- Version policy can be also be set in `custom_packages.yaml` or in the `packages` section of config
- Detect common mis-configuration where ubuntu base layer version published as derived image version

### MQTT

- MQTT result code, MID and publish status logged at debug, and at warning if non-success result code

# 1.8.0

## ✨ Enhancements

### Package Info

- The `common_packages.yaml` that ships inside the Docker image can be extended, or overridden, using the `packages` section of the main config file
- Source platform will be inferred, and verified, for GitHub, Gitlab, Quay, LSCR and Codeberg

### Release Notes

- If the component tag doesn’t match the release tag (e.g. `1.7.3` vs `v1.7.3`), an alt lookup will be made on latest github released, and used if the tag name on that release matches the expected tag, with a common `v`,`V`,`r` or `R` prefix
- A GitHub *personal access token* can now be added in the `github:` config section, which will increase number of API calls that can be made for release info before being throttled
- Release notes can be better guessed, subject to URL validation, for Gitlab and GitHub

### CLI

- Logging improved, with different default for container lookup, so there’s always some output from commands
- Added a `tags` option to retrieve list of known tags in the registry

### Housekeeping

- MQTT topic clean overhauled -
  - Now runs only after scan
  - Checks topics against current discoveries vs previous session key based check

# 1.7.3

## 🐞 Bug Fixes

- Minor fix for stats reporting

# 1.7.2

## ✨ Enhancements

### API Stats

- OCI v2 API client maintains api stats per host, and errors per status code, with a cache hit ratio and avg elapsed time

### Container Registry Checks

- The Config document is now also pulled in, which means more images have annotations, nice versions and release notes
- `OCI_V2_MINIMAL` option to make only the calls needed for version checks
- Diagnostic code now distinguishes two ways that different digests are checked between old and new
- Stats now tallied for all registry URL calls, and periodically logged

### CLI

- Colourful and jq friendly JSON output
- Log level now defaults to WARNING to make it easier to pipe results to `jq`, can change to see headers using `log_level=DEBUG`

## 🐞 Bug Fixes

- Fixed issues with docker.io fetches from CLI

# 1.7.1

## 📝 Other changes

- No code change, version changed to fix a pypi publish issue

# 1.7.0

## ✨ Enhancements

### OCI Container Registry APIs

- By default now uses the OCI v2 Distribution APIs rather than old Docker APIs via Docker SDK
- Older method can be switched back on using `docker.registry.api: docker_client` configuration
- Container registry also used where available to pull in annotations ( including a meaningful version ) using the OCI Distriubtion API
- Docker, GitHub GHCR, Gitlab, LSCR, Microsoft MCR and Codeberg configured
- Authentication logic to automatically adapt and retry dynamically for other platforms
- Annotations will be sourced from the Index or Manifest, with priority for the (platform-specific) manifest
- Digest matching adapts to different practices across repos
- Registries can now be selectively included/excluded using `registry_select` in Docker configuration section

### GitHub Release Enrichment

- Where an annotation points to a source URL and hash, this can be used to derive a `diff_url`, a direct link to the actual release notes, and a release summary pulled from the Github source repo releases and passed onto Home Assistant
- A token can be provided, e.g. a Personal Access Token, at container level using `UPD2MQTT_REGISTRY_TOKEN`
- Common packages now have a `source_repo_url` and don’t need a release notes URL too if on GitHub

### Version Policies

- Version policies available to make use of meaningful versions from annotations
- `AUTO` will detect what looks like a SemVer and report only the meaningful version to HA
- `VERSION`,`DIGEST` and `VERSION_DIGEST` can be used to fix on which fields to use
- If the chosen option isn’t available, next preference is for `version:digest` qualified version, falling back to whatever else is available
- Version policy can be set at container level using `UPD2MQTT_VERSION_POLICY` env var or corresponding label
- Version selection now has a diagnostic code, `version_basis`, that ties back to precisely which code used

### Local Docker Image Enrichment

- Metadata from local `org.opencontainers` labels published where available
- Added more packages to common-packages, vector and greptime

### Selective Home Assistant Discovery

- New `version_select` option in Docker config works like `image_ref_select` using the reported version instead

### Pinned Digests

- Better handling of tags with a pinned digest, e.g. `ghcr.io/immich-app/postgres:14-vectorchord0.4.3-pgvectors0.2.0@sha256:41eacbe83eca995561fe43814fd4891e16e39632806253848efaf04d3c8a8b84`

### API Throttling

- Throttling fixed for TTL taken from remote API
- Docker provider shuffles the list of containers it scans so if there is aggressive throttling there isn’t the same set of containers always getting scanned before the rate limit hits

### Caching

- Index and Manifest local cache age now reported on MQTT message
- Additional logging and defaults for caching
- Local cache TTL override can be removed by using `None` for cache_ttl in registry config

## 📝 Other changes

### py3.14

- Image now built with python 3.14 by default
- Tests update for py3.14 mock async changes

# 1.6.0

## ✨ Enhancements

### MQTT Topics

- Separated out generic and Home Assistant specific topics
- The *State*, *Command* and *Discovery* topics are strictly Home Assistant schema
- The full discovery attributes are now published on their own topic
  - This can also be supplied as additional attributes to the Home Assistant Update entity
  - These can be turned off using the `extra_attributes` flag in `homeassistant` config

### Selective Home Assistant Discovery

- New `image_ref_select` option in Docker config
  - List of `include` strings or regular expressions, containers which don’t match these won’t be Home Assistant discoverable
  - List of `exclude` strings or regular expressions, containers which match these won’t be Home Assistant discoverable
  - Containers not selected because of `image_ref_select` can still have an `Auto` update policy, so will be updated but not visible to Home Assistant

### Docker Labels

- Container customization can now be made by Docker labels instead of, or in addition to, env vars

### API Throttling

- Docker API now throttled per registry if receives 429 Too Many Requests
  - Uses `retry_after` header value, if missing or unreadable defaults to configurable `default_api_backoff`

### Local Builds

- General overhaul of some issues and improvements for local git repo image builds
- Version now synthesized in place of image version
  - `git:<short sha>` for current version
  - `git:<short sha>+<commits behind>` for latest version
- Auto update policy restricted to when there’s an update to build
- For local git repos, install available check made now at discovery time
  - Install update in HA only appears if there’s a pull available

## 📝 Other changes

- Many more test cases added, focusing on Docker and MQTT integration
- Self-bounce now recognized and attempts to set exit code to 1, though container may still override that

# 1.5.2

## 📝 Other changes

- Build backend changed to `uv_build`
- GitHub Actions workflows updated, including to new uv actions

# 1.5.1

## ✨ Enhancements

- `MQTT_VERSION` environment variable added, defaults to `3.11`
- `U2M_AUTOGEN_CONFIG` environment variable added to control auto-generation of config files and directories
- `U2M_LOG_LEVEL` environment variable added to set log level without config file
- Title generation for Docker images reverts to same whether HA device set or not

## 📝 Other changes

- Test added to ensure component always functions without a config file, if no env var present

# 1.5.0

## ✨ Enhancements

- Target specific service on docker compose commands, where available from `com.docker.compose.service` label
- Publication of `command_topic` for each discovery can now be forced with `force_command_topic` option
- More common packages: docker:cli
- Common packages can now match on the image ref rather than base name, for example `docker:cli`
- Common Packages now allow entries without all the values, initially `rtl_433` which lacks a logo

## 📝 Other changes

- Log level in config is now an enum, and forced to be upper case
- Removed unnecessary latest_version fields from config message, which also saves a redundant MQTT subscription
- Reduced log noise in INFO and increased logging detail for DEBUG

# 1.4.2

## ✨ Enhancements

- An `area` can be defined in the Home Assistant section of config and this will then be used as `suggested_area` for device

## 📝 Other changes

- Replace `origin` in config MQTT message with `device` for better HomeAssistant compatibility
- More testcases

## 📚 Documentation

- Icon and release note info added for Owntone, Nextcloud, n8n, and Homarr

# 1.4.1

## ✨ Enhancements

- More logging for Docker discovery on why Home Assistant doesn’t show an update button

## 📝 Other changes

- `MqttClient` is now `MqttPublisher` to avoid confusion with actual MQTT client
- Task cleanup now only interrupts explicit list of tasks - healthcheck and discovery tasks
- More test cases

# 1.4.0

## ✨ Enhancements

- MQTT protocol can now be set, to one of `3.1`,`3.11` or `5`
- Debug messages now provided for `on_subscribe` and `on_unsubscribe` callbacks

## 📚 Documentation

- Troubleshooting, installation, configuration docs updated, images optimized

# 1.3.7

## ✨ Enhancements

- Improved initial setup when run without config or env vars for MQTT

## 📝 Other changes

- Minor test deps update and pyproject docs

# 1.3.6

## ✨ Enhancements

- Changed exit code on graceful shutdown to 143
- App now exits if the MQTT username / password is not authorized
- Improved handling of env vars, default config now assumes MQTT_HOST etc unless overridden
- Will now run without a config if correct `MQTT_HOST`,`MQTT_USER`,`MQTT_PASS`,`MQTT_PORT` env vars set or match the defaults (`127.0.0.1:1883`)
- Deps update
