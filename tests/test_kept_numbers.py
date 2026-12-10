from __future__ import annotations

import json
from pathlib import Path

import pytest

import loadout
from registration import register
from test_model_changes import _git, _sync
from test_model_changes import _source as _model_source
from test_preserved_key_guard import ONE, TWO

pytestmark = pytest.mark.integration

FOREIGN = '"tiny": 0.0000123,\n  "ratio": 1.50,\n  "huge": 1e400,\n  "negative": -0.0'


def _source(root: Path) -> Path:
    (root / "settings").mkdir(parents=True)
    (root / "loadout.toml").write_text(
        '[[source]]\nname = "s"\npath = "."\n\n[claude]\nmcp = true\n\n'
        '[cursor]\nsettings = "cursor"\n',
        encoding="utf-8",
    )
    (root / "mcp.toml").write_text(
        '[docs]\ntransport = "stdio"\ncommand = "docs-mcp"\n', encoding="utf-8"
    )
    (root / "permissions.toml").write_text('[shell]\nallow = ["ls"]\n', encoding="utf-8")
    (root / "settings" / "cursor.json").write_text(
        json.dumps({"approvalMode": "allowlist", "zoom": 1.5}), encoding="utf-8"
    )
    return register(root)


def _harness_files(home: Path) -> tuple[Path, Path]:
    claude = home / ".claude.json"
    claude.write_text("{\n  " + FOREIGN + "\n}", encoding="utf-8")
    cursor = home / ".cursor" / "cli-config.json"
    cursor.parent.mkdir(parents=True)
    cursor.write_text(
        '{\n  "version": 1,\n  ' + FOREIGN + ',\n  "zoom": 1.50\n}\n', encoding="utf-8"
    )
    return claude, cursor


def test_a_global_sync_keeps_every_number_it_does_not_own_as_written(
    tmp_path: Path, fake_home: Path
) -> None:
    root = _source(tmp_path / "source")
    claude, cursor = _harness_files(fake_home)

    assert loadout.main(["sync", "--root", str(root)]) == 0

    claude_text = claude.read_text(encoding="utf-8")
    assert json.loads(claude_text)["mcpServers"]["docs"]["command"] == "docs-mcp"
    assert claude_text.startswith("{\n  " + FOREIGN + ",\n")
    cursor_text = cursor.read_text(encoding="utf-8")
    assert json.loads(cursor_text)["permissions"]["allow"] == ["Shell(ls)"]
    assert "  " + FOREIGN + ",\n" in cursor_text
    assert '  "zoom": 1.50,\n' in cursor_text


def test_an_owned_number_spelled_differently_on_disk_is_unchanged(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _source(tmp_path / "source")
    _, cursor = _harness_files(fake_home)
    assert loadout.main(["sync", "--root", str(root)]) == 0
    before = cursor.read_bytes()
    stamp = cursor.stat()
    capsys.readouterr()

    assert loadout.main(["check", "--root", str(root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["drift"] == []
    assert loadout.main(["sync", "--root", str(root)]) == 0

    assert cursor.read_bytes() == before
    assert (cursor.stat().st_mtime_ns, cursor.stat().st_ino) == (stamp.st_mtime_ns, stamp.st_ino)
    assert b'"zoom": 1.50' in before


def test_a_preserved_key_keeps_its_numbers_as_written(tmp_path: Path, fake_home: Path) -> None:
    root = _model_source(
        tmp_path / "pi-source",
        '[pi]\nsettings = "pi"\nplugins = ["kit"]\npreserve = ["window"]\n',
        {"settings/pi.json": {"theme": "dark"}, "plugins/kit.json": ONE},
    )
    assert _sync(root) == 0
    settings = fake_home / ".pi" / "agent" / "settings.json"
    text = settings.read_text(encoding="utf-8")
    assert text.endswith("\n}\n")
    window = '"window": {\n    "ratio": 1.50,\n    "huge": 1e400\n  }'
    settings.write_text(text[: -len("\n}\n")] + ",\n  " + window + "\n}\n", encoding="utf-8")
    (root / "plugins" / "kit.json").write_text(json.dumps(TWO), encoding="utf-8")
    _git(root, "commit", "-qam", "two")

    assert _sync(root) == 0

    text = settings.read_text(encoding="utf-8")
    assert json.loads(text)["packages"] == ["/packages/one", "/packages/two"]
    assert "  " + window + "\n" in text
