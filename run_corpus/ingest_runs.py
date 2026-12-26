"""Batch-ingest a directory of run transcripts: replay each through sf_process (as a live fleet
would), emit telemetry, and record per-run raw metrics. Then reduce the whole telemetry corpus
through bigmac into one fleet package.

Works on the synthetic corpus AND on real runs — any .json with the step schema
{category, cmd, outcome, cost_s, pack, endpoint, peak_gb}. The real-transcript parser used on
e2bccfe8 emits exactly this, so point --runs at a directory of parsed real runs and nothing else
changes. Raw metrics are computed straight from step outcomes, INDEPENDENT of the mechanics, so the
base rates are not contaminated by what the governor would have done."""
import argparse, glob, json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from sf_process import ProcessGovernor, HostState, TelemetryBus, FileSink, reduce_telemetry, write_package

HEAVY = {"build", "eval", "orchestrate", "train", "test"}
FAIL_CLASSES = {"oom", "timeout", "format", "error", "fail", "anchor_fail", "threshold"}


def raw_metrics(run):
    """Base rates straight from the transcript — no mechanics involved."""
    steps = run["steps"]
    m = {"run_id": run["run_id"], "env_class": run["env_class"], "steps": len(steps),
         "cost_s": 0.0, "poll_s": 0.0, "wasted_s": 0.0,
         "by_cat": {}, "fail_by_class": {}, "ep": {}}
    for s in steps:
        c, oc, cost = s["category"], s["outcome"], s.get("cost_s", 0.0)
        m["cost_s"] += cost
        bc = m["by_cat"].setdefault(c, {"n": 0, "fail": 0, "cost": 0.0})
        bc["n"] += 1; bc["cost"] += cost
        if c == "poll":
            m["poll_s"] += cost
        if oc in FAIL_CLASSES:
            bc["fail"] += 1
            m["wasted_s"] += cost
            m["fail_by_class"][oc] = m["fail_by_class"].get(oc, 0) + 1
        if s.get("endpoint"):
            e = m["ep"].setdefault(s["endpoint"], {"calls": 0, "err": 0})
            e["calls"] += 1
            if oc in FAIL_CLASSES:
                e["err"] += 1
    return m


def replay(run, bus):
    """Drive the run through the mechanics so telemetry is produced (as a live fleet would)."""
    gov = ProcessGovernor(telemetry=bus, policy_path=None)
    gov.telemetry.env_class = run["env_class"]
    gov.healer.executor = lambda action, ctx: "ok"     # assume the suggested fix is applied
    for s in run["steps"]:
        goal = s["pack"]
        host = HostState(cpu_pressure=20, mem_pressure=15)
        host.env_class = run["env_class"]
        gov.decide(s["cmd"], env=goal, host=host, pack=s["pack"], endpoint=s.get("endpoint"))
        gov.goals.start(goal)
        ok = s["outcome"] not in FAIL_CLASSES
        gov.goals.finish(goal, ok=ok, cost_s=s.get("cost_s", 0.0), resource_peak=s.get("peak_gb", 0.0))
        oc = s["outcome"]
        if oc == "oom":       gov.pressure.observe(goal, oom=1)
        elif oc == "timeout": gov.pressure.observe(goal, timeout=1)
        elif oc in FAIL_CLASSES: gov.pressure.observe(goal, fail=1)
        elif s["category"] == "poll": gov.pressure.observe(goal, poll_seconds=s.get("cost_s", 0.0))
        if not ok:
            gov.healer.heal(f'step {oc}', context=goal,
                            meta={"cost_s": s.get("cost_s", 0.0), "pressure": gov.pressure.current(goal)})
        if s.get("endpoint"):
            gov.observe_event("endpoint_error" if not ok else "endpoint_ok",
                              {"env": goal, "endpoint": s["endpoint"], "error": 0 if ok else 1})
    return gov


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default=os.path.join(os.path.dirname(__file__), "runs"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "out"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tel = os.path.join(a.out, "telemetry.jsonl")
    if os.path.exists(tel): os.remove(tel)
    bus = TelemetryBus(fleet="sf-fleet", sinks=[FileSink(tel)],
                       resolve=lambda k: {"pack": k})
    perrun = []
    files = sorted(f for f in glob.glob(os.path.join(a.runs, "*.json"))
                   if not os.path.basename(f).startswith("_"))
    for f in files:
        run = json.load(open(f))
        perrun.append(raw_metrics(run))
        replay(run, bus)
    json.dump(perrun, open(os.path.join(a.out, "perrun_metrics.json"), "w"), indent=2)

    # bigmac reduces the whole corpus into one fleet package
    from sf_process import read_jsonl
    up = reduce_telemetry(list(read_jsonl(tel)))
    paths = write_package(up, os.path.join(a.out, "fleet_package"))
    json.dump(up.summary(), open(os.path.join(a.out, "fleet_update.json"), "w"), indent=2)
    print(f"ingested {len(files)} runs -> {tel}")
    print(f"telemetry envelopes: {up.stats['by_kind']}")
    print(f"fleet package: {paths}")
    print(f"per-run metrics: {os.path.join(a.out, 'perrun_metrics.json')}")


if __name__ == "__main__":
    main()
