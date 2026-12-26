"""Pressure-metric generation: turn PROCESS telemetry into a scalar pressure 0..1.

The host governor reads hardware pressure (PSI, cgroups). This adds a second, orthogonal signal
derived from how the *work* is going — errors, retries, time spent polling, resource peaks against
budget, and time since the last real progress. Rising process-pressure lets the fleet defer or
quarantine work that is failing or spinning, before it also exhausts the host.

It is bounded [0,1] and decays each tick, so a transient blip fades but a sustained problem climbs
past the limit and trips the gate (mechanics.decide reads host.proc_pressure)."""
from __future__ import annotations
from dataclasses import dataclass, field


# weights: how much each signal adds to pressure (per event / per unit)
W = {
    "error": 0.30,          # a hard error
    "retry": 0.15,          # a retry / re-apply
    "fail": 0.20,           # a failing outcome (e.g. 0/24)
    "oom": 0.50,            # an OOM is a strong signal
    "timeout": 0.45,
    "poll_minute": 0.04,    # per minute spent polling (busy-wait)
    "resource_over": 0.40,  # resource peak exceeded its budget (ratio-1, clamped)
    "stall_minute": 0.03,   # per minute since last progress
}
DECAY = 0.12                # fraction shed per tick


@dataclass
class PressureGenerator:
    """Per-key (e.g. env_id or goal_id) process pressure, plus a global."""
    _p: dict = field(default_factory=dict)
    history: list = field(default_factory=list)
    on_observe: object = None          # optional callable(key, value, signals) for telemetry

    def observe(self, key: str, *, error=0, retry=0, fail=0, oom=0, timeout=0,
                poll_seconds=0.0, resource_ratio=0.0, stall_seconds=0.0):
        sig = dict(error=error, retry=retry, fail=fail, oom=oom, timeout=timeout,
                   poll_seconds=poll_seconds, resource_ratio=resource_ratio, stall_seconds=stall_seconds)
        add = (W["error"] * error + W["retry"] * retry + W["fail"] * fail
               + W["oom"] * oom + W["timeout"] * timeout
               + W["poll_minute"] * (poll_seconds / 60.0)
               + W["resource_over"] * max(0.0, resource_ratio - 1.0)
               + W["stall_minute"] * (stall_seconds / 60.0))
        self._p[key] = min(1.0, self._p.get(key, 0.0) + add)
        self.history.append((key, round(add, 4), round(self._p[key], 4)))
        if self.on_observe:
            self.on_observe(key, self._p[key], {k: v for k, v in sig.items() if v})
        return self._p[key]

    def tick(self):
        """Call periodically: pressure dissipates when nothing bad is happening."""
        for k in list(self._p):
            self._p[k] = max(0.0, self._p[k] * (1 - DECAY))
            if self._p[k] < 1e-3:
                del self._p[k]

    def current(self, key: str | None = None) -> float:
        if key is not None:
            return round(self._p.get(key, 0.0), 4)
        return round(max(self._p.values(), default=0.0), 4)   # global = worst key

    def report(self) -> dict:
        return {"by_key": {k: round(v, 3) for k, v in self._p.items()},
                "global": self.current(), "events": len(self.history)}
