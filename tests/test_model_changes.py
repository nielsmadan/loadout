from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import loadout
from loadout.output import sha256
from loadout.written import canonical, read_written, written_state_path
from registration import register

pytestmark = pytest.mark.integration


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-C",
            str(root),
            "-c",
            "user.email=test@example.com",
            "-c",
            "user.name=test",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "init.defaultBranch=main",
            *args,
        ],
        check=True,
        capture_output=True,
    )


def _source(root: Path, manifest: str, fragments: dict[str, dict[str, object]]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "loadout.toml").write_text(
        '[[source]]\nname = "test"\npath = "."\n\n' + manifest, encoding="utf-8"
    )
    (root / "permissions.toml").write_text('[shell]\nallow = ["ls"]\n', encoding="utf-8")
    for relative, fragment in fragments.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(fragment, indent=2) + "\n", encoding="utf-8")
    register(root)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "source")
    return root


def _sync(root: Path, *extra: str) -> int:
    return loadout.main(["sync", "--root", str(root), *extra])


def _edit_json(path: Path, **changes: object) -> None:
    document = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**document, **changes}, indent=2) + "\n", encoding="utf-8")


def _claude(tmp_path: Path, policy: str | None = None) -> Path:
    table = "" if policy is None else f'\n[sync]\nmodel_changes = "{policy}"\n'
    return _source(
        tmp_path / "source",
        f'[claude]\nsettings = "claude"\n{table}',
        {"settings/claude.json": {"model": "opus", "theme": "dark"}},
    )


def test_a_model_changed_in_claude_is_restored_by_sync(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path)
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 0

    out = capsys.readouterr().out
    assert f"restored model in {settings} (was sonnet)" in out
    assert json.loads(settings.read_text(encoding="utf-8"))["model"] == "opus"


def test_a_model_change_beside_another_edit_is_still_hand_edited(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path)
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet", theme="light")
    capsys.readouterr()

    assert _sync(root) == 1

    err = capsys.readouterr().err
    assert "settings.json was modified outside loadout (hand-edited)" in err
    assert f"the change to model in {settings} would have been restored" in err
    assert json.loads(settings.read_text(encoding="utf-8"))["model"] == "sonnet"


def _settings(path: Path) -> dict[str, object]:
    loaded: dict[str, object] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def test_under_refuse_a_model_change_stays_hand_edited(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "refuse")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 1

    err = capsys.readouterr().err
    assert f"WARNING: {settings} was modified outside loadout (hand-edited)" in err
    assert "would have been" not in err
    assert _settings(settings)["model"] == "sonnet"


