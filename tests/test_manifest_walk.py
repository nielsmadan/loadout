from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

import loadout
from fixture_root import STEALTH_FIXTURES, build_root
from loadout.discovery import manifest_root
from registration import register


def _project(root: Path, instructions: str) -> Path:
    (root / "loadout" / "instructions").mkdir(parents=True)
    (root / "loadout" / "config.toml").write_text(
        'harnesses = ["claude"]\ninstructions = ["team"]\n', encoding="utf-8"
    )
    (root / "loadout" / "instructions" / "team.md").write_text(instructions, encoding="utf-8")
    return root


def _folder(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def test_the_walk_stops_at_the_nearest_manifest(tmp_path: Path) -> None:
    top = _project(tmp_path / "repo", "Top.\n").resolve()
    (top / ".git").mkdir()
    web = _project(top / "apps" / "web", "Web.\n")

    assert manifest_root(_folder(top / "src" / "deep"), tmp_path) == top
    assert manifest_root(_folder(web / "src"), tmp_path) == web
    assert manifest_root(top, tmp_path) == top


def test_the_walk_never_leaves_the_repository(tmp_path: Path) -> None:
    outer = _project(tmp_path / "outer", "Outer.\n").resolve()
    repo = _folder(outer / "repo")
    (repo / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    start = _folder(repo / "src")

    assert manifest_root(start, tmp_path.resolve()) == start
    assert manifest_root(_folder(outer / "docs"), tmp_path.resolve()) == outer


def test_a_root_that_does_not_exist_is_not_walked_from(tmp_path: Path) -> None:
    top = _project(tmp_path / "repo", "Top.\n").resolve()
    (top / ".git").mkdir()
    typo = top / "apps" / "wbe"

    assert manifest_root(typo, tmp_path) == typo


def test_the_walk_outside_git_stops_at_home(tmp_path: Path) -> None:
    _project(tmp_path, "Above home.\n")
    home = _folder(tmp_path / "home")
    source = _folder(home / "agent-config")
    (source / "loadout.toml").write_text("", encoding="utf-8")

    assert manifest_root(_folder(source / "skills"), home) == source
    plain = _folder(home / "plain" / "sub")
    assert manifest_root(plain, home) == plain


def test_the_walk_outside_git_and_home_looks_only_at_the_folder(tmp_path: Path) -> None:
    _project(tmp_path, "Not home.\n")
    start = _folder(tmp_path / "sub")

    assert manifest_root(start, _folder(tmp_path / "elsewhere" / "home")) == start


@pytest.fixture
def isolated_git(fake_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(fake_home / "test-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def _repo(home: Path, name: str) -> Path:
    root = home / name
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
    return root.resolve()


@pytest.mark.integration
@pytest.mark.usefixtures("isolated_git")
def test_sync_and_check_in_a_project_subfolder_act_on_the_project(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(_repo(fake_home, "proj"), "Team.\n")
    monkeypatch.chdir(_folder(root / "src"))

    assert loadout.main(["sync"]) == 0
    assert "Team." in (root / "CLAUDE.md").read_text(encoding="utf-8")
    capsys.readouterr()
    assert loadout.main(["check", "--json"]) == 0
    from_subfolder = json.loads(capsys.readouterr().out)
    monkeypatch.chdir(root)
    assert loadout.main(["check", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == from_subfolder


@pytest.mark.integration
@pytest.mark.usefixtures("isolated_git")
def test_a_nested_project_below_the_top_wins(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    top = _project(_repo(fake_home, "mono"), "Top.\n")
    web = _project(top / "apps" / "web", "Web.\n")
    monkeypatch.chdir(_folder(web / "src"))

    assert loadout.main(["sync"]) == 0

    assert "Web." in (web / "CLAUDE.md").read_text(encoding="utf-8")
    assert (top / "CLAUDE.md").exists() is False


@pytest.mark.integration
@pytest.mark.usefixtures("isolated_git")
def test_root_in_a_subfolder_takes_the_same_walk(fake_home: Path) -> None:
    root = _project(_repo(fake_home, "proj"), "Team.\n")

    assert loadout.main(["sync", "--root", str(_folder(root / "src"))]) == 0

    assert "Team." in (root / "CLAUDE.md").read_text(encoding="utf-8")


@pytest.mark.integration
@pytest.mark.usefixtures("isolated_git")
def test_a_stealth_folder_subfolder_selects_that_stealth_source(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = fake_home / "stealth" / "fixture"
    shutil.copytree(STEALTH_FIXTURES, folder)
    target = _repo(fake_home, "stealth-fixture-a")
    assert loadout.main(["stealth", "add", str(folder)]) == 0
    monkeypatch.chdir(_folder(folder / "skills"))

    assert loadout.main(["sync"]) == 0

    assert (target / "CLAUDE.local.md").is_file()


@pytest.mark.integration
def test_the_global_source_from_a_subfolder_checks_global(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    source = register(build_root(fake_home / "agent-config"))
    assert loadout.main(["sync", "--root", str(source), "--force"]) == 0
    monkeypatch.chdir(source)
    capsys.readouterr()
    assert loadout.main(["check", "--json"]) == 0
    from_top = json.loads(capsys.readouterr().out)
    monkeypatch.chdir(_folder(source / "perm"))

    assert loadout.main(["check", "--json"]) == 0

    assert json.loads(capsys.readouterr().out) == from_top


@pytest.mark.integration
def test_no_manifest_up_to_home_is_still_no_manifest_found(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plain = _folder(fake_home / "plain" / "sub")
    monkeypatch.chdir(plain)

    assert loadout.main(["check"]) == 3

    assert f"no manifest found in {plain}" in capsys.readouterr().err


@pytest.mark.integration
def test_a_mistyped_root_inside_a_project_is_no_manifest_found(
    fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    top = _project(fake_home / "repo", "Top.\n").resolve()
    (top / ".git").mkdir()
    typo = top / "apps" / "wbe"

    assert loadout.main(["check", "--root", str(typo)]) == 3

    assert f"no manifest found in {typo}" in capsys.readouterr().err
