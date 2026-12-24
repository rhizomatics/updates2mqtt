from typing import Any

import structlog

import updates2mqtt
from updates2mqtt.model import Discovery

log = structlog.get_logger()
HASS_UPDATE_SCHEMA = [
    "installed_version",
    "latest_version",
    "title",
    "release_summary",
    "release_url",
    "entity_picture",
    "in_progress",
    "update_percentage",
]
# the attributes topic carries the general payload, which repeats some update entity fields;
# Home Assistant lets json attributes override the entity's own, so filter those out
HASS_ATTRIBUTES_TEMPLATE = (
    "{{ dict(value_json.items() | rejectattr('0', 'in', " + repr(HASS_UPDATE_SCHEMA) + ")) | to_json }}"
)


def hass_format_config(
    discovery: Discovery,
    object_id: str,
    state_topic: str,
    command_topic: str | None,
    attrs_topic: str | None,
    force_command_topic: bool | None,
    device_creation: bool = True,
    area: str | None = None,
    availability_topic: str | None = None,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "name": discovery.title,
        "device_class": None,  # not firmware, so defaults to null
        "unique_id": object_id,
        "state_topic": state_topic,
        "supported_features": discovery.features,
        "default_entity_id": f"update.{discovery.node}_{discovery.provider.source_type}_{discovery.name}",
        "origin": {
            "name": f"{discovery.node} updates2mqtt",
            "sw_version": updates2mqtt.version,  # pyright: ignore[reportAttributeAccessIssue]
            "support_url": "https://github.com/rhizomatics/updates2mqtt/issues",
        },
    }
    if availability_topic:
        # payloads are the Home Assistant defaults, `online` and `offline`, so not repeated here
        config["availability_topic"] = availability_topic
    if attrs_topic:
        config["json_attributes_topic"] = attrs_topic
        config["json_attributes_template"] = HASS_ATTRIBUTES_TEMPLATE
    if discovery.entity_picture_url:
        config["entity_picture"] = discovery.entity_picture_url
    if discovery.device_icon:
        config["icon"] = discovery.device_icon
    if device_creation:
        config["device"] = {
            "name": f"{discovery.node} updates2mqtt",
            "sw_version": updates2mqtt.version,  # pyright: ignore[reportAttributeAccessIssue]
            "manufacturer": "rhizomatics",
            "identifiers": [f"{discovery.node}.updates2mqtt"],
        }
        if area:
            config["device"]["suggested_area"] = area
    # never for a compose change, as Home Assistant shows an Install button wherever there's a command topic
    if command_topic and (discovery.can_update or (force_command_topic and not discovery.needs_compose_change)):
        config["command_topic"] = command_topic
        if discovery.can_update:
            config["payload_install"] = f"{discovery.source_type}|{discovery.name}|install"

    return config


def hass_format_state(
    discovery: Discovery, in_progress: bool = False, release_summary_max_size: int = 6144
) -> dict[str, Any]:
    held: bool = discovery.hold is not None and not in_progress
    state: dict[str, str | dict[str, Any] | list[Any] | bool | None] = {
        "installed_version": discovery.current_version,
        # a held update isn't offered, unless it's being installed anyway, by command
        "latest_version": discovery.current_version if held else discovery.latest_version,
        "title": discovery.title,
        "in_progress": in_progress,
        # always sent, as Home Assistant keeps the last one it had if there's none, such as a cooldown that's since ended
        "release_summary": "",
    }
    if not held:
        notes: list[str] = []
        if discovery.cooldown and discovery.cooldown.active():
            # first, so it's seen by whoever is about to press Install
            notes.append(discovery.cooldown.note())
        if discovery.release_detail and discovery.release_detail.summary:
            notes.append(discovery.release_detail.summary)
        if notes:
            summary: str = "\n\n".join(notes)
            if len(summary) > release_summary_max_size:
                log.warning("Release notes for %s truncated to %s", discovery.name, release_summary_max_size)
            state["release_summary"] = summary[:release_summary_max_size]
        if discovery.release_detail and discovery.release_detail.notes_url:
            state["release_url"] = discovery.release_detail.notes_url

    return state
