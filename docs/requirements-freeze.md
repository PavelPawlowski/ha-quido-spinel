# Approved requirements freeze

Owner: Pavel Pawlowski. Architecture owner: Dommel. This document is the approved scope and the fixed numeric choices of the integration in their current form. The behaviour contract is [design.md](design.md). The historical approval records (`architecture-v5-approved-*`) are listed at the end of the design; where they differ from this document, this document applies.
The approvals do not turn hardware assumptions into verified facts, and none authorises a real-device operation during development.

## Approved scope and fixed choices

- Pure Python Home Assistant custom integration, domain `quido_spinel`. No .NET, broker, add-on or sidecar.
- Only **Quido ETH** (Spinel format 97 over TCP), Quido in TCP-server mode with Home Assistant as TCP client. No UDP and no Quido TCP-client mode; USB, RS232/RS485, WIFI and other families are rejected.
- Inputs: binary sensors with every Home Assistant-supported `BinarySensorDeviceClass` and none, independent inversion; button gestures; hardware pulse counters and selected derived sensors; temperature on supported slots.
- Native outputs: switch, on/off light, on/off fan, on/off siren, simple valve (ON = open, OFF = closed, no position) and a hardware-timed pulse button. No lock/cover, tones, speed, brightness or fictitious position feedback.

- Channel configuration export/import (0.1.8): the options flow exports the Home Assistant integration settings of **all** inputs and outputs as YAML (copy from a text box; no download is offered) and imports **any subset** of channels from pasted text or, when `file_upload` is loaded, an uploaded file, with a JSON Schema for editors. A listed channel replaces that channel's whole setting; unlisted channels are untouched; channels above the target's counts are skipped with an explicit warning; names and areas of the channel **devices** are transferred by area name (areas must exist, none is created, empty removes). Never included: `entity_id`, address/credentials, live states, counter values/history, poll interval, notification policy. The import is validated, previewed and explicitly confirmed (an additional confirmation for a new or changed managed counter edge), is rejected as stale if the situation changed, and ends with **one** standard reload after any real change (including only names/areas), none for a no-op or skipped-only file. The import itself sends no hardware instruction; the reload may apply the existing separately opted-in behaviour, which the preview lists. It is not a transaction; failures are reported truthfully, and the Home Assistant `Store` swallowed-write limitation is accepted with no durability guarantee. See design §18.
- Device replacement and identity (0.1.10): implements the behaviour of the owner's task brief (not a separately dated approval): stable per-entry logical id for every Home Assistant identity, physical fingerprint verified on every connection and used for duplicate protection (also under races); address reconfigure of the same unit while its own live connection holds the single-client endpoint; a separate replacement wizard (read-only preview, fingerprint + capability validation, re-confirmation against changed target/ownership, physical effects shown, one reload after explicit confirmation using the existing reconnect policies); same-model swaps keep entity ids, devices, names, areas, disabled state and device-trigger references; different models match channels by direction and index, extra channels are created normally and nothing is deleted automatically; meters keep totals, take a fresh baseline on the new device and record one data gap; multi-store failures are reported truthfully. The migration of the owner's disposable private development installation is waived (it is removed and added again); entries created before 0.1.10 (no logical id) are **unsupported for replacement** and no migration of them is provided or approved. The wizard itself sends no hardware instruction (see [replacement.md](replacement.md), design §19). Recorded decisions: (1) technical design choice: `entry.unique_id` stays the physical fingerprint (updated by the wizard; Home Assistant-native duplicate/race detection), stable identities use the logical id (design §3); (2) owner decision: with unusable storage relay restore and managed counter-edge writes stay blocked, notification management may still write when `automatic`; no new recovery workflow, no claim of safe automatic recovery, rare complex recoveries deferred to a future release.
- Pending bootstrap: a persistent output waiting for a fresh identity and hardware read keeps its available entity with a live state and a `pending_bootstrap` attribute, refuses relay commands with an informative error and is released by the next verified reconnect or reload; **no automatic retry** is added.

| Setting | Range / values | Default | Notes |
| --- | --- | --- | --- |
| Number of levels N (stored key `max_clicks`) | integer 1..10 | 4 | one shared setting for click counts 1..N and progressive hold levels 1..N |
| Hold step T | new choice 100..10000 ms, step 10 | 250 | milestones T, 2T, … N×T, once each; the runtime still accepts a stored 50..10000 (a hold below 100 was never deployed; the form does not offer it) |
| Multiclick gap (release → next press) | new choice 100..1000 ms, step 10 | 200 | a stored 50, 60, 70, 80 or 90 ms stays valid and exact; strict validation, no rounding |
| Gesture event format | `quido`, `home_assistant` | `quido` | per input; vocabulary of the event entity only |
| General poll interval | 5..300 s | 30 | inputs, outputs, temperature |
| Hardware-counter poll interval | 1..60 s | 5 | only active counter channels; nothing polled without any |
| Pulse length | 0.5..127.5 s, step 0.5 | — | hardware ticks of 0.5 s |
| Pulse mode (per output) | `wait`, `restart` | `wait` | |
| Counter maximum edge rate | 0.001..10000 edges/s | 50 | used for plausibility/wrap evidence |
| Rate calculation window / timeout (per counter input) | 10..3600 s, whole seconds (120 = 2 min) | 60 | pulse rate / power / flow estimator, see design §15; missing in existing entries means 60; changing it restarts only that estimator and writes nothing to the Quido |
| Notification management (per device) | `preserve`, `automatic` | `preserve` | |
| Counter management (per counter input) | `preserve`, `managed` | `preserve` | `managed` needs `counter_edge` rising/falling/both and an explicit confirmation |
| Output authority | Home Assistant, Device | Home Assistant | |
| YAML document size / structure (engineering choice, not an owner decision) | `format_version` 1; at most 512 KiB; text up to 255 characters; inputs 1..255, outputs 1..127, counter profile on inputs 1..60 | — | per-channel value ranges are listed in [import-export.md](import-export.md) |

