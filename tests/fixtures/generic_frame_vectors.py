"""GENERIC format-97 FRAMING examples from a second manufacturer document (not Quido command goldens).

Source: Papouch "Spinel - priklady" (examples), revision 21 September 2005, 20 pages,
https://cdn.papouch.com/data/user-content/old_eshop/files_article/Spinel/spinel_priklady.pdf
SHA-256 of the file read: 4592d90769240e9c77354410ce4e4e1866acf40d4d918ade4d83139ca80db4b1.
Page numbers are those of the PDF.  The document describes generic 2005 Spinel products: its ACK 01H
success convention, its measurement/status/name layouts and its format-65 ASCII examples are NOT the
current Quido command semantics (current Quido manual 2023: ACK 00H success, own F1/51/F3 layouts).
These vectors are used for header / NUM / checksum / frame-field characterization ONLY.
Bytes are copied by hand from the document; the PDF itself is not vendored.
"""

from tests.fixtures.manual_vectors import h

# (name, page, bytes)
P4_REQ_51 = h("2A 61 00 05 01 02 51 1B 0D")  # p4: instruction 51H, address 01H, SIG 02H
P4_RESP_51 = h("2A 61 00 07 01 02 01 12 34 23 0D")  # p4: ACK 01H + 2 data bytes 12 34 (generic force value, not a temperature)
P5_REQ_E4 = h("2A 61 00 05 01 02 E4 88 0D")  # p5: "enable configuration" (generic product; never sent by this integration)
P5_RESP_ACK01 = h("2A 61 00 05 01 02 01 6B 0D")  # p5: generic ACK 01H response
P6_REQ_F0_UNIVERSAL = h("2A 61 00 05 FE 02 F0 7F 0D")  # p6: universal address FEH
P6_RESP_F0 = h("2A 61 00 07 04 02 01 04 06 5C 0D")  # p6: sender address 04H
P7_REQ_13 = h("2A 61 00 05 01 02 13 59 0D")  # p7
P7_RESP_13 = h("2A 61 00 07 01 02 01 23 45 01 0D")  # p7
P7_REQ_F1 = h("2A 61 00 05 01 02 F1 7B 0D")  # p7: generic user STATUS byte, not the Quido uptime query
P7_RESP_F1 = h("2A 61 00 06 01 02 01 12 58 0D")  # p7
P9_REQ_F4 = h("2A 61 00 05 01 02 F4 78 0D")  # p9
P9_RESP_F4 = h("2A 61 00 06 01 02 01 05 65 0D")  # p9: five communication errors

# (request, response) pairs used for generic framing characterization
PAIRS = [
    (P4_REQ_51, P4_RESP_51), (P5_REQ_E4, P5_RESP_ACK01), (P6_REQ_F0_UNIVERSAL, P6_RESP_F0),
    (P7_REQ_13, P7_RESP_13), (P7_REQ_F1, P7_RESP_F1), (P9_REQ_F4, P9_RESP_F4),
]  # fmt: skip

# pp. 10-16 use FORMAT 65 (ASCII, prefix '*' then 'A' = 0x2A 0x41) for an older product: explicitly out of scope.
FRM65_PREFIX = bytes([0x2A, 0x41])
