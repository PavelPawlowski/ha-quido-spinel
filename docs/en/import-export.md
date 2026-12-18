# Channel configuration: YAML export and import

**Language:** English · [Česky](../cs/import-export.md) &nbsp;|&nbsp; Back to the [documentation index](index.md)

Since 0.1.8 the options of the integration can export and import the **Home Assistant integration settings of all inputs and
outputs** as one YAML document, so that for example 100 input channels can be prepared in an editor instead of being edited one by one.
This is **not** the configuration stored inside the Quido and nothing is written to the Quido's own configuration.

Evidence level: the behaviour below is **simulated** (real Home Assistant 2026.12.0 core in-process, real options-flow manager, real
device/area registries, loopback Quido simulator, a real in-process HTTP upload of a file). No separate result is recorded for a browser, a
running Home Assistant installation or a hardware run of this feature (the owner's general report of testing on a real Quido ETH is not disputed; per-feature results are not recorded).

## Where it is, and what the user interface really offers

*Settings → Devices & services → Quido → Configure* has two extra menu entries.

- **Export channel configuration (YAML)** shows the YAML in a text box. Home Assistant options flows cannot offer a file download, so
  there is **no download button**: select the text, copy it and paste it into your editor, then save it as a `.yaml` file.
- **Import channel configuration (YAML)** accepts **either** pasted text **or** an uploaded `.yaml` file (exactly one). The upload field
  appears only if Home Assistant's `file_upload` component is loaded (it is in any installation with the standard frontend); otherwise only the
  text box is offered. The upload path (`/api/file_upload` → the flow) was exercised in-process with a real HTTP request, the browser widget
  was not.

An import is always: **validate the whole document → preview → explicit confirmation → apply → one reload**. Nothing is written before the confirmation.

<p><a href="../assets/screenshots/en/export-channel-configuration-yaml.png"><img src="../assets/screenshots/en/export-channel-configuration-yaml.png" width="340" alt="Export channel configuration dialog showing YAML text with format_version 1 and an input named Power Meter"></a>
<a href="../assets/screenshots/en/import-channel-configuration-yaml.png"><img src="../assets/screenshots/en/import-channel-configuration-yaml.png" width="340" alt="Import channel configuration dialog with an empty YAML text box and a YAML file upload area"></a><br>
<sub>Left: the <em>Export channel configuration</em> dialog (the YAML text is shown in a box; "Power Meter" is a generic example name). Right: the <em>Import channel configuration</em> dialog with the paste box and the file
upload area. <a href="../assets/screenshots/en/export-channel-configuration-yaml.png">Export, full size</a> · <a href="../assets/screenshots/en/import-channel-configuration-yaml.png">Import, full size</a>.</sub></p>

Related guides: [configuration.md](configuration.md) · [documentation index](index.md).

## Format (`format_version: 1`)

```yaml
format_version: 1          # required; unsupported versions are refused
inputs:                    # optional mapping, keyed by channel
  channel_001:             # key: "channel_" + exactly three digits, 001..255, each key once
    name: "Front door"     # required text; "" = no user name (the hardware/default name shows)
    area: "Hall"           # required text; "" = remove the area; otherwise an EXISTING area name
    profile: binary        # required: binary | gestures | counter
    invert: false          # optional, all profiles
    binary:                # required: the section named like the profile (binary | gestures | counter)
      device_class: door   #   profile options live ONLY here; every option is optional
outputs:                   # optional mapping, keyed by channel
  channel_001:             # 001..127
    name: ""
    area: ""
    type: switch           # required: switch | light | fan | siren | valve | button
    switch:                # required: the section named like the type
      authority: ha
```

**This is the only accepted shape since 0.1.9** (0.1.8 used a list shape). The earlier list shape (`inputs:` / `outputs:` as a list of records with a `channel:` field) is
**not** accepted any more and is refused with a clear message; there is no compatibility mode. Export always writes the keyed shape.

Rules (identical in the importer and in `channels.schema.json`, except where noted):

- **A listed channel is a complete record** and replaces the whole integration setting of that channel. An absent optional key means its
  default below, **never** "keep what is there". `null` is never accepted. Channels not listed are not touched in any way; a file with fewer
  channels never deletes anything.
- **Channel keys** are exactly `channel_` plus three ASCII digits (`channel_001`, never `channel_1`, `Channel_001` or `1`): inputs 001–255,
  outputs 001–127, counter only 001–060. A key outside these rules is an error (`bad_channel_key`). A key that appears twice anywhere in the
  file is a duplicate YAML key and the parser refuses the whole file; nothing is silently overwritten. Channel numbers that exist in the
  syntax but not on the target model are the approved "omitted with a warning" case (see below).
- **The profile / type dictates exactly one section**, named like it, and it is required (it may be empty: `binary: {}` means all defaults).
  A missing section, a section of another profile/type, an extra section and a profile option placed outside its section are errors.
  `name`, `area`, `profile`/`type` and `invert` (all input profiles) stay at channel level.
- Unknown keys, and keys that do not belong to the chosen profile/type, are errors (nothing is ignored silently).
- Text must have no leading/trailing spaces or control characters (255 characters at most). Quote values such as `"no"`, `"123"` – in
  YAML a bare `no`/`yes`/`on`/`off` is a boolean and is refused as a name.
- Numbers must be whole where an integer is required (`250` or `250.0`, never `250.5`).

| profile (section of the same name) | keys inside the section (default) |
|---|---|
| all inputs (channel level, not in a section) | `invert` (false) |
| `binary` | `device_class` (`none`; any Home Assistant binary-sensor class), `binary_delay_ms` (0; 0–10000, step 50), `binary_delay_mode` (`fixed` \| `restart`) |
| `gestures` | `max_clicks` (4; 1–10), `hold_ms` (250; 50–10000, step 10), `gap_ms` (200; 50–1000, step 10), `gesture_format` (`quido` \| `home_assistant`) |
| `counter` (inputs 1–60 only) | `sensors` (`[total]`; any of raw, total, period, rate, converted, derived, each at most once), `unit_kind` (`none` \| `energy` \| `volume`), `coefficient` (positive; required with an energy/volume unit, forbidden with `none`), `max_rate_hz` (50; 0.001–10000), `rate_window_s` (60; 10–3600), `counter_management` (`preserve` \| `managed`), `counter_edge` (`rising` \| `falling` \| `both`; required with `managed`, forbidden otherwise) |

| output type (section of the same name) | keys inside the section (default) |
|---|---|
| `switch`, `light`, `fan`, `siren`, `valve` | `authority` (`ha` \| `device`; default `ha`) |
| `button` (one timed pulse) | `pulse_s` (0.5; 0.5–127.5, step 0.5), `pulse_mode` (`wait` \| `restart`) |

The export contains exactly these keys with their effective values, every channel of the device, and **only** this: no address/host/port,
no serial, no `entity_id`, no live relay/input state, no counter values, history or internal generations/epochs, no poll interval and no
notification policy (those are device-level settings, not channel settings). The device name is the name *you* set on the channel device
(`name_by_user`); the area is the area's name, not its internal id.

### Safe parsing

The file is parsed by a restricted loader: at most 512 KiB, one document, plain text keys only, **duplicate keys, tags, anchors, aliases and
merge keys are refused**, with a node budget. The validation step never writes anything.

## Preview, validation and the target device

The structural rules above do not depend on the target. These depend on the target device and are checked at preview time:

- **Channels beyond the model.** A correctly written channel whose number exceeds the inputs/outputs of this device is **not applied**. It
  is not an error: the preview names it (`OMITTED …`). The other channels are applied after confirmation. If nothing is left to apply, the import
  ends with "nothing to change". Omitted channels are only checked structurally; their `area` names are **not** looked up.
- **Areas.** Matched by name (exact name first, then ignoring case and spaces); a missing or ambiguous area **blocks** the import; areas are
  never created. `area: ""` removes the device's area. Only the **device** (channel) name and area are written; the individual
  entities' own names/areas and their `entity_id` are never touched. Entities that have their own area keep it.
- **Domain/profile change.** Changing a profile or output type can replace entities (new `entity_id`s); the preview says so. Stable IDs across
  a domain change are not promised; fix automations afterwards.
- **Hardware consequences.** (They apply to any real change, because every real change reloads the integration.) The import itself writes nothing to the Quido. A reload, however, lets the integration run its already-opted-in
  features, and the preview lists the ones that are really possible from current data: notification management `automatic`; a **managed
  counter edge** (new or changed edges need a **second explicit confirmation**; an unchanged edge does not); outputs whose stored requested state
  differs from the hardware, which the reload re-applies. Outputs/pulses: no relay command is ever sent by the import; a type or authority change of an
  output goes through the same controller steps as the options form (new epoch, fresh baseline, no command). Counters are never reset or
  subtracted by an import; changing the profile away from `counter` keeps the stored totals.
- **A channel identical to the current setting** is not rewritten (keeps stored internals such as the counter generation).

## Applying, reload and failures

Previews, results and errors generated by the integration (including the labels in them) follow Home Assistant's system language (`hass.config.language`: Czech for any `cs*` language, English otherwise), whereas step titles and field labels follow each user's own frontend language, so the two can differ; Home Assistant gives flows no per-user language.

HA stores options and registries separately, so the import is **not an atomic transaction**. Order: output-controller transitions (only where
the semantics change; **all of them in one Store save**, so a failing save changes nothing; no relay command, only a hardware read for an authority change to Home Assistant) → device names/areas → config-entry options (only if they differ) → **one** standard reload of the
config entry after **any** real change (options and/or only names/areas). A file that changes nothing, or only contains channels beyond the model, writes and reloads nothing. A reload restarts connections, timers and entities and forgets running
pulses (RAM-only by design).

If a later step fails, the earlier ones are taken back: device names/areas are restored and the output transitions are rolled back in one more Store save (marker removed, epoch/authority as in the options, target stays tombstoned and is re-baselined from a hardware read, **the previous requested state is not restored**: this is the same policy as the start-up rollback). The baseline is a compare-and-set at the real Store save: if an explicit command (service call, automation) saved a *newer* target after the hardware was read, the stale baseline is dropped and the newer target stands, so a later reload never re-sends an old state. The start-up/reconnect bootstrap uses the same rule: the record generations are captured *before* its hardware snapshot is read, and a channel whose record moved since (an import tombstoned it, a command saved a target) is neither baselined from, nor enforced from, that stale snapshot — a fresh read is taken, otherwise the channel stays pending until the next bootstrap and nothing is written to the relay. Channels stay independent (no cross-channel lock; the per-channel locks of the controller are untouched). If the hardware cannot be read during the rollback or the baseline save fails, the affected output channels are named ("baseline missing": the channel keeps no requested state, if the hardware could not be read, the channel waits for a hardware read (`pending_bootstrap`) and a command to it is refused for that reason; if the read succeeded but the baseline could not be saved, the channel is storage-blocked (not `pending_bootstrap`) and a command is refused with a storage error. Either state ends at a later reload/reconnect that takes the baseline from a real read, and a storage-blocked channel only if storage then works; it is not promised that a command succeeds again afterwards. Nothing is written to the relays). If the device registry itself is unavailable, every channel of the import is listed as *unknown*, never as zero. The failure message does not assume success of the undo: it lists the channels whose name/area **really remained changed** (read back from the registry), channels that could not be read back (unknown) and output channels whose transition could not be rolled back (a reload reconciles them at start-up, sending nothing to the relays).

Before the write the plan is rebuilt from the real data; if options, devices, areas, counts or the hardware warnings differ from what you
confirmed, the import does **not** proceed and shows the new preview ("stale"). Every outcome is reported separately:

| result | meaning |
|---|---|
| done | options and/or names/areas saved, the entry is loaded again after the one reload |
| nothing to change | the file equals the current setting for all existing channels (no reload, no write) |
| failed (stage …) | options were **not** changed; the message lists name/area changes that really stayed, unreadable ones and unfinished output transitions (a reload reconciles those; a repair issue may appear) |
| done, not verified | options and names/areas saved and the integration restarted, but start-up suspended the listed output channels (transition does not match the saved options) – see the Store note below |
| saved, restart failed | options **were** saved but the integration did not come up again; fix the connection and reload the integration; to go back import your earlier export |

**Store limitation (accepted, existing).** Home Assistant's `Store` logs a failed disk write (`WriteError`) and does not raise it, so the integration cannot know that a save failed. The import therefore cannot guarantee durability, and nothing here claims an atomic write or an fsync. What it *can* observe is the consequence: if the saved transition is missing after the reload, start-up suspends the channel (`mode_epoch_mismatch`/`authority_mismatch`) and the import reports "done, not verified" with the channels instead of plain success. A lost write that leaves no such mismatch is not detectable. Nothing was sent to a relay in any of the tested cases.

HA persists config entries to disk asynchronously; whether the import can observe a later disk failure has not been established here. The tests cover failures of the registry, of
the options update and of the reload.

**Recovery:** always keep an export of the working configuration before importing. Importing that file again restores the integration settings of the
channels it lists (it does not restore counter values, outputs or entity IDs, which an import never touches).

## JSON Schema and VS Code

`custom_components/quido_spinel/channels.schema.json` is a JSON Schema (draft 2020-12) of the document, generated from the same constants as
the parser; `tests/test_channels_schema.py` checks, with the `jsonschema` package, that schema and parser give the same verdict on a fixed
corpus and on 6000 randomised records (including wrong or extra sections, flat options and malformed keys). The key ranges are expressed as
patterns on the `channel_NNN` keys (counter profile only in 001–060). The schema cannot express: duplicate keys (JSON Schema has no
duplicate-key check; VS Code's YAML language server flags duplicate keys itself), YAML tags/aliases, area existence and the target model's
channel counts – only the importer checks those.

VS Code with the Red Hat *YAML* extension: copy `docs/examples/vscode-settings.json` into your `.vscode/settings.json` (adjust the path to where
the schema lives, for example `/config/custom_components/quido_spinel/channels.schema.json` on a mounted configuration share), or put
`# yaml-language-server: $schema=<path or URL>` on the first line of the file (see `docs/examples/channels-example.yaml`). The schema was validated with
python-jsonschema; its rendering/behaviour inside VS Code (including the extension's handling of `if/then`) is **pending** and was not tried here.

Example document: [examples/channels-example.yaml](../examples/channels-example.yaml).
