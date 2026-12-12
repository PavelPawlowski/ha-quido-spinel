# Approved architecture-v5 delta — 0.1.1

> **Historical approval record.** This document keeps the wording of an owner approval. Its implemented content is merged into the canonical current contract [design.md](design.md) (scope and numbers: [requirements-freeze.md](requirements-freeze.md)); where the texts differ, those two apply. It is not a competing source of current behaviour and authorises no real-device operation.

Owner: Pavel Pawlowski. Architecture owner: Dommel. Approved 2026-11-29. This is the authoritative **bounded update** to v5 and [design.md](design.md), not a new transport/actuator architecture. It supersedes only the old fixed-four-holds and blanket notification-configuration prohibition. All other frozen identity, persistence, output, counter, parser, naming and lifecycle contracts remain binding. No physical operation or deployment is approved by this document.

## 1. Shared gesture levels and confirmed DEV

One N, integer 1–10/default 4 (legacy storage key `max_clicks`), limits both exclusive short-click counts 1..N and progressive hold milestones T,2T,…,N*T once each. EN **Number of levels**, CS **Počet úrovní**. T/gap ranges/defaults/steps and all equality/release/cancellation semantics stay unchanged. Reconfiguration invalidates timers/generations, waits for known release and rejects removed higher triggers rather than remapping them.

The ordered DEV is **QUIDO ETH 30/3**, not received. Actual firmware, IP and thermometer count are unknown. General capability detection stays generic; 30/3 and bit/padding boundaries are synthetic fixtures, not physical PASS. Any later use beyond development is not permission to migrate, reconnect or contact production.

## 2. Notification permission and operator UX

Exactly two per-device policy choices, key `notification_management`:

| Stored value | EN | CS | Device configuration permission |
|---|---|---|---|
| `preserve` (default, also for missing legacy data) | Keep Quido settings | Ponechat nastavení Quida | Read only; zero 0x10/0x15 writes |
| `automatic` (explicit opt-in) | Manage notifications automatically | Spravovat notifikace automaticky | Only the narrowly described 0x10/0x15 operations below |

The opt-in can affect other clients and temporarily interrupt input events. Explain this before submission. It is independent of output type/authority and grants **no** reset, network/address/port/password, filter/sampling, counter, unit, name or relay permission. Existing explicit native output 0x20/0x23 authorization is unchanged and separate. Do not send Configuration Enable/unlock after ACK04.

Expose the policy in minimal onboarding/options UI. All config-flow connection/identity **probes remain read-only**, even if automatic is selected; only the running persisted entry may reconcile after verified identity/capabilities. Existing entries default to preserve without a hardware change. Changing automatic→preserve stops management and **leaves current hardware configuration in place**, with no hidden restore of an old mask or mode. Unload/remove likewise never restores or disables device notification settings.

Configuration failures have translated status/Repairs information. Automatic failure offers an explicit retry (e.g. the existing Repairs mechanism); retry first reads current state and obeys the current policy/identity. A stale repair cannot write after switching to preserve. No additional control entity or third policy is required.

## 3. Primary wire contract — specific Quido manual

