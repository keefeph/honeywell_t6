"""Unit tests for run/rest cycle statistics (no Home Assistant needed)."""
import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

_path = pathlib.Path(__file__).parents[1] / "custom_components/honeywell_t6/cycle_logic.py"
_spec = importlib.util.spec_from_file_location("t6_cycle_under_test", _path)
c = importlib.util.module_from_spec(_spec)
sys.modules["t6_cycle_under_test"] = c
_spec.loader.exec_module(c)

TZ = ZoneInfo("America/Detroit")


def t(h, m=0, day=27):
    return datetime(2026, 11, day, h, m, tzinfo=TZ)


def test_is_on():
    assert c.is_on("heating") and c.is_on("cooling") and c.is_on("preheating")
    assert c.is_on("idle") is False and c.is_on("fan") is False and c.is_on("off") is False
    assert c.is_on(None) is None


def test_runs_rests_and_averages():
    s = c.CycleStats()
    s.observe(False, t(8, 0))                  # first observation: idle, start unknown
    s.observe(True, t(8, 20), "heating")       # run 1 starts; rest start unknown -> not reported
    assert s.last_rest is None and s.cycles == 1
    s.observe(False, t(8, 32))                 # run 1: 12 min
    assert s.last_run == 12 * 60 and s.last_run_action == "heating"
    s.observe(True, t(9, 10), "heating")       # rest: 38 min
    assert s.last_rest == 38 * 60 and s.cycles == 2
    s.observe(False, t(9, 28))                 # run 2: 18 min
    assert s.avg_run == 15 * 60 and s.avg_rest == 38 * 60
    assert s.run_today(t(10, 0)) == 30 * 60
    assert s.rest_today(t(10, 0)) == (20 + 38 + 32) * 60


def test_running_now_counts_live():
    s = c.CycleStats()
    s.observe(False, t(7, 0))
    s.observe(True, t(7, 30), "cooling")
    assert s.run_today(t(7, 45)) == 15 * 60
    assert s.current_length(t(7, 45)) == 15 * 60


def test_same_state_is_not_a_switch():
    s = c.CycleStats()
    s.observe(True, t(6, 0), "preheating")
    assert not s.observe(True, t(6, 5), "heating")
    assert s.action == "heating"


def test_midnight_split_and_reset():
    s = c.CycleStats()
    s.observe(False, t(23, 0, 26))
    s.observe(True, t(23, 40, 26), "heating")  # run spans midnight
    s.observe(False, t(0, 10, 27))
    # new day: only the 10 min after midnight count today, full 30 min is the last run
    assert s.day == t(0, 10).date()
    assert s.run_today(t(0, 10)) == 10 * 60
    assert s.last_run == 30 * 60 and s.run_n == 1
    assert s.cycles == 0                       # the run started yesterday


def test_rollover_without_events():
    s = c.CycleStats()
    s.observe(False, t(20, 0, 26))
    s.observe(True, t(21, 0, 26), "heating")
    s.observe(False, t(21, 20, 26))
    assert s.cycles == 1
    s.roll_day(t(0, 1))
    assert s.cycles == 0 and s.run_today(t(0, 1)) == 0
    assert s.rest_today(t(0, 1)) == 60         # idle since 21:20, 1 min after midnight


def test_unknown_ignored_and_roundtrip():
    s = c.CycleStats()
    s.observe(None, t(5))
    assert s.on is None
    s.observe(False, t(6)); s.observe(True, t(6, 30), "heating"); s.observe(False, t(6, 45))
    d = s.to_dict()
    r = c.CycleStats.from_dict(d, datetime.fromisoformat)
    assert r.last_run == s.last_run and r.since == s.since and r.day == s.day
    assert r.on is False and r.since_known is True and r.cycles == 1
    assert r.run_today(t(7)) == 15 * 60
    assert isinstance(d["since"], str)
    assert (r.since - s.since) == timedelta(0)
