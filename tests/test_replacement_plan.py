"""0.1.10: the replacement preview is pure data - channel matching and the physical effects, no I/O at all."""

from custom_components.quido_spinel.models import StoreDoc, TargetRecord
from custom_components.quido_spinel.replacement_plan import build_plan
from custom_components.quido_spinel.runtime import Identity

OLD = {"fingerprint": "0254-4242", "counts": [8, 8, 1], "model": "Quido ETH", "host": "127.0.0.1", "port": 10001}


def ident(item=7, ins=8, outs=8, therm=1, model="Quido ETH"):
    return Identity(product=254, item=item, inputs=ins, outputs=outs, thermometers=therm, address=0x31, model=model, hw_version=1, sw_version=2)


def plan(new=None, options=None, doc=None, data=None):
    return build_plan(data or OLD, options or {}, doc or StoreDoc(), new or ident(), "127.0.0.2", 10001)


def test_same_model_matches_every_channel_and_adds_or_drops_nothing():
    p = plan()
    assert p.same_model and p.blocked is None
    assert (p.inputs.common, p.inputs.new, p.inputs.missing) == (8, (), ())
    assert (p.outputs.common, p.outputs.new, p.outputs.missing) == (8, (), ())
    assert (p.temperatures.common, p.temperatures.new, p.temperatures.missing) == (1, (), ())


def test_smaller_target_lists_the_missing_channels_by_direction_and_index():
    p = plan(ident(ins=4, outs=2, therm=0))
    assert not p.same_model
    assert (p.inputs.common, p.inputs.missing) == (4, (5, 6, 7, 8))
    assert (p.outputs.common, p.outputs.missing) == (2, (3, 4, 5, 6, 7, 8))
    assert p.temperatures.missing == (1,)


def test_larger_target_lists_the_new_channels():
    p = plan(ident(ins=12, outs=10, therm=3))
    assert p.inputs.new == (9, 10, 11, 12) and p.outputs.new == (9, 10) and p.temperatures.new == (2, 3)
    assert not p.inputs.missing


def test_same_serial_is_blocked_it_is_not_a_replacement():
    assert plan(ident(item=4242)).blocked == "same_device"


def test_physical_effects_list_the_restores_the_notification_write_and_the_managed_counters():
    doc = StoreDoc(
        outputs={
            1: TargetRecord(channel=1, desired=True),
            2: TargetRecord(channel=2, desired=False),
            3: TargetRecord(channel=3, desired=None),  # nothing requested: nothing restored
            4: TargetRecord(channel=4, desired=True, conflict=True),  # latched: never restored
            5: TargetRecord(channel=5, desired=True, suspended=True),
            6: TargetRecord(channel=6, desired=True),  # a pulse button: nothing persistent
            7: TargetRecord(channel=7, desired=True, authority="device"),  # the device decides
            8: TargetRecord(channel=8, desired=True),  # beyond the smaller target
        }
    )
    options = {
        "notification_management": "automatic",
        "outputs": {"6": {"type": "button", "pulse_s": 1.0}, "7": {"type": "switch", "authority": "device"}},
        "inputs": {
            "1": {"profile": "counter", "counter_management": "managed", "counter_edge": "rising"},
            "2": {"profile": "counter"},
            "6": {"profile": "counter", "counter_management": "managed", "counter_edge": "both"},
        },
    }
    p = plan(ident(ins=4, outs=7, therm=1), options, doc)
    assert p.restore_outputs == ((1, True), (2, False))
    assert p.notifications_automatic
    assert p.managed_counters == (1,)  # input 6 does not exist on the target
    assert p.counter_inputs == (1, 2) and p.counter_missing == (6,)


def test_token_changes_with_the_target_the_options_and_the_requested_state():
    base = plan().token
    assert plan().token == base
    assert plan(ident(item=8)).token != base
    assert plan(ident(outs=4)).token != base
    assert plan(options={"poll_interval": 60}).token != base
    assert plan(doc=StoreDoc(outputs={1: TargetRecord(channel=1, desired=True)})).token != base
