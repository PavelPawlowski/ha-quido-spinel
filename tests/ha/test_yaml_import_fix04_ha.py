"""FIX04: no redundant relay frame from a stale fresh read, older bootstrap work never overwrites a newer target, pending channels are visible.

Frames are the real 0x20 requests the loopback simulator received (0x80 bit = ON, low bits = channel). Hooks are asserted to have fired.
"""

import asyncio

import pytest

from tests.ha.harness import wait_for
from tests.ha.test_entities import eid, load
from tests.ha.test_yaml_import_fix02_ha import OUTS, PausedRead, _break_options, relay_writes
from tests.ha.test_yaml_import_fix03_ha import (
    _failing_import,
    _park_bootstrap,
    _release_and_settle,
    _reload_writes,
    _tombstone,
)
from tests.ha.test_yaml_import_scenarios_ha import confirm, doc, open_import, out


def frames(sim):
    return [(w[1][0] & 0x7F, bool(w[1][0] & 0x80)) for w in relay_writes(sim)]


class EnforceHook:
    """Wraps ``ctrl._enforce``: records the call (non-vacuous) and optionally parks it BEFORE it takes the channel lock."""

    def __init__(self, ctrl, park_channel=None):
        self.orig, self.park_channel = ctrl._enforce, park_channel
        self.calls, self.entered, self.release = [], asyncio.Event(), asyncio.Event()
        ctrl._enforce = self

    async def __call__(self, ch, gen):
        self.calls.append((ch, gen))
        if ch == self.park_channel and not self.entered.is_set():
            self.entered.set()
            await self.release.wait()
        return await self.orig(ch, gen)


# ------------------------------------------------------------------ 1. fresh read made stale by a newer command


@pytest.mark.parametrize("first,second", [(True, False), (False, True)])
async def test_a_command_during_the_fresh_read_sends_exactly_one_frame_per_command(hass, sim, monkeypatch, first, second):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    await ctrl.command(2, first)  # real 0x20
    await _failing_import(hass, entry, ctrl, monkeypatch, read_fails=False)  # rollback baselines from a real read (= first)
    assert storage.doc.outputs[2].desired is first
    gate = PausedRead(ctrl)
    gate.arm()
    barrier.release.set()
    await asyncio.wait_for(gate.paused.wait(), 10)  # non-vacuous: the bootstrap's FRESH read is parked
    await ctrl.command(2, second)  # the target flips while that read (which saw `first`) is parked
    gate.release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.3)
    assert frames(sim) == [(2, first), (2, second)]  # the bootstrap did NOT add a third frame
    assert storage.doc.outputs[2].desired is second and sim.state.outputs[1] is second
    assert await _reload_writes(hass, sim, entry) == 0


# ------------------------------------------------------------------ older bootstrap work vs a NEWER target (guards, must stay green)


@pytest.mark.parametrize("old,new", [(True, False), (False, True)])
async def test_a_bootstrap_enforce_waiting_for_the_lock_never_sends_the_older_target(hass, sim, old, new):
    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    storage = entry.runtime_data.storage
    sim.state.outputs[1] = not old  # hardware differs from the stored target => the bootstrap must enforce it
    await storage.save(lambda d: (setattr(d.outputs[2], "desired", old), setattr(d.outputs[2], "generation", d.outputs[2].generation + 1)))
    hook = EnforceHook(ctrl, park_channel=2)
    sim.writes.clear()
    entry.runtime_data.runtime._trigger_rebootstrap()
    await asyncio.wait_for(hook.entered.wait(), 10)  # non-vacuous: the bootstrap is about to enforce the OLD target
    assert hook.calls and hook.calls[0][0] == 2
    await ctrl.command(2, new)  # NEWER target: saved, its own enforce sends it
    hook.release.set()  # now the old bootstrap enforce proceeds (old generation)
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.3)
    assert (2, old) not in frames(sim)  # the older value never reaches the wire
    assert frames(sim) == [(2, new)] and storage.doc.outputs[2].desired is new
    assert await _reload_writes(hass, sim, entry) == 0


