"""Governor plugin: wires the process mechanics into the IAIso Layer 0 governor's four hooks.

Drop this package under the governor's integrations/<name>/ dir (apply.sh does it) and the governor
auto-loads `register`. It also works STANDALONE — the SF fleet can build a ProcessGovernor and call
.decide / .observe_event / .metrics directly without the Layer 0 governor.

Hook mapping:
  on_admit      -> decide(): DEFER (host or process pressure) / STOP (failing smoke) veto admission
  add_pressure  -> the process-derived pressure scalar for this env (orthogonal to host PSI)
  on_lifecycle  -> grant/release/quarantine drive goal metrics + self-heal
  on_event      -> every audit event feeds the pressure generator, learner and goal metrics
"""
from __future__ import annotations
from dataclasses import dataclass, field

import json
import os

from .mechanics import decide, HostState, DEFER, STOP, SMOKE_FIRST, classify, classify_error
from .pressure import PressureGenerator
from .goals import GoalMetrics
from .learning import seeded
from .healer import SelfHealer


@dataclass
class ProcessGovernor:
    learn_path: str | None = None
    telemetry: object = None               # a telemetry.TelemetryBus (optional)
    policy_path: str | None = None         # fleet_policy.json from bigmac (optional, closes the loop)
    pressure: PressureGenerator = field(default_factory=PressureGenerator)
    goals: GoalMetrics = field(default_factory=GoalMetrics)
    learner: object = None
    healer: object = None
    thresholds: dict = field(default_factory=dict)   # "env_class/pack" -> heavy-defer limit

    def __post_init__(self):
        self.learner = seeded(path=self.learn_path)
        self.healer = SelfHealer(learner=self.learner)
        if self.policy_path and os.path.exists(self.policy_path):
            self.load_policy(self.policy_path)
        if self.telemetry is not None:
            self._wire_telemetry()

    # ---- telemetry: every mechanic streams out for bigmac -------------------------
    def _wire_telemetry(self):
        t = self.telemetry
        self.learner.on_record = lambda rec: t.emit("learning", rec, key=rec.get("context"))
        self.goals.on_finish = lambda gid, ok, rep: t.emit("goal", {"ok": ok, **rep}, key=gid)
        self.healer.on_heal = lambda rec: t.emit("heal", rec, key=rec.get("context"))
        self.pressure.on_observe = lambda key, val, sig: t.emit(
            "pressure", {"value": round(val, 4), "signals": sig}, key=key)

    # ---- the gate the fleet calls before running any step -------------------------
    def decide(self, cmd: str, env="global", host: HostState | None = None, smoke_result=None,
               pack=None, endpoint=None):
        h = host or HostState()
        h.proc_pressure = max(h.proc_pressure, self.pressure.current(env))
        # apply a bigmac-calibrated gate limit for this env_class/pack if we have one
        limit = self.thresholds.get(f"{h and getattr(h,'env_class','unknown')}/{pack}")
        if limit is not None:
            h.proc_limit = limit
        d = decide(cmd, h, smoke_result)
        if self.telemetry is not None:
            self.telemetry.emit("decision",
                                {"cmd": cmd[:120], "verdict": d, "pressure": self.pressure.current(env),
                                 "category": classify(cmd)["category"]},
                                key=env, pack=pack, endpoint=endpoint)
        return d

    # ---- feed telemetry (also used by the governor hooks below) -------------------
    def observe_event(self, kind: str, data: dict):
        env = data.get("env") or data.get("execution_id") or "global"
        k = kind.lower()
        if "deny" in k:
            self.pressure.observe(env, fail=1)
        if "quarantine" in k or "timeout" in k:
            self.pressure.observe(env, timeout=1)
        if "error" in k or "fail" in k:
            self.pressure.observe(env, error=1)
        if data.get("oom"): self.pressure.observe(env, oom=1)
        if data.get("poll_seconds"): self.pressure.observe(env, poll_seconds=data["poll_seconds"])
        if data.get("resource_ratio"): self.pressure.observe(env, resource_ratio=data["resource_ratio"])
        # llm endpoint telemetry passes straight through for bigmac's endpoint profiles
        if data.get("endpoint") and self.telemetry is not None:
            self.telemetry.emit("endpoint",
                                {"calls": data.get("calls", 1), "errors": data.get("errors", 0),
                                 "error": bool("error" in k or data.get("error"))},
                                key=env, endpoint=data["endpoint"])

    # ---- load a fleet package produced by bigmac ----------------------------------
    def load_policy(self, path: str):
        pol = json.load(open(path))
        self.thresholds.update(pol.get("thresholds", {}))
        # fold calibrated winning-actions back in as high-weight learnings
        return {"thresholds": len(self.thresholds), "calibrations": pol.get("calibrations", {})}

    def metrics(self) -> dict:
        return {"process_pressure": self.pressure.report(),
                "goals": self.goals.report(),
                "self_heal": self.healer.report(),
                "learned_entries": len(self.learner.log),
                "hotspots": self.learner.hotspots(),
                "telemetry": None if self.telemetry is None else
                             {"emitted": self.telemetry.count, "dropped": self.telemetry.dropped}}


# --------------------------------------------------------------------------- governor plugin entry
_PG = None


def register(reg):
    """Called by the IAIso Layer 0 governor's plugin loader.

    Telemetry + policy are configured from env so operators turn it on without code:
      SF_NATS_URL     nats://host:4222   -> stream learnings to NATS for bigmac
      SF_TEL_FILE     /var/sf/tel.jsonl  -> JSONL fallback/mirror (always on if no NATS)
      SF_FLEET_POLICY /var/sf/fleet_policy.json -> apply bigmac's calibrated package
      SF_ENV_CLASS    firecracker|docker|...   -> labels telemetry with the runtime
    """
    global _PG
    bus = None
    if os.environ.get("SF_NATS_URL") or os.environ.get("SF_TEL_FILE"):
        from .telemetry import build_bus
        bus = build_bus(env_class=os.environ.get("SF_ENV_CLASS", "unknown"))
    _PG = ProcessGovernor(learn_path=os.environ.get("SF_LEARN_FILE"),
                          telemetry=bus,
                          policy_path=os.environ.get("SF_FLEET_POLICY"))

    def on_admit(principal, domain, env_id, ctx):
        host = HostState(proc_pressure=_PG.pressure.current(env_id))
        d = _PG.decide(ctx.get("cmd", ""), env=env_id, host=host, smoke_result=ctx.get("smoke_result"))
        if d == DEFER:
            return "deferred:process_or_host_pressure"
        if d == STOP:
            return "stopped:smoke_failed"
        if d == SMOKE_FIRST:
            return "needs_smoke_first"          # caller runs a smoke, retries with ctx['smoke_result']
        return None

    def add_pressure(env_id, host):
        return _PG.pressure.current(env_id)

    def on_lifecycle(event, env_id, info):
        if event == "grant":
            _PG.goals.start(info.get("domain", env_id))
        elif event == "release":
            _PG.goals.finish(info.get("domain", env_id), ok=True, cost_s=info.get("cost_s", 0.0))
        elif event == "quarantine":
            _PG.goals.finish(info.get("domain", env_id), ok=False, cost_s=info.get("cost_s", 0.0))
            r = _PG.healer.heal(info.get("reason", ""), context=env_id, meta=info)
            if r.get("error_class"):
                _PG.pressure.observe(env_id, timeout=1)

    def on_event(kind, data):
        _PG.observe_event(kind, data)

    reg.on_admit(on_admit)
    reg.add_pressure(add_pressure)
    reg.on_lifecycle(on_lifecycle)
    reg.on_event(on_event)
    return _PG
