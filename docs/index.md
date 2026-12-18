# Documentation index

Canonical documentation of **Quido ETH (Spinel TCP)** for Home Assistant. These files in `docs/` are the source of truth; there is no separate wiki.
Start with the [README](../README.md) ([česky](../README.cs.md)).

## User guides

| Guide | What it covers |
| --- | --- |
| [installation.md](installation.md) | supported hardware, preparing the Quido, Marketplace/HACS and manual install, adding the device, update, rollback, removal |
| [configuration.md](configuration.md) | the options menu, poll and counter intervals, notification policy, storage and shutdown behaviour |
| [inputs-outputs.md](inputs-outputs.md) | binary inputs and debounce, button gestures, switch/light/fan/siren/valve/pulse-button outputs, thermometers, names |
| [counters.md](counters.md) | pulse counters, energy/power/flow, the rate window (smooth versus responsive, why low loads show zeros), manual offset/adjust/reset, counter edge management |
| [import-export.md](import-export.md) ([cs](import-export.cs.md)) | channel configuration as YAML: export, import, JSON Schema |
| [gesture-formats.md](gesture-formats.md) ([cs](gesture-formats.cs.md)) | event formats and device triggers for button gestures |
| [replacement.md](replacement.md) ([cs](replacement.cs.md)) | replacing a Quido and changing its address |
| [troubleshooting.md](troubleshooting.md) | quick checks, diagnostics download, reporting an issue, known limitations |
| [recovery.md](recovery.md) | every Repairs item and what its fix does |
| [warnings.cs.md](warnings.cs.md) (Czech) | practical warnings: notifications, counter edge, pulse memory, conflict retry, storage |

## Reference and evidence

| Document | What it covers |
| --- | --- |
| [support.md](support.md) | support matrix: documented, simulated and hardware-tested; stated limits of the evidence |
| [metering.md](metering.md) | counter ledger rules, rate estimator details, temperature, managed counter edge (technical) |
| [protocol.md](protocol.md) | Spinel format 97 notes, instructions used, manual inconsistencies |

## Developer documentation

| Document | What it covers |
| --- | --- |
| [design.md](design.md) | canonical, binding design contract (invariants) |
| [requirements-freeze.md](requirements-freeze.md) | approved scope and fixed numeric choices (outranks everything else) |
| [traceability.md](traceability.md) | requirement-to-test traceability |
| [contributing.md](contributing.md) | how to contribute |
| `architecture-v5-approved-*.md` | historical approval records, merged into the design contract (not current behaviour): [0.1.1](architecture-v5-approved-delta-0.1.1.md), [0.1.1 counter](architecture-v5-approved-counter-delta-0.1.1.md), [0.1.2](architecture-v5-approved-delta-0.1.2.md), [0.1.3](architecture-v5-approved-delta-0.1.3.md) |

## Screenshots

The screenshots in the guides are cropped Home Assistant dialogs of the integration, stored in [assets/screenshots/](assets/screenshots/). Each is embedded as a small preview that links to the full-size
image. They contain no addresses (the one host value is covered by a grey bar), serial numbers or personal data. Two counter dialogs are scrolled captures of one dialog and are labelled *Part 1 of 2* and *Part 2 of 2*.
