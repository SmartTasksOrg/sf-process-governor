"""Replay the SmartFamily run through the mechanics and print the before/after it would produce.

Run:  python3 -I demo.py
No deps, no governor required — shows the gate, pressure, self-heal, learning and goal metrics
acting on the run's own events."""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
from sf_process import (ProcessGovernor, HostState, SMOKE_FIRST, DEFER, STOP,
                        TelemetryBus, MemorySink, reduce_telemetry, write_package)

# a telemetry bus that labels each goal with its specialized pack (as bigmac will see it)
PACK = {"savant": "council", "moe": "assembler", "skin": "skinpack", "poll": "runtime"}
mem = MemorySink()
bus = TelemetryBus(fleet="sf-fleet", env_class="firecracker", sinks=[mem],
                   resolve=lambda k: {"pack": PACK.get(k, "default")})
pg = ProcessGovernor(telemetry=bus)
pg.healer.executor = lambda action, ctx: "ok"   # demo: the suggested fix is applied and works

# a compressed replay of the run's costly moments: (cmd, env/goal, host, outcome, cost_s)
EVENTS = [
    ("sleep 120",                      "poll",  HostState(cpu_pressure=10), "poll", 120),
    ("agent_eval run_r skin",          "skin",  HostState(cpu_pressure=12), "fail", 600),   # 0/24
    ("diff2stapp moe_assembler",       "moe",   HostState(cpu_pressure=20, mem_pressure=45), "oom", 61),
    ("sfstack savant council",         "savant",HostState(cpu_pressure=80), "timeout", 7200),
    ("agent_eval run_r skin",          "skin",  HostState(cpu_pressure=15), "fail", 600),   # 0/24 again
]

print("=== Replay: what the gate would have decided ===")
for cmd, goal, host, outcome, cost in EVENTS:
    host.proc_pressure = pg.pressure.current(goal)
    d = pg.decide(cmd, env=goal, host=host)
    note = {SMOKE_FIRST: "-> run a 2-episode smoke first (would have caught 0/24 in ~5s not 600s)",
            DEFER: "-> DEFER: host/process pressure too high (avoids the OOM / load-4)",
            STOP: "-> STOP"}.get(d, "-> run")
    print(f"  {cmd:34s} [{d}] {note}")
    # feed the real outcome back so pressure/goals/learning update
    pg.goals.start(goal)
    pg.goals.finish(goal, ok=(outcome not in ("fail", "oom", "timeout")), cost_s=cost)
    if outcome == "oom":     pg.pressure.observe(goal, oom=1)
    elif outcome == "timeout": pg.pressure.observe(goal, timeout=1)
    elif outcome == "fail":  pg.pressure.observe(goal, fail=1)
    elif outcome == "poll":  pg.pressure.observe(goal, poll_seconds=cost)
    if outcome in ("oom", "timeout", "fail"):
        r = pg.healer.heal(f'rc after: {outcome}', context=goal,
                           meta={"cost_s": cost, "pressure": pg.pressure.current(goal)})
        if r["error_class"]:
            print(f"       self-heal: {r['error_class']} -> {r['action'][:70]}")

# the skin evals hammered an llm endpoint that kept returning malformed output
for _ in range(5): pg.observe_event("endpoint_error", {"env": "skin", "endpoint": "llama-skin-7b", "error": 1})
for _ in range(3): pg.observe_event("endpoint_ok", {"env": "skin", "endpoint": "llama-skin-7b"})

m = pg.metrics()
print("\n=== Process pressure (by goal) ===")
print(" ", m["process_pressure"]["by_key"], " global:", m["process_pressure"]["global"])
print("\n=== Goal efficiency ===")
for g, r in m["goals"]["goals"].items():
    print(f"  {g:8s} eff={r['efficiency']:.2f} wasted={r['wasted_fraction']:.2f} "
          f"err_rate={r['error_rate']:.2f} cost={r['cost_s']}s")
print("  fleet:", m["goals"]["fleet"]["efficiency"], "efficiency;",
      "worst waste:", m["goals"]["fleet"]["worst_waste"])
print("\n=== Learning hotspots (where to gate first) ===")
for c, fails, cost in pg.learner.hotspots()[:5]:
    print(f"  {c:12s} failures={fails} cost~{cost}s")
print("\nTTL suggested for 'orchestrate' from history:", pg.learner.calibrate("orchestrate"), "s")

# ---- the bigmac loop: telemetry -> reduce -> updated fleet package ------------
print(f"\n=== Telemetry emitted: {bus.count} envelopes on subjects like ===")
for subj, _ in mem.events[:4]:
    print("  ", subj)
up = reduce_telemetry([e for _, e in mem.events])
print("\n=== bigmac reduced the stream into a fleet package ===")
print("  gate thresholds (env_class/pack):", up.thresholds)
print("  endpoint profiles:", up.endpoint_profiles or "(none in this replay)")
print("  TTL calibrations:", up.calibrations)
print("  merged learnings:", len(up.learnings))
paths = write_package(up, "/tmp/sf_fleet_package")
print("  wrote:", paths)
print("\nShip those two files with the next fleet build; every agent/endpoint/pack picks them up.")
