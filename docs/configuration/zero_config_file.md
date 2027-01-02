---
icon: material/file-hidden
description: Running with only environment variables and container labels
---

# Without a Configuration File

The core configuration can be supplied by environment variables and container labels, everything else will default, either to fixed values built into Updates2MQTT, or in the case of the node name, taken from the operating system.

| Env Var              | Default      |
|----------------------|--------------|
| MQTT_HOST            | localhost    |
| MQTT_PORT            | 1883         |
| MQTT_USER            | *NO DEFAULT* |
| MQTT_PASS            | *NO DEFAULT* |
| MQTT_VERSION         | 3.11         |
| MQTT_TRANSPORT       | tcp, or `websockets` or `unix` |
| MQTT_TLS_MODE        | off, or `on`, or `insecure` to skip checking the broker's certificate, see [MQTT TLS](security.md#mqtt-tls) |
| MQTT_CA_CERTS        | *NONE*, CA certificate bundle file to verify the broker |
| MQTT_CLIENT_CERT     | *NONE*, client certificate file for mutual TLS |
| MQTT_CLIENT_KEY      | *NONE*, client private key file for mutual TLS |
| MQTT_CLIENT_KEY_PASS | *NONE*, password for the client private key |
| MQTT_CERT_REQUIRED   | CERT_REQUIRED, or `CERT_OPTIONAL` or `CERT_NONE` |
| NODE_NAME            | the host name, used in topics and entity ids |
| U2M_LOG_LEVEL        | INFO         |
| U2M_LOG_JSON         | false, or true to log [a JSON object per line](../help/troubleshooting.md#json-logs) |
| U2M_REMOVE_OLD_IMAGE | false        |
| U2M_MAX_CONCURRENT_UPDATES | 3, see [Parallel Updates](../installation.md#parallel-updates) |
| U2M_AUTOGEN_CONFIG   | generate `config.yaml` unless `MQTT_USER` and `MQTT_PASS` are set; `1` always, `0` never |
| U2M_COOLDOWN         | 3d, how long updates wait, or 0 for no wait, from v1.23.1. See [Update cooldown](supply_chain.md#update-cooldown) |
| U2M_HOLD_PASSIVE     | true, or false to [offer updates during their cooldown](supply_chain.md#offering-updates-during-a-cooldown), from v1.23.1 |
| U2M_CHECK_SIGNATURES | false, or true to report [who signed each image](supply_chain.md#image-signatures), from v1.23.1 |
| U2M_HEARTBEAT_FILE   | `updates2mqtt.heartbeat` in the temp dir, see [Health Check](../installation.md#health-check) |
| PORTAINER_URL        | *NONE*       |
| PORTAINER_API_KEY    | *NONE*       |
| PORTAINER_CA_CERTS   | *NONE*       |
| PORTAINER_VERIFY_SSL | true         |

Startup will fail if `MQTT_USER` and `MQTT_PASS` are not defined some how. Run `u2m-cli mqtt=check` inside the container to see which settings are picked up from the environment, see [Troubleshooting](../help/troubleshooting.md#checking-mqtt-and-update-settings).

The `PORTAINER_` env vars are only needed to update containers in Portainer stacks, see [Portainer](../installation.md#portainer).

The example [docker-compose.yaml](examples/docker_compose.md) and [.env](examples/env.md) demonstrate one way of doing this, or skip the `.env` file and use an `environment` section in the Compose file.

If `MQTT_USER` and `MQTT_PASS` are both set in the environment, no default config file is created in the local compose directory (from v1.14.2). Set `U2M_AUTOGEN_CONFIG=1` to have one created anyway, as a starting point for customization.
