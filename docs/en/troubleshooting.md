# Troubleshooting and diagnostics

**Language:** English · [Česky](../cs/troubleshooting.md) &nbsp;|&nbsp; Back to the [documentation index](index.md). The full table of *Repairs* items and what each fix does: [recovery.md](recovery.md).


## Quick checks

| Symptom | Likely cause and what to do |
| --- | --- |
| Setup says *only Quido ETH is supported* | the device is not a Quido ETH, or its `0xF3` name/version text did not report the family `Quido ETH`. See [installation.md](installation.md#1-supported-hardware-and-requirements). |
| Setup says *no usable name/version text* | the device refused, did not answer or returned malformed `0xF3` text. Check the address and port; some older firmware may be rejected. Report model and firmware version only. |
| Cannot connect / keeps disconnecting | wrong port (use the **data** TCP port, not web or Modbus), the Quido not in **TCP server** mode, or another client (for example Spinel Terminal) holds the connection: some firmware accepts a single session only. Close the other client. |
| Inputs update only every 30 s, no gestures | change notifications are not enabled on the Quido. Enable them on the device or opt in to automatic management ([installation.md](installation.md#2-prepare-the-quido)). A *Repairs* item appears when nothing is covered. |
| Button gestures do nothing | they need live notifications; polling never creates a press. Also check the input profile is *Button gestures*, the event entity and child device are enabled, and the event format matches your automation ([gesture-formats.md](gesture-formats.md)). |
| *Different Quido at this address* | another unit answers: fix the address (*Reconfigure*), or use *Replace the Quido device* if you swapped the unit ([replacement.md](replacement.md)). |
| Output "keeps switching back" | something else (a local automation, the Quido web page) changes the output; after three attempts a *Repairs* item appears. Fix the other controller, then submit the Repairs fix, which may re-send the saved target and therefore operate the relay. |
| Pulse button refuses | in pulse mode *Wait* a new press is refused while a pulse runs or its end is unverified, or the device is unavailable. See [inputs-outputs.md](inputs-outputs.md#pulse-button) and [recovery.md](recovery.md). |
| Power / flow shows 0 or jumps | that is the rate window behaving as designed: see [counters.md](counters.md#why-a-low-load-shows-zeros). |
| Counter total did not grow after an outage | ambiguous periods become *data gaps* and are not guessed; see [metering.md](../technical/metering.md). |
| A restart forgot my pulse state | the pulse state is kept in memory only by design ([inputs-outputs.md](inputs-outputs.md#pulse-button)). |
| After updating the options the integration reloaded | saving options reloads the integration; this cancels running debounce waits and pending gestures. |

## Repairs

*Settings → System → Repairs* lists integration problems with a translated explanation. They cover notifications off, output conflict, pulse needing confirmation, a suspended output,
unusable stored state, a different unit at the address, changed capabilities, an unsupported device, a counter switched off in the device, notification and counter-edge
configuration failures (only when you opted in) and a Home Assistant event-format guard. Every item and its safe action: [recovery.md](recovery.md). Pulse confirmation and the suspended-output
baseline send nothing to the relays; an explicit output conflict retry may enforce the saved target and so can operate the relay.

## Diagnostics download

*Settings → Devices & services → Quido → (device or entry menu) → Download diagnostics* gives a redacted report: model, firmware, counts, poll mode, group availability,
valid/invalid frame counters, per-output requested / readback / conflict / pulse state, notification policy and delivery status, counter edge status and, per counter channel, the rate
estimator state (`window_s`, `phase`, `overflows`, recovery lock). It contains **no addresses, serial numbers or raw payloads** — the report simply never includes them. Please still look
through it before you attach it to an issue.

## Reporting an issue

Use <https://github.com/PavelPawlowski/ha-quido-spinel/issues>. Include the integration version, Home Assistant version, the Quido **model and firmware version only**, the redacted diagnostics
and what you did. Never post serial numbers, MAC addresses, public IP addresses, tokens or raw captures. Logs may show your local address; redact it.

## Known limitations (concrete)

* Only Quido ETH over TCP is supported; compatibility with every ETH model or firmware is not claimed ([support.md](support.md)).
* Pulse state is memory-only; a pulse is never retried or replayed.
* Gestures come only from live notifications and are never replayed after an outage; event time is Home Assistant's time.
* Counter rate/power/flow is an estimate with the limits listed in [counters.md](counters.md); the counter is not a billing meter.
* Resetting an unfinished press on the Home Assistant-format event entity relies on private Home Assistant internals verified only on Home Assistant 2026.12.0 (best effort, not a guarantee). If the guard fails,
  that input's Home Assistant-format event entity becomes `unavailable` with a Repair and the *Quido* format keeps working ([gesture-formats.md](gesture-formats.md)).
* Storage errors that Home Assistant's `Store` only logs cannot be detected by the integration ([configuration.md](configuration.md#storage-and-shutdown-what-to-expect)).