Gesture boundary rules: gap equality starts a new series; release exactly T is long; the N-th short release completes immediately; a long press cancels an unfinished short series.

- Minimum Home Assistant **2026.12.0** (child-device API, native button triggers); tested on the real core and Python 3.14. No maximum version is enforced; a later Home Assistant needs its own execution before it is claimed.
- Offline: new commands are rejected; the persisted requested target is retained and restored only after a verified same product/serial identity and a fresh readback. No offline queue.
- MIT licence, copyright Pavel Pawlowski; no copying or translation of third-party proprietary code.
- Notification policy: per-device `notification_management`, exactly `preserve` (default, read-only, also for missing legacy fields) or explicit `automatic` (only the controlled `0x10`/`0x15` management of design §14). The opt-in never grants relay, filter, counter, network or unlock configuration. Leaving `automatic` leaves the device settings in place, with no hidden restore.
- Counter edge: only an explicitly confirmed per-input `managed` intent may send a single-channel `0x6A`, with a durable pending marker before the write (design §15). The direction ruling between contradicting manual captions is in [protocol.md](protocol.md).
- Counter continuity requires persisted semantic-generation evidence; unversioned reconstruction takes a conservative gap and baseline without changing totals or the hardware (design §15).
- The CI HACS job runs only for a public repository; hassfest, the tests, their pins and commands stay enabled and unchanged. A skipped private HACS job is not a test pass. Deterministic CI counter fixtures keep the original 250 / 0.25 oracle and the production rate bound.

## Non-negotiable contracts

One config entry and one TCP session per physical product/serial. Parent physical device and real child devices per input/output/temperature slot with stable ids across profile/type/name changes; child area/name overrides are preserved and device triggers route to the child. Composition is not via_device connectivity.

Validate the complete bounded Frame97 including checksum/address/SIG/ACK/schema before any mutation, pending completion or liveness. One reader, one in-flight request broker, epoch isolation, SIG quarantine. Full and single notifications are supported. A read-only snapshot or poll never invents gesture edges. Gestures cancel and become UNARMED on disconnect/reconfigure, wait for a known release and are never replayed.

Persistent requested state is separate from readback. Versioned Store, save-before-send, generation/epoch checks, atomic meter checkpoint + total, explicit crash/failure windows. Persistent conflicts latch across restart. Mode/authority transitions are fail-closed and send no incidental output action. Disabling a child suspends writes and gestures; hiding an entity alone does not.

Names: Home Assistant user name > first imported Quido name > translated EN/CS fallback with the physical index. A reload never overwrites user names; no hardware name writes. One writable native entity per output.

Pulse: hardware timed command `0x23`, once, no Home Assistant sleep + OFF; pulse state is RAM-only (nothing stored; a restart forgets it, owner-accepted); `wait` mode rejects a known ON/active pulse; no uncertain retry, offline queue or restart replay. An unverified pulse is released by verification or an explicit confirmation that sends nothing. Never OFF-all on unload/remove. A press overlapping the previous press's own send/ACK window is refused in both modes (**open owner decision: reject or queue**).

Counters read the hardware without zero/subtract and never count notifications. Respect supported channels/width/mode. Reset, wrap, multiple-wrap ambiguity and quality gaps are admitted, including a higher raw value after an outage. Rate uses real sample timestamps and the configured bounds; coefficient epochs preserve historical converted increments. No false lifetime total. Temperature uses the proper unit/status validity and isolates a failure to its own group.

## Evidence and authority gates

A substantive conflict between the contract and the implementation goes to the architecture owner with exact evidence, never as a silent narrowing. [traceability.md](traceability.md) names real tests and marks the remaining limitations. Physical DEV, 50/100 ms timing, real contact/pulse behaviour, Energy Dashboard operation and public Marketplace installation are not simulated passes.

Development is local only. No live Home Assistant or Quido connections, APIs, SSH, logs, restarts, deployment or physical actions. All network device tests use the explicit loopback TCP simulator. Public manuals and package downloads are allowed. Private exports, addresses, serials, community strings, keys and third-party code never enter source, fixtures, logs or releases. Hardware reconfiguration and operational changes in Home Assistant need separate explicit approval.
Work uses `agents/*` branches with an independent review; no push to `main`, force push, approve or merge by the implementing agents.

## DEV model

The ordered DEV model is **QUIDO ETH 30/3** (confirmed by the owner). Actual firmware, IP and thermometer count are unverified. Purpose: development; this is not permission to migrate, reconnect or contact production. Capability detection stays generic; 30/3 is not hard-coded, and synthetic 30/3 fixtures are labelled as not the actual DEV identity.

## Approval log

| Date | Approved |
| --- | --- |
| 2026-11-29 | shared N, per-device notification management, deterministic CI fixture, public-only HACS guard, confirmed DEV model, per-input counter-edge management with the durable reset boundary |
| 2026-12-02 | gestures from live notifications, independent counter polling, storage economy, shutdown gate; Quido ETH only |
| 2026-12-03 | RAM-only pulse state, fast verification, pulse `restart` mode; gesture event formats, gap default 200 / new minimum 100, minimum Home Assistant 2026.12.0 |
| 2026-12-04 | pulse-rate / power / flow estimator: per-input window 60 s, unknown until a baseline and a detected increase, exact 0 only after a full window of verified continuous reads, RAM-only, no hardware write (design §15; the numeric range 10..3600 s is a documented engineering choice) |
