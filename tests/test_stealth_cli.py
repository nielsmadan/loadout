from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import Any

import pytest

import loadout
from fixture_root import STEALTH_FIXTURES, build_root
from loadout import commands, stealth_commands, stealth_record, stealth_sync
from loadout.exclude import (
    BLOCK_BEGIN,
    GlobalIgnoreState,
    global_pattern,
    read_personal_block,
    write_global_state,
)
from loadout.init_workflow import INTERRUPTED
from loadout.machine import config_dir
from loadout.stealth_record import (
    RECORDS_DIR,
    empty_record,
    stealth_record_path,
    write_stealth_record,
)
from loadout.stealth_registry import load_registry, stealth_path
from loadout.written import read_personal, written_state_path
from registration import register
from test_kept_numbers import FOREIGN

pytestmark = pytest.mark.integration

NAME = "fixture"
LOCAL = "CLAUDE.local.md"
SETTINGS = ".claude/settings.local.json"
APPROVAL = "Bash(git status:*)"
UVX = "uvx --python 3.13 --from git+https://github.com/nielsmadan/loadout.git@v0.10.0"
FIRST_REMOVE = (
    f"first remove any overlay 0.10.0 registered with `{UVX} loadout overlay remove NAME --yes`"
)


@pytest.fixture(autouse=True)
def isolated_git(fake_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(fake_home / "test-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@e", "-c", "user.name=t", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def _repo(home: Path, name: str) -> Path:
    root = home / name
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "AGENTS.md").write_text("Team instructions.\n", encoding="utf-8")
    _git(root, "add", "AGENTS.md")
    _git(root, "commit", "-q", "-m", "team")
    return root.resolve()


def _stealth(home: Path, *names: str) -> tuple[Path, list[Path]]:
    folder = home / "stealth" / NAME
    shutil.copytree(STEALTH_FIXTURES, folder)
    roots = [_repo(home, f"stealth-fixture-{name}") for name in names]
    assert loadout.main(["stealth", "add", str(folder)]) == 0
    return folder.resolve(), roots


def _edit_source(folder: Path) -> None:
    personal = folder / "instructions" / "personal.md"
    personal.write_text(personal.read_text(encoding="utf-8") + "\nEdited.\n", encoding="utf-8")


def _files(root: Path) -> list[str]:
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(root).parts
    )


