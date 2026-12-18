# Inputs, outputs and thermometers

**Language:** English · [Česky](../cs/inputs-outputs.md) &nbsp;|&nbsp; Back to the [documentation index](index.md). Pulse counters have their own guide: [counters.md](counters.md).


Every Quido channel becomes a real Home Assistant **child device** (`Input N`, an output, `Temperature N`) under one parent device for the module.
Child devices keep their identity, area, name and labels when you change profile, type, name, language or IP address.

Open the settings with *Settings → Devices & services → Quido → Configure*.

<p><a href="../assets/screenshots/en/quido-options-menu.png"><img src="../assets/screenshots/en/quido-options-menu.png" width="340" alt="Quido options menu listing General, Edit an input, Edit an output, Counter offset/adjustment/reset, Export, Import and Replace the Quido device"></a><br>
<sub>The <em>Quido options</em> menu: <em>Edit an input</em> and <em>Edit an output</em> are the entries used in this guide. <a href="../assets/screenshots/en/quido-options-menu.png">Full size</a>.</sub></p>

## Inputs

Choose the **profile** of an input under *Edit an input*: *Binary input*, *Button gestures* or *Pulse counter*. *Invert* swaps on/off in Home Assistant
only; it does not change the hardware or what a counter counts.

<p><a href="../assets/screenshots/en/input-28-profile-binary-input.png"><img src="../assets/screenshots/en/input-28-profile-binary-input.png" width="340" alt="Input 28 profile dialog with Profile set to Binary input and the Invert switch off"></a><br>
<sub>Profile selection of input 28 (<em>Binary input</em>). The same first step offers <em>Button gestures</em> and <em>Pulse counter</em>. <a href="../assets/screenshots/en/input-28-profile-binary-input.png">Full size</a>.</sub></p>

### Binary input

* Pick any binary-sensor class offered by your Home Assistant, or none (generic on/off). A class you set later via *Settings → Entities → Show as* wins and is never overwritten.
* Inversion is independent of the class. The main binary sensor has two attributes: `inverted` (your inversion option) and `raw_state` (the last input level
  read from the Quido *before* inversion, `true` = input active on the wire). `raw_state` is `null` while the input is unavailable or unknown, never the last
  value shown as current. The state itself respects the inversion. Gesture and counter inputs also get a diagnostic binary sensor *Raw state* that shows the
  real raw level and ignores the inversion option; it is disabled by default.

#### Publication delay (debounce)

Per input: 0 to 10000 ms in steps of 50, default 0 = immediate.

<p><a href="../assets/screenshots/en/input-28-binary-sensor-publication-delay.png"><img src="../assets/screenshots/en/input-28-binary-sensor-publication-delay.png" width="340" alt="Input 28 binary sensor dialog: device class None, publication delay 0 ms, delay mode Fixed window"></a><br>
<sub>Binary sensor options of input 28: device class, publication delay and delay mode. <a href="../assets/screenshots/en/input-28-binary-sensor-publication-delay.png">Full size</a>.</sub></p>

* Mode *Fixed window* (default): the first change starts the wait, later changes do not move its end, and the newest level is shown at the end.
* Mode *Restart on every change*: every further real change starts the full wait again, so the last level is shown only after the full delay without any change.
* If the level at the end equals the one already shown, nothing changes (no invented intermediate state or edge).
* `state`, `raw_state` and `inverted` always describe the **published** level. On a lost connection the sensor becomes unavailable at once and all waits are
  cancelled; after reconnect the freshly read level is shown without delay and nothing from before the outage is replayed. The first state after setup is also shown without delay.
* Counters, gestures and the diagnostic *Raw state* sensor are never delayed; nothing is written to the Quido. Saving the options reloads the integration, which cancels a running wait.
* A delay slows real changes and may hide short pulses (a pulse that straddles the end of an already running fixed window can still be published); polling and
  notifications cannot guarantee that every bounce is observed. Automated evidence: simulator tests with a controlled clock; the owner's general testing on a
  real Quido ETH has no separately recorded result for this feature.

### Button gestures

