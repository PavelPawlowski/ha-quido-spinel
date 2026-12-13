"""Static assertions for the approved one-job change: the HACS job runs for public repositories only."""

import pathlib

import yaml

WF = pathlib.Path(__file__).resolve().parents[1] / ".github" / "workflows" / "validate.yaml"
GUARD = "${{ !github.event.repository.private }}"


def jobs():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))["jobs"]


def evaluate(expr: str, private: bool) -> bool:
    assert expr == GUARD  # the only expression this fixture understands
    return not private


def test_push_validation_covers_main_dev_and_agent_branches():
    workflow = yaml.safe_load(WF.read_text(encoding="utf-8"))
    # PyYAML's YAML 1.1 parser treats the unquoted `on` key as True.
    assert workflow[True]["push"]["branches"] == ["main", "dev", "agents/**"]
    assert "pull_request" in workflow[True]
    assert "workflow_dispatch" in workflow[True]


def test_hacs_job_is_guarded_to_public_repositories_only():
    j = jobs()["hacs"]
    assert j.get("if") == GUARD
    assert evaluate(j["if"], private=False) is True and evaluate(j["if"], private=True) is False
    assert "continue-on-error" not in j


def test_hassfest_and_test_jobs_are_unguarded_and_unchanged():
    j = jobs()
    assert set(j) == {"hassfest", "hacs", "tests"}
    for name in ("hassfest", "tests"):
        assert "if" not in j[name] and "continue-on-error" not in j[name]
    assert [s.get("uses") for s in j["hassfest"]["steps"]] == [
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "home-assistant/actions/hassfest@9e9565e68f5a70d874202871f4c4064d23814235",
    ]
    t = j["tests"]
    assert t["strategy"]["matrix"]["ha"] == ["2026.12.0"] and t["strategy"]["fail-fast"] is False
    assert [s.get("uses") for s in t["steps"][:2]] == [
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1",
    ]
    assert t["steps"][1]["with"]["python-version"] == "3.14"
    run = t["steps"][2]["run"]
    assert 'python -m pip install "homeassistant==${{ matrix.ha }}" pytest pytest-asyncio pytest-timeout' in run
    assert "python -m pytest tests -q" in run


def test_hacs_job_steps_pins_and_permissions_are_unchanged():
    wf = yaml.safe_load(WF.read_text(encoding="utf-8"))
    assert wf["permissions"] == {"contents": "read"}
    steps = wf["jobs"]["hacs"]["steps"]
    assert [s.get("uses") for s in steps] == [
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1",
        "hacs/action@1ebf01c408f29afcb6406bd431bc98fd8cbb15aa",
    ]
    assert steps[1]["with"] == {"category": "integration"}