def _record(folder: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(stealth_record_path(folder).read_text(encoding="utf-8"))
    return document


def _global_source(tmp_path: Path) -> Path:
    source = register(build_root(tmp_path))
    assert loadout.main(["sync", "--root", str(source), "--force"]) == 0
    return source


def _stamps(root: Path) -> dict[str, int]:
    return {name: (root / name).stat().st_mtime_ns for name in _files(root)}


def test_stealth_sync_records_the_copied_skill_bytes_and_mode(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    manifest = folder / "loadout.toml"
    with manifest.open("a", encoding="utf-8") as handle:
        handle.write("\n[skills.probe]\nrender = false\n")
    document = folder / "skills/probe/SKILL.md"
    payload = document.read_bytes().replace(b"\n", b"\r\n")
    document.write_bytes(payload)
    document.chmod(0o751)

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    deployed = root / ".claude/skills/probe/SKILL.md"
    assert deployed.read_bytes() == payload
    assert deployed.stat().st_mode & 0o777 == 0o751
    capsys.readouterr()
    assert loadout.main(["check", "--stealth", NAME, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["drift"] == []


def test_sync_in_a_target_syncs_only_that_target(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, (first, second) = _stealth(fake_home, "a", "b")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _edit_source(folder)
    untouched = _record(folder)["targets"][str(second)]
    stamps = _stamps(second)
    monkeypatch.chdir(first / ".claude")

    assert loadout.main(["sync"]) == 0

    assert "Edited." in (first / LOCAL).read_text(encoding="utf-8")
    assert "Edited." not in (second / LOCAL).read_text(encoding="utf-8")
    assert _stamps(second) == stamps
    assert _record(folder)["targets"][str(second)] == untouched


def test_sync_in_the_stealth_folder_or_by_name_syncs_every_target(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, roots = _stealth(fake_home, "a", "b")
    monkeypatch.chdir(folder)
    assert loadout.main(["sync"]) == 0
    assert all((root / LOCAL).is_file() for root in roots)
    _edit_source(folder)
    elsewhere = fake_home / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert all("Edited." in (root / LOCAL).read_text(encoding="utf-8") for root in roots)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", "nope"]) == 3
    assert "no stealth source named nope is registered; registered stealth sources: fixture" in (
        capsys.readouterr().err
    )


def test_global_sync_writes_the_global_source_and_every_healthy_target(
    fake_home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _global_source(tmp_path)
    primary = fake_home / ".harness-a" / "PRIMARY.md"
    primary.unlink()
    _, (healthy, broken) = _stealth(fake_home, "a", "b")
    (broken / "opencode.json").write_text("{not json\n", encoding="utf-8")

    assert loadout.main(["sync", "--global"]) == 3

    out = capsys.readouterr()
    assert primary.is_file()
    assert (healthy / LOCAL).is_file()
    assert (broken / "opencode.json").read_text(encoding="utf-8") == "{not json\n"
    assert f"stealth {NAME}: ~/stealth-fixture-b: refused: opencode.json is not a JSON " in out.err


def test_global_force_does_not_force_a_stealth_source_and_names_the_stealth_command(
    fake_home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _global_source(tmp_path)
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--global"]) == 0
    edited = (root / LOCAL).read_text(encoding="utf-8") + "Mine.\n"
    (root / LOCAL).write_text(edited, encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--global", "--force"]) == 1
    assert (root / LOCAL).read_text(encoding="utf-8") == edited
    assert f"run `loadout sync --stealth {NAME} --force` to discard them" in (
        capsys.readouterr().err
    )

    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 0
    assert "Mine." not in (root / LOCAL).read_text(encoding="utf-8")


def test_an_owned_rule_removed_on_disk_exits_1_until_force(fake_home: Path) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    path = root / SETTINGS
    document = json.loads(path.read_text(encoding="utf-8"))
    assert APPROVAL in document["permissions"]["allow"]
    document["permissions"]["allow"].remove(APPROVAL)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    assert loadout.main(["sync", "--stealth", NAME]) == 1
    assert APPROVAL not in json.loads(path.read_text(encoding="utf-8"))["permissions"]["allow"]
    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 0
    assert APPROVAL in json.loads(path.read_text(encoding="utf-8"))["permissions"]["allow"]


def test_an_unreadable_own_record_exits_3_until_force(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    stealth_record_path(folder).write_text("{broken", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 3
    assert str(stealth_record_path(folder)) in capsys.readouterr().err
    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 0
    assert str(root) in _record(folder)["targets"]


def test_a_folder_without_git_that_the_pattern_matches_is_skipped_at_exit_0(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    (fake_home / "stealth-fixture-plain").mkdir()

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert (root / LOCAL).is_file()
    assert f"stealth {NAME}: ~/stealth-fixture-plain: skipped: " in capsys.readouterr().err


def test_usage_errors_exit_2(fake_home: Path) -> None:
    assert loadout.main(["sync", "--stealth", "x", "--profile", "p"]) == 2
    assert loadout.main(["check", "--stealth", "x", "--staged"]) == 2
    assert loadout.main(["sync", "--stealth", "x", "--global"]) == 2
    folder = fake_home / "stealth" / "named"
    shutil.copytree(STEALTH_FIXTURES, folder)
    assert loadout.main(["stealth", "add", str(folder), "--name", "Not_Valid"]) == 2
    assert loadout.main(["stealth", "add", str(folder), "--name", "valid"]) == 0


@pytest.mark.parametrize("argv", [["overlay"], ["overlay", "list"], ["overlay", "remove", NAME]])
def test_the_overlay_command_is_refused_naming_stealth(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert loadout.main(argv) == 2
    assert capsys.readouterr().err.endswith(
        f"loadout: error: `overlay` is now `stealth`; {FIRST_REMOVE}, then use "
        "`loadout stealth add`, `list` or `remove`\n"
    )


@pytest.mark.parametrize(
    ("argv", "command"),
    [(["sync", "--overlay", NAME], "sync"), (["check", f"--overlay={NAME}"], "check")],
)
def test_the_overlay_option_is_refused_naming_stealth(
    argv: list[str], command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert loadout.main(argv) == 2
    assert capsys.readouterr().err.endswith(
        f"loadout: error: `--overlay` is now `--stealth`; {FIRST_REMOVE}, then use "
        f"`loadout {command} --stealth NAME`\n"
    )


def test_check_json_with_the_overlay_option_answers_with_the_rename(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert loadout.main(["check", "--overlay", NAME, "--json"]) == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "error",
        "exit_code": 2,
        "error": f"`--overlay` is now `--stealth`; {FIRST_REMOVE}, then use "
        "`loadout check --stealth NAME`",
    }


@pytest.mark.parametrize("command", [["stealth", "add"], ["sync", "--root"], ["check", "--root"]])
def test_an_overlay_table_is_refused_naming_the_stealth_table(
    fake_home: Path, command: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    folder = fake_home / "stealth" / NAME
    shutil.copytree(STEALTH_FIXTURES, folder)
    manifest = folder / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace("[stealth]", "[overlay]", 1), encoding="utf-8"
    )

    assert loadout.main([*command, str(folder)]) == 3
    assert capsys.readouterr().err == (
        f"loadout: {manifest}: `[overlay]` is now `[stealth]`; {FIRST_REMOVE}, then rename the table\n"
    )
    assert load_registry(stealth_path()) == ()


def test_an_overlay_table_in_a_global_manifest_is_refused_naming_the_stealth_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _global_source(tmp_path)
    manifest = source / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8") + "\n[overlay]\ntargets = []\n", encoding="utf-8"
    )

    assert loadout.main(["check", "--global"]) == 3
    assert capsys.readouterr().err == (
        f"loadout: {manifest}: `[overlay]` is now `[stealth]`; {FIRST_REMOVE}, then rename the table\n"
    )


def test_a_stealth_folder_holding_a_templates_directory_registers_and_checks(
    fake_home: Path,
) -> None:
    folder = fake_home / "stealth" / NAME
    shutil.copytree(STEALTH_FIXTURES, folder)
    (folder / "templates").mkdir()
    (folder / "templates" / "note.md").write_text("x\n", encoding="utf-8")
    _repo(fake_home, "stealth-fixture-a")

    assert loadout.main(["stealth", "add", str(folder)]) == 0
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert loadout.main(["check", "--stealth", NAME]) == 0
    assert _registry_names() == {NAME: False}


def test_a_repository_no_stealth_source_targets_and_without_a_manifest_exits_3(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stealth(fake_home, "a")
    other = _repo(fake_home, "unrelated")
    monkeypatch.chdir(other)

    assert loadout.main(["sync"]) == 3
    assert f"and no registered stealth source targets {other}" in capsys.readouterr().err


def _project(home: Path) -> Path:
    root = _repo(home, "stealth-fixture-project")
    (root / "loadout" / "instructions").mkdir(parents=True)
    (root / "loadout" / "config.toml").write_text(
        'harnesses = ["claude"]\ninstructions = ["team"]\n', encoding="utf-8"
    )
    (root / "loadout" / "instructions" / "team.md").write_text("Team.\n", encoding="utf-8")
    return root


def test_a_project_the_stealth_source_never_wrote_gets_its_servers_and_checks_as_one_object(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home)
    root = _project(fake_home)
    monkeypatch.chdir(root)

    assert loadout.main(["sync"]) == 0
    assert _claude_servers(fake_home, root) == ["docs", "local-tool"]
    assert _record(folder)["targets"][str(root)]["written"] == {}
    assert "# Personal" in (root / LOCAL).read_text(encoding="utf-8")
    assert (root / "CLAUDE.md").is_file()
    (root / "CLAUDE.md").unlink()
    capsys.readouterr()

    assert loadout.main(["check", "--json"]) == 1

    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["exit_code"], result["errors"]) == ("drift", 1, [])
    assert result["drift"] == [{"path": str(root / "CLAUDE.md"), "kind": "missing"}]


def _claude_servers(home: Path, root: Path) -> list[str]:
    projects = json.loads((home / ".claude.json").read_text(encoding="utf-8"))["projects"]
    return sorted(projects.get(str(root), {}).get("mcpServers", {}))


def _registry_names() -> dict[str, bool]:
    return {stealth.name: stealth.removing for stealth in load_registry(stealth_path())}


def _assert_removed(folder: Path, roots: list[Path], home: Path) -> None:
    for root in roots:
        assert _files(root) == ["AGENTS.md"]
        exclude = (root / ".git" / "info" / "exclude").read_text(encoding="utf-8")
        assert BLOCK_BEGIN.format(name=NAME) not in exclude
    projects = json.loads((home / ".claude.json").read_text(encoding="utf-8")).get("projects", {})
    assert [projects.get(str(root), {}).get("mcpServers", {}) for root in roots] == [
        {} for _ in roots
    ]
    assert not stealth_record_path(folder).exists()
    assert NAME not in _registry_names()


def test_remove_retires_every_output_and_unregisters(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, roots = _stealth(fake_home, "a", "b")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert all((root / LOCAL).is_file() for root in roots)
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert f"removed stealth source {NAME}" in capsys.readouterr().out
    _assert_removed(folder, roots, fake_home)


def _entries(root: Path) -> list[str]:
    return sorted(
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if ".git" not in path.relative_to(root).parts
    )


def test_remove_takes_away_the_folders_its_files_emptied(fake_home: Path) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert {".codex", ".factory", ".pi"} <= set(_entries(root))

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert _entries(root) == ["AGENTS.md"]
    assert (root / ".git" / "HEAD").is_file()


def test_remove_keeps_a_folder_holding_a_file_loadout_never_wrote(fake_home: Path) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    notes = root / ".codex" / "rules" / "notes.txt"
    notes.write_text("mine\n", encoding="utf-8")

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert _entries(root) == [".codex", ".codex/rules", ".codex/rules/notes.txt", "AGENTS.md"]
    assert notes.read_text(encoding="utf-8") == "mine\n"


def test_narrowing_the_targets_takes_away_the_folders_the_retired_files_emptied(
    fake_home: Path,
) -> None:
    folder, (kept, dropped) = _stealth(fake_home, "a", "b")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _retarget(folder, "~/stealth-fixture-a")

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert _entries(dropped) == ["AGENTS.md"]
    assert {".codex", ".factory", ".pi"} <= set(_entries(kept))


def test_a_deleted_target_is_reported_as_gone_and_its_servers_retired(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (kept, gone) = _stealth(fake_home, "a", "b")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    shutil.rmtree(gone)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    out = capsys.readouterr().out.splitlines()
    assert any(
        line.startswith(f"stealth {NAME}: ~/stealth-fixture-b is gone; nothing there was retired.")
        for line in out
    )
    assert f"stealth {NAME}: ~/stealth-fixture-a: Up to date." in out
    projects = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))["projects"]
    assert sorted(projects[str(kept)]["mcpServers"]) == ["docs", "local-tool"]
    assert projects[str(gone)]["mcpServers"] == {}


def test_remove_names_what_to_delete_in_a_target_that_moved_and_retires_the_rest(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (kept, gone) = _stealth(fake_home, "a", "b")
    mine = gone / ".claude" / "settings.local.json"
    mine.parent.mkdir()
    mine.write_text('{\n  "theme": "dark"\n}\n', encoding="utf-8")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    written = _files(gone)
    moved = fake_home / "moved"
    shutil.move(gone, moved)
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    out = capsys.readouterr().out.splitlines()
    lead = (
        f"stealth {NAME}: ~/stealth-fixture-b is gone; nothing there was retired. If you moved "
        "it, in its new location delete "
    )
    (line,) = [line for line in out if line.startswith(lead)]
    deleted, _, documents = line.removeprefix(lead).partition(
        ", and take the stealth source's keys out of "
    )
    listed, _, block = deleted.rpartition(" and ")
    assert block == f'the "loadout stealth {NAME}" block in .git/info/exclude'
    shared = re.split(r", | and ", documents)
    assert ".claude/settings.local.json" in shared
    assert sorted([*listed.split(", "), *shared]) == [
        name for name in written if name != "AGENTS.md"
    ]
    assert _files(moved) == written
    assert BLOCK_BEGIN.format(name=NAME) in (moved / ".git" / "info" / "exclude").read_text(
        encoding="utf-8"
    )
    assert _files(kept) == ["AGENTS.md"]
    assert f"stealth {NAME}: ~/stealth-fixture-a: retired CLAUDE.local.md" in out


def test_remove_takes_the_block_out_when_a_document_the_user_had_is_left_behind(
    fake_home: Path,
) -> None:
    root = _repo(fake_home, "stealth-fixture-a")
    (root / "opencode.json").write_text(
        '{"$schema": "https://opencode.ai/config.json"}\n', encoding="utf-8"
    )
    folder, _ = _stealth(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert "mcp" in json.loads((root / "opencode.json").read_text(encoding="utf-8"))

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert json.loads((root / "opencode.json").read_text(encoding="utf-8")) == {
        "$schema": "https://opencode.ai/config.json"
    }
    exclude = (root / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert BLOCK_BEGIN.format(name=NAME) not in exclude
    assert _git(root, "status", "--porcelain") == "?? opencode.json\n"
    assert not stealth_record_path(folder).exists()


def test_remove_completes_from_the_record_after_the_stealth_folder_is_deleted(
    fake_home: Path,
) -> None:
    folder, roots = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    shutil.rmtree(folder)

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    _assert_removed(folder, roots, fake_home)


def test_remove_of_a_hand_edited_output_stops_and_leaves_the_stealth_source_being_removed(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    edited = (root / LOCAL).read_text(encoding="utf-8") + "Mine.\n"
    (root / LOCAL).write_text(edited, encoding="utf-8")

    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 1
    err = capsys.readouterr().err
    assert (root / LOCAL).read_text(encoding="utf-8") == edited
    assert _registry_names() == {NAME: True}
    assert stealth_record_path(folder).is_file()
    assert (
        "Removal stopped — the '-' lines would be lost. "
        f"Run `loadout stealth remove {NAME} --force` to discard them."
    ) in err
    assert (
        f"`loadout stealth remove {NAME} --force` first keeps each whole file it replaces or "
        "deletes as <file>.backup."
    ) in err
    assert err.endswith(
        f"stealth {NAME}: not removed; the registration and record are kept — fix the "
        f"problems above, then run `loadout stealth remove {NAME}` again\n"
    )

    assert loadout.main(["sync", "--stealth", NAME]) == 3
    assert f"being removed; run `loadout stealth remove {NAME}`" in capsys.readouterr().err

    assert loadout.main(["stealth", "remove", NAME, "--yes", "--force"]) == 0
    backup = root / f"{LOCAL}.backup"
    assert backup.read_text(encoding="utf-8") == edited
    backup.unlink()
    _assert_removed(folder, [root], fake_home)


def _backup_note(root: Path, name: str) -> str:
    return f"note: stealth {NAME}: ~/{root.name}: kept the previous {name} as {name}.backup"


def test_remove_force_keeps_an_edited_output_as_a_backup_git_shows(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    edited = (root / LOCAL).read_bytes() + b"My notes.\n"
    (root / LOCAL).write_bytes(edited)
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--force", "--yes"]) == 0

    assert not (root / LOCAL).exists()
    assert (root / f"{LOCAL}.backup").read_bytes() == edited
    assert _backup_note(root, LOCAL) in capsys.readouterr().out.splitlines()
    assert "?? CLAUDE.local.md.backup" in _git(root, "status", "--short").splitlines()


def test_sync_force_keeps_an_edited_output_as_a_backup_and_writes_the_render(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    rendered = (root / LOCAL).read_bytes()
    edited = rendered + b"My notes.\n"
    (root / LOCAL).write_bytes(edited)
    (root / LOCAL).chmod(0o600)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 0

    assert (root / LOCAL).read_bytes() == rendered
    assert (root / f"{LOCAL}.backup").read_bytes() == edited
    assert (root / f"{LOCAL}.backup").stat().st_mode & 0o777 == 0o600
    assert _backup_note(root, LOCAL) in capsys.readouterr().out.splitlines()


def test_a_stray_backup_beside_an_unedited_output_does_not_hold_its_retirement(
    fake_home: Path,
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    (root / f"{LOCAL}.backup").write_text("an older note\n", encoding="utf-8")

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert not (root / LOCAL).exists()
    assert (root / f"{LOCAL}.backup").read_text(encoding="utf-8") == "an older note\n"


def test_a_hand_written_file_is_refused_with_the_porting_route_and_force_keeps_it(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = fake_home / "stealth" / NAME
    shutil.copytree(STEALTH_FIXTURES, folder)
    root = _repo(fake_home, "stealth-fixture-a")
    mine = b"# My own notes\n\nNever squash merges.\n"
    (root / LOCAL).write_bytes(mine)
    assert loadout.main(["stealth", "add", str(folder)]) == 0
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 1

    assert (
        f"stealth {NAME}: ~/stealth-fixture-a: refused: {LOCAL} exists and loadout did not write "
        "it; to keep its text, port it into the stealth source (or ask /loadout to), and what "
        "is meant for this checkout alone into a stealth source that targets only it"
    ) in capsys.readouterr().err.splitlines()
    assert (root / LOCAL).read_bytes() == mine

    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 0

    assert "# Personal" in (root / LOCAL).read_text(encoding="utf-8")
    assert (root / f"{LOCAL}.backup").read_bytes() == mine
    assert _backup_note(root, LOCAL) in capsys.readouterr().out.splitlines()


def test_force_refuses_a_file_whose_backup_exists_and_still_writes_the_others(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    edited = (root / LOCAL).read_bytes() + b"My notes.\n"
    (root / LOCAL).write_bytes(edited)
    earlier = b"an earlier backup\n"
    (root / f"{LOCAL}.backup").write_bytes(earlier)
    _edit_source(folder)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 1

    assert (root / LOCAL).read_bytes() == edited
    assert (root / f"{LOCAL}.backup").read_bytes() == earlier
    assert (
        f"stealth {NAME}: ~/stealth-fixture-a: refused: {LOCAL}.backup already exists, so "
        f"--force left {LOCAL} as it is; move the backup away, then run again"
    ) in capsys.readouterr().err.splitlines()
    assert "Edited." in (root / ".factory" / "AGENTS.md").read_text(encoding="utf-8")
    assert not (root / ".factory" / "AGENTS.md.backup").exists()

    (root / f"{LOCAL}.backup").unlink()
    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 0
    assert (root / f"{LOCAL}.backup").read_bytes() == edited
    assert "Edited." in (root / LOCAL).read_text(encoding="utf-8")


def test_a_dangling_backup_link_refuses_its_file_like_a_backup(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    edited = (root / LOCAL).read_bytes() + b"My notes.\n"
    (root / LOCAL).write_bytes(edited)
    (root / f"{LOCAL}.backup").symlink_to(root / "nowhere")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 1

    assert (root / LOCAL).read_bytes() == edited
    assert (
        f"stealth {NAME}: ~/stealth-fixture-a: refused: {LOCAL}.backup already exists, so "
        f"--force left {LOCAL} as it is; move the backup away, then run again"
    ) in capsys.readouterr().err.splitlines()


def test_force_over_unedited_outputs_keeps_no_backup(fake_home: Path) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _edit_source(folder)

    assert loadout.main(["sync", "--stealth", NAME, "--force"]) == 0

    assert "Edited." in (root / LOCAL).read_text(encoding="utf-8")
    assert not (root / f"{LOCAL}.backup").exists()
    assert loadout.main(["stealth", "remove", NAME, "--force", "--yes"]) == 0
    assert _files(root) == ["AGENTS.md"]


def test_remove_of_a_server_edited_in_claude_json_names_the_remove_force_command(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    path = fake_home / ".claude.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["projects"][str(root)]["mcpServers"]["docs"]["command"] = "mine"
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 1
    assert (
        f"stealth {NAME}: ~/stealth-fixture-a: refused: MCP server docs was edited outside "
        f"loadout; run `loadout stealth remove {NAME} --force` to retire it anyway"
    ) in capsys.readouterr().err
    assert _registry_names() == {NAME: True}

    assert loadout.main(["stealth", "remove", NAME, "--yes", "--force"]) == 0
    _assert_removed(folder, [root], fake_home)


def test_remove_leaves_a_team_tracked_output_in_place_and_still_finishes(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _git(root, "add", "-f", "opencode.json")
    _git(root, "commit", "-q", "-m", "team opencode")
    team = (root / "opencode.json").read_text(encoding="utf-8")

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert (root / "opencode.json").read_text(encoding="utf-8") == team
    assert "the team tracks opencode.json; it is left in place" in capsys.readouterr().out
    assert not stealth_record_path(folder).exists()


def test_remove_works_while_another_stealth_sources_record_is_unreadable(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, roots = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    foreign = config_dir() / RECORDS_DIR / "0000000000000000.json"
    foreign.write_text("{broken", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 3
    assert str(foreign) in capsys.readouterr().err

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0
    _assert_removed(folder, roots, fake_home)
    assert foreign.read_text(encoding="utf-8") == "{broken"


def test_an_unreadable_record_of_a_registered_stealth_source_names_its_remove_command(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _repo(fake_home, "elsewhere")
    other = fake_home / "stealth" / "other"
    (other / "instructions").mkdir(parents=True)
    (other / "instructions" / "other.md").write_text("# Other\n", encoding="utf-8")
    (other / "loadout.toml").write_text(
        '[stealth]\ntargets = ["~/elsewhere*"]\n\n[[source]]\nname = "other"\npath = "."\n\n'
        '[pi]\ninstructions = ["other"]\n',
        encoding="utf-8",
    )
    assert loadout.main(["stealth", "add", str(other)]) == 0
    stealth_record_path(folder).write_text("{broken", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", "other"]) == 3

    assert (
        f"the stealth record {stealth_record_path(folder)} cannot be read; fix it, or run "
        f"`loadout stealth remove {NAME} --force`"
    ) in capsys.readouterr().err


def test_remove_without_a_terminal_needs_yes(fake_home: Path) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert loadout.main(["stealth", "remove", NAME]) == 2

    assert (root / LOCAL).is_file()
    assert _registry_names() == {NAME: False}


def test_list_counts_the_checkouts_the_patterns_match_now(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home, "a", "b")
    (fake_home / "stealth-fixture-plain").mkdir()
    capsys.readouterr()

    assert loadout.main(["stealth", "list"]) == 0
    assert (
        capsys.readouterr().out == f"{NAME}  ~/stealth/{NAME}  ~/stealth-fixture*  (2 checkouts)\n"
    )

    (folder / "loadout.toml").write_text("[stealth\n", encoding="utf-8")

    assert loadout.main(["stealth", "list"]) == 0
    assert capsys.readouterr().out.startswith(f"{NAME}  ~/stealth/{NAME}  (cannot load: ")


def test_list_names_an_unregistered_record_and_remove_takes_it_by_name(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, roots = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    stealth_path().unlink()
    capsys.readouterr()

    assert loadout.main(["stealth", "list"]) == 0
    assert capsys.readouterr().out == (
        f"{NAME}  ~/stealth/{NAME}  (unregistered record; remove it with "
        f"`loadout stealth remove {NAME}`)\n"
    )

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0
    _assert_removed(folder, roots, fake_home)


def test_init_project_in_a_target_succeeds_and_leaves_the_stealth_files_alone(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    monkeypatch.chdir(root)
    capsys.readouterr()

    assert loadout.main(["init", "project", "--dry-run", "--json"]) == 0

    originals = json.loads(capsys.readouterr().out)["originals"]
    actions = {o["path"]: o["action"] for o in originals}
    assert actions[str(root / "AGENTS.md")] == "generated"
    left = [o for o in originals if o["action"] == "retain"]
    assert left
    assert {o["reason"] for o in left} == {
        f"written by stealth source {NAME}; it keeps rendering them"
    }


def test_a_server_edited_in_claude_json_names_the_stealth_source_force_command(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    path = fake_home / ".claude.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["projects"][str(root)]["mcpServers"]["docs"]["command"] = "mine"
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 1
    captured = capsys.readouterr()
    assert (
        f"stealth {NAME}: ~/stealth-fixture-a: refused: MCP server docs was edited outside "
        f"loadout; run `loadout sync --stealth {NAME} --force` to replace it"
    ) in captured.err
    assert f"stealth {NAME}: ~/stealth-fixture-a: 0 written, " in captured.out


def test_remove_force_clears_an_unreadable_own_record_but_never_a_newer_one(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home, "a")
    record = stealth_record_path(folder)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text('{"version": 99}', encoding="utf-8")

    assert loadout.main(["stealth", "remove", NAME, "--yes", "--force"]) == 3
    assert "written by a newer loadout; upgrade loadout" in capsys.readouterr().err
    assert record.read_text(encoding="utf-8") == '{"version": 99}'
    assert _registry_names() == {NAME: False}

    record.write_text("{broken", encoding="utf-8")
    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 3
    assert f"`loadout stealth remove {NAME} --force` to treat it as empty" in (
        capsys.readouterr().err
    )
    assert _registry_names() == {NAME: False}
    assert loadout.main(["stealth", "remove", NAME, "--yes", "--force"]) == 0
    assert not record.exists()
    assert NAME not in _registry_names()


def test_a_broken_registry_still_syncs_and_checks_the_global_source(
    fake_home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _global_source(tmp_path)
    primary = fake_home / ".harness-a" / "PRIMARY.md"
    primary.unlink()
    registry = stealth_path()
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text("[broken\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--global"]) == 3
    assert primary.is_file()
    assert f"loadout: {registry}" in capsys.readouterr().err

    primary.unlink()
    assert loadout.main(["check", "--global", "--json"]) == 3
    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["exit_code"]) == ("error", 3)
    assert result["drift"] == [{"path": str(primary), "kind": "missing"}]
    assert [(e["stealth"], e["target"]) for e in result["errors"]] == [(None, None)]
    assert result["errors"][0]["error"].startswith(str(registry))


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a chmod 000 file")
def test_an_unreadable_global_fragment_still_lets_every_stealth_run(
    fake_home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _global_source(tmp_path)
    _, (root,) = _stealth(fake_home, "a")
    fragment = source / "instructions" / "intro.md"
    fragment.chmod(0o000)
    capsys.readouterr()
    try:
        synced = loadout.main(["sync", "--global"])
        err = capsys.readouterr().err
        checked = loadout.main(["check", "--global", "--json"])
        result = json.loads(capsys.readouterr().out)
    finally:
        fragment.chmod(0o644)

    assert (synced, checked) == (3, 3)
    assert f"loadout: {fragment}: Permission denied" in err.splitlines()
    assert (root / LOCAL).is_file()
    assert [(e["stealth"], e["error"]) for e in result["errors"]] == [
        (None, f"{fragment}: Permission denied")
    ]


def test_check_json_errors_carry_the_absolute_target_even_with_a_space(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (healthy,) = _stealth(fake_home, "a")
    spaced = _repo(fake_home, "stealth-fixture-my app")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    (healthy / LOCAL).unlink()
    (spaced / "opencode.json").write_text("{not json\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME, "--json"]) == 3

    result = json.loads(capsys.readouterr().out)
    assert result["drift"] == [{"path": str(healthy / LOCAL), "kind": "missing"}]
    assert [(e["stealth"], e["target"]) for e in result["errors"]] == [(NAME, str(spaced))]
    assert result["errors"][0]["error"].startswith("refused: opencode.json is not a JSON ")


def test_a_registered_stealth_folder_whose_manifest_does_not_parse_reports_the_toml_error(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home, "a")
    manifest = folder / "loadout.toml"
    manifest.write_text(manifest.read_text(encoding="utf-8") + "oops = [\n", encoding="utf-8")
    monkeypatch.chdir(folder)
    capsys.readouterr()

    assert loadout.main(["sync"]) == 3
    assert f"stealth {NAME}: ERROR: {manifest}: invalid TOML" in capsys.readouterr().err


def _accept_global_ignore(file: Path) -> None:
    write_global_state(GlobalIgnoreState("accepted", file))


def test_remove_rewrites_the_global_ignore_block_without_the_stealth_source(
    fake_home: Path,
) -> None:
    ignore = fake_home / "global-ignore"
    _accept_global_ignore(ignore)
    _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert global_pattern(LOCAL) in ignore.read_text(encoding="utf-8").splitlines()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert global_pattern(LOCAL) not in ignore.read_text(encoding="utf-8").splitlines()


def test_remove_says_it_finished_when_only_the_global_ignore_update_failed(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _accept_global_ignore(fake_home / "global-ignore")
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    blocker = fake_home / "not-a-folder"
    blocker.write_text("", encoding="utf-8")
    _accept_global_ignore(blocker / "ignore")
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 3

    err = capsys.readouterr().err
    assert f"stealth {NAME}: ERROR: global gitignore: " in err
    assert err.endswith(
        f"stealth {NAME}: removed — its registration and record are gone, but the step above "
        "failed, so the global gitignore block may still list its files until another stealth source "
        "syncs\n"
    )
    _assert_removed(folder, [root], fake_home)


def test_remove_deletes_a_readable_record_kept_under_a_stale_file_name(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home, "a")
    write_stealth_record(empty_record(folder, NAME, fake_home))
    stale = stealth_record_path(folder).with_name("0000000000000000.json")
    stealth_record_path(folder).rename(stale)

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert sorted(stale.parent.iterdir()) == []
    capsys.readouterr()
    assert loadout.main(["stealth", "list"]) == 0
    assert capsys.readouterr().out == (
        "no stealth sources registered; add one with `loadout stealth add <folder>`\n"
    )


def test_init_project_is_refused_while_a_stealth_record_cannot_be_read(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _repo(fake_home, "unrelated")
    broken = config_dir() / RECORDS_DIR / "0000000000000000.json"
    broken.parent.mkdir(parents=True)
    broken.write_text("{broken", encoding="utf-8")

    assert loadout.main(["init", "project", "--root", str(root), "--dry-run"]) == 3

    assert (
        "a stealth record cannot be read, so loadout cannot tell whether a stealth source writes "
        f"personal files here; the stealth record {broken} cannot be read"
    ) in capsys.readouterr().err
    assert _files(root) == ["AGENTS.md"]


def test_a_git_failure_outside_a_manifest_exits_3_and_warns_in_a_project(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _stealth(fake_home, "a")
    plain = _repo(fake_home, "unrelated")
    project = _project(fake_home)
    (fake_home / "test-gitconfig").write_text("[broken\n", encoding="utf-8")
    capsys.readouterr()

    monkeypatch.chdir(plain)
    assert loadout.main(["sync"]) == 3
    assert f"loadout: cannot inspect Git repository {plain}: " in capsys.readouterr().err

    monkeypatch.chdir(project)
    loadout.main(["check"])
    assert f"WARNING: stealth sources: cannot inspect Git repository {project}: " in (
        capsys.readouterr().err
    )


def test_global_without_a_machine_config_still_writes_the_stealth_sources_and_exits_3(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    capsys.readouterr()

    assert loadout.main(["sync", "--global"]) == 3

    assert (root / LOCAL).is_file()
    assert "run `loadout init global` first" in capsys.readouterr().err


def _adopt(root: Path) -> None:
    (root / "loadout" / "instructions").mkdir(parents=True)
    (root / "loadout" / "config.toml").write_text(
        'harnesses = ["claude"]\ninstructions = ["team"]\n', encoding="utf-8"
    )
    (root / "loadout" / "instructions" / "team.md").write_text("Team.\n", encoding="utf-8")
    _git(root, "add", "loadout")
    _git(root, "commit", "-q", "-m", "adopt loadout")


def test_check_staged_in_a_target_runs_the_project_check_alone(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _adopt(root)
    monkeypatch.chdir(root)
    capsys.readouterr()

    assert loadout.main(["check"]) == 1
    assert f"stealth {NAME}: DRIFT (orphaned): ~/{root.name}/{LOCAL}" in capsys.readouterr().err

    assert loadout.main(["check", "--staged"]) == 0


SECRET = "q8Zr2LmP0vXy7"


def test_check_withholds_a_claude_json_server_value_that_holds_a_secret(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    servers = folder / "mcp.toml"
    original = servers.read_text(encoding="utf-8")
    vault = (
        '\n[vault]\ntransport = "stdio"\ncommand = "vault-mcp"\nenv = {{ MY_SERVICE_KEY = "{}" }}\n'
    )
    servers.write_text(original + vault.format("placeholder"), encoding="utf-8")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    servers.write_text(original + vault.format(SECRET), encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME]) == 1

    err = capsys.readouterr().err
    label = f'~/.claude.json#projects["{root}"].mcpServers.vault'
    assert f"stealth {NAME}: DRIFT (source-changed): {label}\n" in err
    assert re.search(
        r"\.mcpServers\.vault: \d+ line\(s\) differ; diff not shown because the file holds a secret",
        err,
    )
    assert SECRET not in err


def test_check_withholds_a_saved_rule_that_holds_a_secret(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    token = "ghp_" + "a1B2c3D4" * 4 + "e5F6"
    path = root / SETTINGS
    document = json.loads(path.read_text(encoding="utf-8"))
    document["permissions"]["allow"].append(f'Bash(curl -H "Authorization: Bearer {token}":*)')
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME, "--json"]) == 0
    out = capsys.readouterr().out
    assert (
        f"stealth {NAME}: ~/stealth-fixture-a: saved by the harness, not in the stealth source: "
        f"{SETTINGS}: permissions.allow: a rule not shown because it holds a secret (a token in "
        "a provider's format); add it to the stealth source's permissions.toml or delete it"
    ) in json.loads(out)["notes"]
    assert token not in out

    assert loadout.main(["check", "--stealth", NAME]) == 0
    shown = capsys.readouterr()
    assert "permissions.allow: a rule not shown because it holds a secret" in shown.out
    assert token not in shown.out + shown.err


def test_git_never_runs_the_fsmonitor_a_target_configures(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    marker = fake_home / "fsmonitor-ran"
    _git(root, "config", "core.fsmonitor", f"touch '{marker}'; false")

    assert loadout.main(["check", "--stealth", NAME]) == 1
    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert (root / LOCAL).is_file()
    assert not marker.exists()


def test_git_never_fetches_for_a_tree_a_target_lacks(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    source = _repo(fake_home, "elsewhere")
    _git(root, "fetch", "-q", str(source), "HEAD:refs/heads/other")
    tree = _git(root, "rev-parse", "other^{tree}").strip()
    (root / ".git" / "objects" / tree[:2] / tree[2:]).unlink()
    marker = fake_home / "ssh-ran"
    for key, value in (
        ("core.repositoryformatversion", "1"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.url", "ssh://example.invalid/team.git"),
        ("remote.origin.promisor", "true"),
        ("core.sshCommand", f"touch '{marker}'; false"),
    ):
        _git(root, "config", key, value)
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME]) == 3

    assert "transport 'ssh' not allowed" in capsys.readouterr().err
    assert not marker.exists()


def _ignored_globally(home: Path, ignore: Path) -> None:
    (home / "test-gitconfig").write_text(f"[core]\n\texcludesFile = {ignore}\n", encoding="utf-8")
    _accept_global_ignore(ignore)


@pytest.mark.parametrize("record", ["{broken", '{"version": 99}'])
def test_a_refused_sync_leaves_the_global_ignore_block_in_place(
    fake_home: Path, capsys: pytest.CaptureFixture[str], record: str
) -> None:
    ignore = fake_home / "global-ignore"
    _ignored_globally(fake_home, ignore)
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    block = ignore.read_text(encoding="utf-8")
    assert global_pattern(LOCAL) in block.splitlines()
    assert _git(root, "status", "--porcelain") == ""
    stealth_record_path(folder).write_text(record, encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 3

    assert f"{ignore} is left as it is while a stealth record cannot be read" in (
        capsys.readouterr().err
    )
    assert ignore.read_text(encoding="utf-8") == block
    assert _git(root, "status", "--porcelain") == ""


def test_check_reports_a_deleted_target_as_drift_not_as_a_git_error(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (kept, gone) = _stealth(fake_home, "a", "b")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    shutil.rmtree(gone)
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME, "--json"]) == 1

    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["errors"]) == ("drift", [])
    claude = fake_home / ".claude.json"
    assert sorted((item["path"], item["kind"]) for item in result["drift"]) == [
        (f'{claude}#projects["{gone}"].mcpServers.docs', "orphaned"),
        (f'{claude}#projects["{gone}"].mcpServers.local-tool', "orphaned"),
    ]
    assert kept.is_dir()


def _retarget(folder: Path, *patterns: str) -> None:
    manifest = folder / "loadout.toml"
    targets = ", ".join(f'"{pattern}"' for pattern in patterns)
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'targets = ["~/stealth-fixture*"]', f"targets = [{targets}]"
        ),
        encoding="utf-8",
    )


def test_remove_reports_a_target_it_could_not_reach_and_still_says_it_removed(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home, "a")
    locked = fake_home / "locked"
    locked.mkdir()
    hidden = _repo(locked, "app")
    _retarget(folder, "~/stealth-fixture*", "~/locked/*")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert (hidden / LOCAL).is_file()
    capsys.readouterr()
    locked.chmod(0)
    try:
        assert loadout.main(["stealth", "remove", NAME, "--yes", "--force"]) == 0
    finally:
        locked.chmod(0o755)

    out = capsys.readouterr().out
    assert (
        f"note: stealth {NAME}: ~/locked/app: cannot be reached; --force drops it from the record "
        "and leaves its outputs in place: "
    ) in out
    assert out.endswith(f"removed stealth source {NAME}\n")
    assert (hidden / LOCAL).is_file()


def test_check_refuses_a_unit_a_team_gitignore_re_includes_as_sync_does(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    (root / ".gitignore").write_text(f"!/{LOCAL}\n", encoding="utf-8")
    _git(root, "add", ".gitignore")
    _git(root, "commit", "-q", "-m", "team ignore")
    refusal = f"refused: {LOCAL} would show in git status: .gitignore:1:!/{LOCAL} re-includes it"
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME, "--json"]) == 3

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "error"
    assert [(e["target"], e["error"]) for e in result["errors"]] == [(str(root), refusal)]
    assert str(root / LOCAL) not in {item["path"] for item in result["drift"]}

    assert loadout.main(["sync", "--stealth", NAME]) == 3
    assert f"stealth {NAME}: ~/stealth-fixture-a: {refusal}" in capsys.readouterr().err
    assert (root / ".codex" / "config.toml").is_file()


def test_a_sync_stopped_before_a_shared_document_is_written_finishes_on_the_next_run(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _repo(fake_home, "stealth-fixture-a")
    path = root / SETTINGS
    path.parent.mkdir()
    saved = {"permissions": {"allow": ["Bash(npm test:*)"]}}
    path.write_text(json.dumps(saved, indent=2) + "\n", encoding="utf-8")
    _stealth(fake_home)

    def stopped(*_: object) -> None:
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(stealth_sync, "_write_document", stopped)
        assert loadout.main(["sync", "--stealth", NAME]) == INTERRUPTED
    assert json.loads(path.read_text(encoding="utf-8")) == saved

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    document = json.loads(path.read_text(encoding="utf-8"))
    assert document["model"] == "opus"
    assert document["permissions"]["allow"] == [
        "Bash(ls:*)",
        APPROVAL,
        "mcp__docs__search",
        "Bash(npm test:*)",
    ]


def test_a_sync_stopped_before_a_whole_file_is_written_finishes_on_the_next_run(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _edit_source(folder)
    original = stealth_sync.write_outputs

    def stopping(outputs: dict[Path, Any]) -> list[Path]:
        if root / LOCAL in outputs:
            raise KeyboardInterrupt
        return original(outputs)

    with monkeypatch.context() as patch:
        patch.setattr(stealth_sync, "write_outputs", stopping)
        assert loadout.main(["sync", "--stealth", NAME]) == INTERRUPTED
    assert "Edited." not in (root / LOCAL).read_text(encoding="utf-8")

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert "Edited." in (root / LOCAL).read_text(encoding="utf-8")


def test_a_failed_target_still_records_the_stealth_folder_file_it_wrote(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    shared = folder / ".loadout" / "opencode-instructions.md"
    _edit_source(folder)
    root.chmod(0o555)
    try:
        assert loadout.main(["sync", "--stealth", NAME]) == 3
    finally:
        root.chmod(0o755)
    assert "Edited." in shared.read_text(encoding="utf-8")
    _edit_source(folder)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert shared.read_text(encoding="utf-8").count("Edited.") == 2
    assert (root / LOCAL).read_text(encoding="utf-8").count("Edited.") == 2


def test_a_tracked_orphan_is_left_in_place_and_released_so_the_repository_can_adopt(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (adopting, kept) = _stealth(fake_home, "a", "b")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _git(adopting, "add", "-f", ".codex/config.toml")
    _git(adopting, "commit", "-q", "-m", "team codex")
    team = (adopting / ".codex" / "config.toml").read_text(encoding="utf-8")
    _retarget(folder, "~/stealth-fixture-b")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert (
        f"note: stealth {NAME}: ~/stealth-fixture-a: the team tracks .codex/config.toml; it is "
        "left in place and no longer recorded"
    ) in capsys.readouterr().out
    assert (adopting / ".codex" / "config.toml").read_text(encoding="utf-8") == team
    assert sorted(_record(folder)["targets"]) == [str(kept)]
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert loadout.main(["init", "project", "--root", str(adopting), "--dry-run"]) == 0


def test_a_broken_registry_is_an_error_beside_the_project_part(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(fake_home)
    plain = _repo(fake_home, "plain")
    registry = stealth_path()
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text("[broken\n", encoding="utf-8")
    monkeypatch.chdir(root)

    assert loadout.main(["check", "--json"]) == 3

    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["exit_code"]) == ("error", 3)
    assert sorted(item["path"] for item in result["drift"]) == [
        str(root / ".claude" / "settings.json"),
        str(root / "CLAUDE.md"),
    ]
    assert [(e["stealth"], e["target"]) for e in result["errors"]] == [(None, None)]
    assert result["errors"][0]["error"].startswith(str(registry))

    assert loadout.main(["sync"]) == 3
    assert f"loadout: {registry}" in capsys.readouterr().err
    assert (root / "CLAUDE.md").is_file()

    monkeypatch.chdir(plain)
    assert loadout.main(["sync"]) == 3
    err = capsys.readouterr().err
    assert f"loadout: {registry}" in err
    assert f"no manifest found in {plain}" in err


def test_a_second_stealth_source_is_refused_the_paths_and_servers_the_first_records(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    first = (root / LOCAL).read_text(encoding="utf-8")
    second = fake_home / "stealth" / "second"
    shutil.copytree(STEALTH_FIXTURES, second)
    (second / "instructions" / "personal.md").write_text("Second.\n", encoding="utf-8")
    assert loadout.main(["stealth", "add", str(second)]) == 0
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", "second", "--force"]) == 3

    err = capsys.readouterr().err
    lead = "stealth second: ~/stealth-fixture-a: refused: "
    assert (
        f"{lead}{LOCAL} is written by stealth source {NAME}; the stealth source does not write it"
        in err
    )
    assert (
        f"{lead}.claude/skills/probe is written by stealth source {NAME}; the stealth source does not"
        in err
    )
    assert (
        f"{lead}MCP server docs is written by stealth source {NAME}; the stealth source does not"
        in err
    )
    assert (root / LOCAL).read_text(encoding="utf-8") == first
    servers = _record(folder)["targets"][str(root)]["leaves"][str(fake_home / ".claude.json")]
    assert len(servers) == 2

    assert loadout.main(["stealth", "remove", "second", "--yes"]) == 0
    projects = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))["projects"]
    assert sorted(projects[str(root)]["mcpServers"]) == ["docs", "local-tool"]


def test_a_target_that_adopts_loadout_is_retired_by_the_stealth_source_before_the_project_syncs(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert "instructions" in json.loads((root / "opencode.json").read_text(encoding="utf-8"))
    _adopt(root)
    monkeypatch.chdir(root)
    capsys.readouterr()

    assert loadout.main(["sync"]) == 0

    out = capsys.readouterr().out
    note = f"note: stealth {NAME}: ~/stealth-fixture-a: adopted loadout; the stealth source retired its "
    assert f"{note}files here" in out
    assert out.index(note) < out.index("CLAUDE.md")
    assert _files(root) == [
        ".claude/mcp-permissions.json",
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".claude/skills/probe/SKILL.md",
        ".claude/skills/probe/reference.md",
        ".gitignore",
        "AGENTS.md",
        "CLAUDE.local.md",
        "CLAUDE.md",
        "loadout/config.toml",
        "loadout/instructions/team.md",
    ]
    assert _git(root, "status", "--porcelain") == "?? .gitignore\n"
    assert _record(folder)["targets"][str(root)]["written"] == {}
    assert _claude_servers(fake_home, root) == ["docs", "local-tool"]
    capsys.readouterr()

    assert loadout.main(["sync"]) == 0
    assert note not in capsys.readouterr().out

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0
    assert (root / "CLAUDE.md").is_file()
    assert not (root / LOCAL).exists()
    assert _claude_servers(fake_home, root) == []
    assert loadout.main(["check"]) == 0


def _adopted_clones(home: Path) -> tuple[Path, list[Path]]:
    folder, roots = _stealth(home, "a", "b")
    for root in roots:
        _adopt(root)
    return folder, roots


def _personal_block(root: Path) -> tuple[str, ...]:
    return read_personal_block(root / ".git", root)


def test_sync_by_name_writes_the_servers_and_personal_files_of_every_adopted_clone(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, roots = _adopted_clones(fake_home)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    out = capsys.readouterr().out
    for root in roots:
        assert f"project ~/{root.name}:" in out
        assert _claude_servers(fake_home, root) == ["docs", "local-tool"]
        assert "# Personal" in (root / LOCAL).read_text(encoding="utf-8")
        assert (root / "CLAUDE.md").read_text(encoding="utf-8").endswith("Team.\n")
        assert "/CLAUDE.local.md" in _personal_block(root)
        assert _git(root, "status", "--porcelain") == "?? .gitignore\n"


def test_a_plain_sync_in_one_adopted_clone_leaves_the_other_alone(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, (first, second) = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _edit_source(folder)
    stamps = _stamps(second)
    monkeypatch.chdir(first)

    assert loadout.main(["sync"]) == 0

    assert "Edited." in (first / LOCAL).read_text(encoding="utf-8")
    assert _stamps(second) == stamps


def test_check_by_name_checks_every_adopted_clone(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, roots = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _edit_source(folder)
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME]) == 1

    captured = capsys.readouterr()
    assert captured.err.count(f"DRIFT (source-changed): {LOCAL}") == len(roots)
    for root in roots:
        assert f"project ~/{root.name}:" in captured.out
        assert "Edited." not in (root / LOCAL).read_text(encoding="utf-8")


def test_narrowing_the_targets_retires_the_other_clones_files_and_servers(
    fake_home: Path,
) -> None:
    folder, (first, second) = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    _retarget(folder, "~/stealth-fixture-a")

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert (first / LOCAL).is_file()
    assert _claude_servers(fake_home, first) == ["docs", "local-tool"]
    assert not (second / LOCAL).exists()
    assert _claude_servers(fake_home, second) == []
    assert (second / "CLAUDE.md").is_file()
    assert _personal_block(second) == ()


def test_stealth_remove_retires_every_adopted_clone_and_unregisters(
    fake_home: Path,
) -> None:
    folder, roots = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert all((root / LOCAL).is_file() for root in roots)

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    for root in roots:
        assert not (root / LOCAL).exists()
        assert _claude_servers(fake_home, root) == []
        assert (root / "CLAUDE.md").is_file()
        assert _personal_block(root) == ()
    assert _registry_names() == {}
    assert not stealth_record_path(folder).exists()


def test_stealth_remove_keeps_the_mark_while_a_clone_fails_and_a_retry_finishes(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (first, second) = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    config = second / "loadout" / "config.toml"
    good = config.read_text(encoding="utf-8")
    config.write_text("harnesses = [\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 3

    err = capsys.readouterr().err
    assert f"project ~/{second.name}: ERROR: " in err
    assert f"`loadout stealth remove {NAME}` again" in err
    assert _registry_names() == {NAME: True}
    assert not (first / LOCAL).exists()
    assert (second / LOCAL).is_file()

    config.write_text(good, encoding="utf-8")
    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert not (second / LOCAL).exists()
    assert _registry_names() == {}
    assert not stealth_record_path(folder).exists()


def _stranded(home: Path) -> tuple[Path, Path, tuple[Path, ...]]:
    folder, (first, second) = _adopted_clones(home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    personal = tuple(read_personal(second).personal)
    _git(second, "rm", "-q", "-r", "loadout")
    _git(second, "commit", "-q", "-m", "drop loadout")
    return folder, first, (second, *personal)


def test_a_plain_sync_in_a_clone_that_stopped_being_adopted_names_the_fix(
    fake_home: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, (second, *_) = _stranded(fake_home)
    monkeypatch.chdir(second)
    capsys.readouterr()

    assert loadout.main(["sync"]) == 3

    assert (
        f"{LOCAL} is written by {second}; the stealth source does not write it; run "
        f"`loadout sync --stealth {NAME}` (or `loadout stealth remove {NAME}`)"
    ) in capsys.readouterr().err
    assert "# Personal" in (second / LOCAL).read_text(encoding="utf-8")


def test_stealth_remove_retires_the_personal_tier_of_a_clone_that_stopped_being_adopted(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _, (second, *personal) = _stranded(fake_home)
    assert second / LOCAL in personal
    assert all(path.is_file() for path in personal)
    assert "/CLAUDE.local.md" in _personal_block(second)
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    assert f"retired {LOCAL}" in capsys.readouterr().out
    assert [path for path in personal if path.exists()] == []
    assert not (second / ".claude" / "skills").exists()
    assert (second / ".claude" / "settings.json").is_file()
    assert (second / "CLAUDE.md").is_file()
    assert _personal_block(second) == ()
    record = read_personal(second)
    assert (record.personal, record.contributors) == ({}, ())
    assert _registry_names() == {}
    assert not stealth_record_path(folder).exists()


def test_a_clone_that_stopped_being_adopted_keeps_a_personal_file_the_user_edited(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, (second, *personal) = _stranded(fake_home)
    local = second / LOCAL
    local.write_text(local.read_text(encoding="utf-8") + "Mine.\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    captured = capsys.readouterr()
    assert f"WARNING: kept {LOCAL}: it was modified since loadout wrote it" in captured.err
    assert local.read_text(encoding="utf-8").endswith("Mine.\n")
    assert [path for path in personal if path.exists()] == [local]
    assert read_personal(second).personal == {}
    assert _registry_names() == {}


def test_sync_by_name_releases_a_clone_that_stopped_being_adopted_before_writing_into_it(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, first, (second, *_) = _stranded(fake_home)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    assert f"retired {LOCAL}" in capsys.readouterr().out
    assert read_personal(second).contributors == ()
    assert str(second / LOCAL) in _record(folder)["targets"][str(second)]["written"]
    assert "# Personal" in (second / LOCAL).read_text(encoding="utf-8")
    assert read_personal(first).contributors == (NAME,)


def test_a_clone_that_stopped_being_adopted_keeps_a_personal_file_the_team_tracks(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, (second, *personal) = _stranded(fake_home)
    _git(second, "add", "-f", LOCAL)
    _git(second, "commit", "-q", "-m", "track the local file")
    committed = _git(second, "show", f"HEAD:{LOCAL}")
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0

    captured = capsys.readouterr()
    assert f"note: the team tracks {LOCAL}; it is left in place and no longer recorded" in (
        captured.out.splitlines()
    )
    assert (second / LOCAL).read_text(encoding="utf-8") == committed
    assert _git(second, "status", "--porcelain") == "?? .gitignore\n"
    assert [path for path in personal if path.exists()] == [second / LOCAL]
    assert read_personal(second).personal == {}
    assert _registry_names() == {}


def test_an_adopted_clone_git_cannot_read_keeps_its_personal_files_and_the_removal_mark(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (first, second) = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    personal = tuple(read_personal(second).personal)
    (second / ".git").rename(second / ".git.off")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    out = capsys.readouterr().out
    assert f"note: project ~/{second.name}: skipped;" in out
    assert all(path.is_file() for path in personal)

    assert loadout.main(["stealth", "remove", NAME, "--yes", "--force"]) == 3

    captured = capsys.readouterr()
    assert f"note: project ~/{second.name}: skipped;" in captured.out
    assert f"`loadout stealth remove {NAME}` again" in captured.err
    assert _registry_names() == {NAME: True}
    assert not (first / LOCAL).exists()
    assert all(path.is_file() for path in personal)
    assert read_personal(second).contributors == (NAME,)

    (second / ".git.off").rename(second / ".git")
    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0
    assert [path for path in personal if path.exists()] == []
    assert _registry_names() == {}
    assert not stealth_record_path(folder).exists()


def test_stealth_remove_keeps_the_mark_when_the_synced_projects_cannot_be_listed(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    assert loadout.main(["sync", "--stealth", NAME]) == 0

    def unlisted(name: str) -> tuple[Path, ...]:
        raise OSError("denied")

    monkeypatch.setattr(stealth_commands, "roots_naming_stealth", unlisted)
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 3

    err = capsys.readouterr().err
    assert "WARNING: cannot list the projects this machine has synced: denied" in err
    assert f"`loadout stealth remove {NAME}` again" in err
    assert _registry_names() == {NAME: True}
    assert stealth_record_path(folder).exists()
    assert not (root / LOCAL).exists()


def test_stealth_remove_keeps_the_mark_while_a_clone_record_cannot_be_read(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, roots = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0

    broken = [True]
    names = stealth_commands.record_names_stealth

    def unreadable(root: Path, name: str) -> bool:
        if broken:
            raise OSError("denied")
        return names(root, name)

    monkeypatch.setattr(stealth_commands, "record_names_stealth", unreadable)
    capsys.readouterr()

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 3

    err = capsys.readouterr().err
    assert "WARNING: cannot read what loadout recorded for" in err
    assert _registry_names() == {NAME: True}
    assert all(not (root / LOCAL).exists() for root in roots)

    broken.clear()
    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 0
    assert _registry_names() == {}
    assert not stealth_record_path(folder).exists()


def test_one_adopted_clone_failing_is_reported_and_the_other_still_syncs(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (first, second) = _adopted_clones(fake_home)
    (second / "loadout" / "config.toml").write_text("harnesses = [\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 3

    assert f"project ~/{second.name}: ERROR: " in capsys.readouterr().err
    assert "# Personal" in (first / LOCAL).read_text(encoding="utf-8")
    assert _claude_servers(fake_home, first) == ["docs", "local-tool"]


def test_a_team_server_keeps_the_personal_server_of_its_name_out_of_claude_json(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    (root / "loadout").mkdir()
    (root / "loadout" / "mcp.toml").write_text(
        '[docs]\ntransport = "http"\nurl = "https://team.example/mcp"\n', encoding="utf-8"
    )
    _adopt(root)
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 3

    assert _claude_servers(fake_home, root) == ["local-tool"]
    team = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
    assert team["docs"]["url"] == "https://team.example/mcp"
    assert (
        f"refused: stealth {NAME}: its server docs clashes with the team's server docs"
        in capsys.readouterr().err
    )


def test_a_run_scans_the_stealth_source_records_as_often_for_three_targets_as_for_one(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder, roots = _stealth(fake_home, "a", "b", "c")
    second = fake_home / "stealth" / "second"
    shutil.copytree(STEALTH_FIXTURES, second)
    write_stealth_record(empty_record(second.resolve(), "second", fake_home.resolve()))
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    scans: list[str] = []
    scan = stealth_record.scan_stealth_records

    def counted() -> stealth_record.RecordScan:
        scans.append("scan")
        return scan()

    monkeypatch.setattr(stealth_record, "scan_stealth_records", counted)

    def scans_for(*command: str) -> int:
        scans.clear()
        assert loadout.main(list(command)) == 0
        return len(scans)

    monkeypatch.chdir(roots[0])
    one = (scans_for("check"), scans_for("sync"))
    monkeypatch.chdir(folder)
    every = (scans_for("check"), scans_for("sync"))
    assert one == every
    assert all(count >= 1 for count in every)


def test_check_and_sync_both_mark_a_user_defined_claude_server_refused(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    mine = {"type": "stdio", "command": "mine"}
    (fake_home / ".claude.json").write_text(
        json.dumps({"projects": {str(root): {"mcpServers": {"docs": mine}}}}), encoding="utf-8"
    )
    refusal = "refused: MCP server docs in .claude.json was not written by loadout"

    assert loadout.main(["check", "--stealth", NAME]) == 3
    assert f"stealth {NAME}: ERROR: ~/stealth-fixture-a: {refusal}" in capsys.readouterr().err
    assert loadout.main(["check", "--stealth", NAME, "--json"]) == 3
    errors = json.loads(capsys.readouterr().out)["errors"]
    assert [entry["target"] for entry in errors if entry["error"].startswith(refusal)] == [
        str(root)
    ]
    assert loadout.main(["sync", "--stealth", NAME]) == 3
    assert f"stealth {NAME}: ~/stealth-fixture-a: {refusal}" in capsys.readouterr().err
    projects = json.loads((fake_home / ".claude.json").read_text(encoding="utf-8"))["projects"]
    assert projects[str(root)]["mcpServers"]["docs"] == mine


OLD_HEADER = (
    "# Overlays registered on this machine, managed by `loadout overlay add` and\n"
    "# `loadout overlay remove`.\n"
)
OLD_BLOCK = (
    "# >>> loadout overlay work: managed by loadout; lines inside this block are replaced\n"
    "/CLAUDE.local.md\n"
    "/.claude/settings.local.json\n"
    "# <<< loadout overlay work\n"
)
STEALTH_OUTPUTS = [
    ".agents/AGENTS.md",
    ".agents/mcp_config.json",
    ".agents/skills/probe/SKILL.md",
    ".agents/skills/probe/reference.md",
    ".claude/settings.local.json",
    ".claude/skills/probe/SKILL.md",
    ".claude/skills/probe/reference.md",
    ".codex/config.toml",
    ".codex/rules/fixture.rules",
    ".cursor/cli.json",
    ".cursor/mcp.json",
    ".cursor/rules/fixture.mdc",
    ".devin/config.local.json",
    ".devin/mcp_config.local.json",
    ".devin/rules/fixture.md",
    ".factory/AGENTS.md",
    ".factory/mcp.json",
    ".factory/settings.local.json",
    ".factory/skills/probe/SKILL.md",
    ".factory/skills/probe/reference.md",
    ".pi/APPEND_SYSTEM.md",
    ".pi/extensions/pi-permission-system/config.json",
    ".pi/mcp.json",
    "AGENTS.md",
    "CLAUDE.local.md",
    "opencode.json",
]


def _old_registry(text: str) -> Path:
    path = config_dir() / "overlays.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _old_block(root: Path) -> Path:
    exclude = root / ".git" / "info" / "exclude"
    exclude.write_text(exclude.read_text(encoding="utf-8") + OLD_BLOCK, encoding="utf-8")
    return exclude


@pytest.mark.parametrize(
    "argv",
    [
        ["stealth", "add", "FOLDER"],
        ["sync", "--stealth", NAME],
        ["check", "--stealth", NAME],
        ["sync"],
        ["stealth", "remove", NAME, "--yes"],
    ],
)
def test_a_0_10_0_overlay_registry_refuses_stealth_work(
    fake_home: Path,
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    folder, (root,) = _stealth(fake_home, "a")
    second = fake_home / "stealth" / "second"
    shutil.copytree(STEALTH_FIXTURES, second)
    registry = _old_registry(f'{OLD_HEADER}[overlay.work]\npath = "{folder}"\n')
    monkeypatch.chdir(root)
    capsys.readouterr()

    assert loadout.main([str(second) if arg == "FOLDER" else arg for arg in argv]) == 3

    assert capsys.readouterr().err == (
        f"loadout: {registry} still registers the 0.10.0 overlay work; remove it first with "
        f"`{UVX} loadout overlay remove work --yes`\n"
    )
    assert _files(root) == ["AGENTS.md"]
    assert [found.name for found in load_registry(stealth_path())] == [NAME]


def test_an_unparseable_0_10_0_overlay_registry_refuses_stealth_work(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, (root,) = _stealth(fake_home, "a")
    registry = _old_registry("[overlay.work\n")
    with pytest.raises(tomllib.TOMLDecodeError) as raised:
        tomllib.loads("[overlay.work\n")
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 3

    assert capsys.readouterr().err == (
        f"loadout: {registry} is 0.10.0's overlay registry and cannot be read ({raised.value}); "
        f"fix it and remove each overlay with `{UVX} loadout overlay remove NAME --yes`, "
        "or delete the file if no overlay is left\n"
    )
    assert _files(root) == ["AGENTS.md"]


def test_stealth_list_names_a_0_10_0_overlay_after_the_list(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, _ = _stealth(fake_home, "a")
    registry = _old_registry(f'{OLD_HEADER}[overlay.work]\npath = "{folder}"\n')
    capsys.readouterr()

    assert loadout.main(["stealth", "list"]) == 0

    captured = capsys.readouterr()
    assert captured.out == f"{NAME}  ~/stealth/{NAME}  ~/stealth-fixture*  (1 checkout)\n"
    assert captured.err == (
        f"WARNING: {registry} still registers the 0.10.0 overlay work; remove it first with "
        f"`{UVX} loadout overlay remove work --yes`\n"
    )


def test_stealth_list_says_an_unreadable_0_10_0_overlay_registry_cannot_be_read(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    registry = _old_registry("[overlay.work\n")
    with pytest.raises(tomllib.TOMLDecodeError) as raised:
        tomllib.loads("[overlay.work\n")

    assert loadout.main(["stealth", "list"]) == 0

    captured = capsys.readouterr()
    assert captured.out == (
        "no stealth sources registered; add one with `loadout stealth add <folder>`\n"
    )
    assert captured.err == (
        f"WARNING: {registry} is 0.10.0's overlay registry and cannot be read ({raised.value}); "
        f"fix it and remove each overlay with `{UVX} loadout overlay remove NAME --yes`, "
        "or delete the file if no overlay is left\n"
    )


def test_a_0_10_0_overlay_registry_still_lets_the_global_source_sync(
    fake_home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _global_source(tmp_path)
    primary = fake_home / ".harness-a" / "PRIMARY.md"
    primary.unlink()
    _, (root,) = _stealth(fake_home, "a")
    registry = _old_registry('[overlay.a]\npath = "/a"\n\n[overlay.b]\npath = "/b"\n')
    capsys.readouterr()

    assert loadout.main(["sync", "--global"]) == 3

    assert primary.is_file()
    assert _files(root) == ["AGENTS.md"]
    assert (
        f"loadout: {registry} still registers the 0.10.0 overlays a, b; remove each first with "
        f"`{UVX} loadout overlay remove NAME --yes`\n"
    ) in capsys.readouterr().err


def test_a_0_10_0_overlay_registry_still_lets_a_project_sync(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    project = _project(fake_home)
    registry = _old_registry('[overlay.work]\npath = "/w"\n')
    monkeypatch.chdir(project)

    assert loadout.main(["sync"]) == 3

    assert (project / "CLAUDE.md").is_file()
    assert capsys.readouterr().err == (
        f"loadout: {registry} still registers the 0.10.0 overlay work; remove it first with "
        f"`{UVX} loadout overlay remove work --yes`\n"
    )


def test_a_0_10_0_exclude_block_refuses_only_its_own_target(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder, (blocked, clean) = _stealth(fake_home, "a", "b")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    exclude = _old_block(blocked)
    _edit_source(folder)
    refusal = (
        f"ERROR: {exclude} still holds the 0.10.0 overlay block work; remove it first with "
        f"`{UVX} loadout overlay remove work --yes`"
    )
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 3
    assert f"stealth {NAME}: ~/stealth-fixture-a: {refusal}\n" in capsys.readouterr().err
    assert "Edited." in (clean / LOCAL).read_text(encoding="utf-8")
    assert "Edited." not in (blocked / LOCAL).read_text(encoding="utf-8")

    _edit_source(folder)
    assert loadout.main(["check", "--stealth", NAME]) == 3
    err = capsys.readouterr().err
    assert f"stealth {NAME}: ERROR: ~/stealth-fixture-a: {refusal.removeprefix('ERROR: ')}" in err
    assert f"~/stealth-fixture-b/{LOCAL}" in err

    assert loadout.main(["stealth", "remove", NAME, "--yes"]) == 3
    assert f"stealth {NAME}: ~/stealth-fixture-a: {refusal}\n" in capsys.readouterr().err
    assert _files(clean) == ["AGENTS.md"]
    assert _files(blocked) == STEALTH_OUTPUTS
    assert list(_record(folder)["targets"]) == [str(blocked)]


@pytest.mark.parametrize("argv", [["--dry-run"], ["--dry-run", "--json"], ["--yes"]])
def test_init_project_is_refused_in_a_repository_with_a_0_10_0_exclude_block(
    fake_home: Path,
    argv: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _repo(fake_home, "app1")
    exclude = _old_block(root)
    (root / LOCAL).write_text("Personal.\n", encoding="utf-8")
    monkeypatch.chdir(root)
    message = (
        f"{exclude} still holds the 0.10.0 overlay block work; remove it first with "
        f"`{UVX} loadout overlay remove work --yes`"
    )

    assert loadout.main(["init", "project", *argv]) == 3

    captured = capsys.readouterr()
    assert captured.err == f"loadout: {message}\n"
    if "--json" in argv:
        assert json.loads(captured.out) == {"status": "error", "exit_code": 3, "error": message}
    assert _files(root) == ["AGENTS.md", LOCAL]


def test_once_0_10_0_state_is_removed_stealth_writes_every_output(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = fake_home / "stealth" / NAME
    shutil.copytree(STEALTH_FIXTURES, folder)
    roots = [_repo(fake_home, f"stealth-fixture-{name}") for name in ("a", "b")]
    registry = _old_registry(f'{OLD_HEADER}[overlay.work]\npath = "{folder}"\n')
    excludes = [_old_block(root) for root in roots]
    assert loadout.main(["stealth", "add", str(folder)]) == 3
    assert loadout.main(["sync", "--stealth", NAME]) == 3

    registry.write_text(OLD_HEADER, encoding="utf-8")
    for exclude in excludes:
        exclude.write_text(
            exclude.read_text(encoding="utf-8").replace(OLD_BLOCK, ""), encoding="utf-8"
        )
    capsys.readouterr()

    assert loadout.main(["stealth", "add", str(folder)]) == 0
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert loadout.main(["check", "--stealth", NAME]) == 0
    assert [_files(root) for root in roots] == [STEALTH_OUTPUTS, STEALTH_OUTPUTS]
    assert all(
        BLOCK_BEGIN.format(name=NAME) in exclude.read_text(encoding="utf-8") for exclude in excludes
    )


@pytest.mark.parametrize("as_json", [False, True], ids=["text", "json"])
def test_check_by_name_keeps_the_record_of_a_clone_that_vanished(
    fake_home: Path, as_json: bool
) -> None:
    _, (first, second) = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    record = written_state_path(second)
    assert record.is_file()
    shutil.rmtree(second)

    loadout.main(["check", "--stealth", NAME, *(["--json"] if as_json else [])])

    assert record.is_file()
    assert written_state_path(first).is_file()
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert not record.exists()


def test_a_git_hook_in_an_adopted_clone_leaves_the_claude_json_leaves_alone(
    fake_home: Path,
) -> None:
    folder, (root, _) = _adopted_clones(fake_home)
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    leaves = fake_home / ".claude.json"
    before = leaves.read_bytes()
    (folder / "mcp.toml").write_text(
        '[docs]\ntransport = "http"\nurl = "https://docs.example/mcp"\n', encoding="utf-8"
    )

    assert loadout.main(["hook-event", "post-merge", "--root", str(root)]) == 0

    assert leaves.read_bytes() == before
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert _claude_servers(fake_home, root) == ["docs"]


def test_check_by_name_previews_the_personal_files_sync_retires_in_a_stranded_clone(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, (second, *personal) = _stranded(fake_home)
    rule = second / ".claude" / "skills" / "probe" / "SKILL.md"
    assert rule in personal
    local = second / LOCAL
    local.write_text(local.read_text(encoding="utf-8") + "Mine.\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME]) == 3

    captured = capsys.readouterr()
    assert "DRIFT (orphaned): .claude/skills/probe/SKILL.md" in captured.err.splitlines()
    assert (
        f"note: {LOCAL} was modified since loadout wrote it; `loadout sync --stealth {NAME}` "
        "keeps it and stops managing it"
    ) in captured.out.splitlines()
    assert all(path.exists() for path in personal)
    assert commands.stranded_result(second, f"loadout sync --stealth {NAME}")["exit_code"] == 1
    assert loadout.main(["check", "--stealth", NAME, "--json"]) == 3
    drift = json.loads(capsys.readouterr().out)["drift"]
    assert {"path": str(rule), "kind": "orphaned"} in drift
    assert {"path": str(local), "kind": "orphaned"} not in drift
    assert read_personal(second).personal[rule] == NAME


def test_a_stealth_sync_keeps_every_number_it_does_not_own_as_written(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = fake_home / "stealth" / NAME
    shutil.copytree(STEALTH_FIXTURES, folder)
    fragment = folder / "settings" / "local.json"
    fragment.write_text(
        json.dumps({**json.loads(fragment.read_text(encoding="utf-8")), "zoom": 1.5}),
        encoding="utf-8",
    )
    root = _repo(fake_home, "stealth-fixture-a")
    assert loadout.main(["stealth", "add", str(folder)]) == 0
    settings = root / SETTINGS
    settings.parent.mkdir()
    settings.write_text("{\n  " + FOREIGN + ',\n  "zoom": 1.50\n}\n', encoding="utf-8")
    claude = fake_home / ".claude.json"
    claude.write_text("{\n  " + FOREIGN + "\n}", encoding="utf-8")

    assert loadout.main(["sync", "--stealth", NAME]) == 0

    settings_text = settings.read_text(encoding="utf-8")
    assert json.loads(settings_text)["model"] == "opus"
    assert settings_text.startswith("{\n  " + FOREIGN + ',\n  "zoom": 1.50,\n')
    claude_text = claude.read_text(encoding="utf-8")
    assert _claude_servers(fake_home, root) == ["docs", "local-tool"]
    assert claude_text.startswith("{\n  " + FOREIGN + ",\n")
    stamp = settings.stat()
    capsys.readouterr()

    assert loadout.main(["check", "--stealth", NAME]) == 0
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    assert (settings.stat().st_mtime_ns, settings.stat().st_ino) == (
        stamp.st_mtime_ns,
        stamp.st_ino,
    )
    assert settings.read_text(encoding="utf-8") == settings_text


def test_sync_says_when_claude_local_md_starts_and_stops_importing_agents_md(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    memory = fake_home / ".claude" / "CLAUDE.md"
    memory.parent.mkdir(parents=True, exist_ok=True)
    memory.write_text("My own instructions.\n", encoding="utf-8")
    _, (root,) = _stealth(fake_home, "a")
    lead = f"note: stealth {NAME}: ~/{root.name}: CLAUDE.local.md"
    capsys.readouterr()

    assert loadout.main(["sync", "--stealth", NAME]) == 0
    first = capsys.readouterr().out.splitlines()
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    second = capsys.readouterr().out.splitlines()
    (root / "CLAUDE.md").write_text("Team Claude instructions.\n", encoding="utf-8")
    _git(root, "add", "CLAUDE.md")
    _git(root, "commit", "-q", "-m", "claude")
    assert loadout.main(["sync", "--stealth", NAME]) == 0
    third = capsys.readouterr().out.splitlines()

    assert [line for line in first if line.startswith(lead)] == [
        (
            f"{lead} imports AGENTS.md, because Claude stops reading AGENTS.md once a "
            "CLAUDE.local.md exists"
        )
    ]
    assert [line for line in second if line.startswith(lead)] == []
    assert [line for line in third if line.startswith(lead)] == [
        (
            f"{lead} no longer imports AGENTS.md: a CLAUDE.md here or in a folder above now takes its place, "
            "and Claude does not read AGENTS.md beside it"
        )
    ]
    assert "@AGENTS.md" not in (root / LOCAL).read_text(encoding="utf-8")
