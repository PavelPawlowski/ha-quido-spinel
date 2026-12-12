"""Gesture output formats (Quido default / Home Assistant standard) in real Home Assistant, controlled time."""

from tests.ha.gesture_env import Recorder, advance, edge, gclock  # noqa: F401  (fixture)
from tests.ha.test_entities import eid, load

N3 = {"inputs": {"2": {"profile": "gestures", "max_clicks": 3, "hold_ms": 250, "gap_ms": 200}}}


# ---------------------------------------------------------------- cycle 1: Quido format (default)


async def test_quido_default_format_lists_quido_types_and_emits_one_completed_click_n(hass, sim, gclock):
    await load(hass, sim, N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    assert hass.states.get(ent).attributes["event_types"] == [
        "press", "release", "click_1", "click_2", "click_3", "hold_1", "hold_2", "hold_3",
    ]
    rec = Recorder(hass, ent)
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 50)
    await edge(hass, sim, 2, False)
    await advance(hass, gclock, 100)
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 50)
    await edge(hass, sim, 2, False)
    await advance(hass, gclock, 199)
    assert rec.types == ["press", "release", "press", "release"]  # series still open
    await advance(hass, gclock, 1)
    assert rec.types == ["press", "release", "press", "release", "click_2"]  # exactly one completed result
    assert rec.events[-1][1]["count"] == 2


# ---------------------------------------------------------------- cycle 2: Home Assistant format, native pressed


from homeassistant.setup import async_setup_component  # noqa: E402

HA_N3 = {"inputs": {"2": {"profile": "gestures", "max_clicks": 3, "hold_ms": 250, "gap_ms": 200, "gesture_format": "home_assistant"}}}


def _native_cfg(entity, trigger, options=None, name="a"):
    trig = {"trigger": f"button.{trigger}", "target": {"entity_id": entity}}
    if options:
        trig["options"] = options
    return {"alias": name, "triggers": [trig], "actions": [{"event": "native_fired", "event_data": {"n": name, "rc": "{{ trigger.repeat_count | default(none) }}"}}]}


async def _automations(hass, cfgs):
    """Set up ALL automations in one call (a second async_setup_component call is a no-op); returns name -> fired list."""
    fired: dict[str, list] = {c["alias"]: [] for c in cfgs}
    hass.bus.async_listen("native_fired", lambda ev: fired[ev.data["n"]].append(ev.data.get("rc")))
    assert await async_setup_component(hass, "automation", {"automation": cfgs})
    await hass.async_block_till_done()
    return fired


async def _native(hass, entity, trigger, options=None, name="a"):
    return (await _automations(hass, [_native_cfg(entity, trigger, options, name)]))[name]


async def _tap(hass, sim, clock, ms=50):
    await edge(hass, sim, 2, True)
    await advance(hass, clock, ms)
    await edge(hass, sim, 2, False)


