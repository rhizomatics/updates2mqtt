# RFC 0002 Cyber Security Improvements

| Raised     | Status                | Closed | Implementation                                                                                    |
| ---------- | --------------------- | ------ | ------------------------------------------------------------------------------------------------- |
| 2026-11-14 | Partially Implemented |        | Phases 0 and 1 in 1.18.0, phase 2 in 1.22.0, report-only signatures in 1.23.0; later phases draft |

|                |                          |
| -------------- | ------------------------ |
| **Supersedes** | the *Cooldown* RFC draft |

## Motivation

The pace of cyber attacks has increased hugely in 2026 with the help of AI agents, and supply chain attacks are more common and harder to deal with.

Package managers are adding cooldowns to shrink the window in which a supply chain attack can spread. Examples include Renovate’s `minimumReleaseAge`, Dependabot’s `cooldown`, uv’s `exclude-newer` (used by this project, set to 7 days) and pnpm’s `minimumReleaseAge`.

For an updater this is a double-edged sword:

- Reacting quickly to new software is itself an attack vector.
- But quickly applying a remediated release is the best defence once a vulnerability is known.

Updates2MQTT needs both: hold back new releases by default, and let a fix through when there’s evidence it is one.

Updates2MQTT is also a target in its own right. It holds the Docker socket, which is equivalent to root on the host, and accepts commands over MQTT. Hardening the updater matters as much as being careful about what it installs.

## Scope

- **In scope:** OCI images updated by pulling, both plain Compose projects and Portainer stacks, and the Updates2MQTT image itself.
- **Later:** other package types, primarily `.deb` packages, under the `apt` roadmap item. The same policy model should carry over.
- **Out of scope for now:** locally built images (`git pull` and rebuild). The build inputs are the user’s own repository, and that’s a different trust model. Revisit once the image work is done.

## Threat model

| Threat                                            | Example                                                                   | Main controls                                                                                 |
| ------------------------------------------------- | ------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| Compromised upstream release                      | A maintainer account or CI pipeline publishes a malicious version         | Cooldown, signature checks, scanning                                                          |
| Tag re-pointed to a new digest                    | A versioned tag such as `2.0.18` is re-pushed with different content      | Digest pinning, tag-mutation detection                                                        |
| Registry or CDN compromise                        | A different image is served for a tag                                     | Digest pinning, signature checks                                                              |
| Typosquatting                                     | A look-alike image name in a compose file                                 | Signature identity checks. Mostly outside Updates2MQTT’s control, so covered by documentation |
| Install of a different image than the one checked | The tag moves between the checks and the pull                             | Digest pinning                                                                                |
| Unauthorised update commands                      | Anyone with publish rights on the MQTT broker triggers pulls and restarts | Broker ACLs and TLS, documentation                                                            |
| Compromise of Updates2MQTT itself                 | A malicious dependency, GitHub Action or Updates2MQTT release             | Own supply chain hygiene, cooldown on self-update                                             |
| Bad update with no way back                       | A legitimate but broken or malicious release has been installed           | Rollback image, audit log                                                                     |

## Design

### Install exactly the image that was approved

This is the foundation that every other control relies on.

- **Today:** an update pulls the container’s image *tag* (`DockerProvider.fetch()`). The install command from Home Assistant is a fixed `docker|<name>|install` payload with no version or digest. If the tag moves between the checks and the install, the pull fetches whatever is newest, which is exactly what a cooldown or scan exists to prevent.
- **Change:** pull the approved digest (`repo@sha256:...`) with the container’s platform, then tag the image locally with the original tag, so `docker compose up` and Portainer redeploys keep working unchanged.
  - Portainer stacks already redeploy with `pullImage: False` after Updates2MQTT has pulled, so `fetch()` is the only place that changes.
  - Pull by the image index digest where there is one, so multi-platform images still pick the right platform.
