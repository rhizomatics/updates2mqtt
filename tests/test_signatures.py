"""Image signatures, reported but not acted on, see RFC 0002"""

import base64
import datetime as dt
import json
import sys
from pathlib import Path
from threading import Event
from typing import Any
from unittest.mock import Mock, patch

import pytest
import structlog
from docker import DockerClient

import updates2mqtt.integrations.docker as mut
from tests.lib_test import docker_config
from tests.oci.fake_registry import REGISTRY, FakeRegistry
from updates2mqtt.config import NodeConfig, RegistryAPI, RegistryConfig, unrecognised_env_vars
from updates2mqtt.helpers import Throttler
from updates2mqtt.integrations.docker_enrich import ContainerDistributionAPIVersionLookup, DockerImageInfo
from updates2mqtt.integrations.signatures import (
    BUNDLE_ARTIFACT_TYPE,
    MAX_BUNDLE_SIZE,
    TRUST_ROOT_MAX_AGE,
    SignatureChecker,
    SignatureCheckError,
    SigstoreVerifier,
    der_utf8,
)
from updates2mqtt.model import Discovery
from updates2mqtt.oci import StaticCredentials
from updates2mqtt.oci import media_types as mt
from updates2mqtt.supply_chain import (
    ReleaseHistory,
    SignatureChange,
    SignatureReport,
    SignatureResult,
    SignatureStatus,
    Signer,
)

REPO = "org/app"
IMAGE = f"{REGISTRY}/{REPO}"
T0 = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC)
LATER = T0 + dt.timedelta(hours=3)
GITHUB = "https://token.actions.githubusercontent.com"
ALICE, BOB = (
    Signer("https://github.com/alice/app/build.yml", GITHUB),
    Signer("bob@example.com", "https://login.example"),
)
OLD, NEW = "sha256:" + "a" * 64, "sha256:" + "b" * 64

# the provenance of this project's own image, as published
REAL_BUNDLE = Path(__file__).parent / "resources" / "updates2mqtt-1.21.2.sigstore.json"
REAL_DIGEST = "sha256:e42a1527d0aed89fbf9687975fd6519645daa0d9522b384f6c25bcc82095d9d4"
REAL_SIGNER = Signer("https://github.com/rhizomatics/updates2mqtt/.github/workflows/docker-publish.yml", GITHUB)


class FakeVerifier(SigstoreVerifier):
    """Takes the word of a bundle such as {"signer": "alice"}"""

    def __init__(self) -> None:
        self.unavailable: bool = False

    def signer(self, bundle_json: bytes, digest: str) -> Signer | None:
        if self.unavailable:
            raise SignatureCheckError("no keys")
        name: str | None = json.loads(bundle_json).get("signer") if bundle_json else None
        return {"alice": ALICE, "bob": BOB}.get(name or "")


@pytest.fixture
def registry() -> FakeRegistry:
    return FakeRegistry(auth=None)


@pytest.fixture
def checker(registry: FakeRegistry) -> SignatureChecker:
    lookup = ContainerDistributionAPIVersionLookup(
        Throttler(900, structlog.get_logger(), Event()),
        RegistryConfig(),
        credentials=StaticCredentials({}),
        transport=registry.transport(),
    )
    return SignatureChecker(lookup, ReleaseHistory(), FakeVerifier())


def sign(registry: FakeRegistry, digest: str, *signers: str, size: int = 100) -> None:
    for signer in signers:
        blob: str = registry.add_blob({"signer": signer, "for": digest})
        manifest: str = registry.add_manifest(
            REPO,
            {
                "schemaVersion": 2,
                "mediaType": mt.OCI_MANIFEST,
                "artifactType": BUNDLE_ARTIFACT_TYPE + ".v0.3+json",
                "layers": [{"digest": blob, "size": size}],
            },
        )
        registry.referrers.setdefault(digest, []).append(
            {"mediaType": mt.OCI_MANIFEST, "digest": manifest, "artifactType": BUNDLE_ARTIFACT_TYPE + ".v0.3+json"}
        )


# --- verifying ---


