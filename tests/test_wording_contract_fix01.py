"""Two source-truth wording corrections (QA of 4b82ba8).

1. A conflict Repairs retry clears the latch and may enforce the saved output target (``repairs.py`` calls
   ``controller.retry_conflict``), so docs must not say output-related fix flows never send relay commands.
2. The integration reads the counter MODE (``0x6B``); the input filter is device-side configuration and is not read.
"""

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def test_repair_wording_admits_conflict_retry_can_operate_the_relay():
    en, cs = read("README.md"), read("README.cs.md")
    assert "Output-related fix flows send nothing" not in en
    assert "Opravy týkající se výstupů neposílají" not in cs
    assert "conflict retry may enforce the saved target" in en
    assert "opakování konfliktu může vynutit uložený cíl" in cs
    for text in (en, cs):
        assert "Output-related fix flows send nothing" not in text and "nikdy neposílají povel do relé" not in text


def test_filter_is_not_claimed_to_be_read():
    en, cs, inst = read("README.md"), read("README.cs.md"), read("docs/installation.md")
    assert "the input filter on the device; by default the integration only reads them" not in en
    assert "counter mode/filter set if you use counters. By default the integration only reads these settings" not in inst
    assert "vstupní filtr; ve výchozím stavu je integrace jen čte" not in cs
    assert "the input filter is not read" in en
    assert "the input filter is not read" in inst
    assert "vstupní filtr se nečte" in cs
