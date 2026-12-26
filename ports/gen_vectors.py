#!/usr/bin/env python3
"""Generate cross-language conformance vectors from the REFERENCE Python implementation.

Two interop surfaces every port must reproduce byte/bit-exact:

  SUBJECT  the NATS subject tokenizer `telemetry.subject(prefix,kind,env_class,pack,agent)`.
           A mixed-language fleet must publish on the exact subject bigmac subscribes to.

  PRESSURE the weighted signal->scalar sum from `pressure.PressureGenerator.observe` (one
           observation from a zero baseline): add = sum(W[sig]*value ...), p = min(1.0, add).
           Every language's process-pressure must agree or the gate trips inconsistently.

Output is a TAB-separated file (vectors.tsv) so ports need no JSON parser, plus vectors.json
for humans. Lines:
  REF      prefix  kind  env_class  pack  agent  stays blank  -> documents the reference consts
  SUBJECT  prefix  kind  env_class  pack  agent  =>  expected_subject
  PRESSURE error retry fail oom timeout poll_seconds resource_ratio stall_seconds => add6 p4
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sf_process"))
# import the reference modules directly (no package install needed)
import importlib.util


def _load(mod, path):
    spec = importlib.util.spec_from_file_location(mod, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[mod] = m          # dataclasses resolves string annotations via sys.modules
    spec.loader.exec_module(m)
    return m


tel = _load("telemetry", os.path.join(HERE, "..", "sf_process", "telemetry.py"))
pre = _load("pressure", os.path.join(HERE, "..", "sf_process", "pressure.py"))

SUBJECT_CASES = [
    ("sf.tel", "learning", "firecracker", "council", "agent-7"),
    ("sf.tel", "goal", "docker", "savant", "goal_42"),
    ("sf.tel", "pressure", "cloud-hypervisor", "skinpack", "step/19"),
    # hostile: wildcards must be neutralised, never leak into the subject taxonomy
    ("sf.tel", "heal", "qemu", "*", ">"),
    ("sf.tel", "endpoint", "wasm", "llm.endpoint", "llama-skin-7b"),
    # empties -> "na"
    ("sf.tel", "", "", "", ""),
    # unicode + punctuation collapse to a single dash, trimmed
    ("sf.tel", "de cision", "kata!!", "a..b", "  spaced  "),
    ("sf.tel", "learning", "gVisor", "Council_Pack", "A7"),
    # leading/trailing junk stripped
    ("sf.tel", "--kind--", "__env__", "pack#1", "@agent@"),
    ("x", "k", "e", "p", "a"),
]

# cover each weight individually + combos + a clamp-tripping case
PRESSURE_CASES = [
    dict(error=1),
    dict(retry=1),
    dict(fail=1),
    dict(oom=1),
    dict(timeout=1),
    dict(poll_seconds=120.0),
    dict(resource_ratio=1.5),
    dict(resource_ratio=0.5),          # below budget -> contributes 0
    dict(stall_seconds=300.0),
    dict(error=2, retry=3, fail=1),
    dict(oom=1, timeout=1, poll_seconds=90.0, resource_ratio=2.0, stall_seconds=600.0),  # clamps to 1.0
    dict(error=0, retry=0),            # nothing -> 0.0
]

SIG_ORDER = ["error", "retry", "fail", "oom", "timeout", "poll_seconds", "resource_ratio", "stall_seconds"]


def pressure_add(sig):
    W = pre.W
    return (W["error"] * sig.get("error", 0) + W["retry"] * sig.get("retry", 0)
            + W["fail"] * sig.get("fail", 0) + W["oom"] * sig.get("oom", 0)
            + W["timeout"] * sig.get("timeout", 0)
            + W["poll_minute"] * (sig.get("poll_seconds", 0.0) / 60.0)
            + W["resource_over"] * max(0.0, sig.get("resource_ratio", 0.0) - 1.0)
            + W["stall_minute"] * (sig.get("stall_seconds", 0.0) / 60.0))


def main():
    tsv, js = [], {"weights": pre.W, "decay": pre.DECAY, "subject": [], "pressure": []}
    # document reference constants as a comment-ish REF line (ports ignore it)
    tsv.append("\t".join(["#WEIGHTS"] + [f"{k}={v}" for k, v in pre.W.items()]))

    for (prefix, kind, env, pack, agent) in SUBJECT_CASES:
        out = tel.subject(prefix, kind, env, pack, agent)
        tsv.append("\t".join(["SUBJECT", prefix, kind, env, pack, agent, "=>", out]))
        js["subject"].append(dict(prefix=prefix, kind=kind, env_class=env, pack=pack, agent=agent, expected=out))

    for sig in PRESSURE_CASES:
        add = pressure_add(sig)
        p = min(1.0, add)
        row = ["PRESSURE"] + [repr(float(sig.get(k, 0.0))) if k in ("poll_seconds", "resource_ratio", "stall_seconds")
                              else str(int(sig.get(k, 0))) for k in SIG_ORDER]
        row += ["=>", f"{add:.6f}", f"{p:.4f}"]
        tsv.append("\t".join(row))
        js["pressure"].append(dict(signals={k: sig.get(k, 0) for k in SIG_ORDER},
                                   add=round(add, 6), p=round(p, 4)))

    with open(os.path.join(HERE, "conformance", "vectors.tsv"), "w") as f:
        f.write("\n".join(tsv) + "\n")
    with open(os.path.join(HERE, "conformance", "vectors.json"), "w") as f:
        json.dump(js, f, indent=2)
    print(f"wrote {len(js['subject'])} subject + {len(js['pressure'])} pressure vectors")


if __name__ == "__main__":
    os.makedirs(os.path.join(HERE, "conformance"), exist_ok=True)
    main()