async def test_ha_format_declares_standard_types_and_native_pressed_fires_once_for_single_and_for_multi(hass, sim, gclock):
    await load(hass, sim, HA_N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    assert hass.states.get(ent).attributes["event_types"] == [
        "press_start", "press_end", "single_press", "multi_press", "long_press_start", "long_press_end",
    ]
    rec = Recorder(hass, ent)
    fired1 = await _native(hass, ent, "pressed", name="one")
    # one short click -> press_start, press_end, then (after the gap) exactly one single_press
    await _tap(hass, sim, gclock)
    assert rec.types == ["press_start", "press_end"]
    await advance(hass, gclock, 200)
    assert rec.types == ["press_start", "press_end", "single_press"]
    assert len(fired1) == 1  # the native 'pressed' fires once, on single_press only
    # a triple click -> one multi_press with press_count 3, no single_press
    rec.events.clear()
    for _ in range(3):
        await _tap(hass, sim, gclock)
        await advance(hass, gclock, 100)
    await advance(hass, gclock, 100)
    assert rec.types[-1] == "multi_press" and rec.events[-1][1]["press_count"] == 3
    assert "single_press" not in rec.types


# ---------------------------------------------------------------- cycle 3: Home Assistant format, native held / hold_ended


async def test_ha_format_native_hold_survives_the_second_level_and_ends_only_with_long_release(hass, sim, gclock):
    import asyncio

    await load(hass, sim, HA_N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    rec = Recorder(hass, ent)
    guard: list = []
    hass.bus.async_listen("cond_checked", lambda ev: guard.append(ev.data["held"]))
    cond_cfg = {
        "alias": "cond",
        "triggers": [{"trigger": "event", "event_type": "check_held"}],
        "conditions": [{"condition": "button.is_being_held", "target": {"entity_id": ent}}],
        "actions": [{"event": "cond_checked", "event_data": {"held": True}}],
    }
    fired = await _automations(
        hass, [_native_cfg(ent, "held", {"interval": {"seconds": 0.1}}, "held"), _native_cfg(ent, "hold_ended", None, "ended"), cond_cfg]
    )
    held, ended = fired["held"], fired["ended"]

    async def check_held() -> bool:
        before = len(guard)
        hass.bus.async_fire("check_held")
        await hass.async_block_till_done()
        return len(guard) > before

    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)  # hold_1 -> long_press_start
    assert rec.types == ["press_start", "long_press_start"]
    assert len(held) == 1 and await check_held()
    await advance(hass, gclock, 250)  # crosses 2T: hold_2 is a recogniser level, never an event on this entity
    await advance(hass, gclock, 250)
    assert rec.types == ["press_start", "long_press_start"]  # nothing ended the native hold
    assert await check_held()
    for _ in range(100):  # real 0.1 s repeats keep coming while the native hold lasts
        if len(held) >= 3:
            break
        await asyncio.sleep(0.02)
    assert len(held) >= 3 and held[:3] == [0, 1, 2]
    await edge(hass, sim, 2, False)  # long release
    assert rec.types == ["press_start", "long_press_start", "long_press_end"]
    assert len(ended) == 1 and not await check_held()
    count = len(held)
    await asyncio.sleep(0.25)
    assert len(held) == count  # repeats stopped with the long_press_end
    assert "press_end" not in rec.types and not [t for t in rec.types if t.startswith(("hold_", "click_"))]


# ---------------------------------------------------------------- cycle 4: device triggers tap the recogniser in BOTH formats


from custom_components.quido_spinel.const import DOMAIN  # noqa: E402
from tests.ha.test_entities import child  # noqa: E402


def _dev_cfg(dev, t, name=None):
    name = name or t
    return {
        "alias": name,
        "triggers": [{"trigger": "device", "domain": DOMAIN, "device_id": dev, "type": t}],
        "actions": [{"event": "native_fired", "event_data": {"n": name, "rc": None}}],
    }


async def test_device_triggers_fire_hold_levels_click_n_press_release_exactly_once_in_ha_format(hass, sim, gclock):
    entry = await load(hass, sim, HA_N3)
    dev = child(hass, entry, "input", 2).id
    ent = eid(hass, "event", "input", 2, "gestures")
    rec = Recorder(hass, ent)
    types = ["press", "release", "click_1", "click_2", "click_3", "hold_1", "hold_2", "hold_3"]
    fired = await _automations(hass, [_dev_cfg(dev, t) for t in types] + [_native_cfg(ent, "held", None, "native_held")])
    # a long press crossing hold_2 (2T = 500 ms) but not hold_3
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    await advance(hass, gclock, 250)
    await advance(hass, gclock, 100)
    assert fired["hold_1"] == [None] and fired["hold_2"] == [None] and fired["hold_3"] == []
    assert fired["press"] == [None] and fired["release"] == []
    assert rec.types == ["press_start", "long_press_start"]  # the standard entity saw no hold_2 / press_end
    assert len(fired["native_held"]) == 1  # and the native hold is alive next to the device triggers
    await edge(hass, sim, 2, False)
    assert fired["release"] == [None] and rec.types[-1] == "long_press_end"
    # a double click: click_2 once, no click_1, even though the entity says multi_press
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 100)
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 200)
    assert fired["click_2"] == [None] and fired["click_1"] == [] and fired["click_3"] == []
    assert rec.types[-1] == "multi_press"


# ---------------------------------------------------------------- cycle 5: per-input format option, isolation, identity, clean cancellation


from homeassistant.helpers import entity_registry as er  # noqa: E402


