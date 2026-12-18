"""Documentation contract for the doc-corrections pass (text checks, not hardware evidence).

Guards that module docstrings and public docs do not fall back to the superseded "read only / configuration
impossible / fixed four hold levels" wording, that event-type translations cover every possible hold level (shared
N is 1..10) and that EN/CS stay in step.
"""

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
PKG = ROOT / "custom_components" / "quido_spinel"
MAX_N = 10


def _doc(path: pathlib.Path) -> str:
    return path.read_text(encoding="utf-8")


def _module_docstring(path: pathlib.Path) -> str:
    m = re.match(r'\s*(?:#[^\n]*\n)*\s*"""(.*?)"""', _doc(path), re.S)
    assert m, path
    return m.group(1)


def test_translations_cover_every_hold_level_up_to_the_maximum_n_in_en_and_cs():
    for lg in ("en", "cs"):
        tr = json.loads(_doc(PKG / "translations" / f"{lg}.json"))
        states = tr["entity"]["event"]["gestures"]["state_attributes"]["event_type"]["state"] if "entity" in tr else tr["event"]["gestures"]["state_attributes"]["event_type"]["state"]
        for k in range(1, MAX_N + 1):
            assert states.get(f"hold_{k}") and states.get(f"click_{k}"), (lg, k)
        assert not any(re.fullmatch(r"(hold|click)_(\d+)", key) and int(key.rsplit("_", 1)[1]) > MAX_N for key in states)
        assert not any(key.startswith(("hold_level_", "multi_press_end")) for key in states)  # obsolete names are gone


def test_hold_level_labels_have_identical_keys_in_en_and_cs():
    def keys(lg):
        tr = json.loads(_doc(PKG / "translations" / f"{lg}.json"))
        node = tr["entity"]["event"] if "entity" in tr else tr["event"]
        return {k: set(v["state_attributes"]["event_type"]["state"]) for k, v in node.items()}

    assert keys("en") == keys("cs") and set(keys("en")) == {"gestures", "gestures_home_assistant"}
    assert keys("en")["gestures_home_assistant"] == {"press_start", "press_end", "single_press", "multi_press", "long_press_start", "long_press_end"}


def test_module_docstrings_do_not_claim_read_only_or_impossible_configuration():
    stale = [
        r"never send a relay command",
        r"send-nothing recoveries",
        r"only read instructions are sent at runtime",
        r"integration never sends configuration instructions",
        r"impossible by construction",
        r"counter edge/filter\) are the user's job",
        r"hold levels 1\.\.4",
        r"T/2T/3T/4T",
    ]
    for rel in ("repairs.py", "issues.py", "runtime.py", "gestures.py", "config_flow.py", "protocol/messages.py", "protocol/tcp.py"):
        text = _doc(PKG / rel)
        for pat in stale:
            assert not re.search(pat, text), (rel, pat)


def test_runtime_and_protocol_docstrings_name_the_three_separate_write_permissions():
    msgs = _module_docstring(PKG / "protocol" / "messages.py")
    for token in ("WRITE_INSTRUCTIONS", "NOTIFICATION_WRITE_INSTRUCTIONS", "COUNTER_WRITE_INSTRUCTIONS"):
        assert token in msgs
    rt = _module_docstring(PKG / "runtime.py")
    for token in ("0x20/0x23", "0x10/0x15", "0x6A", "automatic", "managed"):
        assert token in rt
    rp = _module_docstring(PKG / "repairs.py")
    assert "0x20" in rp and "0x6A" in rp and "0x10/0x15" in rp


def test_readme_separates_counter_value_actions_from_the_0x6a_mode_write():
    assert "0x6A" in _doc(ROOT / "docs" / "counters.md")
    for name in ("README.md", "README.cs.md", "docs/counters.md"):
        text = _doc(ROOT / name)
        assert not re.search(r"hardwarový čítač se nikdy nezapisuje|the hardware counter is never written", text), name


def test_readme_gesture_names_distinguish_event_types_from_trigger_types():
    for name in ("docs/inputs-outputs.md", "docs/gesture-formats.md", "docs/gesture-formats.cs.md"):
        text = _doc(ROOT / name)
        for token in ("press_start", "press_end", "single_press", "multi_press", "long_press_start", "long_press_end", "click_1", "hold_1"):
            assert token in text, (name, token)


