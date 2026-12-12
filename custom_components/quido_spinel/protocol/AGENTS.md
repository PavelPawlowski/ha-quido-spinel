# AGENTS.md — custom_components/quido_spinel/protocol

<!-- SCOPE-MARKER: QUIDO-PROTOCOL-AGENTS-V1 -->

Pure Spinel format 97 layer. **No Home Assistant imports here.** Root rules in `/AGENTS.md` still apply.

- `frame.py` — encode/decode, checksum `0xFF - (sum & 0xFF)`, NUM = ADR..CR. `stream.py` — bounded resynchronising decoder (max 1024 B/frame).
- `messages.py` — request builders and strict response parsers; `READ_INSTRUCTIONS` / `WRITE_INSTRUCTIONS` are closed allow-lists.
- `tcp.py` — one reader task, single in-flight request (priority then FIFO), SIG quarantine, connection epochs, write never retried.
- Bit order: input 1 is bit 0 of the *last* byte (MSB-first byte order), verified against the manual's own examples.
- Counter direction is resolved by the approved counter delta: agreeing2020/2023 primary tables +2020 labeled read example establish rising80/falling40/bothC0. The2023 example captions are reversed. Cite original pages, never production/simulator-derived goldens or format66/SNMP enums. Managed writes address one channel1..min(60,verified count), never selector0.
- A response is valid only after the whole frame and the instruction schema validate. Anything else changes nothing.
- Golden vectors live in `tests/fixtures/manual_vectors.py` (public manual, page-cited). Never derive expected bytes from the code under test.
- Adding an instruction: add a parser with a schema test and a manual vector first; writes need an explicit design decision. Approved0.1.1 permits0x10/0x15 under explicit per-device automatic policy and0x6A under separately confirmed per-channel managed intent plus durable reset boundary. Each has separate permission and verified identity/ADR/generation/child gates. ACK02 fallback is command-specific with valid error schema; timeout/checksum/other ACK is never unsupported. No transport write retries, universal/broadcast configuration, global selector0, unlock, counter reset/subtract/filter/network or other configuration writes.
- Test commands: `python -m pytest tests/protocol -q`.
