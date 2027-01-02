"""What a diagnostics download may hold (no Home Assistant imports, so it is tested alone).

A download is meant to be attached to a public issue. Fields that say who the
owner is, where the car or a geofence is, or how to reach the camera are
replaced by ``**REDACTED**``, and a camera is named ``camera_1`` … instead of
by its cloud id.
"""
from __future__ import annotations

from typing import Any

REDACTED = "**REDACTED**"

TO_REDACT = frozenset({
    "password",
    "username",
    "bindUsername",
    "bindNickname",
    "wifiPwd",
    "ssid",
    "bssid",
    "macAddr",
    "bleMac",
    "bluuid",
    "iccid",
    "simIccid",
    "ipAddr",
    "realNameLink",
    "currLatitude",
    "currLongitude",
    "imageLatitude",
    "imageLongitude",
    "latitude",
    "longitude",
    "url",
    "thumbUrl",
    "imagePath",
    "posteriorImagePath",
    # remote-live fields the status reply carries; never used, never shown
    "p2pUid",
    "p2pSk",
    "p2pBrand",
    "p2pRegion",
    # the camera's cloud id (also the live-view path) and serial number
    "uuid",
    "sn",
    # a geofence: its centre and radius, and the address text
    "gpsData",
    "location",
})


def redact(data: Any, ids: dict[str, str] | None = None, keys: frozenset[str] = TO_REDACT) -> Any:
    """A copy of ``data`` without the values of ``keys``; every id in ``ids`` becomes its label."""
    ids = ids or {}
    if isinstance(data, dict):
        out: dict[Any, Any] = {}
        for key, value in data.items():
            label = _relabel(key, ids)
            if key in keys and value not in (None, ""):
                out[label] = REDACTED
            else:
                out[label] = redact(value, ids, keys)
        return out
    if isinstance(data, (list, tuple)):
        return [redact(item, ids, keys) for item in data]
    return _relabel(data, ids)


def _relabel(value: Any, ids: dict[str, str]) -> Any:
    if isinstance(value, str):
        for real, label in ids.items():
            if real in value:
                value = value.replace(real, label)
    return value


def _note_ids(info: Any, label: str, ids: dict[str, str]) -> None:
    if not isinstance(info, dict):
        return
    for key in ("uuid", "sn"):
        real = info.get(key)
        if isinstance(real, str) and real:
            ids.setdefault(real, label)


def device_sections(
    cameras: dict[str, dict[str, Any]] | None, other_devices: list[dict[str, Any]] | None
) -> dict[str, Any]:
    """The ``cameras`` and ``other_devices`` parts of a download."""
    cameras = cameras or {}
    ids: dict[str, str] = {}
    for number, (uuid, cam) in enumerate(cameras.items(), start=1):
        if uuid:
            ids[str(uuid)] = f"camera_{number}"
        _note_ids(cam.get("info") if isinstance(cam, dict) else None, f"camera_{number}", ids)
    for number, info in enumerate(other_devices or [], start=1):
        _note_ids(info, f"device_{number}", ids)

    out_cameras: dict[str, Any] = {}
    for uuid, cam in cameras.items():
        cam = dict(cam) if isinstance(cam, dict) else {}
        # a fence's name is the owner's own text ("Home", a street)
        cam["fences"] = [
            {**fence, "name": REDACTED} if isinstance(fence, dict) and fence.get("name") else fence
            for fence in cam.get("fences") or []
        ]
        out_cameras[ids.get(str(uuid), str(uuid))] = redact(cam, ids)
    return {"cameras": out_cameras, "other_devices": redact(other_devices or [], ids)}
