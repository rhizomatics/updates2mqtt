# Supply Chain Protection

Supply chain attacks, where a malicious release is published through a project’s own account or build pipeline, are increasingly common. An updater that installs releases as soon as they appear can spread one quickly, so Updates2MQTT is adding protections in stages. The full plan is in [RFC 0002](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0002-cyber_security/index.md).

From v1.18.0:

- Updates install exactly the image that was checked
- Updates2MQTT keeps a release history of when it first saw each image
- A version tag that’s been re-pushed with different content is reported
- An update *cooldown* is calculated and reported

From v1.22.0:

- The cooldown holds updates back, both in Home Assistant and for *Auto* updates
- An update can be rolled back
- Every update and rollback is recorded in an audit log

From v1.23.0:

- Who signed an image can be reported, with a warning if that changes

## Installing exactly what was checked

Before v1.18.0, an update pulled the image’s tag, such as `eclipse-mosquitto:latest`, and got whatever the registry served at that moment. If the tag had moved since the last scan, that could be a different image from the one shown in Home Assistant.

Now an update pulls the exact digest found by the last scan, e.g. `eclipse-mosquitto@sha256:...`, then tags it locally as `eclipse-mosquitto:latest`, so Docker Compose and Portainer use it just as before. If that digest is no longer available from the registry, the update is abandoned rather than pulling the tag. The next scan picks up the new digest, and the update can be retried.

This applies when the registry check is enabled. Containers with a digest pinned in their compose file, e.g. `nginx:1.27@sha256:...`, are pulled by that ref, as before.

From v1.19.0:

- `docker compose up` is run with `--pull never`, so a service with `pull_policy: always` can’t have Compose pull the tag again, and replace the image that was checked
- If the last scan has no digest for the image, for example because the registry was rate limiting, an *Auto* update is skipped until a scan finds one. An update asked for from Home Assistant still pulls the tag, with a warning in the log

From v1.23.1, an update already found stays on show if the registry then can’t be reached, has a server error or is rate limiting, until it answers again or Updates2MQTT restarts. An *Auto* update waits for that answer, and one asked for from Home Assistant pulls the digest found before.

## Release history

Updates2MQTT records when it first saw each image digest, in `release_history.json` alongside `config.yaml` in the `conf` directory. It’s kept there because `conf` is always a mounted volume, so the history survives the Updates2MQTT container being recreated, including when it updates itself.

An image’s own creation time can’t be relied on, since it’s set by whoever built the image, and reproducible builds often set it to 1970. So the first sighting is used to measure how long a release has been around. If a GitHub release for the version was published later than that, the later time is used instead. Other sources only ever make the wait longer, never shorter.

The file is small, as only the latest 50 digests and versioned tags are kept for each image. If it’s deleted or becomes unreadable, Updates2MQTT starts a new one, and every image is treated as newly seen, which is the safe outcome. Upgrading to v1.18.0 starts the history, so every image counts as first seen on the day of the upgrade.

## Tag moves

A full version tag such as `2.0.18` usually refers to one fixed image. If Updates2MQTT sees a version tag pointing at a different digest from before, it logs it, and reports it in the `tag_moved` attribute with the previous and new digests and when it happened. The new digest also starts its own cooldown.

A moved tag isn’t always a problem. Some publishers, including Docker’s *Official Images* such as `postgres` and `nginx`, rebuild existing version tags to pick up base image security fixes. But it’s worth a look when it happens to an image you don’t expect it from. Tags that are meant to move, such as `latest`, `stable`, or a short version like `3.13`, aren’t reported.

## Update cooldown

A cooldown is how long a release has to have been around before it’s eligible to install. Most supply chain attacks are found and removed within days, so waiting a little avoids most of them, while still getting fixes reasonably quickly.

An update is held until its cooldown ends. Home Assistant isn’t offered it until then, so its *Install* button is greyed out, and the entity’s `held` attribute says why. It’s also logged, once for each new image. What the next scan does after that depends on the container’s update policy:

