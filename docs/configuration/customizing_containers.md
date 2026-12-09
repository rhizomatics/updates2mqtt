# Customizing Containers

Each container can be customized, so that when it appears in Home Assistant it has an appropriate logo for its icon, and useful release notes. Some of this is done by pre-loaded metadata, in `common_packages.yaml`, by API exploration or inference, and some needs to be done locally, especially for more unusual components.

## Logos and Release Notes

Individual docker containers can have customized entity pictures or release notes, using env variables, for example in the `docker-compose.yaml` or in a separate `.env` file:

```yaml title="docker compose snippet"
    environment:
      - UPD2MQTT_PICTURE=https://frigate.video/images/logo.svg
      - UPD2MQTT_RELNOTES=https://github.com/blakeblackshear/frigate/releases
```

or using labels

```yaml title="docker compose snippet"
    labels:
      updates2mqtt.picture: https://frigate.video/images/logo.svg
      updates2mqtt.relnotes: https://github.com/blakeblackshear/frigate/releases
```

The images will show up in the *Update* section of *Settings* menu in HomeAssistant,
as will the release notes link. SVG icons should be used.

## Customizing Versions

Updates2MQTT attempts to find the most human-friendly representation of image versions that
can be reliably used. Ideally that's a `v1.5.4` type version (whether formally SemVer or just traditional version).

By default, configurable using `version_policy` in the Docker section of the config, it uses an `auto` version policy that will choose the most meaningful, and fall back to digests where versions aren't available (usually via image labels/annotations). This will also take into account where updates are throttled, or a pinned digest declared in the container.

This can be overridden at container level using using the `updates2mqtt.version_policy` container label or `UPD2MQTT_VERSION_POLICY` environment variable:

   - `AUTO` - to do the best it can with versions, git repo digests, timestamps, index digests or config digests
   - `VERSION` - always choose simple version unless version not available
     - Some images use version oddly, where its more of a label applying to multiple releases than a version. Also
       there's no guarantee for container images that a human friendly version always points to the same thing.
     - This is useful where you know the image has sensible versions and trust it enough
   - `TIMESTAMP` - always use the creation timestamp of the image, where it's consistent with the digests
   - `DIGEST` - always use the 12-char abbreviated digest, even if version available
   - `VERSION_DIGEST` - use a `version:1234567890ab` style combo of version and digest id where both available

