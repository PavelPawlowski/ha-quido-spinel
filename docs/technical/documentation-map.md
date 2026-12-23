# Documentation map: old → new

Record of the documentation restructuring on the pull-request branch (base: `main` at `972aa0a`, previous accepted state: commit `7d5e02a`). Git history keeps every removed file; nothing below was deleted by file-name pattern alone.

## Layout

| Area | Location | Languages |
| --- | --- | --- |
| Overview and quick start | `README.md`, `README.cs.md` | English, Czech |
| User guides (install, configure, inputs/outputs, counters, gestures, YAML, replacement, troubleshooting, repairs, support, warnings, index) | `docs/en/*.md`, `docs/cs/*.md` with identical file names | English, Czech (full parity) |
| Screenshots (13 PNG per language, same file names) | `docs/assets/screenshots/en/` (English interface, the previously approved bytes), `docs/assets/screenshots/cs/` (Czech interface, new) | per language |
| Shared examples | `docs/examples/` | shared |
| Technical documents (architecture, protocol, metering reference, traceability, contributing, this map) | `docs/technical/` | English only; **not** translated to Czech |
| Pointer stub for old code comments | `docs/design.md` | — |

## Mapping

| Old path | New path / fate | Rationale |
| --- | --- | --- |
| `docs/installation.md`, `configuration.md`, `inputs-outputs.md`, `counters.md`, `troubleshooting.md`, `recovery.md`, `support.md`, `index.md` | `docs/en/<same name>` | user guides grouped by language |
| `docs/gesture-formats.md`, `import-export.md`, `replacement.md` | `docs/en/<same name>` | same |
| `docs/gesture-formats.cs.md`, `import-export.cs.md`, `replacement.cs.md` | `docs/cs/<name>.md` | same |
| `docs/warnings.cs.md` | `docs/cs/warnings.md` (English counterpart `docs/en/warnings.md` added) | parity |
| *(new)* | `docs/cs/installation.md`, `configuration.md`, `inputs-outputs.md`, `counters.md`, `troubleshooting.md`, `recovery.md`, `support.md`, `index.md` | Czech parity for every user guide |
| `docs/protocol.md`, `metering.md`, `traceability.md`, `contributing.md` | `docs/technical/<same name>` | technical navigation separated from user docs |
| `docs/design.md` (283 lines) | merged into `docs/technical/architecture.md` §1–§19 (numbering unchanged); `docs/design.md` is now a pointer stub | one canonical contract; code comments still reference `docs/design.md` and runtime files were not touched |
| `docs/requirements-freeze.md` | merged into `architecture.md` §0 (scope, fixed numbers table, non-negotiable contracts, evidence gates) | scope and contract in one maintainable place; the 2026-12-04 approval-log line about the estimator was dropped because it contradicted §15 (zero after a clean window) |
| `docs/architecture-v5-approved-delta-0.1.1.md` | removed; unique facts kept in `architecture.md` §20.1 (manual source and hash, mask rules, ADR rule, ACK 02 cache, stale repair rule) | historical approval log; behaviour already in §14 |
| `docs/architecture-v5-approved-counter-delta-0.1.1.md` | removed; unique facts kept in §20.2 (direction ruling sources and hashes, derived write vectors, single-channel rule) | same |
| `docs/architecture-v5-approved-delta-0.1.2.md` | removed; unique facts kept in §20.3 and §21 (`0x60` list rules, save economy bound, Store limit, stop order, read-only observation, open points) | same |
| `docs/architecture-v5-approved-delta-0.1.3.md` | removed; unique facts kept in §20.4 and §21 (pulse modes, races, verification, legacy `guards`, downgrade, open owner decision) | same |

Dropped without replacement (not current behaviour or not documentation): delivery/acceptance checklists of the approval records ("Acceptance", "Tests that the owner change made legacy-incompatible", "CI fixture and private-repo HACS delta" narrative, the approval log table (the DEV-model ordering note survives only as a labelled historical bullet in §21)), because they describe how a past change was accepted, not how the product behaves; they remain in git history.

## Reference fixes
* Every internal link, anchor and image path in the moved pages was rewritten; `scripts/check_docs.py` validates all of `README*.md` and `docs/**/*.md`.
* `AGENTS.md` (root), `docs/AGENTS.md` and `tests/AGENTS.md` now point to `docs/technical/…`.
* Doc-contract tests read the new paths; no assertion about behaviour or safety wording was removed.
* Comment/docstring-only doc paths in source and tests, and the two import-export description strings in `translations/en.json`/`cs.json`, were updated to the new paths (no executable change; verified by AST/bytecode comparison, see the `restructure2` evidence). Remaining references to `docs/design.md` are valid: the pointer stub still exists; the section numbers it names are unchanged (§1–§19).


## Section-level mapping (every old section of every removed or merged source)

Legend: **kept** = content in the target; **merged** = condensed into the target with the unique current facts; **dropped** = historical/acceptance narrative, not current behaviour (git history keeps it).

