"""Keeps the trips of every camera.

Nothing here asks the camera for anything: positions come with the regular
poll, and the speed is read from live pictures that arrive for somebody else
(the NVR while driving, a viewer, the parked photo). See ``trips``.
"""
from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_TRIP_SPEED_LIMIT, DEFAULT_TRIP_SPEED_LIMIT, DOMAIN, EVENT_TRIP
from .live import get_stream, keyframe_to_image
from .stamp import read_speed
from .trips import Recorder, build_trip, confirmed, merge, replay, route, totals

if TYPE_CHECKING:
    from .coordinator import DdpaiCoordinator

_LOGGER = logging.getLogger(__name__)

DAY = 86400
KEEP_DAYS = 35
# The live video brings a full picture every second; one in five is plenty.
READ_EVERY_SECONDS = 5
# Older than this, the last speed says nothing about now.
SPEED_FRESH_SECONDS = 60
SAVE_DELAY = 30


class TripLog:
    """Records, stores and sums up the trips."""

    def __init__(self, hass: HomeAssistant, coordinator: DdpaiCoordinator) -> None:
        self._hass = hass
        self._coordinator = coordinator
        entry = coordinator.config_entry
        self.limit: int = int(entry.options.get(CONF_TRIP_SPEED_LIMIT, DEFAULT_TRIP_SPEED_LIMIT))
        self._store: Store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.trips")
        # uuid -> finished drives ({"start", "end", "points", "speeds"}), oldest
        # first. Kept as measured, so another speed limit only judges them again.
        self._drives: dict[str, list[dict[str, Any]]] = {}
        self._trips: dict[str, list[dict[str, Any]]] = {}
        # The cameras whose earlier trips were taken from the history.
        self._filled: set[str] = set()
        self._recorders: dict[str, Recorder] = {}
        self._speeds: dict[str, list[list[float]]] = {}
        self._read_at: dict[str, float] = {}
        self._reading: set[str] = set()
        self._listeners: list[Callable[[], None]] = []
        self._unsubs: list[Callable[[], None]] = []
        self._started = False

    async def async_start(self) -> None:
        """Restore what is stored and start recording."""
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self._drives = stored.get("drives") or {}
            self._filled = set(stored.get("filled") or [])
            current, parked = stored.get("current") or {}, stored.get("parked") or {}
            for uuid in {*current, *parked}:
                self._recorders[uuid] = Recorder(current.get(uuid), parked.get(uuid))
        for uuid in self._drives:
            self._judge(uuid)
        self._started = True
        for uuid in self._coordinator.data or {}:
            stream = get_stream(self._hass, self._coordinator, uuid)

            def _sink(payload: bytes, keyframe: bool, _pts: int, _lens: str, uuid: str = uuid) -> None:
                if keyframe:
                    self._maybe_read(uuid, payload)

            stream.add_sink(_sink)
            self._unsubs.append(lambda stream=stream, sink=_sink: stream.remove_sink(sink))
            if uuid not in self._filled:
                self._coordinator.config_entry.async_create_background_task(
                    self._hass, self._async_backfill(uuid), f"{DOMAIN} trips so far {uuid}"
                )
        self._unsubs.append(self._coordinator.async_add_listener(self._on_update))
        self._notify()  # the sensors are already there, without their trips

    async def async_stop(self) -> None:
        """Stop recording and keep what there is."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs = []
        if self._started:
            await self._store.async_save(self._stored())

    def _stored(self) -> dict[str, Any]:
        return {
            "drives": self._drives,
            "filled": sorted(self._filled),
            "current": {u: r.current for u, r in self._recorders.items() if r.current},
            "parked": {u: r.parked for u, r in self._recorders.items() if r.parked},
        }

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` when a speed was read."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # --- recording ---------------------------------------------------------

    @callback
    def _on_update(self) -> None:
        """Take a sample from each poll."""
        if not self._coordinator.last_update_success:
            return
        now = time.time()
        for uuid, cam in (self._coordinator.data or {}).items():
            position = self._coordinator.position(uuid)
            status = (cam.get("status") or {}).get("status")
            if position is None or status is None:
                continue
            recorder = self._recorders.setdefault(uuid, Recorder())
            busy = recorder.current is not None
            drive = recorder.sample(now, *position, driving=status == 1)
            if drive:
                self._finish(uuid, drive)
            if busy or recorder.current is not None:
                self._store.async_delay_save(self._stored, SAVE_DELAY)

    @callback
    def _finish(self, uuid: str, drive: dict[str, Any]) -> None:
        trip = build_trip(drive["points"], drive["speeds"], self.limit)
        if trip is None:
            return
        # Not from here: this runs while the entities are being updated.
        self._hass.loop.call_soon(self._add, uuid, [drive])
        self._hass.bus.async_fire(EVENT_TRIP, {"device_uuid": uuid, **readable(trip)})

    @callback
    def _add(self, uuid: str, drives: list[dict[str, Any]]) -> None:
        fresh = [{"start": d["points"][0][0], "end": d["points"][-1][0], **d} for d in drives]
        self._drives[uuid] = merge(self._drives.get(uuid) or [], fresh, time.time() - KEEP_DAYS * DAY)
        self._judge(uuid)
        self._store.async_delay_save(self._stored, 2)
        self._notify()

    def _judge(self, uuid: str) -> None:
        trips = (build_trip(d["points"], d["speeds"], self.limit) for d in self._drives[uuid])
        self._trips[uuid] = [trip for trip in trips if trip]

    @callback
    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    # --- speed -------------------------------------------------------------

    @callback
    def _maybe_read(self, uuid: str, keyframe: bytes) -> None:
        now = time.monotonic()
        if uuid in self._reading or now - self._read_at.get(uuid, -1e9) < READ_EVERY_SECONDS:
            return
        self._read_at[uuid] = now
        self._reading.add(uuid)
        self._coordinator.config_entry.async_create_background_task(
            self._hass, self._async_read(uuid, keyframe, time.time()), f"{DOMAIN} speed {uuid}"
        )

    async def _async_read(self, uuid: str, keyframe: bytes, stamp: float) -> None:
        def _work() -> float | None:
            image = keyframe_to_image(keyframe)
            return read_speed(image) if image is not None else None

        try:
            speed = await self._hass.async_add_executor_job(_work)
        except Exception as err:  # noqa: BLE001 - the video goes on without a speed
            _LOGGER.debug("No speed read: %s", err)
            return
        finally:
            self._reading.discard(uuid)
        if speed is None:
            return
        recent = [r for r in self._speeds.get(uuid, []) if stamp - r[0] <= SPEED_FRESH_SECONDS]
        self._speeds[uuid] = [*recent, [stamp, speed]]
        if recorder := self._recorders.get(uuid):
            recorder.reading(stamp, speed)
        self._notify()

    def speed(self, uuid: str) -> float | None:
        """The car's speed now, if a picture of the last minute shows it."""
        now = time.time()
        good = [r for r in confirmed(self._speeds.get(uuid, [])) if now - r[0] <= SPEED_FRESH_SECONDS]
        return good[-1][1] if good else None

    # --- the past ----------------------------------------------------------

    async def _async_backfill(self, uuid: str) -> None:
        """The first time: the drives Home Assistant's own history still has."""
        drives: list[dict[str, Any]] = []
        samples: list[tuple[float, float, float, bool]] = []
        try:
            samples = await self._async_history(uuid)
            if samples:
                recorder = Recorder()
                for sample in samples:
                    if drive := recorder.sample(*sample):
                        drives.append(drive)
                speeds = await self._hass.async_add_executor_job(self._saved_speeds, samples[0][0])
                for drive in drives:
                    start, end = drive["points"][0][0], drive["points"][-1][0]
                    drive["speeds"] = [r for r in speeds if start - 60 <= r[0] <= end + 60]
        except Exception:  # noqa: BLE001 - new trips are recorded all the same
            _LOGGER.exception("The earlier trips could not be worked out; trying again at the next start")
            samples = []
        if not samples:
            # Not marked as done, so the next start looks again.
            _LOGGER.warning("No history of the dashcam's positions was found, so no earlier trips")
            self._trips.setdefault(uuid, [])
            self._notify()
            return
        drives = [d for d in drives if build_trip(d["points"], d["speeds"], self.limit)]
        _LOGGER.info("Found %s earlier trips in the history", len(drives))
        self._filled.add(uuid)
        self._add(uuid, drives)

    async def _async_history(self, uuid: str) -> list[tuple[float, float, float, bool]]:
        if "recorder" not in self._hass.config.components:
            return []
        from homeassistant.components.recorder import get_instance, history

        registry = er.async_get(self._hass)
        tracker = registry.async_get_entity_id("device_tracker", DOMAIN, f"{uuid}_tracker")
        state = registry.async_get_entity_id("sensor", DOMAIN, f"{uuid}_state")
        if not tracker or not state:
            return []
        since = dt_util.utcnow() - timedelta(days=KEEP_DAYS)

        def _load() -> list[list[Any]]:
            return [
                history.state_changes_during_period(self._hass, since, None, entity).get(entity, [])
                for entity in (tracker, state)
            ]

        moves, states = await get_instance(self._hass).async_add_executor_job(_load)
        rows: list[tuple[float, str, Any]] = [
            (s.last_updated_timestamp, "at", (s.attributes["latitude"], s.attributes["longitude"]))
            for s in moves
            if s.attributes.get("latitude") is not None and s.attributes.get("longitude") is not None
        ]
        rows += [(s.last_updated_timestamp, "state", s.state) for s in states]
        return replay(rows)

    def _saved_speeds(self, since: float) -> list[list[float]]:
        """Speeds on the pictures the parked photo option saved while driving."""
        if len(self._coordinator.data or {}) != 1:
            return []  # the file names do not say which camera
        folder = os.path.join(
            self._hass.config.media_dirs.get("local", self._hass.config.path("media")), DOMAIN
        )
        found = []
        try:
            with os.scandir(folder) as files:
                pictures = [(f.stat().st_mtime, f.path) for f in files if f.name.endswith(".jpg")]
        except OSError:
            return []
        for taken, path in sorted(pictures):
            if taken < since:
                continue
            try:
                with open(path, "rb") as picture:
                    speed = read_speed(picture.read())
            except (OSError, ValueError):
                continue
            if speed is not None:
                found.append([round(taken, 1), speed])
        return found

    # --- what there is -----------------------------------------------------

    def known(self, uuid: str) -> bool:
        """Whether the earlier trips were looked for."""
        return uuid in self._trips

    def trips(self, uuid: str) -> list[dict[str, Any]]:
        """The known trips, oldest first."""
        return self._trips.get(uuid) or []

    def since(self, uuid: str, start: datetime) -> list[dict[str, Any]]:
        """The trips that began at or after ``start``."""
        return [trip for trip in self.trips(uuid) if trip["start"] >= start.timestamp()]

    def today(self, uuid: str) -> list[dict[str, Any]]:
        """Today's trips."""
        return self.since(uuid, dt_util.start_of_local_day())

    def week(self, uuid: str) -> list[dict[str, Any]]:
        """This week's trips; the week starts on Sunday."""
        today = dt_util.now().date()
        sunday = today - timedelta(days=(today.weekday() + 1) % 7)
        return self.since(uuid, dt_util.start_of_local_day(sunday))

    def route(self, uuid: str, start: float) -> list[list[Any]] | None:
        """The line of the trip that began at ``start``, or None without such a trip."""
        for drive in self._drives.get(uuid) or []:
            if abs(drive["start"] - start) <= 1:
                return route(drive["points"], drive["speeds"], self.limit)
        return None


def readable(trip: dict[str, Any]) -> dict[str, Any]:
    """A trip with its times as local ISO strings."""

    def _local(stamp: float) -> str:
        return dt_util.as_local(dt_util.utc_from_timestamp(stamp)).isoformat()

    return {
        **trip,
        "start": _local(trip["start"]),
        "end": _local(trip["end"]),
        "speeding_list": [{**s, "start": _local(s["start"])} for s in trip["speeding_list"]],
    }


__all__ = ["TripLog", "readable", "totals"]
