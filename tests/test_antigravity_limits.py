from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

import loadout
from loadout.antigravity_limits import FILE_BYTES, instruction_places
from loadout.composition import HEADER
from loadout.discovery import discover
from loadout.emit import render_all
from loadout.errors import LoadoutError
from loadout.migration import plan_migration
from loadout.migration_models import MigrationPlan
from loadout.migration_validation import _naming, validate_plan
from loadout.notices import collect_notices
from loadout.output import Copied
from loadout.personal import PersonalSource, PersonalTier, personal_parts
from loadout.stealth_manifest import load_stealth_manifest
from loadout.stealth_preset import NO_FACTS
from loadout.stealth_render import render_stealth
from registration import register

SOURCE = '[[source]]\nname = "test"\npath = "."\n'
AROUND = len(f"{HEADER}\n\n\n".encode())


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def prose(name: str, size: int, unit: str = "foo bar\n") -> str:
    """`size` bytes that begin and end with the fragment's name."""
    room = size - len(f"<{name}>\n\n</{name}>".encode())
    body = unit * (room // len(unit.encode()))
    return f"<{name}>\n{body}{'x' * (room - len(body.encode()))}\n</{name}>"


def source(root: Path, sizes: dict[str, int], blocks: str = "", unit: str = "foo bar\n") -> Path:
    register(root)
    for name, size in sizes.items():
        write(root / f"instructions/{name}.md", prose(name, size, unit) + "\n")
    names = ", ".join(f'"{name}"' for name in sizes)
    write(root / "loadout.toml", f"{SOURCE}[antigravity]\ninstructions = [{names}]\n{blocks}")
    return root


def config(home: Path) -> Path:
    return home / ".gemini/config"


def rendered(root: Path, home: Path) -> dict[str, str]:
    """Each file rendered into Antigravity's instruction places, as it would be written."""
    folder = config(home)
    return {
        path.relative_to(folder).as_posix(): (
            output if isinstance(output, str) else output.read_bytes().decode()
        )
        for path, output in render_all(root).items()
        if path.is_relative_to(folder) and isinstance(output, str | Copied)
    }


def sync(root: Path, *extra: str) -> int:
    return loadout.main(["sync", "--root", str(root), *extra])


def check(root: Path) -> int:
    return loadout.main(["check", "--root", str(root)])


def files(home: Path) -> list[str]:
    found = config(home).rglob("*")
    return sorted(path.relative_to(config(home)).as_posix() for path in found if path.is_file())


@pytest.mark.parametrize("unit", ["foo bar\n", "—— —\n"])
def test_a_document_of_exactly_the_limit_stays_one_unchanged_file(
    tmp_path: Path, fake_home: Path, unit: str
) -> None:
    source(tmp_path, {"one": 9_000, "two": FILE_BYTES - AROUND - 9_000 - 2}, unit=unit)
    outputs = rendered(tmp_path, fake_home)
    assert list(outputs) == ["AGENTS.md"]
    text = outputs["AGENTS.md"]
    assert len(text.encode()) == FILE_BYTES
    fragments = [(tmp_path / f"instructions/{n}.md").read_text().strip() for n in ("one", "two")]
    assert text == "\n\n".join([HEADER, *fragments]) + "\n"


@pytest.mark.parametrize("unit", ["foo bar\n", "—— —\n"])
def test_one_byte_more_moves_the_last_whole_fragment_to_the_second_file(
    tmp_path: Path, fake_home: Path, unit: str
) -> None:
    source(tmp_path, {"one": 9_000, "two": FILE_BYTES - AROUND - 9_000 - 1}, unit=unit)
    one, two = ((tmp_path / f"instructions/{n}.md").read_text() for n in ("one", "two"))
    assert rendered(tmp_path, fake_home) == {
        "AGENTS.md": f"{HEADER}\n\n{one}",
        "GEMINI.md": f"{HEADER}\n\n{two}",
    }


def test_what_two_files_cannot_hold_continues_in_ordered_rules(
    tmp_path: Path, fake_home: Path
) -> None:
    names = ("one", "two", "three", "four", "five")
    source(tmp_path, dict.fromkeys(names, 11_900))
    outputs = rendered(tmp_path, fake_home)
    assert list(outputs) == ["AGENTS.md", "GEMINI.md", "rules/loadout-01.md"]
    five = (tmp_path / "instructions/five.md").read_text()
    assert outputs["rules/loadout-01.md"] == (f"---\ntrigger: always_on\n---\n\n{HEADER}\n\n{five}")
    text = "".join(outputs.values())
    assert [text.count(f"<{name}>") for name in names] == [1] * 5
    assert sorted(names, key=lambda name: text.index(f"<{name}>")) == list(names)


def test_a_fragment_too_large_for_any_file_is_named(tmp_path: Path, fake_home: Path) -> None:
    source(tmp_path, {"small": 100, "huge": FILE_BYTES - AROUND + 1})
    with pytest.raises(LoadoutError) as refusal:
        render_all(tmp_path)
    message = str(refusal.value)
    assert f"{config(fake_home) / 'GEMINI.md'} would be 24,001 bytes" in message
    assert "24,000" in message
    assert f"divide {tmp_path / 'instructions/huge.md'}" in message


def test_other_harnesses_keep_the_whole_document(tmp_path: Path, fake_home: Path) -> None:
    source(tmp_path, {"one": 15_000, "two": 15_000}, '[codex]\ninstructions = ["one", "two"]\n')
    outputs = render_all(tmp_path)
    codex = str(outputs[fake_home / ".codex/AGENTS.md"])
    assert "</one>\n\n<two>" in codex
    assert "<two>" not in str(outputs[config(fake_home) / "AGENTS.md"])


def test_a_target_listing_both_harnesses_splits_only_antigravitys_file(
    tmp_path: Path, fake_home: Path
) -> None:
    register(tmp_path)
    for name in ("one", "two"):
        write(tmp_path / f"instructions/{name}.md", prose(name, 15_000))
    write(
        tmp_path / "loadout.toml",
        f'{SOURCE}[instructions.both]\norder = ["one", "two"]\n'
        'destinations = ["~/.gemini/config/AGENTS.md", "~/.codex/AGENTS.md"]\n',
    )
    outputs = render_all(tmp_path)
    assert "</one>\n\n<two>" in str(outputs[fake_home / ".codex/AGENTS.md"])
    assert "<two>" in str(outputs[config(fake_home) / "GEMINI.md"])


def test_an_overflow_does_not_take_a_file_another_target_writes(
    tmp_path: Path, fake_home: Path
) -> None:
    style = '[instructions.style]\norder = ["one"]\ndestinations = ["~/.gemini/config/GEMINI.md"]\n'
    source(tmp_path, {"one": 15_000, "two": 15_000}, style)
    with pytest.raises(
        LoadoutError,
        match=r"would be 30,\d+ bytes.*GEMINI\.md is already written by instructions\.style",
    ):
        render_all(tmp_path)


@pytest.mark.parametrize(
    ("link", "to"),
    [
        ("GEMINI.md", "AGENTS.md"),
        ("GEMINI.md", "rules/loadout-01.md"),
        ("AGENTS.md", "../../.codex/AGENTS.md"),
        ("../../.codex/AGENTS.md", "../.gemini/config/AGENTS.md"),
    ],
)
def test_a_link_between_two_outputs_refuses_the_split(
    tmp_path: Path, fake_home: Path, link: str, to: str
) -> None:
    names = ("one", "two", "three")
    listed = ", ".join(f'"{name}"' for name in names)
    source(tmp_path, dict.fromkeys(names, 15_000), f"[codex]\ninstructions = [{listed}]\n")
    path = config(fake_home) / link
    write(path.parent / to, "Mine.\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(to)
    with pytest.raises(LoadoutError, match=r"is the same file as .*, which instructions\."):
        render_all(tmp_path)


def test_an_overflow_does_not_take_another_output_spelled_in_another_case(
    tmp_path: Path, fake_home: Path
) -> None:
    source(tmp_path, {"one": 15_000, "two": 15_000})
    write(tmp_path / "module-config/antigravity/gemini.md", "Mine.\n")
    with pytest.raises(LoadoutError, match=r"GEMINI\.md is the same file as .*gemini\.md"):
        render_all(tmp_path)


def test_an_overflow_does_not_write_through_a_link_to_nothing(
    tmp_path: Path, fake_home: Path
) -> None:
    source(tmp_path, {"one": 15_000, "two": 15_000})
    config(fake_home).mkdir(parents=True)
    (config(fake_home) / "GEMINI.md").symlink_to(tmp_path / "absent.md")
    with pytest.raises(LoadoutError, match=r"GEMINI\.md is a link to something that does not"):
        render_all(tmp_path)


@pytest.mark.parametrize("linked", [True, False])
def test_an_overflow_into_rules_needs_a_folder_there(
    tmp_path: Path, fake_home: Path, linked: bool
) -> None:
    source(tmp_path, dict.fromkeys(("one", "two", "three"), 15_000))
    rules = config(fake_home) / "rules"
    rules.parent.mkdir(parents=True)
    if linked:
        rules.symlink_to(tmp_path / "absent")
    else:
        rules.write_text("Mine.\n")
    with pytest.raises(LoadoutError, match=r"rules is (a link to something|not a folder)"):
        render_all(tmp_path)


def test_an_overflow_does_not_replace_a_folder(tmp_path: Path, fake_home: Path) -> None:
    source(tmp_path, {"one": 15_000, "two": 15_000})
    (config(fake_home) / "GEMINI.md").mkdir(parents=True)
    with pytest.raises(LoadoutError, match=r"GEMINI\.md is a folder"):
        render_all(tmp_path)


def test_an_overflow_does_not_write_through_a_link_into_its_own_source(
    tmp_path: Path, fake_home: Path
) -> None:
    source(tmp_path, {"one": 15_000, "two": 15_000})
    config(fake_home).mkdir(parents=True)
    (config(fake_home) / "GEMINI.md").symlink_to(tmp_path / "instructions/two.md")
    with pytest.raises(LoadoutError, match=r"two\.md, which it is rendered from"):
        render_all(tmp_path)


def test_the_limits_hold_where_the_rules_folder_is_a_link(tmp_path: Path, fake_home: Path) -> None:
    source(tmp_path, dict.fromkeys(("one", "two", "three"), 23_000))
    config(fake_home).mkdir(parents=True)
    (tmp_path / "dotfiles").mkdir()
    (config(fake_home) / "rules").symlink_to(tmp_path / "dotfiles")
    with pytest.raises(LoadoutError, match=r"23,\d+ tokens.*from instructions\.antigravity"):
        render_all(tmp_path)


def test_instruction_places_are_antigravitys_own_paths_in_any_letter_case() -> None:
    folder = Path("/home/config")
    spelled = {
        Path("/home/Config/agents.md"): folder / "AGENTS.md",
        folder / "rules/one.md": folder / "rules/one.md",
        folder / "Rules/two.md": folder / "rules/two.md",
    }
    others = [
        folder / name
        for name in ("scripts/AGENTS.md", "rules/sub/a.md", "rules/a.MD", "rules/a.txt")
    ]
    assert instruction_places([*spelled, *others], folder) == spelled


def test_another_harness_is_not_held_to_the_limits_in_a_folder_antigravity_links_to(
    tmp_path: Path, fake_home: Path
) -> None:
    source(tmp_path, {"one": 100}, "[claude]\nmodule-config = true\n")
    long = prose("long", FILE_BYTES + 1)
    write(tmp_path / "module-config/claude/rules/long.md", long)
    config(fake_home).mkdir(parents=True)
    (fake_home / ".claude/rules").mkdir(parents=True)
    (config(fake_home) / "rules").symlink_to(fake_home / ".claude/rules")
    copied = render_all(tmp_path)[fake_home / ".claude/rules/long.md"]
    assert isinstance(copied, Copied)
    assert copied.read_bytes().decode() == long


@pytest.mark.parametrize("folder", ["rules", "Rules"])
def test_an_explicit_rule_destination_gets_the_frontmatter_antigravity_needs(
    tmp_path: Path, fake_home: Path, folder: str
) -> None:
    register(tmp_path)
    write(tmp_path / "instructions/one.md", "One.\n")
    write(
        tmp_path / "loadout.toml",
        f'{SOURCE}[instructions.one]\norder = ["one"]\n'
        f'destinations = ["~/.gemini/config/{folder}/one.md"]\n',
    )
    assert rendered(tmp_path, fake_home) == {
        f"{folder}/one.md": f"---\ntrigger: always_on\n---\n\n{HEADER}\n\nOne.\n"
    }


def test_an_explicit_destination_past_the_limit_is_refused(tmp_path: Path) -> None:
    register(tmp_path)
    for name in ("one", "two"):
        write(tmp_path / f"instructions/{name}.md", prose(name, 15_000))
    write(
        tmp_path / "loadout.toml",
        f'{SOURCE}[instructions.style]\norder = ["one", "two"]\noutput = "out/style.md"\n'
        'destinations = ["~/.gemini/config/GEMINI.md"]\n',
    )
    with pytest.raises(
        LoadoutError, match=r"^instructions\.style: .*GEMINI\.md would be 30,\d+ bytes"
    ):
        render_all(tmp_path)


def test_a_copied_rule_is_measured_without_its_frontmatter(tmp_path: Path, fake_home: Path) -> None:
    source(tmp_path, {"one": 100})
    rule = tmp_path / "module-config/antigravity/rules/mine.md"
    front = "---\ntrigger: glob\nglobs: '*.py'\n---\n"
    write(rule, front + prose("mine", FILE_BYTES))
    assert len(rendered(tmp_path, fake_home)) == 2
    write(rule, front + prose("mine", FILE_BYTES + 1))
    with pytest.raises(LoadoutError, match=r"mine\.md would be 24,001 bytes"):
        render_all(tmp_path)


ALWAYS_ON = "---\ntrigger: always_on\n---\n"


def budgeted(root: Path, first: int, second: int, rule: int, trigger: str = ALWAYS_ON) -> Path:
    """A source whose three files Antigravity measures at exactly these sizes."""
    source(root, {"one": first - AROUND, "two": second - AROUND})
    write(root / "module-config/antigravity/rules/mine.md", trigger + prose("mine", rule))
    return root


def test_the_shared_budget_rounds_each_file_up_so_equal_totals_can_differ(
    tmp_path: Path, fake_home: Path
) -> None:
    assert len(rendered(budgeted(tmp_path, 20_001, 20_001, 19_998), fake_home)) == 3
    with pytest.raises(LoadoutError, match="20,001 tokens"):
        render_all(budgeted(tmp_path, 20_000, 20_001, 19_999))


def test_the_files_of_one_split_share_the_budget(tmp_path: Path) -> None:
    source(tmp_path, dict.fromkeys(("one", "two", "three"), 23_000))
    with pytest.raises(LoadoutError, match=r"rules/loadout-01\.md \(23,\d+ bytes"):
        render_all(tmp_path)


@pytest.mark.parametrize(
    "line",
    [
        "trigger : always_on",
        "trigger: 'always_on'",
        "trigger: always_on # note",
        '"trigger": always_on',
        "'trigger': always_on",
        '"\\u0074rigger": "always\\u005fon"',
        "  trigger: always_on",
        "\ttrigger: always_on",
        "{trigger: always_on}",
        '{"trigger": "always_on", description: Mine.}',
        "trigger: >-\n  always_on",
        "trigger: | # note\n  always_on",
        "trigger:\n  # note\n  always_on",
        "trigger: always_on\n  # note",
        "trigger: # note\n  always_on",
        "# see: *.md\ntrigger: always_on",
        "trigger: always_on\ntags: [a, b] # note\n  # note",
        "tags:\n- a\n- 'b c' # note\ntrigger: always_on",
        "trigger: always_on\nmeta:\n  # note\n  a: b\n  c:",
        "trigger: always_on\ntags: []",
        "trigger: always_on\ndescription: Use when: testing",
        "# note\ndescription: |\n  One.\n\n  Two.\n\ntrigger: always_on\n...",
    ],
)
@pytest.mark.parametrize("mark", ["", "\ufeff"])
def test_every_spelling_antigravity_loads_counts_toward_the_budget(
    tmp_path: Path, line: str, mark: str
) -> None:
    with pytest.raises(LoadoutError, match="tokens"):
        render_all(budgeted(tmp_path, 23_000, 23_000, 23_000, f"{mark}---\n{line}\n---\n"))


@pytest.mark.parametrize(
    "later",
    [
        "",
        "---\ntrigger: model_decision\ndescription: Later.\n---\n",
        "---\n# trigger: always_on\n---\n",
        "---\ntrigger: manual\nglobs: [a]\ndescription: Not always_on.\n---\n",
        "---\ntrigger: # always_on\n---\n",
        "---\nmeta:\n  trigger: always_on\n---\n",
        "---\ndescription: |\n  trigger: always_on\n---\n",
        '---\ndescription: "trigger: always_on"\n---\n',
        "---\ntrigger: ALWAYS_ON\n---\n",
        "---\ntrigger: always_on\ntrigger: manual\n---\n",
        "---\ntrigger: always_on\ndescription: a\ndescription: b\n---\n",
        '---\ntrigger: "always_on # note"\n---\n',
    ],
)
def test_a_rule_antigravity_does_not_always_load_is_outside_the_shared_budget(
    tmp_path: Path, fake_home: Path, later: str
) -> None:
    root = budgeted(tmp_path, 23_000, 23_000, 23_000, later)
    for name, text in rendered(root, fake_home).items():
        write(config(fake_home) / name, text)
    assert len(files(fake_home)) == 3
    assert limit_notes(root) == []


def test_a_rule_whose_extension_antigravity_does_not_read_counts_nowhere(
    tmp_path: Path, fake_home: Path
) -> None:
    root = budgeted(tmp_path, 23_000, 23_000, 100)
    write(root / "module-config/antigravity/rules/inert.MD", ALWAYS_ON + prose("i", 30_000))
    for name, text in rendered(root, fake_home).items():
        write(config(fake_home) / name, text)
    write(config(fake_home) / "rules/foreign.Md", ALWAYS_ON + prose("f", 30_000))
    assert "rules/inert.MD" in files(fake_home)
    assert limit_notes(root) == []


@pytest.mark.parametrize("beside", ["", "[antigravity]\nmodule-config = true\n"])
@pytest.mark.parametrize("name", ["one.MD", "one.txt", "sub/one.md"])
def test_an_explicit_rule_antigravity_never_loads_is_written_as_named_and_reported(
    tmp_path: Path, fake_home: Path, name: str, beside: str
) -> None:
    register(tmp_path)
    write(tmp_path / "instructions/one.md", "One.\n")
    write(
        tmp_path / "loadout.toml",
        f"{SOURCE}{beside}[instructions.mine]\norder = ['one']\n"
        f"destinations = ['~/.gemini/config/rules/{name}']\n",
    )
    assert rendered(tmp_path, fake_home) == {f"rules/{name}": f"{HEADER}\n\nOne.\n"}
    (note,) = limit_notes(tmp_path)
    assert f"instructions.mine writes {config(fake_home) / 'rules' / name}, which" in note


@pytest.mark.parametrize(
    "unsure",
    [
        "trigger: &a always_on",
        "trigger: !!str always_on",
        "x: &a always_on\ntrigger: *a",
        "? trigger\n: always_on",
        "base: &b\n  trigger: always_on\n<<: *b",
        "trigger: |2\n  always_on",
        "globs:\n- a\ntrigger: always_on",
        "trigger: always_on\nglobs: ['*.ts']",
        "trigger: always_on\ndescription:\n  a: b",
        "trigger: always_on\ndescription: @foo",
        "trigger: always_on\ndescription: 'it's'",
        'trigger: always_on\ndescription: "\\UFFFFFFFF"',
        "&a trigger: always_on",
        "trigger: always_on\ndescription: a\n\tb",
        "trigger: always_on\ntags:\n\t- a",
        "trigger: always_on\ntags: [a, b]\n  c: d",
        "trigger: always_on\nowners:\n  - @team",
        "trigger: always_on\ntags:\n  - a: b: c",
        "trigger: always_on\ntags: [a,, b]",
        "trigger: always_on\nmeta:\n  a: @b",
        "trigger: always_on\nmeta:\n    a: b\n  c: d",
        "{trigger: always_on} # note",
        '{description: "one, trigger: always_on, two"}',
    ],
)
def test_a_trigger_that_cannot_be_read_for_certain_is_reported_not_refused(
    tmp_path: Path, fake_home: Path, unsure: str
) -> None:
    root = budgeted(tmp_path, 23_000, 23_000, 23_000, f"---\n{unsure}\n---\n")
    for name, text in rendered(root, fake_home).items():
        write(config(fake_home) / name, text)
    (note,) = limit_notes(root)
    rule = config(fake_home) / "rules/mine.md"
    assert f"counting {rule}, whose frontmatter loadout cannot read for certain" in note


@pytest.mark.integration
def test_sync_writes_repeats_and_shrinks_back_to_one_file(tmp_path: Path, fake_home: Path) -> None:
    root = source(tmp_path / "source", dict.fromkeys(("one", "two", "three"), 15_000))
    foreign = write(config(fake_home) / "rules/mine.md", "---\ntrigger: always_on\n---\nMine.\n")
    assert sync(root) == 0
    split = ["AGENTS.md", "GEMINI.md", "rules/loadout-01.md", "rules/mine.md"]
    assert files(fake_home) == split
    assert check(root) == 0
    before = {name: (config(fake_home) / name).stat().st_mtime_ns for name in split}
    assert sync(root) == 0
    assert {name: (config(fake_home) / name).stat().st_mtime_ns for name in split} == before

    source(root, {"one": 15_000})
    assert check(root) == 1
    assert sync(root) == 0
    assert files(fake_home) == ["AGENTS.md", "rules/mine.md"]
    assert foreign.read_text().endswith("Mine.\n")
    assert check(root) == 0


@pytest.mark.integration
def test_sync_refuses_an_edited_overflow_file_whether_it_stays_or_goes(
    tmp_path: Path, fake_home: Path
) -> None:
    root = source(tmp_path / "source", {"one": 15_000, "two": 15_000})
    assert sync(root) == 0
    second = config(fake_home) / "GEMINI.md"
    edited = write(second, second.read_text() + "My note.\n").read_text()
    assert check(root) == 1
    assert sync(root) == 1
    assert second.read_text() == edited
    source(root, {"one": 15_000})
    assert sync(root) == 1
    assert second.read_text() == edited


@pytest.mark.integration
def test_sync_refuses_to_overflow_into_a_file_it_did_not_write(
    tmp_path: Path, fake_home: Path
) -> None:
    root = source(tmp_path / "source", {"one": 15_000, "two": 15_000})
    write(config(fake_home) / "GEMINI.md", "Mine.\n")
    assert sync(root) == 1
    assert files(fake_home) == ["GEMINI.md"]
    assert (config(fake_home) / "GEMINI.md").read_text() == "Mine.\n"


@pytest.mark.integration
def test_a_refused_global_document_leaves_the_file_on_disk(tmp_path: Path, fake_home: Path) -> None:
    root = source(tmp_path / "source", {"one": 1_000})
    assert sync(root) == 0
    before = (config(fake_home) / "AGENTS.md").read_bytes()
    source(root, {"one": FILE_BYTES})
    assert sync(root) == 3
    assert files(fake_home) == ["AGENTS.md"]
    assert (config(fake_home) / "AGENTS.md").read_bytes() == before


@pytest.mark.integration
@pytest.mark.parametrize("beside", ["rules/mine.md", "../GEMINI.md"])
def test_files_loadout_did_not_write_are_reported_when_they_exhaust_the_budget(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str], beside: str
) -> None:
    root = source(tmp_path / "source", {"one": 20_000, "two": 20_000})
    assert sync(root) == 0
    assert "tokens" not in capsys.readouterr().out
    mine = write(config(fake_home) / beside, ALWAYS_ON + prose("mine", 22_000))
    for command in (sync, check):
        assert command(root) == 0
        assert re.search(rf"tokens as.*{mine.name} \(22,", capsys.readouterr().out)


def limit_notes(root: Path) -> list[str]:
    return [n.message for n in collect_notices(root) if n.render().startswith("antigravity.instr")]


@pytest.mark.parametrize("slice_name", ["instructions", "module-config"])
def test_a_long_rule_loadout_did_not_write_is_reported(
    tmp_path: Path, fake_home: Path, slice_name: str
) -> None:
    source(tmp_path, {"one": 100})
    if slice_name == "module-config":
        write(tmp_path / "module-config/antigravity/rules/own.md", ALWAYS_ON)
        write(tmp_path / "loadout.toml", f"{SOURCE}[antigravity]\nmodule-config = true\n")
    assert limit_notes(tmp_path) == []
    mine = write(config(fake_home) / "rules/mine.md", ALWAYS_ON + prose("mine", FILE_BYTES + 1))
    (note,) = limit_notes(tmp_path)
    assert note.startswith(f"{mine} is 24,001 bytes")


def test_a_source_without_antigravity_reports_nothing_about_its_files(
    tmp_path: Path, fake_home: Path
) -> None:
    source(tmp_path, {"one": 100})
    write(tmp_path / "loadout.toml", f'{SOURCE}[codex]\ninstructions = ["one"]\n')
    write(config(fake_home) / "rules/mine.md", ALWAYS_ON + prose("mine", FILE_BYTES + 1))
    assert limit_notes(tmp_path) == []


def test_a_linked_copy_counts_once_and_a_pipe_is_not_read(tmp_path: Path, fake_home: Path) -> None:
    source(tmp_path, {"one": 100})
    first = write(config(fake_home) / "AGENTS.md", prose("first", 24_000))
    (first.with_name("GEMINI.md")).symlink_to(first)
    write(config(fake_home) / "rules/mine.md", ALWAYS_ON + prose("mine", 24_000))
    os.mkfifo(config(fake_home) / "rules/pipe.md")
    assert limit_notes(tmp_path) == []


def project(root: Path, harnesses: str, size: int) -> Path:
    write(root / "loadout/config.toml", f'harnesses = [{harnesses}]\ninstructions = ["main"]\n')
    write(root / "loadout/instructions/main.md", prose("main", size))
    return root


def test_a_shared_project_document_is_refused_only_with_antigravity(tmp_path: Path) -> None:
    fits, over = FILE_BYTES - AROUND, FILE_BYTES - AROUND + 1
    both = '"antigravity", "codex"'
    assert len(str(render_all(project(tmp_path, both, fits))[tmp_path / "AGENTS.md"])) == 24_000
    with pytest.raises(LoadoutError, match=r"AGENTS\.md would be 24,001 bytes.*harnesses"):
        render_all(project(tmp_path, both, over))
    codex = render_all(project(tmp_path, '"codex"', over))[tmp_path / "AGENTS.md"]
    assert len(str(codex)) == 24_001


@pytest.mark.integration
def test_a_refused_project_document_leaves_the_file_on_disk(tmp_path: Path) -> None:
    root = project(tmp_path, '"antigravity", "codex"', FILE_BYTES)
    existing = write(root / "AGENTS.md", "Before.\n")
    assert sync(root) == 3
    assert existing.read_text() == "Before.\n"


def test_a_stealth_document_past_the_limit_is_refused(tmp_path: Path) -> None:
    stealth = tmp_path / "stealth"
    write(stealth / "instructions/long.md", prose("long", FILE_BYTES))
    write(
        stealth / "loadout.toml",
        f'[stealth]\ntargets = ["~/work/*"]\n{SOURCE}[antigravity]\ninstructions = ["long"]\n',
    )
    manifest = load_stealth_manifest(stealth)
    with pytest.raises(LoadoutError, match=r"stealth mine: .*\.agents/AGENTS\.md would be"):
        render_stealth(manifest, "mine", tmp_path / "target", NO_FACTS)


def test_personal_sources_render_until_one_no_longer_fits(tmp_path: Path) -> None:
    matched = []
    for name, size in (("alpha", 13_000), ("beta", 13_000), ("gamma", 1_000)):
        folder = tmp_path / name
        write(folder / "instructions/part.md", prose(name, size))
        lists = "".join(f'[{h}]\ninstructions = ["part"]\n' for h in ("antigravity", "pi"))
        write(folder / "loadout.toml", f'[stealth]\ntargets = ["~/work/*"]\n{SOURCE}{lists}')
        matched.append(PersonalSource(name, load_stealth_manifest(folder), "matched"))
    parts = personal_parts(PersonalTier(sources=tuple(matched)), ("antigravity", "pi"))
    assert [part.source for part in parts.instructions["antigravity"]] == ["alpha", "gamma"]
    assert [part.source for part in parts.instructions["pi"]] == ["alpha", "beta", "gamma"]
    (refusal,) = parts.refusals
    assert refusal.startswith("refused: stealth beta: .agents/AGENTS.md would be 26,")
    assert "with those of alpha" in refusal


def init_plan(home: Path, *others: str) -> MigrationPlan:
    write(config(home) / "skills/probe/SKILL.md", "---\nname: probe\ndescription: P.\n---\n")
    plan = validate_plan(
        plan_migration(discover(home, scope="global", harnesses=("antigravity", *others)))
    )
    assert plan.complete, plan.issues
    return plan


def left_in_place(plan: MigrationPlan, home: Path) -> set[str]:
    """The instruction files init keeps where they are, each of which it must mention."""
    left = {
        entry.path.relative_to(config(home)).as_posix()
        for entry in plan.originals
        if entry.action == "retain" and entry.path.suffix == ".md"
    }
    noted = {name for name in left if any(f"{name}: not adopted" in note for note in plan.notes)}
    assert noted == left
    return left


def adopted(plan: MigrationPlan) -> set[str]:
    root = plan.inventory.source_root
    paths = {write.path.relative_to(root).as_posix() for write in plan.source_writes}
    return {path for path in paths if path.startswith(("instructions/", "module-config/"))}


def test_global_init_leaves_what_antigravity_would_cut(fake_home: Path) -> None:
    write(config(fake_home) / "AGENTS.md", prose("native", FILE_BYTES - 40))
    write(config(fake_home) / "GEMINI.md", "Second.\n")
    write(config(fake_home) / "rules/long.md", ALWAYS_ON + prose("long", FILE_BYTES + 1))
    write(config(fake_home) / "rules/short.md", ALWAYS_ON + "Short.\n")
    for number in range(3):
        write(config(fake_home) / f"scripts/{number}/AGENTS.md", prose("tool", 23_000))
    plan = init_plan(fake_home)
    assert left_in_place(plan, fake_home) == {"AGENTS.md", "GEMINI.md", "rules/long.md"}
    assert f"{config(fake_home) / 'AGENTS.md'}: not adopted, since it would be 24,1" in "".join(
        plan.notes
    )
    assert adopted(plan) == {
        "module-config/antigravity/rules/short.md",
        *(f"module-config/antigravity/scripts/{number}/AGENTS.md" for number in range(3)),
    }


@pytest.mark.parametrize(("link", "to"), [("GEMINI.md", "AGENTS.md"), ("AGENTS.md", "GEMINI.md")])
def test_global_init_adopts_a_file_with_two_names_once(fake_home: Path, link: str, to: str) -> None:
    write(config(fake_home) / to, "Mine.\n")
    (config(fake_home) / link).symlink_to(to)
    plan = init_plan(fake_home)
    assert left_in_place(plan, fake_home) == {"GEMINI.md"}
    (note,) = [note for note in plan.notes if "GEMINI.md: not adopted" in note]
    assert note.endswith(
        "it is the same file as " + str(config(fake_home) / "AGENTS.md; delete it")
    )
    assert adopted(plan) == {"instructions/antigravity.md"}


def test_global_init_keeps_the_only_copy_of_a_long_file_with_two_names(fake_home: Path) -> None:
    write(config(fake_home) / "GEMINI.md", prose("mine", FILE_BYTES))
    (config(fake_home) / "AGENTS.md").symlink_to("GEMINI.md")
    plan = init_plan(fake_home)
    assert left_in_place(plan, fake_home) == {"AGENTS.md", "GEMINI.md"}
    (note,) = [note for note in plan.notes if "GEMINI.md: not adopted" in note]
    assert note.endswith("delete it once its text is in instructions/")


@pytest.mark.parametrize("own", [".claude/rules", ".gemini/config/rules"])
def test_global_init_holds_only_antigravity_to_its_limits_in_a_shared_folder(
    fake_home: Path, own: str
) -> None:
    folders = {".claude/rules", ".gemini/config/rules"}
    (other,) = folders - {own}
    for name, size in (("long", FILE_BYTES + 1), ("one", 16_000), ("two", 16_000)):
        write(fake_home / own / f"{name}.md", ALWAYS_ON + prose(name, size))
    (fake_home / other).parent.mkdir(parents=True, exist_ok=True)
    (fake_home / other).symlink_to(fake_home / own)
    plan = init_plan(fake_home, "claude")
    assert adopted(plan) == {
        *(f"module-config/claude/rules/{name}.md" for name in ("long", "one", "two")),
        *(f"module-config/antigravity/rules/{name}.md" for name in ("one", "two")),
    }
    kept = {entry.path for entry in plan.originals if entry.action == "retain"}
    assert fake_home / ".claude/rules/long.md" not in kept


def test_global_init_leaves_the_rules_that_exhaust_the_budget_together(fake_home: Path) -> None:
    write(config(fake_home) / "AGENTS.md", prose("native", 22_000))
    for name in ("one", "two"):
        write(config(fake_home) / f"rules/{name}.md", ALWAYS_ON + prose(name, 22_000))
    plan = init_plan(fake_home)
    assert left_in_place(plan, fake_home) == {"rules/one.md", "rules/two.md"}
    assert adopted(plan) == {"instructions/antigravity.md"}


def test_project_init_names_the_project_when_its_document_is_too_long(tmp_path: Path) -> None:
    write(tmp_path / "AGENTS.md", prose("native", FILE_BYTES))
    plan = validate_plan(
        plan_migration(discover(tmp_path, scope="project", harnesses=("antigravity", "codex")))
    )
    (issue,) = plan.issues
    assert issue.code == "source-refused"
    assert f" {tmp_path / 'AGENTS.md'} would be 24," in issue.message
    assert f"{tmp_path / 'loadout/config.toml'}, or `--harness`" in issue.message


def test_a_refusal_names_the_original_of_each_scratch_copy() -> None:
    originals = {"/tmp/s/1": Path("/home/a"), "/tmp/s/12": Path("/home/b.json")}
    message = "/tmp/s/12 and /tmp/s/1/rules/x.md"
    assert _naming(originals, message) == "/home/b.json and /home/a/rules/x.md"
