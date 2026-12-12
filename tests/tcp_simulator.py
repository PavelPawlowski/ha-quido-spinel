"""Loopback-only Quido Spinel format 97 simulator for tests.

Deliberately independent from ``custom_components.quido_spinel.protocol``: it carries its
own checksum/frame builder and request parser so the client codec is not tested against
itself.  It binds 127.0.0.1 only and never touches a real device.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field


def sim_sum(body: bytes) -> int:
    return 0xFF - (sum(body) % 256)


def sim_frame(address: int, sig: int, code: int, data: bytes = b"") -> bytes:
    num = 5 + len(data)
    body = bytes([0x2A, 0x61, num >> 8, num & 255, address, sig, code]) + data
    return body + bytes([sim_sum(body), 0x0D])


def sim_bits(states: list[bool]) -> bytes:
    n = (len(states) + 7) // 8
    out = bytearray(n)
    for i, s in enumerate(states):
        if s:
            out[n - 1 - i // 8] |= 1 << (i % 8)
    return bytes(out)


@dataclass
class SimState:
    address: int = 0x31
    product: int = 254
    item: int = 4242
    inputs: list[bool] = field(default_factory=lambda: [False] * 8)
    outputs: list[bool] = field(default_factory=lambda: [False] * 8)
    pulse_remaining: dict[int, int] = field(default_factory=dict)
    counters: list[int] = field(default_factory=lambda: [0] * 8)
    counter_bits: int = 16
    counter_modes: list[int] = field(default_factory=lambda: [3] * 8)
    thermometers: int = 0
    temp_tenths: dict[int, int] = field(default_factory=dict)
    temp_status: dict[int, int] = field(default_factory=dict)
    temp_unit: int = 0
    uptime: int = 100
    names_in: dict[int, bytes] = field(default_factory=dict)
    names_out: dict[int, bytes] = field(default_factory=dict)
    # text t-field must agree with `thermometers` (default 0): a present t that disagrees with getio is rejected
    string: str = "Quido ETH 8/8; v0254.02.07; f66 97; t0"
    notif_enabled: int = 0x61
    notif_mask: list[bool] | None = None
    unsupported: set[int] = field(default_factory=set)  # instruction codes answered ACK 2
    # the two forms of 0xF3 are independently controllable: "ok" | "ack<N>" (e.g. ack2 = invalid instruction, ack1/ack3/ack4 = other errors) | "silent" (no response)
    f3_getio_mode: str = "ok"  # 0xF3 with data 0x01 (machine-readable counts)
    f3_text_mode: str = "ok"  # 0xF3 without data (name/version text)
    single_supported: bool = False  # firmware knows 0x15/0x16
    reset_counter_on_mode_write: bool = True  # hostile default: a mode change may zero that counter
    single_enabled: bool = False
    # the manual does not say what a disabled whole-mode mask reads back as: be hostile, never zero
    disabled_mask_pattern: str = "ones"


class QuidoSim:
    def __init__(self, state: SimState | None = None):
        self.state = state or SimState()
        self.requests: list[tuple[int, int, bytes]] = []  # (inst, sig, data)
        self.writes: list[tuple[int, bytes]] = []
        self.server: asyncio.AbstractServer | None = None
        self.writers: list[asyncio.StreamWriter] = []
        self.port = 0
        self.in_flight = 0
        self.max_in_flight = 0
        self.drop_next = 0  # swallow N responses
        self.corrupt_next = 0  # flip checksum in N responses
        self.delay = 0.0
        self.foreign_address_next = 0
        self.response_override: dict[int, bytes] = {}  # inst -> raw data to answer with
        self._tasks: set[asyncio.Task] = set()
        self.error_replies: dict[int, tuple[int, bytes]] = {}  # inst -> (ACK, data) for a scripted error response
        self.notif_writes: list[tuple[int, bytes]] = []  # 0x10/0x15 only (never mixed with output writes)
        self.counter_writes: list[tuple[int, bytes]] = []  # 0x6A only
        self.write_addrs: list[int] = []  # ADR byte of every state-changing request (output/notification)

    async def start(self) -> QuidoSim:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def stop(self):
        for t in list(self._tasks):
            t.cancel()
        for w in list(self.writers):
            w.close()
        if self.server:
            self.server.close()
            await self.server.wait_closed()

    # ---- fault / event injection
    async def send_raw(self, raw: bytes):
        for w in self.writers:
            w.write(raw)
            await w.drain()

    async def notify_all(self):
        await self.send_raw(sim_frame(self.state.address, 0x02, 0x0D, sim_bits(self.state.inputs)))

    async def notify_single(self, index: int, value: bool):
        self.state.inputs[index - 1] = value
        await self.send_raw(sim_frame(self.state.address, 0x03, 0x0C, bytes([index, int(value)])))

    async def deliver(self, index: int, value: bool) -> bool:
        """Change an input and push a notification ONLY if the device is configured to send one (faithful)."""
        st = self.state
        st.inputs[index - 1] = value
        if st.single_supported and st.single_enabled:
            await self.send_raw(sim_frame(st.address, 0x03, 0x0C, bytes([index, int(value)])))
            return True
        if st.notif_enabled == 0x61 and (st.notif_mask or [True] * len(st.inputs))[index - 1]:
            await self.send_raw(sim_frame(st.address, 0x02, 0x0D, sim_bits(st.inputs)))
            return True
        return False

    async def drop_connection(self):
        for w in list(self.writers):
            w.close()

    # ---- server side
    async def _client(self, reader, writer):
        self.writers.append(writer)
        buf = bytearray()
        try:
            while data := await reader.read(4096):
                buf += data
                while len(buf) >= 4:
                    total = 4 + ((buf[2] << 8) | buf[3])
                    if len(buf) < total:
                        break
                    raw = bytes(buf[:total])
                    del buf[:total]
                    if raw[-2] != sim_sum(raw[:-2]):
                        continue  # a real Quido silently ignores a bad checksum
                    task = asyncio.create_task(self._handle(writer, raw))
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            if writer in self.writers:
                self.writers.remove(writer)
            writer.close()

    async def _handle(self, writer, raw: bytes):
        addr, sig, inst, data = raw[4], raw[5], raw[6], raw[7:-2]
        if addr not in (self.state.address, 0xFE):
            return
        self.requests.append((inst, sig, data))
        if inst in (0x20, 0x23, 0x10, 0x15, 0x6A):
            self.write_addrs.append(addr)
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            if inst == 0xF3:
                mode = self.state.f3_getio_mode if data == b"\x01" else self.state.f3_text_mode
                if mode == "silent":
                    return
            ack, out = self._execute(inst, data)
            if self.drop_next:
                self.drop_next -= 1
                return
            frame = sim_frame(self.state.address, sig, ack, out)
            if self.foreign_address_next:
                self.foreign_address_next -= 1
                frame = sim_frame(self.state.address ^ 0x01, sig, ack, out)
            if self.corrupt_next:
                self.corrupt_next -= 1
                frame = frame[:-2] + bytes([(frame[-2] + 1) % 256, 0x0D])
            writer.write(frame)
            await writer.drain()
        except (ConnectionError, RuntimeError):
            pass
        finally:
            self.in_flight -= 1

    def _execute(self, inst: int, d: bytes) -> tuple[int, bytes]:
        s = self.state
        if inst in self.error_replies:
            return self.error_replies[inst]
        if inst in s.unsupported:
            return 2, b""
        if inst == 0xF3:
            mode = s.f3_getio_mode if d == b"\x01" else s.f3_text_mode
            if mode.startswith("ack"):
                return int(mode[3:]), b""
        if inst in self.response_override:
            return 0, self.response_override[inst]
        if inst == 0x31:
            return 0, sim_bits(s.inputs)
        if inst == 0x30:
            return 0, sim_bits(s.outputs)
        if inst == 0x11:
            mask = s.notif_mask or [True] * len(s.inputs)
            return 0, bytes([s.notif_enabled]) + sim_bits(mask)
        if inst == 0x16:
            return (0, bytes([int(s.single_enabled)])) if s.single_supported else (2, b"")
        if inst == 0x15:
            if not s.single_supported:
                return 2, b""
            if len(d) != 1 or d[0] not in (0, 1):
                return 3, b""
            self.notif_writes.append((inst, d))
            s.single_enabled = bool(d[0])
            return 0, b""
        if inst == 0x10:
            if not d or d[0] not in (0, 1):
                return 3, b""
            self.notif_writes.append((inst, d))
            if d[0] == 0:
                s.notif_enabled = 0
                n = len(s.inputs)
                s.notif_mask = [True] * n if s.disabled_mask_pattern == "ones" else [i % 2 == 0 for i in range(n)]
                return 0, b""
            if s.notif_enabled:  # manual: notifications must first be switched off before enabling / changing the mask
                return 4, b""
            nbytes = (len(s.inputs) + 7) // 8
            if len(d) not in (1, 1 + nbytes):
                return 3, b""
            if len(d) > 1:
                bits = d[1:]
                mask = [bool(bits[nbytes - 1 - i // 8] >> (i % 8) & 1) for i in range(len(s.inputs))]
            else:
                mask = [True] * len(s.inputs)
            s.notif_enabled, s.notif_mask = 0x61, mask
            return 0, b""
        if inst == 0xF3:
            if d == b"\x01":
                return 0, bytes([len(s.inputs), len(s.outputs), s.thermometers])
            return 0, s.string.encode()
        if inst == 0xFA:
            return 0, s.product.to_bytes(2, "big") + s.item.to_bytes(2, "big") + bytes.fromhex("20050923")
        if inst == 0xF1:
            return 0, bytes([0]) + s.uptime.to_bytes(4, "big")
        if inst == 0x20:
            self.writes.append((inst, d))
            n = d[0] & 0x7F
            if not 1 <= n <= len(s.outputs):
                return 3, b""
            s.outputs[n - 1] = bool(d[0] & 0x80)
            return 0, b""
        if inst == 0x23:
            self.writes.append((inst, d))
            n = d[1] & 0x7F
            if not 1 <= n <= len(s.outputs):
                return 3, b""
            s.outputs[n - 1] = bool(d[1] & 0x80)
            s.pulse_remaining[n] = d[0]
            return 0, b""
        if inst == 0x33:
            outs = range(1, len(s.outputs) + 1) if d == b"\x00" else [d[0]]
            body = b"".join(
                bytes([(0x80 if s.outputs[o - 1] else 0) | o, s.pulse_remaining.get(o, 0)]) for o in outs
            )
            return 0, body
        if inst == 0x60:
            w = s.counter_bits // 8
            n = min(len(s.inputs), 60)
            if d in (b"", b"\x00"):
                picks = list(range(n))  # all counters, IN1 first
            else:  # manual p.20: CXnnnnnn per requested counter, values in request order (C bit ignored by this sim)
                if any((b & 0x3F) == 0 or (b & 0x3F) > n for b in d):
                    return 3, b""
                picks = [(b & 0x3F) - 1 for b in d]
            return 0, bytes([s.counter_bits]) + b"".join(
                (s.counters[i] % (1 << s.counter_bits)).to_bytes(w, "big") for i in picks
            )
        if inst == 0x6A:
            if len(d) != 1:
                return 3, b""
            bits, ch = d[0] >> 6, d[0] & 0x3F
            if bits == 0 or not 1 <= ch <= min(len(s.inputs), 60):  # the simulator refuses selector 0 / out of range
                return 3, b""
            self.counter_writes.append((inst, d))
            s.counter_modes[ch - 1] = bits
            if s.reset_counter_on_mode_write:
                s.counters[ch - 1] = 0
            return 0, b""
        if inst == 0x6B:
            return 0, bytes(((s.counter_modes[i - 1] << 6) | i) for i in d)
        if inst == 0x58:
            ids = range(1, s.thermometers + 1) if d == b"\x00" else list(d)
            body = b""
            for i in ids:
                body += (
                    bytes([i, s.temp_status.get(i, 0x80)])
                    + s.temp_tenths.get(i, 0).to_bytes(2, "big", signed=True)
                    + bytes(4)
                    + b" " * 10
                )
            return 0, body
        if inst == 0x51:
            i = d[0]
            if s.temp_status.get(i, 0x80) & 0x80 == 0:
                return 5, b""
            return 0, bytes([i]) + s.temp_tenths.get(i, 0).to_bytes(2, "big", signed=True)
        if inst == 0x1D:
            return 0, bytes([1, s.temp_unit])
        if inst in (0x3B, 0x3A):
            table = s.names_in if inst == 0x3B else s.names_out
            raw = table.get(d[0])
            if raw is None:
                return 0, b"\x00" * 21
            return 0, raw.ljust(21, b"\x00")
        return 2, b""
