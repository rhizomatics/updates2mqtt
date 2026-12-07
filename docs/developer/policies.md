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

- [Branding][1]: The org's brand and HQ's kept apart, logo names and sizes from Home Assistant's, and what every website
  must have.
- [Build][2]: GitHub Actions for build and release: ci and ci-ok gates, pinned actions, release workflows, image
  scanning.
- [Dependabot merges][3]: Which Dependabot PRs an agent merges or closes without review, and which wait for the
  maintainer.
- [Design][4]: RFCs and design principles under each product repo's `docs/developer/`, and its roadmap at
  `docs/help/roadmap.md`.
- [Documentation][5]: Documentation standards and conventions
- [Documentation Toolchain][6]: properdocs with the `materialx` theme for Python projects; Astro Starlight for the rest.
- [Products][7]: What every product gets: a products.toml entry, GitHub features enabled, `Apache-2.0` licence, the HQ
  badge.
- [Project Standards][8]: The baseline every repo should meet: tooling, cooldowns, shared admin workflows, Dependabot
  shape.
- [Release][9]: Immutable, semantically versioned releases with notes in a standard format.
- [Release workflows][10]: Workflow patterns shared by every immutable release: tag-driven, hash-pinned, least
  privilege, scanned-clean.
- [Secrets][11]: No plaintext secrets; agents reach production only through a short lease a human opens.
- [Security escalation][12]: Which security alerts reach the maintainer, and which are the platform's to fix.

## Python

- [Python Stack][13]: Preferred Python packages for new projects, with an exemplar repo and accepted alternatives.
- [Python Versions][14]: Which Python versions to support, for PyPI libraries, Docker images and Home Assistant
  components.

## How it is delivered

- [GHCR][15]: Container images on GHCR: tag-driven, multi-arch, signed and attested; a version tag is pushed once,
  rebuilds are revisions.
- [PyPI][16]: Python packages on PyPI by trusted publishing; pre-releases go to TestPyPI.
- [Website][17]: Websites and product docs on GitHub Pages, with build and deploy permissions split.

[policies]: https://hq.rhizomatics.org.uk/policies/
[1]: https://hq.rhizomatics.org.uk/policies/branding/
[2]: https://hq.rhizomatics.org.uk/policies/build/
[3]: https://hq.rhizomatics.org.uk/policies/dependabot_merges/
[4]: https://hq.rhizomatics.org.uk/policies/design/
[5]: https://hq.rhizomatics.org.uk/policies/docs/
[6]: https://hq.rhizomatics.org.uk/policies/docs_toolchain/
[7]: https://hq.rhizomatics.org.uk/policies/products/
[8]: https://hq.rhizomatics.org.uk/policies/project_standards/
[9]: https://hq.rhizomatics.org.uk/policies/release/
[10]: https://hq.rhizomatics.org.uk/policies/release_workflows/
[11]: https://hq.rhizomatics.org.uk/policies/secrets/
[12]: https://hq.rhizomatics.org.uk/policies/security_escalation/
[13]: https://hq.rhizomatics.org.uk/policies/python_stack/
[14]: https://hq.rhizomatics.org.uk/policies/python_versions/
[15]: https://hq.rhizomatics.org.uk/policies/distributions/ghcr/
[16]: https://hq.rhizomatics.org.uk/policies/distributions/pypi/
[17]: https://hq.rhizomatics.org.uk/policies/distributions/website/
