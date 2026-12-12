# Quido ETH (Spinel TCP) for Home Assistant

<p align="center"><img src="docs/assets/quido-banner.png" alt="Quido ETH (Spinel TCP) for Home Assistant" width="700"></p>

Home Assistant custom integration for **Papouch Quido ETH I/O modules only** (USB, RS232/RS485, WIFI and other Quido families are not supported) speaking the *Spinel format 97* binary protocol
over a TCP connection (the Quido runs as **TCP server**, Home Assistant connects to it). MIT licensed
(Copyright (c) 2026 Pavel Pawlowski). Czech guide: [README.cs.md](README.cs.md).

> **Status — read first.** The integration has been tested by its owner on a real Quido ETH module with Home Assistant,
> in addition to the automated tests that run against the public manufacturer manual and a *loopback simulator*.
> This documentation does not name a tested model or firmware version, gives no timing figures and does not claim
> compatibility with every Quido ETH model or firmware. Installation from the public Marketplace has not been verified.
> See [docs/support.md](docs/support.md) for the difference between documented, simulated and hardware-tested.

## What you get

| Quido part | Home Assistant |
| --- | --- |
| the module | one parent device (manufacturer, model, firmware, serial) with a *Connection* diagnostic binary sensor (connectivity) |
| every input | a real **child device** `Input N` (named from the device or `Input N` / `Vstup N`) with, per profile: a **binary sensor** (any Home Assistant binary-sensor class or none, optional inversion), **button gestures** (one *event* entity, the primary entity of the child device and named like it, + device triggers) or a **pulse counter** (sensors); counter and gesture inputs also get a diagnostic binary sensor *Raw state*, disabled by default |
| every output | a child device with exactly one native entity: **switch**, on/off **light**, on/off **fan**, on/off **siren**, simple **valve** (on = open, off = closed, no position) or a hardware-timed **pulse button** |
| every thermometer slot | a child device `Temperature N` with a temperature sensor |

Child devices are Home Assistant *composition* (`ChildDeviceInfo`), not `via_device`. They keep their identity, area,
name and labels when you change profile, type, name, language or IP address. One config entry = one TCP session per physical Quido.

## Requirements

* Home Assistant **2026.12.0 or newer** (native button triggers and the child-device API). Tested on **2026.12.0**, Python 3.14, with the real core; no maximum version is enforced.
* A **Quido ETH** with Spinel format 97 in **TCP server** mode. UDP and Quido-as-TCP-client are not supported.
* The device's `0xF3` name/version text must report the family exactly `Quido ETH`; anything else (USB, RS, WIFI, a non-Quido device) is rejected with an "only Quido ETH is supported" error. A usable `0xF3` text is **required**: a device that refuses it, does not answer or returns malformed text is rejected ("no usable name/version text"), even if its manufacturing data and counts look plausible. Some older firmware may therefore be rejected (not all old devices are known to fail); if yours is, open an issue with the model and firmware version only — never serial numbers, MAC addresses or raw captures.
* Input/output/thermometer counts are read from the device through the machine-readable `0xF3` counts request whenever it answers. The manufacturer manual states only that firmware 4.50 added that request; support depends on the device's actual response, not on a firmware number.
  Only if the device explicitly answers that request with "invalid instruction" (ACK 02) are the counts inferred from the exact model strings `Quido ETH 3/0`, `10/1`, `4/4`, `8/8`, `30/3`, `60/3`, `100/3`, `0/2`, `2/2`, `2/16` and `2/32` (a valid `0xF3` text bound to the manufacturing identity is still required; a timeout, malformed text or any other error is rejected; a zero input or output count is allowed only for `3/0` and `0/2`).
  The list comes from the manufacturer's catalogue of channel combinations (<https://en.papouch.com/io-modules/quido/ethernet/>); it is *model* evidence only. What a historic firmware actually answers is **unknown**, and no result for an individual listed string is recorded. No specific model or firmware is named as verified and exhaustive compatibility is not claimed (see [docs/support.md](docs/support.md)).

## Prepare the Quido (by default the integration only reads device settings)

