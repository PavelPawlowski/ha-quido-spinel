# Protocol notes (Spinel format 97)

## Sources and provenance

1. **Normative for this integration:** public manual *Quido Spinel* (Papouch s.r.o., 18 Oct 2023, 48 pp.),
   <https://cdn.en.papouch.com/data/user-content/spolecne/quido/quido-spinel_en.pdf>. Command goldens are in `tests/fixtures/manual_vectors.py` with page numbers.
2. **Supplementary, framing only:** Papouch *Spinel – příklady* (examples), revision 21 September 2005, 20 pp.,
   <https://cdn.papouch.com/data/user-content/old_eshop/files_article/Spinel/spinel_priklady.pdf>, SHA-256 of the file read
   `4592d90769240e9c77354410ce4e4e1866acf40d4d918ade4d83139ca80db4b1`. Pages 4–9 (format 97) and 10–16 (format 65) were read. It describes **generic 2005 Spinel products**, so:
   * its format-97 examples are used only for **header / NUM / checksum / frame-field** characterization (`tests/fixtures/generic_frame_vectors.py`, `tests/protocol/test_generic_reference_vectors.py`) — never as Quido command goldens;
   * its `ACK 01H` success convention is *not* current Quido semantics (current Quido: `ACK 00H`; a received `ACK 01H` is a device error), and its configuration examples (`E4H`, `E0H`, `12H`, `E1H`, `E2H`, `E3H`) are neither permission nor a way to change configuration — those instructions stay unreachable;
   * its `51H` (force in 0…10000 divisions), `F1H` (user status byte) and `F3H` layouts are different from the current Quido temperature, uptime and name/version layouts, which remain governed by the 2023 manual;
   * pages 10–16 use **format 65** (ASCII, prefix `*A`, an older product); format 65 is out of scope (no ASCII format, no UDP, no TCP-client mode) and its example with 8 outputs is no limit on current channel counts. Bytes with that prefix are discarded by the stream decoder.
   The PDF is not vendored; only the link, date, hash and page numbers are recorded. These tests characterize the existing codec; they are not TDD history.

Nothing in the golden vectors was captured from a device; they come from the public manual. What was tested on a real Quido ETH is stated in [support.md](../en/support.md).

## Instructions used

| Code | Purpose | Direction |
| --- | --- | --- |
| `0xFA` | manufacturing data: product, item, factory date (identity) | read |
| `0xF3` | name/version string; with `0x01` machine-readable counts (inputs, outputs, thermometers) | read |
| `0xF1` | status + run time (`0x31` option) — uptime for reset detection | read |
| `0x31` / `0x30` | input / output bit fields | read |
| `0x11` / `0x16` | notification settings (all inputs / single input) | read |
| `0x10` / `0x15` | enable/disable whole-input (with explicit mask) / single-input notifications | **write only under the persisted per-device `automatic` opt-in** (separate permission, concrete verified address 0..FD, never FE/FF) |
| `0x0D` / `0x0C` | unsolicited all-inputs / single-input notifications (ACK codes) | receive |
| `0x60` | hardware counters (C = 0, never the reset bit; explicit ascending channel list or the all-counters form) | read |
| `0x6B` | counter mode (rising/falling/both/off per channel) | read |
| `0x6A` | set the counted edge of exactly ONE channel 1..60 | **write only for a separately confirmed `managed` counter input** (own permission, concrete address 0..FD, never selector 0 / 61..63, no retry) |
| `0x58` / `0x51` / `0x1D` | temperature (status + tenths) / legacy / unit | read |
| `0x3B` / `0x3A` | input / output names (21 bytes) | read |
| `0x33` | remaining pulse time per output | read |
| `0x20` | set output ON/OFF | **write (user action)** |
| `0x23` | timed pulse, ticks of 0.5 s | **write (user action, once)** |

The only counter write is `0x6A` only for one separately confirmed `managed` channel (table above; never selector 0). Everything else (`0x61 0xE0 0xE4…`: counter subtract/reset bit, address/baud, unlock, reset, names, units, filter, any other counter-mode write) is unreachable from the client by construction and checked by tests.

## Bit order

`0x31`/`0x30`/`0x0D` carry `ceil(n/8)` bytes; the **last byte holds inputs 1–8** (input 1 = bit 0), earlier bytes higher inputs (`0x02C2` = inputs 2, 7, 8, 10).
Bits for non-existent inputs must be 0; a frame violating this is rejected.

