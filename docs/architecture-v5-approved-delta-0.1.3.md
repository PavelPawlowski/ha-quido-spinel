# Architecture v5 — approved delta 0.1.3: RAM-only pulse state, fast verification, per-output `restart` mode

> **Historical approval record.** This document keeps the wording of an owner approval. Its implemented content is merged into the canonical current contract [design.md](design.md) (scope and numbers: [requirements-freeze.md](requirements-freeze.md)); where the texts differ, those two apply. It is not a competing source of current behaviour and authorises no real-device operation.

Authority: explicit owner instruction (quoted in the evidence handoff, not reproduced here), superseding the pulse persistence of 0.1.0–0.1.2.
It does **not** authorize any real-device or real-Home-Assistant operation; development stays loopback-only. It changes nothing about
output `0x20`, notification `0x10/0x15` or counter `0x6A` permissions.

## 1. What changed and what the owner accepted

* **No pulse guard is stored.** No `in_flight` / `uncertain` / `none` per-pulse record, no timestamp/metadata and no compensating write reaches
  the Home Assistant Store from any pulse path (press, ACK, refusal, lost ACK, verification, release, manual Repairs confirmation, startup).
  The number of Store writes caused by a pulse is therefore **zero**, never more than a comparable run without pulses
  (`tests/ha/test_volatile_pulse_ha.py` counts the real `Store.async_save`).
* The owner **accepted** the consequences: after a Home Assistant restart/reload the history of earlier pulses is lost and **no durable pulse
  guard exists**. Pulse state is a bounded in-memory record, at most one per output (so at most the number of outputs). This is an accepted
  limit, not an open blocker. The actual hardware timer and the physical state of the load are never proven by it.
* Everything else in the Store is unchanged (targets, counters, profiles, transitions, names, the owner-accepted swallowed-error limit of the HA `Store`).

## 2. Pulse modes (per output, option `pulse_mode`)

| mode | a new explicit press while a pulse runs / its end is unverified |
| --- | --- |
| `wait` (default; = 0.1.2 behaviour inside a running process) | refused (`pulse_in_progress` = plain wait; `pulse_guard` = unknown outcome, see Repairs) |
| `restart` (opt-in) | a new **explicit** press may overwrite a running or uncertain pulse, even when the output reads ON. A shorter new pulse can shorten the older one (physically observed once, 4 s → 0.5 s, one device; not a guarantee) |

Both modes: online + identity verified + enabled + button type + valid length + current mode epoch are required; a press while unavailable is **rejected
and never queued**; one hardware `0x23` per press, never retried, replayed or queued; never an automatic `0x20` OFF; no side effects of an options change,
reload or reconnect. (Home Assistant itself may silently skip a service call to an *unavailable* entity without any exception: verified, the integration is then not
reached and nothing is sent or queued.) `restart` skips the OFF/no-timer preflight (overwriting a running timer is its purpose); `wait` keeps it
(OFF, and `0x33` without remaining time when supported).

**OPEN / NOT ACCEPTED by the owner:** a press that overlaps the *previous press's own send/ACK window* is refused in **both** modes (`in_progress`),
never queued. The owner has not decided between rejecting and queuing; the conservative rejection is implemented and must not be read as owner consent.

## 3. Races and generations

Per output a `_Pulse` record carries a token (identity), mode epoch and connection epoch. A press reserves the output **before any await**. A stale
watchdog, a verification read that was in flight, or an ACK that arrives after a newer press can never release, replace or mark uncertain the newest record
(identity comparison at every commit). A restart press that fails *before anything reached the device* (offline, cancellation, device refusal ACK 02/03/04)
puts the previous record back, because the hardware is unchanged. Stop/unload/shutdown, child disable and `begin_shutdown` drop the RAM state
(watchdogs cancelled); after re-enable or reload the next `wait` press is derived from the hardware (`0x30`, `0x33`).

