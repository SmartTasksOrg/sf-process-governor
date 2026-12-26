# SF Process Governor — Specification

**Resource-aware, self-healing, learning process mechanics for the SmartFamily agent fleet.**
Version 0.2.0 · attaches to any environment through the IAIso Layer 0 governor, or runs standalone.
Streams its learnings as telemetry on NATS subjects for the local bigmac aggregator to fold back
into the fleet package (§6).

---

## 1. Why this exists (the evidence)

This package is derived directly from a real SmartFamily run (transcript `e2bccfe8`, 183 tool
steps, ~4.4 h wall clock) executed inside a frontier-AI-provided VM. The run was instrumented and
*already used IAIso's pressure engine in-process* (`iaiso.engine.step`, `governor_locked` on 22 of
24 model calls). It worked for what it governs — but the events that actually cost the run were
outside the agent process and so invisible to an in-process limiter:

| Pathology (measured) | Cost | In-process IAIso saw it? |
|---|---|---|
| 2× OOM kill (rc=137) on MoE assembler | restarts + lost work | no — kernel event |
| savant timeout (rc=124) at 7,200 s | 7,200 s, zero output | no — lifecycle event |
| ~4.4 h in `sleep`-poll loops | 15,863 s wall | no — busy-wait, not a model call |
| CPU load 4 on 2 cores | throttling, cascade | no — host resource |
| all evals 0/24 exact (brace defect) | repeated full runs | partially — quality only |

**Conclusion.** Governance must sit *below* the agent (Layer 0, out-of-process) **and** must act on
*process* signals, not only model-call budgets. This package supplies the second half: it turns the
run's own ad-hoc recoveries into repeatable mechanics, and generates a process-pressure signal that
the out-of-process governor can act on.

The replayed run (`demo.py`) scores **1.4% fleet efficiency** (98.6% of compute wasted on failed or
runaway work). Every costly step is one of the five mechanics below would have caught or cheapened.

---

## 2. Architecture

```
            ┌──────────────────────────── SF agent fleet ───────────────────────────┐
            │  agent step  ──▶  decide()  ──▶  RUN / SMOKE_FIRST / DEFER / STOP       │
            └───────────────────┬───────────────────────────────▲───────────────────┘
                                │ events (errors, outcomes, cost) │ pressure, verdict
                                ▼                                 │
   ┌──────────────────────────────────── sf_process ─────────────────────────────────┐
   │  mechanics.decide   PressureGenerator   SelfHealer   Learner   GoalMetrics        │
   └───────────────────┬──────────────────────────────────────────▲──────────────────┘
                        │ plugin hooks (on_admit/add_pressure/       │ metrics()
                        ▼ on_lifecycle/on_event)                     │
   ┌──────────────────── IAIso Layer 0 governor (out-of-process) ───────────────────┐
   │  policy (budgets, admission, fencing)   pressure (PSI)   audit (hash-chain)     │
   │  adapters: firecracker · docker · podman · cloud-hypervisor · qemu/xen/lxc ·    │
   │            kata · gvisor · wasmtime · wasmedge · nspawn                         │
   └────────────────────────────────────────────────────────────────────────────────┘
```

`sf_process` is **host- and runtime-agnostic**: it reasons about *steps, errors, outcomes and
pressure*, never about a specific hypervisor. The governor's adapters (already shipped) translate a
verdict into the concrete cap on whichever environment the agent runs in.

---

## 3. The five mechanics

### 3.1 Decision gate — `decide(cmd, host, smoke_result) → RUN | SMOKE_FIRST | DEFER | STOP`

Every step passes through one gate. Rules, in order:

1. **DEFER** if the step is *heavy* (`eval`, `train`, `orchestrate`, `build`) **and** any pressure
   exceeds its limit: host CPU PSI, host MEM PSI, or process-pressure (§3.2).
   → prevents the OOM and the load-4 cascade.
2. **SMOKE_FIRST** if the step is *smokeable* and cost-class ≥ 3 and no smoke result is in hand.
   → the caller runs a 2-episode check (~seconds); a 0/24 structural failure is caught before the
   600 s full run.
3. **STOP** if a smoke was run and failed.
4. **RUN** otherwise.

Classification (`classify`) is a transparent rule table (`CATEGORY_COST`), not a model call — zero
latency, auditable.

### 3.2 Pressure generation — `PressureGenerator`

A second pressure signal, orthogonal to hardware PSI, derived from **how the work is going**.
Bounded `[0,1]`, decays each tick so transients fade and sustained trouble climbs past the gate.

```
pressure(key) ← min(1, pressure(key) + Σ wᵢ · signalᵢ)
tick:          pressure(key) ← pressure(key) · (1 − DECAY)      # DECAY = 0.12
```

