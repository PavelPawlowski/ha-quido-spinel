"""channels.schema.json (VS Code) and the real parser must give the same verdict; examples validate against both.

Needs the ``jsonschema`` package (not a Home Assistant dependency): the test is skipped without it. Run with e.g.
``PYTHONPATH=/usr/lib/python3/dist-packages`` when it is only installed system-wide.
"""

import copy
import json
import pathlib
import random

import pytest
import yaml

jsonschema = pytest.importorskip("jsonschema")

from custom_components.quido_spinel import yaml_io as y  # noqa: E402
from tests.keyed import keyed, nest_input, nest_output  # noqa: E402
from tests.schema_builder import build  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA_FILE = ROOT / "custom_components" / "quido_spinel" / "channels.schema.json"
CLASSES = ["door", "motion", "window", "smoke"]


@pytest.fixture(scope="module")
def schema():
    return json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def validator(schema):
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


def parser_ok(doc) -> bool:
    try:
        y.validate_document(doc, CLASSES)
    except y.DocumentError:
        return False
    return True


def base_in(profile="binary", **kw):
    r = {"channel": 1, "name": "", "area": "", "profile": profile}
    r.update(kw)
    return r


def base_out(otype="switch", **kw):
    r = {"channel": 1, "name": "", "area": "", "type": otype}
    r.update(kw)
    return r


def wrap(inputs=None, outputs=None, **top):
    """Flat rows (channel/name/area/profile/options) -> a keyed, nested document."""
    d = keyed(inputs, outputs)
    d.update(top)
    return d


