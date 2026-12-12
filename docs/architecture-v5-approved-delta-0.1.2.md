# Approved delta 0.1.2 — gestures, notification read, counter polling, durable-save economy

> **Historical approval record.** This document keeps the wording of an owner approval. Its implemented content is merged into the canonical current contract [design.md](design.md) (scope and numbers: [requirements-freeze.md](requirements-freeze.md)); where the texts differ, those two apply. It is not a competing source of current behaviour and authorises no real-device operation.

Scope approved by the owner on 2026-12-02. It refines (does not replace) the 0.1.1 deltas; where it conflicts with the
gesture-availability wording of the 0.1.1 notification delta, **this document wins**. No delta authorizes a real-device
write. Three kinds of claim are kept apart below: **documented** (manual), **simulated** (loopback tests) and
**physically observed** (one owner-approved, read-only session; see "Evidence").

## 1. Gestures follow live notifications, not the configuration readback
* The gesture `EventEntity` is exactly as available as its input (ready, no fatal, child enabled, inputs group available).
  The notification configuration state (`preserve`/`automatic`, `read_failed`, coverage) no longer gates availability or
  the processing of validated live edges. It stays a separate diagnostic (`notifications.*`) and a Repairs issue.
* The runtime only suspends gesture continuity during a real configuration mutation or teardown (`_begin_mutation`).
  A failed/unknown readback never blocks real edges.
* Polls and snapshots only set raw levels and a baseline; they never create press/release/click/hold. A disconnect,
  reload or configuration change cancels half-built gestures; old edges are never replayed.
* Race: validated live notifications that arrive while the bootstrap snapshot is being read are held and applied over
  the snapshot (newest level wins, baseline only, never a fabricated edge); one follow-up read settles the case that a
  held level was older than the snapshot. Edges the device never delivered during an outage cannot be recovered.
* Diagnostics: `notifications.live_received` (validated live notifications seen) is independent of `notifications.error`.

## 2. `0x11` read response and Repairs outcome
* Observed on a real Quido ETH 30/3: `0x11` answers `61 ff ff ff ff` — the firmware also sets the two padding bits of the
  4-byte mask. The strict parser rejected this (non-existent channel bit) and caused `read_failed`. Only the `0x11` mask
  now ignores set padding bits; the length stays exactly ceil(N/8) (partial/excess rejected) and every other
  bitmap/instruction stays strict. Enabled format 97 without a mask = coverage unknown; format 66 and disabled carry none.
* The notification Repairs flow reports success only when, after the fresh read (and, under `automatic`, the bounded
  reconcile), the current policy is verified (`notif.error is None`). Otherwise the form is shown again with
  `still_failing`, the issue stays and nothing is called fixed. `preserve` never writes.

## 3. Channel entities and option pickers
* Every input/output **channel** entity exposes integer `physical_channel` and `channel_type` (`input`|`output`);
  never the parent device. (Temperature slot entities are not part of this: they carry no such attributes.)
* The input/output/counter-action pickers show `<number> — <name>` where the name is read from the HA sub-device at
  every open: user name, then the device name HA holds (imported hardware name or translated fallback), then the
  runtime's imported name; offline the registry alone is used. Selected values stay the plain channel numbers.

## 4. Independent hardware-counter polling
* New option `counter_poll_interval`: whole seconds 1..60, default 5. `poll_interval` stays 5..300, default 30 and no
  longer reads counters. A higher counter rate loads the Quido and Home Assistant more; 30 s / 5 s is a starting
  proposal, not a certification.
* Only active (read-edge not off, or managed) counter channels are read. With none, no periodic `0x60`/`0xF1` counter
  traffic exists. `0x60` is always C=0: explicit ascending channel list of exactly the active counters (no
  batch limit other than the 60 counters that exist; the 12 of `0x6B`/`0x61` is **not** transferred to `0x60`; physically only
  lists of 5 and 2 were observed, longer lists are documented-only) and the all-counters form (`00`) only when the active
  set IS every counter-capable input. Values map to channels strictly by
  request order. The transport refuses any `0x60` parameter that is not `00` or plain channels 1..60 (no reset bit).
* Each counter read is paired with `0xF1` uptime; the sample time is measured (monotonic). A read whose connection epoch
  changed meanwhile is discarded. `poll_now` = one full cycle plus one counter read. The watchdog uses the counter
  interval for the counters group.
* Counter reads never touch the `0x6A` boundary logic: edge reconcile still runs in the general cycle, and the counter
  lock serializes sample transactions with reset/repair/edge actions.

