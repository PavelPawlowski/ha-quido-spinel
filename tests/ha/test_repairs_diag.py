"""A06-A08/A10 slice 18: repairs issues and their send-nothing fix flows, diagnostics redaction."""

import json

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

from custom_components.quido_spinel import repairs
from custom_components.quido_spinel.const import DOMAIN
from custom_components.quido_spinel.diagnostics import async_get_config_entry_diagnostics
from tests.ha.conftest import make_state
from tests.ha.harness import bind_repair_flow, add_entry, make_entry, setup_entry
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"


def issues_of(hass, entry):
    return {iid for (d, iid) in ir.async_get(hass).issues if d == DOMAIN and iid.endswith(entry.entry_id)}


async def run_fix(hass, issue_id, entry, submit=True):
    issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
    flow = await repairs.async_create_fix_flow(hass, issue_id, issue.data)
    bind_repair_flow(flow, hass, issue_id)
    r = await flow.async_step_init()
    assert r["type"].value == "form"
    return await flow.async_step_confirm({}) if submit else r


async def test_poll_only_warning_when_notifications_are_not_enabled(hass):
    st = make_state()
    st.notif_enabled = 0
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        assert await setup_entry(hass, entry)
        assert f"poll_only_{entry.entry_id}" in issues_of(hass, entry)
        assert sim.writes == [] and 0x10 not in {r[0] for r in sim.requests}  # the setting is only ever read
    finally:
        await sim.stop()


async def test_no_poll_only_warning_when_notifications_are_on(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
    assert await setup_entry(hass, entry)
    assert f"poll_only_{entry.entry_id}" not in issues_of(hass, entry)


async def test_conflict_issue_and_explicit_retry_flow(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
    assert await setup_entry(hass, entry)
    ctrl = entry.runtime_data.runtime.controller
    orig = sim._execute

    def stubborn(inst, d):  # the relay ignores writes: another controller owns it
        if inst == 0x20:
            return 0, b""
        return orig(inst, d)

    sim._execute = stubborn
    await ctrl.command(1, True)
    assert entry.runtime_data.storage.doc.outputs[1].conflict
    await hass.async_block_till_done()
    assert f"conflict_1_{entry.entry_id}" in issues_of(hass, entry)
    sim._execute = orig
    r = await run_fix(hass, f"conflict_1_{entry.entry_id}", entry)
    assert r["type"].value == "create_entry"
    assert sim.state.outputs[0] is True
    assert f"conflict_1_{entry.entry_id}" not in issues_of(hass, entry)


async def test_pulse_guard_issue_and_manual_confirmation_sends_nothing(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"2": {"type": "button"}}})
    assert await setup_entry(hass, entry)
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    await hass.async_block_till_done()
    iid = f"pulse_guard_2_{entry.entry_id}"
    ctrl = entry.runtime_data.runtime.controller
    ctrl._mark_uncertain(2, ctrl._pulses[2])  # the end of the pulse could not be proven
    await hass.async_block_till_done()
    assert iid in issues_of(hass, entry)
    sim.state.outputs[1] = False
    writes = len(sim.writes)
    r = await run_fix(hass, iid, entry)
    assert r["type"].value == "create_entry"
    assert len(sim.writes) == writes and iid not in issues_of(hass, entry)


async def test_pulse_guard_fix_is_refused_while_the_relay_reads_on(hass, sim):
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"2": {"type": "button"}}})
    assert await setup_entry(hass, entry)
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    await hass.async_block_till_done()
    ctrl = entry.runtime_data.runtime.controller
    ctrl._mark_uncertain(2, ctrl._pulses[2])
    sim.state.outputs[1] = True
    with pytest.raises(HomeAssistantError):
        await run_fix(hass, f"pulse_guard_2_{entry.entry_id}", entry)
    assert entry.runtime_data.runtime.controller.view(2).guard_state != "none"


