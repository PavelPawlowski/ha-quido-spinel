"""Repairs issues derived from runtime/controller state (idempotent sync)."""

from __future__ import annotations

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN
from .entity import QuidoData


def _id(entry_id: str, key: str) -> str:
    return f"{key}_{entry_id}"


def sync_issues(hass: HomeAssistant, entry, data: QuidoData) -> None:
    """Create/clear Repairs issues. Fixable ones only offer explicit user actions; which of them may write is stated in repairs.py."""
    wanted: dict[str, dict] = {}
    rt = data.runtime
    st = rt.state
    if st.fatal:
        wanted[_id(entry.entry_id, st.fatal)] = {"key": st.fatal, "fix": False, "severity": ir.IssueSeverity.ERROR}
    if data.storage.problem:
        wanted[_id(entry.entry_id, "store_problem")] = {
            "key": "store_problem",
            "fix": False,
            "severity": ir.IssueSeverity.ERROR,
            "ph": {"problem": data.storage.problem},
        }
    if st.ready and data.counts[0] >= 1 and not st.notif.configured_inputs and st.notif.error is None:
        wanted[_id(entry.entry_id, "poll_only")] = {"key": "poll_only", "fix": False, "severity": ir.IssueSeverity.WARNING}
    if st.ready and st.notif.error is not None and st.notif.policy == "automatic":
        wanted[_id(entry.entry_id, "notification_config")] = {
            "key": "notification_config",
            "fix": True,
            "data": {"kind": "notification", "channel": 0},
            "ph": {"error": st.notif.error},
            "severity": ir.IssueSeverity.WARNING,
        }
    for ch in sorted(data.adapter_broken):
        wanted[_id(entry.entry_id, f"event_adapter_{ch}")] = {
            "key": "event_adapter",
            "fix": False,
            "ph": {"channel": str(ch), "ha_version": HA_VERSION},
            "severity": ir.IssueSeverity.ERROR,
        }
    for issue in rt.startup_issues:
        wanted[_id(entry.entry_id, f"suspended_{issue.channel}")] = {
            "key": "suspended",
            "fix": True,
            "data": {"kind": "suspended", "channel": issue.channel},
            "ph": {"channel": str(issue.channel), "reason": issue.reason},
            "severity": ir.IssueSeverity.ERROR,
        }
    for ch, rec in data.storage.doc.outputs.items():
        if rec.conflict:
            wanted[_id(entry.entry_id, f"conflict_{ch}")] = {
                "key": "conflict",
                "fix": True,
                "data": {"kind": "conflict", "channel": ch},
                "ph": {"channel": str(ch)},
                "severity": ir.IssueSeverity.WARNING,
            }
    for ch in rt.controller.repair_channels():  # a pulse being sent or watched is a normal wait, not a Repair
            wanted[_id(entry.entry_id, f"pulse_guard_{ch}")] = {
                "key": "pulse_guard",
                "fix": True,
                "data": {"kind": "pulse_guard", "channel": ch},
                "ph": {"channel": str(ch)},
                "severity": ir.IssueSeverity.WARNING,
            }
    for ch, view in st.counters.items():
        if view.managed and view.edge_error not in (None, "read_failed"):
            wanted[_id(entry.entry_id, f"counter_edge_{ch}")] = {
                "key": "counter_edge",
                "fix": True,
                "data": {"kind": "counter_edge", "channel": ch},
                "ph": {"channel": str(ch), "error": view.edge_error},
                "severity": ir.IssueSeverity.WARNING,
            }
        if view.quality == "corrupt":
            wanted[_id(entry.entry_id, f"counter_corrupt_{ch}")] = {
                "key": "counter_corrupt",
                "fix": False,
                "ph": {"channel": str(ch)},
                "severity": ir.IssueSeverity.ERROR,
            }
        if view.quality == "off":
            wanted[_id(entry.entry_id, f"counter_off_{ch}")] = {
                "key": "counter_off",
                "fix": False,
                "ph": {"channel": str(ch)},
                "severity": ir.IssueSeverity.WARNING,
            }
    signature = tuple(sorted((k, v['key'], str(v.get('ph'))) for k, v in wanted.items()))
    if signature == data.issue_signature:
        return  # nothing changed: the runtime publishes on every notification
    data.issue_signature = signature
    reg = ir.async_get(hass)
    prefix_keys = ("conflict_", "pulse_guard_", "suspended_", "counter_off_", "counter_corrupt_", "counter_edge_", "event_adapter_", "poll_only", "notification_config", "store_problem", "identity_mismatch", "capabilities_changed", "unsupported_device")
    for (domain, issue_id), _ in list(reg.issues.items()):
        if domain == DOMAIN and issue_id.endswith(entry.entry_id) and issue_id not in wanted:
            if issue_id.startswith(prefix_keys):
                ir.async_delete_issue(hass, DOMAIN, issue_id)
    for issue_id, spec in wanted.items():
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=spec["fix"],
            severity=spec["severity"],
            translation_key=spec["key"],
            translation_placeholders=spec.get("ph"),
            data={"entry_id": entry.entry_id, **spec.get("data", {})} if spec["fix"] else None,
        )


def clear_issues(hass: HomeAssistant, entry_id: str) -> None:
    reg = ir.async_get(hass)
    for (domain, issue_id), _ in list(reg.issues.items()):
        if domain == DOMAIN and issue_id.endswith(entry_id):
            ir.async_delete_issue(hass, DOMAIN, issue_id)
