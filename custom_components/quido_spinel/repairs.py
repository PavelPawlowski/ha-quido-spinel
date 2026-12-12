"""Repairs fix flows: explicit, user-confirmed recoveries.

The pulse-guard and suspended-output fixes send nothing to the relays.  An output-conflict retry may
re-send the saved target (0x20).  The notification and counter-edge retries read first and may write
0x10/0x15 or 0x6A only while the current policy is still automatic / managed.
"""

from __future__ import annotations

from typing import Any

from homeassistant import data_entry_flow
from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .controller import CommandRejected
from .output_entity import rejected_error


async def async_create_fix_flow(hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None) -> RepairsFlow:
    return QuidoFixFlow(data or {})


class QuidoFixFlow(RepairsFlow):
    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    async def async_step_init(self, user_input: dict[str, str] | None = None) -> data_entry_flow.FlowResult:
        return await self.async_step_confirm()

    async def async_step_confirm(self, user_input: dict[str, str] | None = None) -> data_entry_flow.FlowResult:
        kind = self._data.get("kind")
        channel = int(self._data.get("channel", 0))
        if user_input is None:
            return self.async_show_form(
                step_id="confirm", description_placeholders={"channel": str(channel)}
            )
        entry = self.hass.config_entries.async_get_entry(self._data.get("entry_id", ""))
        if entry is None or not hasattr(entry, "runtime_data") or entry.runtime_data is None:
            return self.async_abort(reason="entry_not_loaded")
        ctrl = entry.runtime_data.runtime.controller
        try:
            if kind == "conflict":
                await ctrl.retry_conflict(channel)
            elif kind == "pulse_guard":
                await ctrl.clear_guard_manual(channel)
            elif kind == "counter_edge":
                # fresh reads first; one bounded write only if the CURRENT confirmed intent is still managed
                await entry.runtime_data.runtime.retry_counter_edge(channel)
            elif kind == "notification":
                # fresh read first; writes only if the CURRENT policy is still automatic (a stale repair after
                # switching to preserve is read-only)
                await entry.runtime_data.runtime.retry_notifications()
            elif kind == "suspended":
                await ctrl.set_suspended(channel, False)
            else:
                return self.async_abort(reason="unknown_issue")
        except CommandRejected as err:
            raise rejected_error("command", err) from err
        except HomeAssistantError:
            raise
        entry.runtime_data.runtime.startup_issues = [
            i for i in entry.runtime_data.runtime.startup_issues if not (kind == "suspended" and i.channel == channel)
        ]
        from .issues import sync_issues

        sync_issues(self.hass, entry, entry.runtime_data)
        if kind == "notification":
            # success only once the CURRENT policy is verified; otherwise keep the form (and the issue) and say why
            error = entry.runtime_data.runtime.state.notif.error
            if error is not None:
                return self.async_show_form(
                    step_id="confirm",
                    errors={"base": "still_failing"},
                    description_placeholders={"channel": str(channel), "error": error},
                )
        return self.async_create_entry(data={})
