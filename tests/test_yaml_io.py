"""Pure YAML layer: safe loading, strict structure, export (no Home Assistant needed beyond the package import)."""

import pytest

from custom_components.quido_spinel import yaml_io as y

CL = ["door", "motion"]


def codes(text):
    with pytest.raises(y.DocumentError) as e:
        y.parse_channels_yaml(text, CL)
    return [i.code for i in e.value.issues]


def test_minimal_valid_documents_and_defaults_are_documented_values():
    d = y.parse_channels_yaml('format_version: 1\ninputs:\n  channel_003: {name: "Ž", area: "", profile: gestures, gestures: {}}\n', CL)
    o = d.inputs[3].options
    assert o == {"profile": "gestures", "invert": False, "max_clicks": 4, "hold_ms": 250, "gap_ms": 200, "gesture_format": "quido"}
    assert d.inputs[3].name == "Ž"


def test_absent_and_null_are_different_and_null_is_never_accepted():
    assert codes('format_version: 1\ninputs:\n  channel_001: {name: "", profile: binary, binary: {}}\n') == ["missing_key"]
    assert "wrong_type" in codes('format_version: 1\ninputs:\n  channel_001: {name: null, area: "", profile: binary, binary: {}}\n')
    assert "wrong_type" in codes('format_version: 1\ninputs:\n  channel_001: {name: "", area: ~, profile: binary, binary: {}}\n')


def test_unquoted_yaml_one_one_booleans_are_not_text():
    assert "wrong_type" in codes('format_version: 1\ninputs:\n  channel_001: {name: no, area: "", profile: binary, binary: {}}\n')


@pytest.mark.parametrize(
    "text,code",
    [
        ("format_version: !!python/name:os.system 1", "unsafe_tag"),
        ("a: &x [1]\nb: *x", "unsafe_anchor"),
        ("format_version: 1\ninputs: !!seq []", "unsafe_tag"),
        ("format_version: 1\nformat_version: 1", "duplicate_key"),
        ("? [1]\n: 2", "unsafe_complex_key"),
        ("<<: {a: 1}", "yaml_syntax"),
        ("1: 2", "unsafe_bad_key"),
        ("", "empty_document"),
        ("a: 1\n---\nb: 2", "yaml_syntax"),
        ("[" * 5000, "yaml_syntax"),
        ("format_version: 1\x00", "yaml_syntax"),
    ],
)
def test_unsafe_constructs_are_rejected_with_a_specific_code(text, code):
    assert codes(text)[0] == code


def test_size_and_node_budget():
    assert codes("a: " + "x" * (y.MAX_BYTES + 1)) == ["file_too_large"]
    many = "format_version: 1\ninputs:\n" + "".join(f"  k{i}: {{}}\n" for i in range(y.MAX_NODES + 5))
    assert codes(many) == ["unsafe_too_complex"]


def test_unknown_and_foreign_profile_keys_are_distinguished():
    c = codes('format_version: 1\ninputs:\n  channel_001: {name: "", area: "", profile: binary, binary: {hold_ms: 250, bogus: 1}}\n')
    assert sorted(c) == ["not_for_profile", "unknown_key"]


def test_export_is_valid_input_and_contains_only_the_permitted_keys():
    row = y.input_row(5, {"profile": "counter", "unit_kind": "energy", "coefficient": 2, "counter_generation": 4, "counter_management": "managed", "counter_edge": "both"}, "N", "A")
    text = y.dump_yaml([row], [y.output_row(1, {"type": "button", "pulse_s": 2, "mode_epoch": 9}, "", "")])
    assert "generation" not in text and "epoch" not in text
    d = y.parse_channels_yaml(text, CL)
    assert d.inputs[5].options["counter_edge"] == "both" and d.outputs[1].options["pulse_s"] == 2.0


def test_text_values_with_special_characters_round_trip():
    for name in ("no", "123", "a: b", "# x", "ř 🙂", "'q'", "yes"):
        text = y.dump_yaml([y.input_row(1, {}, name, "")], [])
        assert y.parse_channels_yaml(text, CL).inputs[1].name == name
