"""Keyed/nested YAML format: channel_NNN keys, profile/type dictated same-named sections, old arrays refused."""

import pytest
import yaml

from custom_components.quido_spinel import yaml_io as y
from tests.keyed import key, keyed

CL = ["door", "motion"]


def codes(text_or_doc):
    text = text_or_doc if isinstance(text_or_doc, str) else yaml.safe_dump(text_or_doc, sort_keys=False)
    with pytest.raises(y.DocumentError) as e:
        y.parse_channels_yaml(text, CL)
    return [i.code for i in e.value.issues]


def ok(doc):
    return y.parse_channels_yaml(yaml.safe_dump(doc, sort_keys=False), CL)


def base(profile="binary", **kw):
    return {"channel": 1, "name": "", "area": "", "profile": profile, **kw}


def obase(otype="switch", **kw):
    return {"channel": 1, "name": "", "area": "", "type": otype, **kw}


def test_keyed_minimal_documents_parse_with_documented_defaults():
    d = ok(keyed([base("gestures", channel=3, name="Ž")]))
    assert d.inputs[3].options == {"profile": "gestures", "invert": False, "max_clicks": 4, "hold_ms": 250, "gap_ms": 200, "gesture_format": "quido"}
    assert d.inputs[3].name == "Ž"
    d = ok(keyed(None, [obase("button", channel=127)]))
    assert d.outputs[127].options["pulse_s"] == 0.5 and d.outputs[127].options["type"] == "button"


@pytest.mark.parametrize(
    "doc",
    [
        {"format_version": 1, "inputs": [{"channel": 1, "name": "", "area": "", "profile": "binary"}]},
        {"format_version": 1, "outputs": [{"channel": 1, "name": "", "area": "", "type": "switch"}]},
        {"format_version": 1, "inputs": []},
        {"format_version": 1, "outputs": []},
    ],
)
def test_old_array_shape_is_refused(doc):
    assert codes(doc) == ["wrong_type"]


@pytest.mark.parametrize(
    "k", ["1", "channel_1", "channel_01", "channel_0001", "Channel_001", "channel_000", "channel_256", "channel_1x1", "channel-001", " channel_001", "channel_٠٠١", "ch_001", ""]
)
def test_non_canonical_or_out_of_range_input_keys_are_refused(k):
    rec = keyed([base()])["inputs"]["channel_001"]
    assert codes({"format_version": 1, "inputs": {k: rec}}) == ["bad_channel_key"]


@pytest.mark.parametrize("n", [1, 60, 61, 255])
def test_input_range_edges_valid(n):
    assert n in ok(keyed([base("binary", channel=n)])).inputs


@pytest.mark.parametrize("k", ["channel_128", "channel_200", "channel_000", "channel_999"])
def test_output_upper_bound_is_127(k):
    rec = keyed(None, [obase()])["outputs"]["channel_001"]
    assert codes({"format_version": 1, "outputs": {k: rec}}) == ["bad_channel_key"]
    assert 127 in ok(keyed(None, [obase(channel=127)])).outputs


def test_counter_only_on_first_sixty_inputs():
    assert 60 in ok(keyed([base("counter", channel=60)])).inputs
    assert codes(keyed([base("counter", channel=61)])) == ["counter_channel"]


def test_profile_dictates_exactly_the_matching_section():
    assert codes(keyed([base("binary")])["inputs"] and {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary"}}}) == ["missing_key"]
    mismatch = {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "gestures": {}}}}
    assert sorted(codes(mismatch)) == ["missing_key", "not_for_profile"]
    extra = {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {}, "counter": {}}}}
    assert codes(extra) == ["not_for_profile"]
    assert codes({"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {}, "bogus": {}}}}) == ["unknown_key"]


def test_options_must_be_inside_their_section_and_foreign_options_refused():
    flat = {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {}, "device_class": "door"}}}
    assert codes(flat) == ["not_for_profile"]
    foreign = {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {"hold_ms": 250}}}}
    assert codes(foreign) == ["not_for_profile"]
    unknown = {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {"zzz": 1}}}}
    assert codes(unknown) == ["unknown_key"]