async def test_corrupt_store_raises_an_issue_blocks_ha_authority_writes_and_is_not_overwritten(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
    store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
    await store.async_save({"schema_version": 99, "fingerprint": FP})
    assert await setup_entry(hass, entry)
    assert f"store_problem_{entry.entry_id}" in issues_of(hass, entry)
    import pytest
    from homeassistant.exceptions import HomeAssistantError

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("switch", "turn_on", {"entity_id": eid(hass, "switch", "output", 1, "control")}, blocking=True)
    assert sim.writes == []
    assert (await Store(hass, 1, f"{DOMAIN}.{entry.entry_id}").async_load())["schema_version"] == 99


async def test_identity_mismatch_issue_for_a_replaced_unit(hass):
    st = make_state()
    st.item = 5
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        await add_entry(hass, entry)
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert f"identity_mismatch_{entry.entry_id}" in issues_of(hass, entry)
        assert sim.writes == []
    finally:
        await sim.stop()


async def test_diagnostics_are_redacted_and_carry_no_raw_payloads(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"1": {"type": "light"}}})
    assert await setup_entry(hass, entry)
    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(diag, default=str)
    for secret in ("127.0.0.1", str(sim.port) + '"', FP, "4242", "0254"):
        assert secret not in text, secret
    assert diag["capabilities"] == {"inputs": 8, "outputs": 8, "thermometers": 0}
    assert diag["outputs"]["1"]["type"] == "light" and diag["outputs"]["1"]["readback"] is False
    assert "raw" not in text.lower() or "raw_" not in text


# ---- timed pulse verification (0.1.3, RAM-only): a normal pulse never raises a false Repair ----


class _ManualSleep:
    """Deterministic sleeper for the controller's pulse watchdog (HA tests: no wall-clock waiting)."""

    def __init__(self):
        self.waiters = []
        self.t = 5000.0

    def clock(self):
        return self.t

    async def sleep(self, delay):
        import asyncio

        fut = asyncio.get_running_loop().create_future()
        self.waiters.append((self.t + delay, fut))
        await fut

    async def _quiet(self, hass, ctrl):
        """Real loopback I/O needs real loop turns: wait until every watchdog finished or sleeps on this fake clock."""
        import asyncio

        for _ in range(200):
            await hass.async_block_till_done()
            live = [t for t in ctrl._watchdogs.values() if not t.done()]
            if len(live) <= sum(1 for _, f in self.waiters if not f.done()):
                await asyncio.sleep(0.01)
                await hass.async_block_till_done()
                live = [t for t in ctrl._watchdogs.values() if not t.done()]
                if len(live) <= sum(1 for _, f in self.waiters if not f.done()):
                    return
            await asyncio.sleep(0.01)

    async def advance(self, hass, ctrl, seconds):
        target = self.t + seconds
        await self._quiet(hass, ctrl)
        while True:
            due = sorted((w, f) for w, f in self.waiters if not f.done() and w <= target + 1e-9)
            if not due:
                break
            self.t = max(self.t, due[0][0])
            due[0][1].set_result(None)
            await self._quiet(hass, ctrl)
        self.t = target


async def _press_with_manual_time(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"outputs": {"2": {"type": "button"}}})
    assert await setup_entry(hass, entry)
    ctrl = entry.runtime_data.runtime.controller
    ms = _ManualSleep()
    ctrl._sleep, ctrl._clock = ms.sleep, ms.clock
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    await hass.async_block_till_done()
    return entry, ms


async def test_a_normal_pulse_raises_no_false_repair_and_the_guard_clears_after_the_targeted_check(hass, sim):
    entry, ms = await _press_with_manual_time(hass, sim)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "in_flight"
    assert f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)  # in_flight is a normal wait
    sim.state.outputs[1] = False  # contact returned (the simulator does not count down by itself)
    sim.state.pulse_remaining[2] = 0
    writes = len(sim.writes)
    await ms.advance(hass, entry.runtime_data.runtime.controller, 0.7)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "none"
    assert f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)
    assert len(sim.writes) == writes  # the verification only reads


async def test_an_unverifiable_pulse_end_raises_the_repair_after_the_bounded_grace(hass, sim):
    entry, ms = await _press_with_manual_time(hass, sim)
    sim.state.outputs[1] = True  # relay keeps reading ON: the end cannot be proven
    await ms.advance(hass, entry.runtime_data.runtime.controller, 0.7)
    assert f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)
    await ms.advance(hass, entry.runtime_data.runtime.controller, 60)
    assert entry.runtime_data.runtime.controller.view(2).guard_state == "uncertain"
    assert f"pulse_guard_2_{entry.entry_id}" in issues_of(hass, entry)
    sim.state.outputs[1] = False
    r = await run_fix(hass, f"pulse_guard_2_{entry.entry_id}", entry)
    assert r["type"].value == "create_entry" and f"pulse_guard_2_{entry.entry_id}" not in issues_of(hass, entry)