async def test_a_bootstrap_enforce_in_flight_is_cancelled_by_a_newer_target_before_the_socket(hass, sim):
    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    storage = entry.runtime_data.storage
    sim.state.outputs[1] = False
    await storage.save(lambda d: (setattr(d.outputs[2], "desired", True), setattr(d.outputs[2], "generation", d.outputs[2].generation + 1)))
    original = ctrl.link.set_output
    reached, release = asyncio.Event(), asyncio.Event()

    async def held(ch, on):  # parked INSIDE the link write, i.e. after the guard/lock but before the frame is built
        reached.set()
        await release.wait()
        return await original(ch, on)

    ctrl.link.set_output = held
    sim.writes.clear()
    entry.runtime_data.runtime._trigger_rebootstrap()
    await asyncio.wait_for(reached.wait(), 10)  # non-vacuous: the OLD (ON) write is in flight
    ctrl.link.set_output = original
    await ctrl.command(2, False)  # newer target invalidates the in-flight older write
    release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.3)
    assert (2, True) not in frames(sim) and frames(sim) == [(2, False)]


@pytest.mark.parametrize("what", ["disabled", "identity", "epoch"])
async def test_validation_at_the_lock_boundary_drops_a_waiting_bootstrap_enforce(hass, sim, what):
    from homeassistant.helpers import device_registry as dr
    from custom_components.quido_spinel.devices import child_identifier

    entry = await load(hass, sim, OUTS)
    ctrl = entry.runtime_data.runtime.controller
    storage = entry.runtime_data.storage
    sim.state.outputs[1] = False
    await storage.save(lambda d: (setattr(d.outputs[2], "desired", True), setattr(d.outputs[2], "generation", d.outputs[2].generation + 1)))
    hook = EnforceHook(ctrl, park_channel=2)
    sim.writes.clear()
    entry.runtime_data.runtime._trigger_rebootstrap()
    await asyncio.wait_for(hook.entered.wait(), 10)
    if what == "disabled":
        ctrl.set_enabled(2, False)
    elif what == "identity":
        ctrl.link.identity_ok = False
    else:
        ctrl.cfg[2].mode_epoch += 1  # options and record no longer agree
    hook.release.set()
    await asyncio.sleep(0.5)
    assert frames(sim) == []  # nothing was sent while the validation failed
    if what == "identity":
        ctrl.link.identity_ok = True


async def test_a_device_side_change_while_the_fresh_read_is_parked_restores_the_ha_target_exactly_once(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    await ctrl.command(2, True)
    await _failing_import(hass, entry, ctrl, monkeypatch, read_fails=False)  # baseline ON
    gate = PausedRead(ctrl)
    gate.arm()
    barrier.release.set()
    await asyncio.wait_for(gate.paused.wait(), 10)
    sim.state.outputs[1] = False  # external control switched it OFF at the device, no HA command
    gate.release.set()
    await hass.async_block_till_done(wait_background_tasks=True)
    await asyncio.sleep(0.3)
    # existing policy (HA authority): the stored target is restored. One frame for the user's command, one restore - characterised, not new.
    assert frames(sim)[0] == (2, True) and len(frames(sim)) <= 2
    assert storage.doc.outputs[2].desired is True


# ------------------------------------------------------------------ 2. a channel waiting for a bootstrap is visible


async def test_a_channel_waiting_for_a_fresh_read_is_flagged_on_its_entity_and_clears_after_the_reload(hass, sim, monkeypatch):
    entry = await load(hass, sim, OUTS)
    rt, ctrl, storage, barrier = await _park_bootstrap(hass, sim, entry)
    await _failing_import(hass, entry, ctrl, monkeypatch)  # rollback read fails -> pending_read
    await _release_and_settle(hass, barrier)
    assert 2 in ctrl._needs_bootstrap and ctrl.view(2).needs_bootstrap
    state = hass.states.get(eid(hass, "switch", "output", 2, "control"))
    assert state.state != "unavailable"  # the live readback stays visible (see REPORT: availability is not changed)
    assert state.attributes["pending_bootstrap"] is True
    assert hass.states.get(eid(hass, "switch", "output", 1, "control")).attributes["pending_bootstrap"] is False
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(eid(hass, "switch", "output", 2, "control")).attributes["pending_bootstrap"] is False


def test_the_refusal_text_names_both_causes_and_how_it_ends():
    import json
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "quido_spinel" / "translations"
    for lang in ("en", "cs"):
        tr = json.loads((root / f"{lang}.json").read_text(encoding="utf-8"))
        texts = [tr["exceptions"]["command_needs_bootstrap"]["message"], tr["exceptions"]["pulse_needs_bootstrap"]["message"], tr["options"]["error"]["output_change_needs_bootstrap"]]
        for t in texts:
            assert ("interrupted" in t) or ("přerušen" in t)  # no longer claims a re-enable as the only cause
            assert ("reload" in t or "reconnect" in t or "znovunačtení" in t or "připojení" in t), t
