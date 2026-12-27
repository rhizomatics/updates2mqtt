---
description: Running Updates2MQTT on rootful Podman hosts, in beta, through Podman's Docker compatible API. Rootless Podman isn't supported yet.
icon: material/cube-outline
---
# Podman

Updates2MQTT works with rootful [Podman](https://podman.io), where Podman runs as root, through
Podman's Docker compatible API, using the same Docker integration as on a Docker host. **Rootless
Podman isn't supported yet.** Updates are found, pulled and applied with compose the
same way, and show up in Home Assistant as Docker images.

!!! warning "Beta from v1.20.0, rootful Podman only"
    Only rootful Podman is supported so far. Rootless Podman, a common reason to choose Podman over
    Docker, isn't supported yet. Support is in beta, tested only on Debian 13, and only containers
    managed by compose are updated, see [What's Tested](#whats-tested) and [Limitations](#limitations).
    Feedback is welcome on issue [#17](https://github.com/rhizomatics/updates2mqtt/issues/17), where
    rootless Podman, and support of Podman's own, are planned.

## Enable Podman's API Socket

Podman only serves its API when its socket is enabled. For rootful Podman:

```bash
sudo systemctl enable --now podman.socket
```

The socket is then at `/run/podman/podman.sock`.

## Running as a Container

Run Updates2MQTT as in the example [docker-compose.yaml](examples/docker_compose.md), but mount
Podman's socket where Updates2MQTT expects Docker's:

```yaml title="compose snippet"
volumes:
  - ./conf:/app/conf
  # Podman's API socket, in place of Docker's
  - /run/podman/podman.sock:/var/run/docker.sock
  # As for Docker, the directories of compose files, at the same path inside and outside
  - /my/container/home:/my/container/home
```

Start it with `podman compose up -d`. If you use the `restarter` service from the example, change
its socket mount the same way.

The Updates2MQTT image has its own `docker` CLI and compose, so an update runs `docker compose`
inside the container, and that talks to Podman through the mounted socket. Nothing needs to be set in
the config file for Podman.

## Running on the Host

When Updates2MQTT is [installed without a container](../installation.md#without-docker), it uses the
host's compose to recreate containers. Install a compose provider; on Debian and Ubuntu, that's the
`docker-compose` package. `podman compose` uses it too.

Then do one of these:

- **Install `podman-docker`** (Debian and Ubuntu package name). It links `/var/run/docker.sock` to
  Podman's socket and adds a `docker` command that runs Podman, so `docker compose` works and
  Updates2MQTT needs no further settings.
- **Without `podman-docker`**, point Updates2MQTT at Podman's socket, and have it run the
  `docker-compose` command, as there's no `docker` command:

    ```bash
    export DOCKER_HOST=unix:///run/podman/podman.sock
    ```

    ```yaml title="config.yaml"
    docker:
      compose_version: v1 # runs `docker-compose` rather than `docker compose`
    ```

Use v1.20.0 or later with the compose packaged in older distributions, such as 2.26 in Debian 13.
Earlier versions pass compose the `--yes` option, which older compose doesn't have, so the image is
pulled but the container isn't recreated. The Updates2MQTT image isn't affected, as it has its own
compose.

## What's Tested

Tested on Debian 13 with its own packages: Podman 5.4.2 rootful, and `docker-compose` 2.26 as the
compose provider. For containers managed by compose, Updates2MQTT found the containers, detected an
outdated image, pulled the new one by digest, recreated the container with compose, and updated the
state in MQTT. This worked both as a container, with an update started over MQTT, and installed on the
host.

Not tested yet, so may need more work:

- **`podman-compose`** as the compose provider, rather than `docker-compose`
- **SELinux hosts**, such as Fedora and RHEL, where mounting the socket into a container may need
  extra options
- **Updates2MQTT updating its own container**, which starts a helper container, see
  [Updating Updates2MQTT Itself](../installation.md#updating-updates2mqtt-itself)

## Limitations

- **Rootless Podman isn't supported yet.** Rootless Podman serves its API from
  `/run/user/<uid>/podman/podman.sock`, enabled with `systemctl --user enable --now podman.socket`.
  Pointing Updates2MQTT at it hasn't been tested, and isn't expected to work fully, so if Updates2MQTT
  finds a rootless socket, it says rootless isn't supported yet rather than how to use it. Follow
  [#17](https://github.com/rhizomatics/updates2mqtt/issues/17) for progress
- Updates are only applied to containers managed by compose. Containers started with `podman run`, or
  by Quadlet and systemd units, are listed and checked for updates, but can't be recreated, so show
  `can_restart` as `false`. Podman's own `podman auto-update` covers Quadlet containers
- If Updates2MQTT can't reach Docker but finds rootful Podman's socket, Podman is there, but
  Updates2MQTT isn't set up to use it. It logs where the socket is, with the `DOCKER_HOST` setting that
  would use it, and a link to this page, and adds the same to the `providers` section of the
  [heartbeat](../developer/interface_reference.md#heartbeat-topic), for example:

    ```text
    Podman 5.4.2 API found at /run/podman/podman.sock. To use it through the Docker integration, in beta, set DOCKER_HOST=unix:///run/podman/podman.sock, see https://updates2mqtt.rhizomatics.org.uk/configuration/podman/
    ```

    The `podman` block in the config file only controls that check, see the
    [Configuration Reference](../developer/configuration_reference/index.md#incus-and-podman)