async def _set_gestures(hass, entry, ch, user_input):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "input_pick"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": str(ch)})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "gestures", "invert": False})
    assert r["step_id"] == "input_gestures"
    r = await hass.config_entries.options.async_configure(r["flow_id"], user_input)
    assert r["type"].value == "create_entry", r
    await hass.async_block_till_done(wait_background_tasks=True)
    return r


async def test_format_is_chosen_per_input_keeps_identity_and_cancels_pending_gestures_on_reload(hass, sim, gclock):
    opts = {"inputs": {"2": {"profile": "gestures", "max_clicks": 3, "hold_ms": 250, "gap_ms": 200}, "3": {"profile": "gestures", "max_clicks": 3, "hold_ms": 250, "gap_ms": 200}}}
    entry = await load(hass, sim, opts)
    reg = er.async_get(hass)
    ent2, ent3 = eid(hass, "event", "input", 2, "gestures"), eid(hass, "event", "input", 3, "gestures")
    uid2, dev2 = reg.async_get(ent2).unique_id, child(hass, entry, "input", 2).id
    assert hass.states.get(ent2).attributes["event_types"][0] == "press"  # missing option = Quido
    # a click is pending (series open) when the user switches input 2 to the Home Assistant format
    await _tap(hass, sim, gclock)
    rec = Recorder(hass, ent2)
    await _set_gestures(hass, entry, 2, {"max_clicks": 3, "hold_ms": 250, "gap_ms": 200, "gesture_format": "home_assistant"})
    assert entry.options["inputs"]["2"]["gesture_format"] == "home_assistant"
    assert "gesture_format" not in entry.options["inputs"].get("3", {})  # the other input is untouched
    assert hass.states.get(ent2).attributes["event_types"][0] == "press_start"
    assert hass.states.get(ent3).attributes["event_types"][0] == "press"
    # identity preserved
    assert reg.async_get(ent2).unique_id == uid2 and child(hass, entry, "input", 2).id == dev2 and eid(hass, "event", "input", 2, "gestures") == ent2
    # the pending click died with the reload: no synthetic click or hold ever appears
    await advance(hass, gclock, 5000)
    assert not [t for t in rec.types if t in ("single_press", "multi_press", "long_press_start", "long_press_end")]
    assert gclock.pending() == 0
    # unknown stored value falls back to Quido, never raises
    hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {**entry.options["inputs"]["2"], "gesture_format": "bogus"}, "3": opts["inputs"]["3"]}})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ent2).attributes["event_types"][0] == "press"


# ---------------------------------------------------------------- cycle 6: retained legacy gap 50..90 in the real options form


import pytest  # noqa: E402
from homeassistant.data_entry_flow import InvalidData  # noqa: E402


async def _form(hass, entry, ch=2):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "input_pick"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": str(ch)})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "gestures", "invert": False})
    assert r["step_id"] == "input_gestures"
    return r


def _gap_field(form):
    key = next(k for k in form["data_schema"].schema if k == "gap_ms")
    cfg = form["data_schema"].schema[key].config
    return key.default(), cfg["min"], cfg["max"], cfg["step"]


def _stored(gap):
    g = {"profile": "gestures", "max_clicks": 3, "hold_ms": 250}
    if gap is not None:
        g["gap_ms"] = gap
    return {"inputs": {"2": g}}


