from __future__ import annotations

import json
from pathlib import Path

import pytest

import loadout
from loadout.output import sha256
from loadout.written import written_state_path
from test_model_changes import _edit_json, _git, _settings, _source, _sync

pytestmark = pytest.mark.integration

PI = '[pi]\nsettings = "pi"\nplugins = ["kit"]\npreserve = ["hideThinkingBlock"]\n'
ONE: dict[str, object] = {"plugins": {"one": {"source": "/packages/one"}}}
TWO: dict[str, object] = {
    "plugins": {"one": {"source": "/packages/one"}, "two": {"source": "/packages/two"}}
}


def _pi(tmp_path: Path, table: str = "") -> Path:
    return _source(
        tmp_path / "source",
        PI + table,
        {"settings/pi.json": {"defaultModel": "opus", "theme": "dark"}, "plugins/kit.json": ONE},
    )


def _settings_path(home: Path) -> Path:
    return home / ".pi" / "agent" / "settings.json"


def _add_package(root: Path) -> None:
    (root / "plugins" / "kit.json").write_text(json.dumps(TWO, indent=2) + "\n", encoding="utf-8")
    _git(root, "commit", "-qam", "two")


def _check(root: Path, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[tuple[str, str]]]:
    capsys.readouterr()
    code = loadout.main(["check", "--json", "--root", str(root)])
    drift = json.loads(capsys.readouterr().out)["drift"]
    return code, [(item["path"], item["kind"]) for item in drift]


def _as_old_record(root: Path, settings: Path) -> None:
    """The record as 0.13.0 wrote it: the whole file hashed, preserved keys and all."""
    record = written_state_path(root)
    document = json.loads(record.read_text(encoding="utf-8"))
    entry = document["written"][str(settings)]
    entry.pop("unpreserved_sha256", None)
    on_disk = json.loads(settings.read_text(encoding="utf-8"))
    entry["norm_sha256"] = sha256(json.dumps(on_disk, sort_keys=True).encode())
    record.write_text(json.dumps(document), encoding="utf-8")


