# Frequently Asked Questions

## Scanning

**Q**: How do I get Updates2MQTT to update Home Assistant every hour?

**A**: Set `scan_interval` in the Updates2MQTT config file to `3600`. This is the number of seconds Updates2MQTT sleeps between scans, and defaults to `10800` (3 hours).

conf/config.yaml

```yaml
scan_interval: 3600 # check for new versions every hour
```

Restart the container afterwards, for example `docker compose restart updates2mqtt`, to pick up the change. If you are running without a config file, see [Using a Config File](https://updates2mqtt.rhizomatics.org.uk/configuration/using_a_config_file/index.md) for how to create one.

There’s nothing to change in Home Assistant. It doesn’t poll Updates2MQTT; the MQTT Update entities change as soon as Updates2MQTT publishes the results of each scan. The interval is measured from the end of one scan to the start of the next, so scans won’t land exactly on the hour. A restart also triggers a fresh scan straight away.

Before going much lower than an hour, take a look at [Remote API Usage](https://updates2mqtt.rhizomatics.org.uk/configuration/remote_api_usage/#api-throttling), since registries like Docker Hub limit how many requests can be made per hour, especially when you have lots of containers.

**Q**: Why isn’t my `UPDATES2MQTT_CHECK_INTERVAL` (or `UPDATES2MQTT_CONTAINERS`, `UPDATES2MQTT_ALLOW_UPDATES`) setting doing anything?

**A**: Updates2MQTT has never used these env vars, though they appear in some guides online. The scan interval is `scan_interval` in the config file, as above. All containers are checked by default, and can be left out with `image_ref_select` or the `updates2mqtt.ignore` label, see [Customizing Containers](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#silencing-containers). Updates are allowed with `allow_pull`, `allow_restart` and `allow_build` in the `docker` section of the [config file](https://updates2mqtt.rhizomatics.org.uk/configuration/using_a_config_file/index.md). From v1.17.6, Updates2MQTT logs a warning at startup for any `UPDATES2MQTT_` env var, or unknown `U2M_` one.

## Containers

**Q**: Do I need to add `updates2mqtt` labels to every container?

**A**: No, every container is found and checked without any labels. Labels and `UPD2MQTT_` env vars are only for customizing a container, such as a logo, release notes link, [display name](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#display-names), or to have it ignored. See [Customizing Containers](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/index.md) for the full list. From v1.17.6, an unrecognised `updates2mqtt.` label is logged as a warning and ignored.

**Q**: How do I stop Updates2MQTT tracking experimental or temporary containers?

**A**: If they follow a naming convention, such as `lab_` or `beta_` at the start, exclude them by name in the `docker` section of the [config file](https://updates2mqtt.rhizomatics.org.uk/configuration/using_a_config_file/index.md), from v1.18.0:

config.yaml snippet

```yaml
docker:
  container_select:
    exclude:
      - ^lab_
      - ^beta_
```

They’re then ignored completely: not checked against registries, and not published to MQTT or Home Assistant. Anything already published for them is cleared at the next topic clean. Patterns are regular expressions matched anywhere in the name, so `^` anchors them to the start, and there are none by default. See [Silencing Containers](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#silencing-containers).

For a one-off container, set the `updates2mqtt.ignore: true` label or `UPD2MQTT_IGNORE=true` env var on it instead. To keep a container on MQTT but out of Home Assistant, use `image_ref_select`.

From v1.23.1, a container that’s been removed goes from MQTT and Home Assistant after the next scan. One that’s only stopped stays.

If containers that are gone still show in Home Assistant as *Unavailable*, their MQTT config has been removed without Home Assistant being told. Delete them in Home Assistant under *Settings → Entities*.

**Q**: Do I need a label to tell Updates2MQTT where the compose file is?

**A**: No. Docker Compose adds its own labels to each container it creates, including the directory it was run from, and Updates2MQTT uses those. There’s no `updates2mqtt.compose_path` label. What’s needed is for that directory to be mounted into the Updates2MQTT container at exactly the same path, so `/opt/HA:/opt/HA` rather than `/opt/HA:/compose`, otherwise it can report updates but can’t restart the container. See [Installation](https://updates2mqtt.rhizomatics.org.uk/installation/#docker).

**Q**: Why does Home Assistant show a hash like `2d4f8c1e9a3b` rather than a version like `2.0.18`?

**A**: Updates2MQTT shows a version only when it can be sure which version the image is, usually from an image label or annotation, or a version tag. Images pulled as `latest` without a version label, such as `eclipse-mosquitto:latest`, leave only the digest to go on. Pinning a version tag in the compose file, e.g. `eclipse-mosquitto:2.0.18`, usually fixes this, or the `version_policy` setting or `updates2mqtt.version_policy` label can change how the version is chosen, see [Customizing Versions](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#customizing-versions).

**Q**: Why doesn’t Home Assistant show an update that I know is out, or an `Auto` container install it?

**A**: From v1.22.0, updates wait until a release has been known for its cooldown, 3 days by default. The `held` attribute of the update entity in Home Assistant shows why, and until when. On a new installation, updates for images that aren’t on Docker Hub or Quay don’t show for the first 3 days, since Updates2MQTT has only just seen them, see [When a cooldown starts](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#when-a-cooldown-starts). To install one now, or change how long to wait, see [Update cooldown](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#update-cooldown). To be offered updates straight away, with a warning while they’re in cooldown, see [Offering updates during a cooldown](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#offering-updates-during-a-cooldown).

**Q**: Can I see updates in Home Assistant straight away, rather than after the cooldown?

**A**: Yes, set `hold_passive: false` in the `docker` section of the [config file](https://updates2mqtt.rhizomatics.org.uk/configuration/using_a_config_file/index.md), or from v1.23.1 the `U2M_HOLD_PASSIVE=false` env var on the Updates2MQTT container. For only one container, add the `updates2mqtt.hold_passive: false` label to it. Updates are then offered as soon as they’re found, and the release notes in the update dialog start with a warning until the cooldown ends. The warning is only in that dialog, so automations, or updating everything at once, can install a release without anyone seeing it. Containers on `Auto` still wait for the cooldown. See [Offering updates during a cooldown](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#offering-updates-during-a-cooldown).

**Q**: I run Updates2MQTT on lots of nodes, using only env vars. Can I control the cooldown without a config file on each?

**A**: Yes, from v1.23.1, with env vars on the Updates2MQTT container, which apply to every container on that node:

- `U2M_HOLD_PASSIVE=false` shows updates in Home Assistant as soon as they’re found, with a warning in the release notes while they’re in cooldown. Containers on `Auto` still wait
- `U2M_COOLDOWN=0` turns the cooldown off, for `Auto` too, as it was before v1.22.0. Or set a different wait, such as `U2M_COOLDOWN=1d`

docker compose snippet for Updates2MQTT

```yaml
    environment:
      - U2M_HOLD_PASSIVE=false
```

The settings in use are logged at startup. If a node still has a `config.yaml`, perhaps one generated by an earlier version, any `cooldown` or `hold_passive` in it is used instead of the env var, so remove those lines, or the file if you don’t need it. In v1.22.0 and v1.23.0 these can only be set for a whole node in the config file. The similar `UPD2MQTT_HOLD_PASSIVE` and `UPD2MQTT_COOLDOWN` only change the one container they’re set on. See [Without a Configuration File](https://updates2mqtt.rhizomatics.org.uk/configuration/zero_config_file/index.md) for all the env vars.

**Q**: Why can’t Home Assistant show that an update is in cooldown, with a button to install it anyway?

**A**: Home Assistant’s update entities have no idea of a cooldown, only an installed and a latest version. So Updates2MQTT has to either keep the update from Home Assistant until its cooldown ends, with the reason in the `held` attribute, or offer it with a warning in the release notes. There’s a [Home Assistant architecture discussion](https://github.com/home-assistant/architecture/discussions/1579) on supporting cooldowns properly for all kinds of update, including overriding one for an urgent fix, and rolling back. Add your support or ideas there if you’d find it useful. Until then, an update can be installed early [with an MQTT command](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#installing-during-a-cooldown).

**Q**: If a newer version comes out during a cooldown, will the first one still be installed when its own cooldown ends?

**A**: No, it’s replaced by the newer one, and the wait starts again. With the default 3 day cooldown, if `v1` is found on day 1 and `v2` on day 2, nothing happens on day 4, and on day 5 `v2` is offered in Home Assistant, or installed if the container is on `Auto`. Only the image a tag points to now is ever installed, since a release replaced that quickly may have been withdrawn for a good reason. If a tag changes too often to ever get through its cooldown, a warning is logged, and a shorter `updates2mqtt.cooldown` for that container, or a slower moving tag, will fix it. With `hold_passive` off, `Passive` containers are offered each new version straight away instead. See [Images that are updated often](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#images-that-are-updated-often).

**Q**: How can I stay a few days behind a nightly build, so each day I get the one from 3 days ago?

**A**: Updates2MQTT can’t do this yet, though it’s on the [roadmap](https://updates2mqtt.rhizomatics.org.uk/help/roadmap/index.md), since it only installs the image a tag points to now. If a shorter delay is enough, set a cooldown well under a day, so each build gets through before the next one replaces it. With the default 3 hour scan, this installs each nightly build within a day of it being published:

docker compose snippet

```yaml
    labels:
      updates2mqtt.update: Auto
      updates2mqtt.cooldown: 18h
```

For a longer delay, run a script once a day, from `cron` for example, and set the `updates2mqtt.ignore: true` label on the container so that Updates2MQTT leaves it alone. If the project publishes dated tags, use one in the compose file, such as `image: ghcr.io/example/app:nightly-${BUILD_DATE}`, and have the script set the date. If there was no build that day, the container is left as it is.

Dated tags

```bash
#!/bin/sh
set -eu
cd /opt/app
# replaces the whole .env file, so change this if you keep other settings there
echo "BUILD_DATE=$(date -d '3 days ago' +%Y%m%d)" > .env
docker compose up -d app
```

If there’s only a `nightly` tag, keep a dated copy of each day’s image. Set `image: app-delayed:current` and `pull_policy: never` in the compose file, and run `docker tag ghcr.io/example/app:nightly app-delayed:current` once to start with.

Only a nightly tag

```bash
#!/bin/sh
set -eu
IMAGE=ghcr.io/example/app:nightly
docker pull -q "$IMAGE"
docker tag "$IMAGE" "app-delayed:$(date +%F)"
due="app-delayed:$(date -d '3 days ago' +%F)"
if docker image inspect "$due" >/dev/null 2>&1; then
  docker tag "$due" app-delayed:current
  docker compose -f /opt/app/compose.yaml up -d app
fi
```

The copies build up, so remove old ones from time to time. Don’t use `docker image prune -a` for this, as it also removes the ones still waiting their turn. The scripts need the GNU version of `date`, as on most Linux distributions, though not Alpine.

Bear in mind that a fixed delay still installs a bad build 3 days later, even if it was replaced the next day, unlike a [cooldown](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#images-that-are-updated-often).

**Q**: Can I undo an update?

**A**: From v1.22.0, yes, with the `rollback` command, see [Rolling back](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#rolling-back).

**Q**: Does Updates2MQTT remove the old images after an update?

**A**: From v1.14.1 it can, but it’s off by default. Set `remove_old_image: true` in the `docker` section of the [config file](https://updates2mqtt.rhizomatics.org.uk/configuration/using_a_config_file/index.md), or the `U2M_REMOVE_OLD_IMAGE=true` env var, to remove the replaced image after a successful update, unless something else still uses it. From v1.22.0 it’s kept for as long as the container’s [cooldown](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#update-cooldown), 3 days by default, so the update can be [rolled back](https://updates2mqtt.rhizomatics.org.uk/configuration/supply_chain/#rolling-back). Images left over from before, or from updates made outside Updates2MQTT, can be cleared with `docker image prune`.

**Q**: Why does the log say git won’t read my local build’s repo, or `detected dubious ownership`?

**A**: The container’s git path is a folder inside a larger git repo, such as `/containers/myapp` in a repo at `/containers`, and the repo belongs to a different user from the one Updates2MQTT runs as. Running `git log` there yourself works, because you own the files. To allow it, mark the top directory of the repo as safe, in the environment of the Updates2MQTT container:

docker compose snippet

```yaml
    environment:
      GIT_CONFIG_COUNT: "1"
      GIT_CONFIG_KEY_0: safe.directory
      GIT_CONFIG_VALUE_0: /containers
```

Any new commit in the repo will then show as an update for that container, and installing it pulls the whole repo. If the container isn’t meant to be updated from git, remove its `UPD2MQTT_GIT_REPO_PATH` env var or `updates2mqtt.git_repo_path` label instead. See [Git errors in the log](https://updates2mqtt.rhizomatics.org.uk/local_builds/#git-errors-in-the-log) for other reasons git can fail.

**Q**: Something I’d changed inside a container went away after updating it. Why?

**A**: An update pulls the new image and recreates the container from it, exactly as `docker compose pull` and `docker compose up -d` would. Anything changed inside the old container, or a patched file from the image, is lost unless it lives on a mounted volume. If an app needs a step after every image update, such as re-applying a patch, either build it into a local image with a `Dockerfile` (see [Local Builds](https://updates2mqtt.rhizomatics.org.uk/local_builds/index.md)), or keep it on the default `Passive` update policy, so it’s only updated when you ask, and re-run the step afterwards.

## MQTT

**Q**: Why does the log show `Disconnect failure from broker` with `Session taken over` every few minutes?

**A**: Another MQTT connection is using the same client id as Updates2MQTT, so the broker drops one in favour of the other. The usual causes are:

- Two Updates2MQTT instances with the same node name, e.g. a copied `config.yaml` or `NODE_NAME`, as the client id is `updates2mqtt_<node name>`. Give each one its own `node.name`.
- A broker set to use the username as the client id, such as EMQX with *Use Username as Client ID* turned on, where every connection with the same username counts as the same client. From v1.18.0 Updates2MQTT makes only one connection, and its container healthcheck doesn’t connect to MQTT at all, so it works with this setting. With older versions, or anything else sharing the username, turn the setting off or give each its own username.

**Q**: Why is there a `Disconnect failure from broker` warning when I update my MQTT broker container?

**A**: Recreating the broker container drops Updates2MQTT’s connection to it, as it would any other MQTT client, and it reconnects automatically once the new broker is up. From v1.17.6, when this happens during an update it’s logged as information rather than a warning. The update entity for the broker may show as unavailable for a moment while it reconnects.
