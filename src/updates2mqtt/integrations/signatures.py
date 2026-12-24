"""Sigstore signatures and attestations of images, see RFC 0002

Finds the Sigstore bundles attached to an image in its registry, verifies them, and says who signed it. Only
reports, nothing is held back by it.

A valid signature shows where an image came from, not that it's safe, and anyone can make one. So any signer is
accepted here, and it's a signer that differs from the installed image's which is worth knowing about.

Not found by this: signatures in cosign's older `.sig` tags, or only on the platform images of an index, or kept only
by GitHub rather than in the registry. Those made with a key pair rather than an identity are found, but not verified.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import threading
import time
import typing
from typing import Any

import structlog

from updates2mqtt.oci import RateLimitedError, Reference
from updates2mqtt.oci import media_types as mt
from updates2mqtt.supply_chain import ReleaseHistory, SignatureResult, SignatureStatus, Signer, utcnow

if typing.TYPE_CHECKING:
    from collections.abc import Callable

    from sigstore.verify import Verifier

    from updates2mqtt.integrations.docker_enrich import ContainerDistributionAPIVersionLookup
    from updates2mqtt.oci import Blob, Descriptor, Manifest

log: Any = structlog.get_logger()

BUNDLE_ARTIFACT_TYPE = "application/vnd.dev.sigstore.bundle"
BUNDLE_ANNOTATION = "dev.sigstore.bundle."
IN_TOTO_PAYLOAD_TYPE = "application/vnd.in-toto+json"
# anyone who can push to the repository can attach more, so limit the work they can cause
MAX_BUNDLES = 20
MAX_BUNDLE_SIZE = 10 * 1024 * 1024

# images are often signed shortly after they're pushed, so one just published can look unsigned
SIGNING_TIME = dt.timedelta(hours=1)
# Sigstore's keys change now and then, and this can run for months
TRUST_ROOT_MAX_AGE = 24 * 60 * 60
TRUST_ROOT_RETRY = 15 * 60

SAN_OID = "2.5.29.17"
ISSUER_OID = "1.3.6.1.4.1.57264.1.8"
DER_UTF8_STRING = 0x0C
# a workflow's identity ends with the branch or tag it ran for, which for most projects changes with each release
WORKFLOW_REF_RE = re.compile(r"@refs/.*$")


class SignatureCheckError(Exception):
    """Couldn't find out whether an image is signed, so nothing is known about it"""


class AnyIdentity:
    """Sigstore policy accepting every signer, as who it was is compared afterwards"""

    def verify(self, cert: Any) -> None:
        pass


def is_bundle(descriptor: Descriptor) -> bool:
    return (descriptor.artifact_type or "").startswith(BUNDLE_ARTIFACT_TYPE) or any(
        k.startswith(BUNDLE_ANNOTATION) for k in descriptor.annotations
    )


def der_utf8(value: bytes) -> str | None:
    """Text of a short DER encoded UTF8String, or None if it's anything else"""
    if len(value) < 2 or value[0] != DER_UTF8_STRING or value[1] != len(value) - 2:
        return None
    return value[2:].decode("utf-8", errors="replace")


def certificate_signer(cert: Any) -> Signer | None:
    """Who a Sigstore certificate was issued to, and the login provider that vouched for them"""
    identity: str | None = None
    issuer: str | None = None
    for extension in cert.extensions:
        if extension.oid.dotted_string == SAN_OID:
            identity = next((n.value for n in extension.value if isinstance(n.value, str)), None)
        elif extension.oid.dotted_string == ISSUER_OID:
            issuer = der_utf8(extension.value.value)
    return Signer(WORKFLOW_REF_RE.sub("", identity), issuer) if identity else None


class SigstoreVerifier:
    """Checks a bundle against Sigstore's public instance, whose keys are downloaded on first use, then daily"""

    def __init__(self) -> None:
        # not needed unless signatures are checked, and not installed by default, so an ImportError is for the caller
        from sigstore.models import Bundle
        from sigstore.verify import Verifier

        self.parse: Callable[[bytes], Bundle] = Bundle.from_json
        self.load: Callable[[], Verifier] = Verifier.production
        self.lock = threading.Lock()
        self.verifier: Verifier | None = None
        self.loaded: float = 0
        self.failed: float | None = None

    def current(self) -> Verifier:
        with self.lock:
            now: float = time.monotonic()
            if self.verifier is not None and now - self.loaded < TRUST_ROOT_MAX_AGE:
                return self.verifier
            if self.failed is not None and now - self.failed < TRUST_ROOT_RETRY:
                raise SignatureCheckError("Sigstore's public keys aren't available")
            try:
                self.verifier = self.load()
            except Exception as e:
                # older keys aren't used instead, as they could make a good signature look like a bad one
                self.verifier = None
                self.failed = now
                raise SignatureCheckError(f"unable to load Sigstore's public keys: {e}") from e
            self.loaded = now
            self.failed = None
            return self.verifier

    def signer(self, bundle_json: bytes, digest: str) -> Signer | None:
        """Who signed this image digest, or None if that isn't what the bundle shows"""
        verifier: Verifier = self.current()
        try:
            bundle = self.parse(bundle_json)
            payload_type, payload = verifier.verify_dsse(bundle, AnyIdentity())
            if payload_type != IN_TOTO_PAYLOAD_TYPE:
                log.debug("Signature is for %s, not an image", payload_type, digest=digest)
                return None
            algorithm, _, value = digest.partition(":")
            subjects: list[dict[str, Any]] = json.loads(payload)["subject"]
            if not any(subject["digest"].get(algorithm) == value for subject in subjects):
                log.warning("Signature attached to an image is for a different one, so ignored", digest=digest)
                return None
            return certificate_signer(bundle.signing_certificate)
        except Exception as e:
            log.debug("Signature not verified: %s", e, digest=digest)
            return None


