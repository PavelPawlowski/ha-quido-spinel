# Quido ETH (Spinel TCP) for Home Assistant

<p align="center"><img src="docs/assets/quido-banner.png" alt="Quido ETH (Spinel TCP) for Home Assistant" width="700"></p>

Home Assistant custom integration for **Papouch Quido ETH I/O modules only** (USB, RS232/RS485, WIFI and other Quido families are not supported) speaking the *Spinel format 97* binary protocol
over a TCP connection (the Quido runs as **TCP server**, Home Assistant connects to it). Local, no cloud, no add-on, no broker. MIT licensed
(Copyright (c) 2026 Pavel Pawlowski). Czech guide: [README.cs.md](README.cs.md).

> **Status.** Tested by its owner on a real Quido ETH module with Home Assistant, and additionally by automated tests against the public manufacturer manual and a loopback simulator.
> No specific model or firmware is named and compatibility with every Quido ETH is not claimed; see [docs/en/support.md](docs/en/support.md).

## What you get

| Quido part | Home Assistant |
| --- | --- |
| the module | one parent device (manufacturer, model, firmware, serial) with a *Connection* diagnostic binary sensor |
| every input | a real **child device** `Input N` with, per profile: a **binary sensor** (optional inversion and debounce), **button gestures** (one event entity + device triggers) or a **pulse counter** (counts, energy/volume, power/flow) |
| every output | a child device with one native entity: **switch**, on/off **light**, **fan**, **siren**, simple **valve** or a hardware-timed **pulse button** |
| every thermometer slot | a child device `Temperature N` with a temperature sensor |

One config entry = one TCP session per physical Quido. Details: [docs/en/inputs-outputs.md](docs/en/inputs-outputs.md).

## Requirements

* Home Assistant **2026.12.0 or newer** (tested on 2026.12.0 with the real core; no maximum version is enforced).
* A **Quido ETH** with Spinel format 97 in **TCP server** mode (UDP and Quido-as-TCP-client are not supported). Its `0xF3` name/version text must report the family `Quido ETH`; anything else is rejected with an "only Quido ETH is supported" error.
* Input/output/thermometer counts are read from the device (or, only after an explicit "invalid instruction" answer, inferred from an exact listed model string). Details and limits: [docs/en/installation.md](docs/en/installation.md#1-supported-hardware-and-requirements).

## Install

**Marketplace / HACS (custom repository):** in Home Assistant open the Marketplace (HACS), *Add from link* → `https://github.com/PavelPawlowski/ha-quido-spinel` → category *Integration* → install → restart if asked.
Menu names differ between Home Assistant and HACS versions.

**Manual:** copy `custom_components/quido_spinel` into your `config/custom_components/` and restart Home Assistant.

**Update:** through the Marketplace or by replacing the folder, then restart; stored targets and counter totals are kept. Rollback, removal and the difference between removing the entry and uninstalling the code:
[docs/en/installation.md](docs/en/installation.md#5-update-rollback-removal).

## Quick start

1. **Prepare the Quido:** set the network mode to **TCP server**, note the local **data TCP port** (not the web or Modbus port), enable *change notifications* if you want instant inputs and button gestures, and set the counter mode on the device if you use counters. Close other Spinel clients (for example Spinel Terminal): some firmware accepts a single session only.
2. **Add the device:** *Settings → Devices & services → Add integration → Quido ETH (Spinel TCP)* → host and data port. The connection check reads the manufacturing data, the input/output counts and the name/version, and writes nothing.
3. **Choose what each channel is:** *Configure → Edit an input / Edit an output*: binary input, button gestures or pulse counter; switch, light, fan, siren, valve or pulse button.
4. **Counters:** pick the sensors, the unit and coefficient, and a rate window ([docs/en/counters.md](docs/en/counters.md)).
5. **Many channels:** export/import the channel settings as YAML ([docs/en/import-export.md](docs/en/import-export.md)).

## Documentation

| I want to … | Read |
| --- | --- |
| install, update or remove | [docs/en/installation.md](docs/en/installation.md) |
| change intervals and notifications | [docs/en/configuration.md](docs/en/configuration.md) |
| set up inputs, gestures, outputs | [docs/en/inputs-outputs.md](docs/en/inputs-outputs.md) |
| use pulse counters, energy, power, flow | [docs/en/counters.md](docs/en/counters.md) |
| export or import channel settings | [docs/en/import-export.md](docs/en/import-export.md) |
| replace a Quido or change its address | [docs/en/replacement.md](docs/en/replacement.md) |
| fix a problem | [docs/en/troubleshooting.md](docs/en/troubleshooting.md) · [docs/en/recovery.md](docs/en/recovery.md) |
| see the full list, including developer documents | [docs/index.md](docs/index.md) |

## Safe defaults and warnings

By default the integration only reads device settings. Hardware writes are limited and separate; details in the guides.

* **Notifications:** *Keep Quido settings* is the default. *Manage notifications automatically* is an opt-in that writes device-wide for all inputs and can affect other clients of the same Quido ([installation](docs/en/installation.md#2-prepare-the-quido)).
* **Counters:** the hardware counter is only read. *Manage the counter edge* is a separately confirmed opt-in that may reset the hardware count ([counters](docs/en/counters.md#managing-the-counter-edge-optional-may-reset-the-hardware-count)).
* **Outputs:** with Home Assistant authority the last request is restored after a restart or reconnect; a pulse is never retried or replayed and its state is kept in memory only ([inputs and outputs](docs/en/inputs-outputs.md#outputs)).
* **Limits:** Quido ETH only; rate/power/flow are estimates and the counter is not a billing meter; storage write errors that Home Assistant only logs cannot be detected ([known limitations](docs/en/troubleshooting.md#known-limitations-concrete)).

## Diagnostics and support

*Download diagnostics* produces a redacted report (no addresses, serials or raw payloads). Report issues at <https://github.com/PavelPawlowski/ha-quido-spinel/issues> with model and firmware version only.

## Development

```
python -m pytest tests -q        # needs a venv with homeassistant==2026.12.0
```
Developer entry points: [docs/technical/architecture.md](docs/technical/architecture.md) (binding design contract) · [docs/technical/protocol.md](docs/technical/protocol.md) · [docs/technical/traceability.md](docs/technical/traceability.md) ·
[docs/technical/architecture.md](docs/technical/architecture.md) · [docs/technical/contributing.md](docs/technical/contributing.md) · [docs/index.md](docs/index.md).
