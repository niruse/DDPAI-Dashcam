"""Trips worked out from the positions Home Assistant polls and the stamped speed.

Pure Python with no Home Assistant imports, so it can be tested on its own.

The DDPAI cloud keeps no track and reports no speed. What there is: about one
position a minute while the camera drives, and the speed the camera writes on
every picture, read from the pictures that arrive anyway (``stamp``). A trip is
built from both:

* distance, time and average speed come from the positions;
* the top speed and speeding come from the stamps. Where no stamp was read the
  top speed is worked out from the positions and marked as an estimate.

The same fields as the trips of the Proof Plus integration, so one card shows
both.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

# No sign of driving for this long ends a trip...
TRIP_GAP_SECONDS = 150
# ...unless the car came back somewhere else: the 4G link drops mid-drive and
# the cloud then says "offline" while the car drives on.
GAP_JUMP_METERS = 400
GAP_MAX_SECONDS = 1800
# Shorter than this is moving the car in its parking place, not a trip.
MIN_TRIP_METERS = 500
# The car is where it was parked until a drive starts; that point opens the
# trip when it is this close (further away, a part of the drive was missed).
PARKED_JOIN_METERS = 3000

MAX_SPEED_KMH = 250
# A misread digit must not become a top speed: a reading counts only when
# another one close in time is close in speed.
CONFIRM_SECONDS = 20
CONFIRM_KMH = 25
# Between two readings further apart than this nothing is known.
READING_STEP_SECONDS = 20
SPEEDING_MIN_SECONDS = 10
SPEEDING_JOIN_SECONDS = 30
# A position's time is when it was polled, up to a minute late, so a speed
# between two positions is only worth something over a longer stretch.
ESTIMATE_MIN_SECONDS = 150

# A position: epoch seconds, latitude, longitude. A reading: epoch seconds, km/h.
Point = list[float]
Reading = list[float]


def meters(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Distance between two positions."""
    lat1, lng1, lat2, lng2 = map(math.radians, (lat1, lng1, lat2, lng2))
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * 6371000 * math.asin(math.sqrt(min(1.0, h)))


def _between(a: Point, b: Point) -> float:
    return meters(a[1], a[2], b[1], b[2])


def goes_on(last: Point, point: Point) -> bool:
    """Whether a sign of driving at ``point`` belongs to the trip last seen at ``last``."""
    gap = point[0] - last[0]
    if gap <= TRIP_GAP_SECONDS:
        return True
    return gap <= GAP_MAX_SECONDS and _between(last, point) > GAP_JUMP_METERS


def _near(rows: list[Reading], i: int) -> Iterable[Reading]:
    """The other readings within CONFIRM_SECONDS of ``rows[i]``."""
    for step in (-1, 1):
        j = i + step
        while 0 <= j < len(rows) and abs(rows[j][0] - rows[i][0]) <= CONFIRM_SECONDS:
            yield rows[j]
            j += step


def _possible(readings: Iterable[Reading]) -> list[Reading]:
    return sorted([r[0], r[1]] for r in readings if 0 <= r[1] <= MAX_SPEED_KMH)


def confirmed(readings: Iterable[Reading]) -> list[Reading]:
    """The readings another one agrees with, oldest first."""
    rows = _possible(readings)
    return [r for i, r in enumerate(rows) if any(abs(n[1] - r[1]) <= CONFIRM_KMH for n in _near(rows, i))]


def _alone(readings: Iterable[Reading]) -> list[Reading]:
    """The readings with none near them in time: neither confirmed nor contradicted."""
    rows = _possible(readings)
    return [r for i, r in enumerate(rows) if not any(True for _ in _near(rows, i))]


def speeding(readings: list[Reading], limit: float) -> list[dict[str, Any]]:
    """The stretches above the limit, each with its top speed."""
    stretches: list[dict[str, Any]] = []
    last: Reading | None = None  # the last reading over the limit
    previous: Reading | None = None
    for reading in readings:
        stamp, speed = reading
        if speed > limit:
            if last is None or stamp - last[0] > SPEEDING_JOIN_SECONDS:
                stretches.append({"start": round(stamp), "end": stamp, "seconds": 0.0, "speed": 0})
            elif last is previous and stamp - last[0] <= READING_STEP_SECONDS:
                stretches[-1]["seconds"] += stamp - last[0]
            stretches[-1]["speed"] = max(stretches[-1]["speed"], round(speed))
            stretches[-1]["end"] = stamp
            last = reading
        previous = reading
    return [
        {**s, "seconds": round(s["seconds"])} for s in stretches if s["seconds"] >= SPEEDING_MIN_SECONDS
    ]


