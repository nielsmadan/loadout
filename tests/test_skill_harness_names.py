"""`[skills.<name>] name = { <harness> = "<new>" }`: the named harnesses get the skill under the
new folder and frontmatter name, and every other harness keeps the original."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

import loadout
from loadout.emit import render_global, render_project
from loadout.errors import LoadoutError
from loadout.output import Copied, FrozenFile, Output
from loadout.project import load_project_config
from loadout.server_policy import parse_server_policies
from loadout.stealth_check import _stealth_notes
from loadout.stealth_manifest import load_stealth_manifest
from loadout.stealth_preset import TargetFacts
from loadout.stealth_render import StealthOutput, render_stealth
from registration import register
from test_personal_tier import _stealth

PLAN = "---\nname: plan\ndescription: Plans.\n---\nPlan body.\n"
REVIEW = "---\nname: review\ndescription: Reviews.\n---\nReview body.\n"
RENAME = '[skills.plan]\nname = { cursor = "plan-lite" }\n'
NO_FACTS = TargetFacts(agents_md=False, claude_md_on_path=False)


def _write(root: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text, encoding="utf-8")


def _text(output: Output | StealthOutput) -> str:
    if isinstance(output, Copied):
        return output.source.read_text(encoding="utf-8")
    if isinstance(output, FrozenFile):
        return output.content.decode()
    assert isinstance(output, str)
    return output


def _skills(outputs: dict[Path, Any], base: Path) -> dict[str, str]:
    return {
        str(path.relative_to(base)): _text(output)
        for path, output in outputs.items()
        if path.is_relative_to(base) and path.name == "SKILL.md"
    }


def _global(root: Path, manifest: str) -> None:
    _write(
        root,
        {
            "loadout.toml": '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n' + manifest,
            "skills/plan/SKILL.md": PLAN,
        },
    )
    register(root)


@pytest.mark.parametrize("render", ["", "render = false\n"])
def test_a_global_rename_reaches_only_the_named_harness(
    tmp_path: Path, fake_home: Path, render: str
) -> None:
    _global(tmp_path, "[cursor]\n\n" + RENAME + render)

    outputs = render_global(tmp_path)

    cursor = _skills(outputs, fake_home / ".cursor/skills")
    claude = _skills(outputs, fake_home / ".claude/skills")
    assert list(cursor) == ["plan-lite/SKILL.md"]
    assert cursor["plan-lite/SKILL.md"].startswith("---\nname: plan-lite\n")
    assert list(claude) == ["plan/SKILL.md"]
    assert claude["plan/SKILL.md"].startswith("---\nname: plan\n")


def test_a_project_rename_reaches_only_the_named_harness(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": 'harnesses = ["claude", "cursor"]\n\n' + RENAME,
            "loadout/skills/plan/SKILL.md": PLAN,
        },
    )

    outputs = render_project(tmp_path)

    assert list(_skills(outputs, tmp_path / ".cursor/skills")) == ["plan-lite/SKILL.md"]
    assert list(_skills(outputs, tmp_path / ".claude/skills")) == ["plan/SKILL.md"]


def test_a_stealth_rename_reaches_only_the_named_harness(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        "[claude]\n\n[cursor]\n\n" + RENAME,
        {"skills/plan/SKILL.md": PLAN},
    )

    files = render_stealth(load_stealth_manifest(folder), "mine", tmp_path / "app", NO_FACTS).files

    assert list(_skills(files, tmp_path / "app/.cursor/skills")) == ["plan-lite/SKILL.md"]
    assert list(_skills(files, tmp_path / "app/.claude/skills")) == ["plan/SKILL.md"]


def test_an_unknown_harness_key_exits_3(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _global(tmp_path, '[skills.plan]\nname = { curser = "plan-lite" }\n')

    assert loadout.main(["sync", "--global"]) == 3
    assert "skills.plan.name: unknown harness(es) curser" in capsys.readouterr().err


def test_exclude_skills_wins_over_a_rename_for_the_same_harness(
    tmp_path: Path, fake_home: Path
) -> None:
    _global(tmp_path, '[cursor]\nexclude-skills = ["plan"]\n\n' + RENAME)

    outputs = render_global(tmp_path)

    assert _skills(outputs, fake_home / ".cursor/skills") == {}
    assert list(_skills(outputs, fake_home / ".claude/skills")) == ["plan/SKILL.md"]


def test_the_rename_is_what_the_exclusion_overrides(tmp_path: Path, fake_home: Path) -> None:
    _global(tmp_path, "[cursor]\n\n" + RENAME)

    assert list(_skills(render_global(tmp_path), fake_home / ".cursor/skills")) == [
        "plan-lite/SKILL.md"
    ]


def test_a_global_rename_notes_that_cursor_still_reads_claudes_copy(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _global(tmp_path, "[cursor]\n\n" + RENAME)

    assert loadout.main(["sync", "--global"]) == 0
    assert "the skill plan reaches Claude and not Cursor" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("policies", "message"),
    [
        (
            '[skills.plan]\nname = { cursor = "lite" }\n\n[skills.review]\nname = "lite"\n',
            "skills.plan.name and skills.review.name both rename onto 'lite'",
        ),
        (
            '[skills.plan]\nname = { cursor = "review" }\n',
            "skills.plan.name renames onto 'review', the name of another skill",
        ),
        (
            '[skills.plan]\nname = { cursor = "bad name" }\n',
            "skills.plan.name.cursor 'bad name' is not a usable name",
        ),
        (
            '[skills.plan]\nname = { codex = "lite" }\n',
            "skills.plan.name names harness(es) without an active skills slice: codex",
        ),
    ],
    ids=["two-renames", "onto-a-skill", "unusable", "undeclared"],
)
def test_a_per_harness_name_that_cannot_render_exits_3(
    tmp_path: Path,
    fake_home: Path,
    capsys: pytest.CaptureFixture[str],
    policies: str,
    message: str,
) -> None:
    _global(tmp_path, "[cursor]\n\n" + policies)
    _write(tmp_path, {"skills/review/SKILL.md": REVIEW})

    assert loadout.main(["sync", "--global"]) == 3
    assert message in capsys.readouterr().err


def test_a_project_rename_for_a_harness_it_lacks_is_refused(tmp_path: Path) -> None:
    config = tmp_path / "loadout/config.toml"
    _write(tmp_path, {"loadout/config.toml": 'harnesses = ["claude"]\n\n' + RENAME})

    with pytest.raises(LoadoutError, match=r"skills\.plan\.name .*this project lacks: cursor"):
        load_project_config(config)


def test_a_server_name_table_says_only_skills_take_one() -> None:
    with pytest.raises(LoadoutError, match="a table keyed by harness works only for skills"):
        parse_server_policies({"jira": {"name": {"cursor": "tickets"}}})


def test_a_stealth_rename_notes_a_shared_folder_reader_seeing_both_names(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        "[codex]\n\n[cursor]\n\n" + RENAME,
        {"skills/plan/SKILL.md": PLAN},
    )

    notes, errors = _stealth_notes(load_stealth_manifest(folder), (), (), {})

    assert errors == ()
    assert [note for note in notes if "the skill plan" in note] == [
        (
            "codex.skills: the skill plan is written to .agents/skills for Codex, and Cursor reads "
            "that folder too, so it sees plan besides the name [skills.plan] name gives it; rename "
            "it for Codex too, or leave Codex out"
        )
    ]