- **Tag-mutation detection:**
  - Record which digest each *versioned* tag had when first seen.
  - If a versioned tag later points to a different digest, publish a `tag_moved` attribute and log it, and treat the new digest as brand new for cooldown purposes.
  - This is informational, not a block. Some publishers, including Docker Official Images, routinely rebuild version tags for base image fixes.
  - Floating tags such as `latest`, `stable` or `nightly` are expected to move and are not flagged.

### Release time

A cooldown is only as good as its clock.

- **The image’s own timestamp can’t be trusted.** The `org.opencontainers.image.created` label and the image config’s `created` time are set by whoever built the image. Reproducible builds often set them to 1970, which would pass any cooldown.
- **Sources, most trusted first:**
  1. **First seen:** when Updates2MQTT first saw the digest. This is the default basis for the cooldown.
  1. **Registry push time,** where the registry exposes one, such as Docker Hub’s `tag_last_pushed` or Quay’s `start_ts`.
     - It has to be when the *tag* was pushed with that digest, not when the image was first uploaded. Otherwise an image could be uploaded quietly, and left until its cooldown was over before `latest` was pointed at it.
     - **GHCR can’t be used,** even with a GitHub token. The packages API only gives `created_at` and `updated_at` for an image, not for its tags. In December 2026, `updated_at` was checked on nearly 10,000 image versions from 23 projects. It was never more than an hour after `created_at`, and the same in every case where the exact gap was measured, though many had lost tags such as `latest` since they were uploaded.
  1. **Release publication time** from the source repository, such as GitHub `published_at`, which `github_enrich` already fetches.
  1. **Image `created` time.** Used only for display.
- **Rule:** the registry’s push time is used in place of first seen, so can make a cooldown *shorter*. The registry sets it, not the publisher, and is already trusted for which digest a tag points to. An image is always pushed before it’s first seen, so it would have no effect if it could only make a cooldown longer.
- Sources set by the publisher may make a cooldown *longer*, never shorter.
  - For example, a digest first seen today, with a GitHub release from a month ago and no registry push time, still starts its cooldown today.
  - Exceptions, which are evidence-based (see below), are the only other way to shorten it.
- **Persistence.**
  - First-seen times must survive restarts and Updates2MQTT’s own updates.
  - Today nothing does: the HTTP cache lives inside the container unless a volume is mapped.
  - Store a small state file under `/app/conf`, which is always mounted, keyed by digest.
  - Don’t use retained MQTT messages for this: anyone who can publish to the broker could backdate them.
  - If the state file is lost, the effect is safe: every digest gets a fresh cooldown.

### Cooldown

- **Policy:** a duration in hours or days since release, measured from the release time above, before an update is offered as eligible.
- **Settings:**
  - a global default
  - per-container overrides with the `updates2mqtt.cooldown` label or `UPD2MQTT_COOLDOWN` env var
  - `0` turns it off for a container
- **Defaults:**
  - Enforce cooldown for containers on the `Auto` update policy, so updates are installed once it ends.
  - Hold updates for `Passive` containers too, as most updates are made by pressing *Install* in Home Assistant, and nothing there says how new a release is. With `hold_passive` off, the newest version is shown, with a warning at the top of the release notes, so a person can decide.
  - Proposed starting default: 3 days, to be checked against data from the observe-only phase.
- **Updates2MQTT’s own self-update** follows the same policy.
- **Superseded releases are never installed.** Only the digest a tag points to now can be installed, once it has been known for the cooldown.
  - If a tag moves on during a cooldown, the digest it left isn’t installed when its own cooldown ends. A release replaced that quickly may have been withdrawn because it was bad, and registries usually still serve it by digest.
  - The cost is that a tag which moves more often than its cooldown never becomes eligible. This is logged as a warning once updates have been held for three cooldowns, and `held.since` shows how long it’s been. The answer is a shorter cooldown for that container, or a slower moving tag.