Primary source: [Quido Spinel, 18 October 2023](https://cdn.en.papouch.com/data/user-content/spolecne/quido/quido-spinel_en.pdf), SHA256 `0b2ed84a11dfdcff078a4fd9abfbc7884e2a72d21518899a348446e8319fd70a`, pages14–15 (Frame97/ADR/ACK) and17–19 (notification modes). The generic 2005 examples do not redefine these commands or ACKs.

- Whole state: read **0x11** → enable/mode + model-width mask; write **0x10**, enable(0/1), optional mask. Read modes are 0x00 disabled, 0x42 enabled in format66, 0x61 enabled in format97.
- Single change: read **0x16** → exactly one enable byte 0/1; write **0x15**, exactly one enable byte 0/1. Whole and single are **independent**, not aliases.
- A whole mode must be confirmed off before enabling it again or changing its mask. Disabling invalidates/resets the old mask. The manual does **not** establish a particular disabled-mask readback value; never infer that it must be zero or reuse the old mask after disable. Verify off, then explicitly supply the desired mask; verify the final enabled mask exactly. Enabled-without-mask is documented as all inputs, but this manager uses the explicit capability-derived mask.
- All-input mask has ceil(Ninputs/8) bytes, big-endian bitmap ordering identical to 0x31, unused high bits zero. For 30 inputs: `3F FF FF FF`; bits31/32 cannot be set. For100 inputs:13 bytes, first byte0x0F. Derive from **verified actual counts**, not DEV target, selected profiles or channel names. No input channels → not applicable/no config writes; unknown/invalid counts → fail closed.
- Success is ACK00 with the exact response schema. Only a verified, correlated **ACK02 unknown-instruction** for a single-mode command, with valid error schema, may justify whole fallback. Timeout, checksum/framing/schema failure, generic exception or ACK01/03/04/05/06 is **not** unsupported and never triggers that fallback. Unexpected payload on an error must not masquerade as a supported unknown-instruction response. Do not match error strings.
- Configuration writes must use the **concrete verified ADR 0x00..0xFD**, bound to the checked product/serial and current connection epoch. Never write to universal FE or broadcast FF. Read-only identity discovery rules are unchanged.

## 4. Reconciliation sequence and bounded failure policy

One runtime owns one notification-configuration transaction lock; all requests use the existing single-reader/in-flight broker. Each write has a last-moment precondition for current automatic permission, identity, concrete ADR, capabilities, connection/lifecycle/policy generation. Never set a global unrestricted hardware-write permission. Already-written bytes cannot be recalled.

At setup/reconnect, policy application or explicit retry, read actual supported whole and single states first. Prefer single when supported. There is no implicit relationship between them:

1. **Single supported:** if whole is on, disable whole and confirm it is off before newly enabling single. If single is already on and whole off, write nothing. Enable single only if required, then read back both supported states and require the intended exclusive result. Existing both-on may be corrected only under automatic opt-in.
2. **Single read returns valid ACK02:** classify that discovery as unsupported and explicitly configure whole if needed. Read/confirm whole state, disable it first if enabled with wrong mask/format, confirm off, enable format97 with the full known-input mask, then verify mode0x61 and exact mask. Already matching whole mode needs zero writes; unsupported single never implies that whole was already enabled.
3. **Single write returns valid ACK02 after a supported read:** fresh reads are required before fallback. Only proceed to whole when single is verifiably off; if single may still be on and cannot be disabled/verified, stop with an error rather than create both-on. A verified unsupported-command observation may be cached by checked identity + reported firmware to avoid gratuitous retries within the runtime; never cache or replay unverified hardware configuration, and reread actual states after reconnect.
4. Any other read failure → unverified/error, no configuration writes from that incomplete discovery. Any failed/uncertain write → error/read-required, no speculative rollback or blind resend. Continue polling useful groups. Ordinary reads may discover that the desired state was achieved and clear the uncertainty without a write. A persistent failed-write mismatch waits for explicit retry/new connection/policy application before another bounded attempt; there is no transport write retry loop.

Poll always remains enabled. Ordinary cadence also checks configuration/coverage as needed. A healthy unchanged verification read must not cancel an in-flight hold or trigger writes. Newly observed drift/error invalidates continuity; automatic reconciliation is allowed only from a fresh valid read and a necessary mismatch, never gratuitous disable/enable on every poll or reconnect. Failure handling is bounded as above, not a tug-of-war with another client. Preserve mode never writes, including error recovery and retries.

## 5. Gesture continuity and observable state

Before the first potentially mutating await, synchronously invalidate event continuity, advance a management generation and cancel runtime-owned per-channel engines to UNARMED. Policy change/retry/reconnect also starts a fresh continuity epoch. Gate gesture emission and rearming throughout the transition; a delayed timer, old callback or release catch-up cannot leak a click/hold. Do not put a global reset into each entity removal.

After successful mode/mask readback, take a **fresh input snapshot**, apply existing notification-versus-snapshot race rules, and require a known released baseline before arming. Snapshot/poll never invents an edge; a held button through configuration stays UNARMED until release. On failed/unverified/off notification configuration, do not present the affected gesture channels as fully available. Binary polling, counters, outputs and temperature remain independently useful unless the underlying connection/identity itself fails.

Track coverage per channel: single enabled covers all inputs; whole format97 covers only mask-selected inputs for reliable event triggering. Whole format66 is not usable by this format97 client. Preserve retains partial masks and both-on external settings; report the limitation and deduplicate identical received state changes, without unauthorized correction. Automatic uses the selected verified mode for gesture evidence; an unexpected format/state invalidates continuity and prompts read-only verification rather than creating a gesture from a transition packet.

Expose policy, selected/observed mode/mask, supported/unsupported versus failed/unknown, configuration verification and generation/error separately from **live delivery observed**. A configuration readback is not physical delivery proof; only a validated actual input notification in the current verified epoch may mark delivery observed. One received channel/message is not proof of every contact, throughput or timing. New checksum/schema-invalid input never affects liveness, I/O, configuration or delivery evidence.

## 6. CI fixture and private-repo HACS delta

The reported `test_counter_child_groups_all_selected_sensors_with_correct_classes_and_units` actual0/expected250 was reproduced through the real HA/loopback path with a short measured interval and the unchanged5000/s guard. The original CI's own timing was unavailable; do not claim it was directly measured or that a warning/Python patch caused it. Keep the original250/0.25 assertions and valid configured rate, use fully explicit positive and negative sample times, and preserve the production plausibility guard. Record CI-parity commands for both HA2026.11.0/.3 and actual Python/runtime/dependency provenance.

Pavel also approved the **HACS job only** public-only condition. Keep hassfest and both test jobs enabled, their pins/commands unchanged, no continue-on-error, skip, warning suppression or blanket workflow disable. Test private/public condition fixtures statically. Skipped private HACS is not a test-job PASS, and local CI-parity PASS is not remote Actions PASS. Existing scoped App Actions/check/status403 is an observability limit, not authorization to widen permissions.

## 7. Acceptance and remaining gates

Retained vertical RED→GREEN: preserve zero writes; supported single; read/write ACK02 safe fallback and whole mask; timeout/checksum/malformed/ACK03/04/05 not fallback; readback mismatch; both-on correction only opt-in; transitions/known-release/no duplicate events; real full/single receives; 30/3 and padding; unknown identity/I/O/ADR fail-closed; reconnect no gratuitous writes; automatic→preserve/unload no undo; no relay/filter/network/counter configuration changes. Real HA flows/Repairs/options, EN/CS, shared-N1/4/10 and stale trigger rejection, deterministic CI assertion fix and regressions are independently verified by the same Codex session against exact frozen bytes.

This is version0.1.1 follow-up on a new agents branch after Pavel merged PR1; the accepted0.1.0 release remains immutable. All physical30/3/contact/50–100ms/OPEN-G2/metrology/Energy Dashboard/public HACS/Marketplace and actual live configuration acceptance remains **NOT EXECUTED**. No HA DEV/Quido/production contact, deployment, migration, merge, force or public visibility change is permitted in development. Local loopback tests only; parent alone publishes verified immutable NAS handoff.