### `design.md`
| Old section | Target | Fate |
| --- | --- | --- |
| §1 Architecture … §19 Device replacement | `architecture.md` §1–§19 (same numbers and titles) | kept |
| Approval records (index of former records) | `architecture.md` header and §20 | replaced by the mapping above |

### `requirements-freeze.md`
| Old section | Target | Fate |
| --- | --- | --- |
| Approved scope and fixed choices | `architecture.md` §0.1 | kept |
| Non-negotiable contracts | §0.2 | kept |
| Evidence and authority gates | §0.3 | kept |
| DEV model | §21 (one labelled historical bullet) | history only: an ordered development model that was never received; not a user or runtime requirement, no hardware permission |
| Approval log | — | dropped (history; the one entry about the estimator contradicted §15 and is not current) |

### `architecture-v5-approved-delta-0.1.1.md` (notification management, shared N)
| Old section | Target | Fate |
| --- | --- | --- |
| §1 Shared gesture levels, DEV | §8 (one shared N 1–10, default 4, key `max_clicks`, reconfiguration rules); DEV ordering note | merged / DEV note kept only as history (§21) |
| §2 Notification permission and operator UX | §13 (permission table), §14 (policy `preserve`/`automatic`, labels, no restore, Repairs retry) | kept (already in §14; labels in §14) |
| §3 Primary wire contract | §14 and §20.1 (manual SHA-256 and pages, `0x11`/`0x10`/`0x16`/`0x15`, mask rules, ACK 02 rule, concrete ADR) | merged |
| §4 Reconciliation sequence | §14 (single-first, whole fallback only after verified ACK 02, no speculative rollback, bounded retries) and §20.1 | merged |
| §5 Gesture continuity and observable state | §14 (continuity invalidation, UNARMED, fresh snapshot, coverage, live delivery observed, format 66 unusable) and §8; §20.1 | merged |
| §6 CI fixture and private-repo HACS delta | — | dropped (one-off CI fixture decision and workflow narrative; workflows are untouched and documented in `contributing.md`) |
| §7 Acceptance and remaining gates | §21 (not-observed items) | merged; checklist dropped |

### `architecture-v5-approved-counter-delta-0.1.1.md`
| Old section | Target | Fate |
| --- | --- | --- |
| Primary-source contradiction resolution | §20.2 (sources, hashes, direction ruling, derived vectors) | kept |
| Narrow permission and minimal explicit UX | §13, §15 (per-input `counter_management`, explicit confirmation, single-channel rule) and §20.2 | merged |
| Persistence, reset windows and metrology | §15 (durable pending before send, readback, fresh baseline, conservative recovery, device-wide notifications) | merged |
| Acceptance | §0.1/§15 (profile continuity) | merged; test-list checklist dropped |
| Continuity evidence on reconstruction | §0.1 and §15 "Profile continuity" (`counter_generation`, unversioned reconstruction gap, loaded-store allocator) | kept |

### `architecture-v5-approved-delta-0.1.2.md`
| Old section | Target | Fate |
| --- | --- | --- |
| §1 Gestures follow live notifications | §8, §14, §20.1 | kept |
| §2 `0x11` response and Repairs outcome | §14 and §20.3 (padding-bit rule, observation) | kept |
| §3 Channel entities and option pickers | §20.3 | kept (picker name order, offline registry-only, plain channel number as value added in review) |
| §4 Independent hardware-counter polling | §9/§15 and §20.3 (`counter_poll_interval`, `0x60` list rules) | merged |
| §5 Durable-save economy (incl. Store limit, shutdown gate) | §11, §16 and §20.3 | merged |
| Evidence | §20.3 (one read-only observation) and §21 | merged |
| Open points | §21 | kept |

### `architecture-v5-approved-delta-0.1.3.md`
| Old section | Target | Fate |
| --- | --- | --- |
| §1 What changed (RAM-only pulse) | §7 and §20.4 | kept |
| §2 Pulse modes | §7, §20.4, §21 (open owner decision) | kept |
| §3 Races and generations, §3a preflight | §7 and §20.4 | kept |
| §4 Fast verification | §7 and §20.4 | kept |
| §5 Legacy upgrade / downgrade | §20.4 (`guards` kept verbatim, downgrade, schema 1) | kept |
| §6 Tests made legacy-incompatible | — | dropped (change report, not behaviour) |

Preservation statement (concrete, not universal): for each old section above the distinguishing facts (hashes, vectors, key names, limits, reason codes, ordering rules) were looked up in `architecture.md`. Gaps found and closed in three review rounds: the pulse refusal reasons and observed-vector fixture (§20.4) the notification recovery rules in §14 (a persistent mismatch waits for an explicit retry, new connection or policy application; the Repairs retry succeeds only when the current policy is verified, otherwise `still_failing` and the issue stays; `preserve` stays read-only) and the option-picker rules (name order user name > Home Assistant device name > runtime imported name, registry-only offline, plain channel number as selected value; §20.3). Decisions that are only history (approval dates, acceptance checklists, DEV ordering, CI fixture narrative) were removed or labelled as history. This is a source-by-source comparison with distinguishing-token checks, not a line-by-line proof of every sentence of the removed records; the records stay readable in git history.