def test_adopt_writes_the_harness_model_into_the_settings_fragment(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 0

    out = capsys.readouterr().out
    fragment = root / "settings" / "claude.json"
    assert f"adopted model into {Path('settings') / 'claude.json'} (was opus)" in out
    assert _settings(fragment) == {"model": "sonnet", "theme": "dark"}
    assert _settings(settings)["model"] == "sonnet"
    assert loadout.main(["check", "--root", str(root)]) == 0
    assert "generated files are up to date" in capsys.readouterr().out


def test_restore_removes_a_model_the_source_does_not_set(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\nsettings = "claude"\n',
        {"settings/claude.json": {"theme": "dark"}},
    )
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 0

    assert f"removed model from {settings} (was sonnet)" in capsys.readouterr().out
    assert "model" not in _settings(settings)
    assert _settings(settings)["theme"] == "dark"


def test_adopt_adds_a_model_the_source_does_not_set_to_the_named_fragment(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\nsettings = "claude"\n\n[sync]\nmodel_changes = "adopt"\n',
        {"settings/claude.json": {"theme": "dark"}},
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", modelSettings={"opus": "high"})
    capsys.readouterr()

    assert _sync(root) == 0

    assert "adopted modelSettings into settings/claude.json (was unset)" in capsys.readouterr().out
    assert _settings(root / "settings" / "claude.json") == {
        "theme": "dark",
        "modelSettings": {"opus": "high"},
    }


def test_adopt_with_no_settings_fragment_refuses_and_names_what_to_declare(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(tmp_path / "source", '[claude]\n\n[sync]\nmodel_changes = "adopt"\n', {})
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    before = settings.read_text(encoding="utf-8")
    capsys.readouterr()

    assert _sync(root) == 1

    err = capsys.readouterr().err
    assert 'declare settings = "<name>" under [claude]' in err
    assert "nothing was written" in err
    assert settings.read_text(encoding="utf-8") == before


def test_adopt_refuses_a_key_two_fragments_set(tmp_path: Path, fake_home: Path, capsys) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\nsettings = ["base", "claude"]\n\n[sync]\nmodel_changes = "adopt"\n',
        {
            "settings/base.json": {"model": "haiku"},
            "settings/claude.json": {"model": "opus"},
        },
    )
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    before = settings.read_text(encoding="utf-8")
    capsys.readouterr()

    assert _sync(root) == 1

    err = capsys.readouterr().err
    assert "both set it; keep it in one of them" in err
    assert "nothing was written" in err
    assert settings.read_text(encoding="utf-8") == before
    assert _settings(root / "settings" / "base.json") == {"model": "haiku"}
    assert _settings(root / "settings" / "claude.json") == {"model": "opus"}


def test_a_preserved_model_key_is_the_harness_s_and_never_restored(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\nsettings = "claude"\npreserve = ["model"]\n',
        {"settings/claude.json": {"theme": "dark"}},
    )
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 0

    assert "restored" not in capsys.readouterr().out
    assert _settings(settings)["model"] == "sonnet"


def test_check_notes_a_model_change_without_calling_it_drift(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path)
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert loadout.main(["check", "--root", str(root)]) == 0
    out = capsys.readouterr().out
    assert f"note: {settings}: model was changed outside loadout; the next `loadout sync` " in out
    assert "restores it" in out

    assert loadout.main(["check", "--json", "--root", str(root)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "clean"
    assert result["model_changes"] == [
        {"path": str(settings), "keys": ["model"], "next_sync": "restore"}
    ]


def test_check_under_refuse_reports_a_model_change_as_drift(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "refuse")
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1

    result = json.loads(capsys.readouterr().out)
    assert result["drift"] == [
        {"path": str(fake_home / ".claude" / "settings.json"), "kind": "hand-edited"}
    ]
    assert result["model_changes"] == []


def test_check_still_reports_a_source_change_beside_a_model_change(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path)
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    _edit_json(root / "settings" / "claude.json", theme="light")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1

    result = json.loads(capsys.readouterr().out)
    assert result["drift"] == [
        {"path": str(fake_home / ".claude" / "settings.json"), "kind": "source-changed"}
    ]
    assert [change["keys"] for change in result["model_changes"]] == [["model"]]


def _codex(tmp_path: Path, policy: str = "restore") -> Path:
    return _source(
        tmp_path / "source",
        f'[codex]\ndefaults = "codex"\n\n[sync]\nmodel_changes = "{policy}"\n',
        {"defaults/codex.json": {"model": "gpt-5", "sandbox_mode": "read-only"}},
    )


def _codex_edit(path: Path, old: str, new: str) -> None:
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")


def test_codex_restores_its_model_and_leaves_an_effort_the_source_does_not_set(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _codex(tmp_path)
    assert _sync(root) == 0
    config = fake_home / ".codex" / "config.toml"
    _codex_edit(config, '"gpt-5"', '"gpt-6"')
    config.write_text(
        config.read_text(encoding="utf-8") + 'model_reasoning_effort = "high"\n', encoding="utf-8"
    )
    capsys.readouterr()

    assert _sync(root) == 0

    assert f"restored model in {config} (was gpt-6)" in capsys.readouterr().out
    text = config.read_text(encoding="utf-8")
    assert 'model = "gpt-5"' in text
    assert 'model_reasoning_effort = "high"' in text


def test_a_codex_model_change_is_adopted_into_defaults(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _codex(tmp_path, "adopt")
    assert _sync(root) == 0
    _codex_edit(fake_home / ".codex" / "config.toml", '"gpt-5"', '"gpt-6"')
    capsys.readouterr()

    assert _sync(root) == 0

    assert "adopted model into defaults/codex.json (was gpt-5)" in capsys.readouterr().out
    assert _settings(root / "defaults" / "codex.json") == {
        "model": "gpt-6",
        "sandbox_mode": "read-only",
    }


def test_a_codex_model_change_beside_another_owned_key_stays_owned_key(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _codex(tmp_path)
    assert _sync(root) == 0
    config = fake_home / ".codex" / "config.toml"
    _codex_edit(config, '"gpt-5"', '"gpt-6"')
    _codex_edit(config, '"read-only"', '"workspace-write"')
    capsys.readouterr()

    assert _sync(root) == 1

    err = capsys.readouterr().err
    assert f"WARNING: {config} was modified outside loadout (owned-key)" in err
    assert f"the change to model in {config} would have been restored" in err


def test_under_refuse_a_codex_model_change_stays_owned_key(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _codex(tmp_path, "refuse")
    assert _sync(root) == 0
    config = fake_home / ".codex" / "config.toml"
    _codex_edit(config, '"gpt-5"', '"gpt-6"')
    capsys.readouterr()

    assert _sync(root) == 1

    err = capsys.readouterr().err
    assert f"WARNING: {config} was modified outside loadout (owned-key)" in err
    assert '-model = "gpt-6"' in err
    assert '+model = "gpt-5"' in err


def test_a_droid_model_change_is_restored_but_autonomy_is_not_a_model_key(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    session = {"model": "opus", "reasoningEffort": "high", "autonomyLevel": "low"}
    root = _source(
        tmp_path / "source",
        '[droid]\nsettings = "droid"\n',
        {"settings/droid.json": {"sessionDefaultSettings": session}},
    )
    assert _sync(root) == 0
    settings = fake_home / ".factory" / "settings.json"
    _edit_json(settings, sessionDefaultSettings={**session, "reasoningEffort": "low"})
    capsys.readouterr()

    assert _sync(root) == 0
    assert (
        f"restored sessionDefaultSettings.reasoningEffort in {settings} (was low)"
        in capsys.readouterr().out
    )
    assert _settings(settings)["sessionDefaultSettings"] == session

    _edit_json(settings, sessionDefaultSettings={**session, "autonomyLevel": "high"})
    assert _sync(root) == 1
    assert "(hand-edited)" in capsys.readouterr().err


def test_a_pi_model_change_is_restored(tmp_path: Path, fake_home: Path, capsys) -> None:
    root = _source(
        tmp_path / "source",
        '[pi]\nsettings = "pi"\nplugins = []\n',
        {"settings/pi.json": {"defaultProvider": "anthropic", "defaultModel": "opus"}},
    )
    assert _sync(root) == 0
    settings = fake_home / ".pi" / "agent" / "settings.json"
    _edit_json(settings, defaultModel="sonnet", defaultThinkingLevel="high")
    capsys.readouterr()

    assert _sync(root) == 0

    out = capsys.readouterr().out
    assert f"restored defaultModel in {settings} (was sonnet)" in out
    assert f"removed defaultThinkingLevel from {settings} (was high)" in out
    assert _settings(settings)["defaultModel"] == "opus"


def test_a_devin_model_change_is_restored(tmp_path: Path, fake_home: Path, capsys) -> None:
    root = _source(
        tmp_path / "source",
        '[devin]\nsettings = "devin"\n',
        {"settings/devin.json": {"agent": {"model": "opus"}}},
    )
    assert _sync(root) == 0
    config = fake_home / ".config" / "devin" / "config.json"
    document = _settings(config)
    config.write_text(
        json.dumps({**document, "agent": {"model": "swe"}, "theme_mode": "dark"}), encoding="utf-8"
    )
    capsys.readouterr()

    assert _sync(root) == 0

    assert f"restored agent.model in {config} (was swe)" in capsys.readouterr().out
    assert _settings(config)["agent"] == {"model": "opus"}
    assert _settings(config)["theme_mode"] == "dark"


def test_a_cursor_model_change_is_restored(tmp_path: Path, fake_home: Path, capsys) -> None:
    selected = {"modelId": "claude-sonnet-5-5", "parameters": []}
    root = _source(
        tmp_path / "source",
        '[cursor]\nsettings = "cursor"\n',
        {"settings/cursor.json": {"selectedModel": selected, "hasChangedDefaultModel": True}},
    )
    assert _sync(root) == 0
    config = fake_home / ".cursor" / "cli-config.json"
    _edit_json(config, selectedModel={**selected, "modelId": "gpt-5.2"})
    capsys.readouterr()

    assert _sync(root) == 0

    assert f"restored selectedModel.modelId in {config} (was gpt-5.2)" in capsys.readouterr().out
    assert _settings(config)["selectedModel"] == selected


def test_a_source_adopt_cannot_write_leaves_the_harness_file_alone(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    before = settings.read_text(encoding="utf-8")
    folder = root / "settings"
    folder.chmod(0o555)
    try:
        assert _sync(root) == 3
    finally:
        folder.chmod(0o755)

    assert "cannot write the adopted model change" in capsys.readouterr().err
    assert settings.read_text(encoding="utf-8") == before
    assert _settings(folder / "claude.json")["model"] == "opus"


def test_under_adopt_a_withheld_model_change_says_it_would_have_been_adopted(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet", theme="light")
    capsys.readouterr()

    assert _sync(root) == 1

    assert f"the change to model in {settings} would have been adopted" in capsys.readouterr().err
    assert _settings(root / "settings" / "claude.json")["model"] == "opus"


def test_adopt_writes_to_the_fragment_that_sets_the_key_else_the_last_one(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\nsettings = ["base", "claude"]\n\n[sync]\nmodel_changes = "adopt"\n',
        {
            "settings/base.json": {"model": "opus", "theme": "dark"},
            "settings/claude.json": {"verbose": True},
        },
    )
    assert _sync(root) == 0
    _edit_json(
        fake_home / ".claude" / "settings.json", model="sonnet", modelSettings={"opus": "max"}
    )
    capsys.readouterr()

    assert _sync(root) == 0

    assert _settings(root / "settings" / "base.json") == {"model": "sonnet", "theme": "dark"}
    assert _settings(root / "settings" / "claude.json") == {
        "verbose": True,
        "modelSettings": {"opus": "max"},
    }


def test_adopt_deletes_a_key_the_harness_removed_from_its_fragment(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    document = _settings(settings)
    del document["model"]
    settings.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    capsys.readouterr()

    assert _sync(root) == 0

    assert (
        "adopted the removal of model from settings/claude.json (was opus)"
        in capsys.readouterr().out
    )
    assert _settings(root / "settings" / "claude.json") == {"theme": "dark"}


def test_adopt_keeps_a_model_the_source_changed_since_the_last_sync(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, modelSettings={"opus": "max"})
    fragment = root / "settings" / "claude.json"
    _edit_json(fragment, model="sonnet")
    _git(root, "commit", "-qam", "sonnet")
    capsys.readouterr()

    assert _sync(root) == 0

    assert "adopted modelSettings into settings/claude.json (was unset)" in capsys.readouterr().out
    assert _settings(fragment) == {
        "model": "sonnet",
        "theme": "dark",
        "modelSettings": {"opus": "max"},
    }
    assert _settings(settings)["model"] == "sonnet"


def test_check_names_a_source_change_to_a_model_key_beside_the_harness_s(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path)
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, modelSettings={"opus": "max"})
    _edit_json(root / "settings" / "claude.json", model="sonnet")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1

    result = json.loads(capsys.readouterr().out)
    assert result["drift"] == [{"path": str(settings), "kind": "source-changed"}]
    assert [change["keys"] for change in result["model_changes"]] == [["modelSettings"]]


def test_adopt_records_what_it_wrote_from_the_adopted_source(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")

    assert _sync(root) == 0

    hashes = dict(read_written(root)[settings].model_sha256)
    assert hashes["model"] == sha256(canonical("sonnet").encode())


def test_adopt_with_only_a_plugins_fragment_for_pi_refuses_and_leaves_it_alone(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    kit = {"plugins": {"docs": {"source": "npm:docs-pkg"}}}
    root = _source(
        tmp_path / "source",
        '[pi]\nplugins = ["kit"]\n\n[sync]\nmodel_changes = "adopt"\n',
        {"plugins/kit.json": kit},
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".pi" / "agent" / "settings.json", defaultModel="sonnet")
    capsys.readouterr()

    assert _sync(root) == 1

    assert 'declare settings = "<name>" under [pi]' in capsys.readouterr().err
    assert _settings(root / "plugins" / "kit.json") == kit


def test_check_calls_a_change_adopt_cannot_take_drift(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(tmp_path / "source", '[claude]\n\n[sync]\nmodel_changes = "adopt"\n', {})
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1

    result = json.loads(capsys.readouterr().out)
    assert result["drift"] == [{"path": str(settings), "kind": "hand-edited"}]
    assert result["model_changes"] == []
    assert any(
        note.startswith(f"the next `loadout sync` cannot adopt model from {settings}")
        for note in result["notes"]
    )


def test_check_says_adopt_takes_several_keys_into_the_source(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[pi]\nsettings = "pi"\nplugins = []\n\n[sync]\nmodel_changes = "adopt"\n',
        {"settings/pi.json": {"defaultModel": "opus"}},
    )
    assert _sync(root) == 0
    settings = fake_home / ".pi" / "agent" / "settings.json"
    _edit_json(settings, defaultModel="sonnet", defaultThinkingLevel="high")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 0

    result = json.loads(capsys.readouterr().out)
    assert result["model_changes"] == [
        {
            "path": str(settings),
            "keys": ["defaultModel", "defaultThinkingLevel"],
            "next_sync": "adopt",
        }
    ]
    assert (
        f"{settings}: defaultModel, defaultThinkingLevel were changed outside loadout; the next "
        "`loadout sync` adopts them into the source" in result["notes"]
    )


def test_adopt_writes_into_a_base_file_of_an_explicit_target(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[permissions.claude]\nrender = "claude"\ndestinations = ["~/.claude/settings.json"]\n'
        'base = "claude.base.json"\n\n[sync]\nmodel_changes = "adopt"\n',
        {"claude.base.json": {"model": "opus"}},
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 0

    assert "adopted model into claude.base.json (was opus)" in capsys.readouterr().out
    assert _settings(root / "claude.base.json") == {"model": "sonnet"}


def test_an_output_inside_the_source_is_not_a_file_a_harness_saves(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[permissions.claude]\nrender = "claude"\noutput = "perm/claude.json"\n'
        'base = "claude.base.json"\n',
        {"claude.base.json": {"model": "opus"}},
    )
    assert _sync(root) == 0
    output = root / "perm" / "claude.json"
    _edit_json(output, model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 1

    assert f"{Path('perm') / 'claude.json'} was modified outside loadout (hand-edited)" in (
        capsys.readouterr().err
    )
    assert _settings(output)["model"] == "sonnet"


def test_adopt_writes_no_fragment_in_another_source(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    team = tmp_path / "team"
    (team / "settings").mkdir(parents=True)
    (team / "settings" / "claude.json").write_text('{"model": "opus"}\n', encoding="utf-8")
    root = _source(
        tmp_path / "source",
        f'[[source]]\nname = "team"\npath = "{team}"\n\n'
        '[claude]\nsettings = "team/claude"\n\n[sync]\nmodel_changes = "adopt"\n',
        {},
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 1

    assert "is in another source, which sync does not write into" in capsys.readouterr().err
    assert _settings(team / "settings" / "claude.json") == {"model": "opus"}


def test_adopt_puts_back_a_fragment_when_a_later_one_cannot_be_written(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\nsettings = "claude"\n\n[codex]\ndefaults = "codex"\n\n'
        '[sync]\nmodel_changes = "adopt"\n',
        {
            "settings/claude.json": {"model": "opus"},
            "defaults/codex.json": {"model": "gpt-5"},
        },
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    _codex_edit(fake_home / ".codex" / "config.toml", '"gpt-5"', '"gpt-6"')
    defaults = root / "defaults"
    defaults.chmod(0o555)
    try:
        assert _sync(root) == 3
    finally:
        defaults.chmod(0o755)

    assert "no fragment was changed" in capsys.readouterr().err
    assert _settings(root / "settings" / "claude.json") == {"model": "opus"}
    assert _settings(defaults / "codex.json") == {"model": "gpt-5"}


def test_restore_leaves_a_file_with_no_baseline_to_the_guard(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path)
    assert _sync(root) == 0
    written_state_path(root).unlink()
    shutil.rmtree(root / ".git")
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 1

    assert f"{settings} was modified outside loadout (unknown)" in capsys.readouterr().err
    assert _settings(settings)["model"] == "sonnet"


def test_a_harness_dropping_its_emptied_model_table_is_a_model_change(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[droid]\nsettings = "droid"\n',
        {"settings/droid.json": {"sessionDefaultSettings": {"model": "opus"}}},
    )
    assert _sync(root) == 0
    settings = fake_home / ".factory" / "settings.json"
    document = _settings(settings)
    del document["sessionDefaultSettings"]
    settings.write_text(json.dumps(document), encoding="utf-8")
    capsys.readouterr()

    assert _sync(root) == 0

    assert f"restored sessionDefaultSettings.model in {settings} (was unset)" in (
        capsys.readouterr().out
    )
    assert _settings(settings)["sessionDefaultSettings"] == {"model": "opus"}


def test_a_codex_record_without_per_key_hashes_still_refuses_as_unknown(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _codex(tmp_path)
    assert _sync(root) == 0
    record = written_state_path(root)
    document = json.loads(record.read_text(encoding="utf-8"))
    config = fake_home / ".codex" / "config.toml"
    document["written"][str(config)].pop("owned_sha256")
    record.write_text(json.dumps(document), encoding="utf-8")
    _codex_edit(config, '"gpt-5"', '"gpt-6"')
    capsys.readouterr()

    assert _sync(root) == 1

    assert f"{config} was modified outside loadout (unknown)" in capsys.readouterr().err


def test_an_adoption_a_later_fragment_overrides_stops_before_writing(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[droid]\nsettings = ["base", "droid"]\n\n[sync]\nmodel_changes = "adopt"\n',
        {
            "settings/base.json": {"sessionDefaultSettings": {"model": "opus"}},
            "settings/droid.json": {"sessionDefaultSettings": None},
        },
    )
    assert _sync(root) == 0
    settings = fake_home / ".factory" / "settings.json"
    _edit_json(settings, sessionDefaultSettings={"model": "sonnet"})
    capsys.readouterr()

    assert _sync(root) == 1

    assert (
        f"WARNING: cannot adopt sessionDefaultSettings.model from {settings}: another fragment "
        "decides it after the one adopt writes, so the harness would not get it"
    ) in capsys.readouterr().err
    assert _settings(root / "settings" / "base.json") == {
        "sessionDefaultSettings": {"model": "opus"}
    }
    assert _settings(settings)["sessionDefaultSettings"] == {"model": "sonnet"}


def test_adopt_writes_no_fragment_in_a_source_nested_in_the_global_one(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[[source]]\nname = "team"\npath = "team"\n\n'
        '[claude]\nsettings = "team/claude"\n\n[sync]\nmodel_changes = "adopt"\n',
        {"team/settings/claude.json": {"model": "opus"}},
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 1

    assert (
        f"{Path('team') / 'settings' / 'claude.json'} is in another source, which sync does not "
        "write into" in capsys.readouterr().err
    )
    assert _settings(root / "team" / "settings" / "claude.json") == {"model": "opus"}


def test_adopt_refuses_a_model_both_the_source_and_the_harness_changed(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    fragment = root / "settings" / "claude.json"
    _edit_json(fragment, model="haiku")
    _git(root, "commit", "-qam", "haiku")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1
    assert json.loads(capsys.readouterr().out)["model_changes"] == []
    assert _sync(root) == 1

    assert "the source changed it too since the last sync" in capsys.readouterr().err
    assert _settings(fragment)["model"] == "haiku"


def test_adopt_refuses_a_codex_model_both_sides_changed(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _codex(tmp_path, "adopt")
    assert _sync(root) == 0
    _codex_edit(fake_home / ".codex" / "config.toml", '"gpt-5"', '"gpt-6"')
    _edit_json(root / "defaults" / "codex.json", model="gpt-7")
    _git(root, "commit", "-qam", "gpt-7")
    capsys.readouterr()

    assert _sync(root) == 1

    assert "the source changed it too since the last sync" in capsys.readouterr().err
    assert _settings(root / "defaults" / "codex.json")["model"] == "gpt-7"


def test_a_scalar_beside_the_model_keeps_the_source_s_change(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\nsettings = "claude"\n\n[sync]\nmodel_changes = "adopt"\n',
        {"settings/claude.json": {"model": "opus", "agent": "reviewer"}},
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", modelSettings={"opus": "max"})
    fragment = root / "settings" / "claude.json"
    _edit_json(fragment, model="sonnet")
    _git(root, "commit", "-qam", "sonnet")

    assert _sync(root) == 0

    assert _settings(fragment)["model"] == "sonnet"


def test_a_record_from_before_per_key_hashes_still_keeps_the_source_s_change(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _claude(tmp_path, "adopt")
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    record = written_state_path(root)
    document = json.loads(record.read_text(encoding="utf-8"))
    document["written"][str(settings)].pop("model_sha256")
    record.write_text(json.dumps(document), encoding="utf-8")
    _edit_json(settings, modelSettings={"opus": "max"})
    fragment = root / "settings" / "claude.json"
    _edit_json(fragment, model="sonnet")
    _git(root, "commit", "-qam", "sonnet")
    capsys.readouterr()

    assert _sync(root) == 0

    assert "adopted modelSettings into settings/claude.json (was unset)" in capsys.readouterr().out
    assert _settings(fragment)["model"] == "sonnet"


def test_one_refused_adoption_holds_every_model_change_in_check(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[claude]\n\n[codex]\ndefaults = "codex"\n\n[sync]\nmodel_changes = "adopt"\n',
        {"defaults/codex.json": {"model": "gpt-5"}},
    )
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    config = fake_home / ".codex" / "config.toml"
    _edit_json(settings, model="sonnet")
    _codex_edit(config, '"gpt-5"', '"gpt-6"')
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1

    result = json.loads(capsys.readouterr().out)
    assert result["model_changes"] == []
    assert sorted((item["path"], item["kind"]) for item in result["drift"]) == sorted(
        [(str(settings), "hand-edited"), (str(config), "owned-key")]
    )


def test_a_refused_adoption_of_a_removed_key_is_drift_of_that_kind(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[[source]]\nname = "team"\npath = "team"\n\n'
        '[codex]\ndefaults = "team/codex"\n\n[sync]\nmodel_changes = "adopt"\n',
        {"team/defaults/codex.json": {"model": "gpt-5"}},
    )
    assert _sync(root) == 0
    config = fake_home / ".codex" / "config.toml"
    _codex_edit(config, 'model = "gpt-5"\n', "")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1

    assert json.loads(capsys.readouterr().out)["drift"] == [
        {"path": str(config), "kind": "owned-key-removed"}
    ]


def test_a_refused_adoption_beside_a_source_change_is_one_drift_of_the_refused_kind(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(tmp_path / "source", '[claude]\n\n[sync]\nmodel_changes = "adopt"\n', {})
    assert _sync(root) == 0
    settings = fake_home / ".claude" / "settings.json"
    _edit_json(settings, model="sonnet")
    (root / "permissions.toml").write_text('[shell]\nallow = ["ls", "pwd"]\n', encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["check", "--json", "--root", str(root)]) == 1

    assert json.loads(capsys.readouterr().out)["drift"] == [
        {"path": str(settings), "kind": "hand-edited"}
    ]


def test_adopt_names_what_to_declare_for_an_explicit_target(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    root = _source(
        tmp_path / "source",
        '[permissions.claude]\nrender = "claude"\ndestinations = ["~/.claude/settings.json"]\n\n'
        '[sync]\nmodel_changes = "adopt"\n',
        {},
    )
    assert _sync(root) == 0
    _edit_json(fake_home / ".claude" / "settings.json", model="sonnet")
    capsys.readouterr()

    assert _sync(root) == 1

    assert 'declare base = "<file>" under [permissions.claude]' in capsys.readouterr().err


def test_check_refuses_an_unregistered_source_before_reading_its_sync_table(
    tmp_path: Path, fake_home: Path, capsys
) -> None:
    folder = tmp_path / "clone"
    folder.mkdir()
    (folder / "loadout.toml").write_text(
        '[[source]]\nname = "c"\npath = "."\n\n[claude]\n\n[sync]\nmodel_changes = "bogus"\n',
        encoding="utf-8",
    )

    assert loadout.main(["check", "--root", str(folder)]) == 3

    err = capsys.readouterr().err
    assert "this machine has no registered source" in err
    assert "model_changes must be one of" not in err