| signal | weight | source in the run |
|---|---|---|
| oom | 0.50 | rc=137 |
| timeout | 0.45 | rc=124 |
| error | 0.30 | any hard error |
| fail (bad outcome) | 0.20 | 0/24 eval |
| retry | 0.15 | re-applied patches |
| resource_over (ratio−1) | 0.40 | peak > budget |
| poll (per minute) | 0.04 | the 4.4 h of sleep |
| stall (per minute) | 0.03 | time since progress |

A single OOM (0.50) or timeout (0.45) alone takes a key past the default heavy-gate limit (0.8)
after one more signal; three failures also trip it. This is what lets the out-of-process governor
quarantine failing work *before* the host runs out.

### 3.3 Self-healing — `SelfHealer` + typed-error map

`classify_error(output) → {oom, timeout, anchor_fail, threshold, governor_storm, dependency,
format, poll}`. Each class maps to a mechanical recovery action (`RECOVERY`), overridable by the
learner from measured history:

| class | default action (seeded from the run) |
|---|---|
| oom | re-run at next lower resource tier (lazy/quarter-size); mem budget = measured peak |
| timeout | checkpoint + quarantine; resume on pressure drop; stop if no progress |
| anchor_fail | content-addressed patch anchor (hash of surrounding lines), never a line number |
| threshold | recalibrate from the gold-run distribution; never hand-tune |
| dependency | lock round from surviving outputs; supervised restart of only the failed agent; health-ping |
| format | 2-episode smoke; fix the data engine; skip the full run if structural |
| poll | replace sleep-poll with a done-event / heartbeat wait |

The healer plans (or, given an `executor`, applies) the action and records the outcome, so the loop
improves. `executor` is caller-supplied — the package never runs shell itself.

### 3.4 Learning loop — `Learner` (persisted)

Records `(category, error_class, context, action, outcome, cost_s)` to append-only JSONL.

- `suggest(error_class, context)` — best action by success-weighted score; falls back context→class→
  typed default. This is how the OOM fix the run found by hand ("router first, lazy deltas") becomes
  the *first* thing tried next time.
- `calibrate(category, pctl=0.95, mult=1.5)` — a gate value (e.g. a TTL) set to the 95th percentile
  of *successful* durations × 1.5. Evidence-based limits instead of the run's hand-picked 7,200 s.
- `hotspots()` — categories ranked by failures/cost, i.e. where to add a gate first.

Seeded at construction from `seed_learnings.jsonl` (the nine learnings extracted from the run).

### 3.5 Goal metrics — `GoalMetrics`

Per goal: `attempts, successes, failures, cost_s, wasted_s, resource_peak, score`. Derived:

- **efficiency** = `(cost − wasted) / cost` — 1.0 = no compute spent on failed work.
- **wasted_fraction**, **cost_per_success**, **error_rate**.
- fleet roll-up names `worst_waste` — the goals to gate first.

These are the running numbers the run never surfaced; in replay they expose the 1.4% efficiency and
point straight at `savant` and `skin_eval`.

---

## 4. Integration

### 4.1 As a governor plugin (recommended)

`./apply.sh /path/to/iaiso-governor` copies the package to `integrations/sf-process/` and the
governor's `load_plugins()` auto-discovers `register(reg)`, which wires:

| governor hook | mechanic |
|---|---|
| `on_admit(principal, domain, env_id, ctx)` | `decide()` → vetoes with `deferred:…` / `stopped:smoke_failed` / `needs_smoke_first` |
| `add_pressure(env_id, host)` | process-pressure scalar for that env |
| `on_lifecycle(event, env_id, info)` | grant/release/quarantine → goal metrics + self-heal |
| `on_event(kind, data)` | every audit event → pressure + learner + goals |

The governor core is unchanged; all behaviour arrives through the existing hooks.

### 4.2 Standalone (inside the fleet, no Layer 0)

```python
from sf_process import ProcessGovernor, HostState
pg = ProcessGovernor(learn_path="fleet_learning.jsonl")

d = pg.decide(cmd, env=env_id, host=HostState(cpu_pressure=psi_cpu, mem_pressure=psi_mem))
if d == "SMOKE_FIRST": smoke = run_smoke(cmd); d = pg.decide(cmd, env_id, host, smoke_result=smoke)
if d == "RUN": out = run(cmd); pg.healer.heal(out, context=env_id)
pg.observe_event("done", {"env": env_id, "poll_seconds": waited})
report = pg.metrics()
```

### 4.3 Any environment

Because the mechanics are runtime-agnostic, the same plugin governs a Firecracker microVM, a
Docker/Podman container, a Cloud-Hypervisor/QEMU/Xen/LXC guest, a Kata/gVisor sandbox, or a
Wasmtime/WasmEdge instance — the governor's adapter layer applies the `DEFER`/quarantine verdict as
the right cgroup/vCPU/memory cap for that runtime.

---

## 5. Validation

