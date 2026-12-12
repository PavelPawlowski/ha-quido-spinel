# AGENTS.md — custom_components/quido_spinel

<!-- SCOPE-MARKER: QUIDO-INTEGRATION-AGENTS-V1 -->

Home Assistant layer and device logic. Root rules in `/AGENTS.md` still apply; this file adds specifics only.

## Module map
- `__init__.py` — setup/unload/remove, parent + child device creation, disable lifecycle, entity cleanup.
- `runtime.py` — one session per config entry: bootstrap, poll cycle, groups, notifications, names, counters, temperature.
- `controller.py` — persistent targets, authority, conflicts, RAM-only pulse state (nothing stored), type transitions. `storage.py`/`models.py` — Store document.
- `gestures.py`, `metering.py` — pure logic with injected clocks (no HA imports). `config.py` — strict option parsing.
- Platforms: `binary_sensor, sensor, switch, light, fan, siren, valve, button, event`; `device_trigger.py`, `repairs.py`, `issues.py`, `diagnostics.py`.
- `translations/en.json` and `cs.json` are complete and equally shaped (checked by `tests/test_translations.py`).

## Registry rules (A23)
- Child identifiers are `<fingerprint>:<input|output|temperature>:<physical index>`; they never depend on profile, platform, name, language or IP.
- Create the parent first, then children with `ChildDeviceInfo`/`async_get_or_create_child`. Do not use `via_device`.
- Create a child only once; never rename or move an existing child on reload (user name/area/labels stay).
- One writable entity per output. A type change removes the old-domain entity and carries the user name to the new one.
- Disabling a child device pauses writes/gestures for that channel; disabling the parent pauses all work. Hiding an entity is not disabling.
- No `async_get_device` (deprecated); use `async_get_device_by_identifier` / `async_get_child_device_by_identifier`.

## Do not
- Add configuration writes beyond the approved notification and counter exceptions: `0x10`/`0x15` only by the runtime-owned manager under per-device `automatic`; `0x6A` only by the separately confirmed per-input managed edge path, durable pending-before-send and readback/rebaseline per approved counter delta. All require verified identity/ADR/current generation/child lifecycle. Default `preserve` is read-only. Output `0x20`/`0x23` remain separately authorized via `controller.py`; no permission grants another or a general hardware unlock. No selector0/reset/subtract/filter/unlock or incidental output/configuration changes.
- Call blocking I/O in the event loop. No `time.sleep`, no file I/O (checked by a test).
- Turn outputs off on unload, reload or remove.
