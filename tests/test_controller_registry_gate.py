"""Output child gate: the live registry view is authoritative at the restore/send boundary (fix 06)."""

from custom_components.quido_spinel.protocol.tcp import SendCancelled
from tests.test_controller_targets import Env, store_with


async def test_restore_skips_a_child_the_registry_already_disables_and_keeps_its_target_but_converges_the_sibling():
    e = await Env(data=store_with(**{"1": {"desired": True, "generation": 4}, "2": {"desired": True, "generation": 1}})).start()
    e.ctrl._output_allowed = lambda ch: ch != 1  # no runtime flag has been installed yet
    await e.boot()
    assert [c for c in e.link.sets() if c[0] == 1] == []
    assert e.link.outputs[0] is False
    assert e.storage.doc.outputs[1].desired is True  # target retained, no automatic OFF
    assert e.link.outputs[1] is True and len(e.link.sets()) == 1  # enabled sibling converged


async def test_a_child_disabled_after_the_restore_decision_is_refused_by_the_send_guard():
    from custom_components.quido_spinel.controller import SEND_GUARD

    e = await Env(data=store_with(**{"1": {"desired": True, "generation": 4}})).start()
    seen = []
    real = e.link.set_output

    async def like_transport(channel, on):
        allowed["v"] = False  # registry flips while the write waits for the broker, no event delivered yet
        seen.append(SEND_GUARD.get()())  # the transport evaluates the precondition right before the socket write
        if not seen[-1]:
            raise SendCancelled("precondition")
        return await real(channel, on)

    allowed = {"v": True}
    e.link.set_output = like_transport
    e.ctrl._output_allowed = lambda ch: allowed["v"]
    await e.boot()
    assert seen == [False]  # the guard was consulted at the send boundary and refused
    assert e.link.sets() == [] and e.storage.doc.outputs[1].desired is True
