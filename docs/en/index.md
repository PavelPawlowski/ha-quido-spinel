# Documentation index

**Language:** English · [Česky](../cs/index.md) &nbsp;|&nbsp; Back to the [README](../../README.md)

Canonical documentation of **Quido ETH (Spinel TCP)** for Home Assistant. These files in `docs/` are the source of truth; there is no separate wiki.

## User guides

| Guide | What it covers |
| --- | --- |
| [installation.md](installation.md) | supported hardware, preparing the Quido, Marketplace/HACS and manual install, adding the device, update, rollback, removal |
| [configuration.md](configuration.md) | the options menu, poll and counter intervals, notification policy, storage and shutdown behaviour |
| [inputs-outputs.md](inputs-outputs.md) | binary inputs and debounce, button gestures, switch/light/fan/siren/valve/pulse-button outputs, thermometers, names |
| [counters.md](counters.md) | pulse counters, energy/power/flow, the rate window (smooth versus responsive, why low loads show zeros), manual offset/adjust/reset, counter edge management |
| [gesture-formats.md](gesture-formats.md) | event formats and device triggers for button gestures |
| [import-export.md](import-export.md) | channel configuration as YAML: export, import, JSON Schema |
| [replacement.md](replacement.md) | replacing a Quido and changing its address |
| [troubleshooting.md](troubleshooting.md) | quick checks, diagnostics download, reporting an issue, known limitations |
| [recovery.md](recovery.md) | every Repairs item and what its fix does |
| [warnings.md](warnings.md) | practical warnings: notifications, counter edge, pulse memory, conflict retry, storage |
| [support.md](support.md) | support matrix: documented, simulated and hardware-tested; stated limits of the evidence |

## Technical documentation (English only)

| Document | What it covers |
| --- | --- |
| [architecture.md](../technical/architecture.md) | the canonical design contract: scope, fixed choices, behaviour, retained facts |
| [protocol.md](../technical/protocol.md) | Spinel format 97 notes, instructions used, manual inconsistencies |
| [metering.md](../technical/metering.md) | counter ledger rules and rate-estimator details |
| [traceability.md](../technical/traceability.md) | requirement-to-test traceability |
| [contributing.md](../technical/contributing.md) | how to contribute |
| [documentation-map.md](../technical/documentation-map.md) | old → new documentation map |

## Screenshots

The screenshots in the guides are cropped Home Assistant dialogs of the integration, stored in [../assets/screenshots/en/](../assets/screenshots/en/) (English interface; the Czech guides use the same file names from [../assets/screenshots/cs/](../assets/screenshots/cs/), taken in the Czech interface). Each is embedded as a small preview that links to the full-size
image. They contain no addresses (the one host value is covered by a grey bar), serial numbers or personal data. Two counter dialogs are scrolled captures of one dialog and are labelled *Part 1 of 2* and *Part 2 of 2*. The dialogs are shown with the English interface labels.
