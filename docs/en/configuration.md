# Configuration (options, intervals, notifications, storage)

**Language:** English · [Česky](../cs/configuration.md) &nbsp;|&nbsp; Back to the [documentation index](index.md). Per-channel settings: [inputs-outputs.md](inputs-outputs.md), [counters.md](counters.md).


All settings live under *Settings → Devices & services → Quido → Configure* (the *Quido options* menu). *Reconfigure* in the entry's three-dot menu only changes the
host and port of the **same** physical unit; a different unit uses *Replace the Quido device* ([replacement.md](replacement.md)).

| Menu entry | Use it for | Guide |
| --- | --- | --- |
| General (intervals and notifications) | poll intervals, notification policy | this page |
| Edit an input | profile, binary sensor, gestures, pulse counter | [inputs-outputs.md](inputs-outputs.md), [counters.md](counters.md) |
| Edit an output | type, authority, pulse button | [inputs-outputs.md](inputs-outputs.md) |
| Counter: offset / adjustment / reset | starting reading, adjusting or resetting the Home Assistant total | [counters.md](counters.md) |
| Export / Import channel configuration (YAML) | many channels at once, backup | [import-export.md](import-export.md) |
| Replace the Quido device | swap the physical unit, keep entities | [replacement.md](replacement.md) |

## General options

<p><a href="../assets/screenshots/en/general-options-polling-and-notifications.png"><img src="../assets/screenshots/en/general-options-polling-and-notifications.png" width="340" alt="General options dialog: poll interval 30 s, hardware counter interval 5 s, input notifications Keep Quido settings"></a><br>
<sub>The <em>General</em> dialog with the defaults. <a href="../assets/screenshots/en/general-options-polling-and-notifications.png">Full size</a>.</sub></p>

* **Poll interval** (default 30 s, whole seconds 5–300): a full read of inputs, outputs and temperature.
* **Hardware counter interval** (default 5 s, whole seconds 1–60): reads only the hardware counters of configured counter inputs, and nothing at all when there is none.
  A shorter interval loads the Quido and Home Assistant more; 30 s / 5 s is a starting proposal, not a certified setting. It is independent of the rate window of a counter
  ([counters.md](counters.md)).
* **Input notifications:** *Keep Quido settings* (default; the integration only reads them and writes no notification settings) or *Manage notifications automatically*
  (explicit opt-in, device-wide for all inputs). Read the warnings in [installation.md](installation.md#2-prepare-the-quido) before enabling the automatic mode:
  it can affect other clients of the same Quido and may briefly interrupt input events, and switching back to *Keep* does not restore the previous configuration.

Notification coverage is the union of both modes (single-input mode covers every input, a format 97 mask the masked inputs). It is shown in the diagnostics and Repairs but
**does not decide whether a gesture entity is available**: a validated live notification always reaches the gesture logic. Polling only refreshes input levels and never creates a
press, release, click or hold. A *Repairs* warning appears only when nothing is covered at all. "Configured" (read back from the device) is not "delivery observed" (a real
input message arrived since the last configuration or reconnect); the diagnostics show both.

## Storage and shutdown (what to expect)

* Targets, counter totals and name metadata use Home Assistant's standard storage (`Store`). When storage reports an error as an exception (corrupt or foreign file, a
  failing backend), nothing is sent to the device and the change is not counted as saved. Unchanged counters are not rewritten on every read.
* **Known limit:** if the disk refuses a write, Home Assistant's `Store` only logs the error and does not report it to the integration, so in that rare case the integration cannot know
  that the save failed and may still switch an output or count a pulse; the on-disk state can then lag behind. A crash or power loss can lose the last change (no fsync guarantee).
  A save accepted while Home Assistant is already stopping is written later by Home Assistant itself and cannot be cancelled.
* **Shutdown:** when Home Assistant begins to shut down, the integration sends no new request to the device (no read and no write), rejects commands, stops polling and reconnecting,
  drops pending gesture timers and closes the connection without waiting for the device. Bytes already handed to the network cannot be taken back. An entry set up for the very first time
  after Home Assistant already started its shutdown jobs receives no signal.

## Back up and move settings

Export the channel configuration as YAML ([import-export.md](import-export.md)) to keep a text copy of all input/output settings. It is a Home Assistant settings file, not the Quido's own configuration,
and contains no address, entity id or counter values.
