# Contributing / development

* Test-first: write one behaviour test, watch it fail for the right reason, implement the minimum.
* Network tests use only the loopback simulator (`tests/tcp_simulator.py`, independent of the client codec). No test may contact a real Quido or Home Assistant.
* Golden vectors come from the public manual with page numbers; do not derive them from the code under test.
* `python -m pytest tests -q` in a venv with `homeassistant==2026.12.0` (the minimum; add newer releases to the CI matrix once they are published). `python -m pytest tests/protocol -q` needs no Home Assistant.
* Validation tools: `hassfest` from the Home Assistant core tag matching the installed version. The HACS validator needs a public GitHub repository and runs in CI (`.github/workflows/validate.yaml`); it is not run locally. A skipped private-repository HACS job is not a test pass, and a local pass is not a pass of the remote workflow.
* Branches `agents/*`, no pushes to `main`, no secrets, no private paths in files or history.
* Documentation: [architecture.md](architecture.md) is the canonical current contract; keep [traceability.md](traceability.md) in step with real test names.

## Deterministic time in counter tests

The meter plausibility guard rejects an increment above `max_rate_hz * elapsed + 1` as a gap, where `elapsed` is the largest of the monotonic, device-uptime and wall-clock intervals. In a test that injects pulses right after a baseline or after a runtime reconstruction, the real elapsed time can be a few milliseconds, which is below what a large injected increment needs (for example a limit of 5000/s needs at least (30 − 1)/5000 = 5.8 ms for 30 pulses). A test that depends on real scheduling delay for this therefore fails intermittently on a fast machine.

* Give the samples explicit times. The HA counter tests use the scoped fixture in `tests/ha/sample_clock.py`: every `DeviceRuntime` built during the test gets a deterministic `wall` source that advances 50 ms per read and is shared across reloads, so persisted ledger wall time stays continuous. It does not freeze the event loop, Home Assistant timers, the monotonic clock or the simulator uptime.
* The counter-fixture tests with the original 250-pulse / 0.25 oracle set the sample timestamps explicitly (positive case: baseline + 1 s with uptime and wall advanced; negative case: baseline + 1 ms, which must record an `implausible` gap and count nothing). This is a timestamp seam, not a runtime clock injection.
* The expectations, the configured rate, the guard and all production code stay unchanged; a negative control with a 1 ms step fails the same tests. Do not weaken an expectation to make a timing-dependent test green.
