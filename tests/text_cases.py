"""Plain-data cases for the translated import/replacement wording (shared by the golden recorder and the tests).

The golden strings in ``tests/fixtures/text_golden.json`` were recorded from the pre-translation implementation
(commit edac30e, hard-coded Python tables) for these exact cases; the translated implementation must reproduce them byte for byte.
"""

from __future__ import annotations

from types import SimpleNamespace

ISSUE_CODES: dict[str, tuple[str, dict]] = {
    "file_too_large": ("", {"limit": 262144}),
    "yaml_syntax": ("", {"line": 3}),
    "empty_document": ("", {}),
    "duplicate_key": ("", {"key": "channel_001", "line": 7}),
    "unsafe_tag": ("", {"line": 2}),
    "unsafe_anchor": ("", {"line": 2}),
    "unsafe_alias": ("", {"line": 4}),
    "unsafe_complex_key": ("", {"line": 5}),
    "unsafe_bad_key": ("", {"line": 6}),
    "unsafe_too_complex": ("", {"line": 8}),
    "not_mapping": ("inputs", {}),
    "missing_key": ("format_version", {}),
    "unknown_key": ("inputs.channel_001.bogus", {}),
    "not_for_profile": ("inputs.channel_001.counter", {}),
    "wrong_type": ("inputs", {"expected": "mapping"}),
    "out_of_range": ("inputs.channel_001.gestures.hold_ms", {"lo": 250, "hi": 5000, "step": 50}),
    "bad_value": ("inputs.channel_001.profile", {"allowed": "binary, counter, gestures"}),
    "bad_text": ("inputs.channel_001.name", {"limit": 64}),
    "unsupported_version": ("format_version", {"supported": "1"}),
    "bad_channel_key": ("inputs.foo", {"lo": 1, "hi": 128}),
    "duplicate_item": ("inputs.channel_001.gestures.x", {}),
    "counter_channel": ("inputs.channel_009", {"limit": 4}),
    "coefficient": ("inputs.channel_001.counter.coefficient", {}),
    "coefficient_without_unit": ("inputs.channel_001.counter.coefficient", {}),
    "edge_without_management": ("inputs.channel_001.counter.edge", {}),
    "area_missing": ("inputs.channel_001.area", {"area": "Garage"}),
    "area_ambiguous": ("inputs.channel_001.area", {"area": "Hall"}),
    "device_missing": ("inputs.channel_001", {}),
    "entry_not_loaded": ("", {}),
    "store_problem": ("", {}),
    "pulse_running": ("outputs.channel_002", {}),
    "device_offline": ("outputs.channel_002", {}),
    "hw_notifications": ("", {}),
    "hw_counter_edge": ("", {"channels": "1, 3"}),
    "hw_output_reapply": ("", {"channels": "2"}),
}

NOTE_CODES: dict[str, dict] = {
    "settings": {},
    "profile": {"old": "binary", "new": "counter"},
    "type": {"old": "switch", "new": "light"},
    "domain": {"old": "binary_sensor", "new": "sensor"},
    "counter_kept": {},
    "metrology": {},
    "edge_write": {"edge": "rising"},
    "output_reset": {},
    "name": {"old": "Front door", "new": "Back door"},
    "area": {"old": "Kitchen", "new": "Hall"},
}

# issue specs are [code, path, {params}]
EXTRA_ISSUES: dict[str, list] = {
    "unknown_code": ["totally_new_code", "inputs.x", {}],
    "empty_path": ["unknown_key", "", {}],
    "path_with_braces": ["unknown_key", "inputs.{x}.{0}.{path}", {}],
    "param_with_braces": ["area_missing", "inputs.channel_001.area", {"area": "{path} {line}"}],
    "missing_param": ["duplicate_key", "", {}],
    "missing_param_range": ["out_of_range", "inputs.x", {"lo": 1}],
    "bad_format_spec": ["bad_channel_key", "inputs.foo", {"lo": "a", "hi": "b"}],
    "positional_braces": ["wrong_type", "{}", {"expected": "{0}"}],
}


def all_issue_specs() -> dict[str, list]:
    out = {f"code_{code}": [code, path, params] for code, (path, params) in ISSUE_CODES.items()}
    out.update({f"extra_{k}": v for k, v in EXTRA_ISSUES.items()})
    return out


def issue_lists() -> dict[str, tuple[list[list], int | None]]:
    specs = list(all_issue_specs().values())
    many = [["unknown_key", f"inputs.k{i}", {}] for i in range(40)]
    return {
        "empty": ([], None),
        "one": (specs[:1], None),
        "all": (specs, None),
        "exactly_25": (many[:25], None),
        "exactly_26": (many[:26], None),
        "forty": (many, None),
        "limit_2": (specs, 2),
        "limit_0": (specs[:3], 0),
    }


def _line(kind: str, channel: int, notes: list[list]) -> dict:
    return {"kind": kind, "channel": channel, "notes": notes}


