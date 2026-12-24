"""When a registry says a tag was last pushed, for update cooldowns, see RFC 0002

The registry API used to look up and pull images doesn't have this, so it comes from the registry's own web API,
where there's one that needs no credentials. GitHub's, for GHCR, only says when an image was uploaded, so isn't used.

It's the time the tag was moved to the image that matters, not when the image was first uploaded, otherwise an
image could be uploaded quietly, and left until its cooldown is over before `latest` is pointed at it.
"""

import datetime as dt
from typing import Any
from urllib.parse import quote

import structlog

from updates2mqtt.helpers import fetch_url, httpx_json_content
from updates2mqtt.integrations.docker_enrich import REGISTRY_DOCKER, REGISTRY_QUAY
from updates2mqtt.supply_chain import parse_timestamp

log: Any = structlog.get_logger()

DOCKER_HUB_TAG_URL = "https://hub.docker.com/v2/repositories/{name}/tags/{tag}"
QUAY_TAG_URL = "https://quay.io/api/v1/repository/{name}/tag/?specificTag={tag}&onlyActiveTags=true"


def registry_push_time(
    index_name: str | None, name: str | None, tag: str | None, digest: str, cache_ttl: int | None = None
) -> dt.datetime | None:
    """When the tag was pushed with this digest, or None if not known, including if the tag has since moved on"""
    urls: dict[str, str] = {REGISTRY_DOCKER: DOCKER_HUB_TAG_URL, REGISTRY_QUAY: QUAY_TAG_URL}
    if index_name not in urls or not name or not tag:
        return None
    url: str = urls[index_name].format(name=quote(name, safe="/"), tag=quote(tag, safe=""))
    response: Any = fetch_url(url, cache_ttl=cache_ttl)
    if response is None or not response.is_success:
        log.debug("No push time from %s for %s:%s", index_name, name, tag)
        return None
    try:
        content: Any = httpx_json_content(response, {})
        return (
            docker_hub_push_time(content, digest) if index_name == REGISTRY_DOCKER else quay_push_time(content, digest)
        )
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, OSError) as e:
        log.debug("Unexpected push time response from %s for %s:%s: %s", index_name, name, tag, e)
    return None


def docker_hub_push_time(content: dict[str, Any], digest: str) -> dt.datetime | None:
    images: list[dict[str, Any]] = content.get("images") or []
    # the digest is of the index for a multi-platform image, and may be missing for one that isn't
    tag_digest: str | None = content.get("digest") or (images[0].get("digest") if len(images) == 1 else None)
    return parse_timestamp(content.get("tag_last_pushed")) if tag_digest == digest else None


def quay_push_time(content: dict[str, Any], digest: str) -> dt.datetime | None:
    for tag in content.get("tags") or []:
        if tag.get("manifest_digest") == digest and tag.get("start_ts"):
            return dt.datetime.fromtimestamp(tag["start_ts"], tz=dt.UTC)
    return None