If the chosen option isn't available, they'll all fail back to `auto`. A diagnostic code, `version-select` that ties back to precisely which [code](https://github.com/rhizomatics/updates2mqtt/blob/main/src/updates2mqtt/integrations/docker.py#L533) used is included in the attributes.

## Pinned Releases

A container run from a version tag, such as `ghcr.io/blakeblackshear/frigate:0.18.3`, only ever
gets rebuilds of `0.18.3`, since that's all the tag points to. From v1.21.0, Updates2MQTT can look
through the registry's tags for a newer release, `0.18.4` say, and show it in Home Assistant.
This works for containers pinned to a digest as well, `frigate:0.18.3@sha256:...`, and for a bare
digest where the image has a version label. It's off by default, and set by `pinned_releases` in
the `docker` section of the config, for the level of change to look for:

- `OFF` - don't look for newer releases
- `PATCH` - only releases with the same major and minor version, `0.18.4` for `0.18.3`
- `MINOR` - releases with the same major version, `0.19.0` for `0.18.3`
- `MAJOR` - any newer release, `1.0.0` for `0.18.3`

```yaml title="config.yaml snippet"
docker:
  pinned_releases: minor
```

It can be switched on, off or to another level for one container, with the
`updates2mqtt.pinned_releases` label or `UPD2MQTT_PINNED_RELEASES` env var:

```yaml title="docker compose snippet"
    labels:
      updates2mqtt.pinned_releases: patch
```

Only tags of the same form count, so `1.2.3-alpine` is followed by `1.2.4-alpine`, but not by
`1.2.4`, `1.3` or `latest`, and pre-releases such as `1.2.4-rc1` are passed over unless the container
is already pinned to one. A tag whose image isn't built for the container's platform yet is passed over too.

The newer release can't be installed from Home Assistant, since the compose file names the old tag.
The update entity shows it as the latest version with no *Install* button, and the release notes start
with the image to change the compose file to. If an image for the pinned tag itself has changed, that
update is shown instead, as it can be installed, and the newer release is still in the entity's
`pinned_release` attribute. Looking for newer releases needs the `OCI_V2` or `OCI_V2_MINIMAL` registry API.

### Kinds of update

The entity's `update_kind` attribute says what sort of update it is:

- `floating_tag` - a new image for a tag that follows releases, such as `latest`, `stable` or `2`
- `rebuild` - a new image for a tag that names one release, such as `1.2.3`, so the same release rebuilt.
  The release notes start with a line saying so
- `pinned_release` - a newer release than the one the container is pinned to, as above
- `build` - new commits for a [local build](../local_builds.md)
- `none` - up to date

## Display Names

Each container shows up in Home Assistant with a title like `mosquitto Docker Image on nuc`, built from the container name, the type of update and the node name. From v1.17.6, to use a name of your own instead, set the `updates2mqtt.name` label or `UPD2MQTT_NAME` env var:

```yaml title="docker compose snippet"
    labels:
      updates2mqtt.name: Mosquitto Broker
```

This only changes the title. The MQTT topics and the Home Assistant `unique_id` still come from the container name, so the entity id Home Assistant first created stays the same. Entities can also be renamed in Home Assistant itself, from the entity's settings.

## Silencing Containers

### Ignoring containers by name

To have Updates2MQTT ignore containers completely by their name, for example experimental ones,
use `container_select` in the `docker` section of the config file, from v1.18.0. There are no patterns
by default. Patterns are [regular expressions](https://docs.python.org/3/library/re.html#regular-expression-syntax),
matched anywhere in the name, so use `^` for a prefix:

```yaml title="config.yaml snippet"
docker:
  container_select:
    exclude:
      - ^lab_
      - ^beta_
```

Ignored containers aren't checked against registries or published at all. Anything published for them
before is removed from Home Assistant at the next topic clean, after the following scan.

`include` works the other way round: only containers whose names match are checked, and if both are set,
`include` decides.

### Hiding containers from Home Assistant by image

If there are containers which are changing very frequently with development builds, or for other reasons
shouldn't be published to Home Assistant, then use the `image_ref_select` in configuration.

They will still be published to MQTT but not to the Home Assistant MQTT Discovery topic.

```yaml title="config.yaml snippet"
docker:
  enabled: true
  image_ref_select:
    exclude:
      - .*:nightly
      - .*:dev
```

Alternatively, set `UPD2MQTT_IGNORE` flag on the container itself to completely ignore it.


## Icon Sources

Updates look nicer in Home Assistant with a suitable icon. Updates2mqtt comes
pre-packaged with some common ones, in `common_packages.yaml`, and can automatically fetch them (and release links) for the popular [linuxserver.io](https://www.linuxserver.io) and [hotio](https://hotio.dev) packages.  

If you have something not covered, here are some good places to look for self-hosted app icons:

- [Homarr Dashboard Icons](https://github.com/homarr-labs/dashboard-icons)
- [Self Hosted Icons](https://selfh.st/icons/) ([repo](https://github.com/selfhst/icons))
- [Simple Icons](https://github.com/simple-icons/simple-icons)
- [Tabler Icons](https://tabler.io/icons)
- [Papirus Icons](https://github.com/PapirusDevelopmentTeam/papirus-icon-theme)
- [Homelab SVG Assets](https://github.com/loganmarchione/homelab-svg-assets)

## Environment Variables

The following environment variables can be used to configure containers for `updates2mqtt`:

| Env Var                    | Description                                                                                  | Default         |
|----------------------------|----------------------------------------------------------------------------------------------|-----------------|
| `UPD2MQTT_UPDATE`          | Update mode, either `Passive` or `Auto`. If `Auto`, updates will be installed automatically. | `Passive`       |
| `UPD2MQTT_PICTURE`         | URL to an icon to use in Home Assistant.                                                     | Docker logo URL |
| `UPD2MQTT_RELNOTES`        | URL to release notes for the package.                                                        |                 |
| `UPD2MQTT_GIT_REPO_PATH`   | Relative path to a local git repo if the image is built locally.                             |                 |
| `UPD2MQTT_IGNORE`          | If set to `True`, the container will be ignored by Updates2MQTT.                             | False           |
| `UPD2MQTT_NAME`            | Display name for the update in Home Assistant, in place of the generated title.              |                 |
| `UPD2MQTT_COOLDOWN`        | Update cooldown for this container, e.g. `72h`, `7d`, or `0` for none, see [Supply Chain Protection](supply_chain.md#update-cooldown). From v1.18.0 | `docker` `cooldown` setting |
| `UPD2MQTT_PINNED_RELEASES` | Newer releases to show for a container pinned to a version, `Off`, `Patch`, `Minor` or `Major`, see [Pinned Releases](#pinned-releases). From v1.21.0 | `docker` `pinned_releases` setting |
| `UPD2MQTT_VERSION_POLICY` | Change how version derived from container label or image hash, `Version`,`Digest`,`Version_Digest`,`Timestamp` with default of `Auto`|
| `UPD2MQTT_REGISTRY_TOKEN` | Access token for authentication to container distribution API, as alternative to making a call to `token` service |

## Docker Labels

Alternatively, use Docker labels

| Label                          | Env Var                    |
|--------------------------------|----------------------------|
| `updates2mqtt.update`          | `UPD2MQTT_UPDATE`          |
| `updates2mqtt.picture`         | `UPD2MQTT_PICTURE`         |
| `updates2mqtt.relnotes`        | `UPD2MQTT_RELNOTES`        |
| `updates2mqtt.git_repo_path`   | `UPD2MQTT_GIT_REPO_PATH`   |
| `updates2mqtt.ignore`          | `UPD2MQTT_IGNORE`          |
| `updates2mqtt.version_policy`  | `UPD2MQTT_VERSION_POLICY`  |
| `updates2mqtt.registry_token`  | `UPD2MQTT_REGISTRY_TOKEN`  |
| `updates2mqtt.name`            | `UPD2MQTT_NAME`            |
| `updates2mqtt.cooldown`        | `UPD2MQTT_COOLDOWN`        |
| `updates2mqtt.pinned_releases` | `UPD2MQTT_PINNED_RELEASES` |

Labels take precedence over env vars where both are set. In the list form of compose `labels`, don't put quotes around the value, since `- updates2mqtt.name="Mosquitto"` makes the quotes part of the name; use the map form shown here, or `- updates2mqtt.name=Mosquitto`.

None of these are required. Containers are found and checked for updates without any labels, and the location of the compose file is taken from the labels Docker Compose adds itself, so there's no need for a compose path label.

Any `updates2mqtt.` label or `UPD2MQTT_` env var that isn't in this list, often a typo or a setting copied from an older guide, is logged as a warning, once per container, from v1.17.6, and otherwise ignored.


```yaml title="Example Compose Snippet"
restarter:
    image: docker:cli
    command: ["/bin/sh", "-c", "while true; do sleep 86400; docker restart mailserver; done"]
    labels:
        updates2mqtt.relnotes: https://component.my.com/release_notes
```

## Where Settings Have to be Set

From v1.19.0, only the picture, release notes and display name settings are accepted when they come
from the image itself, that is from a `LABEL` or `ENV` in its Dockerfile. All the others decide what
gets updated, when, and where commands are run, so they have to be set on the container, in the
compose file, an `.env` file or the `docker run` command. This stops an image opting itself into
automatic updates, switching off its own cooldown, or hiding itself from update checks.

A setting that's ignored for this reason is logged once per container as
`Ignoring container setting supplied by the image`. If you build your own images with these settings
baked in, move them to the compose file. Setting the same value in the compose file as the image
already has doesn't count, since Docker reports the two identically.

The picture and release notes settings must be `http://` or `https://` URLs, anything else is ignored.

### Trusting an image's own settings

If you do want an image to carry its own settings, typically one you build and publish yourself,
list it as `trust_image_settings` in the `docker` section of the config. Every setting is then
accepted from that image's labels and environment, as it was before v1.19.0:

```yaml title="config.yaml snippet"
docker:
  trust_image_settings:
    - ghcr.io/myorg/myapp
    - registry.example.com/tools/backup:2.1
```

Each entry is an image ref exactly as it's written in the compose file. Without a tag it covers that
image at any tag or digest, and with a tag or digest it covers only that one. Wildcards and patterns
such as `ghcr.io/myorg/*` are refused, and logged at startup, so that trust is always given to a named
image, not to everything in a registry or organisation.

Trusting an image means trusting everyone who can push to it: with these settings it can turn on
automatic updates for itself, and choose where git commands are run.
