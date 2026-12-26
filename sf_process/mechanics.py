"""Step classification, the admission/smoke decision gate, and the typed-error -> action map.

These are the mechanical replacements for the ad-hoc decisions seen in the SmartFamily run:
poll-vs-wait, run-vs-smoke-vs-defer, and which recovery to apply for each error class."""
from __future__ import annotations
import re
from dataclasses import dataclass

# category -> (relative cost class 0..5, has a cheap precondition/smoke)
CATEGORY_COST = {
    "inspect": (1, False), "poll": (0, False), "analyze": (1, False), "git": (1, False),
    "test": (2, True), "build": (3, True), "eval": (4, True), "train": (5, True),
    "orchestrate": (4, True), "other": (1, False),
}
HEAVY = {"eval", "train", "orchestrate", "build"}   # resource-hungry -> pressure-gated


def classify(cmd: str) -> dict:
    c = (cmd or "").lower()
    if re.match(r"\s*sleep \d{2,}", c): cat = "poll"
    elif "diff2stapp" in c or "governed_cycle" in c: cat = "build"
    elif "pytest" in c or ("test" in c and ".log" not in c): cat = "test"
    elif "git " in c: cat = "git"
    elif "llama-server" in c or "agent_eval" in c or "run_r" in c: cat = "eval"
    elif "train" in c and "server" not in c: cat = "train"
    elif "sfstack" in c or "council" in c or "savant" in c: cat = "orchestrate"
    elif "python" in c and ("-c" in c or "<<" in c): cat = "analyze"
    elif re.match(r"\s*(cd |ls |cat |grep |tail|head|wc |pgrep|top |ps |uptime|sed -n)", c): cat = "inspect"
    else: cat = "other"
    cost, smokeable = CATEGORY_COST[cat]
    return {"category": cat, "cost": cost, "smokeable": smokeable, "heavy": cat in HEAVY}


RUN, SMOKE_FIRST, DEFER, STOP = "RUN", "SMOKE_FIRST", "DEFER", "STOP"


@dataclass
class HostState:
    cpu_pressure: float = 0.0     # % PSI avg10 (host-measured)
    mem_pressure: float = 0.0
    cpu_limit: float = 60.0
    mem_limit: float = 40.0
    proc_pressure: float = 0.0    # 0..1 process-derived pressure (from PressureGenerator)
    proc_limit: float = 0.8


def decide(cmd: str, host: HostState, smoke_result: str | None = None) -> str:
    """RUN | SMOKE_FIRST | DEFER | STOP. The one gate every step passes through."""
    info = classify(cmd)
    if info["heavy"] and (host.cpu_pressure > host.cpu_limit
                          or host.mem_pressure > host.mem_limit
                          or host.proc_pressure > host.proc_limit):
        return DEFER
    if info["smokeable"] and info["cost"] >= 3:
        if smoke_result is None:
            return SMOKE_FIRST
        if smoke_result == "fail":
            return STOP
    return RUN


# typed error class -> mechanical recovery action (defaults; the Learner can override from history)
RECOVERY = {
    "oom":            "re-run at next lower resource tier (lazy/quarter-size); set mem budget = measured peak",
    "timeout":        "checkpoint + quarantine; resume on pressure drop; stop if no progress since last checkpoint",
    "anchor_fail":    "switch to a content-addressed patch anchor (hash of surrounding lines), never a line number",
    "threshold":      "recalibrate the threshold from the measured gold-run distribution; do not hand-tune",
    "governor_storm": "back off and recalibrate pressure thresholds; do not retry into the same wall",
    "dependency":     "lock the round from surviving outputs; supervised restart of only the failed agent; health-ping",
    "format":         "run a 2-episode smoke; if structural, fix the data engine and skip the full run",
    "poll":           "replace sleep-poll with a done-event/heartbeat wait",
}


def classify_error(output: str) -> str | None:
    o = (output or "").lower()
    if "rc=137" in o or 'rc": 137' in o or "lack of memory" in o or "oom" in o: return "oom"
    if "timeout after" in o or 'rc": 124' in o or "rc=124" in o: return "timeout"
    if "cannot make a unique anchor" in o: return "anchor_fail"
    if re.search(r"assert \d+ > \d+", o): return "threshold"
    if "governor_locked" in o or "http_503" in o: return "governor_storm"
    if "took down" in o or "bus agent" in o or "worker restart" in o: return "dependency"
    if "fmt" in o or "format" in o or "}}" in o: return "format"
    return None


def recover(error_class: str) -> str:
    return RECOVERY.get(error_class, "escalate to human review")
