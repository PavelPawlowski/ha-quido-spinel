# AGENTS.md — docs

<!-- SCOPE-MARKER: QUIDO-DOCS-AGENTS-V1 -->

- Public documentation with full user-guide parity: `README.md` + `docs/en/` (English) and `README.cs.md` + `docs/cs/` (Czech), same page file names, a language switch on every page, Czech text using the Czech UI labels (see below). Technical documents in `docs/technical/` are English only. Keep both languages in step. No private paths, hosts, serials, credentials or internal infrastructure.
- Keep three kinds of claim apart everywhere: **documented** (manual/spec), **simulated** (loopback tests) and **hardware-tested** (the owner reports testing on a real Quido ETH; no model, firmware, timing figure or per-feature receipt is recorded).
  State hardware testing generically and do not add model, firmware, timing or exhaustive-compatibility claims, "works with all Quido", or an Energy-dashboard pass without evidence. Installation through the Marketplace/HACS as a custom repository is owner-confirmed; do not claim inclusion in the default HACS catalog.
- Screenshots exist per language with identical file names: `docs/assets/screenshots/en/` (English interface) and `docs/assets/screenshots/cs/` (Czech interface); English pages use only `en/`, Czech pages only `cs/` (checked by `scripts/check_docs.py`). Czech pages use the Czech labels of `translations/cs.json` and of the official Home Assistant frontend cs translation; identifiers, service names, event values and YAML keys stay English. Any host/IP shown in a screenshot is covered by an explicit grey bar; never commit raw source captures.
- Installation text describes the actual Home Assistant UI flow only after it was checked; mark anything unchecked as pending.
- `docs/technical/architecture.md` holds the approved scope (§0) and the canonical current contract (§1–§21). Change §0 only with the owner's approval. The former approval records were merged into it; their history is in git.
- `docs/technical/traceability.md` must name real test functions and list limitations honestly.
