# Local Builds

## Custom docker builds

If the image is locally built from a checked out git repo, package update can be driven by the availability of git repo changes to pull rather than a new image on a Docker registry. This will both show where a change is available in Home Assistant ( or other MQTT client ), and allow an update to be triggered remotely.

(People sometimes do this as a quick way of forking and changing a repo that doesn’t quite work for them, or if the app is a development work in progress).

Example docker-compose.yaml snippet

```yaml
services:
  mymailserver:
    build: ./build/mymailserver
    environment:
      - UPD2MQTT_GIT_REPO_PATH=build/mymailserver
    volumes:
      - /home/containers/mymailserver/build:/home/containers/mymailserver/build
```

Declare the git path using the env var in `UPD2MQTT_GIT_REPO_PATH` in the docker container ( directly or via an `.env` file), or an equivalent label (see [Docker Labels](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#docker-labels)). The git repo at this path will be used as the source of timestamps, and an update command will carry out a `git pull` and `docker-compose build` rather than pulling an image.

Note that the Updates2MQTT docker container needs access to this path declared in its volumes, and that has to be read/write if automated install required.

From v1.19.0, the path has to be set on the container itself, as above. A path that comes from the image’s own labels or environment is ignored, see [Where Settings Have to be Set](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#where-settings-have-to-be-set).

### Logos and release notes

Compose names a locally built image after the project and service, for example `mymailserver-mymailserver`, so it won’t match the image name of a package in [Common Packages](https://updates2mqtt.rhizomatics.org.uk/configuration/common_packages/index.md). Instead, Updates2MQTT reads the URL of the git repo’s remote, without contacting it, and uses the package whose `source_repo_url` is that repo, so a local build of a common package gets the same logo and release notes as the published image. HTTPS, SSH and `git@host:owner/repo.git` remotes all match.

For a fork, or anything else not listed, set the picture and release notes on the container, see [Customizing Containers](https://updates2mqtt.rhizomatics.org.uk/configuration/customizing_containers/#logos-and-release-notes).

The `org.opencontainers.image.*` labels of a locally built image are ignored. `docker compose build` doesn’t set them, so they are usually its base image’s, and an app built on the `uv` image, for example, would otherwise show uv’s version, revision and source repo as its own. The git repo is used for these instead.

### Git errors in the log

From v1.22.0, a warning starting with `GIT` is logged once for each repo that git can’t read, with the reason. Updates can’t be found for that container until it’s fixed.

- **The repo belongs to another user**: the path is a folder inside a larger repo, such as `/containers/myapp` in a repo at `/containers`. Git’s own message is `detected dubious ownership`. See [below](#a-folder-inside-a-larger-repo)
- `not a git repository`: the path isn’t a git checkout, as seen from inside the Updates2MQTT container. Check `git_repo_path`, which is relative to the compose directory, or remove it if the container isn’t built from a git repo. For a submodule or worktree, the main repo has to be mounted too
- `does not have any commits yet`, or `ambiguous argument 'HEAD'`: the repo has no commits yet

### A folder inside a larger repo

Updates2MQTT marks the path it’s given as safe for git, but git checks the top directory of the repo. If that belongs to a different user from the one Updates2MQTT runs as, mark it as safe too, in the environment of the Updates2MQTT container:

docker compose snippet

```yaml
    environment:
      GIT_CONFIG_COUNT: "1"
      GIT_CONFIG_KEY_0: safe.directory
      GIT_CONFIG_VALUE_0: /containers
```

Git then works on the whole repo, so a new commit anywhere in it shows as an update for this container, and installing the update pulls the whole repo before building this container.

### Limiting where git is run

Git reads the configuration of whichever repo it’s run in, and that configuration can make git run other programs. To restrict local builds to directories you trust, list them as `git_repo_roots` in the `docker` section of the config. A repo outside all of them is ignored, with a warning in the log:

config.yaml snippet

```yaml
docker:
  git_repo_roots:
    - /home/containers
```

With no `git_repo_roots`, any path set on a container is accepted. Setting `allow_build` to `false` stops Updates2MQTT running git at all.

Updates2MQTT no longer adds repos to the global git `safe.directory` list. Each git command marks its own repo as safe for that command only, so there’s nothing to set up, even where the repo belongs to a different user.

Since there’s no image digest, the current git revision will be used as the version, like `git:c2b12584a27f`, and when there are remote repo commits to pull, the new version will show how many commits ahead it is, for example `git:c2b12584a27f+5`
