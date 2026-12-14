from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from loadout.cli import main
from loadout.machine import machine_config_path
from loadout.project import load_project_config, project_config_path

pytestmark = pytest.mark.integration

WEB_SKILL = ".claude/skills/review/SKILL.md"
SHARED_SKILL = ".claude/skills/review-typescript/SKILL.md"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def project(fake_home: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(fake_home / "test-gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    source = fake_home / "ac"
    catalog = source / "loadout/kits"
    _write(
        source / "loadout.toml",
        '[[source]]\nname = "ac"\npath = "loadout"\nuse = ["kits"]\n[claude]\ninstructions = []\n',
    )
    _write(machine_config_path(), f'source = "{source}"\n')
    _write(
        catalog / "nextjs.toml",
        'skills = ["review-typescript"]\ninstructions = ["typescript", "nextjs"]\n'
        'permissions = ["node"]\n',
    )
    _write(
        catalog / "react-native.toml",
        'skills = ["review-typescript"]\ninstructions = ["typescript"]\n',
    )
    _write(
        catalog / "skills/review-typescript/SKILL.md",
        "---\nname: review-typescript\ndescription: Review types.\n---\nReview TypeScript.\n",
    )
    _write(catalog / "instructions/typescript.md", "Shared TypeScript advice\n")
    _write(catalog / "instructions/nextjs.md", "Next.js advice\n")
    _write(catalog / "permissions/node.toml", '[shell]\nallow = ["npm test"]\n')
    _write(
        catalog / "web/skills/review/SKILL.md",
        "---\nname: review\ndescription: Review.\n---\nWeb review.\n",
    )
    root = fake_home / "proj"
    root.mkdir()
    subprocess.run(["git", "-C", str(root), "init", "-q", "-b", "main"], check=True)
    _write(project_config_path(root), 'harnesses = ["claude"]\n')
    for name, mode in (
        ("nextjs", "--vendored"),
        ("react-native", "--vendored"),
        ("web", "--linked"),
    ):
        assert main(["kit", "add", name, mode, "--root", str(root)]) == 0
    return root.resolve()


def _kits(root: Path) -> tuple[str, ...]:
    return load_project_config(project_config_path(root)).kits


def test_removing_a_linked_kit_retires_its_outputs(project: Path) -> None:
    assert (project / WEB_SKILL).is_file()

    assert main(["kit", "remove", "web", "--root", str(project)]) == 0

    assert _kits(project) == ("nextjs", "react-native")
    assert (project / WEB_SKILL).exists() is False
    assert (project / SHARED_SKILL).is_file()


def test_removing_a_vendored_catalog_kit_keeps_the_parts_another_kit_uses(project: Path) -> None:
    kits = project / "loadout/kits"
    assert "Next.js advice" in (project / "CLAUDE.md").read_text(encoding="utf-8")

    assert main(["kit", "remove", "nextjs", "--root", str(project)]) == 0

    assert _kits(project) == ("react-native", "web")
    config = project_config_path(project).read_text(encoding="utf-8")
    assert "[kit.react-native]" in config
    assert "nextjs" not in config
    assert sorted(p.relative_to(kits).as_posix() for p in kits.rglob("*") if p.is_file()) == [
        "instructions/typescript.md",
        "react-native.toml",
        "skills/review-typescript/SKILL.md",
    ]
    instructions = (project / "CLAUDE.md").read_text(encoding="utf-8")
    assert "Shared TypeScript advice" in instructions
    assert "Next.js advice" not in instructions
    assert (project / SHARED_SKILL).is_file()


def test_an_edited_vendored_catalog_kit_is_refused_as_kit_add_linked_refuses_it(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    edited = project / "loadout/kits/instructions/nextjs.md"
    edited.write_text("Local Next.js advice\n", encoding="utf-8")
    config = project_config_path(project).read_bytes()
    manifest = (project / "loadout/kits/nextjs.toml").read_bytes()
    capsys.readouterr()

    assert main(["kit", "remove", "nextjs", "--root", str(project)]) == 3

    err = capsys.readouterr().err
    assert "nextjs: vendored copy is modified or has no recorded provenance; removal refused" in err
    assert "run `loadout kit remove nextjs`" in err
    assert project_config_path(project).read_bytes() == config
    assert (project / "loadout/kits/nextjs.toml").read_bytes() == manifest
    assert edited.read_text(encoding="utf-8") == "Local Next.js advice\n"
    assert main(["kit", "add", "nextjs", "--linked", "--root", str(project)]) == 3


def test_an_edited_vendored_directory_kit_is_refused_with_its_diff(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["kit", "add", "web", "--vendored", "--root", str(project)]) == 0
    edited = project / "loadout/kits/web/skills/review/SKILL.md"
    edited.write_text(edited.read_text(encoding="utf-8") + "Local line.\n", encoding="utf-8")
    config = project_config_path(project).read_bytes()
    capsys.readouterr()

    assert main(["kit", "remove", "web", "--root", str(project)]) == 1

    err = capsys.readouterr().err
    assert "-Local line." in err
    assert "Removal refused — the '-' lines above are in your copy" in err
    assert "to discard them, delete loadout/kits/web and run `loadout kit remove web`." in err
    assert project_config_path(project).read_bytes() == config
    assert "Local line." in edited.read_text(encoding="utf-8")


def test_an_unknown_kit_names_the_kits_in_use(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["kit", "remove", "python", "--root", str(project)]) == 3

    assert (
        "python is not a kit of this project; its kits are nextjs, react-native, web"
        in capsys.readouterr().err
    )


def test_no_sync_leaves_the_outputs_for_the_next_sync(project: Path) -> None:
    assert main(["kit", "remove", "web", "--no-sync", "--root", str(project)]) == 0

    assert _kits(project) == ("nextjs", "react-native")
    assert (project / WEB_SKILL).is_file()
    assert main(["sync", "--root", str(project)]) == 0
    assert (project / WEB_SKILL).exists() is False


def test_a_shared_parts_folder_is_never_taken_for_a_kit(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shared = project / "loadout/kits/skills/review-typescript/SKILL.md"
    before = shared.read_bytes()
    kits = _kits(project)
    capsys.readouterr()

    assert main(["kit", "add", "skills", "--vendored", "--no-sync", "--root", str(project)]) == 3
    added = capsys.readouterr().err
    assert main(["kit", "remove", "skills", "--no-sync", "--root", str(project)]) == 3

    assert (
        "The catalog part folders (instructions, mcp, partials, permissions, skills) are reserved."
        in added
    )
    assert "skills is not a kit of this project; its kits are" in capsys.readouterr().err
    assert _kits(project) == kits
    assert shared.read_bytes() == before


def test_removal_leaves_a_file_where_the_source_now_names_a_part_the_copy_lacks(
    project: Path, fake_home: Path
) -> None:
    upstream = fake_home / "ac/loadout/kits"
    _write(upstream / "nextjs.toml", (upstream / "nextjs.toml").read_text() + 'mcp = ["github"]\n')
    _write(upstream / "mcp/github.toml", '[github]\ntransport = "stdio"\ncommand = "gh"\n')
    mine = _write(project / "loadout/kits/mcp/github.toml", "# my own notes\n")

    assert main(["kit", "remove", "nextjs", "--no-sync", "--root", str(project)]) == 0

    assert mine.read_text(encoding="utf-8") == "# my own notes\n"
    assert (project / "loadout/kits/instructions/typescript.md").is_file()
    assert (project / "loadout/kits/nextjs.toml").exists() is False


def test_a_vendored_directory_kit_holding_git_history_is_refused(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["kit", "add", "web", "--vendored", "--root", str(project)]) == 0
    head = _write(project / "loadout/kits/web/.git/HEAD", "ref: refs/heads/main\n")
    config = project_config_path(project).read_bytes()
    capsys.readouterr()

    assert main(["kit", "remove", "web", "--root", str(project)]) == 3

    assert (
        "loadout/kits/web/.git is version control inside the vendored copy of web"
        in capsys.readouterr().err
    )
    assert head.read_text(encoding="utf-8") == "ref: refs/heads/main\n"
    assert project_config_path(project).read_bytes() == config
    shutil.rmtree(head.parent)
    assert main(["kit", "remove", "web", "--root", str(project)]) == 0
    assert (project / "loadout/kits/web").exists() is False


def test_without_its_source_an_unedited_copy_is_removed_and_an_edited_one_refused(
    project: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    upstream = fake_home / "ac/loadout/kits"
    (upstream / "nextjs.toml").unlink()
    (upstream / "react-native.toml").unlink()
    edited = project / "loadout/kits/react-native.toml"
    edited.write_text('instructions = ["typescript"]\n', encoding="utf-8")
    capsys.readouterr()

    assert main(["kit", "remove", "nextjs", "--no-sync", "--root", str(project)]) == 0
    assert main(["kit", "remove", "react-native", "--no-sync", "--root", str(project)]) == 3

    assert (
        "react-native: vendored copy is modified or has no recorded provenance; removal refused"
        in (capsys.readouterr().err)
    )
    assert _kits(project) == ("react-native", "web")
    assert (project / "loadout/kits/nextjs.toml").exists() is False
    assert edited.read_text(encoding="utf-8") == 'instructions = ["typescript"]\n'
