"""End-to-end cycle statistics: simulated T6 heating cycles with a moving clock."""
from __future__ import annotations

from datetime import datetime

from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.helpers import entity_registry as er

from .test_integration import (  # noqa: F401 - fixtures
    auto_enable_custom_integrations,
    call,
    setup,
    wrapper_id,
)
from .test_schedule_integration import TZ, noon  # noqa: F401 - fixture


def sensor(hass, entry, key):
    reg = er.async_get(hass)
    ent = next(
        e for e in er.async_entries_for_config_entry(reg, entry.entry_id)
        if e.unique_id == f"{entry.entry_id}_{key}"
    )
    return hass.states.get(ent.entity_id)


async def at(hass, freezer, h, m, day=13):
    when = datetime(2026, 11, day, h, m, tzinfo=TZ)
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


async def test_cycle_sensors_track_runs_and_rests(hass, noon, setup):
    fake, entry = setup.fake, setup.entry
    wid = wrapper_id(hass)
    await call(hass, "set_temperature", entity_id=wid, target_temp_low=67, target_temp_high=71,
               hvac_mode="heat")                                  # 12:00 room 66 -> heating
    assert hass.states.get("climate.fake_t6").attributes["hvac_action"] == "heating"
    assert sensor(hass, entry, "cycles_today").state == "1"
    assert sensor(hass, entry, "last_run").state == "unknown"     # nothing finished yet

    await at(hass, noon, 12, 5)                                   # live run time
    rt = sensor(hass, entry, "run_time_today")
    assert float(rt.state) == 5.0 and rt.attributes["running"] is True
    assert rt.attributes["mode"] == "heating"

    await at(hass, noon, 12, 12)
    fake.set_room(71)                                             # high reached -> rest
    await hass.async_block_till_done()
    assert float(sensor(hass, entry, "last_run").state) == 12.0
    assert sensor(hass, entry, "last_run").attributes["mode"] == "heating"

    await at(hass, noon, 12, 42)
    fake.set_room(67)                                             # low reached -> run 2
    await hass.async_block_till_done()
    assert float(sensor(hass, entry, "last_rest").state) == 30.0
    assert sensor(hass, entry, "cycles_today").state == "2"

    await at(hass, noon, 12, 58)
    fake.set_room(71)                                             # run 2: 16 min
    await hass.async_block_till_done()
    assert float(sensor(hass, entry, "last_run").state) == 16.0
    assert float(sensor(hass, entry, "avg_run_today").state) == 14.0
    assert float(sensor(hass, entry, "avg_rest_today").state) == 30.0
    assert float(sensor(hass, entry, "run_time_today").state) == 28.0

    a = hass.states.get(wid).attributes                           # summary for the card
    assert (a["last_run_minutes"], a["last_rest_minutes"], a["cycles_today"]) == (16.0, 30.0, 2)

    # statistics survive a reload
    await at(hass, noon, 13, 5)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert float(sensor(hass, entry, "last_run").state) == 16.0
    assert sensor(hass, entry, "cycles_today").state == "2"

    # midnight: daily counters reset, last durations kept
    await at(hass, noon, 0, 1, day=14)
    assert sensor(hass, entry, "cycles_today").state == "0"
    assert float(sensor(hass, entry, "run_time_today").state) == 0.0
    assert sensor(hass, entry, "avg_run_today").state == "unknown"
    assert float(sensor(hass, entry, "last_run").state) == 16.0


async def test_cycle_sensor_metadata(hass, noon, setup):
    rt = sensor(hass, setup.entry, "run_time_today")
    assert rt.attributes["state_class"] == "total_increasing"
    assert rt.attributes["unit_of_measurement"] == "min"
    assert rt.attributes["device_class"] == "duration"
    lr = sensor(hass, setup.entry, "last_run")
    assert lr.attributes["state_class"] == "measurement"
    assert lr.attributes["friendly_name"].endswith("Last run duration")