def test_a_preserved_key_the_harness_added_lets_a_source_change_through(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    assert _sync(root) == 0
    settings = _settings_path(fake_home)
    _edit_json(settings, hideThinkingBlock=True)
    _add_package(root)

    assert _check(root, capsys) == (1, [(str(settings), "source-changed")])
    assert _sync(root) == 0

    document = _settings(settings)
    assert document["hideThinkingBlock"] is True
    assert document["packages"] == ["/packages/one", "/packages/two"]


def test_a_changelog_version_pi_advanced_lets_a_source_change_through(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, lastChangelogVersion="0.72.0")
    assert _sync(root) == 0
    assert _settings(settings)["lastChangelogVersion"] == "0.72.0"
    _edit_json(settings, lastChangelogVersion="0.73.1")
    _add_package(root)

    assert _check(root, capsys) == (1, [(str(settings), "source-changed")])
    assert _sync(root) == 0

    document = _settings(settings)
    assert document["lastChangelogVersion"] == "0.73.1"
    assert document["packages"] == ["/packages/one", "/packages/two"]


def test_a_preserved_key_the_harness_removed_is_not_an_edit(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, hideThinkingBlock=True)
    assert _sync(root) == 0
    document = _settings(settings)
    del document["hideThinkingBlock"]
    settings.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    _add_package(root)

    assert _check(root, capsys) == (1, [(str(settings), "source-changed")])
    assert _sync(root) == 0

    assert _settings(settings)["packages"] == ["/packages/one", "/packages/two"]


def test_another_edit_beside_a_preserved_key_is_still_hand_edited(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    assert _sync(root) == 0
    settings = _settings_path(fake_home)
    _edit_json(settings, hideThinkingBlock=True, theme="light")
    _add_package(root)
    assert _settings(settings)["hideThinkingBlock"] is True

    assert _check(root, capsys) == (1, [(str(settings), "hand-edited")])
    assert _sync(root) == 1

    assert "(hand-edited)" in capsys.readouterr().err
    assert _settings(settings)["theme"] == "light"
    assert _settings(settings)["packages"] == ["/packages/one"]


def test_an_old_record_holding_the_preserved_key_is_still_accepted(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, hideThinkingBlock=True)
    assert _sync(root) == 0
    _as_old_record(root, settings)
    _add_package(root)

    assert _check(root, capsys) == (1, [(str(settings), "source-changed")])
    assert _sync(root) == 0

    document = _settings(settings)
    assert document["hideThinkingBlock"] is True
    assert document["packages"] == ["/packages/one", "/packages/two"]


def test_an_old_record_without_the_key_the_harness_added_is_accepted(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, lastChangelogVersion="0.72.0")
    assert _sync(root) == 0
    _as_old_record(root, settings)
    _edit_json(settings, hideThinkingBlock=True)
    _add_package(root)

    assert _check(root, capsys) == (1, [(str(settings), "source-changed")])
    assert _sync(root) == 0

    document = _settings(settings)
    assert document["hideThinkingBlock"] is True
    assert document["lastChangelogVersion"] == "0.72.0"


def test_an_old_record_with_another_edit_is_still_hand_edited(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _as_old_record(root, settings)
    _edit_json(settings, hideThinkingBlock=True, theme="light")
    _add_package(root)

    assert _check(root, capsys) == (1, [(str(settings), "hand-edited")])
    assert _sync(root) == 1
    assert _settings(settings)["hideThinkingBlock"] is True


def test_a_model_change_beside_a_preserved_key_change_is_restored(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, lastChangelogVersion="0.72.0")
    assert _sync(root) == 0
    _edit_json(settings, defaultModel="sonnet", lastChangelogVersion="0.73.1")

    assert _check(root, capsys) == (0, [])
    assert _sync(root) == 0

    assert f"restored defaultModel in {settings} (was sonnet)" in capsys.readouterr().out
    document = _settings(settings)
    assert document["defaultModel"] == "opus"
    assert document["lastChangelogVersion"] == "0.73.1"


def test_adopt_under_an_old_record_takes_a_model_beside_a_preserved_key_pi_added(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path, '\n[sync]\nmodel_changes = "adopt"\n')
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    record = written_state_path(root)
    document = json.loads(record.read_text(encoding="utf-8"))
    document["written"][str(settings)].pop("model_sha256")
    record.write_text(json.dumps(document), encoding="utf-8")
    _as_old_record(root, settings)
    _edit_json(settings, defaultModel="sonnet", lastChangelogVersion="0.73.1")
    capsys.readouterr()

    assert _sync(root) == 0

    assert "adopted defaultModel into settings/pi.json (was opus)" in capsys.readouterr().out
    assert _settings(root / "settings" / "pi.json")["defaultModel"] == "sonnet"
    assert _settings(settings)["lastChangelogVersion"] == "0.73.1"


def test_a_file_recorded_without_its_preserved_keys_can_still_be_retired(
    tmp_path: Path, fake_home: Path
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, lastChangelogVersion="0.72.0")
    assert _sync(root) == 0
    (root / "loadout.toml").write_text(
        '[[source]]\nname = "test"\npath = "."\n\n[claude]\n', encoding="utf-8"
    )
    _git(root, "commit", "-qam", "no pi")

    assert _sync(root) == 0

    assert not settings.exists()


def test_retiring_a_file_whose_harness_changed_a_preserved_key_is_refused(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, lastChangelogVersion="0.72.0")
    assert _sync(root) == 0
    _edit_json(settings, lastChangelogVersion="0.73.1")
    (root / "loadout.toml").write_text(
        '[[source]]\nname = "test"\npath = "."\n\n[claude]\n', encoding="utf-8"
    )
    _git(root, "commit", "-qam", "no pi")
    capsys.readouterr()

    assert _sync(root) == 1

    assert "is no longer rendered (hand-edited)" in capsys.readouterr().err
    assert _settings(settings)["lastChangelogVersion"] == "0.73.1"


def test_after_upgrade_force_keeps_a_preserved_key_an_old_record_cannot_vouch_for(
    tmp_path: Path, fake_home: Path
) -> None:
    root = _pi(tmp_path)
    settings = _settings_path(fake_home)
    assert _sync(root) == 0
    _edit_json(settings, lastChangelogVersion="0.72.0")
    assert _sync(root) == 0
    _as_old_record(root, settings)
    _edit_json(settings, lastChangelogVersion="0.73.1")
    _add_package(root)
    assert _sync(root) == 1

    assert _sync(root, "--force") == 0

    document = _settings(settings)
    assert document["lastChangelogVersion"] == "0.73.1"
    assert document["packages"] == ["/packages/one", "/packages/two"]
