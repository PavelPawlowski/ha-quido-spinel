# Support matrix and acceptance status

**Language:** English · [Česky](../cs/support.md) &nbsp;|&nbsp; Back to the [documentation index](index.md)

Three different levels — never mix them:

* **Documented** = described by the public manufacturer manual (page-cited).
* **Simulated** = exercised by the automated tests against the loopback simulator and real Home Assistant core.
* **Hardware** = behaviour of a real Quido module. The owner reports that the integration and all its functionality were **tested on a real Quido ETH**, in addition to the simulator and real Home Assistant core. That general report stands. Individual scenarios, results, the exact model and firmware, and timings were **not separately recorded** in this repository, and the automated tests do not exercise hardware. The table therefore says *owner's general report; no separate record*: this makes no per-feature pass claim and no claim about a model, firmware, timing or exhaustive compatibility, and it does not mean a feature was untested. Reports from other devices are welcome (model and firmware version only).

| Item | Documented | Simulated | Hardware |
| --- | --- | --- | --- |
| Frame 97, checksum, SIG, ACK | yes | yes | owner's general report; no separate record |
| Inputs `0x31`, notifications `0x0D`/`0x0C`, read of `0x11`/`0x16` | yes (with one prose inconsistency, see protocol.md) | yes | owner's general report; no separate record |
| Outputs `0x20`, readback `0x30` | yes | yes | owner's general report; no separate record |
| Timed pulse `0x23`, remaining time `0x33` | yes (pulse restart semantics documented) | yes | owner's general report; no separate record (the manual does not specify the return of the contact after a lost connection) |
| Hardware counters `0x60`/`0x6B`/`0xF1` (first 60 inputs) | yes | yes | owner's general report; no separate record (the manual does not specify wrap/reset behaviour of the firmware) |
| Temperature `0x58`/`0x51`/`0x1D` | yes | yes | owner's general report; no separate record (detection delay ≈ 10 s per manual) |
| Names `0x3B`/`0x3A` | length yes, **encoding not documented** | ASCII only | owner's general report; no separate record |
| Models: any Quido ETH that answers `0xF3 0x01` with counts (the manual changelog, p. 4, says version 4.50 added machine-readable I/O counts and run time, where *version* = `[hw].[sw]` from `0xF3`; this is documentation evidence only: acceptance depends on the actual response, never on a firmware number) | counts yes | simulated 8/8, 16/3, 30/3 (synthetic fixture), 100/32, 100/3-style bit widths | owner's general report on a real Quido ETH; the model and firmware are not named here and no exhaustive compatibility is claimed |
| Models: legacy fallback only after a CLEAN ACK 02 to `0xF3 0x01`, a valid FA-bound `0xF3` text and an exact literal from `Quido ETH 3/0`, `10/1`, `4/4`, `8/8`, `30/3`, `60/3`, `100/3`, `0/2`, `2/2`, `2/16` and `2/32` | catalogue/manual model tables (model evidence only: <https://en.papouch.com/io-modules/quido/ethernet/> lists the 11 ETH combinations including 2/2; <https://cdn.en.papouch.com/data/user-content/spolecne/quido_eth/012026/manual-quido-eth_en.pdf> table 1 lists all but 2/2, with one thermometer for the listed models); the Spinel manual (<https://cdn.en.papouch.com/data/user-content/products/quido-standard-spolecne/quido-spinel_en.pdf>) specifies the `0xF3` format and gives examples, but is **not** evidence of each exact historic response | simulated, fictional FA/units, manufacturer model strings only as text | owner's general report; no per-string result is recorded |
| Notification enable/mask writes `0x10`/`0x15` (opt-in `automatic`) | yes (pp. 17–19, specific Quido manual) | yes (faithful loopback simulator, single/whole/ACK02 fallback, 30-input mask `3FFFFFFF`) | owner's general report; no separate per-write record |
| Counter edge writes `0x6A` (opt-in per input, `managed`) | yes (2020 CZ tables + labelled read example; 2023 tables agree, 2023 captions reversed) | yes (faithful simulator incl. reset-on-write) | owner's general report; no separate per-write record; firmware-specific reset behaviour is not claimed |
| Gestures: hold step T (new choices 100–10000 ms, default 250), multiclick gap (new choices 100–1000 ms, default 200), N levels (shared N, default 4), concurrent channels | software recognition, not a manual feature | logic on a fake clock; live path on loopback | owner's general report; no separate record, no timing figures claimed |
| Home Assistant 2026.12.0 runtime (child devices, Event API, native button triggers/condition) | yes (release source) | **yes, full suite on 2026.12.0** (earlier 2026.11.x releases are not supported) | n/a |
| Energy dashboard behaviour of the counter sensors | — | metadata only | owner's general report; no separate record |
| Install through the Marketplace/HACS as a custom repository (update, remove and re-add have no separate record; the default HACS catalog is not part of the claim) | — | not executable offline | owner's general report; a successful install is reported, no per-step record is kept |
| `hassfest` | — | GitHub Actions check on `main` (commit `972aa0a`, Home Assistant 2026.12.0): success | n/a |
| HACS validator | — | GitHub Actions check on `main` (commit `972aa0a`, public repository): success | n/a |

A device whose `0xF3` name/version text is refused, silent or malformed is rejected (no acceptance on manufacturing data and counts alone), which may affect some older firmware; this is not a claim that all old devices fail. Please report such a device with model and firmware version only (no serial numbers, MAC addresses or raw captures). **Research gaps (not invented):** which firmware answers getio with ACK 02, which firmware prints which `t` field (an absent `t` field means 0 thermometers, an advertised `t` is used as given), and whether any physical unit answers the listed strings are all unknown. The model list authorises the fallback; it is not proof that hardware responds likewise. "All Quido modules work" is **not** claimed. Unknown models/counts are rejected as unsupported rather than guessed.

**Scope: only Quido ETH (Spinel over TCP) is supported.** USB, RS232/RS485, WIFI and other Quido families, and non-Quido devices, are not supported and are rejected with an explicit "only Quido ETH" error; compatibility with every Quido ETH model or firmware is not claimed (see the owner's general report above).
