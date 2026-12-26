# sf-process-governor

Resource-aware, self-healing, learning **process mechanics** for the SmartFamily agent fleet.
Plugs into the IAIso Layer 0 governor, or runs standalone in any environment (VM · container · wasm).

It turns the ad-hoc firefighting of a real agent run into five repeatable mechanics:

1. **Decision gate** — every step is `RUN` / `SMOKE_FIRST` / `DEFER` / `STOP`, so expensive work runs
   a cheap check first and heavy work defers under pressure.
2. **Pressure generation** — a `[0,1]` signal derived from how the *work* is going (errors, OOMs,
   timeouts, polling, resource overshoot), orthogonal to hardware PSI, that the out-of-process
   governor can act on.
3. **Self-healing** — typed errors (`oom`, `timeout`, `anchor_fail`, `threshold`, `dependency`,
   `format`, `poll`) map to mechanical recovery actions.
4. **Learning** — remembers which fix worked for which error+context, suggests it next time, and
   calibrates gate values (e.g. TTLs) from measured history. Persisted as JSONL.
5. **Goal metrics** — per-goal efficiency, wasted-compute fraction, cost-per-success, and a fleet
   roll-up that names where to add a gate first.

…and it **streams all of that as telemetry** on NATS subjects (`sf.tel.<kind>.<env_class>.<pack>.<agent>`)
so the local **bigmac** aggregator can pull it, reduce it fleet-wide, and ship an updated package
(`seed_learnings.jsonl` + `fleet_policy.json`) back to every agent, LLM endpoint and specialized
pack. The loop closes: run → telemetry → bigmac → package → run.

## Why

Built from a real SmartFamily run (183 steps, ~4.4 h) in a frontier-AI VM that **already used IAIso
in-process** yet still lost work to OOM kills, a 7,200 s timeout and 4.4 h of poll loops — because
those are process/resource/lifecycle events an in-process limiter can't see. Replaying that run
through these mechanics scores **1.4% efficiency** and flags every costly step. Full story and math
in [`SPEC.md`](SPEC.md).

## Quick start

```bash
# validate + see the replay (now shows the bigmac telemetry loop too)
python3 -I tests/test_sf_process.py     # 38 checks
python3 -I demo.py                      # replays the run + emits telemetry + builds a fleet package

# wire into the Layer 0 governor
./apply.sh /path/to/iaiso-governor      # installs plugin, runs both test suites

# bigmac: pull telemetry and write the updated fleet package
python3 -I bigmac.py --file /var/sf/tel.jsonl --out ./fleet_package           # no NATS needed
python3 -I bigmac.py --nats nats://127.0.0.1:4222 --subject 'sf.tel.>' --out ./fleet_package
```

Turn telemetry on by env (no code change):

```bash
export SF_NATS_URL=nats://127.0.0.1:4222   # stream to NATS for bigmac (needs nats-py)
export SF_TEL_FILE=/var/sf/tel.jsonl       # JSONL fallback/mirror (always safe)
export SF_ENV_CLASS=firecracker            # label telemetry with the runtime
export SF_FLEET_POLICY=/var/sf/fleet_policy.json   # apply bigmac's calibrated package
```

Standalone:

```python
from sf_process import ProcessGovernor, HostState
pg = ProcessGovernor(learn_path="fleet_learning.jsonl")
d  = pg.decide("agent_eval run_r skin", env="skin", host=HostState(cpu_pressure=12))
# d == "SMOKE_FIRST" -> run a 2-episode smoke, then re-decide with smoke_result=...
print(pg.metrics())
```

## Layout

```
sf_process/
  mechanics.py   classify() · decide() gate · classify_error()/recover() typed-error map
  pressure.py    PressureGenerator — process telemetry -> pressure scalar
  goals.py       GoalMetrics — per-goal efficiency / waste
  learning.py    Learner (JSONL-persisted) + seeded() from the run
  healer.py      SelfHealer — error -> action -> outcome
  telemetry.py   TelemetryBus + NATS/File/Memory sinks; envelope + subject schema
  aggregator.py  bigmac side: reduce(envelopes) -> FleetUpdate; write_package()
  plugin.py      register() for the governor's 4 hooks; ProcessGovernor for standalone
  seed_learnings.jsonl   9 learnings extracted from the run
tests/test_sf_process.py   38 checks
apply.sh · demo.py · bigmac.py · SPEC.md
```

No required third-party dependencies (NATS is optional: `pip install nats-py` to use NatsSink;
without it the bus uses the JSONL FileSink and bigmac reads that). Python 3.10+. Apache-2.0.
