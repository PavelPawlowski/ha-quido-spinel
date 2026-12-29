"""Redacted diagnostics: no address, hostname, serial or raw payloads."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

REDACT = {"host", "port", "address", "fingerprint", "logical_id", "serial", "product", "item", "unique_id", "title"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry) -> dict[str, Any]:
    data = entry.runtime_data
    rt = data.runtime
    st = rt.state
    ident = st.identity
    return {
        "firmware": {"hw": getattr(ident, "hw_version", None), "sw": getattr(ident, "sw_version", None)},
        "model": getattr(ident, "model", None),
        "capabilities": {
            "inputs": data.counts[0],
            "outputs": data.counts[1],
            "thermometers": data.counts[2],
        },
        # where the channel counts come from (newest successful identity read: getio | identification_text | unknown; not a statement about the hardware)
        "channel_counts_source": rt.counts_source or "unknown",
        "poll_interval": rt.cfg.poll_interval,
        "counter_poll_interval": rt.cfg.counter_poll_interval,
        "notifications": {
            "policy": st.notif.policy,
            "single": st.notif.single,
            "whole": st.notif.whole,
            "configured_inputs": len(st.notif.configured_inputs),
            "verified": st.notif.verified,
            "error": st.notif.error,
            "read_required": st.notif.read_required,
            "delivery_observed": st.notif.delivery_observed,
            "generation": st.notif.generation,
            "writes": st.notif.writes,
            # validated live notifications actually received (independent of the configuration readback above)
            "live_received": rt.stats.notifications,
        },
        "ready": st.ready,
        "fatal": st.fatal,
        "groups": {k: {"available": g.available, "failures": g.failures} for k, g in st.groups.items()},
        "stats": {
            "bootstraps": rt.stats.bootstraps,
            "cycles": rt.stats.cycles,
            "followups": rt.stats.followups,
            "notifications": rt.stats.notifications,
            "counter_saves": rt.stats.counter_saves,
            "counter_save_skips": rt.stats.counter_save_skips,
            "frames_valid": rt._conn.stats.valid_frames,
            "frames_invalid": rt._conn.stats.invalid_frames,
            "timeouts": rt._conn.stats.timeouts,
            "stale_frames": rt._conn.stats.stale_frames,
        },
        "counters": {
            str(ch): {
                "managed": v.managed,
                "edge": v.edge,
                "error": v.edge_error,
                "pending": v.pending,
                # rolling-rate estimator state (phase none|warmup|ok|recovering, lifetime overflow count, lock)
                "rate": dict(zip(("window_s", "phase", "overflows", "recovering"), v.rate_info)) or None,
            }
            for ch, v in st.counters.items()
        },
        "profile_boundary_unsaved": sorted(data.runtime._boundary_unsaved),
        "store_problem": data.storage.problem,
        "outputs": {
            str(ch): {
                "type": c.type,
                "authority": c.authority,
                "mode_epoch": c.mode_epoch,
                "requested": rt.controller.view(ch).desired,
                "readback": rt.controller.view(ch).state,
                "pending": rt.controller.view(ch).pending,
                "conflict": rt.controller.view(ch).conflict,
                "guard": rt.controller.view(ch).guard_state,
            }
            for ch, c in data.outputs.items()
        },
        "inputs": {
            str(ch): {"profile": c.profile, "invert": c.invert, "counter": st.counters[ch].quality if ch in st.counters else None}
            for ch, c in data.inputs.items()
        },
    }
