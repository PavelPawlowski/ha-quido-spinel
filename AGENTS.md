# AGENTS.md — ha-quido-spinel (root)

<!-- SCOPE-MARKER: QUIDO-ROOT-AGENTS-V1 -->

Home Assistant custom integration `quido_spinel` for Papouch Quido I/O modules (Spinel format 97 over TCP,
Quido in **TCP server** mode). Pure Python, no add-on, no broker, no .NET. MIT; the current version is in `custom_components/quido_spinel/manifest.json`.

## Where things are
- `custom_components/quido_spinel/` — the integration (scope: see its `AGENTS.md`).
  - `protocol/` — pure frame/stream/message/TCP layer (own `AGENTS.md`).
- `tests/` — unit, loopback-simulator and real-Home-Assistant tests (own `AGENTS.md`).
- `docs/` — public design, protocol, installation, recovery, support and traceability docs (own `AGENTS.md`).
- `docs/requirements-freeze.md` — approved scope and fixed numeric choices. It outranks everything below.
- `docs/design.md` — the canonical, binding current design contract (invariants listed there); it contains the approved deltas below in merged form.
- `docs/architecture-v5-approved-delta-0.1.1.md` — historical approval record (shared N, notifications, CI/HACS); merged into `docs/design.md`, which applies where they differ. Later records: `…-delta-0.1.2.md` (gestures from live notifications, counter polling, storage economy, shutdown) and `…-delta-0.1.3.md` (RAM-only pulse state, fast verification, `restart` mode).
- `docs/architecture-v5-approved-counter-delta-0.1.1.md` — historical approval record, merged into `docs/design.md` §15; additionally approved explicit per-channel counter-edge management, source contradiction resolution and durable reset-window boundary. Neither delta authorizes real-device development operations.

## Hard rules (every scope)
1. No connection to any real Quido or Home Assistant instance. Network tests use the loopback simulator only
   (`tests/tcp_simulator.py`). No scanning, SSH, live APIs, restarts, deployment or relay actions.
2. Hardware write permissions are narrowly separate: explicit output ON/OFF (0x20) and one timed pulse (0x23) via the output controller; notification 0x10/0x15 only under persisted per-device `automatic` opt-in, checked identity/capabilities/concrete ADR and the approved v5 delta. Default `preserve` never writes notification settings. Counter0x6A is additionally allowed ONLY under separately confirmed per-input managed intent, durable pending/reset boundary and the approved counter delta. No selector0, counter reset/subtract/filter, units, names, reset, network, unlock or other configuration writes. Development still uses loopback only; no real hardware operation is authorized.
3. Never commit private data: addresses, serials, community strings, tokens, private file paths, raw exports.
4. Git: work on `agents/*` branches only; never push, force push, merge, approve or touch `main` unless explicitly told.
5. Do not copy or translate third-party proprietary code. Golden vectors come from the
   public manual only, with page provenance (`tests/fixtures/manual_vectors.py`).
6. Do not weaken a test or the simulator to make a suite green. A test that disagrees with the contract is a finding.

## Core invariants (details in `docs/design.md`)
- Validate the *complete* frame (length, CR, checksum, sender address, SIG, ACK, schema) before any state change,
  pending completion or liveness refresh. One reader, one in-flight request, connection epochs.
- Requested state (persisted target) is separate from hardware readback. Save before send; save failure = no send.
- Pulse: one hardware `0x23`, never retried or replayed; pulse state is RAM-only (nothing stored, a restart forgets it, owner-accepted), explicit recovery.
- Gestures come only from live validated notifications; polls/snapshots never create presses.
- Counters: never reset/subtract hardware counters; atomic checkpoint+total save, explicit reset/wrap/gap handling. Only the separately approved managed edge path may write0x6A, with durable pending-before-send and conservative recovery.
- Parent device + real child devices per channel (`ChildDeviceInfo`), never `via_device` as composition.
- Names: Home Assistant user name > first imported hardware name > translated fallback with physical index.

## Working in this repository (instruction discovery)
Start the agent session **at the repository root**. Root rules are then loaded at start, and reading a file inside a scope (for example one source file under
`custom_components/quido_spinel/protocol/`) lazily loads that scope's `AGENTS.md` through its `CLAUDE.md` wrapper. A session started *directly* inside a subdirectory
was observed to load that directory's own `AGENTS.md` but **not** the ancestor ones, so do not rely on that. The scope marker comments inside the files are HTML comments and are
stripped from what the CLI delivers; their absence in a session says nothing — check that the rules themselves (for example the hard rules above) are in context.
Rules are guidance, not a sandbox or access control, and no token-saving is promised.

## Commands that exist today
```
# real Home Assistant core is required for tests/ha; pin via a venv with homeassistant==2026.12.0 (the minimum supported release)
python -m pytest tests -q                 # whole suite (pyproject.toml sets pythonpath and asyncio mode)
python -m pytest tests/protocol -q        # pure protocol layer, no Home Assistant needed
python -m pytest tests/ha -q              # real HA core + loopback simulator
```
There is no lint/format command configured in this repository; do not claim one.

## Roles
Dommel designs and coordinates, Claude Sonnet implements, Codex reviews independently, Pavel approves and merges.
This file is guidance, not an access control or a sandbox.
