import os
from typing import Any
from unittest.mock import MagicMock, Mock, patch

import httpx
import pytest
from pytest_httpx import HTTPXMock

from updates2mqtt.config import GitHubConfig
from updates2mqtt.integrations.docker_enrich import DockerImageInfo
from updates2mqtt.integrations.github_enrich import GithubReleaseEnricher, github_repo
from updates2mqtt.model import ReleaseDetail


def make_detail(
    version: str | None = "1.2.3", source_repo_url: str | None = "https://github.com/org/repo"
) -> ReleaseDetail:
    detail = ReleaseDetail(name="test-pkg")
    detail.version = version
    detail.source_repo_url = source_repo_url
    return detail


def mock_response(status_code: int = 200, json_data: dict[str, Any] | None = None) -> MagicMock:
    r = MagicMock()
    r.status_code = status_code
    r.is_success = status_code < 400
    r.json.return_value = json_data or {}
    return r


def ghcr_digest(repo: str, tag: str) -> str:
    """Current digest of an image tag on GHCR, using an anonymous pull token"""
    token = httpx.get(f"https://ghcr.io/token?scope=repository:{repo}:pull").json()["token"]
    response = httpx.head(
        f"https://ghcr.io/v2/{repo}/manifests/{tag}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json",
        },
    )
    response.raise_for_status()
    return response.headers["Docker-Content-Digest"]


@pytest.mark.slow
def test_pkg_enricher_live() -> None:
    # GitHub's packages API always needs a token, with read:packages
    token: str | None = os.environ.get("GITHUB_TOKEN")
    if not token:
        pytest.skip("needs GITHUB_TOKEN with read:packages")
    uut = GithubReleaseEnricher(gh_cfg=GitHubConfig(access_token=token))
    detail = ReleaseDetail("homarr", source_repo_url="https://github.com/homarr-labs/homarr")
    uut.enrich(
        DockerImageInfo("ghcr.io/homarr-labs/homarr:latest", image_digest=ghcr_digest("homarr-labs/homarr", "latest")),
        detail,
    )
    assert detail.version is not None


def test_enrich_no_source_repo_url() -> None:
    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail(source_repo_url=None)
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)
    assert detail.summary is None


def test_enrich_no_version() -> None:
    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail(version=None)
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)
    assert detail.summary is None


def test_enrich_neither_version_nor_source_repo() -> None:
    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail(version=None, source_repo_url=None)
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)
    assert detail.summary is None


# === enrich() — successful tag lookup ===


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_sets_summary_and_tag_from_release(mock_fetch: Mock, mock_json: Mock) -> None:
    payload = {"body": "Release notes body", "tag_name": "1.2.3", "reactions": {"+1": 5, "-1": 1}}
    mock_fetch.return_value = mock_response(200)
    mock_json.return_value = payload

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary == "Release notes body"
    assert detail.version == "1.2.3"
    assert detail.net_score == 4


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_no_reactions_leaves_net_score_none(mock_fetch: Mock, mock_json: Mock) -> None:
    mock_fetch.return_value = mock_response(200)
    mock_json.return_value = {"body": "some notes", "tag_name": "1.2.3"}

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary == "some notes"
    assert detail.net_score is None


# === enrich() — 404 fallback to latest ===


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_404_falls_back_to_latest_with_v_prefix(mock_fetch: Mock, mock_json: Mock) -> None:
    # httpx_json_content is called twice: once to match tag_name, once to extract body
    payload = {"body": "Latest notes", "tag_name": "v1.2.3", "reactions": {"+1": 0, "-1": 0}}
    mock_fetch.side_effect = [mock_response(404), mock_response(200)]
    mock_json.side_effect = [payload, payload]

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail(version="1.2.3")
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary == "Latest notes"
    assert detail.version == "1.2.3"


@pytest.mark.parametrize("prefix", ["v", "V", "r", "R"])
@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_404_falls_back_to_latest_with_prefix(mock_fetch: Mock, mock_json: Mock, prefix: str) -> None:
    # httpx_json_content is called twice: once to match tag_name, once to extract body
    payload = {"body": "Prefixed notes", "tag_name": f"{prefix}1.2.3"}
    mock_fetch.side_effect = [mock_response(404), mock_response(200)]
    mock_json.side_effect = [payload, payload]

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail(version="1.2.3")
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary == "Prefixed notes"


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_404_latest_tag_mismatch_leaves_summary_none(mock_fetch: Mock, mock_json: Mock) -> None:
    mock_fetch.side_effect = [mock_response(404), mock_response(200)]
    mock_json.return_value = {"body": "Different version notes", "tag_name": "2.0.0"}

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary is None


# === enrich() — non-200/non-404 failures ===


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_non_success_non_404_leaves_summary_none(mock_fetch: Mock, mock_json: Mock) -> None:
    mock_fetch.return_value = mock_response(403)
    mock_json.return_value = {"errors": ["forbidden"]}

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary is None


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_fetch_returns_none_leaves_summary_none(mock_fetch: Mock) -> None:
    mock_fetch.return_value = None

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary is None


