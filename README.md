# sf-process-governor — resource-aware, self-healing governor for agent fleets (OOM, timeouts, poll-waste)

**Generate pressure from real process events (OOM, timeouts, polling), smoke-test before expensive runs, and learn the fix.**

```
pip install sf-process-governor        # one command · imports out of the box
```

Keywords: agent OOM · runaway timeout · wasted compute · smoke test before expensive eval · resource-aware scheduling · self-healing agents · fleet efficiency · process governance.

🏛 **Maps to:** NIST SC/SI · ISO 27001 A.8 · EU AI Act Art.15 — supporting technical controls + audit evidence, **not** a compliance product (see COMPLIANCE-CROSSWALK.md; not legal advice).

---

## 🔎 Symptoms you may be seeing

- Agents **burn hours in poll/wait loops** and in evals that fail 0/24 after ten minutes.
- **OOM kills and multi-hour timeouts** recur and nothing escalates on them.
- Expensive jobs run **before** a cheap smoke test would have caught the defect.
- You have **no fleet view of wasted compute** or where to gate first.

## 👥 Who this is for

Teams running agent fleets who are paying for runs that were doomed from the start.

## ⚠️  The problem

Most wasted agent spend is predictable: the eval that fails the same way, the job that OOMs, the poll loop that never ends. A governor that generates pressure from those events and smoke-tests first turns that waste into a gate.

## 🔥  The risk

| if this happens … | area | unchecked |
|---|---|:--:|
| OOM / timeout recurs | resource exhaustion | ✕ unseen |
| expensive run before smoke | efficiency | ✕ wasted |
| no wasted-compute metric | fleet ops | ✕ blind |

## ✅  The solution

```python
from sf_process import ProcessGovernor, PressureGenerator
ProcessGovernor().decide("python run_full_eval.py")   # -> SMOKE_FIRST (2-episode check first)
pg = PressureGenerator(); pg.observe("job", oom=1, timeout=1)
pg.current("job")                                      # pressure rises from real events
```

Since **0.3.0**, pressure also comes from the *physical* envelope — power and thermal. Pass
`power_ratio` / `thermal_ratio` (fraction of the cap in use; only the amount over 1.0 adds pressure),
or read them from the host with `physical_ratios(power_cap_w, thermal_ceiling_c)` (hwmon / thermal /
NVML, degrading to zero where unreadable):

```python
from sf_process import physical_ratios
p, t = physical_ratios(power_cap_w=250, thermal_ceiling_c=90)
pg.observe("job", power_ratio=p, thermal_ratio=t)     # a node drawing over its power/thermal cap adds pressure
```

## 🔌  Snaps into your stack

| you have | the one line |
|---|---|
| a command about to run | `ProcessGovernor().decide(cmd)` → RUN / SMOKE_FIRST / DEFER / STOP |
| a process event | `PressureGenerator().observe(key, oom=1, timeout=1, poll_seconds=…)` |
| fleet metrics | `ProcessGovernor().metrics()` |
| the IAIso Layer-0 governor | drop-in `register()` plugin |

## ▶  Reproduce *your* symptom in 60 seconds

```
python -m pytest tests/test_symptoms.py -q
python tests/test_symptoms.py
```

## 🔬  Proof

```
 ✓ imports out of the box
 ✓ pressure is generated from real OOM/timeout/poll events
 ✓ symptom tests pass — smoke-first on an expensive eval, pressure from an OOM
```

## 🧩 The rest of the stack — this is one control; the family is the moat

| the gap this package doesn't close alone | the sibling that does |
|---|---|
| the Layer-0 it plugs into | **iaiso-layer0-governor** |
| the fleet pressure view | **sf-smartfabric** |
| per-call cost attribution | **sf-smartllmcost** |

Closure is a property of the **stack** (24 installable packages + `iaiso-layer0-governor`, the out-of-process Layer-0 enforcer) plus the infra you run (egress proxy, the hypervisor/KVM host) — not of any single package.

Part of the IAIso / Smart family. Apache-2.0.

<!-- smarttasks-funding -->
## Supporting this work

Open-source work from **[SmartTasks.Cloud](https://smarttasks.cloud)**. We give back about 80% of
what we learn building SmartTasks - the vetted registry, [IAIso](https://github.com/SmartTasksOrg/IAISO)
and SmartFabric - as free, open tools, and we're for keeping a **human in the loop (HITL)**. Two ways
to keep it going:

- **[Fund the work](https://smarttasks.cloud/open-source)** - one-time or monthly, any amount helps
  keep these tools free. Already a monthly supporter? [Manage it here](https://smarttasks.cloud/open-source/manage).
- **[Rep the crew that keeps a human in the loop](https://smarttasks.cloud/shop)** - HITL merch
  (print-on-demand, U.S. shipping). The badge; the mission is the point.

Prefer not to spend anything? Sign up for updates on the same page - and share the work.