@pytest.fixture
def sigstore(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> SigstoreVerifier:
    """The real thing, with the public keys that come with the library rather than downloaded"""
    from sigstore.verify import Verifier

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    uut = SigstoreVerifier()
    uut.load = lambda: Verifier.production(offline=True)
    return uut


def test_real_signature(sigstore: SigstoreVerifier) -> None:
    assert sigstore.signer(REAL_BUNDLE.read_bytes(), REAL_DIGEST) == REAL_SIGNER


def test_real_signature_of_another_image(sigstore: SigstoreVerifier) -> None:
    assert sigstore.signer(REAL_BUNDLE.read_bytes(), OLD) is None


def test_tampered_signature(sigstore: SigstoreVerifier) -> None:
    bundle: dict[str, Any] = json.loads(REAL_BUNDLE.read_text())
    payload: bytes = base64.b64decode(bundle["dsseEnvelope"]["payload"])
    altered: bytes = payload.replace(REAL_DIGEST.encode()[7:], OLD.encode()[7:])
    assert altered != payload
    bundle["dsseEnvelope"]["payload"] = base64.b64encode(altered).decode()
    assert sigstore.signer(json.dumps(bundle).encode(), OLD) is None


@pytest.mark.parametrize("bundle", [b"", b"{}", b"[]", b"not json"])
def test_not_a_signature(sigstore: SigstoreVerifier, bundle: bytes) -> None:
    assert sigstore.signer(bundle, REAL_DIGEST) is None


def test_keys_refreshed_and_failures_not_retried_at_once() -> None:
    uut = SigstoreVerifier()
    uut.load = Mock(side_effect=OSError("offline"))
    with patch("updates2mqtt.integrations.signatures.time.monotonic", return_value=1000.0) as clock:
        for _ in range(2):
            with pytest.raises(SignatureCheckError):
                uut.current()
        assert uut.load.call_count == 1
        clock.return_value += 60 * 60
        uut.load = Mock(return_value="keys")
        uut.current()
        uut.current()
        assert uut.load.call_count == 1
        clock.return_value += TRUST_ROOT_MAX_AGE
        uut.load.side_effect = OSError("offline")
        with pytest.raises(SignatureCheckError):  # rather than carry on with old keys
            uut.current()


@pytest.mark.parametrize(
    ("value", "expected"), [(b"\x0c\x02ab", "ab"), (b"\x0c\x03ab", None), (b"\x04\x02ab", None), (b"", None)]
)
def test_der_utf8(value: bytes, expected: str | None) -> None:
    assert der_utf8(value) == expected


# --- finding ---


@pytest.mark.parametrize("referrers_api", [True, False])
def test_finds_signers(registry: FakeRegistry, checker: SignatureChecker, referrers_api: bool) -> None:
    sign(registry, NEW, "alice", "alice", "bob")
    if not referrers_api:
        # GHCR, for one, uses a tag named after the digest
        registry.referrers_api = False
        index = {"schemaVersion": 2, "mediaType": mt.OCI_INDEX, "manifests": registry.referrers[NEW]}
        registry.add_manifest(REPO, index, tag=NEW.replace(":", "-"))
    result = checker.check(REGISTRY, REPO, NEW)
    assert result == SignatureResult(SignatureStatus.VERIFIED, frozenset({ALICE, BOB}), settled=True)


def test_other_artifacts_are_not_signatures(registry: FakeRegistry, checker: SignatureChecker) -> None:
    registry.referrers[NEW] = [{"digest": OLD, "artifactType": "application/spdx+json"}]
    assert checker.check(REGISTRY, REPO, NEW).status == SignatureStatus.UNSIGNED


def test_unverified_is_always_rechecked(registry: FakeRegistry, checker: SignatureChecker) -> None:
    sign(registry, NEW, "mallory")
    assert checker.check(REGISTRY, REPO, NEW).status == SignatureStatus.UNVERIFIED
    sign(registry, NEW, "alice")
    assert checker.check(REGISTRY, REPO, NEW).status == SignatureStatus.VERIFIED


def test_oversized_not_downloaded(registry: FakeRegistry, checker: SignatureChecker) -> None:
    sign(registry, NEW, "alice", size=MAX_BUNDLE_SIZE + 1)
    assert checker.check(REGISTRY, REPO, NEW).status == SignatureStatus.UNVERIFIED
    assert not [r for r in registry.requests if "/blobs/" in r.path]


def test_settles_once_there_has_been_time_to_sign(registry: FakeRegistry, checker: SignatureChecker) -> None:
    checker.history.observe(IMAGE, NEW, now=T0)
    assert checker.check(REGISTRY, REPO, NEW, now=T0) == SignatureResult(SignatureStatus.UNSIGNED)
    sign(registry, NEW, "alice")
    assert checker.check(REGISTRY, REPO, NEW, now=T0 + dt.timedelta(minutes=5)).signers == {ALICE}
    sign(registry, NEW, "bob")
    settled = checker.check(REGISTRY, REPO, NEW, now=LATER)
    assert settled.settled
    assert settled.signers == {ALICE, BOB}
    registry.requests.clear()
    assert checker.check(REGISTRY, REPO, NEW, now=LATER) == settled
    assert not registry.requests


@pytest.mark.parametrize("problem", ["rate_limited", "no_keys", "malformed"])
def test_unable_to_check(registry: FakeRegistry, checker: SignatureChecker, problem: str) -> None:
    sign(registry, NEW, "alice")
    if problem == "rate_limited":
        registry.rate_limited = True
    elif problem == "no_keys":
        checker.verifier.unavailable = True  # type: ignore[attr-defined]
    else:
        registry.referrers[NEW][0]["digest"] = registry.add_manifest(REPO, {"layers": ["?"]})
    assert checker.check(REGISTRY, REPO, NEW).status == SignatureStatus.UNKNOWN
    # rate limiting is logged by the throttler, and mustn't hide a later problem that lasts
    assert bool(checker.warned) == (problem != "rate_limited")
    assert checker.history.signature(IMAGE, NEW) is None
    assert bool(checker.lookup.throttler.check_throttle(REGISTRY)) == (problem == "rate_limited")


def test_last_known_kept_if_unable_to_check(registry: FakeRegistry, checker: SignatureChecker) -> None:
    checker.history.observe(IMAGE, NEW, now=T0)
    sign(registry, NEW, "alice")
    known = checker.check(REGISTRY, REPO, NEW, now=T0)
    registry.rate_limited = True
    assert checker.check(REGISTRY, REPO, NEW, now=LATER) == known


# --- remembering ---


def test_history_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "history.json"
    result = SignatureResult(SignatureStatus.VERIFIED, frozenset({ALICE, BOB}), settled=True)
    ReleaseHistory(path).record_signature(IMAGE, OLD, result)
    uut = ReleaseHistory(path)
    assert uut.signature(IMAGE, OLD) == result
    assert uut.signature(IMAGE, NEW) is None
    uut.images[IMAGE].signatures[OLD] = {"status": "nonsense"}
    assert uut.signature(IMAGE, OLD) is None


# --- comparing ---


def signed(*signers: Signer, settled: bool = True) -> SignatureResult:
    return SignatureResult(SignatureStatus.VERIFIED, frozenset(signers), settled)


UNSIGNED = SignatureResult(SignatureStatus.UNSIGNED, settled=True)


@pytest.mark.parametrize(
    ("installed", "latest", "expected"),
    [
        (signed(ALICE), signed(ALICE), None),
        (signed(ALICE), signed(ALICE, BOB), None),
        (signed(ALICE), signed(BOB), SignatureChange.SIGNER_CHANGED),
        # both could have been signed by an attacker, so all of the earlier signers are expected
        (signed(ALICE, BOB), signed(BOB), SignatureChange.SIGNER_CHANGED),
        (signed(ALICE), UNSIGNED, SignatureChange.MISSING),
        (signed(ALICE), SignatureResult(SignatureStatus.UNSIGNED), None),
        (signed(ALICE), signed(BOB, settled=False), None),
        (signed(ALICE), SignatureResult(SignatureStatus.UNVERIFIED, settled=True), SignatureChange.UNVERIFIED),
        (signed(ALICE), SignatureResult(SignatureStatus.UNKNOWN), None),
        (UNSIGNED, signed(BOB), None),
        (UNSIGNED, UNSIGNED, None),
        (None, UNSIGNED, None),
    ],
)
def test_change(installed: SignatureResult | None, latest: SignatureResult, expected: SignatureChange | None) -> None:
    assert SignatureReport(latest, installed).change == expected


# --- reporting ---


@pytest.fixture
def provider(mock_docker_client: DockerClient, checker: SignatureChecker) -> mut.DockerProvider:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
    assert uut.signature_checker is None  # off by default
    uut.signature_checker = checker
    return uut


def check(
    uut: mut.DockerProvider, logger: Any, ref: str = f"{IMAGE}:latest", update: bool = True
) -> dict[str, Any] | None:
    local, latest = DockerImageInfo(ref), DockerImageInfo(ref)
    local.local_build = False
    latest.image_digest, latest.origin = NEW, "OCI_V2"
    with patch.object(uut, "registry_digest", return_value=OLD):
        report = uut.check_signature("app", "sha256:123", local, latest, update, None, logger)
    return report.as_dict() if report else None


def test_change_reported_and_logged_once(registry: FakeRegistry, provider: mut.DockerProvider) -> None:
    sign(registry, OLD, "alice")
    sign(registry, NEW, "bob")
    logger = Mock()
    for _ in range(2):
        assert check(provider, logger) == {
            "status": "verified",
            "signers": [BOB.as_dict()],
            "installed_status": "verified",
            "installed_signers": [ALICE.as_dict()],
            "change": "signer_changed",
        }
    logger.warning.assert_called_once()
    assert "same signer" in logger.warning.call_args.args[0]


def test_missing_signature_logged(registry: FakeRegistry, provider: mut.DockerProvider) -> None:
    sign(registry, OLD, "alice")
    logger = Mock()
    report = check(provider, logger)
    assert report is not None
    assert (report["status"], report["change"]) == ("unsigned", "missing")
    assert "isn't signed, though" in logger.warning.call_args.args[0]


@pytest.mark.parametrize(("ref", "update"), [(f"{IMAGE}:latest", False), (f"{IMAGE}:1.0@{OLD}", True)])
def test_only_installed_image_checked(
    registry: FakeRegistry, provider: mut.DockerProvider, ref: str, update: bool
) -> None:
    """With nothing to install, or if the compose file decides what is"""
    sign(registry, OLD, "alice")
    logger = Mock()
    report = check(provider, logger, ref, update)
    assert report is not None
    assert (report["status"], report["change"]) == ("verified", None)
    assert not [r for r in registry.requests if NEW in r.path]
    logger.warning.assert_not_called()


def test_switched_on_by_env_var(mock_docker_client: DockerClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("U2M_CHECK_SIGNATURES", "true")
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}), NodeConfig())
    assert uut.signature_checker is not None
    assert unrecognised_env_vars({"U2M_CHECK_SIGNATURES": "true"}) == []


