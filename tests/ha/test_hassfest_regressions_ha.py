"""Regression tests for the hassfest findings on PR #15 (undeclared ``file_upload`` use, ``async_setup`` without CONFIG_SCHEMA)."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import custom_components.quido_spinel as integration
from homeassistant.loader import async_get_integration

PKG = Path(integration.__file__).parent


def _manifest() -> dict:
    return json.loads((PKG / "manifest.json").read_text(encoding="utf-8"))


def _imported_components() -> set[str]:
    found: set[str] = set()
    for path in PKG.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                parts = node.module.split(".")
                if parts[:2] == ["homeassistant", "components"] and len(parts) > 2:
                    found.add(parts[2])
    return found


def test_manifest_keys_are_hassfest_ordered():
    keys = list(_manifest())
    assert keys[:2] == ["domain", "name"]
    assert keys[2:] == sorted(keys[2:])


def test_file_upload_declared_as_after_dependency_only():
    """The optional upload must be declared, but never forced: ``dependencies`` would load http + file_upload for every user."""
    manifest = _manifest()
    assert "file_upload" in _imported_components()  # guard: the import this test is about still exists
    assert "file_upload" in manifest.get("after_dependencies", [])
    assert "file_upload" not in manifest.get("dependencies", [])


# Base entity platforms and these two helpers are exempt in hassfest (the baseline hassfest run flagged only file_upload).
_HASSFEST_ALLOWED = {
    "binary_sensor", "button", "event", "fan", "light", "sensor", "siren", "switch", "valve", "device_automation", "repairs",
}


def test_every_imported_core_component_is_declared():
    manifest = _manifest()
    declared = set(manifest.get("dependencies", [])) | set(manifest.get("after_dependencies", []))
    assert _imported_components() - _HASSFEST_ALLOWED <= declared


async def test_real_loader_reports_after_dependency_not_dependency(hass):
    hass.data.pop("custom_components", None)
    itg = await async_get_integration(hass, "quido_spinel")
    assert "file_upload" in itg.after_dependencies
    assert "file_upload" not in itg.dependencies


def test_config_schema_declared_config_entry_only():
    schema = getattr(integration, "CONFIG_SCHEMA", None)
    assert callable(schema)
    assert schema({}) == {}  # no YAML key: accepted unchanged


async def test_yaml_key_is_ignored_with_error_not_failure(hass, caplog):
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, integration.DOMAIN, {integration.DOMAIN: {"x": 1}})
    assert any(r.levelname == "ERROR" and "quido_spinel integration does not support YAML setup" in r.getMessage() for r in caplog.records)