class SignatureChecker:
    """Who signed each image digest, remembered in the release history so each is only looked up until it's settled"""

    def __init__(
        self,
        lookup: ContainerDistributionAPIVersionLookup,
        history: ReleaseHistory,
        verifier: SigstoreVerifier | None = None,
    ) -> None:
        self.lookup: ContainerDistributionAPIVersionLookup = lookup
        self.history: ReleaseHistory = history
        self.verifier: SigstoreVerifier = verifier or SigstoreVerifier()
        # so a final result can't come from a response cached before the image had time to be signed
        self.settle_time: dt.timedelta = SIGNING_TIME + dt.timedelta(seconds=lookup.cfg.mutable_cache_ttl or 0)
        self.warned: set[str] = set()

    def check(
        self, index_name: str, name: str, digest: str, token: str | None = None, now: dt.datetime | None = None
    ) -> SignatureResult:
        image: str = f"{index_name}/{name}"
        now = now or utcnow()
        known: SignatureResult | None = self.history.signature(image, digest)
        if known is not None and known.settled and known.status != SignatureStatus.UNVERIFIED:
            return known
        first_seen: dt.datetime | None = self.history.first_seen(image, digest)
        # one that was never seen as the latest was installed before the history started
        settled: bool = first_seen is None or now - first_seen >= self.settle_time
        try:
            status, signers = self.find_signers(index_name, name, digest, token)
        except RateLimitedError as e:
            # already logged, and only temporary
            log.debug("Signature not checked, will retry at next scan: %s", e, image=image, digest=digest)
            return known or SignatureResult(SignatureStatus.UNKNOWN)
        except Exception as e:
            # whatever's wrong, such as malformed data from the registry, mustn't stop the container being reported
            if f"{image}@{digest}" not in self.warned:
                self.warned.add(f"{image}@{digest}")
                log.warning("Unable to check signature, will retry at each scan: %s", e, image=image, digest=digest)
            return known or SignatureResult(SignatureStatus.UNKNOWN)
        result = SignatureResult(status, signers, settled)
        self.history.record_signature(image, digest, result, now)
        return result

    def find_signers(
        self, index_name: str, name: str, digest: str, token: str | None
    ) -> tuple[SignatureStatus, frozenset[Signer]]:
        if self.lookup.throttler.check_throttle(index_name):
            raise RateLimitedError(f"{index_name} is rate limiting")
        try:
            bundles: list[bytes] = self.fetch_bundles(Reference(index_name, name), digest, token)
        except RateLimitedError as e:
            self.lookup.throttle(index_name, e)
            raise
        if not bundles:
            return SignatureStatus.UNSIGNED, frozenset()
        signers: frozenset[Signer] = frozenset(s for s in (self.verifier.signer(b, digest) for b in bundles) if s)
        return (SignatureStatus.VERIFIED if signers else SignatureStatus.UNVERIFIED), signers

    def fetch_bundles(self, ref: Reference, digest: str, token: str | None) -> list[bytes]:
        found: list[Descriptor] = [
            d for d in self.lookup.client.list_referrers(ref, digest, token=token) if is_bundle(d)
        ]
        if len(found) > MAX_BUNDLES:
            log.debug("Only checking %s of %s signatures", MAX_BUNDLES, len(found), image=str(ref), digest=digest)
        bundles: list[bytes] = []
        for descriptor in found[:MAX_BUNDLES]:
            manifest: Manifest = self.lookup.client.get_manifest(
                ref.with_digest(descriptor.digest), accept=[mt.OCI_MANIFEST], token=token
            )
            for layer in (manifest.content.get("layers") or [])[:1]:
                if layer.get("size", 0) > MAX_BUNDLE_SIZE:
                    # still counted as a signature, that can't be verified
                    log.debug("Signature too large to check", image=str(ref), digest=digest, size=layer["size"])
                    bundles.append(b"")
                    continue
                blob: Blob = self.lookup.client.get_blob(ref, layer["digest"], token=token)
                bundles.append(blob.content)
        return bundles
