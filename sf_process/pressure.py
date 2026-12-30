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
    "power_over": 0.40,     # power draw exceeded its cap (ratio-1, clamped)
    "thermal_over": 0.50,   # temperature exceeded its ceiling (ratio-1, clamped) — physical risk
}
DECAY = 0.12                # fraction shed per tick


@dataclass
class PressureGenerator:
    """Per-key (e.g. env_id or goal_id) process pressure, plus a global."""
    _p: dict = field(default_factory=dict)
    history: list = field(default_factory=list)
    on_observe: object = None          # optional callable(key, value, signals) for telemetry

    def observe(self, key: str, *, error=0, retry=0, fail=0, oom=0, timeout=0,
                poll_seconds=0.0, resource_ratio=0.0, stall_seconds=0.0,
                power_ratio=0.0, thermal_ratio=0.0):
        # power_ratio / thermal_ratio are host-measured draw/temperature over the cap/ceiling
        # (1.0 = at the limit). They let physical load raise process-pressure so the fleet
        # defers or quarantines work before the hardware trips its own thermal/power shutdown.
        sig = dict(error=error, retry=retry, fail=fail, oom=oom, timeout=timeout,
                   poll_seconds=poll_seconds, resource_ratio=resource_ratio, stall_seconds=stall_seconds,
                   power_ratio=power_ratio, thermal_ratio=thermal_ratio)
        add = (W["error"] * error + W["retry"] * retry + W["fail"] * fail
               + W["oom"] * oom + W["timeout"] * timeout
               + W["poll_minute"] * (poll_seconds / 60.0)
               + W["resource_over"] * max(0.0, resource_ratio - 1.0)
               + W["stall_minute"] * (stall_seconds / 60.0)
               + W["power_over"] * max(0.0, power_ratio - 1.0)
               + W["thermal_over"] * max(0.0, thermal_ratio - 1.0))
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


def physical_ratios(power_cap_w: float | None = None, thermal_ceiling_c: float = 90.0):
    """Host-measured (power_ratio, thermal_ratio) for observe(), each = reading / limit.

    Best-effort and dependency-free: reads an hwmon instantaneous power sensor (µW) and the
    kernel thermal zones (m°C), and a GPU via NVML if pynvml is importable. On a host without
    these it returns (0.0, 0.0), so the physical signal simply contributes nothing. This is a
    reference reader; a deployment can pass its own ratios to observe() instead."""
    import glob

    def _read_int(path):
        try:
            with open(path) as f:
                return int(f.read().strip())
        except (OSError, ValueError):
            return None

    power_w = 0.0
    for p in glob.glob("/sys/class/hwmon/hwmon*/power1_input"):
        uw = _read_int(p)
        if uw is not None:
            power_w = max(power_w, uw / 1_000_000.0)
    temp_c = 0.0
    for p in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        m = _read_int(p)
        if m is not None:
            temp_c = max(temp_c, m / 1000.0)
    try:  # optional GPU
        import pynvml
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        power_w = max(power_w, pynvml.nvmlDeviceGetPowerUsage(h) / 1000.0)
        temp_c = max(temp_c, float(pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)))
    except Exception:
        pass

    power_ratio = (power_w / power_cap_w) if power_cap_w else 0.0
    thermal_ratio = (temp_c / thermal_ceiling_c) if thermal_ceiling_c else 0.0
    return round(power_ratio, 4), round(thermal_ratio, 4)
