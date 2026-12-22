# Replacing a Quido (0.1.10)

**Language:** English · [Česky](../cs/replacement.md) &nbsp;|&nbsp; Back to the [documentation index](index.md)

Use the **replacement wizard** when the physical Quido is swapped for another unit (broken, upgraded, same or different model).
It is **not** the same as *Reconfigure* (the same unit, a new IP address or port).

| | Reconfigure | Replacement wizard |
| --- | --- | --- |
| Where | the entry's three-dot menu → *Reconfigure* | the entry's *Configure* (options) → *Replace the Quido device* |
| Physical unit | must be **the same** (fingerprint is compared) | must be **another** one (the same one is refused) |
| Changes | host, port | host, port, the entry's physical identity, counts, model |
| Old device | must be the one answering | may be switched off or unreachable |

<p><a href="../assets/screenshots/en/replace-quido-device-host-redacted.png"><img src="../assets/screenshots/en/replace-quido-device-host-redacted.png" width="340" alt="Replace the Quido device dialog: explanation text, host field with the value covered by a grey bar, TCP data port 10001"></a><br>
<sub>The first wizard step, <em>Replace the Quido device</em>. The host or IP address typed into the field is covered by a grey bar in this image; nothing else was changed. <a href="../assets/screenshots/en/replace-quido-device-host-redacted.png">Full size</a>.</sub></p>

## Identity (what stays and what changes)

* Every new entry gets a random **logical id** (32 hex digits). The parent/child **device identifiers**, the **entity unique ids**, the gesture
  signal and the device triggers use it. It never changes, so Home Assistant sees the same devices and entities before and after a swap.
* The **physical fingerprint** (manufacturing type + unit number) is stored separately, is the duplicate key (`entry.unique_id`) and is verified against the
  device on **every** connection. A different unit answering is refused (*identity mismatch*), nothing is restored or switched.
* Entries created before 0.1.10 have no logical id. **Entries without a logical id are unsupported for replacement; remove them and add them again.** No migration
  of such entries is provided or approved.
* One physical Quido can belong to one entry only: the flow refuses it, a second entry for it is refused at setup (*duplicate_device*), and two concurrent
  replacements or additions toward the same unit cannot both succeed (the claim is made synchronously before any await).

## Address change while the connection is live

The Quido in TCP-server mode serves **one client**. The identity check of a flow is a second client, so while this integration's own session is
connected, a probe of the same device (for example under another name or port forward) is refused and used to look like "cannot connect".
*Reconfigure* therefore probes first; only if that fails and the entry's own session is running it **pauses that session** (closes the socket; sends
nothing, never touches an output), retries the probe, and then either reloads with the new address or **restores** the session on an error, a
different device or a cancelled/abandoned flow (also after a 5-minute timeout). No write instruction is involved. If the entry is offline nothing is paused.

## The wizard

1. **Address of the replacement.** A read-only probe (identity, counts, name/version). Nothing is written, nothing is changed. A device that is
   currently connected to this entry is left untouched (the wizard never pauses a live, verified connection); an offline old device is fine, also at the same IP/port.
2. **Preview.** Lists the channels by direction and number: common, new and missing; the effects of the reload; counter handling.
3. **Confirmation.** Before applying, the target is probed again and everything is re-checked. If the target, its ownership or the configuration changed
   since the preview, a **new preview** is shown and nothing is applied. After the explicit confirmation the entry is switched and **reloaded once**.

### Physical effects (stated in the preview)

The reload uses the existing reconnect policies for the **new** device, exactly as if the configuration were re-applied (owner-accepted):

* persistent outputs with Home Assistant authority get their **stored requested state** re-applied if the new device's readback differs (a relay write, `0x20`);
* with notification management *Automatic* the notification settings of the new device may be written (`0x10`/`0x15`);
* a *managed* counter edge may be written (`0x6A`, which can reset that hardware counter);
* nothing is ever written during the preview or before the confirmation; pulse outputs are never replayed.