## 5. Durable-save economy
* The hardware counter value that is unchanged does not rewrite the store **unless** anything but the volatile
  `runtime_s`/`wall` differs (increment, total, quality, gap, reason, mode, width, epoch, coefficient, manual action,
  boundary, generation) or the durable record is older than `min(600 s, modulus / (4 * max_rate))`.
  Rationale: after a restart the elapsed time is measured from the durable timestamps; keeping `max_rate * age` below a
  quarter of the modulus preserves the ability to continue across a restart without a false ambiguity gap. 8-bit or
  fast counters get a bound shorter than the poll interval, so every read is saved (such a counter cannot be continued
  across a long gap anyway). Because the skipped state equals the durable checkpoint, no pulse can be lost or doubled by a
  crash; any pulse is saved atomically with checkpoint and total on the read that sees it.
* `stats.counter_saves` / `counter_save_skips` expose the real counts.
* **Storage (fix03, Pavel's decision; supersedes the fix01 backend and the fix02 owned writer, which are not shipped).**
  The integration uses Home Assistant's standard `Store` exactly as before fix01 (same file, schema, behaviour). Verified in
  HA 2026.11.0 and 2026.11.3: `Store.async_save` logs a disk `WriteError` and returns normally, so the integration cannot
  detect it; while Home Assistant is stopping it only records the data and writes it at the final-write step, which cannot
  be cancelled through a public API. **Accepted limit:** a failed disk write can go unnoticed and a device action or counter
  commit can follow; it is not claimed that every failed persistence prevents a hardware action. Errors reported as
  exceptions (`StoreSaveError`, read-only/corrupt/foreign document, `problem`) stay fail-closed: save before act, no send,
  memory unchanged. Characterised with the real Store in `tests/ha/test_store_failure_ha.py`; fake-backend tests cover the
  propagated-exception paths only. No fsync claim; crash/power loss can lose the last change.
* **Early shutdown gate (fix03, completed by fix04).** HA stop order (2026.11.0 and 2026.11.3): shutdown jobs
  (`async_add_shutdown_job`, public, 20 s; `hass.is_stopping` is still **False** in this stage) -> `EVENT_HOMEASSISTANT_STOP`
  (100 s) -> final write (60 s) -> close. Config entries are not unloaded at shutdown. One `ShutdownGate` per HA instance
  is created through the public API on first contact (`async_setup`, or the first line of `async_setup_entry`, before any
  await): a synchronous callback job (`begin`, runs inline), a coroutine job that closes the sockets without waiting for the
  device, and a STOP listener as backstop. Every runtime registers in the gate at construction, i.e. also while its setup is
  still awaiting the store / first connect; setup re-checks the latch after the store load, before `runtime.start()` and
  after the first connect and then stops the runtime and raises `ConfigEntryNotReady`. `begin` calls the idempotent,
  terminal `DeviceRuntime.begin_shutdown()`: gestures/timers cancelled, controller closed, tasks cancelled, `start`/`resume`
  inert, **and the connection is blocked** (`QuidoConnection.block()`): no request of any kind (read or write, retries,
  poll, bootstrap, reconnect, queued behind the connection lock) is handed to the socket; the check is repeated after every
  wait, immediately before the write. Normal unload/reload never sets the latch (the old runtime is discarded from the gate).
  Limits: bytes already handed to the socket cannot be revoked; a Store write HA already accepted is not cancelled; an entry
  set up for the first time on the instance after HA already launched its shutdown jobs (and before STOP) has no signal -
  HA exposes none for that window; entries already known to the gate are covered at every await.

## Evidence
* Physical (read-only, one session, 15 requests, no writes): identity Quido ETH 30/3; `0x11` = `61 ff ff ff ff`; `0x16` = `00`;
  `0x60` all-form 16-bit 30 values (identical on two reads); selected lists of 5 and 2 channels answered with that many
  values. Selected-list ordinal mapping with non-zero values and lists longer than 5 were **not** observed.
* Simulated: everything else (loopback simulator and a fake store).

## Open points
* Selected `0x60` lists: mapping of non-zero values and lists longer than 5 are not physically observed (documented in the manual only).
* `0x11` enabled in format 97 **without** a mask byte: the manual calls the mask optional (request wording); no real answer without it was observed, so the integration treats it as unknown coverage (`read_failed`, no writes). A decision whether it may ever mean "all inputs" needs the owner and physical evidence.
* Whether the device ever emits notifications while `0x11`/`0x16` report off was not observed (no unsolicited frame in the session).
* Rapid physical presses and the 20 s idle timeout hypothesis were not tested.
* HA 2026.11.3 results are listed in the final report when available.
