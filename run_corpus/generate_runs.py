"""Generate a SYNTHETIC corpus of agent-run transcripts for pipeline validation.

!!! THESE ARE NOT REAL RUNS !!!  The failure rates below are knobs *we* choose. Any base rate the
report recovers from this corpus is a restatement of these knobs, not a measurement of the world.
The corpus exists to (a) exercise ingest -> telemetry -> bigmac at scale and (b) show what the
base-rate report will look like once REAL transcripts replace it (point ingest_runs.py at those).

Each run is a JSON {run_id, env_class, steps:[...]} where a step matches the schema the real
transcript parser (used on e2bccfe8) emits:
  {i, category, cmd, outcome, cost_s, pack, endpoint, peak_gb}
"""
import argparse, json, os, random

ENV_CLASSES = ["firecracker", "firecracker", "docker", "docker", "podman",
               "cloud-hypervisor", "qemu", "kata", "gvisor", "wasm"]
PACKS = ["council", "savant", "assembler", "skinpack", "runtime", "guard"]
ENDPOINTS = ["llama-7b", "llama-skin-7b", "council-llm", "savant-llm"]

# --- the ground-truth knobs (declared, not discovered) ------------------------
INJECT = {
    # category: (weight in a run, P(failure), failure_class, cost_lo, cost_hi, uses_endpoint, heavy)
    "poll":        (0.30, 0.00, None,         30,  600,  False, False),
    "inspect":     (0.18, 0.01, "error",       1,   8,   False, False),
    "analyze":     (0.08, 0.03, "error",       2,   30,  False, False),
    "git":         (0.05, 0.01, "error",       1,   10,  False, False),
    "test":        (0.10, 0.05, "format",      10,  120, False, True),
    "build":       (0.12, 0.12, "oom",         20,  300, False, True),   # assembler OOMs
    "eval":        (0.12, 0.20, "format",      60,  900, True,  True),   # 0/24 brace defects
    "orchestrate": (0.04, 0.08, "timeout",     300, 7200,True,  True),   # savant runaways
    "train":       (0.01, 0.10, "oom",         600, 3600,False, True),
}
ENDPOINT_ERR = {"llama-skin-7b": 0.40, "council-llm": 0.10, "llama-7b": 0.05, "savant-llm": 0.08}

CATS = list(INJECT)
WEIGHTS = [INJECT[c][0] for c in CATS]


def gen_run(rng, run_id):
    env = rng.choice(ENV_CLASSES)
    packs = rng.sample(PACKS, k=rng.randint(2, 4))
    n = rng.randint(80, 240)
    steps, gt = [], {"steps": 0, "by_class": {}, "poll_s": 0.0, "ep_calls": 0, "ep_err": 0}
    for i in range(n):
        cat = rng.choices(CATS, WEIGHTS)[0]
        w, pfail, fclass, lo, hi, uses_ep, heavy = INJECT[cat]
        pack = rng.choice(packs)
        ep = rng.choice(ENDPOINTS) if uses_ep else None
        cost = round(rng.uniform(lo, hi), 1)
        outcome = "ok"
        # endpoint flakiness can independently cause an eval format-fail
        ep_bad = uses_ep and rng.random() < ENDPOINT_ERR.get(ep, 0.05)
        if rng.random() < pfail or ep_bad:
            outcome = fclass or "error"
            if outcome == "timeout":
                cost = round(rng.uniform(hi * 0.8, hi), 1)   # ran to the TTL cap
        peak = round(rng.uniform(1.0, 8.0), 1) if heavy else 0.0
        if outcome == "oom":
            peak = round(rng.uniform(6.5, 9.0), 1)
        steps.append({"i": i, "category": cat, "cmd": _cmd(cat, pack),
                      "outcome": outcome, "cost_s": cost, "pack": pack,
                      "endpoint": ep, "peak_gb": peak})
        gt["steps"] += 1
        if cat == "poll": gt["poll_s"] += cost
        if uses_ep:
            gt["ep_calls"] += 1
            gt["ep_err"] += 1 if ep_bad else 0
        if outcome != "ok":
            gt["by_class"][outcome] = gt["by_class"].get(outcome, 0) + 1
    return {"run_id": run_id, "env_class": env, "packs": packs, "steps": steps}, gt


def _cmd(cat, pack):
    return {"poll": "sleep 120", "inspect": "tail -n 50 run.log", "analyze": "python -c analyze",
            "git": "git commit -am wip", "test": "pytest -q",
            "build": f"diff2stapp {pack}_assembler", "eval": f"agent_eval run_r {pack}",
            "orchestrate": f"sfstack {pack} savant council", "train": f"train {pack} lora"}[cat]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=50)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "runs"))
    a = ap.parse_args()
    rng = random.Random(a.seed)
    os.makedirs(a.out, exist_ok=True)
    agg = {"runs": 0, "steps": 0, "poll_s": 0.0, "by_class": {}, "ep_calls": 0, "ep_err": 0,
           "injected_rates": {c: INJECT[c][1] for c in CATS}, "endpoint_err": ENDPOINT_ERR}
    for k in range(a.n):
        run, gt = gen_run(rng, f"run-{k:03d}")
        json.dump(run, open(os.path.join(a.out, f"{run['run_id']}.json"), "w"))
        agg["runs"] += 1; agg["steps"] += gt["steps"]; agg["poll_s"] += gt["poll_s"]
        agg["ep_calls"] += gt["ep_calls"]; agg["ep_err"] += gt["ep_err"]
        for c, v in gt["by_class"].items():
            agg["by_class"][c] = agg["by_class"].get(c, 0) + v
    json.dump(agg, open(os.path.join(a.out, "_ground_truth.json"), "w"), indent=2)
    print(f"wrote {a.n} SYNTHETIC runs to {a.out} ({agg['steps']} steps); ground truth in _ground_truth.json")


if __name__ == "__main__":
    main()