### 3a. Fix01: the `wait` preflight is one session's evidence (independent QA F1)

The default `wait` preflight (`0x30` + `0x33`) is valid for exactly one session = connection epoch + identity session (every identity (re)verification/loss of the runtime link starts a new one, also on
the same TCP connection). A change between the two reads, after the last response, or at the real socket handoff (the send precondition the transport evaluates immediately before the write also compares the
session and the mode epoch) refuses the press (`pulse_unverified`; nothing sent, nothing stored, no automatic retry); the user's explicit second press re-reads on the new session. Applies to the
`0x33`-unsupported (ACK 02) fallback alike. `restart` has no preflight and is unchanged (it is still voided by a changed mode epoch/type, disable, shutdown). Rejected reason mapping for a press cancelled before the write:
closed > disabled > mode > unverified (stale session) > offline.

## 4. Fast verification

* ACK from the real socket handoff (`SendGuard.written_at`), not queue entry. First targeted check at **handoff + length + 0.1 s**, never earlier
  (also not from the 30 s poll cycle).
* Evidence = two *fresh* requests issued after that threshold on one stable connection epoch and the current mode epoch: `0x30` reads OFF and, when
  supported, `0x33` reports not-active and 0 ticks. Order/atomicity is not claimed (`0x33` may be read before the final OFF). A reading in flight over
  a reconnect, a different mode generation, or for a superseded pulse is discarded.
* Positive remaining time: the next check is scheduled at `ticks × 0.5 s + 0.1 s`, at least 0.5 s after the previous check, bounded by a fixed 10 s grace
  after the threshold; otherwise 0.5 s spacing within the same grace. No busy loop. At the end of the grace the outcome becomes `uncertain` (Repairs).
* Only a clean ACK 02 without payload on `0x33` means *unsupported*. ACK 03/04/05/255, ACK 02 with payload, malformed payload, timeout, link error: *unknown*,
  never unsupported, never evidence. With a confirmed *unsupported* `0x33`, verified OFF after the minimum time is sufficient (owner risk accepted: a silent timer
  on other firmware cannot be detected; documented). In `wait`, an unknown `0x33` blocks and raises the Repair; in `restart` an explicit press may execute.
* After a lost ACK there is no automatic retry; the outcome is *unknown* until verified or confirmed in Repairs (the confirmation requires the relay to read OFF
  and sends and stores nothing).
* Hardware observation (sanitized, synthetic example, one device, no claim about the contact): a 3 s pulse read at +1.026 s `83 04` (active, 4 ticks), at +3.3 s `03 00`
  (`tests/fixtures/observed_pulse_vectors.py`). The device was not observed to push the remaining time by itself.

## 5. Legacy upgrade / downgrade

* 0.1.2 stores may contain `guards` entries (`in_flight` / `uncertain`). 0.1.3 reads the document with the `guards` table kept **verbatim and uninterpreted**
  (any JSON shape; a malformed table never makes the Store unusable), never shows it as a current guard, raises no Repair from it, and does not write because
  of it ("no forced migration write"). An unrelated Store write (e.g. a persistent output target) writes the same payload back unchanged, so a downgrade can still read it.
  The old fields are stale after a restart by definition and are not evidence.
* **Downgrade to ≤ 0.1.2:** the old version would read a preserved legacy `in_flight` guard as current after a restart, mark it `uncertain` and raise a Repair; confirm it
  in Repairs (the relay must read OFF). It cannot be fixed from 0.1.3. Removing the config entry deletes the whole document as before.
* Schema version stays `1`; no new field is written.

## 6. Tests that the owner change made legacy-incompatible

See the REPORT of this change for the exact list. In short: tests that asserted a guard saved before send, a `store` refusal of a pulse, a failing-save window of `uncertain`,
guards restored/`uncertain`-marked at startup, guards surviving disable/unload, and the `length + 2 s`/two-idle-readings restart rule were removed or re-expressed for RAM-only semantics.