def test_library_not_installed(mock_docker_client: DockerClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "sigstore.models", None)
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(docker_config(discover_metadata={}, check_signatures=True), NodeConfig())
    assert uut.signature_checker is None


@pytest.mark.parametrize(("api", "expected"), [(RegistryAPI.OCI_V2, True), (RegistryAPI.DISABLED, False)])
async def test_scan_reports_signature(mock_docker_client: DockerClient, api: RegistryAPI, expected: bool) -> None:
    with patch("docker.from_env", return_value=mock_docker_client):
        uut = mut.DockerProvider(
            docker_config(discover_metadata={}, check_signatures=True, registry=RegistryConfig(api=api)), NodeConfig()
        )
    assert uut.signature_checker is not None
    found: list[Discovery] = []
    with (
        patch.object(uut.registry_image_lookup, "lookup", side_effect=lambda local, **_: local.reuse()),
        patch.object(uut, "registry_digest", return_value=OLD),
        patch.object(uut.signature_checker, "check", return_value=signed(ALICE)) as lookup,
    ):
        found = [d async for d in uut.scan("test")]
    assert found
    assert lookup.called == expected
    reports: list[Any] = [d.as_dict()["signature"] for d in found]
    assert any(r and r["signers"] == [ALICE.as_dict()] for r in reports) == expected
    assert not any(d.hold for d in found)
