# Installation, update, rollback, removal

**Language:** English · [Česky](../cs/installation.md) &nbsp;|&nbsp; Back to the [documentation index](index.md)


This guide takes you from an unconfigured Quido ETH to a running integration. For day-to-day settings continue with
[configuration.md](configuration.md).

| Path | Status |
| --- | --- |
| **Marketplace / HACS as a custom repository** (recommended) | the owner reports a successful install this way |
| **Manual copy** | documented; the add-device flow is covered by the simulator tests |

The integration is installed from its GitHub repository URL; inclusion in the default HACS catalog is not claimed.

## 1. Supported hardware and requirements

* **Quido ETH only** (Spinel format 97 over TCP, the Quido in **TCP server** mode). USB, RS232/RS485, WIFI and other Quido families, UDP and
  the Quido as a TCP client are not supported; such devices are refused with an "only Quido ETH is supported" error.
* **Home Assistant 2026.12.0 or newer** (native button triggers and the child-device API). The automated suite runs on 2026.12.0 with the real
  core; no maximum version is enforced.
* The device's `0xF3` name/version text must report the family exactly `Quido ETH`. A usable `0xF3` text is **required**: a device that refuses it, does not
  answer or returns malformed text is rejected ("no usable name/version text"), even if its manufacturing data and counts look plausible. Some older
  firmware may therefore be rejected (not all old devices are known to fail). If yours is, open an issue with the model and firmware version only —
  never serial numbers, MAC addresses or raw captures.
* **Input/output/thermometer counts** are read from the device through the machine-readable `0xF3` counts request whenever it answers. The manufacturer
  manual states only that firmware 4.50 added that request; support depends on the device's actual response, not on a firmware number.
  Only if the device explicitly answers that request with "invalid instruction" (ACK 02) are the counts inferred from the exact model strings
  `Quido ETH 3/0`, `10/1`, `4/4`, `8/8`, `30/3`, `60/3`, `100/3`, `0/2`, `2/2`, `2/16` and `2/32` (a valid `0xF3` text bound to the manufacturing
  identity is still required; a timeout, malformed text or any other error is rejected; a zero input or output count is allowed only for `3/0` and `0/2`).
  The list comes from the manufacturer's catalogue of channel combinations (<https://en.papouch.com/io-modules/quido/ethernet/>); it is *model*
  evidence only. What a historic firmware actually answers is **unknown**, and no result for an individual listed string is recorded. No specific
  model or firmware is named as verified and exhaustive compatibility is not claimed (see [support.md](support.md)).
* **Network:** some firmware limits the number of simultaneous TCP clients and WEB/SNMP/Modbus access; Spinel Terminal and Home Assistant may exclude each other.
  Close other Spinel clients. Do not expose the Spinel port beyond your LAN.

## 2. Prepare the Quido

By default the integration only reads device settings. On the Quido (Spinel Terminal or the device web page):

1. Set the network mode to **TCP server** and note the local **data TCP port** (not the web or Modbus port).
2. **Notifications** (single-input `0x15` and/or whole-input `0x10`) are needed for instant inputs and button gestures. Choose one of two ways:
   * **Keep Quido settings (default).** Enable the notifications on the device yourself. The integration only *reads* them.
   * **Manage notifications automatically (explicit opt-in).** The running integration may switch the notifications on and set their mask. This is
     device-wide for all inputs, can affect other clients of the same Quido and may briefly interrupt input events; a configuration readback is not proof
     that notifications reach Home Assistant, and a failed or uncertain result is reported, not blindly retried or rolled back. The option does not by
     itself change filters, network settings or names and is separate from output control and counter-edge management. Leaving it (or removing the
     integration) keeps the device's current configuration and does not restore the previous one.
   Without notifications the integration polls (default every 30 s), shows a *Repairs* warning and **no button gesture can be produced**.
3. **Pulse counters:** set the counter mode (edges) and the input filter on the device. By default the integration only reads the counter mode; the input filter is not read, shown or managed by the integration. Choosing the counter profile alone never writes. Only a separately confirmed per-input
   *Manage the counter edge* may send one `0x6A` after a fresh `0x6B` read when the mode differs; this may reset the hardware count, affects other
   consumers, and pulses in the uncertain window cannot be recovered (Home Assistant keeps its totals and starts a new baseline). See [counters.md](counters.md).

## 3. Install the integration

### Marketplace / HACS (custom repository)

1. In Home Assistant open the **Marketplace** (HACS) and use *Add from link* (custom repository).
2. Enter `https://github.com/PavelPawlowski/ha-quido-spinel` and choose the category **Integration**.
3. Install (download) *Quido ETH (Spinel TCP)* and restart Home Assistant if asked.

Menu names differ between Home Assistant and HACS versions.

### Manual copy

Copy the folder `custom_components/quido_spinel` of this repository to `<config>/custom_components/` and restart Home Assistant.

## 4. Add the device

*Settings → Devices & services → Add integration → Quido ETH (Spinel TCP)*, enter the host and the data TCP port.

<p><a href="../assets/screenshots/en/add-quido-eth-device.png"><img src="../assets/screenshots/en/add-quido-eth-device.png" width="420" alt="Add Quido ETH dialog: empty host or IP address field and TCP data port 10001"></a><br>
<sub>The <em>Add Quido ETH</em> dialog. Port 10001 is the default; use the data port you set in the Quido. <a href="../assets/screenshots/en/add-quido-eth-device.png">Full size</a>.</sub></p>

The connection check connects to that address only, reads the manufacturing data, the input/output counts and the name/version, and writes nothing; it
does not read the notification status. It is followed by a confirmation of model and counts and your notification choice; the entry is then created and the
running entry applies the policies you chose (Keep or Automatic notifications, per-input counter edge, outputs). The address can be changed later with
*Reconfigure* on the entry (same physical unit only); a swapped unit uses the [replacement wizard](replacement.md).

Next: set the profile of each input and the type of each output in [inputs-outputs.md](inputs-outputs.md).

## 5. Update, rollback, removal

* **Update:** through the Marketplace (HACS) or by replacing the folder, then restart. Stored targets and counter totals are kept. Back up your configuration
  first; nothing in this repository touches your configuration directory.
* **Rollback:** an older version meeting a newer storage schema leaves the store untouched and read-only with a Repairs issue; reinstall the newer version.
  A downgrade to a version that still stored pulse guards may report *Pulse on output N needs confirmation* after a restart (see [recovery.md](recovery.md)).
* **Remove the entry** (Devices & services → Delete): deletes this device's stored targets, any legacy pulse-guard payload, counter ledgers and name
  metadata; sends nothing to the Quido and never switches an output.
* **Uninstall the code only:** does not delete entries or stored data (the entry then fails to load). **Reload/restart:** keep the persisted targets, counter ledgers and name metadata, but **forget the in-memory pulse state** (pending or unverified pulses and their history); this does not tell you the real hardware timer or the physical state of the load, so check the equipment after a restart during a pulse.

Problems? See [troubleshooting.md](troubleshooting.md).