- **Passive**, the default: the update is offered in Home Assistant, for you to install
- **Auto**: the update is installed

Changed in v1.22.0

Before v1.22.0 the cooldown was only reported. Updates were offered in Home Assistant, and *Auto* ones installed, straight away. To go back to that, set `cooldown: 0`, or `U2M_COOLDOWN=0` from v1.23.1, for all containers or only the ones that need it. `off` does the same as `0` in releases after v1.23.1.

This includes Updates2MQTT’s own container. Local builds have no cooldown.

### When a cooldown starts

From v1.23.0, a cooldown starts when the registry says the tag was pushed, for images on Docker Hub and Quay. For other registries, including GHCR, or if the registry can’t be asked, it starts when Updates2MQTT first sees the release.

The date in the image itself isn’t used, as whoever built the image can set it to anything. If the release was published on GitHub later than it was pushed or first seen, the cooldown starts then instead.

New installations

On a new installation every release has only just been seen, so for images that aren’t on Docker Hub or Quay, Home Assistant shows no updates for the first 3 days. The `held` attributes and the log show what was found.

### Changing the cooldown

The default is 3 days, and the setting in use is logged at startup. Change it for all containers in the `docker` section of the config file:

config.yaml snippet

```yaml
docker:
  cooldown: 72h # or e.g. 3d, 1w, 90m, or 0 to turn off
```

Units are `m` minutes, `h` hours, `d` days or `w` weeks, and a plain number is taken as hours.