def test_recovery_guide_lists_the_notification_counter_edge_and_ledger_repairs_and_the_relay_caveat():
    text = _doc(ROOT / "docs" / "recovery.md")
    for token in ("could not be configured", "Counter edge of input N", "counter ledger of input N", "operate the relay"):
        assert token in text, token
    assert "new bounded attempt)" not in text


def test_design_describes_error_ack_with_payload_as_schema_invalid():
    text = _doc(ROOT / "docs" / "design.md")
    assert "error ACK that carries a payload" in text
    assert "A non-zero ACK is a well-defined error reply" not in text


def test_traceability_names_no_removed_hold_level_test():
    assert "test_four_hold_levels" not in _doc(ROOT / "docs" / "traceability.md")


def test_readme_counter_edge_attempt_boundary_is_the_bootstrap_not_the_socket():
    assert "per bootstrap" in _doc(ROOT / "docs" / "counters.md")
    for name in ("README.md", "README.cs.md", "docs/counters.md"):
        text = _doc(ROOT / name)
        assert "at most once per connection" not in text and "jednou za spojení" not in text, name
    assert "per bootstrap/application" in _doc(ROOT / "docs" / "metering.md")


def test_readme_notification_coverage_is_the_union_of_single_and_whole_modes():
    assert "union of both modes" in _doc(ROOT / "docs" / "configuration.md")


def test_traceability_parentheses_are_balanced_in_the_counter_fixture_paragraph():
    for line in _doc(ROOT / "docs" / "traceability.md").splitlines():
        if "max_rate_hz" in line and "5000/s" in line:
            assert line.count("(") == line.count(")"), line[:80]


def test_readme_describes_the_current_event_vocabulary_without_a_development_story():
    """The user texts state what the entity offers now (attributes follow the chosen format and never include the gap) and
    carry neither a claim that attributes are unchanged nor any story about earlier event names or aliases."""
    en, cs = _doc(ROOT / "docs" / "inputs-outputs.md"), _doc(ROOT / "README.cs.md")
    gf_en, gf_cs = _doc(ROOT / "docs" / "gesture-formats.md"), _doc(ROOT / "docs" / "gesture-formats.cs.md")
    for name, claim in (("docs/inputs-outputs.md", "attributes and your own entity renames"), ("README.cs.md", "atributy i vaše vlastní přejmenování")):
        assert claim not in _doc(ROOT / name), name
    for name, text in (("docs/inputs-outputs.md", en), ("README.md", _doc(ROOT / "README.md")), ("README.cs.md", cs), ("gesture-formats.md", gf_en), ("gesture-formats.cs.md", gf_cs)):
        for story in ("alias", "deliberately changed", "záměrně změnily", "multi_press_end", "hold_level_k", "raw-edge names", "názvů surových hran"):
            assert story not in text, (name, story)
    assert "do not include the gap" in en and "do not include the gap" in gf_en
    assert "mezeru neobsahují" in gf_cs