- **Breaking change.** Document it clearly:
  - Auto-updated containers will no longer update as soon as a release appears, unless the defaults are overridden.
  - Users may want stricter settings than the defaults.
- **Exceptions** shorten or skip a cooldown when there is evidence a release is a fix:
  - It has fewer known CVEs than the installed image, and adds no new critical or high ones (see scanning).
  - Each exception is recorded in the entity attributes, so it’s visible why an update came early.
  - A valid signature isn’t one, though earlier drafts planned that. It shows where a release came from, not that it’s a fix, or safe, see [Signature and provenance verification](#signature-and-provenance-verification).
- **Forcing an update during cooldown** is at the user’s discretion, typically for a critical fix.
  - Any install command on the MQTT command topic does it, optionally naming the digest. Home Assistant greys out the *Install* button for a held update, so it has to be published as an MQTT message.
  - The audit log records that it was done during a cooldown.
  - A separate MQTT `button` entity, “Install now, ignoring cooldown”, was considered, and can be added if publishing a command proves too awkward.
  - Home Assistant’s own *Skip version* already covers the opposite case.
- **What Home Assistant shows:**
  - A held update isn’t offered: `latest_version` in the state topic is the installed version until the hold ends. The general topic, and so the entity’s attributes, still describe the newer release.
  - For `Passive` containers with `hold_passive` off, `latest_version` is the newest version, and `release_summary` starts with the cooldown warning.
  - The `cooldown` attribute has the policy, release time and its source, and when it ends. The `held` attribute has the reason, when holding started and when it ends.
  - Watch for Home Assistant changes that would support this better, or propose them.

### Trust levels

Instead of tuning a cooldown per container, each image gets a trust level, and the cooldown is set once per level.

- **Assigned from evidence:**
  - **High:** the image’s signature or provenance attestation verifies against the expected identity, such as a known GitHub repository and workflow, or a publisher such as Docker Official Images.
  - **Standard:** no signature, but a stable publisher and history.
  - **Low:** the signer changed or a signature disappeared, a versioned tag was re-pushed, or the image is new to this host.
- **Needs rethinking:** a *High* level was meant to have a shorter cooldown, but a signature shows origin, not safety, see below. *Low* is the useful one.
- **Overridable** per container with an `updates2mqtt.trust_level` label.
- **Where the evidence comes from:**
  - Look for packages that publish their own cooldowns or trusted quality metadata.
  - Use the base image’s information where the image itself has little, for example for signatures or SBOMs on the base layer.

### Signature and provenance verification

This is the strongest signal available of where an image came from, and it wasn’t in the first draft.

- Some images now carry cosign signatures, or GitHub or SLSA provenance attestations, as OCI artifacts. They can be found through the OCI referrers API. The [OCI client](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0001-oci_client/index.md) already has `list_referrers`.
- Verify the signature, and compare the signer identity with the identity recorded when the image was first installed. A changed or missing signer lowers trust.
- Results go into the entity attributes and feed the trust level.
- Verification needs Sigstore’s trust root and transparency log checks, which `sigstore-python` does, rather than custom cryptography.
  - It adds 18 packages, about 38 MB installed, so it’s an optional extra of the PyPI package. The Docker image includes it, and is 45 MB larger for it, 533 MB rather than 488 MB, as compiled bytecode is included.
- **Few images can be checked.** Of 24 popular images looked at in December 2026, five had signatures that can be found through referrers: Home Assistant on both Docker Hub and GHCR, Dex on GHCR, Vaultwarden, and Updates2MQTT. The same release may be signed in one registry only, as Dex’s Docker Hub image isn’t.
- **A signature shows origin, not safety.** In the attack a cooldown is there for, a compromised maintainer account or build pipeline, the malicious release is signed by the expected workflow. So a good signature shouldn’t shorten a cooldown. A changed or missing signer is the useful signal, as a reason to hold an update.
- **Delivered in steps:**
  1. Report only, in 1.23.0: `docker.check_signatures`, off by default, a `signature` attribute, and a warning in the log when the signer changes or the signature disappears.
  1. Hold updates when that happens, using the same `held` state as a cooldown, with its own reason, until there’s a newer release or it’s installed by command.
  1. Trust levels.
- **How the report-only step works:**
  - Every Sigstore bundle found through referrers is verified, up to 20, and has to be for the image’s own digest. Any signer is accepted, and shown.
  - The new image is compared with the installed one, so a change that’s been accepted by updating isn’t warned about again. All of the installed image’s signers are expected on the new one, as an attacker who can push could add their own signature to an old image first.
  - Results are kept by digest in the release history, so an installed image’s signer is still known if its signature is removed from the registry.
  - Images are often signed shortly after they’re pushed, so nothing is final until a digest has been known for an hour, plus the time registry responses are cached.
  - If a registry or Sigstore’s keys can’t be reached, the status is `unknown`, never `unsigned`.
- **Not covered:** cosign’s older `.sig` tags, signatures made with a key pair, attestations only in GitHub’s API, signatures only on platform images, and BuildKit’s provenance, which is unsigned.
- **Before holding updates,** decide whether the branch or tag a workflow ran for should count.
  - It’s ignored now, as it changes with every release, and some projects, including this one, sign from both a tag and `main`.
  - But anyone who can push a branch to a repository may be able to run a changed copy of its workflow, and sign with the same identity but for that branch.

### Image scanning

Two jobs: scan a new image before it’s installed, and scan installed images again when the vulnerability database changes, since most CVEs are found after an image is released.

- **Sources, in order of preference:**
  1. **Attestations attached to the image:** SBOMs and VEX documents published with it. These are free to read and tied to the digest.
  1. **Public scan results for the digest,** where available, such as Docker Scout for some images or Chainguard’s images. Few registries publish these, so this is a bonus, not something to rely on.
  1. **A scanner the user opts in to,** Trivy or Grype.
- **How the scanner runs:** in a short-lived container that Updates2MQTT starts for each scan, reading the image from the registry.
  - A Trivy server isn’t enough by itself. It holds the vulnerability database, but its documentation only covers the `trivy` command line calling it, not asking it over HTTP to scan an image. Grype has no server mode of its own that we’ve found.
  - So something has to run the scanner’s command line. Bundling it in the Updates2MQTT image would make the image larger, and add the scanner’s own CVEs to it.
  - A vulnerability database is a few hundred MB, so it’s kept outside the scan container: in a Trivy server the user runs, or a cache volume. Document a Compose example.
  - The self-update helper container is a precedent, but it shares Updates2MQTT’s mounts, including the Docker socket. A scan container must not.
  - It won’t work behind a Docker socket proxy that blocks creating containers. Report that rather than failing quietly.
- **The scanner is a supply chain risk too.** Malicious Trivy releases were published in March 2026: [v0.69.4](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23), then v0.69.5 and v0.69.6 on Docker Hub. So the scan container is:
  - off by default
  - pinned by digest, and subject to its own cooldown
  - given no Docker socket and no host mounts, other than a database cache
- **What’s scanned:** the approved registry digest, before it’s pulled. `pull_approved()` tags an image as soon as it’s pulled, so scanning after that would leave a rejected image under the live tag.
- **When it’s scanned:** in a background queue, not in `analyze()`, which handles one container at a time, so slow scans would delay every other container.
  - Results are kept by digest and database version, so containers sharing an image share a scan.
  - Installed images are scanned again when the database version changes. A Trivy server reports it at `/version`.
  - Keep each image’s SBOM where possible, so scanning again doesn’t download the image again.
- **Results go into the image attributes:**
  - counts by severity for the installed and new images
  - CVEs fixed and introduced by the update, which [security updates only mode](https://github.com/rhizomatics/updates2mqtt/issues/243) needs too
  - the scan source, database version and when it ran
- **Uses:**
  - **Holding:** an *Auto* update that adds critical or high CVEs the installed image doesn’t have is held, using the same `held` state as a cooldown, with its own reason. The comparison is with the installed image, as a fixed limit could block images that always have some.
  - **No result:** a failed or missing scan holds an *Auto* update and says why. An update asked for by command goes ahead, with a warning.
  - **Exception:** before cooldown ends, a new image with fewer CVEs than the installed one, and no new critical or high ones, can skip the rest of the cooldown.
- **Limits:** a scan finds known CVEs, not a freshly compromised release. That’s what the cooldown is for, so a clean scan alone never shortens one.
- **Delivered in steps:**
  1. Report only: scan installed and new images, publish the results, and scan again on database changes. This needs nothing from phase 3.
  1. Hold *Auto* updates.
  1. Security updates only mode, and early release from cooldown.
- **To check in a trial first:** private registry credentials, Podman, time and memory on small hosts, and whether `trivy sbom` works with a server.

### Rollback and audit

- **Keep the previous image** until the new one has been running for at least the cooldown period, so a bad update can be undone quickly.
  - With `remove_old_image` on, removal is deferred by the container’s cooldown rather than immediate. With it off, images are never removed, as before.
- **Rollback command:** a `docker|<name>|rollback` MQTT command that re-tags and redeploys the previous image.
  - If the previous image has been removed, it’s pulled again by digest.
  - One step back only, and only while the container still runs what the recorded update installed.
  - Not available for containers pinned to a digest, where the compose file decides the image, or for local builds.
- **A release rolled back from is held**, other than for `Passive` containers with `hold_passive` off, until there’s a newer one or it’s installed by command. Otherwise the next scan would put it straight back.
- **Audit log:** an append-only log of every update:
  - container, versions, image ids and new digest, and time
  - the command or policy that triggered it, and whether it was during a cooldown
  - kept in `conf/update_audit.jsonl`, which helps incident response
- State for all of this is in `conf/update_history.json`. If it’s lost, there’s nothing to roll back to until the next update, but cooldowns aren’t affected.

### Hardening Updates2MQTT itself

- **Already in place:**
  - uv `exclude-newer = "7 days"`
  - Dependabot cooldowns
  - build provenance attestations on the Docker image
  - Grype scans of the published image
  - SHA-pinned third-party actions in the image scan workflow
- **To do:**
  - Pin all GitHub Actions by commit SHA, including first-party ones such as `actions/checkout@v7` and `astral-sh/setup-uv@v7`.
  - Review Dependabot auto-merge now that cooldowns are in place. Limit it to patch updates, or require CI and a cooldown.
  - Done in 1.19.0: the Docker image is signed (cosign keyless), in addition to the provenance attestation, so users and Updates2MQTT itself can verify it.
  - Done in 1.19.0: an SBOM attestation is published with the image.
- **Security guidance for users:**
  - MQTT broker ACLs, so only Home Assistant can publish to Updates2MQTT’s command topics. Also TLS.
  - Running behind a Docker socket proxy that allows only the API calls Updates2MQTT needs.
  - Mounting only the compose directories that are needed, read-only where possible.

## Rollout phases

Each phase can ship and be useful on its own, and each builds the foundation the next one needs.

| Phase                              | Delivers                                                                                                                                                                        | Behaviour change                                                                 | Why this order                                                                                                                        |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| **0. Foundations**                 | Digest-pinned installs. Persistent first-seen times. Tag-mutation warnings. SHA-pinned Actions. MQTT ACL and socket proxy docs                                                  | None visible, except the new warning attribute                                   | Without digest pinning, every later control can be bypassed by the tag moving. Valuable even if nothing else ships                    |
| **1. Cooldown, observe only**      | Cooldown settings and release-time sources. Attributes showing which updates *would* be held and why                                                                            | None: attributes only                                                            | Shows users the effect before enforcement, and gives real data for choosing the default duration                                      |
| **2. Cooldown enforced**           | Enforcement for `Auto` and `Passive`, optionally only a warning for `Passive`. Force-install route. Deferred old-image removal and rollback. Audit log. Cooldown on self-update | **Breaking:** updates wait for the cooldown                                      | The main protection. Rollback ships with it so being strict carries less risk                                                         |
| **3. Signatures and trust levels** | Signature and provenance verification through OCI referrers. Trust levels with per-level cooldowns. Signing and SBOM for Updates2MQTT’s own image, already done in 1.19.0       | None while report only, then changed or missing signers are held                 | Catches a release published from somewhere other than the usual build, which a cooldown alone only delays                             |
| **4. Scanning**                    | Attestation SBOM/VEX reading, optional Trivy or Grype in a scan container, scan attributes, rescans when the vulnerability database changes, scan-based holds and exceptions    | None while report only, then scans can hold *Auto* updates or release them early | Most moving parts and external dependencies, so enforced last on a settled policy model. Its report-only step can come before phase 3 |

- **1.18.0 delivered phases 0 and 1:**
  - digest-pinned installs
  - the persistent release history in `conf/release_history.json`, keeping the latest 50 digests and versioned tags per image
  - `tag_moved` and `cooldown` attributes
  - the `docker.cooldown` setting, defaulting to `3d`, with the `updates2mqtt.cooldown` label and `UPD2MQTT_COOLDOWN` env var
  - SHA-pinned GitHub Actions
  - documentation of MQTT ACLs and Docker API access
- **1.22.0 delivered phase 2:**
  - cooldown enforced, including for Updates2MQTT’s own updates, with the `hold_passive` setting to only warn for *Passive*
  - `held` and `rollback` attributes
  - the `rollback` command, and holding of releases rolled back from
  - replaced images kept for the cooldown when `remove_old_image` is on
  - the audit log
- **1.23.0 added registry push time** as a release-time source, for Docker Hub and Quay. Elsewhere first sighting is used, plus GitHub release `published_at` when that’s later.
- **1.23.0 also started phase 3,** reporting signatures without acting on them, see [Signature and provenance verification](#signature-and-provenance-verification).
- **Not planned:** push time for GHCR, as GitHub doesn’t say when a tag was moved, see [Release time](#release-time).
- **Not yet done:** holding updates when a signer changes, and trust levels, from phase 3. Exceptions to a cooldown, which need the evidence from phase 4.
- Phases 0 and 1 need only one or two new settings, which can go into the current configuration system without waiting for [RFC 0003](https://updates2mqtt.rhizomatics.org.uk/developer/rfcs/rfc0003-configuration/index.md).
- If RFC 0003 lands first, the cooldown and trust settings should be designed in its model from the start.

## Success criteria

- No install of a digest other than the one the policy approved. A test registry fixture re-points a tag between the checks and the install.
- No auto-install of a digest younger than its cooldown, unless a recorded exception applies.
- A lost state file never shortens a cooldown.
- Every held, excepted, forced or rolled-back update is visible in Home Assistant attributes and the audit log.

## Open questions

- Default cooldown duration. 3 days for now, and whether `Passive` containers should have a separate one.
- Whether a new installation should show updates in its first few days, for images with no registry push time, when every release has only just been seen.
- Which signer identities can be inferred automatically, for example from a GitHub source repository label, and which have to be configured? For now the installed image’s signer is the one expected, so nothing is known about the first image installed.
- Whether the branch or tag a signing workflow ran for should count as part of its identity.
- Whether install during cooldown, and rollback, should also be Home Assistant button entities. They’re only MQTT commands so far.

## Decided

- A held update is hidden from Home Assistant’s update entity, for `Passive` as well as `Auto` unless `hold_passive` is off, when it’s shown with a warning.
- Superseded releases are never installed, see [Cooldown](#cooldown).
