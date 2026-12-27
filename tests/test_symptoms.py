"""Does this match what you're seeing?  —  sf-process-governor symptom reproduction.

    python -m pytest tests/test_symptoms.py -q
    python tests/test_symptoms.py

Uses the real public API on small example inputs you can edit to match your own case.
"""
import sf_process as proc

def check_symptom_expensive_eval_runs_before_a_smoke_test():
    """SYMPTOM: a full eval ran ten minutes then failed 0/24 before anyone smoke-tested it."""
    d = proc.ProcessGovernor().decide("python train_eval.py")
    assert d == proc.SMOKE_FIRST
    return d

def check_symptom_oom_and_timeout_build_pressure():
    """SYMPTOM: OOM/timeout recur and nothing escalates."""
    pg = proc.PressureGenerator()
    base = pg.current("job")
    pg.observe("job", oom=1, timeout=1)
    after = pg.current("job")
    assert after > base
    return base, after


# --- pytest entry points (assertions live in the check_* functions above) ---
def test_symptom_expensive_eval_runs_before_a_smoke_test():
    check_symptom_expensive_eval_runs_before_a_smoke_test()
def test_symptom_oom_and_timeout_build_pressure():
    check_symptom_oom_and_timeout_build_pressure()


if __name__ == "__main__":
    print("=" * 72)
    print("sf-process-governor — do these symptoms match yours?")
    print("=" * 72)
    d = check_symptom_expensive_eval_runs_before_a_smoke_test()
    print("\n[1] 'A full eval ran 10 minutes then failed 0/24.'")
    print(f"    decide('python train_eval.py') -> {d}  -> run a 2-episode smoke first, not the full job")
    base, after = check_symptom_oom_and_timeout_build_pressure()
    print("\n[2] 'OOM/timeout recur and nothing escalates.'")
    print(f"    observe(oom=1, timeout=1) -> pressure {base} -> {after}  -> the governor can now defer/stop")
    print("\nEdit the inputs above to match your own case and re-run.")
    print("ALL CHECKS PASSED - demonstrated on these example inputs.")
    print("(The control fired on these cases; engineering validity, not a field-efficacy claim.)")