def test_readme_hold_and_gap_match_the_current_ui_ranges_and_say_nothing_about_stored_50_90():
    en, cs = _doc(ROOT / "docs" / "inputs-outputs.md"), _doc(ROOT / "docs" / "gesture-formats.cs.md")
    assert "| *Hold step T* | 100–10000 ms in steps of 10 | 250 |" in en and "| *Multiclick gap* | 100–1000 ms in steps of 10 | 200 |" in en
    assert "100..10000 ms po 10, výchozí 250" in cs
    assert "50–1000 " not in en and "50..1000" not in cs and "50–10000" not in en + cs
    user_texts = [en, cs]
    for name in ("support.md", "installation.md", "gesture-formats.md", "gesture-formats.cs.md"):
        user_texts.append(_doc(ROOT / "docs" / name))
    for lang in ("en", "cs"):
        user_texts.append((ROOT / "custom_components" / "quido_spinel" / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
    for t in user_texts:
        assert "50–90" not in t and "50..90" not in t and "50, 60, 70, 80 or 90" not in t  # internal legacy values are not user-facing


def test_user_docs_make_no_private_device_or_unproven_hardware_claims():
    support = _doc(ROOT / "docs" / "support.md")
    assert "no per-feature pass claim" in support and "not separately recorded" in support  # no invented receipts
    for name in ("README.md", "README.cs.md", "docs/support.md", "docs/installation.md", "docs/protocol.md"):
        t = _doc(ROOT / name)
        for needle in ("DEV target", "read-only session", "development target", "Vývojovým cílem", "omezená relace", "ordered DEV"):
            assert needle not in t, (name, needle)


def test_gesture_format_docs_describe_the_best_effort_compatibility_gate_honestly():
    en, cs = _doc(ROOT / "docs" / "gesture-formats.md"), _doc(ROOT / "docs" / "gesture-formats.cs.md")
    for token in ("best effort, not a guarantee", "not a supported API", "only on\nHome Assistant 2026.12.0", "no maximum Home Assistant", "cannot prove equivalence", "published `unavailable` at once"):
        assert token in en, token
    for token in ("nejlepší snaha, ne záruka", "nejsou podporované API", "jen na Home\nAssistantu 2026.12.0", "žádná maximální verze", "neprokazuje shodu", "okamžitě publikuje jako `unavailable`"):
        assert token in cs, token


def test_gate_docs_state_event_validation_before_dispatch_and_the_limits():
    en, cs = _doc(ROOT / "docs" / "gesture-formats.md"), _doc(ROOT / "docs" / "gesture-formats.cs.md")
    for token in ("before its device trigger is dispatched", "no atomic transaction", "frozen clock", "is not detected"):
        assert token in en, token
    for token in ("před odesláním spouštěče zařízení", "žádná atomická transakce", "zmrazených hodinách", "se nezjistí"):
        assert token in cs, token


def test_docs_state_physical_testing_generically_and_readme_has_no_fixed_version():
    """Owner-reported testing on a real Quido ETH is stated without invented detail; the README intro names no version.

    Text check only: this is not hardware evidence. The Marketplace/HACS custom-repository install is owner-reported and the default catalog is not claimed; MIT and the ETH-only scope stay.
    """
    support = _doc(ROOT / "docs" / "support.md")
    assert "tested on a real Quido ETH" in support and "not separately recorded" in support
    for name, tokens in (("README.md", ("real Quido ETH", "Marketplace (HACS)", "https://github.com/PavelPawlowski/ha-quido-spinel")),
                         ("README.cs.md", ("skutečném modulu Quido ETH", "Marketplace (HACS)", "https://github.com/PavelPawlowski/ha-quido-spinel"))):
        text = _doc(ROOT / name)
        for token in tokens:
            assert token in text, (name, token)
        intro = text.split("\n## ", 1)[0]
        assert not re.search(r"\b\d+\.\d+\.\d+\b", intro), (name, "fixed version in the introduction")
        assert not re.search(r"(?i)\b(?:version|verze)\b\s*\**\d", intro), name
        assert "MIT" in intro, name
        # the old blanket statements must not come back
        assert not re.search(r"(?i)not against real hardware|ne proti skutečnému hardwaru", text), name
    for name in ("README.md", "README.cs.md", "docs/support.md", "docs/installation.md", "docs/protocol.md", "docs/traceability.md"):
        text = _doc(ROOT / name)
        assert not re.search(r"(?i)no model verified|none yet|no physical device write is recorded|compatibility with real hardware is not verified", text), name
    # nothing invented: no model/firmware number or timing quantification is attached to the hardware testing statement
    assert not re.search(r"(?i)tested on (?:a )?real Quido ETH[^.\n]{0,60}(?:\d+\.\d+|\d+\s*ms|\bv\d)", support)
    # custom-repository install is owner-reported; the default HACS catalog is never claimed
    inst = _doc(ROOT / "docs" / "installation.md")
    assert "Marketplace / HACS as a custom repository" in inst and "inclusion in the default HACS catalog is not claimed" in inst
    assert re.search(r"Install through the Marketplace/HACS as a custom repository[^\n]*a successful install is reported", support)
    # the contributor rules no longer say "none yet" but still forbid unproven claims
    agents = _doc(ROOT / "docs" / "AGENTS.md")
    assert "none yet" not in agents and "do not claim inclusion in the default HACS catalog" in agents and "still unverified" not in agents
    root_agents = _doc(ROOT / "AGENTS.md")
    assert "Version 0.1.4" not in root_agents


CURRENT_USER_DOCS = ("README.md", "README.cs.md", "docs/support.md", "docs/traceability.md", "docs/installation.md", "docs/protocol.md",
                     "docs/replacement.md", "docs/replacement.cs.md", "docs/import-export.md", "docs/import-export.cs.md",
                     "docs/metering.md", "docs/gesture-formats.md", "docs/gesture-formats.cs.md")


def test_current_docs_do_not_contradict_the_owner_report_of_physical_testing():
    """The owner's general report stands; blanket 'simulated only / no hardware / not verified' wording must not return.

    Evidence limitations stay allowed when phrased as *no separately recorded result* (not as 'untested').
    """
    blanket = [
        r"Simulated only", r"Jen simulováno", r"Pouze simulováno", r"na hardwaru neověřeno", r"not verified on hardware",
        r"has \*\*not\*\* been tried", r"\*\*Nebylo\*\* vyzkoušeno", r"Nothing was run against real hardware",
        r"Nic nebylo spuštěno proti skutečnému hardwaru", r"No hardware proof", r"Žádný důkaz na hardwaru",
        r"acceptance[^.\n]*has \*\*not\*\* been performed", r"Compatibility of any model with this integration is not verified",
        r"Kompatibilita žádného modelu", r"no physical write recorded", r"Nothing below is a hardware test", r"owner-tested",
        r"not (?:been )?tested against hardware", r"nebyl vyzkoušen na hardwaru", r"no hardware, no live Home Assistant",
    ]
    for name in CURRENT_USER_DOCS:
        text = _doc(ROOT / name)
        for pat in blanket:
            assert not re.search(pat, text), (name, pat)


def test_support_table_claims_only_the_general_owner_report_per_feature():
    support = _doc(ROOT / "docs" / "support.md")
    assert "The owner reports that the integration and all its functionality were **tested on a real Quido ETH**" in support
    assert "makes no per-feature pass claim" in support and "does not mean a feature was untested" in support
    exempt = ("HACS validator", "`hassfest`", "Home Assistant 2026.12.0 runtime")
    rows = [r for r in support.splitlines() if r.startswith("| ") and not r.startswith(("| Item", "| ---"))]
    assert len(rows) >= 14
    for row in rows:
        first, last = row.split("|")[1].strip(), row.split("|")[-2].strip()
        if first.startswith(exempt):
            continue
        assert last.startswith(("owner's general report", "owner's general report on a real Quido ETH")), (first[:50], last)
        # no invented per-feature pass, model, firmware or timing result
        assert not re.search(r"(?i)\b(passed|works?|confirmed)\b|\bfirmware \d|\d+\s*ms\b", last), (first[:50], last)
    for row in rows:  # CI checks are recorded as such, never as "not verified"
        if row.split("|")[1].strip().startswith(("HACS validator", "`hassfest`")):
            assert "GitHub Actions" in row and "not verified" not in row, row


def test_en_and_cs_user_docs_carry_the_same_scoped_evidence_wording():
    for en, cs in (("README.md", "README.cs.md"), ("docs/replacement.md", "docs/replacement.cs.md"), ("docs/import-export.md", "docs/import-export.cs.md"),
                   ("docs/gesture-formats.md", "docs/gesture-formats.cs.md")):
        e, c = _doc(ROOT / en), _doc(ROOT / cs)
        assert re.search(r"(?i)not disputed|no separately recorded|no separate|not separately|real Quido ETH", e), en
        assert re.search(r"(?i)není zpochybněno|zpochybn|samostatn|zaznamenán|skutečném Quidu ETH", c), cs
    assert "not verified" not in _doc(ROOT / "README.md") and "ověřena nebyla" not in _doc(ROOT / "README.cs.md")


def test_metering_energy_dashboard_sentences_do_not_claim_it_was_untested():
    """Both Energy-dashboard sentences say 'no separately recorded result', never 'untested / not exercised / not verified'."""
    text = _doc(ROOT / "docs" / "metering.md")
    assert "No separately recorded result exists for operational Energy-dashboard behaviour." in text
    assert "No separately recorded result exists for Energy-dashboard behaviour (statistics, resets)" in text
    for line in text.splitlines():
        if re.search(r"(?i)energy[- ]dashboard", line):
            assert not re.search(r"(?i)still untested|has \*\*not\*\* been exercised|\(not verified\)|not been performed", line), line[:120]
