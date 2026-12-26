"""bigmac entrypoint — pull sf_process telemetry, reduce it, write the updated fleet package.

Usage:
  # from the JSONL mirror (works with no NATS):
  python3 -I bigmac.py --file /tmp/sf_tel.jsonl --out ./fleet_package

  # from NATS JetStream (durable pull consumer; needs nats-py + a server):
  python3 -I bigmac.py --nats nats://127.0.0.1:4222 --subject 'sf.tel.>' --max 5000 --out ./fleet_package

Writes <out>/seed_learnings.jsonl and <out>/fleet_policy.json — ship both with the next fleet build;
sf_process reads them back (SF_LEARN_FILE seed + SF_FLEET_POLICY), closing the loop."""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from sf_process.aggregator import reduce, read_jsonl, write_package


def pull_nats(url, subject, stream, durable, max_msgs, timeout):
    import asyncio, nats
    async def _go():
        nc = await nats.connect(url); js = nc.jetstream()
        try: await js.add_stream(name=stream, subjects=[subject.split(">")[0] + ">"])
        except Exception: pass
        sub = await js.pull_subscribe(subject, durable=durable, stream=stream)
        out = []
        while len(out) < max_msgs:
            try:
                msgs = await sub.fetch(min(256, max_msgs - len(out)), timeout=timeout)
            except Exception:
                break
            for m in msgs:
                out.append(json.loads(m.data.decode())); await m.ack()
            if not msgs: break
        await nc.drain(); return out
    return asyncio.run(_go())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", help="read telemetry from a FileSink JSONL")
    ap.add_argument("--nats", help="NATS url, e.g. nats://127.0.0.1:4222")
    ap.add_argument("--subject", default="sf.tel.>")
    ap.add_argument("--stream", default="SF_TEL")
    ap.add_argument("--durable", default="bigmac")
    ap.add_argument("--max", type=int, default=100000)
    ap.add_argument("--timeout", type=float, default=2.0)
    ap.add_argument("--out", default="./fleet_package")
    a = ap.parse_args()

    if a.file:
        envs = list(read_jsonl(a.file))
    elif a.nats:
        envs = pull_nats(a.nats, a.subject, a.stream, a.durable, a.max, a.timeout)
    else:
        ap.error("give --file or --nats")

    up = reduce(envs)
    paths = write_package(up, a.out)
    print(json.dumps({"reduced": up.stats, "learnings": len(up.learnings),
                      "thresholds": up.thresholds, "endpoint_profiles": up.endpoint_profiles,
                      "calibrations": up.calibrations, "wrote": paths}, indent=2))


if __name__ == "__main__":
    main()
