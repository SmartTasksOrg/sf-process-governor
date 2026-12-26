# Language ports — conformance

`sf-process-governor` is written in Python, but a real agent fleet is polyglot. Any agent that
emits process telemetry, in any language, must agree with the Python reference on two things or the
fleet loop breaks:

1. **Subject taxonomy** — `telemetry.subject(prefix, kind, env_class, pack, agent)`. If a Go agent
   tokenises a subject even one character differently, its telemetry lands on a subject the `bigmac`
   aggregator never subscribes to, and that agent silently vanishes from the fleet rollup.
2. **Process-pressure scoring** — the weighted signal→scalar sum in `pressure.PressureGenerator`.
   The gate (`mechanics.decide`) trips on this scalar, so a Rust agent that computes pressure
   differently defers or runs work under different conditions than its Python peers.

Everything else in the package (learning persistence, healing plans, NATS plumbing) is host-local
and not part of the wire contract, so it is **not** ported — only the two interop surfaces are.

## How it works

`gen_vectors.py` runs the **reference Python implementation** and writes `conformance/vectors.tsv`
(tab-separated, so no port needs a JSON parser) plus `conformance/vectors.json` for humans. Each
port reads the TSV, recomputes `subject` and pressure, and compares.

- `SUBJECT  prefix kind env pack agent => expected`
- `PRESSURE error retry fail oom timeout poll_s resource_ratio stall_s => add p`

## Run

```bash
./run.sh            # regenerates vectors, runs every installed port
```

Verified byte/bit-exact (22/22 vectors each): **node, go, java, php, ruby**. `csharp`, `rust`, `c`,
`cpp` follow the same TSV contract and are checked in CI where those toolchains are present.

Pressure values are compared with a 1e-6 tolerance: all ports use IEEE-754 doubles and the identical
operation order, so results are bit-identical; the tolerance only absorbs per-language float
*formatting*, never a difference in the computation.
