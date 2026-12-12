"""A11: EN + CS are complete, equally shaped, placeholder-compatible and cover every key the code uses."""

import json
import pathlib
import re


ROOT = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "quido_spinel"
EN = json.loads((ROOT / "translations" / "en.json").read_text(encoding="utf-8"))
CS = json.loads((ROOT / "translations" / "cs.json").read_text(encoding="utf-8"))


def leaves(d, path=()):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from leaves(v, path + (k,))
        else:
            yield path + (k,), v


def test_en_and_cs_have_identical_key_sets_and_no_empty_strings():
    en, cs = dict(leaves(EN)), dict(leaves(CS))
    assert set(en) == set(cs), sorted(set(en) ^ set(cs))
    assert all(isinstance(v, str) and v.strip() for v in en.values())
    assert all(isinstance(v, str) and v.strip() for v in cs.values())


def test_placeholders_match_between_languages():
    en, cs = dict(leaves(EN)), dict(leaves(CS))
    for key, text in en.items():
        assert sorted(re.findall(r"\{(\w+)\}", text)) == sorted(re.findall(r"\{(\w+)\}", cs[key])), key


def test_czech_is_really_czech_for_user_facing_titles():
    assert CS["config"]["step"]["user"]["title"] == "Přidat Quido ETH"
    assert CS["device"]["input"]["name"] == "Vstup {index}"
    assert CS["device"]["output_switch"]["name"] == "Přepínač {index}"
    assert CS["device"]["output_light"]["name"] == "Světlo {index}"
    assert CS["device"]["output_fan"]["name"] == "Ventilátor {index}"
    assert CS["device"]["output_siren"]["name"] == "Siréna {index}"
    assert CS["device"]["output_valve"]["name"] == "Ventil {index}"
    assert CS["device"]["output_button"]["name"] == "Pulz {index}"


def test_every_binary_sensor_device_class_of_the_installed_ha_has_a_label():
    from homeassistant.components.binary_sensor import BinarySensorDeviceClass

    for tr in (EN, CS):
        opts = tr["selector"]["binary_device_class"]["options"]
        assert set(opts) == {"none"} | {c.value for c in BinarySensorDeviceClass}


def test_every_output_type_authority_profile_and_counter_option_is_labelled():
    from custom_components.quido_spinel.const import COUNTER_SENSORS, PROFILES
    from custom_components.quido_spinel.models import AUTHORITIES, OUTPUT_TYPES

    for tr in (EN, CS):
        assert set(tr["selector"]["output_type"]["options"]) == set(OUTPUT_TYPES)
        assert set(tr["selector"]["output_authority"]["options"]) == set(AUTHORITIES)
        assert set(tr["selector"]["input_profile"]["options"]) == set(PROFILES)
        assert set(tr["selector"]["counter_sensor"]["options"]) == set(COUNTER_SENSORS)
        assert set(tr["device"]) == {"input", "temperature"} | {f"output_{t}" for t in OUTPUT_TYPES}


def test_every_exception_issue_and_error_key_used_by_the_code_exists():
    src = "\n".join(p.read_text(encoding="utf-8") for p in ROOT.glob("*.py"))
    reasons = set(re.findall(r'CommandRejected\("(\w+)"', src))
    assert reasons, "no rejection reasons found"
    for tr in (EN, CS):
        ex = tr["exceptions"]
        for r in reasons | {"cannot_connect", "unsupported_device", "identity_mismatch", "capabilities_changed"}:
            assert (f"command_{r}" in ex) or (r in ex) or (f"pulse_{r}" in ex), r
        for r in ("offline", "identity", "suspended", "disabled", "closed", "mode", "guard"):
            assert f"command_{r}" in ex and f"pulse_{r}" in ex, r
        # 0.1.3 owner change: a pulse never touches the Store, so it has no "store" refusal (the targets' command_store stays)
        assert "command_store" in ex and "pulse_store" not in ex
        assert {"wait", "restart"} == set(tr["selector"]["pulse_mode"]["options"])
        assert "pulse_mode" in tr["options"]["step"]["output_edit"]["data"]
        assert "memory" in tr["options"]["step"]["output_edit"]["data_description"]["pulse_mode"] or tr is CS
        for r in ("output_on", "pulse_active", "unverified", "config", "device_error"):
            assert f"pulse_{r}" in ex, r
        assert "pulse_unknown" in ex
        assert "pulse_in_progress" in ex  # plain wait (no Repairs reference), distinct from pulse_guard (see Repairs)
        for key in ("poll_only", "conflict", "pulse_guard", "suspended", "store_problem", "counter_off", "counter_corrupt", "identity_mismatch", "capabilities_changed", "unsupported_device"):
            assert key in tr["issues"], key
        for key in ("cannot_connect", "unsupported_device", "invalid_input", "different_device"):
            assert key in tr["config"]["error"]
        for key in re.findall(r'errors\["?\w*"?\] = "(\w+)"', (ROOT / "config_flow.py").read_text(encoding="utf-8")):
            if key.startswith("output_change_"):
                continue
            assert key in tr["options"]["error"] or key in tr["config"]["error"], key
        for r in ("guard", "offline", "store", "closed", "identity", "suspended", "disabled", "mode"):
            assert f"output_change_{r}" in tr["options"]["error"], r