@pytest.mark.parametrize("legacy", [50, 60, 90])
async def test_a_legacy_gap_below_100_is_shown_saved_unchanged_and_runs_exactly(hass, sim, gclock, legacy):
    entry = await load(hass, sim, _stored(legacy))
    form = await _form(hass, entry)
    default, lo, hi, step = _gap_field(form)
    assert (default, lo, hi, step) == (legacy, 50, 1000, 10)  # dynamic bound: displays and accepts the stored value
    # a non-timing edit (format toggle) round-trips the untouched legacy value exactly
    r = await hass.config_entries.options.async_configure(form["flow_id"], {"max_clicks": 3, "hold_ms": 250, "gap_ms": legacy, "gesture_format": "home_assistant"})
    assert r["type"].value == "create_entry" and r["data"]["inputs"]["2"]["gap_ms"] == legacy
    await hass.async_block_till_done(wait_background_tasks=True)
    # and the engine really uses that exact gap
    ent = eid(hass, "event", "input", 2, "gestures")
    rec = Recorder(hass, ent)
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, legacy - 10)
    assert "single_press" not in rec.types
    await advance(hass, gclock, 10)
    assert rec.types[-1] == "single_press"
    # choosing a DIFFERENT value below 100 is rejected
    form = await _form(hass, entry)
    r = await hass.config_entries.options.async_configure(form["flow_id"], {"max_clicks": 3, "hold_ms": 250, "gap_ms": legacy + 10 if legacy < 90 else 80, "gesture_format": "home_assistant"})
    assert r["type"].value == "form" and r["errors"] == {"gap_ms": "invalid_gap_ms"}
    # explicitly moving to a permitted value works, after which values below 100 are no longer selectable
    r = await hass.config_entries.options.async_configure(form["flow_id"], {"max_clicks": 3, "hold_ms": 250, "gap_ms": 150, "gesture_format": "home_assistant"})
    assert r["type"].value == "create_entry" and r["data"]["inputs"]["2"]["gap_ms"] == 150
    await hass.async_block_till_done(wait_background_tasks=True)
    form = await _form(hass, entry)
    assert _gap_field(form) == (150, 100, 1000, 10)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(form["flow_id"], {"max_clicks": 3, "hold_ms": 250, "gap_ms": legacy, "gesture_format": "home_assistant"})


@pytest.mark.parametrize("stored,ok", [(100, [100, 110, 1000]), (200, [100, 200])])
async def test_new_gap_values_are_100_to_1000_step_10(hass, sim, stored, ok):
    entry = await load(hass, sim, _stored(stored))
    form = await _form(hass, entry)
    assert _gap_field(form) == (stored, 100, 1000, 10)
    for bad in (90, 50, 1010, 105):
        try:
            r = await hass.config_entries.options.async_configure(form["flow_id"], {"max_clicks": 3, "hold_ms": 250, "gap_ms": bad})
        except InvalidData:
            continue  # the selector bounds refused it
        assert r["type"].value == "form" and "gap_ms" in r["errors"], bad
    for good in ok:
        r = await hass.config_entries.options.async_configure(form["flow_id"], {"max_clicks": 3, "hold_ms": 250, "gap_ms": good})
        assert r["type"].value == "create_entry" and r["data"]["inputs"]["2"]["gap_ms"] == good
        form = await _form(hass, entry)


# ---------------------------------------------------------------- cycle 7: default gap 200 for missing values, stored values (also 100) untouched


@pytest.mark.parametrize("stored,expected", [(None, 200), (100, 100), (200, 200), (90, 90)])
async def test_missing_gap_means_200_while_every_stored_value_including_100_is_kept(hass, sim, gclock, stored, expected):
    entry = await load(hass, sim, _stored(stored))
    snapshot = {k: dict(v) for k, v in entry.options["inputs"].items()}
    form = await _form(hass, entry)
    assert _gap_field(form)[0] == expected  # the form shows what the runtime uses
    rec = Recorder(hass, eid(hass, "event", "input", 2, "gestures"))
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, expected - 10)
    assert "click_1" not in rec.types
    await advance(hass, gclock, 10)
    assert rec.types[-1] == "click_1"  # completed exactly at the effective gap
    assert entry.options["inputs"] == snapshot  # nothing was migrated, rounded or written
    assert ("gap_ms" in entry.options["inputs"]["2"]) == (stored is not None)  # missing stays missing


# ---------------------------------------------------------------- lifecycle of the device-trigger listeners (characterisation of the dispatcher design)


from custom_components.quido_spinel.devices import gesture_signal  # noqa: E402
from tests.ha.test_entities import FP  # noqa: E402


def _listeners(hass, ch=2):
    return len(hass.data.get("dispatcher", {}).get(gesture_signal(FP, ch), {}))