The Quido reports raw edges only; this integration recognises the gestures from **live notifications** (never from polls) and offers them as one *event*
entity (the primary entity of the input's child device, named like it) and as device triggers `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N`.
Gestures therefore need notifications enabled (see [installation.md](installation.md)).

<p><a href="../assets/screenshots/en/input-28-button-gestures.png"><img src="../assets/screenshots/en/input-28-button-gestures.png" width="340" alt="Input 28 button gestures dialog: number of levels 4, hold step 250 ms, multiclick gap 200 ms, event format Quido"></a><br>
<sub>Gesture options of input 28 with the defaults. <a href="../assets/screenshots/en/input-28-button-gestures.png">Full size</a>.</sub></p>

| Option (UI label) | Range | Default |
| --- | --- | --- |
| *Number of levels* N | 1–10 (one shared setting for click counts 1…N *and* hold levels 1…N) | 4 |
| *Hold step T* | 100–10000 ms in steps of 10 | 250 |
| *Multiclick gap* | 100–1000 ms in steps of 10 | 200 |
| *Event format* | *Quido* or *Home Assistant* | *Quido* |

Use whole numbers; there is no rounding. Rules: a click result is reported after the *gap* (except the N-th click, which is immediate). A press of at least *T* is
a long press (levels at T, 2T, … N×T, once each); a long press cancels an unfinished click series. Event time is Home Assistant's time, not the physical press time.

Event types depend on the format: **Quido** `press`, `release`, `click_1 … click_N`, `hold_1 … hold_N`; **Home Assistant** `press_start`, `press_end`,
`single_press`, `multi_press` with `press_count`, `long_press_start`, `long_press_end`, usable with the native button triggers. The entity offers only the event
types of the chosen format; its attributes follow the chosen format and do not include the gap. Events stop while the input is unavailable or its event entity or
child device is disabled; a pending click is dropped and never completes after recovery. Gestures are discarded on disconnect, reload or configuration change and are
never replayed. Details and the compatibility limit of the Home Assistant format: [gesture-formats.md](gesture-formats.md).

## Outputs

Choose the **type** per output under *Edit an output*: **switch**, on/off **light**, on/off **fan**, on/off **siren**, simple **valve** (on = open, off = closed, no
position) or a hardware-timed **pulse button**. Each output child device has exactly one native entity. A valve is only another presentation of the same relay:
switching between switch, light, fan, siren and valve keeps your stored state and sends nothing.

<p><a href="../assets/screenshots/en/output-2-switch-pulse-options.png"><img src="../assets/screenshots/en/output-2-switch-pulse-options.png" width="340" alt="Output 2 dialog: type Switch, authority Home Assistant (restore after restart), pulse length 0.5 s, pulse mode Wait"></a><br>
<sub>Output options of output 2: type, authority, pulse length and pulse mode. Pulse length and mode only apply to the pulse button. <a href="../assets/screenshots/en/output-2-switch-pulse-options.png">Full size</a>.</sub></p>

* Changing the type does not itself switch the relay (a saved Home Assistant-authority target may later be restored after a reconnect or reload).
* **Authority** — *Home Assistant* (default): your last request is stored and restored after a restart or reconnect once the unit's identity is verified (so a light
  you turned on is turned on again after a power failure — be sure that is what you want). *Device*: the device state always wins and nothing is restored.
* Entities show the **readback** from the device; the requested state and `pending`/`conflict` flags are attributes. If something else keeps changing the output,
  enforcement stops after three attempts and a *Repairs* item lets you retry. Polls, reconnects and restarts never clear this conflict latch; only your explicit action does.
* **Offline:** new commands are rejected with an error, nothing is queued, requested states are kept; after reconnecting and verifying the identity the latest
  Home Assistant-authority target is restored (no backlog).
* Disabling a channel's child device (or the parent, or unloading) cancels any write that has not yet reached the socket; a write already on the wire cannot be
  recalled. Unload, reload and remove never switch an output off.

### Pulse button

Length 0.5–127.5 s in steps of 0.5 s. One hardware timed command is sent, never retried, queued or replayed, and the integration never switches the output OFF itself.
The end of the pulse is checked automatically shortly after `length + 0.1 s` (read-only).

* Pulse mode **Wait** (default): if the reply is lost the outcome is *unknown* and further pulses are blocked until the device is verified idle or you confirm in
  *Repairs*; a pulse is also refused while the relay reads ON or a hardware timer runs.
* Pulse mode **Restart**: a new explicit press may overwrite a running or unverified pulse even while the output is on; a shorter new pulse can shorten the older one.
* A press while the Quido is unavailable is refused, never queued; a press that overlaps the sending of the previous press is refused in both modes.
* **The pulse state is kept in memory only (nothing is stored): a Home Assistant restart or reload forgets it, the history of earlier pulses is lost, and neither the
  real hardware timer nor the physical state of the load is proven.**

## Thermometers

Every thermometer slot becomes a child device `Temperature N` with a temperature sensor. The unit comes from the device; if it cannot be read the sensor is unavailable.
Sensor detection can take about 10 s (manufacturer manual).

## Names

Home Assistant user name > the first hardware name imported when the child was created > a translated fallback with the physical number (Input 3, Switch 3, Light, Fan,
Siren, Valve, Pulse). Hardware names are read-only, ASCII only (other encodings fall back); a reload never overwrites your names. Every input/output *channel* entity has
the attributes `physical_channel` (integer) and `channel_type` (`input` or `output`).

## Many channels at once

Use the YAML export/import described in [import-export.md](import-export.md) instead of editing 100 channels one by one.