- `tests/test_sf_process.py` — 28 checks, all pass: classification, every gate branch, error typing,
  pressure rise+decay, goal waste accounting, seeded learning + persistence, self-heal, and the
  end-to-end plugin (repeated failure → admission blocked; metrics surface).
- `demo.py` — replays the run: 1.4% measured efficiency, gate verdicts, pressure by goal,
  self-heal actions, hotspots, and a history-calibrated TTL.
- `apply.sh` runs the plugin self-tests, then the governor's own `selftest`, so a wiring that
  regresses the governor fails loudly.

---

## 6. Telemetry & the bigmac loop

The mechanics don't just act locally — they **stream what they learn** so a central analyser
(bigmac) can reduce it across the whole fleet and ship an updated package back. The loop:

```
   agent step ──▶ sf_process mechanics ──▶ telemetry envelopes ──▶ NATS JetStream (sf.tel.>)
                                                                        │ pull (durable "bigmac")
   next fleet build ◀── seed_learnings.jsonl + fleet_policy.json ◀── bigmac reduce()  ◀──┘
        │
        └▶ every agent / LLM endpoint / specialized pack picks up the calibrated package
```

### 7.1 Envelope (schema v1)

One flat shape for every kind, so bigmac parses once:

```json
{ "v":1, "ts":1766728800.0, "kind":"learning",
  "fleet":"sf-fleet", "env_class":"firecracker", "pack":"council",
  "agent":"savant", "endpoint":"council-llm", "data":{...} }
```

`kind ∈ {learning, decision, pressure, heal, goal, endpoint}`. `env_class` is the runtime, `pack` is
the specialized agent pack, `agent` the agent/goal/step, `endpoint` the LLM endpoint when relevant.

### 7.2 Subject taxonomy

`sf.tel.<kind>.<env_class>.<pack>.<agent>` — tokens sanitised to NATS-safe chars. Kind-first so
bigmac can wildcard along the axis it cares about:

| subscription | gets |
|---|---|
| `sf.tel.learning.>` | every learning across the fleet |
| `sf.tel.heal.>` | every self-heal (for failure analysis) |
| `sf.tel.*.*.council.>` | everything from the `council` pack |
| `sf.tel.*.firecracker.>` | everything from Firecracker environments |
| `sf.tel.>` | all of it (bigmac's default durable pull) |

### 7.3 Sinks (NATS optional, never blocking)

`TelemetryBus` fans out to pluggable sinks and never raises into the governor:

- **NatsSink** — JetStream publish on a background asyncio loop (fire-and-forget). Optional
  `nats-py`; if absent or the server is down, the bus drops to the file fallback and says so.
- **FileSink** — append-only JSONL mirror; bigmac can tail or batch-read it with no server at all.
- **MemorySink** — for tests/dev.

Configured by env (no code change): `SF_NATS_URL`, `SF_TEL_FILE`, `SF_ENV_CLASS`, `SF_LEARN_FILE`,
`SF_FLEET_POLICY`.

### 7.4 bigmac: reduce → package (`aggregator.py`, `bigmac.py`)

`reduce(envelopes) → FleetUpdate` consumes a NATS pull **or** a JSONL mirror and produces:

- **learnings** — the success-weighted winning `(error_class, context) → action` across the fleet
  (so a fix one pack discovered propagates to all).
- **thresholds** — per `env_class/pack` heavy-defer gate, calibrated to the 25th-pctl of the
  process-pressure actually seen at failures (clamped `[0.3, 0.8]`): trip *before* it gets that bad.
- **endpoint_profiles** — per LLM endpoint error rate, `require_smoke` (>20%), `max_concurrency`
  (=1 above 40%). This is how a flaky endpoint gets throttled fleet-wide.
- **calibrations** — per category TTL from p95 of successful durations × 1.5.

`write_package(update, outdir)` writes `seed_learnings.jsonl` and `fleet_policy.json` — the exact
files sf_process reads back (`SF_LEARN_FILE`, `SF_FLEET_POLICY`), closing the loop. A governor given
a policy applies the calibrated per-pack gate limits immediately (`load_policy`).

Run bigmac:

```bash
python3 -I bigmac.py --file /var/sf/tel.jsonl --out ./fleet_package           # no NATS needed
python3 -I bigmac.py --nats nats://127.0.0.1:4222 --subject 'sf.tel.>' --out ./fleet_package
```

## 7. Limits (honest)

- Process-pressure weights and the gate limit (0.8) are **defaults**; calibrate per fleet from
  `Learner` history before trusting them in production.
- `decide()` prevents admission; it cannot reclaim an already-running runaway — that is the
  governor's lease-TTL + quarantine job, which this feeds via pressure.
- The self-healer **plans** by default; wiring an `executor` to actually apply actions is the
  caller's decision and should itself be gated and audited.
- Classification is rule-based and tuned to the observed command vocabulary; extend `CATEGORY_COST`
  and `classify_error` for new tool families.
