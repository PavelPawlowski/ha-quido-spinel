"""Common behaviour of the native output platforms (one writable entity per physical output)."""

from __future__ import annotations

from typing import Any

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from .const import DOMAIN, KIND_OUTPUT
from .controller import CommandRejected, OutputView, PulseOutcomeUnknown
from .entity import QuidoData, QuidoEntity


def rejected_error(prefix: str, err: CommandRejected) -> HomeAssistantError:
    if isinstance(err, PulseOutcomeUnknown):
        return HomeAssistantError(translation_domain=DOMAIN, translation_key="pulse_unknown")
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=f"{prefix}_{err.reason}",
        translation_placeholders={k: str(v) for k, v in err.placeholders.items()},
    )


class QuidoOutputEntity(QuidoEntity):
    """Reports the hardware readback; the requested target is exposed as attributes only."""

    _attr_name = None

    def __init__(self, data: QuidoData, channel: int) -> None:
        super().__init__(data, KIND_OUTPUT, channel, "control", "outputs")
        self._ch = channel

    @property
    def _view(self) -> OutputView:
        return self._data.runtime.controller.view(self._ch)

    def _snapshot(self):
        v = self._view
        return (v.state, v.desired, v.pending, v.conflict, v.suspended, v.store_blocked, v.needs_bootstrap)

    @property
    def is_on(self) -> bool | None:
        return self._view.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        v = self._view
        return {
            "requested": v.desired,
            "pending": v.pending,
            "conflict": v.conflict,
            "suspended": v.suspended,
            "pending_bootstrap": v.needs_bootstrap,
            "authority": v.authority,
        }

    async def _set(self, on: bool) -> None:
        try:
            await self._data.runtime.controller.command(self._ch, on)
        except CommandRejected as err:
            raise rejected_error("command", err) from err
