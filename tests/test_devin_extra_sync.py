from __future__ import annotations

import json
from pathlib import Path

import pytest

import loadout
from test_model_changes import _source, _sync

pytestmark = pytest.mark.integration


def test_devin_extras_reach_the_global_config_after_the_portable_rules(
    tmp_path: Path, fake_home: Path
) -> None:
    root = _source(tmp_path / "source", "[devin]\n", {})
    (root / "permissions.toml").write_text(
        '[shell]\nallow = ["git status"]\ndeny = ["rm"]\n\n'
        '[devin.extra]\nallow = ["Fetch(domain:*)"]\nask = ["Write(/etc/**)"]\n'
        'deny = ["Read(~/.ssh/**)"]\n',
        encoding="utf-8",
    )

    assert _sync(root) == 0

    config = fake_home / ".config" / "devin" / "config.json"
    assert json.loads(config.read_text(encoding="utf-8"))["permissions"] == {
        "allow": ["Exec(git status)", "Fetch(domain:*)"],
        "ask": ["Write(/etc/**)"],
        "deny": ["Exec(rm)", "Read(~/.ssh/**)"],
    }
    assert loadout.main(["check", "--root", str(root)]) == 0


def test_a_fetch_rule_devin_saved_is_drift_the_source_can_now_hold(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _source(tmp_path / "source", "[devin]\n", {})
    assert _sync(root) == 0
    config = fake_home / ".config" / "devin" / "config.json"
    document = json.loads(config.read_text(encoding="utf-8"))
    document["permissions"]["allow"].append("Fetch(domain:*)")
    config.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    assert _sync(root) == 1

    with (root / "permissions.toml").open("a", encoding="utf-8") as handle:
        handle.write('\n[devin.extra]\nallow = ["Fetch(domain:*)"]\n')
    capsys.readouterr()

    assert _sync(root) == 0
    assert (
        "Fetch(domain:*)" in json.loads(config.read_text(encoding="utf-8"))["permissions"]["allow"]
    )
    assert loadout.main(["check", "--root", str(root)]) == 0
