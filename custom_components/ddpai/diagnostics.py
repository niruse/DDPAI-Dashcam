"""Diagnostics for the DDPAI Dashcam integration."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import DdpaiConfigEntry
from .diagnostics_data import TO_REDACT, device_sections


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: DdpaiConfigEntry
) -> dict[str, Any]:
    """Return redacted diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        # the options hold the RTSP login since 0.3.1: it does not go into a download
        "options": async_redact_data(dict(entry.options), {"rtsp_username", "rtsp_password"}),
        "rtsp_login": coordinator.rtsp.login_summary if coordinator.rtsp is not None else None,
        "session_timeout": coordinator.client.session_timeout,
        # cameras are named camera_1 …; no position, fence, cloud id or serial goes out
        **device_sections(coordinator.data, coordinator.other_devices),
    }