# === diff_url fallback for summary ===


def test_enrich_diff_url_fallback_when_no_source_repo() -> None:
    """When source_repo_url is absent but diff_url is set, summary should be set from diff_url."""
    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = ReleaseDetail()
    detail.version = "1.0.0"
    detail.source_repo_url = None
    detail.diff_url = "https://github.com/org/repo/compare/v0.9.0...v1.0.0"
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)
    assert detail.as_dict()["summary"] == "<a href='https://github.com/org/repo/compare/v0.9.0...v1.0.0'>1.0.0 Diff</a>"


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_diff_url_fallback_when_api_no_body(mock_fetch: Mock, mock_json: Mock) -> None:
    """When API returns no body field, diff_url fallback should be used."""
    mock_fetch.return_value = mock_response(200)
    mock_json.return_value = {"tag_name": "1.2.3"}  # no 'body'

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail: ReleaseDetail = make_detail()
    detail.diff_url = "https://github.com/org/repo/compare/v1.0.0...v1.2.3"
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.as_dict()["summary"] == "<a href='https://github.com/org/repo/compare/v1.0.0...v1.2.3'>1.2.3 Diff</a>"


# === URL construction ===


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_api_url_uses_source_repo_url(mock_fetch: Mock, mock_json: Mock) -> None:
    """API URL should replace github.com with api.github.com/repos."""
    mock_fetch.return_value = mock_response(200)
    mock_json.return_value = {"body": "notes", "tag_name": "3.0.0"}

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = ReleaseDetail(name="myrepo")
    detail.version = "3.0.0"
    detail.source_repo_url = "https://github.com/myorg/myrepo"
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    mock_fetch.assert_called_once_with(
        "https://api.github.com/repos/myorg/myrepo/releases/tags/3.0.0",
        bearer_token=None,
        cache_ttl=54000,
        allow_stale=True,
    )
    assert detail.summary == "notes"


# === Bearer token forwarding ===


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_passes_bearer_token(mock_fetch: Mock, mock_json: Mock) -> None:
    mock_fetch.return_value = mock_response(200)
    mock_json.return_value = {"body": "authed notes", "tag_name": "1.2.3"}

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_secret"))
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    mock_fetch.assert_called_once_with(
        "https://api.github.com/repos/org/repo/releases/tags/1.2.3",
        bearer_token="ghp_secret",
        cache_ttl=54000,
        allow_stale=True,
    )


# === enrich() - GHCR tag resolution (lines 35-48) ===


def test_enrich_no_version_no_digest_skips_package_match() -> None:
    # Branch 35->50: image has no digest → GHCR block is skipped entirely
    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    detail = make_detail(version=None)
    enricher.enrich(DockerImageInfo("docker.io/library/nginx:latest"), detail)
    assert detail.summary is None


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.GithubReleaseEnricher.match_packages")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_version_resolved_from_ghcr_tags(mock_fetch: Mock, mock_match: Mock, mock_json: Mock) -> None:
    # Lines 42-48: match_packages returns tags, one matches VERSION_RE
    mock_match.return_value = (["latest", "1.5.0"], "https://example.com/pkg/1", "2024-01-01", "2024-01-02")
    mock_fetch.return_value = mock_response(200)
    mock_json.return_value = {"body": "resolved release notes"}

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    detail = make_detail(version=None)
    enricher.enrich(DockerImageInfo("ghcr.io/org/repo:latest", image_digest="sha256:abc123"), detail)

    assert detail.version == "1.5.0"
    assert detail.summary == "resolved release notes"


@patch("updates2mqtt.integrations.github_enrich.GithubReleaseEnricher.match_packages")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_matched_tags_none_match_version_re(mock_fetch: Mock, mock_match: Mock) -> None:
    # match_packages returns tags but none match VERSION_RE → version stays None, no API call
    mock_match.return_value = (["latest", "edge"], "https://example.com/pkg/1", "2024-01-01", "2024-01-02")

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    detail = make_detail(version=None)
    enricher.enrich(DockerImageInfo("ghcr.io/org/repo:latest", image_digest="sha256:abc123"), detail)

    mock_fetch.assert_not_called()
    assert detail.summary is None


# === enrich() — 404 fallback edge cases ===


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_404_alt_api_non_success_leaves_summary_none(mock_fetch: Mock) -> None:
    # Branch 66->81: alt /latest fetch returns non-success → skip block
    mock_fetch.side_effect = [mock_response(404), mock_response(503)]

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary is None


