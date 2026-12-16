"""Trips from polled positions and stamped speeds (trips.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_FILE = next((Path(__file__).resolve().parents[1] / "custom_components").glob("*/trips.py"))
_spec = importlib.util.spec_from_file_location("ddpai_trips", _FILE)
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)

# About one metre of latitude; the places here are made up.
M = 1 / 111195


def line(count: int, step: float, start: float = 1000.0) -> list[list[float]]:
    """A position a minute, ``step`` metres apart, straight north."""
    return [[start + 60 * i, 10 + step * i * M, 20.0] for i in range(count)]


def drive(recorder, points, **kw):
    return [d for p in points if (d := recorder.sample(*p, **kw))]


def test_a_drive_is_recorded_from_where_the_car_was_parked():
    recorder = T.Recorder()
    recorder.sample(940, 10 - 500 * M, 20.0, False)
    assert drive(recorder, line(6, 800), driving=True) == []
    last = line(6, 800)[-1]
    assert recorder.sample(last[0] + 60, last[1], last[2], False) is None
    over = recorder.sample(last[0] + 200, last[1], last[2], False)
    trip = T.build_trip(over["points"], over["speeds"], 110)
    assert trip["distance_km"] == 4.5
    assert (trip["start"], trip["end"]) == (940, 1300)
    assert recorder.current is None and recorder.parked[0] == last[0] + 200


def test_standing_in_traffic_does_not_split_a_drive():
    recorder = T.Recorder()
    drive(recorder, line(4, 800), driving=True)
    last = line(4, 800)[-1]
    for minute in range(1, 8):
        assert recorder.sample(last[0] + 60 * minute, last[1], last[2], True) is None
    assert recorder.sample(last[0] + 480, last[1] + 800 * M, last[2], True) is None
    assert len(recorder.current["points"]) == 5


def test_a_lost_link_keeps_the_drive_and_a_stop_ends_it():
    recorder = T.Recorder()
    drive(recorder, line(3, 800), driving=True)
    last = line(3, 800)[-1]
    # Offline for ten minutes, then driving on far away: the same drive.
    assert recorder.sample(last[0] + 600, last[1] + 9000 * M, last[2], True) is None
    # Ten minutes of silence and driving again from the same place: a new one.
    over = recorder.sample(last[0] + 1300, last[1] + 9050 * M, last[2], True)
    assert over is not None and recorder.current["points"][-1][0] == last[0] + 1300


def test_the_drive_survives_a_restart():
    recorder = T.Recorder()
    drive(recorder, line(3, 800), driving=True)
    recorder.reading(1100, 50)
    again = T.Recorder(recorder.current, recorder.parked)
    drive(again, line(6, 800)[3:], driving=True)
    assert len(again.current["points"]) == 6 and again.current["speeds"] == [[1100, 50]]


def test_moving_in_the_parking_place_is_no_trip():
    assert T.build_trip(line(3, 50), [], 110) is None
    assert T.build_trip(line(1, 0), [], 110) is None


def test_the_top_speed_needs_a_second_reading():
    points = line(6, 800)
    agreed = T.build_trip(points, [[1060, 70], [1062, 72]], 110)
    assert (agreed["top_speed"], agreed["top_speed_measured"]) == (72, True)
    # One wild reading next to ordinary ones is dropped from what was measured.
    assert [r[1] for r in T.confirmed([[0, 50], [5, 150], [10, 52]])] == [50, 52]
    alone = T.build_trip(points, [[1060, 70]], 110)
    assert (alone["top_speed"], alone["top_speed_measured"]) == (70, False)


def test_without_readings_the_top_speed_is_an_estimate():
    trip = T.build_trip(line(8, 1000), [], 110)
    assert trip["top_speed"] == pytest.approx(60, abs=1)
    assert trip["top_speed_measured"] is False and trip["speed_known_min"] == 0
    assert trip["speeding"] == 0


def test_speeding_counts_measured_time_only():
    over = [[1000 + 5 * i, 120] for i in range(5)]  # 20 seconds
    far = [[1200, 130], [1203, 131]]  # 3 seconds, known but too short
    trip = T.build_trip(line(8, 1500), [*over, *far], 110)
    assert trip["speeding"] == 1 and trip["speeding_seconds"] == 20
    assert trip["speeding_list"][0] == {"start": 1000, "seconds": 20, "speed": 120, "limit": None, "road": None}
    assert trip["top_speed"] == 131
    assert T.build_trip(line(8, 1500), over, 125)["speeding"] == 0


def test_a_position_no_car_can_reach_is_dropped():
    points = line(6, 800)
    points.insert(3, [points[2][0] + 30, 50.0, 20.0])
    assert T.build_trip(points, [], 110)["distance_km"] == 4.0


def test_the_route_marks_the_speeding_part():
    rows = T.route(line(5, 1500), [[1070 + 5 * i, 120] for i in range(5)], 110)
    assert [r[0] for r in rows if r[4]] == [1070, 1090]
    assert len(rows) == 7 and rows[-1][3] is None
    assert [r[0] for r in rows] == sorted(r[0] for r in rows)


def test_replay_fills_the_minutes_the_history_left_out():
    points = line(5, 800)
    rows = [(900.0, "state", "offline"), *((p[0], "at", (p[1], p[2])) for p in points),
            (995.0, "state", "driving"), (1700.0, "state", "offline")]
    recorder = T.Recorder()
    drives = [d for s in T.replay(rows) if (d := recorder.sample(*s))]
    assert len(drives) == 1
    assert T.build_trip(drives[0]["points"], [], 110)["distance_km"] == 3.2


def test_merge_and_totals():
    a, b = {"start": 0, "end": 10}, {"start": 20, "end": 30}
    assert T.merge([b], [a, {"start": 25, "end": 40}], 5) == [a, b]
    assert T.merge([a], [b], 15) == [b]
    assert T.totals([])["top_speed"] == 0
    trips = [T.build_trip(line(6, 800), [[1060, 70], [1062, 72]], 110), T.build_trip(line(8, 1500), [], 110)]
    total = T.totals(trips)
    assert total["trips"] == 2 and total["top_speed"] == 90 and total["top_speed_measured"] is False
