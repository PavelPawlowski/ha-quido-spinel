"""Sanitized SYNTHETIC protocol examples derived from a hardware observation (NOT from the public manual).

Provenance: during the owner's earlier development a single device was observed, once, answering instruction 0x33
(read pulse state) for one output during a 3 s pulse; this file keeps only the two data payloads, re-encoded here by hand.
No serial number, address, host or frame is kept, and no claim is made about the physical contact or the load.
It is one observation on one device and firmware, never a universal guarantee.

0x33 response data = (output number | 0x80 if the pulse is active, remaining time in 0.5 s ticks) per output.
"""

OUTPUT = 3  # the output number is arbitrary here; the payload bytes below are what matters

# a pulse of 3 s started; asked 1.026 s later: active, 4 ticks (2.0 s) remaining
PULSE_3S_AT_1P026S = bytes.fromhex("83 04")
# asked 3.3 s after the start: no longer active, 0 remaining
PULSE_3S_AT_3P3S = bytes.fromhex("03 00")