1. Set the network mode to **TCP server** and note the local **data TCP port** (not the web or Modbus port).
2. *Change notifications* (single-input `0x15` and/or whole-input `0x10`) are needed for instant inputs and button gestures. Without them the
   integration only polls (default every 30 s), shows a *Repairs* warning and **no button gesture can be produced**. Two ways:
   * **Keep Quido settings (default):** enable the notifications yourself in the Quido (for example with Spinel Terminal or the device web page). The integration only *reads* them and writes no notification settings; a partial mask or both modes on are left as found, not corrected. Coverage is the union of both modes (single-input mode covers every input, a format 97 mask the masked inputs); it is shown in the diagnostics and Repairs but **does not decide whether a gesture entity is available** — a validated live notification always reaches the gesture logic, even when the configuration readback failed. Polling only refreshes input levels and never creates a press, release, click or hold. A *Repairs* warning appears only when nothing is covered at all.
   * **Manage notifications automatically (explicit opt-in):** the running integration may switch the notifications on and set their mask (it prefers single-input mode, otherwise whole-input with all known inputs), verified by readback. **This can affect other clients of the same Quido and may briefly interrupt input events**; it writes notification settings only (`0x10`/`0x15`, for all inputs, device-wide) and only after the device identity and capabilities are verified; the option does not by itself change filters, network settings or names and is separate from output control and counter-edge management. A configuration readback is not proof that notifications reach Home Assistant, and a failed or uncertain result is reported, not blindly retried or rolled back. Switching back to *Keep* or unloading leaves the device as it is and does not restore the previous configuration. Choose it in the setup step or in *Options → General*; the setup connection check itself never writes.
   "Configured" (read back from the device) is not "delivery observed" (a real input message arrived since the last configuration or reconnect); the diagnostics show both.
3. For pulse counters set the counter mode (edges) and the input filter on the device. By default the integration only reads the counter mode (the input filter is not read, shown or managed by the integration), and choosing the counter profile alone is not consent to write. Optionally, per counter input, you can select *Manage the counter edge* (rising/falling/both) and confirm it: after a fresh read of the mode the integration then writes that one input's mode, only when it differs and at most once per bootstrap (every new connection, a same-connection re-bootstrap after you re-enable a child device or after the Quido's uptime decreased, and an explicit Repairs retry each start one permitted attempt), never selector 0. **That may reset the hardware count** (Home Assistant keeps its totals and starts a fresh baseline, but pulses in the uncertain window cannot be recovered and rates stay unknown until continuous samples exist) and affects other consumers; a lost reply does not mean nothing happened, and the result is verified by readback. It never touches the input filter or other channels; leaving it keeps the device as it is, with no automatic undo.
4. Close other Spinel clients (for example Spinel Terminal): some firmware accepts a single session only.

## Install

*Public Marketplace/HACS path (not verified):* Settings → Marketplace → *Add from link*
→ `https://github.com/PavelPawlowski/ha-quido-spinel` → Integration → Install → restart if asked.

*Manual path:* copy the folder `custom_components/quido_spinel` into your Home Assistant `config/custom_components/`, restart
Home Assistant, then Settings → Devices & services → **Add integration** → *Quido ETH (Spinel TCP)* → host and data port. The setup
connection check connects to that address only, reads the manufacturing data, the input/output counts and the name/version, and writes nothing; it does not read the notification status. The entry is created on confirmation and then runs with the policies you chose (Keep or Automatic notifications, per-input counter edge, outputs).

**Update:** replace the folder (or update through the Marketplace) and restart. Stored targets and counter totals are kept.
**Rollback:** an older version refuses a newer storage schema (a Repairs issue appears, nothing is overwritten); install the
newer version again or remove the entry. **Remove vs uninstall:** *removing the entry* deletes this device's stored targets,
counter ledgers and name metadata and never switches an output; *uninstalling the code* alone leaves the entry and its storage in
place (the entry then fails to load). Reloading never forgets stored state.

## Inputs

