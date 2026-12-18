# AGENTS.md — docs

<!-- SCOPE-MARKER: QUIDO-DOCS-AGENTS-V1 -->

- Public English documentation; the Czech user guide is `README.cs.md`. No private paths, hosts, serials, credentials or internal infrastructure.
- Keep three kinds of claim apart everywhere: **documented** (manual/spec), **simulated** (loopback tests) and **hardware-tested** (the owner reports testing on a real Quido ETH; no model, firmware, timing figure or per-feature receipt is recorded).
  State hardware testing generically and do not add model, firmware, timing or exhaustive-compatibility claims, "works with all Quido", or an Energy-dashboard pass without evidence. Installation through the Marketplace/HACS as a custom repository is owner-confirmed; do not claim inclusion in the default HACS catalog.
- Installation text describes the actual Home Assistant UI flow only after it was checked; mark anything unchecked as pending.
- `docs/requirements-freeze.md` is the approved scope; `docs/design.md` is the canonical current contract. Change them only with the owner's approval. The `architecture-v5-approved-*` files are historical approval records; do not restate current behaviour there.
- `docs/traceability.md` must name real test functions and list limitations honestly.