def test_manifest_and_hacs_metadata_are_consistent():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    hacs = json.loads((ROOT.parents[1] / "hacs.json").read_text())
    assert manifest["domain"] == "quido_spinel" and manifest["version"] == "0.1.11-beta.1"
    assert manifest["config_flow"] is True and manifest["requirements"] == []
    assert hacs["homeassistant"] == "2026.12.0"
    assert (ROOT.parents[1] / "LICENSE").read_text().startswith("MIT License")
    assert "Pavel Pawlowski" in (ROOT.parents[1] / "LICENSE").read_text()


def test_no_blocking_io_or_forbidden_hardware_calls_in_the_integration_source():
    src = "\n".join(p.read_text(encoding="utf-8") for p in ROOT.rglob("*.py"))
    for forbidden in ("time.sleep(", "requests.", "urllib.request", "subprocess", "os.system(", "open("):
        assert forbidden not in src, forbidden
    # configuration instructions can never be built: they are not message builders at all
    # approved exception (0.1.1): notification 0x10/0x15 under an explicit per-device opt-in, nothing else
    from custom_components.quido_spinel.protocol import messages as _m

    assert _m.NOTIFICATION_WRITE_INSTRUCTIONS == {0x10, 0x15} and _m.WRITE_INSTRUCTIONS == {0x20, 0x23}
    assert _m.COUNTER_WRITE_INSTRUCTIONS == {0x6A}  # approved counter-edge exception (one channel, own permission)
    for inst in ("INST_COUNTER_SUBTRACT", "INST_RESET", "INST_NAME_WRITE"):
        assert inst not in src


def test_pulse_wait_message_does_not_point_to_repairs_but_the_uncertain_one_does():
    for tr, word in ((EN, "Repairs"), (CS, "Oprav")):
        ex = tr["exceptions"]
        assert word not in ex["pulse_in_progress"]["message"]
        assert word in ex["pulse_guard"]["message"]
        assert ex["pulse_in_progress"]["message"] != ex["pulse_guard"]["message"]


def test_binary_delay_descriptions_distinguish_fixed_window_from_debounce_and_do_not_overpromise():
    for lang in ("en", "cs"):
        tr = json.loads((ROOT / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
        dd = tr["options"]["step"]["input_binary"]["data_description"]
        delay, mode = dd["binary_delay_ms"], dd["binary_delay_mode"]
        for bad in ("only after this time", "až po této době", "after this time"):
            assert bad not in delay, (lang, bad)  # the general text must not say every last change waits the full time
        assert "hide short pulses" in delay or "skrýt krátké impulzy" in delay  # "can", never "will hide pulses shorter than"
        fixed, restart = (mode.split("Restart")[0], "Restart" + mode.split("Restart")[1]) if lang == "en" else mode.split("Restart při změně")[0:1] + ["Restart při změně" + mode.split("Restart při změně")[1]]
        assert ("sooner" in fixed) or ("dříve" in fixed)  # fixed window: the last change may appear earlier than the full delay
        assert ("full delay" in restart) or ("celého zpoždění" in restart) or ("celém zpoždění" in restart)
