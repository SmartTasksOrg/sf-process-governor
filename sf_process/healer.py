"""Self-healer: on an error, classify it, ask the learner for the proven action (else the typed
default), apply it (via a caller-supplied executor), and record the outcome so the loop improves."""
from __future__ import annotations
from dataclasses import dataclass, field

from .mechanics import classify_error, recover


@dataclass
class SelfHealer:
    learner: object = None                 # a learning.Learner (optional)
    executor: object = None                # callable(action:str, ctx:dict)->outcome:str ; None = plan only
    on_heal: object = None                 # optional callable(rec) for telemetry
    actions: list = field(default_factory=list)

    def heal(self, output: str, context: str = "", meta: dict | None = None) -> dict:
        ec = classify_error(output)
        if ec is None:
            return {"error_class": None, "action": None, "healed": False}
        action = self.learner.suggest(ec, context) if self.learner else recover(ec)
        outcome = "planned"
        if self.executor:
            try:
                outcome = self.executor(action, {"error_class": ec, "context": context, **(meta or {})}) or "done"
            except Exception as e:
                outcome = f"exec_error:{type(e).__name__}"
        rec = {"error_class": ec, "action": action, "context": context, "outcome": outcome,
               "healed": outcome in ("ok", "done")}
        rec["pressure"] = (meta or {}).get("pressure")      # pressure at the moment of failure
        self.actions.append(rec)
        if self.learner:
            self.learner.record(error_class=ec, context=context, action=action,
                                outcome="ok" if rec["healed"] else "fail",
                                cost_s=(meta or {}).get("cost_s", 0.0))
        if self.on_heal:
            self.on_heal(rec)
        return rec

    def report(self):
        return {"heals": len(self.actions),
                "by_class": {c: sum(1 for a in self.actions if a["error_class"] == c)
                             for c in {a["error_class"] for a in self.actions}}}
