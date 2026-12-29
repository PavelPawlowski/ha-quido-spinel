"""Minimal real-Home-Assistant-core harness.

``pytest-homeassistant-custom-component`` has no release for HA 2026.11, so this builds a real
``HomeAssistant`` instance (real registries, Store, config entries, entity platforms) from
public core APIs only.  Network access is loopback to the simulator; nothing else is touched.
"""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.quido_spinel.const import DOMAIN


async def make_hass(config_dir: str) -> HomeAssistant:
    hass = HomeAssistant(config_dir)
    hass.config.skip_pip = True
    hass.config.config_dir = config_dir
    hass.config.language = "en"
    loader.async_setup(hass)
    hass.config_entries = config_entries.ConfigEntries(hass, {})
    await bootstrap.async_load_base_functionality(hass)
    hass.set_state(CoreState.running)
    assert await async_setup_component(hass, "homeassistant", {})
    for domain in ("device_automation",):
        assert await async_setup_component(hass, domain, {})
    return hass


def make_entry(fingerprint: str, host: str, port: int, counts: tuple[int, int, int], options: dict[str, Any] | None = None, address: int = 0x31, model: str | None = "Quido ETH", logical_id: str | None = None, extra_data: dict[str, Any] | None = None):
    extra = {"logical_id": logical_id} if logical_id else {}
    extra.update(extra_data or {})
    return config_entries.ConfigEntry(
        data={
            **extra,
            "host": host,
            "port": port,
            "address": address,
            "fingerprint": fingerprint,
            "counts": list(counts),
            "model": model,
            "sw_version": 7,
            "hw_version": 2,
        },
        discovery_keys={},
        domain=DOMAIN,
        minor_version=1,
        options=options or {},
        source="user",
        subentries_data=None,
        title="Quido",
        unique_id=fingerprint,
        version=1,
    )


async def setup_entry(hass: HomeAssistant, entry) -> bool:
    await add_entry(hass, entry)
    return entry.state is config_entries.ConfigEntryState.LOADED


async def add_entry(hass: HomeAssistant, entry) -> None:
    """HA schedules the setup itself when an entry is added to a running instance."""
    await hass.config_entries.async_add(entry)
    await hass.async_block_till_done(wait_background_tasks=True)


async def wait_for(cond, timeout: float = 3.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not reached")
        await asyncio.sleep(0.01)


def bind_repair_flow(flow, hass, issue_id: str) -> None:
    """Bind a directly created repairs flow like the flow manager does (HA 2026.12 forbids setting ``issue_id``)."""
    flow.hass, flow.handler = hass, DOMAIN
    flow.context = {"issue_id": issue_id}