* **Binary sensor** — pick any class offered by your Home Assistant, or none. Inversion is independent of the class. A class you set
  via *Settings → Entities → Show as* wins and is never overwritten.
  The main binary sensor has two attributes: `inverted` (your inversion option) and `raw_state` (the last input level read from the Quido *before* inversion, `true` = input active on the wire). `raw_state` is `null` while the input is unavailable or unknown, never the last
  value shown as current. The state itself respects the inversion. The diagnostic *Raw state* binary sensor of gesture and counter inputs shows the real raw level and ignores the inversion option (gesture and counter logic use the inversion); it is disabled by default.
  **Publication delay** (per input, options → input → binary sensor): 0 to 10000 ms in steps of 50, default 0 = immediate (existing entries stay immediate). Mode *fixed window* (default): the first change starts the wait, later changes do not move its end, and the newest level is shown at the end. Mode *restart on change*: every further real change starts the full wait again. If the level at the end equals the one already shown, nothing changes (no invented intermediate state or edge). `state`, `raw_state` and `inverted` always describe the **published** level, so while a delay runs `raw_state` is the published pre-inversion level, not the current wire. On a lost connection the sensor becomes unavailable at once and all waits are cancelled; after reconnect the freshly read level is shown without delay and nothing from before the outage is replayed. The first state after setup is also shown without delay. A running wait finishes with the delay and mode it started with; saving the options reloads the integration, which cancels a running wait. Counters, gestures and the diagnostic *Raw state* sensor are never delayed, and nothing is written to the Quido. A delay slows real changes and may hide short pulses (a pulse that straddles the end of an already running fixed window can still be published); polling and notifications cannot guarantee that every bounce is observed. Automated evidence: simulator tests with a controlled clock; the owner's general testing on a real Quido ETH has no separately recorded result for this feature.
