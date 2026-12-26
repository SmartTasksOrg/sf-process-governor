"""Goal metrics: per-goal efficiency, so the fleet can see where cost and waste concentrate.

A 'goal' is whatever unit of work you want to measure (a round, an eval target, a STAPP, a skin).
The metrics are the ones the SmartFamily run lacked a running view of: how much compute went to
*successful* outcomes vs wasted on failed/aborted ones, cost per success, and error rate — the
numbers that tell you to add a smoke gate or a resource budget, and where."""
from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class _G:
    attempts: int = 0
    successes: int = 0
    failures: int = 0
    cost_s: float = 0.0
    wasted_s: float = 0.0        # cost of failed/aborted attempts
    resource_peak: float = 0.0   # e.g. GB or ratio-to-budget
    score: float = 0.0           # latest quality score (e.g. eval exact)


@dataclass
class GoalMetrics:
    goals: dict = field(default_factory=dict)
    on_finish: object = None               # optional callable(goal_id, ok, report) for telemetry

    def start(self, goal_id: str):
        self.goals.setdefault(goal_id, _G()).attempts += 1

    def finish(self, goal_id: str, ok: bool, cost_s: float = 0.0, resource_peak: float = 0.0,
               score: float | None = None):
        g = self.goals.setdefault(goal_id, _G())
        g.cost_s += cost_s
        g.resource_peak = max(g.resource_peak, resource_peak)
        if score is not None:
            g.score = score
        if ok:
            g.successes += 1
        else:
            g.failures += 1
            g.wasted_s += cost_s
        if self.on_finish:
            self.on_finish(goal_id, ok, self.goal_report(goal_id))

    def goal_report(self, goal_id: str) -> dict:
        g = self.goals[goal_id]
        total = g.cost_s or 1e-9
        return dict(
            attempts=g.attempts, successes=g.successes, failures=g.failures,
            cost_s=round(g.cost_s, 1),
            efficiency=round((g.cost_s - g.wasted_s) / total, 3),     # 1.0 = no wasted compute
            wasted_fraction=round(g.wasted_s / total, 3),
            cost_per_success=round(g.cost_s / g.successes, 1) if g.successes else None,
            error_rate=round(g.failures / g.attempts, 3) if g.attempts else 0.0,
            resource_peak=g.resource_peak, score=g.score,
        )

    def report(self) -> dict:
        tot_cost = sum(g.cost_s for g in self.goals.values())
        tot_waste = sum(g.wasted_s for g in self.goals.values())
        return {
            "goals": {k: self.goal_report(k) for k in self.goals},
            "fleet": {
                "total_cost_s": round(tot_cost, 1),
                "wasted_s": round(tot_waste, 1),
                "efficiency": round((tot_cost - tot_waste) / tot_cost, 3) if tot_cost else 1.0,
                # where to put a smoke gate first: highest wasted cost
                "worst_waste": sorted(((k, round(g.wasted_s, 1)) for k, g in self.goals.items()),
                                      key=lambda x: -x[1])[:3],
            },
        }