From v1.23.1, there’s also a `U2M_COOLDOWN` env var for the Updates2MQTT container, e.g. `U2M_COOLDOWN=72h`, for use [without a config file](https://updates2mqtt.rhizomatics.org.uk/configuration/zero_config_file/index.md). If there’s a config file with `cooldown` in it, the file is used instead.

Or set it for one container with a label or env var, which takes precedence:

docker compose snippet

```yaml
    labels:
      updates2mqtt.cooldown: 7d
```

or `UPD2MQTT_COOLDOWN=7d` in the container’s environment. An invalid value is logged as a warning, and the `docker` setting is used instead.

### Offering updates during a cooldown

To be offered updates for *Passive* containers as soon as they’re found, switch off `hold_passive`:

config.yaml snippet

```yaml
docker:
  hold_passive: false
```

or, from v1.23.1, set `U2M_HOLD_PASSIVE=false` in the environment of the Updates2MQTT container, for use [without a config file](https://updates2mqtt.rhizomatics.org.uk/configuration/zero_config_file/index.md). If there’s a config file with `hold_passive` in it, the file is used instead.

To do so for only one container, use the `updates2mqtt.hold_passive: false` label or `UPD2MQTT_HOLD_PASSIVE=false` in that container’s environment. The release notes in Home Assistant’s update dialog then start with a warning for as long as the cooldown lasts:

> ⚠️ **In cooldown until 27 Dec 2026 12:20 UTC.** This release was only first seen on 24 Dec 2026 12:20 UTC.

It’s only a warning, and pressing *Install* installs the update. *Auto* updates are still held.

### Cooldown attributes

When an update is available, its Home Assistant entity has a `cooldown` attribute:

| Attribute             | Meaning                                                                                                                                                                           |
| --------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `policy`              | The cooldown setting that applies, e.g. `3d`                                                                                                                                      |
| `release_time`        | When the cooldown started                                                                                                                                                         |
| `release_time_source` | `registry_pushed` if Docker Hub or Quay say when the tag was pushed, `first_seen` from the release history if not, or `release_published` if a GitHub release was published later |
| `until`               | When the update becomes eligible                                                                                                                                                  |
| `active`              | `true` until then                                                                                                                                                                 |
| `enforced`            | `true` if it holds the update back, `false` if there’s only a warning, with `hold_passive` off                                                                                    |

These can be used in Home Assistant templates and automations, for example to show how long is left, or to only install updates whose cooldown has finished:

template example

```yaml
{{ state_attr('update.dockernuc_docker_mosquitto', 'cooldown').until }}
```

While an update is held, there’s also a `held` attribute:

| Attribute | Meaning                                                                             |
| --------- | ----------------------------------------------------------------------------------- |
| `reason`  | `cooldown`, or `rolled_back` for a release you’ve [rolled back](#rolling-back) from |
| `since`   | When this container’s updates started being held                                    |
| `until`   | When the hold ends, or empty if it’s until there’s a newer release                  |

### Installing during a cooldown

A command always installs the update, whatever its cooldown. Use one if a release fixes something urgent. From a Home Assistant script, automation or *Developer Tools → Actions*:

Home Assistant action

```yaml
action: mqtt.publish
data:
  topic: updates2mqtt/dockernuc/docker
  payload: docker|mosquitto|install
```

The [command topic](https://updates2mqtt.rhizomatics.org.uk/developer/interface_reference/#command-topic) can also name the digest to install, so nothing else can be installed in its place.

### Images that are updated often

Only the image a tag points to now is ever installed. If a tag moves to a newer image during a cooldown, the wait starts again for the new one, and the one it replaced is never installed, since a release replaced that quickly may have been withdrawn for a good reason.

So a container on a tag that’s updated every day or two, such as a `nightly`, may never get through a 3 day cooldown. A warning is logged once updates have been held for three times the cooldown. Give that container a shorter `updates2mqtt.cooldown`, or use a tag that changes less often.

## Rolling back

If an update turns out badly, the `rollback` command goes back to the image it replaced:

Home Assistant action

```yaml
action: mqtt.publish
data:
  topic: updates2mqtt/dockernuc/docker
  payload: docker|mosquitto|rollback
```

The previous image is used if it’s still on the host, and otherwise pulled again by its digest. The container is then recreated in the same way as for an update. The entity’s `rollback` attribute has the version, digest and time of the update that would be undone, and is empty if there’s nothing to roll back.

- That release is then held, so it isn’t offered in Home Assistant, or installed by *Auto*, until there’s a newer one. An install command still installs it. With `hold_passive` off, *Passive* containers are still offered it
- Only the image changes. If the newer version changed its data, such as migrating a database, the older one may not be able to read it, so check the application’s own advice, and your backups
- It goes back one update, made by Updates2MQTT v1.22.0 or later, and only while the container still runs what that update installed
- Containers pinned to a digest, and local builds, can’t be rolled back
- If other containers use the same image and tag, they’ll go back too when next recreated by Docker Compose

With `remove_old_image` on, a replaced image is kept until the new one has run for the container’s cooldown, and then removed, so it’s there if it’s needed.

## Audit log

Each update and rollback, successful or not, is added to `update_audit.jsonl` in the `conf` directory, one JSON object to a line, with:

- when it happened, the container and the image
- `trigger`, either `auto` for the update policy, or `command` for Home Assistant and anything else that uses the command topic
- the versions and image ids before and after, and the digest installed
- whether it was `during_cooldown`
- `result`, which is `ok`, `failed`, or `started` for Updates2MQTT updating itself, as it’s replaced before the outcome is known

Updates2MQTT only ever adds to it, so delete or rotate it yourself if it gets too long.

## Image signatures

Some publishers sign their images with [Sigstore](https://www.sigstore.dev), usually from the project’s own build workflow. From v1.23.0, Updates2MQTT can check those signatures, and report who made them. It’s off by default, as it means more requests to registries:

config.yaml snippet

```yaml
docker:
  check_signatures: true
```

or, from v1.23.1, set `U2M_CHECK_SIGNATURES=true` in the environment of the Updates2MQTT container, for use [without a config file](https://updates2mqtt.rhizomatics.org.uk/configuration/zero_config_file/index.md). If there’s a config file with `check_signatures` in it, the file is used instead.

If the new image isn’t signed by the same signer as the installed one, or isn’t signed at all when the installed one was, a warning is logged, once for each new image. That can happen when a publisher changes how they build their images, but also if someone else has published one in their name, so check before updating.

**It only reports.** Nothing is held back, for *Auto* updates either, and cooldowns aren’t changed. Once you’ve updated, the new image’s signer is the one later images are compared with.

The `signature` attribute has:

| Attribute           | Meaning                                                                                                                                                                              |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `status`            | `verified`, `unsigned`, `unverified` if there are signatures but none could be verified, or `unknown` if they couldn’t be checked, for example because the registry is rate limiting |
| `signers`           | The `identity` of each signer, usually the web address of a build workflow, and the `issuer` that vouched for them, such as GitHub                                                   |
| `installed_status`  | The same as `status`, for the installed image                                                                                                                                        |
| `installed_signers` | The same as `signers`, for the installed image                                                                                                                                       |
| `change`            | `signer_changed`, `missing` or `unverified` if the new image’s signature isn’t as good as the installed one’s, otherwise empty                                                       |

Images are often signed a little after they’re pushed, so `change` stays empty, and nothing is logged, until the new image has been known for a couple of hours.

### What a signature tells you

A signature shows where an image came from, not that it’s safe. A malicious release made through the project’s own build workflow is signed just like any other, which is what cooldowns are for. Anyone can sign an image, so look at who the signer is, not only that the status is `verified`.

Most images aren’t signed, or not in a way that can be found. Of 24 popular images checked in December 2026, only five had signatures that Updates2MQTT can find. It doesn’t find or verify:

- signatures made by older versions of cosign, saved as a tag ending in `.sig`
- signatures made with a key pair, rather than an identity
- attestations kept by GitHub, but not in the registry
- signatures only on the image for one platform, rather than the multi-platform image
- the provenance Docker’s BuildKit adds, which isn’t signed

The same image can be signed in one registry and not in another. For example, Dex is signed on GHCR, but not on Docker Hub.

### Requirements

Updates2MQTT needs to reach `tuf-repo-cdn.sigstore.dev` for Sigstore’s public keys, which it downloads when first needed and then daily. If it can’t, the status is `unknown`. Nothing about your containers is sent there.

The Docker image has everything needed. If you installed from PyPI, add the `signatures` extra, which installs about 40 MB of further packages:

```bash
pip install "updates2mqtt[signatures]"
```

## Strict registry checks

Anything Updates2MQTT fetches from a registry by its digest, such as a platform’s image manifest or an image config, is always checked against that digest. But a scan looks an image up by its tag, such as `latest`, and the registry then says which digest the tag points to, in a response header. That digest is the one shown in Home Assistant, recorded in the release history, and pulled by an update.

Strict mode, on by default, checks that header rather than trusting it, and refuses registry data it can’t verify:

- The digest a registry reports for a tag must match the manifest it serves
- A digest in an algorithm Updates2MQTT can’t compute is rejected, rather than trusted

To switch it off, which logs a warning at startup:

config.yaml snippet

```yaml
docker:
  registry:
    strict: false
```

A registry that follows the OCI specification always passes these checks. If one fails, the image is shown with no update, and an error is logged, as either the registry or something between it and Updates2MQTT is serving content that isn’t what it claims to be.

Strict mode applies to the built-in registry client, the default `OCI_V2` and `OCI_V2_MINIMAL` values of `docker.registry.api`, not to `DOCKER_CLIENT`.

## Related

- [Improving Security](https://updates2mqtt.rhizomatics.org.uk/configuration/security/index.md), including restricting who can send update commands over MQTT
- [RFC 0002 Cyber Security](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0002-cyber_security/index.md), for the full plan, including image scanning
