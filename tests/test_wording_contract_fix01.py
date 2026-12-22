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
    assert "conflict retry may enforce the saved target" in read("docs/en/troubleshooting.md")
    assert "může vynutit uložený cíl, a tedy sepnout nebo rozepnout relé" in read("docs/cs/warnings.md")
    for text in (en, cs):
        assert "Output-related fix flows send nothing" not in text and "nikdy neposílají povel do relé" not in text


def test_filter_is_not_claimed_to_be_read():
    en, cs, inst = read("README.md"), read("README.cs.md"), read("docs/en/installation.md")
    assert "the input filter on the device; by default the integration only reads them" not in en
    assert "counter mode/filter set if you use counters. By default the integration only reads these settings" not in inst
    assert "vstupní filtr; ve výchozím stavu je integrace jen čte" not in cs
    assert "the input filter is not read" in read("docs/en/counters.md")
    assert "the input filter is not read" in inst
    assert "vstupní filtr se nečte" in read("docs/cs/warnings.md")


def test_czech_readme_keeps_the_practical_safety_warnings_and_links_the_czech_guide():
    """QA cycle 1: the Czech README must not silently drop the warnings; details live in docs/cs/warnings.md."""
    cs, guide = read("README.cs.md"), read("docs/cs/warnings.md")
    assert "docs/cs/warnings.md" in cs
    for token in ("neobnoví", "vynulovat", "zapomene", "může ovládat relé", "nezjistí"):  # notifications, counter edge, pulse memory, conflict retry, Store
        assert token in cs, token
    for token in (
        "předchozí nastavení Quida neobnoví",  # automatic notifications are not restored when switching back
        "impulzy v nejistém okně nelze obnovit",  # counter edge management loses continuity
        "restart nebo znovunačtení Home Assistantu ho zapomene",  # pulse state is memory only
        "sjednocením obou režimů",
        "nejvýše jednou za bootstrap",
        "jen zaloguje",  # failed Store writes are only logged
    ):
        assert token in guide, token


def test_rate_estimator_docs_describe_warmup_elapsed_denominator_and_zero_after_a_clean_window():
    """QA cycle 1: behaviour is pinned by test_rate_rolling.py; the user and reference docs must agree with it."""
    counters, metering = read("docs/en/counters.md"), read("docs/technical/metering.md")
    assert "actual elapsed time" in counters and "0.2 counts/s" in counters
    assert "next successful read after one complete clean window W publishes exactly `0`" in counters
    assert "divided by the actual elapsed time" in metering and "also if none was ever detected since the baseline" in metering
    assert "stays unknown until a later detected increase" not in metering
    assert "unknown until the next detected increase" not in counters


def test_installation_doc_does_not_claim_reload_forgets_nothing():
    inst = read("docs/en/installation.md")
    assert "forget nothing" not in inst and "forget the in-memory pulse state" in inst
