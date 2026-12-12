"""Golden Spinel format 97 vectors transcribed by hand from the public manufacturer
manual "Quido Spinel" (Papouch s.r.o., document revision 18 October 2023, 48 pages).

Provenance: https://cdn.en.papouch.com/data/user-content/spolecne/quido/quido-spinel_en.pdf
Each vector names the manual page. Bytes are hard-coded (never computed by the code
under test). The checksums of these vectors were cross-checked independently once
(sum of all bytes before SUM, 0xFF - (sum & 0xFF)); all of them are self-consistent.
These are public specification examples, not captures from any physical device.
"""


def h(text: str) -> bytes:
    return bytes.fromhex(text.replace(",", " "))


# (name, page, bytes)
REQ_ACK_00 = h("2A 61 00 05 31 02 00 3C 0D")  # p14 response, ADR 0x31 SIG 2 ACK 0
REQ_P14_INST61 = h("2A 61 00 07 31 02 61 38 E6 BB 0D")  # p14 request INST 0x61 data 38 E6
P15_EX1_REQ = h("2A 61 00 08 31 02 40 00 01 87 71 0D")

INPUTS_REQ_31 = h("2A 61 00 05 01 02 31 3B 0D")  # p16
INPUTS_8_RESP = h("2A 61 00 06 01 02 00 C2 A9 0D")  # p16: inputs 8,7,2 active
INPUTS_10_RESP = h("2A 61 00 07 01 02 00 02 C2 A6 0D")  # p16: inputs 10,8,7,2 active

NOTIF_ENABLE_REQ_10 = h("2A 61 00 08 31 02 10 01 1C 03 09 0D")  # p18 (write; never sent by us)
NOTIF_READ_REQ_11 = h("2A 61 00 05 31 02 11 2B 0D")  # p18
NOTIF_READ_RESP_11 = h("2A 61 00 07 31 02 00 61 03 D6 0D")  # p18 enable=0x61 mask=0x03
NOTIF_ALL_0D = h("2A 61 00 06 31 02 0D 10 1E 0D")  # p18: data 0x10 = bit 4 = INPUT 5 (the manual's prose "IN6" is a documented typo; bit ordering and the repeated 0x31/0x1C03 vectors are normative)
NOTIF_ONE_0C = h("2A 61 00 07 31 03 0C 05 01 27 0D")  # p19: IN5 active

COUNTER_REQ_60 = h("2A 61 00 06 31 02 60 00 DB 0D")  # p21
COUNTER_RESP_60 = h(
    "2A 61 00 1A 31 02 00 10 01 23 00 00 00 AC 00 00 70 00 00 31 AA 00 00 00 00 00 00 00 FC 0D"
)  # p21: 16 bit, IN1=0x0123 IN3=0x00AC IN5=0x7000 IN6=0x0031 IN7=0xAA00
COUNTER_MODE_REQ_6B = h("2A 61 00 09 31 02 6B 01 05 07 09 B7 0D")  # p22
COUNTER_MODE_RESP_6B = h("2A 61 00 09 31 02 00 81 C5 47 49 62 0D")  # p22

OUTPUT_SET_REQ_20 = h("2A 61 00 06 01 02 20 82 C9 0D")  # p23 (write example, output 2 ON)
OUTPUTS_RESP_30 = h("2A 61 00 06 01 02 00 11 5A 0D")  # p23/24: outputs 5 and 1 on
PULSE_REQ_23 = h("2A 61 00 08 35 02 23 04 81 84 09 0D")  # p24: 2 s, outputs 1 and 4
PULSE_READ_REQ_33 = h("2A 61 00 06 31 02 33 00 08 0D")  # p24
PULSE_READ_RESP_33 = h("2A 61 00 0B 31 02 00 81 1B 02 00 83 09 0C 0D")  # p25

TEMP_REQ_51 = h("2A 61 00 06 31 02 51 01 E9 0D")  # p29
TEMP_RESP_51 = h("2A 61 00 08 31 02 00 01 00 F6 42 0D")  # p29: 24.6
TEMP_REQ_58 = h("2A 61 00 06 B1 02 58 00 63 0D")  # p30
TEMP_RESP_58 = h(
    "2A 61 00 17 B1 02 00 01 80 01 10 41 DA 00 00 20 20 20 20 20 20 32 37 2E 32 74 0D"
)  # p30: valid, 27.2
TEMP_UNIT_REQ_1D = h("2A 61 00 05 B1 02 1D 9F 0D")  # p30
TEMP_UNIT_RESP_1D = h("2A 61 00 07 B1 02 00 01 01 B8 0D")  # p30: Fahrenheit

NAME_VERSION_REQ_F3 = h("2A 61 00 05 FE 02 F3 7C 0D")  # p36 (universal address)
NAME_VERSION_RESP_F3 = h(
    "2A 61 00 2B 31 02 00 51 75 69 64 6F 20 55 53 42 20 34 2F 34 3B 20 76 30 32 35 33 2E 30 34 2E 34 38 3B 20 66 36 36 20 39 37 3B 20 74 31 CF 0D"
)  # p37: "Quido USB 4/4; v0253.04.48; f66 97; t1"
GETIO_REQ_F3 = h("2A 61 00 06 FE 02 F3 01 7A 0D")  # p37
GETIO_RESP_F3 = h("2A 61 00 08 31 02 00 04 04 01 30 0D")  # p37: 4 in, 4 out, 1 thermometer
MANUF_REQ_FA = h("2A 61 00 05 FE 02 FA 75 0D")  # p37
MANUF_RESP_FA = h("2A 61 00 0D 35 02 00 00 C7 00 65 20 05 09 23 B3 0D")  # p37: type 199 item 101
INPUT_NAME_REQ_3B = h("2A 61 00 06 31 02 3B 01 FF 0D")  # p39
INPUT_NAME_RESP_3B = h(
    "2A 61 00 1A 31 02 00 30 4B 6F 74 65 6C 6E 61 00 00 00 00 00 00 00 00 00 00 00 00 00 29 0D"
)  # p39: 21 bytes, text "0Kotelna" then NUL padding
RUNTIME_REQ_F1 = h("2A 61 00 06 FE 02 F1 31 4C 0D")  # p40
RUNTIME_RESP_F1 = h("2A 61 00 0A 31 02 00 12 00 00 00 DD 48 0D")  # p40: status 0x12 runtime 221 s

NOTIF_ONE_WRITE_REQ_15 = h("2A 61 00 06 31 02 15 01 25 0D")  # p19: enable single-input notifications
NOTIF_ONE_READ_REQ_16 = h("2A 61 00 05 31 02 16 26 0D")  # p19
NOTIF_ONE_READ_RESP_16 = h("2A 61 00 06 31 02 00 00 3B 0D")  # p19: disabled
