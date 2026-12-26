"""Command-line entry for sf-process-governor.

    sf-process-governor version     print the version
    sf-process-governor selftest    build a governor, emit telemetry, reduce it, assert the loop
    sf-process-governor demo        replay the reference run through the mechanics
"""
from __future__ import annotations
import sys

from . import __version__


def _selftest() -> int:
    from . import (ProcessGovernor, HostState, TelemetryBus, MemorySink,
                   reduce_telemetry, RUN)
    mem = MemorySink()
    bus = TelemetryBus(fleet="selftest", env_class="firecracker", sinks=[mem],
                       resolve=lambda k: {"pack": "council"})
    pg = ProcessGovernor(telemetry=bus)
    pg.healer.executor = lambda action, ctx: "ok"

    cmd = "agent_eval run skin"
    base = pg.decide(cmd, env="g1", host=HostState(cpu_pressure=5), pack="council")

    # sustained failures climb process-pressure; the gate must escalate off RUN and emit telemetry
    escalated = False
    for _ in range(8):
        pg.pressure.observe("g1", fail=1)
        pg.goals.start("g1"); pg.goals.finish("g1", ok=False, cost_s=600)
        pg.healer.heal("rc after: fail", context="g1",
                       meta={"cost_s": 600, "pressure": pg.pressure.current("g1")})
        if pg.decide(cmd, env="g1", host=HostState(cpu_pressure=20), pack="council") != RUN:
            escalated = True
    assert escalated, "gate never escalated off RUN under sustained failure"
    assert mem.events, "no telemetry emitted"

    update = reduce_telemetry([e for _, e in mem.events])
    kinds = {e.get("kind") for _, e in mem.events}
    assert update is not None, "aggregator returned nothing"
    print(f"selftest OK: baseline verdict={base}; {len(mem.events)} envelopes "
          f"({', '.join(sorted(kinds))}); gate escalated; bigmac reduced -> "
          f"{update.summary()['stats'] or 'thresholds ' + str(len(update.thresholds))}")
    return 0


def _demo() -> int:
    import os
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    demo = os.path.join(here, "demo.py")
    if not os.path.exists(demo):
        print("demo.py not found next to the package", file=sys.stderr)
        return 1
    import runpy
    runpy.run_path(demo, run_name="__main__")
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "version"
    if cmd in ("version", "--version", "-V"):
        print(f"sf-process-governor {__version__}")
        return 0
    if cmd in ("selftest", "--selftest"):
        return _selftest()
    if cmd in ("demo", "--demo"):
        return _demo()
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