def _measured_seconds(readings: list[Reading]) -> float:
    """How much of the time the speed was known."""
    return sum(
        step for a, b in zip(readings, readings[1:]) if (step := b[0] - a[0]) <= READING_STEP_SECONDS
    )


def _estimate(points: list[Point]) -> int:
    """The fastest stretch between positions, over at least ESTIMATE_MIN_SECONDS."""
    best = 0.0
    for i, first in enumerate(points):
        way = 0.0
        for a, b in zip(points[i:], points[i + 1 :]):
            way += _between(a, b)
            seconds = b[0] - first[0]
            if seconds >= ESTIMATE_MIN_SECONDS:
                best = max(best, way / seconds * 3.6)
                break
    return round(best)


def _clean(points: list[Point]) -> list[Point]:
    """Without the positions no car could have reached."""
    kept: list[Point] = []
    for point in points:
        # Two polls can be seconds apart in time and a minute apart in truth.
        if kept and _between(kept[-1], point) > max(point[0] - kept[-1][0], 60) * MAX_SPEED_KMH / 3.6:
            continue
        kept.append(point)
    return kept


def build_trip(points: list[Point], readings: list[Reading], limit: float) -> dict[str, Any] | None:
    """One trip, or None when the car hardly moved."""
    points = _clean(points)
    if len(points) < 2:
        return None
    distance = sum(_between(a, b) for a, b in zip(points, points[1:]))
    if distance < MIN_TRIP_METERS:
        return None
    start, end = points[0][0], points[-1][0]
    near = [r for r in readings if start - 60 <= r[0] <= end + 60]
    speeds = confirmed(near)
    stretches = speeding(speeds, limit)
    seconds = end - start
    average = round(distance / seconds * 3.6) if seconds else 0
    # A single reading that nothing confirms is worth no more than an estimate.
    single = max((r[1] for r in _alone(near)), default=0)
    estimate = max(_estimate(points), average, round(single))
    top = round(max((r[1] for r in speeds), default=0))
    # A few readings at a red light are no top speed.
    measured = bool(top) and top >= estimate
    return {
        "start": round(start),
        "end": round(end),
        "distance_km": round(distance / 1000, 1),
        "duration_min": round(seconds / 60),
        "top_speed": top if measured else max(top, estimate),
        "top_speed_measured": measured,
        "average_speed": average,
        "speeding": len(stretches),
        "speeding_seconds": sum(s["seconds"] for s in stretches),
        "speeding_list": [
            {**{k: v for k, v in s.items() if k != "end"}, "limit": None, "road": None} for s in stretches
        ],
        "speed_known_min": round(min(_measured_seconds(speeds), seconds) / 60, 1),
        "start_lat": points[0][1],
        "start_lng": points[0][2],
        "end_lat": points[-1][1],
        "end_lng": points[-1][2],
    }


def route(points: list[Point], readings: list[Reading], limit: float) -> list[list[Any]]:
    """The line of one trip for a map: rows of t, lat, lng, speed and speeding."""
    points = _clean(points)
    speeds = confirmed(readings)
    stretches = speeding(speeds, limit)
    stamps = {p[0]: p for p in points}
    for stretch in stretches:
        # The stretch begins and ends between two positions.
        for stamp in (stretch["start"], stretch["end"]):
            for a, b in zip(points, points[1:]):
                if a[0] < stamp < b[0]:
                    part = (stamp - a[0]) / (b[0] - a[0])
                    stamps[stamp] = [stamp, a[1] + (b[1] - a[1]) * part, a[2] + (b[2] - a[2]) * part]
    rows = []
    for stamp in sorted(stamps):
        near = min(speeds, key=lambda r: abs(r[0] - stamp), default=None)
        known = near is not None and abs(near[0] - stamp) <= READING_STEP_SECONDS
        rows.append(
            [
                round(stamp),
                round(stamps[stamp][1], 6),
                round(stamps[stamp][2], 6),
                round(near[1]) if known else None,
                any(s["start"] <= stamp <= s["end"] for s in stretches),
            ]
        )
    return rows


