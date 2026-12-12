"""Controlled notification management, protocol layer: typed writes, golden bytes, separate permissions."""

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.frame import encode_request
from custom_components.quido_spinel.protocol.tcp import DeviceError, ForbiddenInstruction, QuidoConnection
from tests.fixtures import manual_vectors as mv
from tests.tcp_simulator import QuidoSim


def test_whole_write_matches_the_manual_golden_with_the_p18_mask():
    inputs_1_2_11_12_13 = tuple(i in (1, 2, 11, 12, 13) for i in range(1, 17))  # mask 0x1C03 over 16 inputs
    req = m.write_notification_all(True, inputs_1_2_11_12_13)
    assert (req.inst, req.write, req.kind) == (0x10, True, "notification")
    assert encode_request(0x31, 0x02, req.inst, req.data) == mv.NOTIF_ENABLE_REQ_10


def test_whole_write_forms_enable_without_mask_and_disable():
    assert m.write_notification_all(True).data == b"\x01" and m.write_notification_all(False).data == b"\x00"
    with pytest.raises(ValueError):
        m.write_notification_all(False, (True, False))  # a mask only accompanies an enable
    for bad in (1, None, "x"):
        with pytest.raises(ValueError):
            m.write_notification_all(bad)


def test_single_write_matches_the_manual_golden():
    req = m.write_notification_single(True)
    assert (req.inst, req.data, req.write, req.kind) == (0x15, b"\x01", True, "notification")
    assert encode_request(0x31, 0x02, req.inst, req.data) == mv.NOTIF_ONE_WRITE_REQ_15
    assert m.write_notification_single(False).data == b"\x00"
    with pytest.raises(ValueError):
        m.write_notification_single(2)


def test_golden_single_read_vectors_decode():
    assert encode_request(0x31, 0x02, 0x16) == mv.NOTIF_ONE_READ_REQ_16
    assert m.read_single_notification_config().parse(b"\x00") is False


def test_output_requests_have_their_own_kind():
    assert m.set_output(1, True).kind == "output" and m.start_pulse(1, 2).kind == "output"
    assert m.read_inputs(8).kind == "read"


def test_all_input_masks_follow_the_input_bitmap_order_and_padding():
    assert m.all_inputs_mask(30) == bytes.fromhex("3FFFFFFF")  # not the 3-output mask 07
    assert m.all_inputs_mask(1) == b"\x01" and m.all_inputs_mask(8) == b"\xff" and m.all_inputs_mask(9) == b"\x01\xff"
    assert m.all_inputs_mask(100)[0] == 0x0F and len(m.all_inputs_mask(100)) == 13
    with pytest.raises(ValueError):
        m.all_inputs_mask(0)


async def make(**kw):
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, kw.pop("address", sim.state.address), request_timeout=0.3, **kw)
    await conn.connect()
    return sim, conn


async def test_permissions_are_separate_output_flag_never_grants_config_and_vice_versa():
    sim, conn = await make()
    try:
        w = m.write_notification_all(False)
        with pytest.raises(ForbiddenInstruction):
            await conn.request(w)  # no permission at all
        with pytest.raises(ForbiddenInstruction):
            await conn.request(w, allow_write=True)  # the OUTPUT permission does not cover 0x10
        with pytest.raises(ForbiddenInstruction):
            await conn.request(m.write_notification_single(True), allow_write=True)
        with pytest.raises(ForbiddenInstruction):
            await conn.request(m.set_output(1, True), allow_notification_write=True)  # nor the reverse
        with pytest.raises(ForbiddenInstruction):
            await conn.request(m.start_pulse(1, 2), allow_notification_write=True)
        assert sim.requests == []
        await conn.request(w, allow_notification_write=True)
        await conn.request(m.set_output(1, True), allow_write=True)
        assert [r[0] for r in sim.requests] == [0x10, 0x20]
    finally:
        await conn.close()
        await sim.stop()


@pytest.mark.parametrize("address", [None, 0xFE, 0xFF])
async def test_a_configuration_write_needs_a_concrete_verified_address(address):
    sim, conn = await make(address=address)
    try:
        with pytest.raises(ForbiddenInstruction):
            await conn.request(m.write_notification_single(True), allow_notification_write=True)
        assert sim.requests == []
    finally:
        await conn.close()
        await sim.stop()


async def test_a_configuration_write_carries_the_concrete_address_and_is_never_retried():
    sim, conn = await make()
    try:
        sim.drop_next = 3
        from custom_components.quido_spinel.protocol.tcp import RequestTimeout

        with pytest.raises(RequestTimeout):
            await conn.request(m.write_notification_single(True), allow_notification_write=True, retries=2)
        assert sim.write_addrs == [sim.state.address]  # one attempt, concrete ADR
        for forbidden in (0xE4, 0x6A, 0x61, 0xE0):  # unlock / counter / address instructions stay unreachable
            with pytest.raises(ForbiddenInstruction):
                await conn.request(m.Request(forbidden, b"", lambda d: None, True, "notification"), allow_notification_write=True)
    finally:
        await conn.close()
        await sim.stop()


async def test_error_replies_carry_their_payload_so_only_a_clean_ack02_is_unsupported():
    sim, conn = await make()
    try:
        sim.error_replies[0x16] = (2, b"")
        with pytest.raises(DeviceError) as err:
            await conn.request(m.read_single_notification_config())
        assert err.value.ack == 2 and err.value.payload == b"" and err.value.unsupported
        sim.error_replies[0x16] = (2, b"\x00")
        from custom_components.quido_spinel.protocol.tcp import RequestTimeout

        # review fix 01: an error reply with a payload violates the error schema, so it is discarded (not delivered)
        with pytest.raises(RequestTimeout):
            await conn.request(m.read_single_notification_config())
        for ack in (1, 3, 4, 5, 6):
            sim.error_replies[0x16] = (ack, b"")
            with pytest.raises(DeviceError) as err:
                await conn.request(m.read_single_notification_config())
            assert not err.value.unsupported
    finally:
        await conn.close()
        await sim.stop()
