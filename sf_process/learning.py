"""The learning loop: remember (error, context, action, outcome); suggest the proven fix next time;
calibrate gates from measured history. Append-only JSONL persistence so learning survives restarts.

Seeded from the SmartFamily run's own hard-won learnings (seed_learnings.jsonl)."""
from __future__ import annotations
import json
import os
from collections import defaultdict
from dataclasses import dataclass, field

from .mechanics import recover


@dataclass
class Learner:
    path: str | None = None                 # JSONL file for persistence (optional)
    log: list = field(default_factory=list)
    on_record: object = None                # optional callable(rec) for live telemetry
    _score: dict = field(default_factory=lambda: defaultdict(lambda: defaultdict(float)))

    def __post_init__(self):
        if self.path and os.path.exists(self.path):
            for line in open(self.path):
                line = line.strip()
                if line:
                    try:
                        self._ingest(json.loads(line), persist=False)
                    except ValueError:
                        pass

    def _ingest(self, rec, persist=True):
        self.log.append(rec)
        ec, ctx, act = rec.get("error_class"), rec.get("context", ""), rec.get("action")
        if ec and act:
            self._score[(ec, ctx)][act] += float(rec.get("weight", 1.0)) * (1 if rec.get("outcome") == "ok" else -1)
        if persist and self.path:
            with open(self.path, "a") as f:
                f.write(json.dumps(rec) + "\n")
        if persist and self.on_record:            # emit only live records, never seed replay
            self.on_record(rec)

    def record(self, *, category=None, error_class=None, context="", action=None, outcome="ok",
               cost_s=0.0, peak=0.0, weight=1.0):
        self._ingest(dict(category=category, error_class=error_class, context=context, action=action,
                          outcome=outcome, cost_s=cost_s, peak=peak, weight=weight))

    def suggest(self, error_class: str, context: str = "") -> str:
        """Best remembered action for this error+context (then error alone), else the typed default."""
        for key in ((error_class, context), (error_class, "")):
            scored = self._score.get(key)
            if scored:
                best, s = max(scored.items(), key=lambda kv: kv[1])
                if s > 0:
                    return best
        return recover(error_class)

    def calibrate(self, category: str, pctl=0.95, mult=1.5):
        """A gate value (e.g. TTL seconds) = pctl of successful durations x mult — evidence, not a guess."""
        xs = sorted(r.get("cost_s", 0.0) for r in self.log
                    if r.get("category") == category and r.get("outcome") == "ok")
        xs = [x for x in xs if x > 0]
        if not xs:
            return None
        return round(xs[min(len(xs) - 1, int(pctl * len(xs)))] * mult, 1)

    def hotspots(self):
        """(category, n_failures, total_cost_s) ranked by failures — where to gate first."""
        agg = defaultdict(lambda: [0, 0.0])
        for r in self.log:
            agg[r.get("category") or "?"][0] += (0 if r.get("outcome") == "ok" else 1)
            agg[r.get("category") or "?"][1] += r.get("cost_s", 0.0)
        return sorted(((c, e, round(cost)) for c, (e, cost) in agg.items()), key=lambda x: -x[1])


def seeded(path: str | None = None, seed_file: str | None = None) -> Learner:
    """A Learner pre-loaded with the run's learnings. `path` persists new learning on top."""
    L = Learner(path=path)
    seed_file = seed_file or os.path.join(os.path.dirname(__file__), "seed_learnings.jsonl")
    if os.path.exists(seed_file):
        for line in open(seed_file):
            line = line.strip()
            if line:
                L._ingest(json.loads(line), persist=False)
    return L
