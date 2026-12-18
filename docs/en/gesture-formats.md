# Button gesture formats

**Language:** English · [Česky](../cs/gesture-formats.md) &nbsp;|&nbsp; Back to the [documentation index](index.md)


Owner-approved (software recognition of gestures is an accepted exception). Minimum Home Assistant **2026.12.0**.

## What is recognised, and by whom

The Quido module reports raw input edges only. **This integration** recognises presses, releases, click series and
hold levels from live validated notifications (never from polls or snapshots) with one recogniser per input.
Nothing here is reported by the hardware: the recognition is software. The owner's general report of testing on a real Quido ETH is not disputed; no per-feature result or timing figure is recorded.
Shared N (1..10, default 4), hold step T (100..10000 ms, step 10, default 250) and the multi-click gap (below) work as follows: a click series is measured **release → next press**; the N-th short release completes at once; a press
of at least T is long (release exactly at T is long); hold level k fires once at k×T, k ≤ N.

## Event format (per input, option `gesture_format`)

| Option value | Meaning |
|---|---|
| `quido` (default, also when missing or unknown) | event types `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N` |
| `home_assistant` | the standard Home Assistant button event types below |

One primary event entity per button input in both formats; unique id, entity id, name and device are unchanged.
The entity offers only the event types of the chosen format. Automations should match the types below or use the device triggers. The entity attributes follow the chosen format and do not include the gap. Changing the format reloads the entry; every pending click and hold timer is
cancelled without a synthetic event.

### Quido format
`press` and `release` for every physical edge (also the release of a long press, attribute `duration_ms`,
`hold_level`); `click_k` exactly once per completed series (attribute `count`); `hold_k` once per level (`level`).
No `click_1`/`click_2` is emitted on the way to `click_3`.

### Home Assistant format
| Event | When | Attributes |
|---|---|---|
| `press_start` | each physical press | |
| `press_end` | release of a **short** press only | `duration_ms` |
| `single_press` | a series completed with exactly one click | |
| `multi_press` | a series completed with 2..N clicks (declared only when N ≥ 2) | `press_count` |
| `long_press_start` | once, when the first hold threshold T is reached | |
| `long_press_end` | release of a long press | `duration_ms` |

Checked against the Home Assistant 2026.12.0 source: the native button `held` trigger and the `is_being_held`
condition treat **any later event** on the entity as the end of the hold. Therefore nothing is emitted on the
entity between `long_press_start` and `long_press_end` (no `hold_2..N`, no `press_end`, no click). This is a
deliberate departure from "every logical gesture on the entity"; the hold levels stay available as device
triggers. The native `pressed` trigger fires once on `single_press` (or on `multi_press` with a matching
`press_count`). Because HA's standard vocabulary has no event for the raw press of a series member, `press_start`
and `press_end` also fire for each click of a series, before the single result.
The HA-format entity uses its own translation key (`gestures_home_assistant`); the Quido one keeps `gestures`.

## Device triggers

`press`, `release`, `click_1 … click_N`, `hold_1 … hold_N` (labels, config shape and device id unchanged) exist in
**both** formats. They are fed by the recogniser through an integration-local dispatcher signal (per device
fingerprint and input), not by the event entity state, so `hold_2` fires in Home Assistant format although the
entity never shows it. Each trigger fires exactly once per gesture; two separate automations on the same
trigger both fire once; detaching an automation removes its listener; a reload keeps attached listeners and
drops pending gestures.

## Availability and lifecycle

Every gesture dispatch — also from a timer — is checked synchronously: the child device is enabled, the input's primary
event entity exists (enabled) and is available (identity verified, inputs group up). Otherwise nothing is delivered, neither
to the entity nor to device triggers. A failing inputs poll, a disconnect, unload, reload or profile change cancels every
pending click and hold timer; after recovery the recogniser re-arms only from a fresh released read, so no click or hold
is replayed. Availability of the gestures does not depend on the notification-configuration readback.
While the inputs group is unavailable no live notification feeds the recogniser; after recovery it re-arms only from a fresh
released read (or a live release), never from an edge seen during the outage.
When continuity is lost (outage, disconnect, reload, restart) the event entity **forgets** an unfinished press or hold it had
shown (state `unknown`, no `event_type`, like a new entity) instead of emitting a synthetic event, so the native
`button.is_being_held` condition is not true for a button the recogniser no longer tracks. Finished events (release, click
results) stay as history; a restored event type that the entity does not currently offer (for example after lowering N or changing the format) is dropped. HA offers no supported API to clear
the last event, so the integration resets the name-mangled last-event slots of `EventEntity` (a test fails loudly if a later HA renames them).

### Compatibility gate — best effort, not a guarantee
The reset relies on internals of Home Assistant's `EventEntity` that are **not a supported API** and were verified **only on
Home Assistant 2026.12.0**; the same names in a later release do not prove the same meaning, and no maximum Home Assistant
version is enforced. Therefore the Home Assistant event format is guarded at run time (structurally and by behaviour):
* when the entity is set up a throw-away probe (never added to Home Assistant, so nothing is published or fired) must register
  an event and be emptied by the reset;
* every reset on the real entity is verified (it must read as empty afterwards); any error raised while resetting or verifying is
  caught at that adapter boundary (cancellation is not swallowed) and closes only that input, so one input's problem never
  interrupts the cancel of its neighbours or of the whole inputs group;
* every real event is validated on the entity **before its device trigger is dispatched**: the event type and attributes must be
  the mapped ones and the state timestamp must differ from the previous one (Home Assistant 2026.12.0 orders events strictly, also
  under a frozen clock, so a rapid legitimate burst is not flagged; a future Home Assistant that lets two events share a
  timestamp would close the entity, the safe direction). Gestures that have no entity event by design (hold levels above 1) need
  only an available, verified entity. A rejected event is never published (the entity goes `unavailable` instead) and its device
  trigger is not fired. The Quido format does not gate device triggers on this check.
If any check fails, that input's **Home Assistant-format** event entity is published `unavailable` at once (before the stale
event could be shown), nothing is delivered to it or to its device triggers, and a Repair issue ("Home Assistant event format
switched off") says what to do: choose the Quido format for the input or update the integration. Nothing is fabricated (no
`long_press_end`/`press_end`), no setting is changed, outputs, counters and other inputs are unaffected, and only a fresh setup
(reload) re-checks. The Quido format needs no such internals for the native hold logic (it does not declare the standard hold
types); there an unclearable stale unfinished press is only cosmetic, so that format is not gated (a warning is logged).
The check is structural/behavioural only and cannot prove equivalence with future Home Assistant semantics. Entity update and device-trigger dispatch run one after the other in the same event-loop callback; there is no atomic transaction across them, and a change of semantics that keeps type, attributes and timestamp behaving as expected is not detected.

## Multi-click gap

Default for a new or missing value: **200 ms**. Choices: 100..1000 ms, step 10. A stored value is never
migrated or rounded: a stored 100 stays 100, and the options form displays it and accepts it unchanged (also when only
the format or another field changes). A missing
value is distinct from a stored one (it is not written back).

## Automations and Node-RED

* Device triggers (`press`, `release`, `click_k`, `hold_k`) are the same in both formats and do not depend on the entity's event vocabulary.
* The Node-RED "device" trigger lists the same trigger types per device. Real Node-RED was **not** tested:
  only Home Assistant's `device_automation` API (listing, validation, attach, callback) was exercised in-process.
  Manual acceptance in Node-RED remains open.
* No separately recorded hardware result for this feature: the automated evidence is simulated on loopback with controlled time (the owner's general report of testing on a real Quido ETH is not disputed).
