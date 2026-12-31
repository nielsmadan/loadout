"""`exclude-skills` in a harness table or `[all]` keeps the named skills from that harness, at
global and stealth scope, and filters together with `[skills.<name>] harnesses`."""

from __future__ import annotations

from pathlib import Path

import pytest

import loadout
from loadout.emit import render_global
from loadout.errors import LoadoutError
from loadout.output import Output
from loadout.project import load_project_config
from loadout.stealth_check import _stealth_notes
from loadout.stealth_manifest import load_stealth_manifest
from loadout.stealth_render import stealth_skill_selection
from registration import register
from test_personal_tier import _stealth

SKILL = "---\nname: {0}\ndescription: d\n---\nBody\n"
SKILLS = {f"skills/{name}/SKILL.md": SKILL.format(name) for name in ("plan", "review")}
SOURCE = '[[source]]\nname = "s"\npath = "."\n\n'
FOLDERS = {"claude": ".claude/skills", "cursor": ".cursor/skills"}


def _source(root: Path, manifest: str, files: dict[str, str] | None = None) -> None:
    for relative, text in {"loadout.toml": SOURCE + manifest, **SKILLS, **(files or {})}.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text, encoding="utf-8")
    register(root)


def _skills(outputs: dict[Path, Output], home: Path) -> dict[str, set[str]]:
    return {
        harness: {
            path.relative_to(home / folder).parts[0]
            for path in outputs
            if path.is_relative_to(home / folder)
        }
        for harness, folder in FOLDERS.items()
    }


def test_a_harness_table_keeps_a_skill_from_that_harness(tmp_path: Path, fake_home: Path) -> None:
    _source(tmp_path, '[claude]\n\n[cursor]\nexclude-skills = ["plan"]\n')

    assert _skills(render_global(tmp_path), fake_home) == {
        "claude": {"plan", "review"},
        "cursor": {"review"},
    }


def test_all_keeps_a_skill_from_every_declared_harness(tmp_path: Path, fake_home: Path) -> None:
    _source(tmp_path, '[all]\nexclude-skills = ["review"]\n\n[claude]\n\n[cursor]\n')

    assert _skills(render_global(tmp_path), fake_home) == {"claude": {"plan"}, "cursor": {"plan"}}


def test_a_harness_list_replaces_the_all_list(tmp_path: Path, fake_home: Path) -> None:
    _source(
        tmp_path,
        '[all]\nexclude-skills = ["review"]\n\n[claude]\n\n[cursor]\nexclude-skills = ["plan"]\n',
    )

    assert _skills(render_global(tmp_path), fake_home) == {
        "claude": {"plan"},
        "cursor": {"review"},
    }


def test_set_only_in_a_profile_it_applies_only_under_that_profile(
    tmp_path: Path, fake_home: Path
) -> None:
    _source(
        tmp_path,
        "[claude]\n\n[cursor]\n",
        {"focused.toml": 'extends = "default"\n\n[cursor]\nexclude-skills = ["plan"]\n'},
    )

    assert _skills(render_global(tmp_path, "focused"), fake_home)["cursor"] == {"review"}
    assert _skills(render_global(tmp_path), fake_home)["cursor"] == {"plan", "review"}


def test_a_profiles_list_replaces_the_inherited_one(tmp_path: Path, fake_home: Path) -> None:
    _source(
        tmp_path,
        '[claude]\n\n[cursor]\nexclude-skills = ["plan"]\n',
        {"focused.toml": 'extends = "default"\n\n[cursor]\nexclude-skills = ["review"]\n'},
    )

    assert _skills(render_global(tmp_path, "focused"), fake_home)["cursor"] == {"plan"}


@pytest.mark.parametrize(
    ("limit", "reached"),
    [('["claude", "cursor"]', {"claude"}), ('["cursor"]', set())],
)
def test_it_filters_together_with_a_skills_harness_list(
    tmp_path: Path, fake_home: Path, limit: str, reached: set[str]
) -> None:
    _source(
        tmp_path,
        f'[claude]\n\n[cursor]\nexclude-skills = ["plan"]\n\n[skills.plan]\nharnesses = {limit}\n',
    )

    skills = _skills(render_global(tmp_path), fake_home)

    assert {harness for harness, names in skills.items() if "plan" in names} == reached
    assert {harness for harness, names in skills.items() if "review" in names} == {
        "claude",
        "cursor",
    }


def test_an_unknown_skill_name_exits_3_listing_the_skills(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _source(tmp_path, '[claude]\n\n[cursor]\nexclude-skills = ["plann"]\n')

    assert loadout.main(["sync", "--global"]) == 3
    assert (
        "exclude-skills names a skill no source defines: plann (cursor); check the name, or "
        "remove it from exclude-skills (known: plan, review)"
    ) in capsys.readouterr().err


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ('"plan"', "cursor.exclude-skills: exclude-skills must be a list of strings"),
        ('[""]', "cursor.exclude-skills: a skill name must be non-empty"),
        ('["plan", "plan"]', "cursor.exclude-skills contains duplicates"),
    ],
)
def test_a_malformed_list_exits_3_naming_the_table(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str], value: str, message: str
) -> None:
    _source(tmp_path, f"[claude]\n\n[cursor]\nexclude-skills = {value}\n")

    assert loadout.main(["sync", "--global"]) == 3
    assert message in capsys.readouterr().err