## Manual inconsistencies and the architecture-owner rulings

1. p. 18 explains the `0x0D` example `10` as "IN6 active". Bit ordering, the repeated `0x31` vectors and the `0x1C03` mask example are normative: `0x10` is **input 5**; the "IN6" prose is a documented typo, not a custom mapping.
2. p. 22 (2023) lists counter mode `10` = 0→1 and `01` = 1→0 while its own example captions read the other way round. **Ruling (owner-approved):** the consistent TABLES of the 2020 CZ v3.8 manual (pp. 22–23, with its explicitly labelled read response `81 C5 47 49`: IN1 rising, IN5 both, IN7/IN9 falling) and of the 2023 CZ/EN manuals are followed — **rising `10`/0x80, falling `01`/0x40, both `11`/0xC0**, off `00` (readable, never requested); the reversed 2023 captions are not. Table-derived write vectors: IN1 rising `2A 61 00 06 31 02 6A 81 50 0D`, falling `… 6A 41 90 0D`, both `… 6A C1 10 0D`; IN60 payloads `BC`/`7C`/`FC`. HA input inversion never swaps these physical edges. Confirmation on real firmware is outstanding. No formal manufacturer erratum was located. Primary sources for this ruling: the manufacturer's CZ *Quido Spinel* v3.8 of 7 August 2020 (48 pp., SHA-256 `32e9feca9d364a4593edb7660bc94cd282814d53529c035dba076b3c92d9e604`; pp. 22–23; its read response `2A61000931020081C54749620D` answers the request `2A61000931026B01050709B70D`), the CZ *Quido Spinel* of 18 October 2023 (SHA-256 `09f75e302cfe696d6c3332ae999aba9ff1742b9448ec7a5bf3b3932492aa4bce`, table p. 21) and the EN edition of the same date (SHA-256 `0b2ed84a11dfdcff078a4fd9abfbc7884e2a72d21518899a348446e8319fd70a`, table p. 22). The format 66/SNMP numeric enums of the manufacturer's public declarations are not Frame 97 encodings. The write vectors above are derived from the tables, not manufacturer literals; frame checksums include the `2A` prefix and exclude CR, and every listed literal sums to `FF` modulo 256.
3. pp. 24–25 describe `0x33` as `(set|output, time)` pairs and the example bytes are `81 1B 02 00 83 09`; the structure and raw bytes are normative over the contradictory `0x201B` prose. Remaining time `0` alone is never accepted as proof that
   a pulse ended: a pulse is released only when a fresh `0x30` read after handoff + length + 0.1 s also shows OFF (pulse state is RAM-only, see architecture §7) or by explicit confirmation. A sanitized observation is kept as a synthetic example in `tests/fixtures/observed_pulse_vectors.py` (`83 04` at +1.026 s, `03 00` at +3.3 s of a 3 s pulse; one device, not a guarantee).
4. p. 39: the 21-byte name field is arbitrary user data; the leading `0` of `0Kotelna` is **not** stripped on speculation. Hardware name encoding is undocumented, so only printable ASCII is displayed; anything else falls back to the translated name (a conservative display fallback, not proof of the encoding).
5. Counter widths are taken from the response (`bits`), not assumed to be 16.

These points rest on the manual; this documentation records no separate hardware evidence for them, so treat them as documented behaviour, not as measured device limits.

## Timing

Request timeout 1 s, 2 read retries, SIG quarantine 10 s, partial frame timeout 1 s, general poll 30 s (5–300), hardware-counter poll 5 s (1–60). These are design values, not measured device limits.

## Notification commands (specific Quido manual, 18 Oct 2023, pp. 17–19; Frame 97/ADR/ACK pp. 14–15; hash in ruling 2)

Whole: read `0x11` → enable/mode (`00` off, `42` on in format 66, `61` on in format 97) + mask; write `0x10`, enable `0/1`, optional mask. Single: read `0x16` → one byte `0/1`; write `0x15`, one byte `0/1`. The two modes are independent. A whole mode must be off before it is enabled again or its mask changes; what a *disabled* mask reads back as is not documented (never assumed zero, the old mask is never reused). Current Quido success is ACK `00`; only a verified ACK `02` with an empty error payload is "unknown instruction" (and the only reason to fall back from single to whole). Golden bytes: `tests/fixtures/manual_vectors.py` (`NOTIF_ENABLE_REQ_10`, `NOTIF_ONE_WRITE_REQ_15`, …). The generic 2005 document's ACK `01` convention does not apply.
