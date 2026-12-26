---
title: Policies and Standards
icon: material/scale-balance
description: >-
  The policies and standards this product is built to, consistent with the product line and
  Rhizomatics, administered by HQ.
---

<!-- Generated in rhizomatics/hq from its policies (lines/mqtt/policies.md)
     and copied in by sync-admin: change the policies there, never this page. -->

# Policies and Standards

Every Rhizomatics product is built to the policies kept at [Rhizomatics HQ][policies], where each is explained in full.
These are the ones that apply to MQTT products.

## Every product

- [Agent instructions][1]: One AGENTS.md at each repo's root: HQ's block, then only what is particular to the repo. No
  CLAUDE.md, symlinks or copied agents.
- [Branding][2]: The org's brand and HQ's kept apart, logo names and sizes from Home Assistant's, and what every website
  must have.
- [Build][3]: GitHub Actions for build and release: ci and ci-ok gates, pinned actions, release workflows, image
  scanning.
- [Dependabot merges][4]: Which Dependabot PRs an agent merges or closes without review, and which wait for the
  maintainer.
- [Design][5]: RFCs, design principles and roadmaps in each product repo's `docs/`, where decisions are written down,
  and pull requests checked against them.
- [Development][6]: How a change to a product is made and checked: recorded decisions first, tests, a running instance,
  the standard commands.
- [Documentation][7]: Documentation standards and conventions
- [Documentation Toolchain][8]: properdocs with the `materialx` theme for Python projects; Astro Starlight for the rest.
- [Products][9]: What every product gets: a products.toml entry, GitHub features enabled, `Apache-2.0` licence, the HQ
  badge.
- [Project Standards][10]: The baseline every repo should meet: tooling, cooldowns, shared admin workflows, Dependabot
  shape.
- [Release][11]: Immutable, semantically versioned releases with notes in a standard format.
- [Release workflows][12]: Workflow patterns shared by every immutable release: tag-driven, hash-pinned, least
  privilege, scanned-clean.
- [Secrets][13]: No plaintext secrets; agents reach production only through a short lease a human opens.
- [Security escalation][14]: Which security alerts reach the maintainer, and which are the platform's to fix.
- [Translations][15]: Where an app's translations live, keeping languages in step, and spell checking without flagging
  other languages.

## Python

- [Python Stack][16]: Preferred Python packages for new projects, with an exemplar repo and accepted alternatives.
- [Python Versions][17]: Which Python versions to support, for PyPI libraries, Docker images and Home Assistant
  components.

## How it is delivered

- [GHCR][18]: Container images on GHCR: tag-driven, multi-arch, signed and attested; a version tag is pushed once,
  rebuilds are revisions.
- [PyPI][19]: Python packages on PyPI by trusted publishing; pre-releases go to TestPyPI.
- [Website][20]: Websites and product docs on GitHub Pages, with build and deploy permissions split.

[policies]: https://hq.rhizomatics.org.uk/policies/
[1]: https://hq.rhizomatics.org.uk/policies/agent_instructions/
[2]: https://hq.rhizomatics.org.uk/policies/branding/
[3]: https://hq.rhizomatics.org.uk/policies/build/
[4]: https://hq.rhizomatics.org.uk/policies/dependabot_merges/
[5]: https://hq.rhizomatics.org.uk/policies/design/
[6]: https://hq.rhizomatics.org.uk/policies/development/
[7]: https://hq.rhizomatics.org.uk/policies/docs/
[8]: https://hq.rhizomatics.org.uk/policies/docs_toolchain/
[9]: https://hq.rhizomatics.org.uk/policies/products/
[10]: https://hq.rhizomatics.org.uk/policies/project_standards/
[11]: https://hq.rhizomatics.org.uk/policies/release/
[12]: https://hq.rhizomatics.org.uk/policies/release_workflows/
[13]: https://hq.rhizomatics.org.uk/policies/secrets/
[14]: https://hq.rhizomatics.org.uk/policies/security_escalation/
[15]: https://hq.rhizomatics.org.uk/policies/translations/
[16]: https://hq.rhizomatics.org.uk/policies/python_stack/
[17]: https://hq.rhizomatics.org.uk/policies/python_versions/
[18]: https://hq.rhizomatics.org.uk/policies/distributions/ghcr/
[19]: https://hq.rhizomatics.org.uk/policies/distributions/pypi/
[20]: https://hq.rhizomatics.org.uk/policies/distributions/website/
