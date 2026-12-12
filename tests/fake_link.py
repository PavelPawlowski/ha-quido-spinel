"""Fake DeviceLink for controller tests (the controller never sees a socket)."""

from __future__ import annotations

import asyncio

from custom_components.quido_spinel.protocol.messages import PulseState
from custom_components.quido_spinel.protocol.tcp import ConnectionLost, DeviceError, RequestTimeout, SendCancelled


class FakeLink:
    def __init__(self, outputs=8):
        self.online = True
        self.epoch = 1  # connection/session generation: like the runtime link, every (re)assignment of identity_ok bumps it
        self.identity_ok = True
        self.outputs = [False] * outputs
        self.calls: list[tuple] = []
        self.set_delay = 0.0
        self.timeout_sets = 0  # next N set_output calls time out (outcome unknown, state still applied)
        self.drop_sets = 0  # next N set_output calls time out and are NOT applied
        self.ignore_sets = 0  # next N sets are ACKed but do not change the relay (local logic fights)
        self.read_fail = False
        self.pulse_supported = True
        self.pulse_remaining: dict[int, int] = {}
        self.pulse_timeout = False
        self.start_error = None  # exception raised by start_pulse (0x23) AFTER the bytes were handed over when set
        self.pulse_error = None  # exception raised by read_pulse (0x33) when set
        self.on_set = None  # hook(channel, on)

    @property
    def identity_ok(self):
        return self._identity_ok

    @identity_ok.setter
    def identity_ok(self, value):
        self._identity_ok = value
        self.epoch += 1

    def _need_online(self):
        if not self.online:
            raise ConnectionLost("offline")

    async def set_output(self, channel, on):
        self._need_online()
        self.calls.append(("set", channel, on))
        if self.set_delay:
            await asyncio.sleep(self.set_delay)
        if self.on_set:
            self.on_set(channel, on)
        if self.drop_sets:
            self.drop_sets -= 1
            raise RequestTimeout("dropped")
        if self.ignore_sets:
            self.ignore_sets -= 1
            return
        self.outputs[channel - 1] = on
        if self.timeout_sets:
            self.timeout_sets -= 1
            raise RequestTimeout("late ack")

    async def read_outputs(self):
        self._need_online()
        self.calls.append(("read",))
        if self.read_fail:
            raise RequestTimeout("read")
        return tuple(self.outputs)

    async def start_pulse(self, channel, ticks):
        self._need_online()
        from custom_components.quido_spinel.controller import SEND_GUARD

        guard = SEND_GUARD.get()
        if guard is not None and not guard():  # like the transport: evaluated immediately before the bytes reach the socket
            raise SendCancelled("send precondition no longer holds")
        if guard is not None and hasattr(guard, "mark_written"):
            guard.mark_written()  # like the transport: the bytes are handed to the socket here
        self.calls.append(("pulse", channel, ticks))
        if self.start_error is not None:
            raise self.start_error
        if self.pulse_timeout:
            raise RequestTimeout("pulse ack lost")
        self.outputs[channel - 1] = True
        self.pulse_remaining[channel] = ticks

    async def read_pulse(self, channel):
        self._need_online()
        self.calls.append(("read_pulse", channel))
        if self.pulse_error is not None:
            raise self.pulse_error
        if not self.pulse_supported:
            raise DeviceError(2)
        return PulseState(self.outputs[channel - 1], self.pulse_remaining.get(channel, 0))

    def sets(self):
        return [c for c in self.calls if c[0] in ("set", "pulse")]