FULL = [
    wrap([base_in("binary", device_class="door", binary_delay_ms=250, binary_delay_mode="restart", invert=True)]),
    wrap([base_in("gestures", max_clicks=3, hold_ms=300, gap_ms=150, gesture_format="home_assistant")]),
    wrap([base_in("counter", sensors=["total", "rate"], unit_kind="energy", coefficient=1000, max_rate_hz=20, rate_window_s=120, counter_management="managed", counter_edge="both")]),
    wrap([base_in("counter")]),
    wrap(outputs=[base_out(t, channel=i) for i, t in enumerate(("switch", "light", "fan", "siren", "valve"), 1)]),
    wrap(outputs=[base_out("button", pulse_s=1.5, pulse_mode="restart")]),
    wrap(outputs=[base_out("switch", authority="device")]),
    wrap(),
    wrap([], []),
    {"format_version": 1, "inputs": {}, "outputs": {}},
    wrap([base_in("binary", channel=255), base_in("gestures", channel=61), base_in("counter", channel=60)]),
    wrap(outputs=[base_out("button", channel=127)]),
    wrap([base_in(p, invert=True, channel=i) for i, p in enumerate(("binary", "gestures", "counter"), 1)]),
]
BAD = [
    {},
    {"inputs": []},
    {"format_version": 2},
    {"format_version": "1"},
    {"format_version": True},
    {"format_version": 1, "extra": 1},
    {"format_version": 1, "inputs": []},
    {"format_version": 1, "outputs": []},
    {"format_version": 1, "inputs": [{"channel": 1, "name": "", "area": "", "profile": "binary"}]},
    {"format_version": 1, "outputs": [{"channel": 1, "name": "", "area": "", "type": "switch"}]},
    {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary"}}},
    {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {}, "gestures": {}}}},
    {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "gestures": {}}}},
    {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {}, "device_class": "door"}}},
    {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": {"invert": True}}}},
    {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "binary", "binary": None}}},
    {"format_version": 1, "inputs": {"channel_001": {"channel": 1, "name": "", "area": "", "profile": "binary", "binary": {}}}},
    {"format_version": 1, "inputs": {"channel_001": {"name": "", "area": "", "profile": "counter", "counter": {}}, "channel_061": {"name": "", "area": "", "profile": "counter", "counter": {}}}},
    {"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "switch"}}},
    {"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "switch", "authority": "ha"}}},
    {"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "switch", "switch": {}, "button": {}}}},
    {"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "button", "switch": {}}}},
    {"format_version": 1, "outputs": {"channel_001": {"name": "", "area": "", "type": "button", "button": {"authority": "ha"}}}},
    *({"format_version": 1, "inputs": {k: {"name": "", "area": "", "profile": "binary", "binary": {}}}} for k in ("1", "channel_1", "channel_01", "channel_0001", "Channel_001", "channel_000", "channel_256", "channel_001 ", "channel_٠٠١", "ch_001")),
    *({"format_version": 1, "outputs": {k: {"name": "", "area": "", "type": "switch", "switch": {}}}} for k in ("channel_000", "channel_128", "channel_255", "1", "channel_01")),
    wrap([{"channel": 1, "name": "", "area": ""}]),
    wrap([base_in("binary", hold_ms=250)]),
    wrap([base_in("gestures", device_class="door")]),
    wrap([base_in("binary", device_class="bogus")]),
    wrap([base_in("binary", device_class=None)]),
    wrap([base_in("binary", binary_delay_ms=125)]),
    wrap([base_in("binary", binary_delay_ms=10050)]),
    wrap([base_in("binary", name=None)]),
    wrap([base_in("binary", name=" x")]),
    wrap([base_in("binary", area="x\ny")]),
    wrap([base_in("binary", invert="yes")]),
    wrap([base_in("gestures", max_clicks=0)]),
    wrap([base_in("gestures", hold_ms=45)]),
    wrap([base_in("gestures", hold_ms=255)]),
    wrap([base_in("gestures", gap_ms=1010)]),
    wrap([base_in("gestures", gesture_format="x")]),
    wrap([base_in("counter", unit_kind="energy")]),
    wrap([base_in("counter", coefficient=2)]),
    wrap([base_in("counter", unit_kind="none", coefficient=2)]),
    wrap([base_in("counter", unit_kind="energy", coefficient=0)]),
    wrap([base_in("counter", counter_management="managed")]),
    wrap([base_in("counter", counter_edge="rising")]),
    wrap([base_in("counter", counter_management="preserve", counter_edge="rising")]),
    wrap([base_in("counter", sensors=["total", "total"])]),
    wrap([base_in("counter", sensors=["nope"])]),
    wrap([base_in("counter", rate_window_s=5)]),
    wrap([base_in("counter", max_rate_hz=0)]),
    wrap([base_in("counter", channel=61)]),
    wrap([base_in("binary", channel=0)]),
    wrap([base_in("binary", channel=256)]),
    wrap([base_in("binary", channel="1")]),
    wrap([base_in("binary", channel=True)]),
    wrap([base_in("counter", channel=255)]),
    wrap(outputs=[base_out("button", authority="ha")]),
    wrap(outputs=[base_out("switch", pulse_s=1)]),
    wrap(outputs=[base_out("switch", pulse_mode="wait")]),
    wrap(outputs=[base_out("button", pulse_s=0.4)]),
    wrap(outputs=[base_out("button", pulse_s=128)]),
    wrap(outputs=[base_out("button", pulse_s=0.75)]),
    wrap(outputs=[base_out("nope")]),
    wrap(outputs=[base_out("switch", channel=128)]),
    wrap(outputs=[{"channel": 1, "name": "", "area": ""}]),
    wrap(outputs=[base_out("switch", authority=None)]),
    wrap(outputs=["x"]),
]


@pytest.mark.parametrize("doc", FULL)
def test_valid_documents_pass_both(validator, doc):
    assert not list(validator.iter_errors(doc)) and parser_ok(doc)


@pytest.mark.parametrize("doc", BAD)
def test_invalid_documents_fail_both(validator, doc):
    assert list(validator.iter_errors(doc)) and not parser_ok(doc)


def test_whole_floats_are_integers_in_both(validator):
    doc = wrap([base_in("binary", binary_delay_ms=250.0)])
    assert not list(validator.iter_errors(doc)) and parser_ok(doc)


def test_differential_fuzz_schema_equals_parser(validator):
    rng = random.Random(97)
    pools = {
        "channel": [0, 1, 2, 60, 61, 127, 128, 255, 256, "1", True, None, 1.0],
        "name": ["", "a", " a", "a ", "ž", None, 1, "x" * 255, "x" * 256, "a\tb"],
        "area": ["", "Kitchen", None, "x\u0000"],
        "profile": ["binary", "gestures", "counter", "x", None],
        "invert": [True, False, "no", None, 0],
        "device_class": ["none", "door", "bogus", None, 3],
        "binary_delay_ms": [0, 50, 125, 10000, 10050, -50, 250.0, 250.5, True, None],
        "binary_delay_mode": ["fixed", "restart", "x", None],
        "max_clicks": [0, 1, 10, 11, 4.0, True, None],
        "hold_ms": [40, 50, 255, 250, 10000, 10010, None],
        "gap_ms": [40, 50, 1000, 1010, 205, None],
        "gesture_format": ["quido", "home_assistant", "x", None],
        "sensors": [[], ["total"], ["total", "raw"], ["raw", "raw"], ["x"], "total", None],
        "unit_kind": ["none", "energy", "volume", "x", None],
        "coefficient": [1, 0.5, 0, -1, "1", None, True, 1e9],
        "max_rate_hz": [0.001, 0.0005, 50, 10000, 10001, None, True],
        "rate_window_s": [9, 10, 3600, 3601, 60.0, None],
        "counter_management": ["preserve", "managed", "x", None],
        "counter_edge": ["rising", "falling", "both", "x", None],
        "type": ["switch", "light", "button", "valve", "x", None],
        "authority": ["ha", "device", "x", None],
        "pulse_s": [0.5, 0.4, 0.75, 1, 127.5, 128, None, True],
        "pulse_mode": ["wait", "restart", "x", None],
    }
    in_keys = [k for k in pools if k not in ("type", "authority", "pulse_s", "pulse_mode")]
    out_keys = ["channel", "name", "area", "type", "authority", "pulse_s", "pulse_mode"]
    checked = valid = 0
    for _ in range(6000):
        inp = rng.random() < 0.5
        keys = in_keys if inp else out_keys
        rec = {}
        for k in keys:
            if k in ("channel", "name", "area", "profile", "type") and rng.random() < 0.9 or rng.random() < 0.35:
                rec[k] = rng.choice(pools[k]) if rng.random() < 0.5 else {"channel": 1, "name": "", "area": "", "profile": rng.choice(["binary", "gestures", "counter"]), "type": rng.choice(["switch", "button"])}[k] if k in ("channel", "name", "area", "profile", "type") else rng.choice(pools[k])
        doc = wrap([rec]) if inp else wrap(outputs=[rec])
        kind = "inputs" if inp else "outputs"
        (k, nested), = doc[kind].items()
        if isinstance(nested, dict):  # structural mutations of the keyed shape: foreign/extra/missing section, flat option, bad key
            r = rng.random()
            sections = ["binary", "gestures", "counter"] if inp else ["switch", "button", "valve"]
            if r < 0.12:
                nested[rng.choice(sections)] = {}
            elif r < 0.22:
                for sec in sections:
                    nested.pop(sec, None)
            elif r < 0.32:
                nested["hold_ms" if inp else "pulse_s"] = 250
            elif r < 0.40:
                nested["invert" if inp else "authority"] = True
            elif r < 0.48:
                doc[kind] = {rng.choice(["1", "channel_1", "channel_0001", "CHANNEL_001", "channel_000", "channel_٠٠١"]): nested}
        s_ok = not list(validator.iter_errors(doc))
        p_ok = parser_ok(copy.deepcopy(doc))
        assert s_ok == p_ok, (doc, [e.message for e in validator.iter_errors(doc)])
        checked += 1
        valid += s_ok
    assert valid > 150, valid  # the fuzz really reaches valid documents


def test_committed_schema_equals_the_builder_output(schema):
    from homeassistant.components.binary_sensor import BinarySensorDeviceClass

    assert schema == build([c.value for c in BinarySensorDeviceClass])


def test_shipped_documentation_examples_validate(validator):
    for rel in ("docs/examples/channels-example.yaml",):
        p = ROOT / rel
        if not p.exists():
            pytest.skip(f"{rel} not yet written")
        doc = yaml.safe_load(p.read_text(encoding="utf-8"))
        assert not list(validator.iter_errors(doc)) and parser_ok(doc)


def test_vscode_example_points_at_the_shipped_schema_and_the_example_yaml_modeline_resolves():
    settings = json.loads((ROOT / "docs/examples/vscode-settings.json").read_text(encoding="utf-8"))
    (schema_path, patterns), = settings["yaml.schemas"].items()
    assert (ROOT / schema_path).resolve() == SCHEMA_FILE.resolve()
    assert any(p.endswith("channels-example.yaml") for p in patterns) and "quido-channels*.yaml" in patterns
    first = (ROOT / "docs/examples/channels-example.yaml").read_text(encoding="utf-8").splitlines()[0]
    rel = first.split("$schema=")[1]
    assert ((ROOT / "docs/examples") / rel).resolve() == SCHEMA_FILE.resolve()


def test_example_covers_every_profile_and_the_button_type():
    doc = yaml.safe_load((ROOT / "docs/examples/channels-example.yaml").read_text(encoding="utf-8"))
    assert {r["profile"] for r in doc["inputs"].values()} == set(y.INPUT_KEYS)
    assert {r["type"] for r in doc["outputs"].values()} >= {"switch", "button"}
    assert all(k in doc["inputs"] and doc["inputs"][k][doc["inputs"][k]["profile"]] is not None for k in ("channel_001", "channel_002", "channel_003"))


NEWLINE_KEYS = ["channel_001\n", "channel_127\n", "channel_255\n", "\nchannel_001", "channel_001\r\n", "channel_001\n\n"]


@pytest.mark.parametrize("k", NEWLINE_KEYS)
def test_keys_with_newlines_are_rejected_by_schema_and_parser_alike(validator, k):
    rin = {"name": "", "area": "", "profile": "binary", "binary": {}}
    rout = {"name": "", "area": "", "type": "switch", "switch": {}}
    for doc in ({"format_version": 1, "inputs": {k: rin}}, {"format_version": 1, "outputs": {k: rout}}):
        assert list(validator.iter_errors(doc)) and not parser_ok(doc)


@pytest.mark.parametrize("k", ["channel_001", "channel_127", "channel_255"])
def test_exact_keys_are_accepted_by_schema_and_parser_alike(validator, k):
    doc = {"format_version": 1, "inputs": {k: {"name": "", "area": "", "profile": "binary", "binary": {}}}}
    assert not list(validator.iter_errors(doc)) and parser_ok(doc)
    if k != "channel_255":
        doc = {"format_version": 1, "outputs": {k: {"name": "", "area": "", "type": "switch", "switch": {}}}}
        assert not list(validator.iter_errors(doc)) and parser_ok(doc)


@pytest.mark.parametrize("field", ["name", "area"])
@pytest.mark.parametrize("v", ["a\n", "\n", "a\n\n", "a\r\n", "a\nb"])
def test_text_values_with_newlines_are_rejected_by_schema_and_parser_alike(validator, field, v):
    rec = {"name": "", "area": "", "profile": "binary", "binary": {}, field: v}
    doc = {"format_version": 1, "inputs": {"channel_001": rec}}
    assert list(validator.iter_errors(doc)) and not parser_ok(doc)


@pytest.mark.parametrize("k", ["channel_060\n", "channel_061\n", "channel_100\n", "channel_128\n"])
def test_newline_suffix_is_rejected_in_every_key_range_incl_the_counter_split(validator, k):
    # 060/061 are the boundary between the two input key patterns; 127/128 the output upper bound
    for kind, rec in (("inputs", {"name": "", "area": "", "profile": "binary", "binary": {}}), ("outputs", {"name": "", "area": "", "type": "switch", "switch": {}})):
        doc = {"format_version": 1, kind: {k: rec}}
        assert list(validator.iter_errors(doc)) and not parser_ok(doc)
    doc = {"format_version": 1, "inputs": {k: {"name": "", "area": "", "profile": "counter", "counter": {}}}}
    assert list(validator.iter_errors(doc)) and not parser_ok(doc)


def test_every_schema_pattern_is_valid_ecmascript_and_rejects_trailing_newline_there_too(schema):
    """VS Code validates with an ECMAScript engine: run the shipped patterns through node (skipped only if node is absent)."""
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    pats: list[str] = []

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "pattern" and isinstance(v, str):
                    pats.append(v)
                elif k == "patternProperties":
                    pats.extend(v)
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(schema)
    assert len(set(pats)) >= 4
    script = (
        "const p=JSON.parse(require('fs').readFileSync(0,'utf8'));const out={};"
        "for(const s of p){const r=new RegExp(s,'u');out[s]=['channel_001','channel_001\\n','channel_127','channel_127\\n','channel_255','channel_255\\n','channel_060\\n','channel_061\\n','a','a\\n','','\\n',' a','a\\tb'].map(t=>r.test(t));}"
        "console.log(JSON.stringify(out));"
    )
    res = subprocess.run([node, "-e", script], input=json.dumps(sorted(set(pats))), capture_output=True, text=True, check=True, timeout=30)  # noqa: S603
    verdict = json.loads(res.stdout)
    import re

    samples = ["channel_001", "channel_001\n", "channel_127", "channel_127\n", "channel_255", "channel_255\n", "channel_060\n", "channel_061\n", "a", "a\n", "", "\n", " a", "a\tb"]
    for pat, js in verdict.items():
        py = [re.search(pat, t) is not None for t in samples]
        assert js == py, (pat, dict(zip(samples, zip(js, py, strict=True), strict=True)))
        for t, ok_ in zip(samples, js, strict=True):
            if t.endswith("\n"):
                assert not ok_, (pat, t)
