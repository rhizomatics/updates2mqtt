---
title: HomeAssistant Integration
description: Integration with Home Assistant using automated MQTT Discovery and MQTT Update entities
tags:
- homeassistant
- mqtt
- hass
---
# HomeAssistant Integration

 `updates2mqtt` represents each component being managed as a [MQTT Update](https://www.home-assistant.io/integrations/update.mqtt/) entity, and uses [MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery) so that HomeAssistant automatically picks up components discovered by Updates2MQTT with zero configuration on HomeAssistant itself. 

## Configuration

If Home Assistant is already running with MQTT, and the defaults haven't been changed, then
`updates2mqtt` will likely work as is, so long as its publishing to the same broker.

From Home Assistant 2027.1, the broker must support MQTT 5, as Home Assistant no longer connects with MQTT 3.1 or 3.1.1.
Up to date versions of Mosquitto and EMQX do. Updates2MQTT has a connection of its own, so its
`protocol` can stay at the default of `3.11`, as long as the broker accepts both.

Any updates that have support for automated install will automatically show in the
Home Assistant settings page if the [MQTT Integration](https://www.home-assistant.io/integrations/mqtt/) is installed and automatic discovery is not disabled.

![Home Assistant MQTT Integration configuration](assets/screenshots/ha_mqtt_discovery.png "Home Assistant MQTT Discovery")

The `homeassistant` default topic prefix matches the default Updates2MQTT config, if its changed in HomeAssistant, then the Updates2MQTT config must be changed to match.

![Home Assistant updates in Settings](assets/screenshots/ha_update_page.png "Home Assistant Updates")

## Device Creation

A Home Assistant device will be created for each Updates2MQTT agent on each server, and Home Assistant will then group all the relevant entities together on this device page. Use `device_creation: false` in the 
`homeassistant` config block if you want to switch off this behaviour, and `area` if you want to provide a `suggested_area` for the device.

![Device Info Page](assets/screenshots/ha_device_info.png){width=700}

## MQTT Topics

There are 5 separate types of MQTT topic used for HomeAssisstant integration:

- **Config** to support auto discovery. 
    - A topic is created per component, with a name like `homeassistant/update/dockernuc_docker_jellyfin/update/config`. 
    - This can be disabled in the config file, and the `homeassistant` topic prefix can also be configured.
    - All the configs for a given server will share the same *Device*, which can also be given a suggested *Area*
- **State** to report the current version and the latest version available
    - One topic per component, like `updates2mqtt/dockernuc/docker/jellyfin/state`
    - This has a very limited schema
- **Command** to support triggering an update. 
    - These will be created on the fly by HomeAssistant when an update is requested
    - Updates2MQTT subscribes to pick up the changes, so you won't typically see these if browsing MQTT topics. 
    - Only one is needed per Updates2MQTT agent, with a name like `updates2mqtt/dockernuc/docker`
- **JSON Attributes** sources extra attributes from the main `updates2mqtt` discovery topic
    - Switch this behaviour off using `extra_attributes: false` flag in Updates2MQTT HomeAssistant config
- **Availability** to show whether Updates2MQTT itself is running
    - One topic per Updates2MQTT agent, like `updates2mqtt/dockernuc/availability`, holding `online` or `offline`
    - See [Availability](#availability) below

If the package supports automated update, then *Skip* and *Install* buttons will appear on the Home Assistant interface, and the package can be remotely fetched and the component restarted.

If it doesn't support automated update, the `command_topic` won't be published with the configuration
message, unless `force_command_topic` is set to `true` in the `homeassistant` configuration section,
this will force the Home Assistant app to show the update, but with a do-nothing Update button.

!!! warning "Installing updates needs an admin user"

    Since Home Assistant 2026.9, installing an update requires a Home Assistant user with
    administrator rights. If a non-admin user presses *Install* or *Update*, for example from a
    dashboard button, Home Assistant rejects it with an *Unauthorized* error and nothing is sent to
    Updates2MQTT. Install updates from an account with administrator rights.

## Availability

Each Updates2MQTT agent publishes whether it is running to a retained availability topic,
`<topic_root>/<node>/availability`, for example `updates2mqtt/dockernuc/availability`, and every
update entity's discovery config points to it as its `availability_topic`.

- `online` is published whenever Updates2MQTT connects or reconnects to the broker
- `offline` is published when it shuts down cleanly
- `offline` is also registered with the broker as the MQTT *last will*, so the broker publishes it
  if Updates2MQTT crashes, is killed or loses its connection

While Updates2MQTT is down, its update entities show as *unavailable* in Home Assistant, rather than
showing the last known versions as if they were current. This includes the short gap while
Updates2MQTT updates its own container: the old container goes offline as it is stopped, and the new
one marks the entities available again once it connects.

!!! note

    Before 1.15.0, entities kept their last state while Updates2MQTT was down. Automations or
    dashboards that treat `unavailable` as an error may now see it during restarts and upgrades.

## Verifying it Works

Rather than wait for a container to need an update, you can check right away that
Home Assistant has recognized the containers as MQTT Update targets.

From the [Entities View](https://www.home-assistant.io/docs/configuration/entities_domains/), or the
[Developer Tools](https://www.home-assistant.io/docs/tools/dev-tools/), filter
the entities by `update.` If there are lots of other updates (HassOS apps, Zigbee
device firmware etc), then pick one of the container names you know.

![Home Assistant Entities](assets/screenshots/ha_entities.png){width=640}

### Testing an Update

To see the whole thing work end to end, including the *Install* button, make a container look out of date by
running it from an older image under the tag the compose file uses. For example, with a compose service `mosquitto` using
`eclipse-mosquitto:latest`:

```bash
docker pull eclipse-mosquitto:2.0.15
docker tag eclipse-mosquitto:2.0.15 eclipse-mosquitto:latest
docker compose up -d mosquitto
docker restart updates2mqtt
```

The restart triggers a fresh scan, and after that the update should show in Home Assistant, ready to install, which will pull
the real `latest` again and recreate the container. Pick a container that's harmless to restart, and if you use your MQTT broker,
expect Updates2MQTT to briefly lose its connection while the broker is recreated.

## Custom config

None of this is necessary, all optional for tuning how it works with Home Assistant.

```yaml title="updates2mqtt config snippet"
homeassistant:
  discovery:
    prefix: homeassistant
    enabled: true # if false then only plain MQTT publication made
  state_topic_suffix: state
  area: Server Room # suggested area for dynamically created device
  device_creation: true # create a device per server and associate all the `update` entities with that device
  force_command_topic: false # Publish a command topic even if the component can't be updated (can help with Home Assistant presentation)
  extra_attributes: true # switch off all the extra attributes beyond the strict state schema
```

## More Home Assistant information

- [MQTT Integration](https://www.home-assistant.io/integrations/mqtt/)
    - Includes setting up a MQTT broker, MQTT Discovery, and trouble-shooting
- [MQTT Update](https://www.home-assistant.io/integrations/update.mqtt/)
- [Update Integration](https://www.home-assistant.io/integrations/update/)