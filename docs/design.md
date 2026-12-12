# Design contract

This is the **canonical, current design contract** of the integration. Binding scope and fixed numbers: [requirements-freeze.md](requirements-freeze.md).
The `architecture-v5-approved-*` documents are historical approval records (see [their index](#approval-records)); everything they approved and the code implements is stated here.
Where hardware behaviour is unknown this document says so; assumptions are never presented as verified facts.

## 1. Architecture

```
Quido (TCP server) <-> QuidoConnection (one reader, one in-flight request, epochs)
        -> frame/stream validation -> typed message parsers
        -> DeviceRuntime (bootstrap, poll cycle, freshness groups, notifications)
              -> OutputController (targets, readback, RAM-only pulse state)  <-> QuidoStorage (versioned Store document)
              -> GestureEngine per input, MeterTracker per counter
        -> immutable DeviceState -> entities (should_poll = False)
```

One config entry = one physical Quido = one TCP session = one runtime. No UDP, no Quido-as-client, no add-on, no broker.
Typed runtime lives in `entry.runtime_data`.

## 2. Transport and protocol (A01, A04)

* Frame 97: `PRE FRM NUM(2) ADR SIG INST|ACK DATA SUM CR`; checksum is mandatory (also over TCP), error detection only.
* A frame is accepted only after: bounded length (≤ 1024 bytes), `NUM ≥ 5` and exact length, CR, checksum, sender address ≤ 0xFD and
  equal to the expected one (once the address is known; the setup probe has none yet), ACK range, and, for a response, the SIG of the single pending request and the instruction schema. Only then may
  it complete a request, update liveness or reach a notification handler. Anything else is counted and ignored.
* TCP reads are fragments: the decoder buffers, resynchronises to the next `2A 61`, rejects an implausible `NUM` before waiting for its
  payload, and the session is closed after a run of invalid frames. Incomplete frames time out.
* One reader task per session; one in-flight request (priority with a bounded burst: after 8 consecutive overtakes of an older waiter the oldest is served, so background reads cannot starve; then FIFO); SIG values of timed-out requests are quarantined (10 s) and a
  pool exhaustion is an error, not a reuse. EOF/reset fails the pending request, drops buffers, increments the connection epoch; nothing of an
  old epoch can complete a new request.
* A frame whose SIG matches but whose payload violates the instruction schema is **not a response**: it is counted, never completes the pending request, never refreshes liveness and never changes state; the request keeps waiting for a valid reply or its normal timeout. (A non-zero ACK with an empty payload is a well-defined error reply and completes the request as an error; an error ACK that carries a payload violates the error schema and is discarded like any schema-invalid frame.)
* Read retries: at most 2 extra. **Writes are never retried by the transport.**
* **Send boundary.** A write may carry a `precondition` that the transport evaluates synchronously after every await (broker queue, SIG allocation) and immediately before
  the bytes are handed to the socket; a failing precondition raises `SendCancelled` with nothing written. The output controller additionally runs every write as a cancellable
  task and cancels it when the channel is disabled, the entry shuts down, the channel is suspended, its type/authority changes or a newer target generation is saved.
  The guard is a callable that the transport marks (`mark_written`) the instant the bytes are handed to the socket, so a cancellation can tell *provably unsent* (guard may be cleared, nothing happened) from *maybe sent* (a pulse becomes uncertain in memory, no retry, no OFF; a persistent write is corrected by the next readback). A link must pass `SEND_GUARD.get()` as the `precondition`; a request that was written and then cancelled keeps its SIG quarantined so a late ACK can never complete a later request. Bytes that were already handed to the socket cannot be recalled (a write that is on the wire when the invalidation happens is only corrected by the next readback/reconcile).
* **Partial-frame lifetime is absolute:** a candidate frame gets one monotonic deadline when it starts; trickled bytes never extend it. Completion or discarding the candidate ends it; the next
  candidate gets its own deadline. Expiry drops the partial candidate and resynchronises (statistics `partial_timeouts`).
* The instruction allow-list is closed (see §13 for the write permissions): reads listed in `protocol/messages.py`, plus the three separately authorised write families. Configuration writes use a verified concrete ADR, never FE/FF. Global selector 0, counter reset/subtract/filter, names, units, reset, network/unlock and all other configuration remain forbidden.

## 3. Identity (A03)

**Scope (owner decision 2026-12-02): only Quido ETH (Spinel over TCP) is supported.** Identity validation, in the probe and in every runtime re-identification, accepts only a valid `0xF3` text whose parsed model family is exactly `Quido ETH` (case-sensitive, one space); `Quido USB`, `Quido RS…`, `Quido WIFI`, `Quido ETHX`, lowercase/doubled-space variants and non-Quido texts are rejected (config flow: `unsupported_model`; runtime: quarantine `unsupported_device`, no writes). The generic `0xF3` parser stays generic (the manual's `Quido USB 4/4` example string still parses); the gate is in identity validation. Identity is `product-item` from `0xFA`; the manufacturing type is **not** compared with the product number inside the `0xF3` text (observed: type 451 vs text `v0230`; that single observation is not a general mapping). Fail closed (owner-approved): a usable `0xF3` text (parseable, model starting `Quido `, text counts equal to the getio counts) is always required; a refused, silent/timed-out or malformed text is rejected in the config flow with `identity_text_unavailable` and never accepted on `0xFA` and counts alone. Some older firmware may be rejected by this; users are invited to report model/firmware only (no serial, MAC or captures). No manufacturer-documented alternative proof is implemented. Counts come from `0xF3` with `getio=1`; only a clean ACK `0x02` answer to that request counts as "no getio" (any other error ACK, e.g. 01/03/04, is rejected as unsupported); every full poll cycle re-reads FA and both `0xF3` forms and quarantines a changed unit (`identity_mismatch`), changed counts (`capabilities_changed`) or inconsistent counts/text (`unsupported_device`), while a communication timeout stays a transient read error; for firmware without it only the exact owner-approved literals `Quido ETH 3/0`, `10/1`, `4/4`, `8/8`, `30/3`, `60/3`, `100/3`, `0/2`, `2/2`, `2/16` and `2/32` (matched on the literal first field of the text, not on normalised numbers) are accepted, thermometers from the advertised `t` field (none = 0), zero-count groups are simply not read; a counts/string mismatch or an unknown model is "unsupported". Identity
is checked in the bootstrap and in every full poll cycle; a different unit or changed counts quarantines the runtime (Repairs issue, no restore, no write).
The `t` field of the `0xF3` text is validated: a field starting with `t` must be `t` plus ASCII digits, once; leading zeros are kept (`t0001` = 1) and only the significant digits are bounded (value ≤ 255, the one-byte getio ceiling, not a device maximum); a present `t` must equal the getio thermometer count (mismatch → `unsupported_device`), an absent `t` is permitted, and unknown non-`t` extension fields are ignored (`tests/test_legacy_fallback_extension.py`, `tests/test_identity_compat.py`).
**Logical identity (0.1.10).** A new entry gets a random logical id (`logical_id`, 32 hex digits) stored next to the physical fingerprint. Home Assistant
identities (parent/child device identifiers, entity unique ids, the gesture signal, device triggers) use the logical id; the physical fingerprint is the
duplicate key (`entry.unique_id`), is stored in the persistence document and is verified on **every** connection and poll cycle, so an unexpected unit is
refused as before. An entry without a logical id (created before 0.1.10) uses its fingerprint for both; such an entry is **unsupported for replacement** (remove it and add it again); no migration of entries created before 0.1.10 is provided or approved, and the migration of the owner's disposable private development installation is waived. `entry.unique_id` deliberately stays the physical fingerprint (technical design choice): Home Assistant's own duplicate and race detection of config flows then works on the physical unit without extra code, while everything that must stay stable across a replacement (device identifiers, entity unique ids, signals, triggers) uses the logical id, and the wizard updates `unique_id` together with the fingerprint. Tests: `test_duplicate_protection_ha.py`, `test_logical_identity_ha.py`, `test_replacement_review_ha.py::test_R4_*`. A physical unit belongs to one
entry only: the user flow aborts on `unique_id`, setup claims the fingerprint synchronously (second entry: `duplicate_device`), and replacement claims its target the same way.
An uptime that went backwards triggers a new bootstrap. There is no cryptographic binding between an identity read and a later write (checksum is not
authentication); this window cannot be closed without a protocol change.

## 4. Freshness groups and availability

`inputs`, `outputs`, `counters` and `temperature` are independent groups, each marked available by its own successful read (after 2 retries) and
unavailable by a failure or by a monotonic watchdog. A single notification updates only its channel and never refreshes a group. A failing thermometer
cannot make digital I/O unavailable. Offline: the runtime reconnects with 2/5/10/30 s backoff and jitter, bootstraps again (identity, snapshot, restore).

## 5. Poll versus notification (A05)

Full `0x0D` and single `0x0C` notifications are supported. A poll response never overwrites a channel changed by a live notification during the
cycle (sequence numbers); a follow-up read repairs it. Receive time is not the time of the physical change.

## 6. Outputs (A05–A09)

* The persisted **target** (`TargetRecord`: epoch, authority, desired or *none*, generation, conflict, suspended) is separate from the **readback**.
* Command: validate (online, identity, mode, not suspended/disabled) → under the storage lock increment generation and **save** → only then send →
  read back. Save failure = nothing sent. Before every send and every readback commit the generation is compared; an old ACK cannot confirm a newer target.
* Timeout after a send: read back first; resend only if it did not match; at most three writes per episode, then the **conflict latch** (persisted, survives
  restart and polls, cleared only by an explicit user retry — the Repairs retry, **a new explicit online command** (itself an explicit user retry that starts a new episode), an explicit change of authority or of the output type, or resuming a suspended output — all manual user actions; ordinary polls, reconnects and restarts never clear it). External corrections are limited the same way.
* Authority *Home Assistant*: baseline from the readback on first setup (zero writes), restore after a verified identity on difference. *Device*: nothing is stored or enforced.
* Mode transitions are fail-closed: begin (block, wait for the running write, tombstone target + epoch + marker, **one save**), update options, finish
  (clear marker, baseline). A crash is classified at startup (completed, rolled back, or suspended with a Repairs issue); an unknown epoch/authority
  mismatch suspends the channel instead of guessing. No transition sends a relay command. All persistent boolean domains `switch/light/fan/siren/valve` share ON/OFF semantics (valve: confirmed mapping ON = open, OFF = closed), so a presentation change
  between them **keeps the valid target**, the epoch and the authority and sends nothing. Only a change to or from the pulse button, or of the authority, is a semantic change (new epoch, tombstone, fresh baseline).
* Disabling a child device suspends writes and enforcement for it (target kept); re-enabling forces a fresh identity/readback bootstrap first and **every** write path (HA authority, device authority, pulse) is refused (`needs_bootstrap`) until it completes. Hiding an entity does nothing.
* Unload, reload and remove never send OFF.

## 7. Pulse (A08)

**Pulse state is RAM-only.** Nothing about a pulse is ever written to the Store; a restart or reload forgets it
(owner-accepted: the history of earlier pulses is lost, no durable guard exists; the actual hardware timer and the physical state of the load are not proven).
Pulse writes to the Store are zero by construction, never more than a comparable run without pulses.

Allowed only online, identity verified, child enabled and bootstrapped, button type, and (mode `wait`, the default) output read as OFF and, when the firmware answers `0x33`, no remaining pulse time, with no
pulse recorded for the output in memory. Per-output option `pulse_mode`: `wait` refuses a new press while a pulse runs or is unverified; `restart` lets a new explicit press overwrite a running or uncertain pulse
(no OFF/no-timer preflight; a shorter pulse can shorten the older one). A press while unavailable is rejected and never queued; a press overlapping the previous press's own send/ACK is refused in both modes
(**OPEN: owner has not decided between rejecting and queuing**). One `0x23` per press, never retried, replayed, queued or followed by an automatic `0x20`.

A press reserves the output in memory **before any await** (`_Pulse`: token, mode epoch, connection epoch, length, phase `sending | verifying | uncertain`, handoff time). Lost ACK = `uncertain`, `PulseOutcomeUnknown`,
no resend, no offline queue, no replay. Every commit (release, uncertain, drop) compares the record by identity, so a stale watchdog, a reading that was in flight or a late ACK can never touch a newer pulse.

Fast verification: the first targeted check is at **socket handoff + length + 0.1 s**, never earlier (also not from the 30 s cycle). Evidence is a pair of fresh requests issued after that threshold on one stable connection
epoch and the current mode epoch: `0x30` reads OFF and, when supported, `0x33` reports inactive with 0 ticks (not atomic; no atomic snapshot is claimed). A positive remaining time schedules the next check at `ticks × 0.5 s + 0.1 s`
(at least 0.5 s after the previous), otherwise checks are 0.5 s apart; all inside a fixed 10 s grace after the threshold, after which the outcome is `uncertain` (Repairs). Only a clean ACK 02 without payload on `0x33` means
"unsupported"; any other error, timeout or invalid payload is unknown, never evidence (in `wait` it blocks and raises the Repair). With confirmed-unsupported `0x33`, a verified OFF after the minimum time suffices
(owner risk accepted, a silent timer on other firmware cannot be detected). The watchdog only reads; it never sends, repeats a pulse or switches OFF. An `uncertain` pulse is released by verification or by an explicit
Repairs confirmation (relay must read OFF; sends and stores nothing). `sending`/`verifying` is a normal wait and raises no Repair. Stop/unload/shutdown and a child disable drop the RAM state and cancel watchdogs
without publishing a stale Repair; after re-enable or reload the next `wait` press is derived from the hardware. The margin counts from the actual socket handoff (not from queue entry), and the cyclic verification never judges a pulse
whose own send is still in progress. A restart press that fails before anything reached the device puts the previous pulse record back. The `wait` preflight (`0x30` + `0x33`) is evidence for **one session** (connection epoch + identity session): a change between the reads, after the last response or at the socket handoff (the send precondition re-checks session and mode epoch) refuses the press with nothing sent (`pulse_unverified`); the user's explicit second press re-reads on the new session. A press cancelled before the write maps its refusal reason as closed > disabled > mode > unverified (stale session) > offline.

## 8. Gestures (A18–A21)

The Quido reports raw input edges only. **This integration** recognises presses, releases, click series and hold levels from **live validated notifications** (never from polls or snapshots), one recogniser per input.
Nothing is reported by the hardware and nothing was verified on a physical module.

Settings per input (strict whole numbers, never rounded):

| Setting (UI) | Range | Default | Meaning |
| --- | --- | --- | --- |
| Number of levels N (`max_clicks`) | 1..10 | 4 | one shared setting: click counts 1..N and hold levels 1..N |
| Hold step T (`hold_ms`) | new choice 100..10000 ms, step 10 | 250 | hold level k fires at k×T |
| Multiclick gap (`gap_ms`) | new choice 100..1000 ms, step 10 | 200 | release → next press that still continues a series |
| Event format (`gesture_format`) | `quido` \| `home_assistant` | `quido` (also when missing/unknown) | vocabulary of the event entity only |

A stored gap of 50, 60, 70, 80 or 90 ms is valid and exact and is shown and accepted unchanged; a *different* value below 100 cannot be chosen. The hold selector is always 100..10000 (no concession for stored values: such a hold was never deployed); the runtime and the recogniser still accept a stored hold of 50..10000 and nothing rewrites it. The options form cannot re-save an untouched pre-filled hold below 100 (HA's selector refuses it); that is a theoretical boundary, not a deployed case. A missing value means the default (it is not written back).

Per-input state machine `UNARMED → IDLE → PRESSED → WAIT_NEXT / HELD` on an injected monotonic clock. `press` fires on every press, `release` on every release (duration and highest hold level), `click(k)` once per series, `hold(level)` at T, 2T, … N×T once each.
Boundaries: release exactly T is long; a press exactly `gap` after a release starts a new series (decided by edge timestamps, not callback order); the N-th short release completes immediately; a long press cancels an unfinished series. Late timers are reconciled from edge timestamps (bounded to N levels per press) and stale callbacks are generation-checked no-ops.
Snapshots may arm the engine or cancel a contradicting gesture but never create events. Disconnect, unload, reload and a polarity/N/T/gap/format change cancel everything silently and leave the engine UNARMED until a known release.
Changing N cancels every pending timer and series and makes device triggers above the new N invalid (never remapped or clamped).

Event vocabulary per *Event format* (details and the native Home Assistant trigger behaviour: [gesture-formats.md](gesture-formats.md)): Quido format `press`, `release` (with `duration_ms`, `hold_level`), `click_1..N`, `hold_1..N`; Home Assistant format `press_start`, `press_end`, `single_press`, `multi_press` (`press_count`), `long_press_start`, `long_press_end`. A release is never presented as a click.
Device triggers (both formats, fed by the recogniser itself, not by the entity state): `press`, `release`, `click_1..N`, `hold_1..N`, attached to the input's child device. Event time is Home Assistant's time, not the physical press time.

Gestures follow live notifications, not the notification-configuration readback: the event entity is exactly as available as its input (identity verified, inputs group up, child enabled), and a validated live edge is always processed. The configuration state is a separate diagnostic (§14). The runtime suspends gesture continuity only during a real configuration mutation or teardown.
Live notifications that arrive while the bootstrap snapshot is being read are held and applied over it (newest level wins, baseline only, never a fabricated edge); one follow-up read settles the case that a held level was older than the snapshot. Edges the device never delivered during an outage cannot be recovered.
Lateness: a timer that fires late *inside valid continuity* still emits its level once, in order, and a late release edge catches up the levels due by the edge timestamps (at most N). Nothing is replayed after a known release, after a poll that contradicts the gesture, after a disconnect/cancel, or by a stale generation.
**No stale/burst time budget exists**: any numeric bound would invent hardware timing, so none is claimed (not measured on hardware).
When continuity is lost the entity forgets an unfinished press or hold it showed (state `unknown`) instead of emitting a synthetic event; this relies on a best-effort, fail-closed adapter for private Home Assistant `EventEntity` internals that is verified only on Home Assistant 2026.12.0 (see [gesture-formats.md](gesture-formats.md)).

## 9. Counters and temperature (A14, A15)

Counter reading, ledger, units and the managed counter edge: §15 and [metering.md](metering.md). Temperature uses `0x58` (status valid/overflow/underflow, signed tenths; the `-9999` sentinel is never a value) with `0x51` as fallback,
the unit from `0x1D` read at bootstrap; an unreadable unit makes the sensor unavailable rather than assuming Celsius. Home Assistant converts for display.

## 10. Registry (A23)

Parent first (`async_get_or_create`), then children (`async_get_or_create_child`, `ChildDeviceInfo`), same config entry, identifiers
`<logical id>:<kind>:<index>` (an entry without a logical id, unsupported for replacement, uses the fingerprint, see §3). Children are created once (name from the stored first hardware name, else a translated fallback with the physical index); later setups never
touch name/area/labels. Area inheritance from the parent is Home Assistant's. Entity unique ids are `<logical id>_<kind>_<index>_<role>`. After an output type change the
old-domain entity is removed and its user name/area is transferred to the new entity; entities of roles no longer offered are removed, **except** entities of channels beyond the current hardware counts (a smaller replacement device): those registry records, with their devices, are never removed automatically (§19).

## 11. Persistence document (A06)

One versioned Store document per entry (`quido_spinel.<entry_id>`, schema 1): `outputs`, `guards` (a legacy table from older versions: kept verbatim and uninterpreted, never read as current state, never written for a pulse; an unrelated save writes it back unchanged), `meters`, `transitions`, `names`. Each save works on a copy and swaps in only after the
backend succeeded. A corrupt, newer-schema or foreign-device document makes the store read-only (never overwritten) and raises a Repairs issue; HA-authority writes are blocked.
Counter ledgers (checkpoint and total in one record, one save for all channels of a cycle) are saved *before* the new total is published; a failed save keeps the last consistent pair.
Store completion is not an fsync guarantee; a crash can lose the last request. Home Assistant's `Store.async_save` logs a disk write error without raising it: that case is an accepted, documented limit; exception-reported backend errors stay fail-closed. Shutdown behaviour: §16.

Counter writes to the Store are economical: an unchanged hardware counter value does not rewrite the Store **unless** anything but the volatile `runtime_s`/`wall` differs (increment, total, quality, gap, reason, mode, width, epoch, coefficient, manual action, boundary, generation) or the durable record is older than `min(600 s, modulus / (4 * max_rate))`.
After a restart the elapsed time is measured from the durable timestamps; keeping `max_rate * age` below a quarter of the modulus preserves continuity across a restart without a false ambiguity gap (8-bit or fast counters get a bound shorter than the poll interval, so every read is saved). Because a skipped state equals the durable checkpoint, no pulse can be lost or doubled by a crash. `stats.counter_saves` / `counter_save_skips` expose the real counts.

The integration uses Home Assistant's standard `Store`. Verified in Home Assistant 2026.11.0 and 2026.11.3 and characterised by the suite on 2026.12.0 (`tests/ha/test_store_failure_ha.py`): `Store.async_save` logs a disk `WriteError` and returns normally, so the integration cannot detect it; while Home Assistant is stopping it only records the data and writes it at the final-write step, which cannot be cancelled through a public API.
**Accepted limit:** a failed disk write can go unnoticed and a device action or counter commit can follow; it is not claimed that every failed persistence prevents a hardware action. Errors reported as exceptions (`StoreSaveError`, read-only/corrupt/foreign document, `problem`) stay fail-closed: save before act, no send, memory unchanged. No fsync claim; crash or power loss can lose the last change.

## 12. Security and limits

TCP + checksum is neither encrypted nor authenticated. Do not expose the Spinel port. Another controller on the same LAN can spoof frames. Relay readback is not proof of motion
(doors, valves). Persistence is a recovery aid, not a safety PLC. No electrical limits are implied.

## 13. Hardware write permissions

Each permission is separate; none grants another, a general unlock or a configuration write. Default `preserve` modes never write configuration.

| Instruction | Allowed when | Gates |
| --- | --- | --- |
| `0x20` output ON/OFF | explicit user command or HA-authority restore/enforcement through the output controller | online, identity, enabled child, save before send, never retried |
| `0x23` timed pulse | explicit user press, one per press | §7; never retried, replayed or queued |
| `0x10` / `0x15` notification settings | only per-device `automatic` (§14) | verified identity/capabilities, concrete ADR 0..FD (never FE/FF), policy/connection generation, last-moment precondition, no transport retry |
| `0x6A` counter edge of one channel | only a separately confirmed per-input `managed` intent (§15) | verified identity, concrete ADR, channel 1..min(60, verified inputs), durable pending marker before the write, no transport retry |

The YAML import (§18) grants none of these permissions and sends none of these instructions itself; only the reload that follows applies the rows above as it always does.

Forbidden everywhere: selector 0 or channels 61..63, `0x61` subtract/reset, the reset bit of `0x60`, `0x62` filter, names, units, reset, network, unlock and any other configuration. Exiting an opt-in leaves the device configuration as it is (no hidden restore).

## 14. Notification management

Per-device option `notification_management` (stored key), exactly two values:

| Stored value | EN | CS | Device configuration permission |
| --- | --- | --- | --- |
| `preserve` (default, also when missing) | Keep Quido settings | Ponechat nastavení Quida | read only; zero `0x10`/`0x15` writes |
| `automatic` (explicit opt-in) | Manage notifications automatically | Spravovat notifikace automaticky | only the `0x10`/`0x15` operations below |

Setup/connection probes are always read-only, even when `automatic` is selected; only the running persisted entry reconciles, after verified identity and capabilities.
Leaving `automatic` stops management and leaves the device settings in place; unload and remove never restore or disable notification settings. Failures have translated status and a Repairs issue with an explicit retry that first reads the device and obeys the current policy (a stale repair cannot write after switching to `preserve`).

**Wire contract** (specific Quido manual, see [protocol.md](protocol.md)): whole state read `0x11` (mode `00` off, `42` on in format 66, `61` on in format 97, + mask), write `0x10` enable(0/1) + optional mask; single change read `0x16` (one byte 0/1), write `0x15` (one byte 0/1). Whole and single are **independent**. A whole mode must be confirmed off before it is enabled again or its mask changes; what a disabled mask reads back as is undocumented (never assumed zero, an old mask is never reused).
The all-input mask has ceil(Ninputs/8) bytes, bit order identical to `0x31`, unused high bits zero (30 inputs: `3F FF FF FF`; 100 inputs: 13 bytes, first byte `0x0F`), derived from the **verified actual counts**. A real Quido ETH 30/3 answered `0x11` with `61 ff ff ff ff`; only the `0x11` mask tolerates set padding bits (length stays exactly ceil(N/8)); every other bitmap stays strict. Enabled format 97 without a mask means coverage unknown; format 66 and disabled carry none.
Success is ACK 00 with the exact schema. Only a verified, correlated ACK 02 with an empty error payload justifies the whole-mode fallback; timeout, checksum/framing/schema failure or ACK 01/03/04/05/06 is never "unsupported".

**Reconciliation** (one transaction lock per runtime, existing single-reader broker, last-moment precondition on every write): read actual whole and single state first and prefer single. Single supported: if whole is on, disable it and confirm off before enabling single; already single-on/whole-off writes nothing; read back both and require the intended exclusive result. Single read ACK 02: configure whole (verify off, enable format 97 with the full known-input mask, verify mode `0x61` and exact mask; an already matching whole mode needs zero writes). Single write ACK 02 after a supported read: fresh reads first; fall back only when single is verifiably off, else stop with an error rather than create both-on.
Any other read failure means no writes from that incomplete discovery; any failed or uncertain write is an error with no rollback or blind resend. Reconciliation happens only from a fresh valid read and a necessary mismatch, never as gratuitous disable/enable on every poll or reconnect. Polling stays enabled.

**Gesture continuity.** Before the first potentially mutating await the runtime invalidates event continuity, advances a management generation and cancels the per-channel engines to UNARMED. After a verified readback a fresh input snapshot is taken and a known released baseline is required before arming; a held button stays UNARMED until release.
`preserve` retains partial masks and both-on settings as found and only reports the limitation. Coverage is the union of both modes (single covers every input, whole format 97 the masked inputs); it is a diagnostic and Repairs input and **never decides gesture availability**.
Diagnostics keep separate: policy, selected/observed mode, supported/unsupported/failed/unknown, configuration verified, generation/error, and **live delivery observed** (a validated actual input notification in the current epoch: `notifications.live_received`). A configuration readback is not delivery proof, and one received channel is not proof of every contact.

## 15. Counter reading and managed edge

**Reading.** The hardware counter is read with `0x60` (always C=0, never the reset bit) paired with `0xF1` uptime; the sample time is measured (monotonic) and a read whose connection epoch changed is discarded. Option `counter_poll_interval`: whole seconds 1..60, default 5, independent of `poll_interval` (5..300 s, default 30, which no longer reads counters).
Only active counter channels are read (read edge not off, or managed); with none there is no periodic counter traffic. `0x60` uses an explicit ascending channel list of exactly the active counters, or the all-counters form (`00`) only when the active set IS every counter-capable input; values map to channels strictly by request order. The 12-channel limit of `0x6B`/`0x61` does not apply to `0x60`.
Physically only lists of 5 and 2 channels and the all-form were observed; longer lists are documented-only. A shorter interval loads the Quido and Home Assistant more; 30 s / 5 s is a starting proposal, not a certification. Counter reads never touch the `0x6A` boundary logic; the counter lock serialises sample transactions with reset/repair/edge actions.

**Profile continuity.** Every counter-profile input carries a stable positive `counter_generation` in the options; a profile change invalidates it and only the setup allocator (holding the loaded store) creates a fresh positive value (ledger generation + 1, or 1). A ledger remembers the generation it last counted under. An unversioned configuration cannot prove that no away/back profile change happened between runtime instances, so it keeps all totals, records a quality gap with a fresh raw baseline and takes no stale delta; unchanged versioned restarts keep continuity. Legacy options are migrated once, without any hardware action. There is no exception for programmatic profile changes.

**Managed edge.** Per counter input, `counter_management` = `preserve` (default, also when missing) or `managed` with `counter_edge` = `rising`/`falling`/`both` (no raw or "off" choice; a missing edge never authorises). Selecting the counter profile is never consent: the options flow shows the physical channel, the edge currently read (or unknown), the requested edge and the warning that applying a mode may reset the hardware count, lose continuity and affect other consumers, and requires an explicit confirmation (renewed for a changed edge). Counter permission is distinct from the notification and output permissions.
Physical encoding (manual tables, see [protocol.md](protocol.md)): rising `10` = mask `0x80`, falling `01` = `0x40`, both `11` = `0xC0`, off `00`. Home Assistant inversion never swaps physical edges.
Only the running persisted entry applies it: read `0x6B` first; if the channel already reports the edge nothing is written (also after every reconnect); otherwise, **before** the single `0x6A` write (no retry), the ledger is saved with a durable `pending_edge` marker, an advanced metrology epoch and consistent totals/checkpoint — if that save fails nothing is sent.
ACK success is not enough: read back `0x6B`, verify the edge, take a **fresh raw baseline** and clear the marker atomically while retaining totals; rates and periods stay unknown until valid continuous samples. After a lost ACK, timeout, disconnect, crash or restart the pending marker stays conservative; fresh identity/mode/counter reads precede any retry, an old checkpoint is never applied as a wrap, and a write is never blindly replayed.
A persistent mismatch gets one automatic attempt per bootstrap/application (each new connection, and a same-connection re-bootstrap after a child is re-enabled or the uptime decreases), not one per poll; an explicit Repairs retry is separate. An operation captures connection epoch, application generation and child lifecycle before its first await and re-checks them at every step, so a stale operation cannot write. A disabled input child never receives `0x6A`.
Notification management stays device-wide and aggregates the profiles' needs; individual counter profiles never fight over the global mode, and the hardware filter is never adjusted. Physical behaviour of the target firmware (reset on mode write, edge semantics) is **not verified**.

**Rate estimator (owner-approved).** The pulse rate, and with it power (W) and flow (m³/h), is an *estimate* from polled counter values; it is a rolling sum of detected counts over `W` (sample-aligned, not a physical mean) and it never invents pulse timestamps. Per counter input, in RAM only (never stored, never restored):

* The first valid read (a fresh baseline) establishes the raw value and a monotonic time; the estimate is **unknown**. `elapsed` = monotonic time since that baseline.
* `rate_window_s` (`W`, per input, whole seconds 10..3600, default 60) is both the averaging window and the zero timeout. While `elapsed < W`: unknown until the first detected increase, then `detected counts / elapsed` (several increments between reads are aggregated; polls without an increase let the value decay as `1/elapsed`). From `elapsed >= W`: the sum of increments detected by reads with `t − t_read < W`, divided by `W`; an empty sum is exactly `0`, published by the first successful read at which the newest detecting read is `W` old (no extra request); without any increase since the baseline: unknown until `W`, then `0`. The first increment after a zero is `n / W`. Every successful read updates the value. Expiry, coverage and zero use the same `difference >= W` comparison of monotonic readings (never `t − W`), so the zero instant is identical to the former timeout rule; at extreme rounding a count may expire at the read that first covers `W` and continuity there is not guaranteed.
* Memory is bounded: at most `2·⌈W / counter interval⌉ + 2` stored increase-reads; a further one is never stored, nothing is silently dropped: the estimator re-baselines, counts the overflow and stays unknown until a complete clean `W` without hole or new overflow (the lock survives holes, gaps and an internal rebootstrap of the same runtime; only a restart or reload clears it).
* Only accepted observations are evidence: a sample whose ledger save fails is not committed and drops the estimate (unknown until a new baseline); baselines, gaps (reset, ambiguity, implausible, width, mode, coefficient, conversion, `mode_pending`, profile) restart the timing and never bridge. An exact provable wrap gives its positive increment like any other increase.
* Continuity: a failed counter read (after the transport's own bounded read retry) marks the counters group unavailable and drops the estimate and anchors, so no zero is asserted across a hole; the next successful read, and the first read after a reconnect, is a baseline (rate unknown even if the counter moved meanwhile; the ledger reconciles totals unchanged). A gap between two accepted samples longer than `2 × counter interval + 3 × request timeout + 1 s` is treated as a hole as well. A non-advancing or backwards monotonic time or a non-finite value never produces a rate (no division by zero or by negative time).
* A coefficient, unit, counted-edge, profile or window change reloads the entry and starts the estimator again; disabling/re-enabling the child, `off`/unsupported/corrupt counters and unload follow the existing lifecycle with no timer of their own (the estimator is advanced only by the existing counter read). The estimator never changes totals, the ledger, store writes, `0x60` traffic, the counter interval or any output; it never writes to the hardware.

Accuracy is limited by polling: the value is an estimate of counts detected by reads, quantised to `1/W` and not proven to be physically lossless; counts are attributed to the read that observed them (a count shortly after a baseline gives a large `counts/elapsed`, no minimum elapsed or cap is applied; a `W` shorter than the counter interval divides a whole interval's counts by `W`) (quantisation of up to one counter interval on each end of an interval, extra distortion of the first and the last window). A timeout `0` is an estimate, not proof that the load or flow is really zero: 12 W at 2000 pulses/kWh is one pulse per 150 s, so a 120 s window may report `0` between pulses and `1/W` at a pulse. Power in W = `3 600 000 × rate / pulses_per_kWh` (400, 1000 and 2000 pulses/kWh are valid); gas flow in m³/h = `3 600 × rate / pulses_per_m³`. A "count" is one counter unit of the selected hardware edge mode; with both edges one physical cycle can give two counts, so the owner sets the coefficient for the way counting is configured.

## 16. Shutdown

One `ShutdownGate` per Home Assistant instance is created through Home Assistant's public API on first contact (a synchronous shutdown job, a coroutine job that closes sockets without waiting for the device, and a STOP-event listener as backstop). Home Assistant stops in this order: shutdown jobs (`hass.is_stopping` is still false) → `EVENT_HOMEASSISTANT_STOP` → final write → close; config entries are not unloaded at shutdown.
Every runtime registers in the gate at construction, also while its setup is still awaiting the store or the first connect; setup re-checks the latch after the store load, before `runtime.start()` and after the first connect, then stops the runtime and raises `ConfigEntryNotReady`.
`begin` calls the idempotent, terminal `DeviceRuntime.begin_shutdown()`: gestures and timers cancelled, controller closed, tasks cancelled, `start`/`resume` inert, and the connection blocked (`QuidoConnection.block()`): no request of any kind (read, write, retry, poll, bootstrap, reconnect, queued) is handed to the socket; the check repeats after every wait, immediately before the write. Normal unload/reload never sets the latch.
Limits: bytes already handed to the socket cannot be revoked; a Store write Home Assistant already accepted is not cancelled; an entry set up for the very first time after Home Assistant has launched its shutdown jobs (and before STOP) has no signal.

## 17. Binary sensor publication delay

Per input with the binary profile: `binary_delay_ms` (0..10000, step 50, default 0, absent/invalid = 0) and `binary_delay_mode` (`fixed` default | `restart`). Pure logic in `binary_filter.PublishFilter`; owned by the main `QuidoBinaryInput` entity (one filter and at most one timer per channel), created in `async_added_to_hass`, closed in `async_will_remove_from_hass`.
* The filter sits between the runtime's newest known level and the entity snapshot. The runtime, counters, gestures, the diagnostic raw entity and every hardware request are untouched; nothing is written to the Quido or the store and no pending edge is persisted or replayed.
* Level absent (`None`: unavailable, not ready, child disabled) → timer cancelled, published level cleared at once. First level after that (setup, reconnect) → published without delay. Otherwise a change away from the published level starts a cycle (delay 0 publishes at once); `fixed` ignores further changes, `restart` restarts on every real change of the input; at the end the newest level is published (equal to the old one: no write).
* A cycle keeps the delay/mode it started with. Timers use the monotonic loop clock and a generation counter, so a cancelled, restarted, unloaded or post-outage callback never publishes. Saving options triggers the standard reload, which cancels running cycles by design (not preserved).
* `state`, `raw_state` and `inverted` come from one published level in one snapshot; an inversion change re-derives the state from the same published level and is never an edge.
* Home Assistant shutdown: `begin_shutdown()` synchronously freezes registered filters, cancelling their timers and preventing subsequent publication while retaining the last published snapshot.
* Limits: the delay slows real changes and may hide short pulses. A pulse that straddles the end of an already running fixed window can still be published: the window starts with the first change, not the last. Polling and notifications cannot guarantee that every bounce is seen; this behaviour has been tested in simulation only.

## 18. Channel configuration as YAML (export / import, 0.1.8)

User guide and field tables: [import-export.md](import-export.md). Evidence level: **simulated** (real Home Assistant 2026.12.0 core in-process, real options-flow manager and registries, loopback simulator, one real in-process HTTP upload). Nothing was tried in a browser, in a live Home Assistant or on hardware.

**What it is.** The options flow offers *Export* and *Import channel configuration (YAML)*. Export shows the YAML of **all** inputs and outputs in a copyable text box (an options flow cannot offer a download; none is claimed). Import takes **either** pasted text **or** an uploaded file; the file selector is offered only when the `file_upload` component is loaded, and an upload is read in the executor with a 512 KiB limit. It is the Home Assistant integration setting of each channel, not the Quido's own configuration. `channels.schema.json` (JSON Schema, generated from the same constants as the parser) serves editors such as VS Code; it cannot express duplicate channel numbers, YAML-level duplicates/tags, the existence of an area or the target model's channel counts, which only the importer checks. Rendering in VS Code is not verified.

**Content.** Per channel: number, the user's name of the channel device, the area **name**, and the profile/type with exactly its own options (including binary delay, gesture, metering, pulse and authority settings). **Not** included, exported or imported: `entity_id`, host/port/address/serial or any credential, live relay/input state, counter values, history, generations/epochs, the poll interval and the notification policy (device-level settings, not channel settings).

**Semantics.** `format_version` is required. A listed channel is a **complete record** that replaces the channel's whole integration setting (absent optional key = documented default, never "keep"; `null` is never accepted; an empty string clears a name or an area). Channels not listed are not touched; fewer channels never delete anything. Unknown keys, keys foreign to the profile/type and duplicate channels are errors; the YAML is parsed by a restricted loader (size and node limits, one document, no tags/anchors/aliases/merge keys, duplicate keys refused). A correctly written channel **above** the target's input/output count is **skipped with an explicit warning naming it** (it is not an error); if nothing remains the import changes nothing.

**Names and areas.** Only the channel *device* name (`name_by_user`) and area are written. The area is matched by name (exact, then ignoring case and spaces); a missing or ambiguous area **blocks** the import, areas are never created, and an empty area removes it. Names, areas and `entity_id` of individual entities are never changed. A profile/type change may replace entities (new `entity_id`); the preview says so and no stability is promised.

**Preview, confirmation, staleness.** The whole document is validated, then a preview is built from the live state (changed and omitted channels, name/area/profile/domain changes, hardware warnings, below) and must be confirmed explicitly. At confirmation the plan is rebuilt from the real data; if options, devices, areas, counts, warnings or entry state differ from what was confirmed, nothing is applied and the new preview is shown. Applies are serialised per config entry.

**Hardware.** The import itself sends **no** `0x20`, `0x23`, `0x10`/`0x15` or `0x6A`, and never resets or subtracts a hardware counter. The following reload, however, restarts the integration, and the **existing** permissions of §13 then apply as always: HA-authority restore/enforcement of a stored requested output state, notification management under `automatic`, and a managed counter edge. The preview lists those that are really possible from current data; a new or changed managed counter edge needs a **second explicit confirmation**. An output type/authority change goes through the controller (§6, §10): one Store save for all transitions, tombstone and new epoch, no command.

**Apply and reload.** Order: output-controller transitions (only where semantics change) → device names/areas → config-entry options (only if they differ) → **one** standard reload of the config entry after any **real** change, including a change of only names/areas. A full no-op, an empty document or a document containing only skipped channels writes and reloads nothing. A reload restarts connections, timers and entities and forgets running pulses (RAM-only, §7).

**Failure and recovery.** HA's options, registries and Store are separate; the operation is **not** a transaction and is never reported as one. Failures end in a report that states what really happened: names/areas are undone and the report lists the channels whose name/area **really remained changed** (read back), channels that could not be read back (*unknown*; also if the registry is unavailable) and output channels whose transition could not be rolled back. A rollback of output transitions uses the start-up rollback policy: marker removed, epoch/authority as in the options, the requested target stays tombstoned and is re-baselined from a hardware **read**; the previous requested state is **not** restored. A baseline is a compare-and-set at the Store save and is written only while no target exists and the read is not older than the record generation captured **before** it (the start-up bootstrap captures generations before its snapshot); a newer target, or a record changed since the read, is never overwritten and a stale read is never written. Channels that end without a baseline are named, in one of two distinct states: if the hardware could not be read (`pending_read`) the channel is *pending bootstrap* (below); if the hardware was read but the baseline could not be saved (`store_failed`) the channel is *storage-blocked*: it is **not** `pending_bootstrap` and refuses relay commands with a storage error. Both states are cleared only by a later bootstrap (a valid reconnect or reload), which for a storage-blocked channel succeeds only if storage then works; nothing guarantees that a command is accepted again after such a failure. A saved import whose reload did not bring the entry up again is reported as *saved, restart failed*; one after which start-up suspended the touched outputs is reported as *done, not verified*. Recovery is a reload, setting the listed values back by hand, or importing an earlier export (which does not restore counter values or entity IDs).

**Store limitation.** Home Assistant's `Store` logs a failed disk write (`WriteError`) and does not raise it; the integration cannot observe it, writes no writer of its own and gives **no** guarantee of atomic or durable persistence. Only a visible consequence (a mode-epoch/authority mismatch after the reload) is detected and reported as above; a lost write without such a consequence is not detectable. Whether a disk failure of Home Assistant's own asynchronous config-entry save can be observed by the integration is **not established** here (no test or evidence); no claim is made either way.

**Pending bootstrap (approved behaviour).** A persistent output waiting for a fresh identity check and hardware read (after a re-enable, or when the hardware could not be read for the baseline: `pending_read`) is `needs_bootstrap`: explicit relay commands to it (output on/off and pulse) are refused with the reason `needs_bootstrap`, which takes precedence over the storage reason when both apply; enforcement of the stored target is skipped. Output-type and import transitions are not rejected solely because the channel is pending. A channel whose baseline save failed (`store_failed`) is a different state (storage-blocked, reason `store`, no `pending_bootstrap` attribute; see Failure and recovery). The entity **stays available** with its continuously read state and exposes `pending_bootstrap` (true while waiting). It is released by the next verified bootstrap, i.e. a valid reconnect or a reload. There is **no automatic retry**; if neither happens the control may stay blocked, and no automatic recovery is promised.

## 19. Device replacement and address change (0.1.10)

User guide: [replacement.md](replacement.md) (EN) / [replacement.cs.md](replacement.cs.md) (CS). Evidence level: **simulated** (real Home Assistant 2026.12.0 core in-process, registries, options-flow manager, loopback simulators incl. a single-client endpoint); never tried on hardware or in a live Home Assistant.

* **Address reconfigure** (same fingerprint required): the probe is a second TCP client; a Quido in TCP-server mode serves one client, so the entry's own live session made the probe fail. `ProbeLease` probes plainly first and only on a refused/silent endpoint pauses the entry's runtime (socket closed, no write, outputs untouched), retries and then reloads with the new address or **restores** the session on error, wrong device, cancellation, abandonment or after 300 s. An offline entry is never paused.
* **Replacement wizard** (options flow, separate from reconfigure): read-only probe (a live verified connection is never paused), pure preview (`replacement_plan`: channels matched by direction and index as common/new/missing, restore/notification/managed-edge effects, counter handling, state token), explicit confirmation, re-probe and re-check (changed target, ownership, options or requested states → new preview, nothing applied), then apply. Nothing is written to any Quido by the preview or the apply; the one reload that follows uses the existing reconnect policies for the new, verified device (owner-accepted).
* **Apply order** (not atomic, reported truthfully): claim target → stop runtime → save marker `{"from","to"}` in the document still owned by the old fingerprint → update the entry (physical identity and `unique_id`; `logical_id` unchanged) → one reload. The new entry adopts the document at load (`QuidoStorage.async_load`): targets/names/totals stay; every valid meter ledger is moved with `MeterLedger.to_replaced` (raw checkpoint, uptime, wall time, mode and pending edge dropped; totals kept; `replacement_pending`), derived again if the first save never happens. A stale marker is ignored by the old unit. After the reload `apply` inspects the entry's storage: a silently lost marker write leaves the document foreign/read-only, which is reported as `saved_storage_unusable` (abort reason `replace_storage_unusable`) instead of `done`. The replacement step itself writes nothing to a Quido; with unusable storage the reload may still apply the opt-in *notification* policy (it needs only the entry options), whereas managed counter-edge writes (no durable boundary) and relay restore (no stored target) do not happen. This is the accepted behaviour of this release (relay restore and managed counter-edge writes stay blocked, notification management may still write when `automatic`); no new recovery workflow or additional block is added, no safe automatic recovery is claimed, and exceptionally rare, complex recoveries are deferred to a future release. `Store.async_save` write errors are swallowed by Home Assistant and cannot be observed.
* **Meters:** the first read on the new device is a baseline reported as a gap (`reason` `replacement`, `gaps` +1); until then `replacement_pending` is exposed (view and sensor attribute). No old raw value is ever compared with a new one.
* **Channels:** common ones keep devices, entities, names, areas, disabled state and options; new ones are created as usual; missing ones are not provided, and their devices/entities/options/ledgers/targets are **not** deleted (explicit test of the 2026.12 registry behaviour: records stay, entities become `unavailable`/`restored`, and they return with the same ids when a later device has the channels).
* `resume()` is idempotent (several owners may ask for it); `connected` reports the TCP session.

## Approval records

The following documents record the owner approvals in their original wording and are kept as **historical records**. Their implemented content is merged into this design; where they differ, this document and [requirements-freeze.md](requirements-freeze.md) apply.
[approved delta 0.1.1](architecture-v5-approved-delta-0.1.1.md) (shared N, notification management, CI/HACS), [approved counter delta](architecture-v5-approved-counter-delta-0.1.1.md) (managed counter edge, primary-source direction ruling), [approved delta 0.1.2](architecture-v5-approved-delta-0.1.2.md) (gestures from live notifications, counter polling, storage economy, shutdown), [approved delta 0.1.3](architecture-v5-approved-delta-0.1.3.md) (RAM-only pulse state, fast verification, `restart` mode).