class Recorder:
    """Collects one camera's samples and hands back each drive when it is over.

    ``current`` is plain data (it is kept in storage), so a restart in the
    middle of a drive loses nothing.
    """

    def __init__(self, current: dict[str, Any] | None = None, parked: Point | None = None) -> None:
        self.current = current
        self.parked = parked

    def sample(self, stamp: float, lat: float, lng: float, driving: bool) -> dict[str, Any] | None:
        """Take one poll. Returns the drive that this sample shows to be over."""
        point = [stamp, lat, lng]
        over = None
        if self.current:
            last = self.current["points"][-1]
            moved = [last[1], last[2]] != [lat, lng]
            seen = [self.current["seen"], last[1], last[2]]
            if (driving or moved) and goes_on(seen, point):
                if moved:
                    self.current["points"].append(point)
                self.current["seen"] = stamp
                return None
            quiet = stamp - self.current["seen"]
            if not (driving or moved) and quiet <= TRIP_GAP_SECONDS:
                return None
            over, self.current = self._close(), None
        if driving:
            opening = [point]
            if self.parked and 1 < _between(self.parked, point) <= PARKED_JOIN_METERS:
                opening.insert(0, [stamp - 60, self.parked[1], self.parked[2]])
            self.current = {"points": opening, "speeds": [], "seen": stamp}
        else:
            self.parked = point
        return over

    def reading(self, stamp: float, speed: float) -> None:
        """Take one stamped speed; only worth keeping during a drive."""
        if self.current:
            self.current["speeds"].append([round(stamp, 1), round(speed, 1)])

    def _close(self) -> dict[str, Any]:
        drive = self.current
        assert drive is not None
        self.parked = drive["points"][-1]
        return {"points": drive["points"], "speeds": drive["speeds"]}


def merge(
    stored: list[dict[str, Any]], fresh: list[dict[str, Any]], keep_after: float
) -> list[dict[str, Any]]:
    """Put new trips among the stored ones, oldest first; overlaps keep the stored one."""
    result = [t for t in stored if t["end"] >= keep_after]
    for trip in fresh:
        if trip["end"] >= keep_after and not any(
            t["start"] <= trip["end"] and trip["start"] <= t["end"] for t in result
        ):
            result.append(trip)
    return sorted(result, key=lambda trip: trip["start"])


def replay(rows: list[tuple[float, str, Any]]) -> list[tuple[float, float, float, bool]]:
    """Samples, as the polls gave them, from recorded changes.

    ``rows`` are (epoch, "at", (lat, lng)) and (epoch, "state", name). A history
    only has changes, so while the camera drove a sample a minute is filled in.
    """
    samples: list[tuple[float, float, float, bool]] = []
    place: tuple[float, float] | None = None
    state: str | None = None
    previous = 0.0
    for stamp, kind, value in sorted(rows, key=lambda row: row[0]):
        if place and state == "driving":
            tick = previous + 60
            while tick < stamp - 5:
                samples.append((tick, *place, True))
                tick += 60
        if kind == "at":
            place = value
        else:
            state = value
        previous = stamp
        if place and state not in (None, "unavailable", "unknown"):
            samples.append((stamp, *place, state == "driving"))
    if place and state not in (None, "driving", "unavailable", "unknown"):
        # Long since over: lets the last drive be closed.
        samples.append((previous + 3600, *place, False))
    return samples


def totals(trips: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Sum trips up."""
    trips = list(trips)
    top = max(trips, key=lambda t: t["top_speed"], default=None)
    return {
        "trips": len(trips),
        "distance_km": round(sum(t["distance_km"] for t in trips), 1),
        "duration_min": sum(t["duration_min"] for t in trips),
        "top_speed": top["top_speed"] if top else 0,
        "top_speed_measured": bool(top and top["top_speed_measured"]),
        "speeding": sum(t["speeding"] for t in trips),
        "speeding_seconds": sum(t["speeding_seconds"] for t in trips),
        "speed_known_min": round(sum(t["speed_known_min"] for t in trips), 1),
    }