def import_plans() -> dict[str, dict]:
    base = dict(counts=(8, 8), applied_inputs=2, applied_outputs=1, unchanged=3, omitted_inputs=[], omitted_outputs=[], lines=[], warnings=[], has_changes=True)
    all_notes = [[c, p] for c, p in NOTE_CODES.items()]
    return {
        "plain_changes": {**base},
        "no_changes": {**base, "has_changes": False, "applied_inputs": 0, "applied_outputs": 0, "unchanged": 5},
        "omitted_both": {**base, "omitted_inputs": [9, 10], "omitted_outputs": [12]},
        "omitted_inputs_only": {**base, "counts": (4, 4), "omitted_inputs": [5, 6, 7]},
        "omitted_outputs_only": {**base, "counts": (4, 4), "omitted_outputs": [5]},
        "every_note": {**base, "lines": [_line("input", 1, all_notes), _line("output", 2, all_notes)]},
        "empty_old_new_become_none": {
            **base,
            "lines": [
                _line("input", 1, [["name", {"old": "", "new": "X"}], ["area", {"old": "Kitchen", "new": ""}]]),
                _line("output", 3, [["profile", {"old": "", "new": ""}], ["type", {"old": "", "new": "pulse"}]]),
            ],
        },
        "braces_in_values": {
            **base,
            "lines": [_line("input", 1, [["name", {"old": "{x}", "new": "{0} {new}"}], ["area", {"old": "{", "new": "}"}]])],
            "warnings": [["hw_counter_edge", "", {"channels": "{x}"}], ["area_missing", "{path}", {"area": "{area}"}]],
        },
        "warnings_all": {
            **base,
            "warnings": [["hw_notifications", "", {}], ["hw_counter_edge", "", {"channels": "1, 2"}], ["hw_output_reapply", "", {"channels": "3"}]],
        },
        "warnings_with_no_changes": {**base, "has_changes": False, "warnings": [["hw_notifications", "", {}]]},
        "line_without_notes": {**base, "lines": [_line("input", 4, [])]},
        "everything": {
            **base,
            "counts": (4, 2),
            "omitted_inputs": [5],
            "omitted_outputs": [3, 4],
            "lines": [_line("input", 1, all_notes), _line("output", 2, [["settings", {}]])],
            "warnings": [["hw_notifications", "", {}], ["hw_output_reapply", "", {"channels": "2"}]],
        },
    }


def replacement_plans() -> dict[str, dict]:
    def diff(o, n):
        return {"common": min(o, n), "new": list(range(o + 1, n + 1)), "missing": list(range(n + 1, o + 1))}

    def plan(old, new, **kw):
        d = dict(
            old_counts=old, new_counts=new, old_model="Quido ETH 8/8", new_model="Quido ETH 8/8", same_model=old == new,
            inputs=diff(old[0], new[0]), outputs=diff(old[1], new[1]), temperatures=diff(old[2], new[2]),
            restore_outputs=[], notifications_automatic=False, managed_counters=[], counter_inputs=[], counter_missing=[],
            host="127.0.0.1", port=10001, blocked=None, token="t",
        )
        d.update(kw)
        return d

    return {
        "same_plain": plan((8, 8, 0), (8, 8, 0)),
        "same_with_thermometers": plan((4, 4, 2), (4, 4, 2)),
        "bigger_target": plan((4, 4, 0), (8, 8, 2), same_model=False, new_model="Quido ETH 8/8"),
        "smaller_target": plan((8, 8, 2), (4, 2, 0), same_model=False, new_model="Quido ETH 4/2"),
        "unknown_models": plan((8, 8, 0), (8, 8, 0), old_model=None, new_model=None),
        "restore_mixed": plan((8, 8, 0), (8, 8, 0), restore_outputs=[(1, True), (2, False), (3, True)]),
        "restore_all_on": plan((8, 8, 0), (8, 8, 0), restore_outputs=[(5, True)]),
        "restore_all_off": plan((8, 8, 0), (8, 8, 0), restore_outputs=[(5, False)]),
        "notifications": plan((8, 8, 0), (8, 8, 0), notifications_automatic=True),
        "managed_counters": plan((8, 8, 0), (8, 8, 0), managed_counters=[1, 2]),
        "counters": plan((8, 8, 0), (8, 8, 0), counter_inputs=[1, 3]),
        "counters_missing": plan((8, 8, 0), (4, 8, 0), same_model=False, counter_missing=[7, 8]),
        "everything": plan(
            (8, 8, 2), (4, 12, 0), same_model=False, restore_outputs=[(1, True), (2, False)], notifications_automatic=True,
            managed_counters=[1], counter_inputs=[2], counter_missing=[5, 6],
        ),
        "braces_in_values": plan((8, 8, 0), (8, 8, 0), old_model="{old_in}", new_model="{x}", host="{host}"),
    }


def build_issue(spec, Issue):
    code, path, params = spec
    return Issue(code, path, tuple(sorted(params.items())))


def build_import_plan(spec: dict, Issue):
    lines = [
        SimpleNamespace(kind=ln["kind"], channel=ln["channel"], notes=[(c, tuple(sorted(p.items()))) for c, p in ln["notes"]])
        for ln in spec["lines"]
    ]
    return SimpleNamespace(
        counts=tuple(spec["counts"]), applied_inputs=spec["applied_inputs"], applied_outputs=spec["applied_outputs"], unchanged=spec["unchanged"],
        omitted_inputs=list(spec["omitted_inputs"]), omitted_outputs=list(spec["omitted_outputs"]), lines=lines,
        warnings=[build_issue(w, Issue) for w in spec["warnings"]], has_changes=spec["has_changes"],
    )


def build_replacement_plan(spec: dict, ReplacementPlan, ChannelDiff):
    d = dict(spec)
    for k in ("inputs", "outputs", "temperatures"):
        v = d[k]
        d[k] = ChannelDiff(v["common"], tuple(v["new"]), tuple(v["missing"]))
    for k in ("restore_outputs",):
        d[k] = tuple(tuple(x) for x in d[k])
    for k in ("old_counts", "new_counts", "managed_counters", "counter_inputs", "counter_missing"):
        d[k] = tuple(d[k])
    return ReplacementPlan(old_fp="a", new_fp="b", **d)
