"""Every CHANNEL entity exposes integer ``physical_channel`` and ``channel_type``; parent entities do not."""

from homeassistant.helpers import entity_registry as er

from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import FP

OPTS = {
    "inputs": {
        "1": {"profile": "binary"},
        "2": {"profile": "gestures"},
        "3": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 5000, "sensors": ["total", "converted"]},
    },
    "outputs": {"1": {"type": "switch"}, "2": {"type": "light"}, "3": {"type": "valve"}, "4": {"type": "button", "pulse_s": 1.0}},
}


async def test_all_channel_entities_carry_integer_physical_channel_and_channel_type(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), OPTS)
    assert await setup_entry(hass, entry)
    seen = {}
    for ent in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        st = hass.states.get(ent.entity_id)
        if st is None:
            continue
        rest = ent.unique_id.removeprefix(FP + "_")
        kind, _, tail = rest.partition("_")
        if kind in ("input", "output"):
            idx = int(tail.split("_")[0])
            assert st.attributes.get("physical_channel") == idx and type(st.attributes["physical_channel"]) is int, ent.unique_id
            assert st.attributes.get("channel_type") == kind, ent.unique_id
            seen[ent.unique_id] = kind
        else:
            assert "physical_channel" not in st.attributes and "channel_type" not in st.attributes, ent.unique_id
    kinds = {u.split("_")[-1] for u in seen}
    assert {"gestures", "binary", "control"} <= kinds or len(seen) >= 8, seen
    assert any(u.endswith("_gestures") for u in seen) and any(k == "output" for k in seen.values())
