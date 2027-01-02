"""A diagnostics download holds no position, fence, cloud id or serial (diagnostics_data.py)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

_FILE = Path(__file__).resolve().parents[1] / "custom_components" / "ddpai" / "diagnostics_data.py"
_spec = importlib.util.spec_from_file_location("ddpai_diagnostics_data", _FILE)
data = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = data
_spec.loader.exec_module(data)

# invented values
UUID = "fakeuuid0000aaaabbbbccccdddd1111"
SERIAL = "FAKESN00012345"
OTHER_UUID = "fakeuuid9999eeeeffff000011112222"
LAT, LON = "12.345678", "98.765432"
ADDRESS = "1 Example Street, Sampletown"


def _cameras():
    return {
        UUID: {
            "info": {"uuid": UUID, "sn": SERIAL, "model": "DDPAI_Z50", "deviceName": "Z50", "iccid": "8900000000"},
            "status": {"currLatitude": 12.345678, "currLongitude": 98.765432, "state": 2},
            "fences": [
                {
                    "id": 7,
                    "name": "Grandma's house",
                    "triggerMode": 3,
                    "code": UUID,
                    "gpsData": {"radius": 250, "data": [f"{LAT},{LON},1"], "location": ADDRESS},
                }
            ],
            "parked_captures": {"front": {"path": f"/config/ddpai/{UUID}/front.jpg", "time": 1.0}},
            "errors": {"fences": f"no answer for {UUID}"},
        }
    }


def _others():
    return [{"uuid": OTHER_UUID, "sn": "FAKESN00099999", "model": "DR1003", "latitude": LAT}]


def _download():
    return data.device_sections(_cameras(), _others())


def test_no_fence_position_address_or_name_goes_out():
    text = json.dumps(_download())
    for secret in (LAT, LON, ADDRESS, "Grandma", "250"):
        assert secret not in text


def test_no_cloud_id_or_serial_goes_out():
    text = json.dumps(_download())
    for secret in (UUID, SERIAL, OTHER_UUID, "FAKESN00099999", "8900000000"):
        assert secret not in text


def test_cameras_are_labelled_and_the_useful_fields_stay():
    out = _download()
    assert list(out["cameras"]) == ["camera_1"]
    cam = out["cameras"]["camera_1"]
    assert cam["info"]["model"] == "DDPAI_Z50"
    assert cam["info"]["uuid"] == data.REDACTED
    assert cam["status"]["state"] == 2
    fence = cam["fences"][0]
    assert fence["id"] == 7 and fence["triggerMode"] == 3
    assert fence["gpsData"] == data.REDACTED and fence["name"] == data.REDACTED
    assert fence["code"] == "camera_1"
    assert cam["parked_captures"]["front"]["path"] == "/config/ddpai/camera_1/front.jpg"
    assert cam["errors"]["fences"] == "no answer for camera_1"
    assert out["other_devices"][0]["model"] == "DR1003"


def test_the_coordinator_data_is_not_changed():
    cameras = _cameras()
    data.device_sections(cameras, _others())
    assert cameras == _cameras()


def test_nothing_read_yet():
    assert data.device_sections(None, None) == {"cameras": {}, "other_devices": []}
    assert data.device_sections({UUID: {}}, []) == {"cameras": {"camera_1": {"fences": []}}, "other_devices": []}


def test_the_entry_keys_are_still_redacted():
    # diagnostics.py redacts the config entry with the same set
    assert {"password", "username"} <= data.TO_REDACT
