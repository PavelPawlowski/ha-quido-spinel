# AGENTS.md — tests

<!-- SCOPE-MARKER: QUIDO-TESTS-AGENTS-V1 -->

- `tcp_simulator.py` is a **loopback-only** simulator with its *own* frame builder: it must not import the client codec.
- `fixtures/manual_vectors.py` — hard-coded public manual vectors with page provenance. No private dumps, no real serials or addresses.
- `fake_clock.py`, `fake_store.py`, `fake_link.py` — deterministic doubles. Timing tests use the fake clock, never wall-clock sleeps.
- `ha/` — real Home Assistant core through `tests/ha/harness.py` (no `pytest-homeassistant-custom-component` release is used; the pinned Home Assistant is 2026.12.0).
- Work test-first: one behaviour per slice, observe a behavioural failure, then the minimal implementation. Keep failed attempts in the evidence logs.
- Never soften an oracle or the simulator to get green. Never add a test target other than `127.0.0.1`.
- Run: `python -m pytest tests -q` (tests/ha needs the pinned Home Assistant release installed).
- Traceability of A01–A23 to concrete tests is in `docs/technical/traceability.md`; keep it in step with test names.
