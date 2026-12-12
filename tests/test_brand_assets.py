"""Brand assets: exact selected source hashes, Home Assistant size rules, alpha, README links, SVG hygiene."""

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "custom_components" / "quido_spinel" / "brand"
ASSETS = ROOT / "docs" / "assets"

# sha256 of the selected, approved direction-A sources (copied byte for byte)
SOURCE_HASHES = {
    BRAND / "icon.png": "84ec110fd9e773135319a17e8585f9c03983b8c198fd7777ef08ef6f8684de53",  # A icon@1x
    BRAND / "icon@2x.png": "277e4628f893149d32926009dd956b048a3c52e5a2d4baeb29318a6990311855",  # A icon@2x
    ASSETS / "quido-banner.png": "d6b333c75f767e82c77690e71e301bcf3946f5ad352c68c78be083f2ea361f3b",  # A banner@1x
    ASSETS / "quido-banner.svg": "af682b24c108c1adf35c119d5ec4f7c0a73353dd1d0b99b0d6eecdafb449690c",
    ASSETS / "quido-icon.svg": "efdd57abcb847ed600423e56a1a8cd3eed9c6c0b439275375e029b2a50b8452a",
}


@pytest.mark.parametrize("path,digest", SOURCE_HASHES.items(), ids=lambda v: getattr(v, "name", v))
def test_selected_sources_are_copied_byte_for_byte(path, digest):
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest


def test_brand_folder_has_exactly_the_four_expected_files_with_exact_case():
    assert sorted(p.name for p in BRAND.iterdir()) == ["icon.png", "icon@2x.png", "logo.png", "logo@2x.png"]


@pytest.mark.parametrize(
    "name,size,short_range",
    [("icon.png", (256, 256), (256, 256)), ("icon@2x.png", (512, 512), (512, 512)), ("logo.png", (560, 192), (128, 256)), ("logo@2x.png", (1120, 384), (256, 512))],
)
def test_sizes_follow_the_home_assistant_brand_rules_and_keep_alpha(name, size, short_range):
    im = Image.open(BRAND / name)
    assert im.format == "PNG" and im.size == size and im.mode == "RGBA"
    assert short_range[0] <= min(im.size) <= short_range[1]
    assert im.getchannel("A").getextrema()[0] == 0  # transparent rounded corners are kept
    assert im.getpixel((0, 0))[3] == 0


def test_logo_keeps_the_banner_aspect_ratio_and_is_not_the_big_banner():
    banner = Image.open(ASSETS / "quido-banner.png")
    assert banner.size == (1400, 480)
    for name in ("logo.png", "logo@2x.png"):
        w, h = Image.open(BRAND / name).size
        assert w * banner.size[1] == h * banner.size[0]  # exactly 35:12
        assert w < banner.size[0]
    lw, lh = Image.open(BRAND / "logo.png").size
    l2w, l2h = Image.open(BRAND / "logo@2x.png").size
    assert (l2w, l2h) == (2 * lw, 2 * lh)


@pytest.mark.parametrize("name", ["quido-banner.svg", "quido-icon.svg"])
def test_svg_sources_are_wellformed_self_contained_and_carry_no_third_party_marks(name):
    text = (ASSETS / name).read_text(encoding="utf-8")
    root = ET.fromstring(text)
    assert root.tag.endswith("svg")
    assert not re.search(r"<(image|script|foreignObject)\b|href\s*=\s*[\"'](?!#)|url\(\s*[\"']?(?!#)", text)
    assert not re.search(r"papouch|home\s*assistant|nabu\s*casa", text, re.I)


@pytest.mark.parametrize("readme", ["README.md", "README.cs.md"])
def test_readmes_link_the_banner_relatively_to_an_existing_file(readme):
    text = (ROOT / readme).read_text(encoding="utf-8")
    refs = re.findall(r'<img src="([^"]+)"', text)
    assert refs == ["docs/assets/quido-banner.png"]
    assert (ROOT / refs[0]).is_file()
