from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

import loadout

pytestmark = pytest.mark.migration_integration

UNOWNED = {
    "defaultMode": "acceptEdits",
    "additionalDirectories": ["/work/shared"],
    "disableBypassPermissionsMode": "disable",
}


RULES: dict[str, dict[str, list[str]]] = {"with-rules": {"allow": ["Bash(ls:*)"]}, "alone": {}}


def _permissions(key: str, rules: str) -> dict[str, Any]:
    return {**RULES[rules], key: UNOWNED[key]}


def _read(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(path.read_text())
    return result


def _write(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


@pytest.mark.parametrize("rules", RULES)
@pytest.mark.parametrize("key", UNOWNED)
def test_init_global_keeps_an_unowned_permissions_key(
    fake_home: Path, tmp_path: Path, key: str, rules: str
) -> None:
    settings = fake_home / ".claude/settings.json"
    _write(settings, {"model": "opus", "permissions": _permissions(key, rules)})
    source = tmp_path / "source"
    source.mkdir()

    code = loadout.main(["init", "global", str(source), "--harness", "claude", "--yes"])

    assert code == 0
    assert _read(source / "loadout/settings/claude.json") == {
        "model": "opus",
        "permissions": {key: UNOWNED[key]},
    }
    assert _read(settings)["permissions"] == {
        "allow": RULES[rules].get("allow", []),
        "deny": [],
        "ask": [],
        key: UNOWNED[key],
    }
    before = settings.read_bytes()
    assert loadout.main(["sync", "--global"]) == 0
    assert settings.read_bytes() == before
    assert loadout.main(["check", "--global"]) == 0


@pytest.mark.parametrize("rules", RULES)
@pytest.mark.parametrize("key", UNOWNED)
def test_init_project_keeps_an_unowned_permissions_key(
    fake_home: Path, tmp_path: Path, key: str, rules: str
) -> None:
    root = tmp_path / "repo"
    settings = root / ".claude/settings.json"
    _write(settings, {"permissions": _permissions(key, rules)})
    subprocess.run(["git", "init", "-q", str(root)], check=True)

    code = loadout.main(["init", "project", "--root", str(root), "--harness", "claude", "--yes"])

    assert code == 0
    assert _read(root / "loadout/settings/claude.json") == {"permissions": {key: UNOWNED[key]}}
    assert _read(settings)["permissions"] == {
        "allow": RULES[rules].get("allow", []),
        "ask": [],
        "deny": [],
        key: UNOWNED[key],
    }
    before = settings.read_bytes()
    assert loadout.main(["sync", "--root", str(root)]) == 0
    assert settings.read_bytes() == before
    assert loadout.main(["check", "--root", str(root)]) == 0
