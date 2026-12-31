"""sf_process â€” resource-aware, self-healing, learning process mechanics for the SF agent fleet.

Attaches to any environment (VM / container / wasm) through the IAIso Layer 0 governor's plugin
hooks, or runs standalone. Five mechanics: a decision gate, process-pressure generation, self-heal,
a learning loop, and goal/efficiency metrics."""
from .mechanics import (classify, decide, classify_error, recover,
                        HostState, RUN, SMOKE_FIRST, DEFER, STOP)
from .pressure import PressureGenerator, physical_ratios
from .goals import GoalMetrics
from .learning import Learner, seeded
from .healer import SelfHealer
from .telemetry import (TelemetryBus, MemorySink, FileSink, NatsSink, build_bus,
                        envelope, subject, HAVE_NATS)
from .aggregator import reduce as reduce_telemetry, read_jsonl, write_package, FleetUpdate
from .plugin import ProcessGovernor, register

__all__ = ["classify", "decide", "classify_error", "recover", "HostState",
           "RUN", "SMOKE_FIRST", "DEFER", "STOP",
           "PressureGenerator", "physical_ratios", "GoalMetrics", "Learner", "seeded", "SelfHealer",
           "TelemetryBus", "MemorySink", "FileSink", "NatsSink", "build_bus",
           "envelope", "subject", "HAVE_NATS",
           "reduce_telemetry", "read_jsonl", "write_package", "FleetUpdate",
           "ProcessGovernor", "register"]
__version__ = "0.3.0"
