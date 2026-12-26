"""Self-tests: replay the run's failure classes and prove each mechanic does the right thing."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sf_process import (classify, decide, classify_error, recover, HostState,
                        RUN, SMOKE_FIRST, DEFER, STOP,
                        PressureGenerator, GoalMetrics, seeded, SelfHealer, ProcessGovernor)

P = F = 0
def check(name, ok):
    global P, F
    P += ok; F += (not ok)
    print(("  PASS " if ok else "  FAIL ") + name)

# --- classification -----------------------------------------------------------
check("sleep -> poll", classify("sleep 60")["category"] == "poll")
check("eval is heavy", classify("agent_eval run_r")["heavy"])
check("inspect is cheap", classify("tail -n 50 x.log")["cost"] <= 1)

# --- the gate ------------------------------------------------------------------
calm = HostState(cpu_pressure=5, mem_pressure=5)
busy = HostState(cpu_pressure=80, mem_pressure=50)
check("heavy defers under host pressure", decide("agent_eval", busy) == DEFER)
check("heavy wants smoke first", decide("agent_eval run_r", calm) == SMOKE_FIRST)
check("heavy stops on failed smoke", decide("agent_eval run_r", calm, smoke_result="fail") == STOP)
check("heavy runs after passing smoke", decide("agent_eval run_r", calm, smoke_result="pass") == RUN)
check("cheap inspect runs", decide("tail x.log", calm) == RUN)
check("process pressure alone defers", decide("llama-server", HostState(proc_pressure=0.9)) == DEFER)

# --- error typing + recovery ---------------------------------------------------
check("rc137 -> oom", classify_error('{"rc": 137} lack of memory') == "oom")
check("rc124 -> timeout", classify_error("timeout after 7200s") == "timeout")
check("anchor fail typed", classify_error("cannot make a unique anchor") == "anchor_fail")
check("oom recovery mentions tier", "tier" in recover("oom"))

# --- pressure generation -------------------------------------------------------
pg = PressureGenerator()
pg.observe("e1", oom=1)
check("oom raises pressure past gate", pg.current("e1") > 0.4)
hi = pg.current("e1")
for _ in range(20): pg.tick()
check("pressure decays when calm", pg.current("e1") < hi)
pg.observe("e2", poll_seconds=3600)         # the run's 1h+ of polling
check("long polling registers pressure", pg.current("e2") > 0.5)

# --- goal metrics --------------------------------------------------------------
gm = GoalMetrics()
gm.start("skin_eval"); gm.finish("skin_eval", ok=False, cost_s=600)   # the 0/24 waste
gm.start("skin_eval"); gm.finish("skin_eval", ok=True, cost_s=120, score=0.9)
r = gm.goal_report("skin_eval")
check("goal tracks waste", r["wasted_fraction"] > 0.6)
check("goal efficiency < 1 when wasteful", r["efficiency"] < 0.5)
check("fleet names worst-waste goal", gm.report()["fleet"]["worst_waste"][0][0] == "skin_eval")

# --- learning (seeded from the run) --------------------------------------------
L = seeded()
check("learner seeded from logs", len(L.log) >= 8)
check("suggests the proven oom fix", "router" in L.suggest("oom", "moe_assembler").lower()
                                      or "lazy" in L.suggest("oom", "moe_assembler").lower())
check("calibrates a TTL from history", (L.calibrate("orchestrate") or 0) > 0)
check("hotspots rank by failures", isinstance(L.hotspots(), list) and len(L.hotspots()) > 0)

# learning persists
tmp = "/tmp/_sf_learn.jsonl"
if os.path.exists(tmp): os.remove(tmp)
L2 = seeded(path=tmp); L2.record(error_class="oom", context="x", action="try Z", outcome="ok")
L3 = seeded(path=tmp)
check("learning persists across restart", any(r.get("action") == "try Z" for r in L3.log))

# --- self-heal ----------------------------------------------------------------
heal = SelfHealer(learner=L)
res = heal.heal('subprocess {"rc": 137} lack of memory', context="moe_assembler")
check("healer classifies + plans an action", res["error_class"] == "oom" and bool(res["action"]))

# --- end-to-end plugin --------------------------------------------------------
class FakeReg:
    def __init__(s): s.h = {}
    def on_admit(s, f): s.h["admit"] = f
    def add_pressure(s, f): s.h["press"] = f
    def on_lifecycle(s, f): s.h["life"] = f
    def on_event(s, f): s.h["evt"] = f

from sf_process import register
reg = FakeReg(); pgv = register(reg)
check("plugin registers 4 hooks", len(reg.h) == 4)
# drive an OOM through the event hook; pressure should rise and then the gate should defer
for _ in range(3): reg.h["evt"]("deny", {"env": "v1"})
reg.h["evt"]("quarantine", {"env": "v1", "oom": 1})
admit = reg.h["admit"]("p", "d", "v1", {"cmd": "agent_eval run_r"})
check("admission blocked after repeated failure", admit is not None)
check("metrics surface pressure+goals+hotspots",
      set(["process_pressure", "goals", "hotspots"]).issubset(pgv.metrics().keys()))

# --- telemetry: emit -> reduce -> package -> load back (the bigmac loop) -------
from sf_process import (TelemetryBus, MemorySink, FileSink, build_bus, HAVE_NATS,
                        reduce_telemetry, read_jsonl, write_package, ProcessGovernor as PG2)
from sf_process.telemetry import subject, envelope

check("subject is wildcard-safe", subject("sf.tel", "learning", "fire cracker", "coun.cil", "a*b")
      == "sf.tel.learning.fire-cracker.coun-cil.a-b")

mem = MemorySink()
bus = TelemetryBus(fleet="f1", env_class="firecracker", sinks=[mem],
                   resolve=lambda k: {"pack": "council" if k == "savant" else "skinpack"})
gov = PG2(telemetry=bus)
# drive a few failing goals + heals + learnings through, tagged by pack
for i in range(4):
    gov.goals.start("savant"); gov.goals.finish("savant", ok=False, cost_s=7200)
    gov.pressure.observe("savant", timeout=1)
    gov.healer.heal("timeout after 7200s", context="savant", meta={"pressure": gov.pressure.current("savant")})
gov.observe_event("endpoint_error", {"env": "savant", "endpoint": "llama-7b", "error": 1})
gov.observe_event("endpoint_ok", {"env": "savant", "endpoint": "llama-7b"})
check("telemetry emitted to sink", len(mem.events) > 0)
check("every envelope carries pack+kind+env_class",
      all({"pack", "kind", "env_class", "ts"} <= set(e[1]) for e in mem.events))
kinds = {e[1]["kind"] for e in mem.events}
check("emitted multiple kinds (goal/heal/pressure/endpoint)",
      {"goal", "heal", "pressure", "endpoint"} <= kinds)

# bigmac reduces the raw envelopes
envs = [e[1] for e in mem.events]
up = reduce_telemetry(envs)
check("bigmac recommends a gate threshold for the pack", "firecracker/council" in up.thresholds)
check("bigmac builds an endpoint profile", "llama-7b" in up.endpoint_profiles)

# FileSink path (what bigmac tails when NATS is off) + read back
tf = "/tmp/_sf_tel.jsonl"
if os.path.exists(tf): os.remove(tf)
fbus = TelemetryBus(sinks=[FileSink(tf)])
fbus.emit("learning", {"error_class": "oom", "context": "moe", "action": "router first", "outcome": "ok"})
check("filesink round-trips via read_jsonl", next(read_jsonl(tf))["kind"] == "learning")

# write a fleet package and load it back into a governor (loop closes)
out = write_package(up, "/tmp/_sf_pkg")
check("package writes seed + policy", os.path.exists(out["seed_learnings"]) and os.path.exists(out["fleet_policy"]))
gov2 = PG2(policy_path=out["fleet_policy"])
check("governor loads bigmac thresholds", len(gov2.thresholds) >= 1)

check("NATS sink degrades gracefully when server absent",
      (build_bus(nats_url="nats://127.0.0.1:4222", file_path="/tmp/_sf_fb.jsonl") is not None))

print(f"\n{P} passed, {F} failed")
sys.exit(1 if F else 0)