@pytest.mark.parametrize(
    ("manifest", "label"),
    [
        ('[claude]\n\n[cursor]\nskills = false\nexclude-skills = ["plan"]\n', "cursor."),
        ('[all]\nskills = false\nexclude-skills = ["plan"]\n\n[claude]\n\n[cursor]\n', "[all] "),
        (
            '[all]\nskills = false\n\n[claude]\nskills = true\n\n[cursor]\nexclude-skills = ["plan"]\n',
            "cursor.",
        ),
    ],
    ids=["own-table", "all", "inherited"],
)
def test_it_with_skills_off_for_the_table_exits_3(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str], manifest: str, label: str
) -> None:
    _source(tmp_path, manifest)

    assert loadout.main(["sync", "--global"]) == 3
    assert f"{label}exclude-skills contradicts skills = false" in capsys.readouterr().err


def test_all_does_not_reach_a_harness_with_skills_off(tmp_path: Path, fake_home: Path) -> None:
    _source(tmp_path, '[all]\nexclude-skills = ["plan"]\n\n[claude]\n\n[cursor]\nskills = false\n')

    assert _skills(render_global(tmp_path), fake_home) == {"claude": {"review"}, "cursor": set()}


def _reach(folder: Path) -> dict[str, tuple[str, ...]]:
    return {
        skill.name: harnesses
        for skill, harnesses, _ in stealth_skill_selection(load_stealth_manifest(folder))
    }


def test_a_stealth_source_keeps_a_skill_from_a_harness(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[claude]\n\n[cursor]\nexclude-skills = ["plan"]\n',
        SKILLS,
    )

    assert _reach(folder) == {"plan": ("claude",), "review": ("claude", "cursor")}


def test_a_stealth_all_list_skips_a_harness_with_skills_off(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[all]\nexclude-skills = ["plan"]\n\n[claude]\n\n[cursor]\nskills = false\n',
        SKILLS,
    )

    assert _reach(folder) == {"plan": (), "review": ("claude",)}


def test_a_stealth_unknown_name_is_refused(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path, "mine", tmp_path / "app", '[claude]\nexclude-skills = ["nope"]\n', SKILLS
    )

    with pytest.raises(
        LoadoutError, match=r"nope \(claude\); check the name.*\(known: plan, review\)"
    ):
        _reach(folder)


def test_a_stealth_all_list_with_skills_off_in_all_names_all(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[all]\nskills = false\nexclude-skills = ["plan"]\n\n[claude]\n',
        SKILLS,
    )

    with pytest.raises(LoadoutError, match=r"\[all\] exclude-skills contradicts skills = false"):
        load_stealth_manifest(folder)


def test_a_harness_reading_the_shared_folder_is_noted_when_it_excludes_the_skill(
    tmp_path: Path,
) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[codex]\n\n[cursor]\nexclude-skills = ["plan"]\n',
        SKILLS,
    )

    notes, errors = _stealth_notes(load_stealth_manifest(folder), (), (), {})

    assert errors == ()
    assert (
        "codex.skills: the skill plan is written to .agents/skills for Codex, and Cursor sees "
        "it there too, although its exclude-skills names it; add plan to [codex] "
        "exclude-skills too to keep it out of that folder"
    ) in notes
    assert _reach(folder)["plan"] == ("codex",)


def test_a_limited_reader_and_an_excluding_reader_each_get_their_own_note(
    tmp_path: Path,
) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[codex]\n\n[cursor]\nexclude-skills = ["plan"]\n\n[pi]\n\n'
        '[skills.plan]\nharnesses = ["codex", "cursor"]\n',
        SKILLS,
    )

    notes, errors = _stealth_notes(load_stealth_manifest(folder), (), (), {})

    assert errors == ()
    assert [note for note in notes if "the skill plan" in note] == [
        (
            "codex.skills: the skill plan is written to .agents/skills for Codex, and Pi reads that "
            "folder too, although the skill's harnesses leave it out; list it in [skills.plan] "
            "harnesses, or leave Codex out"
        ),
        (
            "codex.skills: the skill plan is written to .agents/skills for Codex, and Cursor sees "
            "it there too, although its exclude-skills names it; add plan to [codex] "
            "exclude-skills too to keep it out of that folder"
        ),
    ]


@pytest.mark.parametrize(
    "table", ['[cursor]\nexclude-skills = ["plan"]\n', 'exclude-skills = ["plan"]\n']
)
def test_a_project_config_points_to_the_per_skill_harness_list(tmp_path: Path, table: str) -> None:
    config = tmp_path / "loadout/config.toml"
    config.parent.mkdir()
    config.write_text('harnesses = ["claude", "cursor"]\n' + table, encoding="utf-8")

    with pytest.raises(LoadoutError, match=r"in \[skills.<name>\] harnesses"):
        load_project_config(config)