## Same, smaller, larger model

Channels are matched by **direction and physical number** (input 3 ↔ input 3, output 2 ↔ output 2, thermometer 1 ↔ thermometer 1).

* **Same model and counts:** all devices, entity ids, names, areas, disabled state, options and automation / device-trigger references stay.
* **Larger:** common channels keep everything; the extra channels are created like newly added devices with normal defaults.
* **Smaller:** the missing channels are **not provided any more** (their entities show *unavailable*), but **nothing is deleted automatically** — not the
  devices, not the entities, not their names, areas or settings, not the stored options. They return with the same identities if a later replacement
  has these channels again. Delete them by hand if you do not want them. Home Assistant core does not remove these registry records by itself (verified
  against Home Assistant 2026.12 in the tests); the integration used to prune entities that it does not provide and no longer prunes those of channels
  beyond the hardware.
* Temperatures follow the same index rule within the new device's capabilities; no behaviour is invented.

## Meters (pulse counters)

* The accumulated totals (pulses and converted kWh / m³), the unit, coefficient and history are **kept**. Long-term statistics keep their identity (same entity ids / unique ids).
* The new device's raw counter is **never compared** with the old one. The old raw checkpoint, device uptime and any pending edge window are dropped;
  the **first read of the new device is a fresh baseline** and counts as **one data gap** (`data_gaps` +1). Increments are counted only afterwards.
  The consumption during the swap is not fabricated.
* If the new device cannot be read yet, the total stays and the counter sensors carry `replacement_pending: true` until a baseline exists. Counters of
  channels the new device lacks keep their ledger and need a fresh baseline when the channel returns.
* The physical *raw* sensor may jump to the new value.

## Failures are reported as they happened

Previews, results and errors generated by the integration (including the labels in them) follow Home Assistant's system language (`hass.config.language`: Czech for any `cs*` language, English otherwise), whereas step titles and field labels follow each user's own frontend language, so the two can differ; Home Assistant gives flows no per-user language.

Home Assistant keeps the entry and this integration's data in different stores, so a replacement is **not one atomic transaction**:

1. claim of the target (in memory) → 2. the entry's connection is stopped → 3. a marker "old → new" is saved in the integration's document
   (still owned by the old unit) → 4. the entry is switched and reloaded.

Failures before step 4 leave the entry unchanged; the connection of an entry that was running is resumed. If the reload fails after step 4 the result says so (the entry already
points at the new unit); a normal reload or restart finishes the job, because the new entry adopts the document by itself. If the marker write was silently lost (Home Assistant only logs it) the reload
succeeds but the entry's storage is **foreign and read-only**; this is detected after the reload and reported as *saved, storage unusable* (the replacement step itself wrote nothing to any Quido; the
reload may have applied the existing opt-in notification policy of the new unit when notification management is *Automatic*, while managed counter-edge writes
and relay restore are not performed with unusable storage; the previous unit's output targets and counter totals are not available to the entry. This is the
accepted behaviour of this release). Recovery, done by hand: restore the integration's storage file from a backup
and reload, or remove and add the entry again (resets targets and counters). No safe automatic recovery is claimed; exceptionally rare, complex recoveries are deferred to a future release. If the marker was saved but the
switch never persisted (for example a crash), the old entry keeps working and the stale marker is harmless. `Store.async_save` in Home Assistant only
**logs** disk write errors, so a *saved* step is no durability guarantee.

## Limits

* No result for a real Quido with a second TCP client is recorded (the loopback simulator refuses it); the probe handles both a refused and a silent endpoint.
* The results recorded here come from loopback simulators and an in-process Home Assistant 2026.12.0; no replacement scenario on real hardware or a live Home Assistant installation is separately recorded. This does not dispute the owner's general report of testing on a real Quido ETH.
* Entries created before 0.1.10 (no logical id) are unsupported for replacement (see Identity); remove such an entry and add it again.
