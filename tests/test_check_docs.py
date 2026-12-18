"""Negative tests for scripts/check_docs.py: every invariant the checker claims must fail on a mutated copy.

Documentation tooling only (no integration behaviour). Each case copies README*.md and docs/ into a temp dir, applies one
mutation and asserts that the checker reports it; the unmutated copy must be clean.
"""

import importlib.util
import pathlib
import shutil

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_docs", ROOT / "scripts" / "check_docs.py")
check_docs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_docs)

SHOT = "docs/assets/screenshots/en/add-quido-eth-device.png"
THUMB = '<a href="../assets/screenshots/en/add-quido-eth-device.png"><img src="../assets/screenshots/en/add-quido-eth-device.png" width="420"'


@pytest.fixture()
def tree(tmp_path):
    for p in ROOT.glob("README*.md"):
        shutil.copy2(p, tmp_path / p.name)
    shutil.copytree(ROOT / "docs", tmp_path / "docs", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


def run(tree):
    return check_docs.check(tree)[0]


def edit(path, fn):
    path.write_text(fn(path.read_text(encoding="utf-8")), encoding="utf-8")


def test_the_real_documentation_is_clean():
    problems, docs, shots = check_docs.check(ROOT)
    assert problems == [] and docs >= 20 and shots == 26


def test_the_unmutated_copy_is_clean(tree):
    assert run(tree) == []


def test_missing_markdown_image_is_caught(tree):
    (tree / "docs" / "en" / "index.md").open("a", encoding="utf-8").write("\n![Missing picture](../assets/screenshots/en/nope.png)\n")
    assert any("missing target ../assets/screenshots/en/nope.png" in p for p in run(tree))


def test_markdown_image_without_alt_is_caught(tree):
    (tree / "docs" / "en" / "index.md").open("a", encoding="utf-8").write("\n![](../assets/quido-banner.png)\n")
    assert any("Markdown image without alt" in p for p in run(tree))


def test_unlinked_html_thumbnail_is_caught(tree):
    doc = tree / "docs" / "en" / "installation.md"
    edit(doc, lambda t: t.replace('<a href="../assets/screenshots/en/add-quido-eth-device.png"><img src="../assets/screenshots/en/add-quido-eth-device.png" width="420" alt="Add Quido ETH dialog: empty host or IP address field and TCP data port 10001"></a>',
                                  '<img src="../assets/screenshots/en/add-quido-eth-device.png" width="420" alt="Add Quido ETH dialog">'))
    assert any("not linked to its full-size image" in p for p in run(tree))


def test_thumbnail_linked_to_a_different_target_is_caught(tree):
    doc = tree / "docs" / "en" / "installation.md"
    edit(doc, lambda t: t.replace('<a href="../assets/screenshots/en/add-quido-eth-device.png"><img', '<a href="index.md"><img', 1))
    assert any("not linked to its full-size image" in p for p in run(tree))


def test_unlinked_markdown_screenshot_is_caught_and_linked_one_is_accepted(tree):
    idx = tree / "docs" / "en" / "index.md"
    idx.open("a", encoding="utf-8").write("\n![Preview](../assets/screenshots/en/quido-options-menu.png)\n")
    assert any("not linked to its full-size image" in p and "quido-options-menu" in p for p in run(tree))
    edit(idx, lambda t: t.replace("![Preview](../assets/screenshots/en/quido-options-menu.png)", "[![Preview](../assets/screenshots/en/quido-options-menu.png)](../assets/screenshots/en/quido-options-menu.png)"))
    assert run(tree) == []


def test_html_image_without_alt_or_width_is_caught(tree):
    doc = tree / "docs" / "en" / "installation.md"
    edit(doc, lambda t: t.replace('width="420" alt="Add Quido ETH dialog: empty host or IP address field and TCP data port 10001"', ""))
    problems = run(tree)
    assert any("without alt text" in p for p in problems) and any("without numeric width" in p for p in problems)


def test_broken_link_and_anchor_are_caught(tree):
    (tree / "docs" / "en" / "index.md").open("a", encoding="utf-8").write("\n[x](nope.md) [y](installation.md#no-such-heading)\n")
    problems = run(tree)
    assert any("missing target nope.md" in p for p in problems) and any("missing anchor installation.md#no-such-heading" in p for p in problems)


def test_unreferenced_or_corrupt_png_is_caught(tree):
    shots = tree / "docs" / "assets" / "screenshots" / "en"
    shutil.copy2(shots / "quido-options-menu.png", shots / "orphan.png")
    data = bytearray((shots / "add-quido-eth-device.png").read_bytes())
    data[len(data) // 2] ^= 0xFF  # flip a byte inside the image data: the chunk CRC no longer matches
    (shots / "add-quido-eth-device.png").write_bytes(bytes(data))
    problems = run(tree)
    assert any("orphan.png: not referenced" in p for p in problems)
    assert any("add-quido-eth-device.png: bad CRC" in p or "add-quido-eth-device.png: corrupt" in p for p in problems)


def test_truncated_png_is_caught(tree):
    png = tree / "docs" / "assets" / "screenshots" / "en" / "quido-options-menu.png"
    png.write_bytes(png.read_bytes()[:200])
    assert any("quido-options-menu.png" in p for p in run(tree))


def test_private_looking_values_are_caught(tree):
    (tree / "docs" / "en" / "index.md").open("a", encoding="utf-8").write("\nhost " + "192." + "168.1.20" + "\n")
    assert any("private-looking value" in p for p in run(tree))


def test_unlinked_duplicate_of_a_linked_markdown_screenshot_is_caught(tree):
    """QA cycle 2: one valid linked preview must not excuse a second, unlinked occurrence of the same image (per occurrence, not per URL)."""
    url = "../assets/screenshots/en/quido-options-menu.png"
    idx = tree / "docs" / "en" / "index.md"
    idx.open("a", encoding="utf-8").write(f"\n[![Linked]({url})]({url})\n\n![Unlinked duplicate]({url})\n")
    problems = [p for p in run(tree) if "not linked to its full-size image" in p]
    assert len(problems) == 1 and "index.md" in problems[0]
    # the same two occurrences in the other order, and an occurrence linked to a different file
    edit(idx, lambda t: t.replace(f"[![Linked]({url})]({url})\n\n![Unlinked duplicate]({url})\n", f"![Unlinked duplicate]({url})\n\n[![Linked]({url})]({url})\n"))
    assert len([p for p in run(tree) if "not linked to its full-size image" in p]) == 1
    edit(idx, lambda t: t.replace(f"[![Linked]({url})]({url})", f"[![Linked]({url})](installation.md)"))
    assert len([p for p in run(tree) if "not linked to its full-size image" in p]) == 2


def test_unlinked_duplicate_of_a_linked_html_screenshot_is_caught(tree):
    url = "../assets/screenshots/en/quido-options-menu.png"
    idx = tree / "docs" / "en" / "index.md"
    idx.open("a", encoding="utf-8").write(f'\n<a href="{url}"><img src="{url}" width="300" alt="linked"></a>\n\n<img src="{url}" width="300" alt="unlinked">\n')
    assert len([p for p in run(tree) if "not linked to its full-size image" in p]) == 1


def test_missing_czech_counterpart_is_caught(tree):
    (tree / "docs" / "cs" / "support.md").unlink()
    assert any("docs/cs/support.md: missing" in p for p in check_docs.parity(tree))


def test_czech_page_with_different_screenshots_or_without_language_switch_is_caught(tree):
    cs = tree / "docs" / "cs" / "installation.md"
    edit(cs, lambda t: t.replace("add-quido-eth-device.png", "quido-options-menu.png"))
    assert any("screenshots differ" in p for p in check_docs.parity(tree))
    edit(cs, lambda t: t.replace("../en/installation.md", "../en/index.md"))
    assert any("no language-switch link" in p for p in check_docs.parity(tree))


def _shots(tree, lang):
    return tree / "docs" / "assets" / "screenshots" / lang


def test_english_page_using_a_czech_screenshot_is_caught(tree):
    doc = tree / "docs" / "en" / "installation.md"
    edit(doc, lambda t: t.replace("assets/screenshots/en/add-quido-eth-device.png", "assets/screenshots/cs/add-quido-eth-device.png"))
    assert any("uses a cs screenshot in a en page" in p for p in run(tree))


def test_czech_page_using_an_english_screenshot_is_caught(tree):
    doc = tree / "docs" / "cs" / "installation.md"
    edit(doc, lambda t: t.replace("assets/screenshots/cs/add-quido-eth-device.png", "assets/screenshots/en/add-quido-eth-device.png"))
    assert any("uses a en screenshot in a cs page" in p for p in run(tree))


def test_technical_page_must_name_a_language_directory_but_either_is_accepted(tree):
    doc = tree / "docs" / "technical" / "documentation-map.md"
    doc.open("a", encoding="utf-8").write("\n[![A](../assets/screenshots/cs/quido-options-menu.png)](../assets/screenshots/cs/quido-options-menu.png)\n")
    assert run(tree) == []
    shutil.copy2(_shots(tree, "en") / "quido-options-menu.png", tree / "docs" / "assets" / "screenshots" / "quido-options-menu.png")
    doc.open("a", encoding="utf-8").write("\n[![B](../assets/screenshots/quido-options-menu.png)](../assets/screenshots/quido-options-menu.png)\n")
    assert any("outside a language directory" in p for p in run(tree)) and any("PNG outside docs/assets/screenshots/en or cs" in p for p in run(tree))


def test_missing_or_unlocalized_czech_screenshot_is_caught(tree):
    (_shots(tree, "cs") / "output-2-switch-pulse-options.png").unlink()
    problems = run(tree) + check_docs.parity(tree)
    assert any("screenshots/cs/output-2-switch-pulse-options.png: missing" in p for p in check_docs.parity(tree))
    assert any("output-2-switch-pulse-options.png: missing target" in p or "missing target" in p for p in problems)


def test_czech_screenshot_identical_to_the_english_one_is_caught(tree):
    shutil.copy2(_shots(tree, "en") / "quido-options-menu.png", _shots(tree, "cs") / "quido-options-menu.png")
    assert any("byte-identical to the English image" in p for p in check_docs.parity(tree))


def test_english_and_czech_page_with_different_screenshot_subjects_is_caught(tree):
    cs = tree / "docs" / "cs" / "installation.md"
    edit(cs, lambda t: t.replace("cs/add-quido-eth-device.png", "cs/quido-options-menu.png"))
    assert any("screenshots differ" in p for p in check_docs.parity(tree))
