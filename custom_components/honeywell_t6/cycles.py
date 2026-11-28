"""Feeds the T6's operating state into CycleStats, persists it, notifies sensors."""
from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import logging

from homeassistant.components.climate import ATTR_HVAC_ACTION
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .cycle_logic import CycleStats, is_on

_LOGGER = logging.getLogger(__name__)
TICK = timedelta(minutes=1)


class CycleTracker:
    """Watches the source climate's hvac_action (the T6's operating state)."""

    def __init__(self, hass: HomeAssistant, entry_id: str, source: str) -> None:
        self.hass = hass
        self.source = source
        self.stats = CycleStats()
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.cycles.{entry_id}")
        self._listeners: list[Callable[[bool], None]] = []

    async def async_load(self) -> None:
        data = await self._store.async_load()
        if data:
            try:
                self.stats = CycleStats.from_dict(data, dt_util.parse_datetime)
            except (ValueError, TypeError, KeyError):
                _LOGGER.warning("Discarding unreadable cycle statistics")

    @callback
    def async_start(self) -> Callable[[], None]:
        """Start tracking; returns a function that stops it."""
        unsubs = [
            async_track_state_change_event(self.hass, [self.source], self._on_source),
            async_track_time_interval(self.hass, self._on_tick, TICK),
        ]
        self._observe_current()

        def _stop() -> None:
            for u in unsubs:
                u()
            self._save_now()

        return _stop

    @callback
    def add_listener(self, cb: Callable[[bool], None]) -> Callable[[], None]:
        """cb(switched) – switched is True when the equipment turned on/off."""
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb)

    @callback
    def _notify(self, switched: bool) -> None:
        for cb in list(self._listeners):
            cb(switched)

    @callback
    def _observe_current(self) -> None:
        st = self.hass.states.get(self.source)
        action = st.attributes.get(ATTR_HVAC_ACTION) if st else None
        if self.stats.observe(is_on(action), dt_util.now(), action):
            self._save()
            self._notify(True)

    @callback
    def _on_source(self, _event: Event[EventStateChangedData]) -> None:
        self._observe_current()

    @callback
    def _on_tick(self, _now) -> None:
        if self.stats.roll_day(dt_util.now()):
            self._save()
        self._notify(False)

    @callback
    def _save(self) -> None:
        self._store.async_delay_save(self.stats.to_dict, 5)

    @callback
    def _save_now(self) -> None:
        self.hass.async_create_task(self._store.async_save(self.stats.to_dict()))
