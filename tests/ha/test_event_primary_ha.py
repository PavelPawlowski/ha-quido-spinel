"""The button-gesture ``event`` entity is the primary entity of its input child device (approved 2026-12-03):
default name = device name (like the binary input), same unique_id/entity_id/semantics, user customisations kept."""

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel import device_trigger as dt
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.test_entities import FP, child, eid, load, uid

GEST = {"inputs": {"2": {"profile": "gestures"}, "3": {"profile": "gestures"}}}


def _name(hass, entity_id):
    return hass.states.get(entity_id).attributes.get("friendly_name")


async def test_new_gesture_event_entity_takes_the_device_name_and_is_primary(hass, sim):
    entry = await load(hass, sim, GEST)
    reg = er.async_get(hass)
    ent = reg.async_get(eid(hass, "event", "input", 2, "gestures"))
    dev = child(hass, entry, "input", 2)
    assert ent.original_name is None and ent.has_entity_name and ent.domain == "event"
    assert _name(hass, ent.entity_id) == (dev.name_by_user or dev.name)  # no "Gestures" suffix
    assert "gestures" not in ent.entity_id.split(".")[1]
    raw = reg.async_get(eid(hass, "binary_sensor", "input", 2, "raw"))
    assert raw.disabled_by is not None and raw.entity_category is not None  # raw stays secondary/off by default


async def test_device_rename_is_followed_by_the_primary_event_and_channels_do_not_mix(hass, sim):
    entry = await load(hass, sim, GEST)
    dreg = dr.async_get(hass)
    dreg.async_update_child_device(child(hass, entry, "input", 2).id, name_by_user="Pracovna")
    await hass.async_block_till_done()
    assert _name(hass, eid(hass, "event", "input", 2, "gestures")) == "Pracovna"
    d3 = child(hass, entry, "input", 3)
    assert _name(hass, eid(hass, "event", "input", 3, "gestures")) == (d3.name_by_user or d3.name) != "Pracovna"


async def _staged_entry(hass, sim):
    """Entry known to HA but not set up yet, so a registry as left by the previous release can be prepared."""
    from homeassistant.config_entries import ConfigEntryDisabler

    from tests.ha.harness import make_entry

    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), GEST)
    entry.disabled_by = ConfigEntryDisabler.USER
    await hass.config_entries.async_add(entry)
    return entry


async def _start(hass, entry):
    assert await hass.config_entries.async_set_disabled_by(entry.entry_id, None) is not False
    await hass.async_block_till_done(wait_background_tasks=True)


def _legacy(hass, entry, ch, *, name=None, entity_id=None, disabled_by=None):
    """Registry row exactly as the previous release wrote it (translated name 'Gestures' as original_name)."""
    reg = er.async_get(hass)
    row = reg.async_get_or_create(
        "event",
        DOMAIN,
        uid("input", ch, "gestures"),
        config_entry=entry,
        suggested_object_id=f"quido_input_{ch}_gestures",
        original_name="Gestures",
        translation_key="gestures",
        has_entity_name=True,
        original_device_class="button",
    )
    if name is not None or entity_id is not None or disabled_by is not None:
        row = reg.async_update_entity(row.entity_id, name=name, new_entity_id=entity_id or row.entity_id, disabled_by=disabled_by)
    return row


async def test_registry_migration_keeps_user_customisations_and_only_the_implicit_default_becomes_primary(hass, sim):
    entry = await _staged_entry(hass, sim)
    implicit = _legacy(hass, entry, 2)
    explicit = _legacy(hass, entry, 3, name="Moje tlacitko", entity_id="event.moje_tlacitko")
    await _start(hass, entry)
    reg = er.async_get(hass)
    a, b = reg.async_get(implicit.entity_id), reg.async_get(explicit.entity_id)
    assert a.entity_id == implicit.entity_id and a.unique_id == implicit.unique_id  # same entity_id and unique_id
    assert a.name is None and a.original_name is None  # implicit default moved to primary; no name_by_user written
    assert _name(hass, a.entity_id) == (lambda d: d.name_by_user or d.name)(child(hass, entry, "input", 2))
    assert b.entity_id == "event.moje_tlacitko" and b.name == "Moje tlacitko"  # explicit customisation untouched
    d3 = child(hass, entry, "input", 3)  # HA composes "<device> <user entity name>"; the user's own name is kept verbatim
    assert _name(hass, b.entity_id) == f"{d3.name_by_user or d3.name} Moje tlacitko"


async def test_disabled_by_user_and_device_triggers_survive_the_migration(hass, sim):
    entry = await _staged_entry(hass, sim)
    off = _legacy(hass, entry, 3, disabled_by=er.RegistryEntryDisabler.USER)
    await _start(hass, entry)
    assert er.async_get(hass).async_get(off.entity_id).disabled_by is er.RegistryEntryDisabler.USER
    dev2 = child(hass, entry, "input", 2).id
    types = {t["type"] for t in await dt.async_get_triggers(hass, dev2)}
    assert {"press", "release", "click_1", "hold_1"} <= types


async def test_profile_round_trip_binary_gestures_binary_keeps_one_primary_per_device(hass, sim):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "binary"}, "3": {"profile": "gestures"}}})
    reg = er.async_get(hass)
    assert eid(hass, "event", "input", 2, "gestures") is None and eid(hass, "binary_sensor", "input", 2, "binary")
    for profile in ("gestures", "binary", "gestures"):
        hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": profile}, "3": {"profile": "gestures"}}})
        await hass.async_block_till_done(wait_background_tasks=True)
        d2 = child(hass, entry, "input", 2)
        primary = [
            e for e in er.async_entries_for_device(reg, d2.id, include_disabled_entities=True) if e.original_name is None and e.has_entity_name
        ]
        assert len(primary) == 1
        assert primary[0].domain == ("event" if profile == "gestures" else "binary_sensor")
        assert _name(hass, primary[0].entity_id) == (d2.name_by_user or d2.name)
    # the other channel never changed identity
    assert _name(hass, eid(hass, "event", "input", 3, "gestures")) == (lambda d: d.name_by_user or d.name)(child(hass, entry, "input", 3))
