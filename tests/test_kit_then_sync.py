from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from loadout.cli import main
from loadout.project import load_project_config, project_config_path

pytestmark = pytest.mark.integration

KIT_SKILL = ".claude/skills/review/SKILL.md"
OWN_SKILL = ".claude/skills/own/SKILL.md"


def _skill(folder: Path, name: str, body: str) -> None:
    (folder / name).mkdir(parents=True, exist_ok=True)
    (folder / name / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {name}.\n---\n\n{body}\n", encoding="utf-8"
    )


@pytest.fixture
def project(fake_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(fake_home / "test-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    source = fake_home / "ac"
    _skill(source / "loadout" / "kits" / "web" / "skills", "review", "Kit review body.")
    (source / "loadout.toml").write_text(
        '[[source]]\nname = "ac"\npath = "loadout"\n\n[claude]\ninstructions = []\n',
        encoding="utf-8",
    )
    xdg = fake_home / ".config"
    (xdg / "loadout").mkdir(parents=True)
    (xdg / "loadout" / "config.toml").write_text(f'source = "{source}"\n', encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    root = fake_home / "proj"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
    (root / "loadout").mkdir()
    project_config_path(root).write_text('harnesses = ["claude"]\n', encoding="utf-8")
    _skill(root / "loadout" / "skills", "own", "Own body.")
    return root.resolve()


def _kits(root: Path) -> tuple[str, ...]:
    return load_project_config(project_config_path(root)).kits


def test_kit_add_syncs_the_project(project: Path) -> None:
    assert main(["kit", "add", "web", "--linked", "--root", str(project)]) == 0

    assert _kits(project) == ("web",)
    assert "Kit review body." in (project / KIT_SKILL).read_text(encoding="utf-8")
    assert (project / OWN_SKILL).is_file()


def test_kit_add_with_no_sync_only_edits_the_config(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["kit", "add", "web", "--linked", "--no-sync", "--root", str(project)]) == 0

    assert _kits(project) == ("web",)
    assert (project / ".claude").exists() is False
    assert (
        f"not synced (--no-sync); `loadout sync --root {project}` applies it"
        in capsys.readouterr().out
    )


def test_the_no_sync_hint_drops_root_when_run_from_the_project(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (project / "src").mkdir()
    monkeypatch.chdir(project / "src")

    assert main(["kit", "add", "web", "--linked", "--no-sync"]) == 0

    assert "not synced (--no-sync); `loadout sync` applies it" in capsys.readouterr().out


def test_a_sync_that_stops_keeps_the_kit_and_reports_as_loadout_sync_does(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["sync", "--root", str(project)]) == 0
    edited = project / OWN_SKILL
    edited.write_text(edited.read_text(encoding="utf-8") + "Hand edit.\n", encoding="utf-8")
    capsys.readouterr()

    assert main(["kit", "add", "web", "--linked", "--root", str(project)]) == 1

    refusal = capsys.readouterr().err
    assert _kits(project) == ("web",)
    assert (project / KIT_SKILL).exists() is False
    monkeypatch.chdir(project)
    assert main(["sync"]) == 1
    assert capsys.readouterr().err == refusal
    assert "--force" in refusal


def test_kit_sync_renders_the_updated_vendored_copy(fake_home: Path, project: Path) -> None:
    assert main(["kit", "add", "web", "--vendored", "--root", str(project)]) == 0
    assert "Kit review body." in (project / KIT_SKILL).read_text(encoding="utf-8")
    _skill(fake_home / "ac" / "loadout" / "kits" / "web" / "skills", "review", "Updated body.")

    assert main(["kit", "sync", "web", "--root", str(project)]) == 0

    assert "Updated body." in (project / KIT_SKILL).read_text(encoding="utf-8")


def test_kit_add_from_a_subfolder_acts_on_the_project_above(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deep = project / "src" / "deep"
    deep.mkdir(parents=True)
    monkeypatch.chdir(deep)

    assert main(["kit", "add", "web", "--linked"]) == 0

    assert _kits(project) == ("web",)
    assert "Kit review body." in (project / KIT_SKILL).read_text(encoding="utf-8")


def test_kit_add_in_a_nested_project_edits_only_that_project(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    web = project / "apps" / "web"
    (web / "loadout").mkdir(parents=True)
    project_config_path(web).write_text('harnesses = ["claude"]\n', encoding="utf-8")
    outer = project_config_path(project).read_bytes()
    (web / "src").mkdir()
    monkeypatch.chdir(web / "src")

    assert main(["kit", "add", "web", "--linked"]) == 0

    assert _kits(web) == ("web",)
    assert project_config_path(project).read_bytes() == outer