@patch("updates2mqtt.integrations.github_enrich.httpx_json_content")
@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_enrich_404_alt_api_empty_body_leaves_summary_none(mock_fetch: Mock, mock_json: Mock) -> None:
    # Branch 71->81: httpx_json_content returns falsy {} → elif branch not taken
    mock_fetch.side_effect = [mock_response(404), mock_response(200)]
    mock_json.return_value = {}

    enricher = GithubReleaseEnricher(GitHubConfig())
    detail = make_detail()
    enricher.enrich(DockerImageInfo("ghcr.io/example-labs/example", image_digest="sha256:fake0123456789abcedf"), detail)

    assert detail.summary is None


# === match_packages() ===


def test_match_packages_invalid_source_url() -> None:
    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    result = enricher.match_packages("myimage", "sha256:abc", "https://notgithub.com/org/repo")
    assert result is None


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_match_packages_null_api_response(mock_fetch: Mock) -> None:
    mock_fetch.return_value = None

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    result = enricher.match_packages("myimage", "sha256:abc", "https://github.com/org/repo")

    assert result is None


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_match_packages_non_success_non_401_returns_none(mock_fetch: Mock) -> None:
    mock_fetch.return_value = mock_response(403)

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    result = enricher.match_packages("myimage", "sha256:abc", "https://github.com/org/repo")

    assert result is None
    assert enricher.gh_token is not None  # token not revoked on 403


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_match_packages_401_disables_token(mock_fetch: Mock) -> None:
    mock_fetch.return_value = mock_response(401)

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    assert enricher.gh_token is not None

    result = enricher.match_packages("myimage", "sha256:abc", "https://github.com/org/repo")

    assert result is None
    assert enricher.gh_token is None


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_match_packages_orgs_404_falls_back_to_users(mock_fetch: Mock) -> None:
    digest = "sha256:abc123"
    users_response = mock_response(200)
    users_response.json.return_value = [{"name": "sha256:different"}]
    mock_fetch.side_effect = [mock_response(404), users_response]

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    result = enricher.match_packages("myimage", digest, "https://github.com/org/repo")

    assert result is None  # no matching digest in users response
    assert mock_fetch.call_count == 2
    assert "orgs" in mock_fetch.call_args_list[0][0][0]
    assert "users" in mock_fetch.call_args_list[1][0][0]


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_match_packages_no_matching_digest_returns_none(mock_fetch: Mock) -> None:
    response = mock_response(200)
    response.json.return_value = [{"name": "sha256:nomatch", "metadata": {"container": {"tags": ["1.0.0"]}}}]
    mock_fetch.return_value = response

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    result = enricher.match_packages("myimage", "sha256:abc", "https://github.com/org/repo")

    assert result is None


@patch("updates2mqtt.integrations.github_enrich.fetch_url")
def test_match_packages_matching_digest_returns_tags(mock_fetch: Mock) -> None:
    digest = "sha256:abc123"
    response = mock_response(200)
    response.json.return_value = [
        {
            "name": digest,
            "html_url": "https://github.com/org/repo/pkgs/container/myimage/1",
            "created_at": "2024-01-01T00:00:00Z",
            "updated_at": "2024-01-02T00:00:00Z",
            "metadata": {"container": {"tags": ["v1.0.0", "latest"]}},
            "id": 1,
        }
    ]
    mock_fetch.return_value = response

    enricher = GithubReleaseEnricher(GitHubConfig(access_token="ghp_token"))
    result = enricher.match_packages("myimage", digest, "https://github.com/org/repo")

    assert result is not None
    tags, release_url, created_at, _ = result
    assert "v1.0.0" in tags
    assert release_url == "https://github.com/org/repo/pkgs/container/myimage/1"
    assert created_at == "2024-01-01T00:00:00Z"


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://github.com/rhizomatics/updates2mqtt", ("rhizomatics", "updates2mqtt")),
        ("https://github.com/rhizomatics/updates2mqtt.git", ("rhizomatics", "updates2mqtt")),
        ("https://github.com/rhizomatics/updates2mqtt/", ("rhizomatics", "updates2mqtt")),
        ("https://githubxcom/owner/repo", None),
        ("https://github.com.evil.example/owner/repo", None),
        ("https://github.com/../user", None),
        ("https://github.com/owner/repo/../../user", None),
        ("https://github.com/owner/repo?x=1", None),
        ("http://github.com/owner/repo", None),
        (None, None),
    ],
)
def test_github_repo_only_accepts_github_repo_urls(url: str | None, expected: tuple[str, str] | None) -> None:
    assert github_repo(url) == expected


def test_enrich_never_sends_token_to_lookalike_host(httpx_mock: HTTPXMock) -> None:
    detail = ReleaseDetail("app", source_repo_url="https://githubxcom/owner/repo")
    detail.version = "1.2.3"
    GithubReleaseEnricher(GitHubConfig(access_token="tok")).enrich(DockerImageInfo("owner/app:1.2.3"), detail)
    # no request made at all, pytest-httpx fails the test on an unexpected one
    assert httpx_mock.get_requests() == []
    assert detail.summary is None