* **Button gestures** — the Quido reports raw edges only; this integration recognises the gestures from live notifications (never from polls) and offers them as one *event* entity (the primary entity of the input's child device, named like it, for example *Button Office*) and as device triggers `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N` on the input's child device. Events stop while the input is unavailable or its event entity or child device is disabled; a pending click is dropped and never completes after recovery. Gestures are discarded on disconnect, reload or configuration change and are never replayed.
  A click result is reported after the *gap* (except the N-th click, which is immediate). A press of at least *T* is a long press (levels at T, 2T, … N×T, once each); a long press cancels an unfinished click series.
  The event types depend on the per-input *Event format*: **Quido** (default) `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N`; **Home Assistant** `press_start`, `press_end`, `single_press`, `multi_press` with `press_count`, `long_press_start`, `long_press_end`, usable with the native button triggers. The entity offers only the event types of the chosen format; its attributes follow the chosen format and do not include the gap. Details: [docs/gesture-formats.md](docs/gesture-formats.md).
  Options (UI labels *Number of levels*, *Hold step T*, *Multiclick gap*, *Event format*): **Number of levels N** 1–10 (default 4; one shared setting for click counts 1…N *and* hold levels 1…N), **hold step T** 100–10000 ms step 10 (default 250), **gap** 100–1000 ms step 10 (default 200). Whole numbers only; no rounding. Event time is Home Assistant's time, not the physical press time.
* **Pulse counter** (first 60 inputs): the sensors you select in the counter options (default: *Total pulses*; available: *Raw counter*, *Total pulses*, *Pulses since last read*, *Pulse rate*, and — only with a unit and coefficient — *Energy kWh* / *Volume m³* plus *Power W* / *Flow m³/h*; coefficient = pulses per kWh or per m³). By default the hardware counter is
  only read (the integration sends no counter reset or subtract; only the separately confirmed per-input edge management above may reset it, as a side effect of its mode write). Resets, wraps and long outages are detected from the device uptime and a rate bound you set (default 50 edges/s, range 0.001–10000); ambiguous periods are
  recorded as **data gaps** instead of guessed. This is not a billing meter. Changing the coefficient affects future pulses only. *Pulse rate*, *Power* and *Flow* are an **estimate** from the time between observed counter increases (per input option *Rate calculation window / timeout*, 10–3600 s, default 60): unknown after a restart, reconnect or failed read until the next increase is seen, and exactly 0 only after a full window without any detected pulse (a timeout estimate, not proof that the power is really zero); see [docs/metering.md](docs/metering.md). Options → *Counter: offset / adjustment / reset* lets you, with confirmation, add your meter's starting reading once, adjust the converted total or reset it — in Home Assistant only: these three actions never write the hardware counter (only the separately confirmed per-input edge management above sends a counter-mode write, `0x6A`; see [docs/metering.md](docs/metering.md)).

## Outputs

* Choose the type per output in *Options*. Changing the type does not itself switch the relay (a saved Home Assistant-authority target may later be restored after a reconnect or reload).
* **Authority** — *Home Assistant* (default): your last request is stored and restored after a restart or reconnect once the unit's
  identity is verified (so a light you turned on is turned on again after a power failure — be sure that is what you want).
  *Device*: the device state always wins and nothing is restored.
* Entities show the **readback** from the device; the requested state and `pending`/`conflict` flags are attributes.
  If something else keeps changing the output, enforcement stops after three attempts and a *Repairs* item lets you retry. Polls, reconnects and restarts never clear this conflict latch; only your explicit action does — the Repairs retry, a new explicit command from you, an explicit change of authority or output type, or resuming a suspended output.
* **Pulse button** — length 0.5–127.5 s in 0.5 s steps. One hardware timed command is sent, never retried, queued or replayed, and the integration never switches the output OFF itself.
  The end of the pulse is checked automatically shortly after `length + 0.1 s` (read-only). If the reply is lost the outcome is *unknown*: in the default **pulse mode *Wait*** further pulses are blocked
  until the device is verified idle or you confirm in *Repairs*, and a pulse is refused while the relay reads ON or a hardware timer runs. Per output you can choose pulse mode **Restart** (Options → output): a new explicit press
  may then overwrite a running or unverified pulse even while the output is on; a shorter new pulse can shorten the older one. A press while the Quido is unavailable is refused, never queued; a press that overlaps the sending of the previous press is refused in both modes (the owner has not yet decided whether to queue instead).
  **The pulse state is kept in memory only (nothing is stored): a Home Assistant restart or reload forgets it, the history of earlier pulses is lost, and neither the real hardware timer nor the physical state of the load is proven.**
* Offline: new commands are rejected with an error, nothing is queued, requested states are kept; after reconnecting and verifying the identity the latest Home Assistant-authority target is restored.
* A **valve** is a presentation of the same on/off relay (on = open, off = closed, no position): switching between switch, light, fan, siren and valve keeps your stored state and sends nothing.
* Disabling a channel's child device (or the parent, or unloading) cancels any write that has not yet reached the socket; a write already on the wire cannot be recalled. Unload, reload and remove never switch an output off.

## Names

Home Assistant user name > the first hardware name imported when the child was created > a translated fallback with the physical
number (Input 3 / Vstup 3, Switch 3 / Přepínač 3, Light, Fan, Siren, Valve, Pulse). Hardware names are read-only, ASCII only
(other encodings fall back); a reload never overwrites your names.

## Polling, channel attributes and storage

* **General interval** (default 30 s, 5–300 s) refreshes inputs, outputs and temperature. **Hardware-counter interval** (default 5 s, 1–60 s) reads only the hardware counters of configured counter inputs and nothing at all when there is none. A shorter counter interval loads the Quido and Home Assistant more; 30 s / 5 s is a starting proposal, not a certified setting.
* Every input/output *channel* entity has the attributes `physical_channel` (integer) and `channel_type` (`input` or `output`); the parent device has none. In the options the channel pickers show the number and the current name of the Home Assistant sub-device.
* Unchanged counters are not rewritten to storage on every read; any pulse, state change or an old durable checkpoint is saved.
* **Storage limits:** the integration uses Home Assistant's standard storage (`Store`). When storage reports an error as an exception (corrupt or foreign file, a failing backend), nothing is sent to the device and the change is not counted as saved. **Known limit:** if the disk refuses a write, Home Assistant's `Store` only logs the error and does not report it to the integration, so in that rare case the integration cannot know that the save failed and may still switch an output or count a pulse; the on-disk state can then lag behind. A save accepted while Home Assistant is already stopping is written later by Home Assistant itself and cannot be cancelled. A crash or power loss can lose the last change (no fsync guarantee).
* **Shutdown:** when Home Assistant begins to shut down, the integration stops as early as Home Assistant's public shutdown signal allows: from then on it sends no new request to the device (no read and no write, including manual retries), rejects commands, stops polling and reconnecting, drops pending gesture timers, refuses to finish a setup that was still in progress and closes the connection without waiting for the device. Bytes already handed to the network cannot be taken back. Limit: an entry set up for the very first time after Home Assistant has already started its shutdown jobs receives no signal.

## Channel configuration as YAML (export / import)

*Configure → Export / Import channel configuration (YAML)* exports the Home Assistant settings of all inputs and outputs (profile/type, options, the
channel device's user name and area name; no address, `entity_id`, live state or counter values) and imports a file with any subset of channels. A listed channel
replaces that channel's whole setting, unlisted channels are untouched, channels beyond the model are omitted with a warning, areas must already exist,
and an import is validated, previewed and confirmed before one reload of the integration. No download button exists in Home Assistant options flows: copy the exported
text; import accepts pasted text or an uploaded file. JSON Schema for VS Code included. Automated evidence: simulator tests and an in-process Home Assistant; no separately recorded result for this feature from the owner's general testing on a real Quido ETH. Details:
[docs/import-export.md](docs/import-export.md).

**Replacing a Quido (0.1.10).** Every Home Assistant identity (devices, entity unique ids, triggers) uses a stable logical id, while the physical unit is verified on every connection, so *Configure → Replace the Quido device* can move an entry to another physical unit and keep entity ids, names, areas, automations and meter totals. The preview lists common/new/missing channels and the physical effects of the reload; missing channels are never deleted automatically; the new counter takes a fresh baseline and one data gap is recorded. *Reconfigure* only changes the address of the same unit (it works while the integration's own connection occupies the Quido's single-client port). Automated evidence is simulated; no replacement scenario on real hardware is separately recorded (the owner's general testing report is not disputed). Details: [docs/replacement.md](docs/replacement.md).

## Errors and Repairs

Service errors are translated (for example *The Quido is offline; the command was not queued*). Repairs items: notifications off,
output conflict (retry), pulse needs confirmation (only when the end of a pulse could not be verified; a normal pulse is checked automatically `length + 0.1 s` after it and raises nothing), suspended output (resume), unusable stored state, different unit at the address,
changed capabilities, unsupported device, counter off in the device, notifications could not be configured (automatic mode only), counter edge could not be applied (managed inputs only), Home Assistant event format switched off for an input (see below) and an unusable stored counter ledger (not fixable from Repairs). The pulse confirmation and the suspended-output baseline send nothing to the relays and do not authorise other output settings; an explicit output conflict retry may enforce the saved target and so can operate the relay; the notification and counter-edge retries read the device first and may write only while you still have that option enabled. See [docs/recovery.md](docs/recovery.md).

## Compatibility limit of the Home Assistant event format

Resetting an unfinished press on the Home Assistant-format event entity relies on private Home Assistant `EventEntity` internals that are verified only on Home Assistant 2026.12.0 (best effort, not a guarantee). The integration checks them at run time; if a check fails, that input's Home Assistant-format event entity becomes `unavailable` with a Repair issue, and the *Quido* format needs no such internals. Details: [docs/gesture-formats.md](docs/gesture-formats.md).

## Diagnostics

Redacted download: model, firmware, counts, poll mode, group availability, valid/invalid frame counters, per-output requested /
readback / conflict / pulse state, notification policy and delivery status, counter edge status. No addresses, serials or raw payloads (the report simply never contains them).

## Development

```
python -m pytest tests -q        # needs a venv with homeassistant==2026.12.0
```
Canonical design contract: [docs/design.md](docs/design.md) · protocol: [docs/protocol.md](docs/protocol.md) · A01–A23 traceability:
[docs/traceability.md](docs/traceability.md) · scope: [docs/requirements-freeze.md](docs/requirements-freeze.md) · contributing: [docs/contributing.md](docs/contributing.md).