@pytest.mark.parametrize("fmt", ["quido", "home_assistant"])
async def test_two_automations_each_fire_once_detach_removes_listeners_and_a_reload_keeps_attached_ones(hass, sim, gclock, fmt):
    opts = {"inputs": {"2": {**N3["inputs"]["2"], "gesture_format": fmt}, "3": {**N3["inputs"]["2"]}}}
    entry = await load(hass, sim, opts)
    dev2, dev3 = child(hass, entry, "input", 2).id, child(hass, entry, "input", 3).id
    cfgs = [_dev_cfg(dev2, "click_1", "a"), _dev_cfg(dev2, "click_1", "b"), _dev_cfg(dev3, "click_1", "other")]
    fired = await _automations(hass, cfgs)
    assert _listeners(hass, 2) == 2 and _listeners(hass, 3) == 1
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 200)
    assert fired["a"] == [None] and fired["b"] == [None] and fired["other"] == []  # both fire once, no cross-input event
    # a reload (options change) keeps the attached listeners and a gesture pending before it never fires after it
    await _tap(hass, sim, gclock)
    hass.config_entries.async_update_entry(entry, options={"inputs": {**opts["inputs"], "2": {**opts["inputs"]["2"], "hold_ms": 300}}})
    await hass.async_block_till_done(wait_background_tasks=True)
    await advance(hass, gclock, 5000)
    assert fired["a"] == [None] and fired["b"] == [None]
    assert _listeners(hass, 2) == 2
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 200)
    assert fired["a"] == [None, None] and fired["b"] == [None, None]
    # detaching automations removes exactly their listeners
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.a"}, blocking=True)
    assert _listeners(hass, 2) == 1
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.b"}, blocking=True)
    assert _listeners(hass, 2) == 0 and _listeners(hass, 3) == 1
    await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.a"}, blocking=True)
    assert _listeners(hass, 2) == 1


async def test_unloading_the_entry_stops_events_without_leaking_listeners_or_timers(hass, sim, gclock):
    entry = await load(hass, sim, N3)
    dev = child(hass, entry, "input", 2).id
    fired = await _automations(hass, [_dev_cfg(dev, "click_1", "a"), _dev_cfg(dev, "press", "p")])
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 50)
    await edge(hass, sim, 2, False)  # series open
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await advance(hass, gclock, 5000)
    assert fired["a"] == [] and fired["p"] == [None] and gclock.pending() == 0  # no click after unload


# ---------------------------------------------------------------- boundaries N=1 / N=10, translations


@pytest.mark.parametrize("n", [1, 10])
async def test_ha_format_boundaries_for_n_1_and_10(hass, sim, gclock, n):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "gestures", "max_clicks": n, "hold_ms": 250, "gap_ms": 200, "gesture_format": "home_assistant"}}})
    ent = eid(hass, "event", "input", 2, "gestures")
    types = hass.states.get(ent).attributes["event_types"]
    assert ("multi_press" in types) == (n >= 2)  # never declared when it could not be emitted
    rec = Recorder(hass, ent)
    if n == 1:
        await _tap(hass, sim, gclock)  # N-th (=1st) short release completes at once
        assert rec.types == ["press_start", "press_end", "single_press"]
    else:
        for _ in range(n):
            await _tap(hass, sim, gclock)
            await advance(hass, gclock, 100)  # < gap: series continues
        assert rec.types[-1] == "multi_press" and rec.events[-1][1]["press_count"] == n  # 10th release: immediate
        assert gclock.pending() == 0
    # hold at exactly T is long, shows long_press_start once even though N levels follow
    rec.events.clear()
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250 * n + 1000)
    assert rec.types == ["press_start", "long_press_start"]
    await edge(hass, sim, 2, False)
    assert rec.types == ["press_start", "long_press_start", "long_press_end"]
    assert not entry.runtime_data.runtime._engines[2]._handles


def test_format_translations_exist_in_english_and_czech():
    import json
    import pathlib

    base = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "quido_spinel" / "translations"
    for lang in ("en", "cs"):
        tr = json.loads((base / f"{lang}.json").read_text(encoding="utf-8"))
        step = tr["options"]["step"]["input_gestures"]
        assert step["data"]["gesture_format"] and step["data_description"]["gesture_format"]
        assert set(tr["selector"]["gesture_format"]["options"]) == {"quido", "home_assistant"}
        assert "100" in step["data_description"]["gap_ms"] and "100" in tr["options"]["error"]["invalid_gap_ms"]
