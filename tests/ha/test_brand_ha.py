"""Brand images as real Home Assistant core resolves them from the integration's ``brand/`` folder.

This exercises the core loader (``Integration.has_branding``) and the core brands view code that serves
``/api/brands/integration/quido_spinel/<image>`` for custom integrations, in-process; no frontend, browser or
network is involved. What the frontend then draws on the integration card, the parent device and the child
devices is NOT covered here (see the evidence report: manual acceptance on a running UI is pending).
"""

from pathlib import Path

import pytest
from homeassistant.components.brands import BrandsIntegrationView
from homeassistant.components.brands.const import ALLOWED_IMAGES
from homeassistant.loader import async_get_custom_components

BRAND = Path(__file__).resolve().parents[2] / "custom_components" / "quido_spinel" / "brand"


async def _integration(hass):
    return (await async_get_custom_components(hass))["quido_spinel"]


async def test_core_loader_sees_the_brand_folder_of_the_integration(hass):
    integration = await _integration(hass)
    assert integration.has_branding is True
    assert Path(integration.file_path) / "brand" == BRAND


@pytest.mark.parametrize("image", ["icon.png", "icon@2x.png", "logo.png", "logo@2x.png"])
async def test_core_serves_the_exact_shipped_files(hass, image):
    assert image in ALLOWED_IMAGES
    resp = await BrandsIntegrationView(hass)._serve_from_custom_integration("quido_spinel", image)
    assert resp is not None and resp.body == (BRAND / image).read_bytes()
    assert resp.content_type == "image/png"


@pytest.mark.parametrize("image,served", [("dark_icon.png", "icon.png"), ("dark_logo.png", "logo.png"), ("dark_icon@2x.png", "icon@2x.png"), ("dark_logo@2x.png", "logo@2x.png")])
async def test_dark_variants_fall_back_to_the_light_files(hass, image, served):
    resp = await BrandsIntegrationView(hass)._serve_from_custom_integration("quido_spinel", image)
    assert resp is not None and resp.body == (BRAND / served).read_bytes()


async def test_parent_and_child_devices_belong_to_the_branded_integration_entry(hass, sim):
    """The frontend derives a device's brand from the integration domain of its config entry (not asserted here:
    the drawing itself). This only pins the registry facts that lookup starts from; nothing about identity changes."""
    from homeassistant.helpers import device_registry as dr

    from tests.ha.test_entities import child, load

    opts = {"inputs": {"2": {"profile": "gestures", "max_clicks": 3, "hold_ms": 250, "gap_ms": 200}}}
    entry = await load(hass, sim, opts)
    integration = await _integration(hass)
    assert integration.has_branding and entry.domain == integration.domain == "quido_spinel"
    parents = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(parents) == 1 and parents[0].config_entry_id == entry.entry_id
    for kind, idx in (("input", 2), ("output", 1)):
        c = child(hass, entry, kind, idx)
        assert c.config_entry_id == entry.entry_id and c.parent_device_id == parents[0].id
