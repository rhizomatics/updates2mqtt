---
icon: material/file-cog
description: Creating the optional config.yaml, with an example of every setting
---

# Using A Configuration File

The configuration file is optional, and only needed if you have to override the defaults. See [Without a Config File](zero_config_file.md) for the alternatives.

Create file `config.yaml` in `conf` directory. If the file is not present, a default file will be generated, and the parent directory if necessary, unless `MQTT_USER` and `MQTT_PASS` are both set as env vars, since the configuration is then already complete. Set `U2M_AUTOGEN_CONFIG=1` to always generate the file, or `U2M_AUTOGEN_CONFIG=0` to never generate it.

## Example configuration file

This is a maximal config file, the minimum is no config file at all, which will generate a default config file. The only mandatory values are the MQTT user name and password, everything else can be omitted ( although
its best to have at least a `node` `name` value so HomeAssistant doesn't show some ugly generated Docker host name).

```yaml title="config.yaml snippet"

node:
  name: docker-host-1 # Unique name for this instance, used to name MQTT entities. Defaults to O/S hostname
  git_path: /usr/bin/git # Path to git inside container, needed only if non-default and using local docker builds
  healthcheck:
    enabled: true
    interval: 300 # publish a heartbeat every 5 minutes
    topic_template: healthcheck/{node_name}/updates2mqtt
    heartbeat_file: /tmp/updates2mqtt.heartbeat # read by the container healthcheck, empty to not write one, or set U2M_HEARTBEAT_FILE
mqtt:
  host: ${oc.env:MQTT_HOST}
  user: ${oc.env:MQTT_USER}
  password: ${oc.env:MQTT_PASS} # Use an environment variable for secrets
  port: ${oc.env:MQTT_PORT}
  topic_root: updates2mqtt
  protocol: 3.11 # Can be changed to 5 if your broker supports it
homeassistant:
  discovery:
    prefix: homeassistant # Matches the default MQTT discovery prefix in Home Assistant
    enabled: true
  state_topic_suffix: state
  device_creation: true # create a Home Assistant device and associate it with each update entity
  area: "Server Room" # suggest an area for Home Assistant to give to the Device
  extra_attributes: true # use `json_attributes_topic` feature in Home Assistant to source state attributes from discover
  force_command_topic: false # create a command topic even if there's no support for automated update
docker:
  enabled: true
  allow_pull: true # if true, will do a `docker pull` if an update is available
  allow_restart: true # if true, will do a `docker-compose up` if an update is installed
  allow_build: true # if true, will do a `docker-compose build` if a git repo is configured
  git_repo_roots: [] # directories local build git repos must be inside, e.g. [/home/containers], any path if empty
  trust_image_settings: [] # images allowed to supply any setting from their own labels, exact refs only, no wildcards
  remove_old_image: false # if true, removes the replaced image once its successor has run for the cooldown, unless still in use
  max_concurrent_updates: 3 # updates run in parallel up to this many, others wait for a free slot
  cooldown: 3d # how long a release must be known before it's offered or installed automatically, 0 for no wait, or set U2M_COOLDOWN, see Supply Chain Protection
  hold_passive: true # if false, updates to Passive containers are offered during their cooldown, with a warning, or set U2M_HOLD_PASSIVE
  check_signatures: false # if true, reports who signed each image, and warns if that changes, or set U2M_CHECK_SIGNATURES, see Supply Chain Protection
  pinned_releases: "off" # newer releases to show for containers pinned to a version, off, patch, minor or major, with quotes around off needed in v1.23.1 and before
  compose_version: v2 # Controls whether to use `docker-compose` (v1) or `docker compose` (v2) command
  default_entity_picture_url: https://www.docker.com/wp-content/uploads/2022/03/Moby-logo.png # Picture for update dialog
  device_icon: mdi:docker # Material Design Icon to use when browsing entities in Home Assistant
  default_api_backoff: 600 # Default time to back off container registry APIs
  # device_icon: mdi:train-car-container # Alternative icon if you don't like Docker branding
  discover_metadata:
    linuxserver.io:
      enabled: true
      cache_ttl: 604800 # cache metadata for 1 week
    hotio.dev:
      enabled: true
      cache_ttl: 604800
  image_ref_select: # limit the containers which will be published to Home Assistant
    # once include is set, only images matching it are published, so this publishes only *special-dev images
    include:
    - .*special-dev
    exclude:
    - .*dev
    - .*nightly
  container_select: # ignore containers completely by name, regular expressions, no patterns by default
    exclude:
    - ^lab_
    - ^beta_
  version_select:  # limit the versions which will be published to Home Assistant
     # as for image_ref_select, once include is set, only matching versions are published
     exclude:
     -  .*-beta.*
     include: 
     - 1\..*
scan_interval: 10800 # sleep interval between scan runs, in seconds
log:
  level: INFO
  json: false # true for a JSON object per line, for a log server
```


