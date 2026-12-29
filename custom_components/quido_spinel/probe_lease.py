"""Identity probe that can temporarily free the single-client endpoint held by the entry's own live session.

The Quido in TCP-server mode serves one client at a time. The probe of a config/reconfigure/replacement flow is a
second client, so while the integration's own runtime is connected the probe of the (possibly same) device is
refused. The lease first probes plainly; only when that fails and the entry's own runtime is loaded does it pause
that runtime (closes its socket; writes NOTHING, never touches an output) and probe again. The pause is always
undone: ``release`` (error, cancellation, abandoned flow, timeout) resumes the runtime through its normal
bootstrap, ``discard`` (the entry is about to be reloaded anyway) does not.
"""

from __future__ import annotations

import asyncio
import logging

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

from .config import parse_text_counts
from .runtime import CannotConnect, DeviceRuntime, IdentificationFailed, Identity, probe_device

_BUSY = (CannotConnect, IdentificationFailed)  # what an endpoint that is serving another client looks like

_LOGGER = logging.getLogger(__name__)
RETRY_AFTER_PAUSE = (0.3, 0.6, 1.0)  # the device frees its client slot only after it saw our FIN
LEASE_TIMEOUT_S = 300.0  # an abandoned flow can never keep the integration paused longer than this


class ProbeLease:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        self._paused: DeviceRuntime | None = None
        self._timer = None

    @property
    def paused(self) -> bool:
        return self._paused is not None

    def _own_runtime(self) -> DeviceRuntime | None:
        if self._entry.state is not ConfigEntryState.LOADED:
            return None
        data = getattr(self._entry, "runtime_data", None)
        return data.runtime if data is not None else None

    async def probe(
        self, host: str, port: int, *, pause_when_connected: bool = True, text_counts: bool | None = None
    ) -> Identity:
        # default: the entry's stored choice (replacement wizard); the reconfigure step passes the submitted one
        tc = parse_text_counts(self._entry.data) if text_counts is None else text_counts
        try:
            return await probe_device(host, port, text_counts=tc)
        except _BUSY:
            runtime = self._own_runtime()
            if runtime is None or self._paused is not None and self._paused is not runtime:
                raise
            if runtime.connected and not pause_when_connected:
                raise  # the wizard never disturbs a live, verified connection (its preview must stay side-effect free)
        if self._paused is None:
            self._paused = runtime
            self._timer = self._hass.loop.call_later(LEASE_TIMEOUT_S, self.release)
            await runtime.pause()  # closes the socket only
        last: Exception | None = None
        for delay in (0.0, *RETRY_AFTER_PAUSE):
            if delay:
                await asyncio.sleep(delay)
            try:
                return await probe_device(host, port, text_counts=tc)
            except _BUSY as err:
                last = err
        assert last is not None
        raise last

    def release(self) -> None:
        """Undo the pause (idempotent, synchronous, safe from a cancelled task): the runtime bootstraps again."""
        runtime, self._paused = self._paused, None
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if runtime is None:
            return
        data = getattr(self._entry, "runtime_data", None)
        if self._entry.state is ConfigEntryState.LOADED and data is not None and data.runtime is runtime:
            self._hass.async_create_task(runtime.resume())  # eager task would run inline: keep it a plain task

    def discard(self) -> None:
        """The entry is reloaded next: the paused runtime is simply unloaded with it."""
        self._paused = None
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
