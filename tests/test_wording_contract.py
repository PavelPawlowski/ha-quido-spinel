"""Wording contract: user-facing EN/CS text must match the approved scoped write permissions.

Source-backed scope (see docs/technical/architecture.md and the two approved 0.1.1 deltas): the pre-confirmation connection check
only reads; the running entry may write notification settings only under per-device ``automatic``, one counter
edge only under per-input confirmed ``managed``, and outputs by explicit command or HA-authority restore. These tests
reject blanket "never writes / only reads" claims and require the qualified statements. They are text checks, not
hardware evidence.
"""

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
TR = ROOT / "custom_components" / "quido_spinel" / "translations"
LANG = {lg: json.loads((TR / f"{lg}.json").read_text(encoding="utf-8")) for lg in ("en", "cs")}


def leaf(lg, path):
    node = LANG[lg]
    for part in path.split("."):
        node = node[part]
    return node


def all_leaves(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from all_leaves(v)
    else:
        yield node


STALE_TRANSLATION = {
    "en": [
        r"only reads identity", r"never changes device settings", r"only read, never written",
        r"never changes them", r"never changes relays, counters", r"never reset or reconfigured",
        r"integration does not change it\.", r"type never switches",
        r"hardware counter and its mode are never written",
    ],
    "cs": [
        r"jen čte identitu", r"nikdy nemění nastavení zařízení", r"jen čte, nikdy nezapisuje",
        r"nikdy je nemění", r"Nikdy nemění relé, čítače", r"nikdy nenuluje ani nepřenastavuje",
        r"Integrace jej nemění", r"Změna typu nikdy nesepne",
        r"Hardwarový čítač ani jeho režim se nikdy nezapisují",
    ],
}

REQUIRED_TRANSLATION = {
    "config.step.user.description": {"en": ["writes nothing", "counts"], "cs": ["nic se nezapisuje", "počty"]},
    "config.step.confirm.description": {"en": ["did not read or change"], "cs": ["nečetla ani neměnila"]},
    "config.step.confirm.data_description.notification_management": {
        "en": ["all inputs", "other clients", "not proof", "does not restore"],
        "cs": ["všechny vstupy", "jiné klienty", "není důkazem", "neobnoví"],
    },
    "options.step.general.data_description.notification_management": {
        "en": ["all inputs", "other clients", "not proof", "does not restore"],
        "cs": ["všechny vstupy", "jiné klienty", "není důkazem", "neobnoví"],
    },
    "options.step.input_counter.description": {
        "en": ["does not change the device", "separately"], "cs": ["nemění", "zvlášť"],
    },
    "options.step.input_counter.data_description.counter_management": {
        "en": ["not consent"], "cs": ["není souhlas"],
    },
    "options.step.counter_edge_confirm.description": {
        "en": ["cannot be recovered", "no automatic undo"], "cs": ["nelze obnovit", "nevrací zpět"],
    },
    "issues.counter_edge.fix_flow.step.confirm.description": {
        "en": ["cannot be recovered"], "cs": ["nelze obnovit"],
    },
    "issues.counter_off.description": {"en": ["confirmed"], "cs": ["potvrdili"]},
    "options.step.output_edit.data_description.type": {"en": ["does not itself"], "cs": ["Samotná změna"]},
    "options.step.counter_action.description": {
        "en": ["writes nothing to the device"], "cs": ["nic nezapisuje"],
    },
}


def test_no_blanket_never_writes_claims_in_translations():
    for lg, patterns in STALE_TRANSLATION.items():
        for text in all_leaves(LANG[lg]):
            for pat in patterns:
                assert not re.search(pat, text, re.I), (lg, pat, text[:80])


def test_translations_state_the_scoped_permissions():
    for path, per_lang in REQUIRED_TRANSLATION.items():
        for lg, tokens in per_lang.items():
            text = leaf(lg, path)
            for token in tokens:
                assert token.lower() in text.lower(), (lg, path, token)


DOC_STALE = {
    "README.md": [r"connects read-only, reads the identity", r"never writes; a partial", r"never relays, counters",
                  r"hardware not yet received", r"Changing the type never switches", r"read, never reset\.",
                  r"Fix flows send nothing to the relays"],
    "README.cs.md": [r"přečte identitu, ukáže schopnosti a stav notifikací", r"nikdy nezapisuje; částečná",
                     r"nikdy relé, čítače", r"hardware ještě nebyl dodán", r"Změna typu nikdy nesepne",
                     r"nikdy nenuluje\.", r"Opravy nikdy neposílají povel do relé"],
    "docs/en/installation.md": [r"The integration only reads these\.", r"Read-only probe → confirmation of model, counts and notification note",
                             r"it never touches relays, counters"],
    "docs/en/recovery.md": [r"the integration never writes it"],
    "docs/technical/protocol.md": [r"`0x6A 0x61 0xE0 0xE4…`"],
    "docs/en/support.md": [r"has \*\*not\*\* been received", r"no real device write ever executed"],
}

DOC_REQUIRED = {
    "README.md": ["manufacturing data", "device-wide"],
    "README.cs.md": ["výrobní údaje", "pro všechny vstupy"],
    "docs/en/installation.md": ["manufacturing data", "separately confirmed", "device-wide", "not proof"],
    "docs/en/inputs-outputs.md": ["does not itself switch"],
    "docs/cs/warnings.md": ["není důkazem", "pro všechny vstupy", "Samotná změna typu", "výchozí", "device-wide"],
    "docs/en/recovery.md": ["Keep Quido settings", "Automatic"],
    "docs/technical/protocol.md": ["0x6A` only", "selector 0"],
    "docs/en/support.md": ["tested on a real Quido ETH", "not separately recorded"],
}


def test_docs_have_no_blanket_claims():
    for name, patterns in DOC_STALE.items():
        text = (ROOT / name).read_text(encoding="utf-8")
        for pat in patterns:
            assert not re.search(pat, text), (name, pat)


def test_docs_state_the_scoped_permissions():
    for name, tokens in DOC_REQUIRED.items():
        text = (ROOT / name).read_text(encoding="utf-8")
        for token in tokens:
            assert token in text, (name, token)
