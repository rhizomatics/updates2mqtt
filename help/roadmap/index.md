# Roadmap

## Major Features

- Podman rootless and Incus support ([#17](https://github.com/rhizomatics/updates2mqtt/issues/17), [#230](https://github.com/rhizomatics/updates2mqtt/issues/230))
- Rootful Podman is in beta since 1.20.0, through its Docker compatible API
- Holding updates when an image’s signer changes, which is only reported so far, and image scanning, for cyber hardening, see [RFC 0002](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0002-cyber_security/index.md)
- ~~Cooldown~~ calculated and reported since 1.18.0, enforced from 1.22.0, with rollback
- Stay a set time behind a tag that changes often, such as installing the `nightly` build from 3 days ago each day
- An option for each container, separate from the cooldown, which never installs an image the tag has moved on from
- Can build on what’s there for cooldown and rollback: the release history has when each digest was first seen, and an older image can already be restored by digest
- The release history would also need to record which digests a moving tag has had, and images may need to be pulled when first seen, as some registries remove old nightly builds
- Needs a way to skip a build known to be bad
- Until then, see the [FAQ](https://updates2mqtt.rhizomatics.org.uk/help/faqs/#containers) for doing it with a script
- Some form of `apt` support, at least publishing security updates required ([#19](https://github.com/rhizomatics/updates2mqtt/issues/19), [#243](https://github.com/rhizomatics/updates2mqtt/issues/243))
- Remote config changes
- Package up better for running as a `systemd` or `init.d` service
- Possibly as a `.deb` or `.rpm`
- Update notification and possibly application for OpenWRT and similar ( Teltonika ) routers
- Other update sources, potentially notification only
- `mise`
- `uv`
- `npm`

## OCI Client

- ~~Upgrade OCI handling~~ done in 1.17.0, as the self-contained `updates2mqtt.oci` package, see [RFC 0001 OCI Client](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0001-oci_client/index.md)
- Publish separately to PyPI once the API has settled

## Minor

- Improve presentation within HA
- ~~XXXX Docker Image not Docker Image for XXXX~~ done in 1.17.0

## Other Consumers

- Possibly a `homarr`,`homepage` etc widget
- Home Assistant update `install_phase` ([architecture #1526](https://github.com/home-assistant/architecture/discussions/1526)), when the MQTT update entity exposes it
- Keep look out for other possible consumers, either update specific, or MQTT interpreters
- Investigate appropriate OTel metrics or similar for aggregating package install and update availability

## Migrate off httpx

- Consider niquests or httpx2
- Hishel compatibility may be main issue, if so consider other caching
- The OCI client already runs over niquests, so only its transport and caching hook need to change

## Migrate off Omegaconf

- Goals
- Use a live, popular, config component with timely security updates and good help documentation
- Offer consistent setup across environment variables and files
  - Everything can be done by env var, automatically
- Easy debuggability and feedback on config issues
- Possible value adds
- Supporting CLIs with args/kwargs consistent with env vars and config files
- Vault integration or similar for secure secret storage
- Full backward compatibility with users existing env vars and config files
  - Possible option to auto-migrate config, though don’t assume r/w access
- Works well under Docker/Podman container as well as in PyPi library usage or systemd/init.d daemon
- ~~First review the new OmegaConf and the wider Hydra framework its part of~~ done, see [RFC 0003](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0003-configuration/index.md)
- Pydantic used for `anpr2mqtt` already
- Fully expose config as env vars
  - env vars will change to a SECTION\_\_VAR form
  - require a backward compatible form
- Good CLI support
  - Though other projects use `click`
- ~~Hold off on recent breaking OmegaConf release (q4/26)~~ OmegaConf 2.4 from 1.22.0
