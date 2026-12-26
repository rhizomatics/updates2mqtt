<!-- hq:begin -->
<!-- Generated in rhizomatics/hq (lines/mqtt/agents.md) and copied in by sync-admin: change it there, never here. -->

This repo is a Rhizomatics product on the [MQTT line](https://hq.rhizomatics.org.uk/lines/mqtt/), run from [Rhizomatics
HQ](https://hq.rhizomatics.org.uk/). HQ's policies are the rules here, and this file adds only what is particular to the
repo. Read the policies a task touches before starting it:

- [Development](https://hq.rhizomatics.org.uk/policies/development/): How a change to a product is made and checked:
  recorded decisions first, tests, a running instance, the standard commands.
- [Design](https://hq.rhizomatics.org.uk/policies/design/): RFCs, design principles and roadmaps in each product repo's
  `docs/`, where decisions are written down, and pull requests checked against them.
- [Agent instructions](https://hq.rhizomatics.org.uk/policies/agent_instructions/): One AGENTS.md at each repo's root:
  HQ's block, then only what is particular to the repo. No CLAUDE.md, symlinks or copied agents.
- See also [every policy](https://hq.rhizomatics.org.uk/policies/).

Standard commands ([Development](https://hq.rhizomatics.org.uk/policies/development/#standard-commands)); below, this
file lists any that differ:

- Install, as CI does: `uv sync --all-extras --dev`
- Run the tests: `uv run pytest`
- Lint and fix: `uv run ruff check --fix`
- Format: `uv run ruff format`
- Type check: `uv run mypy <package>`, `uv run ty check`
- Spell check: `uv run codespell`
- Every pre-commit hook on staged files: `prek run`
- Build the docs without a server: `uv run --group docs properdocs build`
- Check each integration module's coverage, after the tests (Home Assistant components): `mise run coverage-modules`
- Refresh dependencies and tools: `mise run refresh`

<!-- hq:end -->

## Updates2MQTT

A Python service, on PyPI and as a Docker image on GHCR, that checks Docker images, Portainer stacks and local
Git-based builds for updates, and publishes them over MQTT as Home Assistant MQTT Update entities, applying an update
when asked.

- `src/updates2mqtt/oci/` is a registry client kept separable, so it can be published on its own: it must not import
  from the rest of updates2mqtt, and HTTP libraries stay in `oci/transports/`. `tests/oci/test_boundary.py` enforces
  both.
- `integrations/incus.py` and `podman.py` are stubs on `local_api.py`: they only report that a local engine was
  found.
- `README.md` and `docs/` are the English sources; `README.<lang>.md` and `docs/<lang>/` are their translations.
- Unit tests mock the Docker client, MQTT, HTTP and subprocesses. `tests/integration/` runs against a disposable
  docker-in-docker engine, only with `--integration`.
- Install as CI does with `uv sync --locked --all-extras --dev`. `prek run` runs mypy and ty, but CI runs only
  `ty check`. `uv run deptry src` checks the declared dependencies; neither hooks nor CI run it.
