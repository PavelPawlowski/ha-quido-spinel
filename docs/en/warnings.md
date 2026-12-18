# Practical warnings and limits

**Language:** English · [Česky](../cs/warnings.md) &nbsp;|&nbsp; Back to the [documentation index](index.md). Details: [installation.md](installation.md), [counters.md](counters.md), [inputs-outputs.md](inputs-outputs.md), [configuration.md](configuration.md), [troubleshooting.md](troubleshooting.md), [recovery.md](recovery.md).

By default the integration only reads device settings. Hardware writes are limited and separate; this page summarises what to know before you enable them.

## Input notifications

* The default is *Keep Quido settings*: the integration reads the notification state and writes nothing. Without notifications inputs are only polled and **no button gesture can be produced**.
* *Manage notifications automatically* is an explicit opt-in. The integration may then enable notifications and set their mask **for all inputs of the device (device-wide)**; that can affect other clients of the same Quido and briefly interrupt input events.
* A configuration readback is **not proof** that notifications reach Home Assistant. A failed or uncertain result is reported, not blindly retried or rolled back.
* **Switching back to *Keep* or removing the integration does not restore the previous Quido settings**: the device stays as it is.
* Notification coverage is the union of both modes; it does not decide whether a gesture entity is available, and polling never creates a press, release, click or hold.

## Pulse counters

* The hardware counter is only read; the integration sends no reset or subtract and the input filter is not read or managed. Choosing the counter profile alone writes nothing.
* *Manage the counter edge* is a separately confirmed opt-in for one input: after a fresh read of the mode it writes that input's mode only when it differs, at most once per bootstrap (every new connection, a same-connection re-bootstrap after you re-enable a child device or after the Quido's uptime decreased, and an explicit Repairs retry).
* **That write may reset the hardware count: Home Assistant keeps its totals and starts a fresh baseline, but pulses in the uncertain window cannot be recovered, continuity is lost and rates stay unknown until continuous samples exist.** It also affects other consumers of the counter. A lost reply does not mean nothing happened; there is no automatic undo.
* Initial offset, adjustment and reset (*Counter: offset / adjustment / reset*) change only Home Assistant's own total, never the hardware counter.
* Rate, power and flow are an estimate from a window (default 60 s, 10–3600 s). Until a full window has passed the value is counts divided by the actual elapsed time; after a full window it is counts divided by the window, and with no pulse in the window exactly 0 is published — a timeout estimate, not proof of zero consumption. Slow loads need a longer window. The counter is not a billing meter.

## Outputs

* Changing the output type does not itself switch the relay. With *Home Assistant* authority the last request is **performed again** after a restart or reconnect (a light you turned on is turned on again after a power failure).
* If something else keeps changing an output, enforcement stops after three attempts. **A conflict retry in Repairs may enforce the saved target and so switch the relay on or off.** The pulse-confirmation and suspended-output fixes send nothing to the relays.
* **The pulse state is kept in memory only: a Home Assistant restart or reload forgets it** (including the history of earlier pulses). It says nothing about the real hardware timer or the physical state of the load; check the equipment after a restart during a pulse. A pulse is never retried or replayed, and presses while the Quido is unavailable are refused.

## Storage and shutdown

* If the disk refuses a write, Home Assistant's `Store` only logs the error and the integration cannot detect it: it may still switch an output or count a pulse, and the stored state may lag behind. A crash or power loss can lose the last change.
* When Home Assistant shuts down the integration stops sending new requests; bytes already handed to the network cannot be taken back.
* Removing the entry deletes the stored targets, counter ledgers and names of that device; uninstalling only the code keeps them. Reloading keeps stored state except the in-memory pulse state above.

## Scope

Only Quido ETH (Spinel over TCP) is supported. Hardware testing is the owner's general report; results of individual features are not separately recorded ([support.md](support.md)).
