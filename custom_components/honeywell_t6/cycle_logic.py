"""Equipment run/rest cycle statistics (no Home Assistant imports).

"On" means the thermostat reports that the furnace / AC is actually running
(heating, cooling, preheating or defrosting). Every on->off switch ends a
*run*; every off->on switch ends a *rest*.

Daily totals reset at local midnight. A run or rest that spans midnight is
split: the part after midnight counts toward the new day. Durations of a
period whose start was not observed (e.g. right after a restart without saved
state) are not reported as "last run/rest" or used in averages, but the time
is still counted in the daily totals.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time
from typing import Any

ON_ACTIONS = frozenset({"heating", "cooling", "preheating", "defrosting"})


def is_on(hvac_action: str | None) -> bool | None:
    """Map a climate hvac_action to on/off; None if unknown."""
    if hvac_action in (None, "", "unknown", "unavailable"):
        return None
    return hvac_action in ON_ACTIONS


@dataclass
class CycleStats:
    on: bool | None = None
    since: datetime | None = None
    since_known: bool = False          # was the start of the current period observed?
    action: str | None = None          # heating / cooling of the current run
    last_run: float | None = None      # seconds
    last_run_end: datetime | None = None
    last_run_action: str | None = None
    last_rest: float | None = None     # seconds
    last_rest_end: datetime | None = None
    day: date | None = None
    run_closed: float = 0.0            # seconds of finished periods counted today
    rest_closed: float = 0.0
    cycles: int = 0                    # runs started today
    run_sum: float = 0.0               # full lengths of runs that ended today
    run_n: int = 0
    rest_sum: float = 0.0
    rest_n: int = 0

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _midnight(now: datetime) -> datetime:
        return datetime.combine(now.date(), time(0), tzinfo=now.tzinfo)

    def _today_part(self, start: datetime, end: datetime) -> float:
        start = max(start, self._midnight(end))
        return max(0.0, (end - start).total_seconds())

    def roll_day(self, now: datetime) -> bool:
        """Reset daily counters when the date changes. Returns True if reset."""
        if self.day == now.date():
            return False
        self.day = now.date()
        self.run_closed = self.rest_closed = 0.0
        self.cycles = 0
        self.run_sum = self.rest_sum = 0.0
        self.run_n = self.rest_n = 0
        return True

    # ------------------------------------------------------------ updates
    def observe(self, on: bool | None, now: datetime, action: str | None = None) -> bool:
        """Feed the current equipment state. Returns True if a switch happened."""
        self.roll_day(now)
        if on is None:
            return False
        if self.on is None:  # first observation
            self.on, self.since, self.since_known = on, now, False
            self.action = action if on else None
            return True
        if on == self.on:
            if on and action and action != self.action:
                self.action = action  # e.g. preheating -> heating
            return False
        assert self.since is not None
        length = (now - self.since).total_seconds()
        today = self._today_part(self.since, now)
        if self.on:  # a run just ended
            self.run_closed += today
            if self.since_known:
                self.last_run, self.last_run_end = length, now
                self.last_run_action = self.action
                self.run_sum += length
                self.run_n += 1
        else:        # a rest just ended -> new run
            self.rest_closed += today
            self.cycles += 1
            if self.since_known:
                self.last_rest, self.last_rest_end = length, now
                self.rest_sum += length
                self.rest_n += 1
        self.on, self.since, self.since_known = on, now, True
        self.action = action if on else None
        return True

    # ------------------------------------------------------------ queries
    def run_today(self, now: datetime) -> float:
        extra = self._today_part(self.since, now) if self.on and self.since else 0.0
        return self.run_closed + extra

    def rest_today(self, now: datetime) -> float:
        extra = self._today_part(self.since, now) if self.on is False and self.since else 0.0
        return self.rest_closed + extra

    def current_length(self, now: datetime) -> float | None:
        if self.since is None:
            return None
        return (now - self.since).total_seconds()

    @property
    def avg_run(self) -> float | None:
        return self.run_sum / self.run_n if self.run_n else None

    @property
    def avg_rest(self) -> float | None:
        return self.rest_sum / self.rest_n if self.rest_n else None

    # ------------------------------------------------------------ persistence
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, datetime | date):
                d[k] = v.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any], parse_dt) -> CycleStats:
        s = cls()
        for k in ("on", "since_known", "action", "last_run", "last_run_action", "last_rest",
                  "run_closed", "rest_closed", "cycles", "run_sum", "run_n", "rest_sum", "rest_n"):
            if k in d and d[k] is not None:
                setattr(s, k, d[k])
        for k in ("since", "last_run_end", "last_rest_end"):
            if d.get(k):
                setattr(s, k, parse_dt(d[k]))
        if d.get("day"):
            s.day = date.fromisoformat(d["day"])
        return s