def test_invert_is_common_to_every_profile_and_preserved():
    for p in ("binary", "gestures", "counter"):
        assert ok(keyed([base(p, invert=True)])).inputs[1].options["invert"] is True
    assert codes({"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {"invert": True}}}}) == ["not_for_profile"]


def test_output_type_dictates_same_named_section():
    for t in ("switch", "light", "fan", "siren", "valve", "button"):
        assert 1 in ok(keyed(None, [obase(t)])).outputs
    assert sorted(codes({"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "button", "switch": {}}}})) == ["missing_key", "not_for_profile"]
    assert sorted(codes({"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "switch", "authority": "ha"}}})) == ["missing_key", "not_for_profile"]
    assert codes({"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "button", "button": {"authority": "ha"}}}}) == ["not_for_profile"]
    assert codes({"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "switch", "switch": {"pulse_s": 1}}}}) == ["not_for_profile"]


def test_every_option_and_default_is_kept():
    d = ok(keyed([base("counter", sensors=["rate", "total"], unit_kind="energy", coefficient=2, counter_management="managed", counter_edge="both", max_rate_hz=7, rate_window_s=30)]))
    o = d.inputs[1].options
    assert (o["sensors"], o["coefficient"], o["counter_edge"], o["max_rate_hz"], o["rate_window_s"]) == (["total", "rate"], 2.0, "both", 7.0, 30)
    d = ok(keyed([base("binary", device_class="door", binary_delay_ms=250, binary_delay_mode="restart")]))
    assert d.inputs[1].options["binary_delay_ms"] == 250 and d.inputs[1].options["device_class"] == "door"
    d = ok(keyed(None, [obase("button", pulse_s=1.5, pulse_mode="restart"), obase("valve", channel=2, authority="device")]))
    assert d.outputs[1].options["pulse_mode"] == "restart" and d.outputs[2].options["authority"] == "device"


def test_duplicate_keys_anywhere_are_rejected_by_the_parser():
    assert codes('format_version: 1\ninputs:\n  channel_001: {name: "", area: "", profile: binary, binary: {}}\n  channel_001: {name: "", area: "", profile: binary, binary: {}}\n') == ["duplicate_key"]
    assert codes('format_version: 1\ninputs:\n  channel_001: {name: "", name: "", area: "", profile: binary, binary: {}}\n') == ["duplicate_key"]
    assert codes('format_version: 1\ninputs:\n  channel_001: {name: "", area: "", profile: binary, binary: {device_class: door, device_class: door}}\n') == ["duplicate_key"]
    assert codes('format_version: 1\noutputs:\n  channel_001: {name: "", area: "", type: switch, switch: {}}\n  channel_001: {name: "", area: "", type: switch, switch: {}}\n') == ["duplicate_key"]


@pytest.mark.parametrize(
    "text,code",
    [
        ('format_version: 1\ninputs:\n  channel_001: &a {name: "", area: "", profile: binary, binary: {}}\n', "unsafe_anchor"),
        ('format_version: 1\ninputs:\n  channel_001: !!map {name: "", area: "", profile: binary, binary: {}}\n', "unsafe_tag"),
        ('format_version: 1\ninputs:\n  <<: {channel_001: {}}\n', "yaml_syntax"),  # merge keys fail in the loader already (as in the original)
    ],
)
def test_aliases_tags_merge_keys_still_refused(text, code):
    assert codes(text)[0] == code


def test_export_is_keyed_nested_valid_input_for_every_profile_and_output_type():
    ins = [
        y.input_row(1, {"profile": "binary", "invert": True, "device_class": "door", "binary_delay_ms": 100, "binary_delay_mode": "restart"}, "A", "K"),
        y.input_row(2, {"profile": "gestures", "invert": True, "max_clicks": 3}, "B", ""),
        y.input_row(3, {"profile": "counter", "invert": True, "unit_kind": "energy", "coefficient": 2, "counter_management": "managed", "counter_edge": "both", "counter_generation": 3}, "C", ""),
    ]
    outs = [y.output_row(i, {"type": t, "pulse_s": 2, "mode_epoch": 9}, "", "") for i, t in enumerate(("switch", "light", "fan", "siren", "valve", "button"), 1)]
    text = y.dump_yaml(ins, outs)
    assert "generation" not in text and "epoch" not in text
    raw = yaml.safe_load(text)
    assert list(raw["inputs"]) == ["channel_001", "channel_002", "channel_003"] and list(raw["outputs"])[0] == "channel_001"
    assert raw["inputs"]["channel_001"]["binary"]["device_class"] == "door" and raw["inputs"]["channel_002"]["invert"] is True
    d = y.parse_channels_yaml(text, CL)
    assert d.inputs[3].options["counter_edge"] == "both" and d.outputs[6].options["pulse_s"] == 2.0 and d.inputs[1].options["invert"] is True
    # round trip is exact
    again = y.dump_yaml(
        [y.input_row(r.channel, r.options, r.name, r.area) for r in d.inputs.values()],
        [y.output_row(r.channel, r.options, r.name, r.area) for r in d.outputs.values()],
    )
    assert again == text


def test_more_than_one_hundred_channels_parse_and_round_trip():
    ins = [y.input_row(i, {"profile": "gestures"}, f"n{i}", "") for i in range(1, 256)]
    text = y.dump_yaml(ins, [])
    d = y.parse_channels_yaml(text, CL)
    assert len(d.inputs) == 255 and key(255) in yaml.safe_load(text)["inputs"]


def test_mapping_required_not_scalar_or_null():
    assert codes({"format_version": 1, "inputs": {"channel_001": "x"}}) == ["not_mapping"]
    assert codes({"format_version": 1, "inputs": None}) == ["wrong_type"]
    assert codes({"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": None}}}) == ["not_mapping"]
