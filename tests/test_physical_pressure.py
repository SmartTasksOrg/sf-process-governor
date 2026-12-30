"""Physical-load pressure: power/thermal over cap/ceiling raise process-pressure, so the
fleet can defer or quarantine before the hardware trips its own thermal/power shutdown.

Run: python tests/test_physical_pressure.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sf_process import PressureGenerator
from sf_process.pressure import physical_ratios

P = F = 0
def check(name, ok):
    global P, F
    P += ok; F += (not ok)
    print(("  PASS " if ok else "  FAIL ") + name)


# within limits -> no physical pressure
pg = PressureGenerator()
pg.observe("env1", power_ratio=0.8, thermal_ratio=0.7)
check("under cap/ceiling adds nothing", pg.current("env1") == 0.0)

# over the thermal ceiling -> pressure rises
pg = PressureGenerator()
v = pg.observe("env2", thermal_ratio=1.4)      # 40% over the ceiling
check("over thermal ceiling raises pressure", v > 0.0)

# over the power cap -> pressure rises, and a sustained overage climbs toward the limit
pg = PressureGenerator()
pg.observe("env3", power_ratio=1.5)
first = pg.current("env3")
pg.observe("env3", power_ratio=1.5)
check("sustained power overage climbs", pg.current("env3") > first)

# physical overage composes with the existing process signals (e.g. an OOM)
pg = PressureGenerator()
only_oom = PressureGenerator(); only_oom.observe("k", oom=1)
pg.observe("k", oom=1, thermal_ratio=1.3)
check("thermal overage adds on top of process signals",
      pg.current("k") > only_oom.current("k"))

# the host reader degrades to (0,0) where sensors / caps are absent (no crash)
pr, tr = physical_ratios(power_cap_w=None, thermal_ceiling_c=90.0)
check("reader returns numbers and never crashes", isinstance(pr, float) and isinstance(tr, float))
check("no power cap -> power_ratio 0.0", pr == 0.0)

if __name__ == "__main__":
    print(f"\n{P} passed, {F} failed")
    sys.exit(1 if F else 0)
