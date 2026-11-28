"""Hysteresis phase sensor and equipment run/rest cycle statistics."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import T6ConfigEntry
from .const import ATTR_CYCLES, ATTR_STATUS, SIGNAL_STATE
from .cycle_logic import CycleStats
from .entity_param import attach_to_device


async def async_setup_entry(
    hass: HomeAssistant, entry: T6ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    entities: list[SensorEntity] = [T6PhaseSensor(entry)]
    entities += [T6CycleSensor(entry, d) for d in CYCLE_SENSORS]
    async_add_entities(entities)


class T6PhaseSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "phase"
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["off", "running", "resting", "override"]
    _attr_icon = "mdi:sine-wave"

    def __init__(self, entry: T6ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_phase"
        attach_to_device(self, entry.runtime_data.bridge.hass, entry)
        self._attr_native_value = None
        self._attr_extra_state_attributes = {}

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, SIGNAL_STATE.format(self._entry.entry_id), self._update
            )
        )

    @callback
    def _update(self, phase: str, status: str, cycles: int) -> None:
        self._attr_native_value = phase
        self._attr_extra_state_attributes = {ATTR_STATUS: status, ATTR_CYCLES: cycles}
        self.async_write_ha_state()


# ------------------------------------------------------------- cycle sensors
def _min(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds / 60, 1)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


@dataclass(frozen=True, kw_only=True)
class CycleSensorDescription(SensorEntityDescription):
    value: Callable[[CycleStats, datetime], float | int | None]
    attrs: Callable[[CycleStats, datetime], dict[str, Any]] | None = None
    live: bool = False  # changes every minute (not only when the equipment switches)


_DURATION = {
    "device_class": SensorDeviceClass.DURATION,
    "native_unit_of_measurement": UnitOfTime.MINUTES,
    "suggested_display_precision": 0,
}

CYCLE_SENSORS: tuple[CycleSensorDescription, ...] = (
    CycleSensorDescription(
        key="last_run",
        translation_key="last_run",
        icon="mdi:fire-circle",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda s, now: _min(s.last_run),
        attrs=lambda s, now: {"ended": _iso(s.last_run_end), "mode": s.last_run_action},
        **_DURATION,
    ),
    CycleSensorDescription(
        key="last_rest",
        translation_key="last_rest",
        icon="mdi:pause-circle-outline",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda s, now: _min(s.last_rest),
        attrs=lambda s, now: {"ended": _iso(s.last_rest_end)},
        **_DURATION,
    ),
    CycleSensorDescription(
        key="run_time_today",
        translation_key="run_time_today",
        icon="mdi:timer-outline",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value=lambda s, now: _min(s.run_today(now)),
        attrs=lambda s, now: {
            "running": bool(s.on),
            "mode": s.action,
            "current_period_minutes": _min(s.current_length(now)),
            "since": _iso(s.since),
            "rest_time_today_minutes": _min(s.rest_today(now)),
        },
        live=True,
        **_DURATION,
    ),
    CycleSensorDescription(
        key="cycles_today",
        translation_key="cycles_today",
        icon="mdi:counter",
        state_class=SensorStateClass.TOTAL_INCREASING,
        value=lambda s, now: s.cycles,
        live=True,  # resets at midnight
    ),
    CycleSensorDescription(
        key="avg_run_today",
        translation_key="avg_run_today",
        icon="mdi:chart-bell-curve",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda s, now: _min(s.avg_run),
        live=True,  # resets at midnight
        **_DURATION,
    ),
    CycleSensorDescription(
        key="avg_rest_today",
        translation_key="avg_rest_today",
        icon="mdi:chart-bell-curve-cumulative",
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda s, now: _min(s.avg_rest),
        live=True,
        **_DURATION,
    ),
)


class T6CycleSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    entity_description: CycleSensorDescription

    def __init__(self, entry: T6ConfigEntry, description: CycleSensorDescription) -> None:
        self.entity_description = description
        self._tracker = entry.runtime_data.cycles
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        attach_to_device(self, entry.runtime_data.bridge.hass, entry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._tracker.add_listener(self._changed))

    @callback
    def _changed(self, switched: bool) -> None:
        if switched or self.entity_description.live:
            self.async_write_ha_state()

    @property
    def native_value(self) -> float | int | None:
        return self.entity_description.value(self._tracker.stats, dt_util.now())

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        fn = self.entity_description.attrs
        return fn(self._tracker.stats, dt_util.now()) if fn else None
