"""Independent restatement of the hassfest translation-string rules (NOT hassfest itself, which is not run here).

Restated from Home Assistant core tag 2026.12.0, ``script/hassfest/translations.py`` (pinned copy kept by the coordinator under
``quido-translation-evidence/hassfest-round/hassfest_translations_2026.12.0.py``): ``translation_value_validator`` ->
``cv.string_with_no_html`` (regex ``<[a-z].*?>``, case-insensitive), no placeholder in single quotes (``'{word}'``), placeholders must be
identifiers (``string.Formatter`` field names), no combined references (``(.+\\[%)|(%\\].+)``), no leading/trailing whitespace, no URLs;
``exceptions`` keys are slugs. Only these conditions are checked; the real hassfest action (other schema parts) is not run.
Extra hazard checked here: an apostrophe touching ``{``/``}`` (the frontend's ICU formatter treats ``'`` before ``{`` as an escape)."""

import json
import pathlib
import re
import string

import pytest

PKG = pathlib.Path(__file__).resolve().parents[1] / "custom_components" / "quido_spinel"

_SINGLE_QUOTED_PLACEHOLDER = re.compile(r"'{\w+}'")
_HTML = re.compile(r"<[a-z].*?>", re.IGNORECASE)
_COMBINED = re.compile(r"(.+\[%)|(%\].+)")
_URL = re.compile(
    r"(((ftp|ftps|scp|http|https|mqtt|mqtts|socket|socks5):\/\/|www\.)[a-z0-9]+([\-\.]{1}[a-z0-9]+)*\.[a-z]{2,5}(:[0-9]{1,5})?(\/.*)?)",
    re.IGNORECASE,
)
_ICU_APOSTROPHE = re.compile(r"'[{}]|[{}]'")
_SLUG = re.compile(r"[a-z0-9]+(_[a-z0-9]+)*")


def violations(value: str) -> list[str]:
    """Rule names a translation string breaks (empty list = acceptable)."""
    found = []
    if _HTML.search(value):
        found.append("html")
    if _SINGLE_QUOTED_PLACEHOLDER.search(value):
        found.append("placeholder-in-single-quotes")
    if _ICU_APOSTROPHE.search(value):
        found.append("apostrophe-next-to-brace")
    try:
        for _, field, _, _ in string.Formatter().parse(value):
            if field and not field.isidentifier():
                found.append(f"placeholder-not-identifier:{field}")
    except ValueError:
        found.append("unparsable-format")
    if _COMBINED.search(value):
        found.append("combined-reference")
    if value != value.strip():
        found.append("leading-trailing-space")
    if _URL.search(value):
        found.append("url")
    return found


def walk(node, path=""):
    if isinstance(node, str):
        yield path, node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield from walk(v, f"{path}.{k}" if path else k)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("area '{area}' missing", ["placeholder-in-single-quotes", "apostrophe-next-to-brace"]),
        ('area "{area}" missing', []),
        ("'automatic'", []),
        ("'channel_' + three digits", []),
        ("{lo:03d}..{hi:03d}", []),
        ("{a.b}", ["placeholder-not-identifier:a.b"]),
        ("{0}", ["placeholder-not-identifier:0"]),
        ("{}", []),
        ("{unbalanced", ["unparsable-format"]),
        (" lead", ["leading-trailing-space"]),
        ("trail ", ["leading-trailing-space"]),
        ("see <b>bold</b>", ["html"]),
        ("a < b and c > d", []),
        ("see https://example.com/x", ["url"]),
        ("[%key:a::b%] more", ["combined-reference"]),
        ("it's {x}", []),
        ("'{x}", ["apostrophe-next-to-brace"]),
    ],
)
def test_the_checker_itself(text, expected):
    assert violations(text) == expected


@pytest.mark.parametrize("lang", ["en", "cs"])
def test_every_translation_string_obeys_the_pinned_hassfest_value_rules(lang):
    data = json.loads((PKG / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
    bad = [(lang, path, v) for path, value in walk(data) if (v := violations(value))]
    assert bad == []


@pytest.mark.parametrize("lang", ["en", "cs"])
def test_exception_keys_are_slugs_with_only_a_message(lang):
    data = json.loads((PKG / "translations" / f"{lang}.json").read_text(encoding="utf-8"))
    for key, entry in data["exceptions"].items():
        assert _SLUG.fullmatch(key), key
        assert set(entry) == {"message"}, key


def test_literal_single_quoted_words_were_not_touched_and_the_seven_placeholders_use_double_quotes():
    en = {k: v["message"] for k, v in json.loads((PKG / "translations" / "en.json").read_text(encoding="utf-8"))["exceptions"].items()}
    cs = {k: v["message"] for k, v in json.loads((PKG / "translations" / "cs.json").read_text(encoding="utf-8"))["exceptions"].items()}
    assert "'automatic'" in en["text_replacement_notif"] and "'automatic'" in cs["text_replacement_notif"]
    assert "'channel_'" in en["text_import_issue_bad_channel_key"] and "'channel_'" in cs["text_import_issue_bad_channel_key"]
    assert en["text_import_note_name"] == 'name "{old}" → "{new}"' and cs["text_import_note_area"] == 'oblast "{old}" → "{new}"'
    assert en["text_import_issue_area_ambiguous"] == '{path}: area name "{area}" is ambiguous.'
