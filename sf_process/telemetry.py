"""Telemetry: stream learnings, decisions, pressure, heals and goal metrics out as structured
envelopes on NATS subjects, so the local bigmac aggregator can pull, analyse and fold them back
into the updated fleet package (agents, LLM endpoints, specialized packs).

Design:
  * One flat ENVELOPE schema (v1) every mechanic emits — bigmac parses one shape.
  * A SUBJECT taxonomy ordered kind-first so bigmac can wildcard either by kind
    (`sf.tel.learning.>`) or by pack/env (`sf.tel.*.*.council.>`).
  * Pluggable SINKS: NatsSink (JetStream, optional nats-py) for the real bus; FileSink (JSONL) and
    MemorySink for offline/dev/test. The bus NEVER blocks or raises into the governor — a sink that
    fails is dropped to the fallback and noted.

NATS is an OPTIONAL dependency. With no server and no nats-py, the bus degrades to FileSink and
everything still works; bigmac can reduce the JSONL just as it reduces a live pull."""
from __future__ import annotations
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field

ENVELOPE_VERSION = 1
DEFAULT_PREFIX = "sf.tel"
DEFAULT_STREAM = "SF_TEL"
KINDS = ("learning", "decision", "pressure", "heal", "goal", "endpoint")

_TOK = re.compile(r"[^a-zA-Z0-9_]+")


def _tok(s: str) -> str:
    """NATS subject token: safe chars only, never empty, never a wildcard."""
    s = _TOK.sub("-", str(s or "na")).strip("-") or "na"
    return s


def subject(prefix, kind, env_class, pack, agent) -> str:
    return ".".join([prefix, _tok(kind), _tok(env_class), _tok(pack), _tok(agent)])


def envelope(kind, data, *, fleet, env_class, pack, agent, endpoint=None, ts=None) -> dict:
    return {
        "v": ENVELOPE_VERSION,
        "ts": ts if ts is not None else time.time(),
        "kind": kind,
        "fleet": fleet,
        "env_class": env_class,       # firecracker | docker | podman | cloud-hypervisor | qemu | kata | gvisor | wasm | ...
        "pack": pack,                 # specialized agent pack (council, savant, skinpack, ...)
        "agent": agent,               # agent / goal / step id
        "endpoint": endpoint,         # llm endpoint id, if this concerns one
        "data": data,
    }


# --------------------------------------------------------------------------- sinks
class MemorySink:
    def __init__(self): self.events = []
    def publish(self, subj, env): self.events.append((subj, env))
    def close(self): pass


class FileSink:
    """Append-only JSONL; each line is `{"subject":..., "env":...}`. bigmac can tail or batch-read."""
    def __init__(self, path): self.path = path; os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    def publish(self, subj, env):
        with open(self.path, "a") as f:
            f.write(json.dumps({"subject": subj, "env": env}) + "\n")
    def close(self): pass


try:
    import nats  # nats-py
    HAVE_NATS = True
except Exception:
    HAVE_NATS = False


class NatsSink:
    """Publishes to JetStream on a background asyncio loop so the sync governor never blocks.

    bigmac side pulls durably:  js.pull_subscribe("sf.tel.>", durable="bigmac", stream="SF_TEL").
    If nats-py is absent or connect fails, raises in __init__ so the bus falls back to FileSink."""
    def __init__(self, servers="nats://127.0.0.1:4222", prefix=DEFAULT_PREFIX,
                 stream=DEFAULT_STREAM, connect_timeout=2.0, jetstream=True):
        if not HAVE_NATS:
            raise RuntimeError("nats-py not installed")
        import asyncio
        self.prefix, self.stream, self.jetstream = prefix, stream, jetstream
        self._loop = asyncio.new_event_loop()
        self._thr = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thr.start()
        self._nc = self._run(self._connect(servers, connect_timeout))
        self._js = self._run(self._nc.jetstream()) if jetstream else None
        if jetstream:
            try:
                self._run(self._js.add_stream(name=stream, subjects=[f"{prefix}.>"]))
            except Exception:
                pass  # stream may already exist

    async def _connect(self, servers, timeout):
        return await nats.connect(servers, connect_timeout=timeout, max_reconnect_attempts=-1)

    def _run(self, coro):
        import asyncio
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=5)

    def publish(self, subj, env):
        payload = json.dumps(env).encode()
        async def _pub():
            if self._js: await self._js.publish(subj, payload)
            else:        await self._nc.publish(subj, payload)
        import asyncio
        asyncio.run_coroutine_threadsafe(_pub(), self._loop)   # fire-and-forget, non-blocking

    def close(self):
        try: self._run(self._nc.drain())
        except Exception: pass
        self._loop.call_soon_threadsafe(self._loop.stop)


# --------------------------------------------------------------------------- the bus
@dataclass
class TelemetryBus:
    """Fan-out to sinks with a fixed default scope; per-emit overrides allowed."""
    fleet: str = "sf-fleet"
    env_class: str = "unknown"
    prefix: str = DEFAULT_PREFIX
    sinks: list = field(default_factory=list)
    resolve: object = None                 # optional callable(key)->{pack,agent,env_class,endpoint}
    count: int = 0
    dropped: int = 0

    def emit(self, kind, data, *, key=None, pack=None, agent=None, env_class=None, endpoint=None):
        sc = self.resolve(key) if (self.resolve and key is not None) else {}
        pack = pack or sc.get("pack") or "default"
        agent = agent or sc.get("agent") or (key if key is not None else "na")
        env_class = env_class or sc.get("env_class") or self.env_class
        endpoint = endpoint or sc.get("endpoint")
        env = envelope(kind, data, fleet=self.fleet, env_class=env_class,
                       pack=pack, agent=agent, endpoint=endpoint)
        subj = subject(self.prefix, kind, env_class, pack, agent)
        for s in list(self.sinks):
            try:
                s.publish(subj, env)
            except Exception:
                self.dropped += 1
        self.count += 1
        return subj, env

    def close(self):
        for s in self.sinks:
            try: s.close()
            except Exception: pass


def build_bus(fleet="sf-fleet", env_class="unknown", prefix=DEFAULT_PREFIX,
              nats_url=None, file_path=None, resolve=None) -> TelemetryBus:
    """Construct a bus from config. Prefers NATS; always keeps a FileSink fallback so nothing is lost.

    nats_url: e.g. 'nats://127.0.0.1:4222' (or env SF_NATS_URL). file_path: JSONL fallback/mirror."""
    nats_url = nats_url or os.environ.get("SF_NATS_URL")
    sinks = []
    if nats_url:
        try:
            sinks.append(NatsSink(nats_url, prefix=prefix))
        except Exception as e:
            print(f"[sf_process.telemetry] NATS unavailable ({e}); using file fallback")
    if file_path or not sinks:
        sinks.append(FileSink(file_path or os.environ.get("SF_TEL_FILE", "/tmp/sf_tel.jsonl")))
    return TelemetryBus(fleet=fleet, env_class=env_class, prefix=prefix, sinks=sinks, resolve=resolve)
