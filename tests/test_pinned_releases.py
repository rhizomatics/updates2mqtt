import pytest

from updates2mqtt.config import PinnedReleases
from updates2mqtt.pinned_releases import PinnedRelease, VersionTag, newer_release

TAGS: list[str] = [
    "latest",
    "stable",
    "dev-9b5c6be",
    "0.17.0",
    "0.17.2",
    "0.18",
    "0.18.3",
    "0.18.4",
    "0.18.5-rc1",
    "0.19.0-beta2",
    "1.0.0",
    "0.18.4-tensorrt",
    "v0.18.9",
]


def newest(current: str, level: PinnedReleases, tags: list[str] | None = None) -> str | None:
    version: VersionTag | None = VersionTag.parse(current)
    assert version is not None
    found: VersionTag | None = newer_release(version, TAGS if tags is None else tags, level)
    return found.tag if found else None


@pytest.mark.parametrize(
    ("tag", "prefix", "numbers", "suffix"),
    [
        ("1.2.3", "", (1, 2, 3), ""),
        ("v1.2.3", "v", (1, 2, 3), ""),
        ("15", "", (15,), ""),
        ("3.19", "", (3, 19), ""),
        ("1.2.3-alpine", "", (1, 2, 3), "-alpine"),
        ("4.5.6-ls45", "", (4, 5, 6), "-ls45"),
        ("14-vectorchord0.4.3-pgvectors0.2.0", "", (14,), "-vectorchord0.4.3-pgvectors0.2.0"),
    ],
)
def test_parse_version_tags(tag: str, prefix: str, numbers: tuple[int, ...], suffix: str) -> None:
    version: VersionTag | None = VersionTag.parse(tag)
    assert version == VersionTag(tag, prefix, numbers, suffix)


@pytest.mark.parametrize("tag", [None, "", "latest", "stable", "dev-9b5c6be", "sha-1234abc", "nightly-2"])
def test_parse_rejects_floating_and_build_tags(tag: str | None) -> None:
    assert VersionTag.parse(tag) is None


def test_release_tags_name_one_release() -> None:
    assert VersionTag.parse("1.2.3").is_release  # type: ignore[union-attr]
    assert VersionTag.parse("1.2.3-alpine").is_release  # type: ignore[union-attr]
    assert not VersionTag.parse("2").is_release  # type: ignore[union-attr]
    assert not VersionTag.parse("3.19").is_release  # type: ignore[union-attr]


def test_version_drops_suffix_keeps_prefix() -> None:
    assert VersionTag.parse("v1.2.3-alpine").version == "v1.2.3"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("current", "level", "expected"),
    [
        ("0.18.3", PinnedReleases.PATCH, "0.18.4"),
        ("0.18.3", PinnedReleases.MINOR, "0.18.4"),
        ("0.18.3", PinnedReleases.MAJOR, "1.0.0"),
        ("0.17.0", PinnedReleases.PATCH, "0.17.2"),
        ("0.17.0", PinnedReleases.MINOR, "0.18.4"),
        ("0.18.4", PinnedReleases.MINOR, None),
        ("1.0.0", PinnedReleases.MAJOR, None),
        ("0.18.3", PinnedReleases.OFF, None),
    ],
)
def test_newer_release_by_level(current: str, level: PinnedReleases, expected: str | None) -> None:
    assert newest(current, level) == expected


def test_newer_release_skips_prereleases_and_other_shapes() -> None:
    """Not `0.18.5-rc1`, `0.18` or `v0.18.9`, which are other lines of tags"""
    assert newest("0.18.4", PinnedReleases.PATCH) is None


def test_newer_release_keeps_to_suffix() -> None:
    assert newest("0.18.3-tensorrt", PinnedReleases.PATCH) == "0.18.4-tensorrt"


def test_newer_release_follows_prefix() -> None:
    assert newest("v0.18.3", PinnedReleases.PATCH) == "v0.18.9"


def test_newer_release_of_prerelease_stays_on_prereleases() -> None:
    assert newest("0.18.5-rc0", PinnedReleases.PATCH) == "0.18.5-rc1"


def test_newer_release_counts_suffix_builds() -> None:
    tags: list[str] = ["4.5.6-ls45", "4.5.6-ls46", "4.5.7-ls1", "4.6.0-ls3"]
    assert newest("4.5.6-ls45", PinnedReleases.PATCH, tags) == "4.5.7-ls1"
    assert newest("4.5.7-ls1", PinnedReleases.PATCH, tags) is None
    assert newest("4.5.6-ls45", PinnedReleases.MINOR, tags) == "4.6.0-ls3"


def test_newer_release_compares_numerically() -> None:
    assert newest("1.9.0", PinnedReleases.MINOR, ["1.10.0", "1.9.1", "1.2.0"]) == "1.10.0"


def test_floating_major_tag_moves_only_by_major() -> None:
    tags: list[str] = ["15", "16", "17", "15.4", "16.1"]
    assert newest("15", PinnedReleases.MINOR, tags) is None
    assert newest("15", PinnedReleases.MAJOR, tags) == "17"


def test_pinned_release_note() -> None:
    release = PinnedRelease("0.18.3", "0.18.4", "PATCH", "ghcr.io/blakeblackshear/frigate:0.18.4")
    assert release.note().startswith("**Pinned to 0.18.3.**")
    assert "`ghcr.io/blakeblackshear/frigate:0.18.4`" in release.note()

    release.same_content = True
    assert release.note().startswith("**No change to the image.**")
    assert "nothing new to run" in release.note()
    assert "`ghcr.io/blakeblackshear/frigate:0.18.4`" in release.note()


def test_pinned_release_as_dict() -> None:
    release = PinnedRelease("1.2.3", "1.2.4", "PATCH", "app:1.2.4", digest="sha256:abc", advised=True)
    assert release.as_dict() == {
        "installed": "1.2.3",
        "latest": "1.2.4",
        "level": "PATCH",
        "image_ref": "app:1.2.4",
        "digest": "sha256:abc",
        "same_content": False,
        "advised": True,
    }
