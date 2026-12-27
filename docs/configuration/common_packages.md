---
icon: material/package-variant-closed
description: Logos, release notes and source links built in for common self-hosted packages, or looked up from linuxserver.io and hotio
---

# Common Packages

Common self-hosted packages can have enriched information including logos, release notes and source code.

There are 3 built-in sources:

- `common_packages.yaml` - built into the package, with over 100 popular packages
- `linuxserver.io` - Metadata automatically retrieved from the API
- `hotio` - Metadata retrieved from the website configuration

```yaml title='common_packages.yaml'
--8<-- "common_packages.yaml"
```