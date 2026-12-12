"""Controlled input-notification management (docs/architecture-v5-approved-delta-0.1.1.md §3–§5).

Pure device-protocol logic over an injected ``request`` callable; no Home Assistant imports.

* ``preserve`` (the default) only ever READS 0x11/0x16: zero 0x10/0x15 writes, also on errors and retries.
* ``automatic`` (explicit opt-in) may write only 0x10/0x15, always after fresh reads, preferring the
  single-input mode, never creating "both on", verifying every result by readback, and without any rollback
  or blind resend of a failed write.
* Whole and single modes are independent commands. Only a verified ACK02 with a clean error schema means
  "unknown instruction"; every other failure is *unverified*, never a reason for the whole-mode fallback.
* The exact mask a *disabled* whole mode reads back as is not documented: it is never assumed to be zero and
  the old mask is never reused; after the disable is verified the desired mask is written explicitly.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any

from .protocol import messages as msg
from .protocol.tcp import (
    ConnectionLost,
    DeviceError,
    ForbiddenInstruction,
    InvalidResponse,
    RequestTimeout,
    SendCancelled,
)

PRESERVE = "preserve"
AUTOMATIC = "automatic"
POLICIES = (PRESERVE, AUTOMATIC)

_IO_ERRORS = (DeviceError, RequestTimeout, ConnectionLost, ForbiddenInstruction, SendCancelled, InvalidResponse, msg.MessageError)

Requester = Callable[[msg.Request, bool], Awaitable[Any]]  # (request, notification_write) -> parsed result


@dataclass(frozen=True)
class NotifStatus:
    policy: str = PRESERVE
    single: str = "unknown"  # on | off | unsupported | unknown
    whole: str = "unknown"  # off | on97 | on66 | unknown
    whole_mask: tuple[bool, ...] | None = None
    n_inputs: int = 0
    error: str | None = None  # read_failed | write_failed | verify_mismatch | no_coverage_possible
    read_required: bool = False  # a write failed/was uncertain: fresh reads decide, never a guess
    delivery_observed: bool = False  # a validated live notification arrived in the current epoch
    generation: int = 0
    writes: int = 0  # 0x10/0x15 writes attempted by this manager (diagnostics)

    @property
    def configured_inputs(self) -> frozenset[int]:
        """Inputs for which format-97 event delivery is *configured* (not proof of delivery)."""
        covered: set[int] = set()
        if self.single == "on":
            covered |= set(range(1, self.n_inputs + 1))
        if self.whole == "on97" and self.whole_mask is not None:
            covered |= {i + 1 for i, m in enumerate(self.whole_mask) if m}
        return frozenset(covered)

    @property
    def verified(self) -> bool:
        return self.error is None and self.single != "unknown" and self.whole != "unknown"


@dataclass
class NotificationManager:
    request: Requester
    n_inputs: int
    begin_mutation: Callable[[], None]  # synchronous: cancel gestures + advance generation before the first write
    firmware_key: str = ""  # checked identity + reported firmware, for the verified-ACK02 cache
    unsupported_cache: set[str] = field(default_factory=set)
    status: NotifStatus = field(default_factory=NotifStatus)

    # ------------------------------------------------------------------ reads

    async def _read_single(self) -> str:
        if self.firmware_key in self.unsupported_cache:
            return "unsupported"
        try:
            on = await self.request(msg.read_single_notification_config(), False)
        except DeviceError as err:
            if err.unsupported:  # verified ACK02, clean error schema
                if self.firmware_key:
                    self.unsupported_cache.add(self.firmware_key)
                return "unsupported"
            return "unknown"
        except _IO_ERRORS:
            return "unknown"
        return "on" if on else "off"

    async def _read_whole(self) -> tuple[str, tuple[bool, ...] | None]:
        try:
            cfg = await self.request(msg.read_notification_config(self.n_inputs), False)
        except _IO_ERRORS:
            return "unknown", None
        if cfg.enabled and cfg.format97 and cfg.mask is None:
            return "unknown", None  # enabled but coverage not reported: never a verified configuration, no writes
        if not cfg.enabled:
            return "off", cfg.mask
        return ("on97" if cfg.format97 else "on66"), cfg.mask

    async def read_state(self, policy: str = PRESERVE) -> NotifStatus:
        """Read-only discovery of both modes (never writes, any policy)."""
        single = await self._read_single()
        whole, mask = await self._read_whole()
        error = "read_failed" if "unknown" in (single, whole) else None
        self.status = replace(
            self.status, policy=policy, single=single, whole=whole, whole_mask=mask, n_inputs=self.n_inputs, error=error
        )
        return self.status

    # ------------------------------------------------------------------ writes

    async def _write(self, req: msg.Request) -> str | None:
        self.status = replace(self.status, writes=self.status.writes + 1)
        try:
            await self.request(req, True)
        except DeviceError as err:
            return "unsupported" if err.unsupported else "write_failed"
        except _IO_ERRORS:
            return "write_failed"
        return None

    def _fail(self, code: str, *, read_required: bool = True) -> NotifStatus:
        self.status = replace(self.status, error=code, read_required=read_required)
        return self.status

    async def reconcile(self) -> NotifStatus:
        """Automatic policy: reach the intended exclusive notification mode, verified by readback."""
        if self.n_inputs < 1:
            self.status = replace(self.status, policy=AUTOMATIC, error=None, read_required=False)
            return self.status  # no inputs: not applicable, nothing to write
        st = await self.read_state(AUTOMATIC)
        if st.error:
            return self._fail("read_failed", read_required=False)  # incomplete discovery: no writes
        mask = tuple([True] * self.n_inputs)
        want_whole = st.single == "unsupported"
        if not want_whole:
            return await self._ensure_single()
        return await self._ensure_whole(mask)

    def _single_done(self, st: NotifStatus) -> bool:
        return st.single == "on" and st.whole == "off"

    def _whole_done(self, st: NotifStatus, mask: tuple[bool, ...]) -> bool:
        return st.whole == "on97" and st.whole_mask == mask and st.single in ("off", "unsupported")

    async def _ensure_single(self) -> NotifStatus:
        st = self.status
        if self._single_done(st):
            self.status = replace(st, error=None, read_required=False)
            return self.status
        self.begin_mutation()
        if st.whole != "off":  # a whole mode that is on (any format/mask): off first, verified
            if await self._write(msg.write_notification_all(False)):
                return self._fail("write_failed")
            st = await self.read_state(AUTOMATIC)
            if st.error:  # a complete successful discovery is required before ANY next configuration write
                return self._fail("read_failed")
            if st.whole != "off":
                return self._fail("verify_mismatch")
        if st.single != "on":
            outcome = await self._write(msg.write_notification_single(True))
            if outcome == "unsupported":
                st = await self.read_state(AUTOMATIC)  # fresh reads before any fallback
                if st.error:
                    return self._fail("read_failed")
                if st.single != "off":
                    return self._fail("verify_mismatch")  # single may still be on: never create both-on
                if self.firmware_key:
                    self.unsupported_cache.add(self.firmware_key)
                self.status = replace(self.status, single="unsupported")
                return await self._ensure_whole(tuple([True] * self.n_inputs))
            if outcome:
                return self._fail("write_failed")
        st = await self.read_state(AUTOMATIC)
        if st.error:
            return self._fail("read_failed")
        if not self._single_done(st):
            return self._fail("verify_mismatch")
        self.status = replace(st, error=None, read_required=False)
        return self.status

    async def _ensure_whole(self, mask: tuple[bool, ...]) -> NotifStatus:
        st = self.status
        if self._whole_done(st, mask):
            self.status = replace(st, error=None, read_required=False)
            return self.status
        self.begin_mutation()
        if st.whole != "off":  # wrong mask/format: switch off and confirm; the old mask is invalid afterwards
            if await self._write(msg.write_notification_all(False)):
                return self._fail("write_failed")
            st = await self.read_state(AUTOMATIC)
            if st.error:
                return self._fail("read_failed")
            if st.whole != "off":
                return self._fail("verify_mismatch")
        if await self._write(msg.write_notification_all(True, mask)):
            return self._fail("write_failed")
        st = await self.read_state(AUTOMATIC)
        if st.error:
            return self._fail("read_failed")
        if not self._whole_done(st, mask):
            return self._fail("verify_mismatch")
        self.status = replace(st, error=None, read_required=False)
        return self.status

    def satisfied(self, st: NotifStatus) -> bool:
        """Does a fresh readback match the intended exclusive configuration (automatic policy)?"""
        if st.single == "unsupported":
            return self._whole_done(st, tuple([True] * self.n_inputs))
        if st.single in ("on", "off"):
            return self._single_done(st)
        return False

    async def verify(self, policy: str) -> NotifStatus:
        """Read-only periodic/explicit verification. A failed write stays an explicit error until a fresh
        read shows the intended state (no write, no guessed recovery)."""
        prev = self.status
        st = await self.read_state(policy)
        if policy == AUTOMATIC and prev.read_required and st.error is None:
            if self.satisfied(st):
                self.status = replace(st, error=None, read_required=False)
            else:
                self.status = replace(st, error=prev.error, read_required=True)
        return self.status

    def note_delivery(self) -> None:
        if not self.status.delivery_observed:
            self.status = replace(self.status, delivery_observed=True)


