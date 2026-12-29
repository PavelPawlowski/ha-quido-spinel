"""A12/A22 slice 19: public-safety hygiene of every tracked file, agent docs wiring, licence."""

import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True)
    return [ROOT / p for p in out.stdout.splitlines() if (ROOT / p).is_file()]


def text_of(p):
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""


def test_no_private_addresses_paths_or_secrets_in_tracked_files():
    me = pathlib.Path(__file__).name
    bad = []
    for p in tracked_files():
        if p.name == me or p.suffix in (".png", ".ico"):
            continue
        t = text_of(p)
        for m in re.finditer(r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b", t):
            bad.append((p.name, m.group(0)))
        for needle in ("/home/", "/volume1", "/mnt/", "ai-import", "ai-work", "ai-backups", "BEGIN PRIVATE KEY", "ssh-rsa", "ghp_", "xoxb-"):
            if needle in t and not (p.name in ("AGENTS.md",) and needle in ("ai-import",)):
                bad.append((p.name, needle))
    assert not bad, bad


def test_only_loopback_hosts_appear_in_tests():
    for p in (ROOT / "tests").rglob("*.py"):
        if p.name == pathlib.Path(__file__).name:
            continue
        for host in re.findall(r'"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})"', text_of(p)):
            assert host.startswith("127."), (p.name, host)


def test_no_generated_or_runtime_artifacts_are_tracked():
    for p in tracked_files():
        rel = p.relative_to(ROOT).as_posix()
        assert "__pycache__" not in rel and not rel.endswith((".pyc", ".log", ".db", ".sqlite")), rel
        assert not rel.startswith((".storage", "config/")), rel


def test_license_is_mit_with_the_owner_copyright():
    lic = (ROOT / "LICENSE").read_text()
    assert lic.startswith("MIT License") and "Copyright (c) 2026 Pavel Pawlowski" in lic


def test_agent_docs_pairs_import_their_sibling_and_have_unique_markers():
    pairs = [ROOT, ROOT / "custom_components/quido_spinel", ROOT / "custom_components/quido_spinel/protocol", ROOT / "tests", ROOT / "docs"]
    markers = []
    for d in pairs:
        agents, claude = d / "AGENTS.md", d / "CLAUDE.md"
        assert agents.is_file() and claude.is_file(), d
        assert claude.read_text().split() == ["@AGENTS.md"], d  # thin wrapper, no duplicated rules, no cycle, no parent import
        m = re.findall(r"SCOPE-MARKER: (QUIDO-[A-Z]+-AGENTS-V1)", agents.read_text())
        assert len(m) == 1, d
        markers += m
    assert len(set(markers)) == len(markers) == 5


def test_agent_docs_have_no_dead_relative_links_and_no_wrong_filename():
    for d in (ROOT, ROOT / "docs", ROOT / "tests", ROOT / "custom_components/quido_spinel"):
        t = (d / "AGENTS.md").read_text()
        assert "AGENT.md" not in t.replace("AGENTS.md", "")
        for link in re.findall(r"\]\(([^)#]+)\)", t):
            if not link.startswith("http"):
                assert (d / link).exists(), (d, link)
    for md in list((ROOT / "docs").rglob("*.md")) + [ROOT / "README.md", ROOT / "README.cs.md"]:
        for link in re.findall(r"\]\(([^)#\s]+)\)", text_of(md)):
            if not link.startswith(("http", "mailto:")):
                assert (md.parent / link).exists(), (md.name, link)


def test_agent_docs_only_name_commands_that_exist_and_claim_no_nonexistent_tooling():
    t = (ROOT / "AGENTS.md").read_text()
    assert "python -m pytest tests -q" in t
    assert "no lint/format command" in t.lower()
    assert (ROOT / "pyproject.toml").is_file() and "[tool.pytest.ini_options]" in (ROOT / "pyproject.toml").read_text()
    for p in ROOT.rglob("AGENTS.md"):
        for secret in ("password", "token=", "api_key"):
            assert secret not in text_of(p).lower()


def test_release_version_is_consistent_and_orders_after_its_beta_and_predecessor():
    import json

    from awesomeversion import AwesomeVersion

    manifest = json.loads((ROOT / "custom_components/quido_spinel/manifest.json").read_text(encoding="utf-8"))
    pyproject = re.search(r'^version = "([^"]+)"', (ROOT / "pyproject.toml").read_text(), re.M).group(1)
    assert manifest["version"] == pyproject == "0.1.13-beta.1"
    final = AwesomeVersion(manifest["version"])
    assert final > AwesomeVersion("0.1.12") > AwesomeVersion("0.1.11") > AwesomeVersion("0.1.11-beta.1") > AwesomeVersion("0.1.10")
    assert final < AwesomeVersion("0.1.13")
