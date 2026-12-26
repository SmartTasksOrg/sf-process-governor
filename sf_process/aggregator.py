"""bigmac side: reduce a stream of telemetry envelopes into an UPDATED FLEET PACKAGE.

Input is any iterable of envelopes — from a NATS JetStream pull, or from the FileSink JSONL. Output
is a FleetUpdate that the next fleet build ships to every agent, LLM endpoint and specialized pack:

  * learnings       — the winning (error_class, context) -> action, success-weighted across the fleet
  * thresholds      — per (env_class, pack) heavy-defer gate, calibrated so the pressure actually
                      seen at failures would have tripped it
  * endpoint_profiles — per LLM endpoint error rate + whether to require a smoke / cap concurrency
  * calibrations    — per category TTL from the p95 of successful durations

`write_package(update, outdir)` writes:
  * seed_learnings.jsonl   (drop-in replacement for the fleet's seed)
  * fleet_policy.json      (thresholds, endpoint profiles, calibrations)
These are exactly the knobs sf_process reads, so the loop closes: run -> telemetry -> bigmac -> package -> run.
"""
from __future__ import annotations
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field

from .learning import Learner


def read_jsonl(path):
    """Yield envelopes from a FileSink JSONL (each line {"subject","env"})."""
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        yield rec["env"] if "env" in rec else rec


def _pctl(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(p * len(xs)))] if xs else None


@dataclass
class FleetUpdate:
    learnings: list = field(default_factory=list)
    thresholds: dict = field(default_factory=dict)         # "env_class/pack" -> float
    endpoint_profiles: dict = field(default_factory=dict)  # endpoint -> {...}
    calibrations: dict = field(default_factory=dict)       # category -> ttl_s
    stats: dict = field(default_factory=dict)

    def summary(self):
        return {"learnings": len(self.learnings), "thresholds": self.thresholds,
                "endpoints": self.endpoint_profiles, "calibrations": self.calibrations,
                "stats": self.stats}


def reduce(envelopes) -> FleetUpdate:
    L = Learner()                       # replay learning telemetry to score actions fleet-wide
    fail_pressure = defaultdict(list)   # (env_class,pack) -> [pressure at failures]
    ep = defaultdict(lambda: {"calls": 0, "errors": 0})
    cat_ok = defaultdict(list)          # category -> [successful cost_s]
    n = defaultdict(int)

    for e in envelopes:
        k = e.get("kind"); d = e.get("data", {}) or {}
        n[k] += 1
        ecls, pack = e.get("env_class", "unknown"), e.get("pack", "default")
        if k == "learning":
            L._ingest(d, persist=False)
            if d.get("category") and d.get("outcome") == "ok" and d.get("cost_s"):
                cat_ok[d["category"]].append(d["cost_s"])
        elif k == "heal":
            p = d.get("pressure")
            if p is not None:
                fail_pressure[(ecls, pack)].append(p)
        elif k == "goal" and d.get("ok") is False:
            # a failed goal at known pressure also informs the gate
            if d.get("pressure") is not None:
                fail_pressure[(ecls, pack)].append(d["pressure"])
        elif k == "endpoint":
            epid = e.get("endpoint") or d.get("endpoint") or "unknown"
            ep[epid]["calls"] += d.get("calls", 1)
            ep[epid]["errors"] += d.get("errors", 0) + (1 if d.get("error") else 0)

    up = FleetUpdate()

    # winning actions per (error_class, context)
    seen = set()
    for (ecls_ctx, actions) in L._score.items():
        best, s = max(actions.items(), key=lambda kv: kv[1])
        if s > 0 and ecls_ctx not in seen:
            seen.add(ecls_ctx)
            up.learnings.append({"error_class": ecls_ctx[0], "context": ecls_ctx[1],
                                 "action": best, "outcome": "ok", "weight": round(s, 3)})

    # gate threshold: set it to the 25th-pctl of pressure seen at failures (trip before it got that bad),
    # clamped to [0.3, 0.8]. Few samples -> keep default 0.8.
    for keypp, ps in fail_pressure.items():
        rec = _pctl(ps, 0.25)
        thr = 0.8 if (rec is None or len(ps) < 3) else max(0.3, min(0.8, round(rec, 3)))
        up.thresholds[f"{keypp[0]}/{keypp[1]}"] = thr

    # endpoint profiles
    for epid, v in ep.items():
        rate = round(v["errors"] / v["calls"], 3) if v["calls"] else 0.0
        up.endpoint_profiles[epid] = {"calls": v["calls"], "error_rate": rate,
                                      "require_smoke": rate > 0.2,
                                      "max_concurrency": 1 if rate > 0.4 else None}

    # TTL calibrations
    for cat, xs in cat_ok.items():
        p = _pctl(xs, 0.95)
        if p:
            up.calibrations[cat] = round(p * 1.5, 1)

    up.stats = {"envelopes": sum(n.values()), "by_kind": dict(n)}
    return up


def write_package(update: FleetUpdate, outdir: str) -> dict:
    os.makedirs(outdir, exist_ok=True)
    seed = os.path.join(outdir, "seed_learnings.jsonl")
    with open(seed, "w") as f:
        for rec in update.learnings:
            f.write(json.dumps(rec) + "\n")
    policy = os.path.join(outdir, "fleet_policy.json")
    with open(policy, "w") as f:
        json.dump({"thresholds": update.thresholds,
                   "endpoint_profiles": update.endpoint_profiles,
                   "calibrations": update.calibrations,
                   "stats": update.stats}, f, indent=2)
    return {"seed_learnings": seed, "fleet_policy": policy}
