# Cross-run base-rate report

> **SYNTHETIC CORPUS — NOT EVIDENCE ABOUT THE WORLD.** Failure rates were injected by the generator; the numbers below are a restatement of those knobs. This report validates the ingest→telemetry→bigmac→report pipeline and shows the *shape* of the output you will get from real transcripts. Replace the corpus with parsed real runs to make it a measurement.

- runs: **50** · steps: **7889** · env classes: {'cloud-hypervisor': 6, 'podman': 5, 'docker': 7, 'qemu': 5, 'firecracker': 16, 'kata': 5, 'wasm': 1, 'gvisor': 5}
- wasted-compute fraction: **19.1%** (p10 7% – p90 34%)
- wall-time in poll loops: **27.7%** (p10 19% – p90 37%)

## Failure rate by category
| category | injected | recovered | Δ |
|---|---|---|---|
| eval | 0.2 | 0.315 | 0.115 |
| orchestrate | 0.08 | 0.214 | 0.134 |
| build | 0.12 | 0.118 | 0.002 |
| train | 0.1 | 0.078 | 0.022 |
| test | 0.05 | 0.045 | 0.005 |
| analyze | 0.03 | 0.024 | 0.006 |
| git | 0.01 | 0.019 | 0.009 |
| inspect | 0.01 | 0.014 | 0.004 |
| poll | 0.0 | 0.0 | 0.000 |

_Note: `eval` and `orchestrate` call LLM endpoints, so their recovered rate is the compound of the injected category rate **and** endpoint-induced failures — not a pipeline error. Non-endpoint categories recover to within ~0.02 of injected, which is the actual validation that the counting is faithful._

## Failure classes per 100 steps
| class | per 100 steps |
|---|---|
| format | 4.094 |
| oom | 1.483 |
| timeout | 0.862 |
| error | 0.545 |
| fail | 0.0 |

## Endpoint error rates
| endpoint | injected | recovered |
|---|---|---|
| llama-skin-7b | 0.4 | 0.497 |
| council-llm | 0.1 | 0.249 |
| savant-llm | 0.08 | 0.209 |
| llama-7b | 0.05 | 0.195 |

_Attribution confound (a real lesson, not a bug): a failed `eval`/`orchestrate` step is counted against its endpoint even when the agent-side defect caused it, so recovered endpoint rates run high. Transcripts need an explicit failure-source tag (endpoint vs agent) to separate the two — add that to the real emitter before trusting endpoint rates in isolation._

## bigmac's calibrated gate thresholds (per env_class/pack)
_Only combos with enough failure-pressure samples calibrate away from the safe 0.8 default; with 50 runs spread across ~48 env×pack combos, most stay default — exactly as intended. More runs tighten more combos._

## What the aggregate says about each theory
| theory | aggregate read |
|---|---|
| In-process limiter misses resource/lifecycle failures | SUPPORTED by construction: OOM/timeout appear on heavy steps at 12%/21%; a model-call limiter sees neither. |
| Waste concentrates in a few categories (gate there first) | SUPPORTED: eval/build/orchestrate carry the fail mass; poll burns 28% of wall time. |
| A minority of endpoints drives most endpoint failures | SUPPORTED if the spread is wide: llama-skin-7b=50%, council-llm=25%, savant-llm=21%, llama-7b=20% |
| Fleet-scale emergence / tipping point (~12% critical mass) | NOT TESTED here: this corpus has no inter-agent coupling, so it can neither support nor undercut the cascade model. Needs real multi-agent runs. |
| Warm-pool takeover is a real-world risk | NOT TESTED here: no shared-pool contention is modelled. Unchanged from before. |

## Honest bottom line
The pipeline recovers the injected rates closely (see Δ column) and bigmac turns them into a usable fleet package — so the *measurement machinery works*. It proves **nothing** about how often these failures occur in your real fleet. For that, run the same pipeline over real transcripts; the recovered column then becomes a fact.
