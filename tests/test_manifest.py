from __future__ import annotations

from pathlib import Path, PurePosixPath

import pytest

from loadout.destinations import resolve_destination
from loadout.errors import LoadoutError
from loadout.manifest import load_manifest

MINIMAL = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
output       = "claude/CLAUDE.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude", "web-fetching"]
"""


def write_manifest(tmp_path: Path, body: str) -> Path:
    (tmp_path / "instructions").mkdir(parents=True, exist_ok=True)
    path = tmp_path / "loadout.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_parses_sources_and_targets(tmp_path: Path) -> None:
    manifest = load_manifest(write_manifest(tmp_path, MINIMAL))
    assert len(manifest.sources) == 1
    assert manifest.sources[0].name == "ac"
    assert len(manifest.targets) == 1
    target = manifest.targets[0]
    assert target.path == PurePosixPath("claude/CLAUDE.md")
    assert target.fragments == ("intro-claude", "web-fetching")
    assert target.destinations == (PurePosixPath("~/.claude/CLAUDE.md"),)
    assert target.profile is None


def test_profile_is_read(tmp_path: Path) -> None:
    body = (
        MINIMAL
        + """
[instructions.claude-autonomous]
output       = "claude/CLAUDE.autonomous.md"
destinations = ["~/.claude/CLAUDE.md"]
profile      = "autonomous"
order        = ["intro-claude"]
"""
    )
    manifest = load_manifest(write_manifest(tmp_path, body))
    profiles = sorted(t.profile or "default" for t in manifest.targets)
    assert profiles == ["autonomous", "default"]


def test_missing_manifest_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(tmp_path / "loadout.toml")
    assert "loadout.toml" in str(excinfo.value)


def test_malformed_toml_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(LoadoutError):
        load_manifest(write_manifest(tmp_path, "this is not = = toml"))


def test_empty_string_destination_is_an_error(tmp_path: Path) -> None:
    body = MINIMAL.replace('destinations = ["~/.claude/CLAUDE.md"]', 'destinations = [""]')
    with pytest.raises(LoadoutError, match="destination"):
        load_manifest(write_manifest(tmp_path, body))


def test_destination_with_dotdot_is_an_error(tmp_path: Path) -> None:
    """A destination is a template, so `..` is caught where it resolves, not where it
    parses — `load_manifest` alone accepts it and `resolve_destination` refuses it."""
    body = MINIMAL.replace(
        'destinations = ["~/.claude/CLAUDE.md"]', 'destinations = ["~/../etc/passwd"]'
    )
    manifest = load_manifest(write_manifest(tmp_path, body))
    template = str(manifest.targets[0].destinations[0])
    with pytest.raises(LoadoutError, match=r"\.\."):
        resolve_destination(template, "instructions.claude")


def test_absolute_destination_is_allowed(tmp_path: Path) -> None:
    """Unlike output, a destination is legitimately absolute after ~ expansion —
    only emptiness and '..' are rejected, never the leading slash."""
    body = MINIMAL.replace(
        'destinations = ["~/.claude/CLAUDE.md"]', 'destinations = ["/etc/claude/CLAUDE.md"]'
    )
    manifest = load_manifest(write_manifest(tmp_path, body))
    assert manifest.targets[0].destinations == (PurePosixPath("/etc/claude/CLAUDE.md"),)


def test_target_without_order_is_an_error(tmp_path: Path) -> None:
    body = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
output       = "claude/CLAUDE.md"
destinations = ["~/.claude/CLAUDE.md"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "order" in str(excinfo.value)


def test_target_without_output_but_with_destinations_parses(tmp_path: Path) -> None:
    body = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    manifest = load_manifest(write_manifest(tmp_path, body))
    target = manifest.targets[0]
    assert target.path is None
    assert target.destinations == (PurePosixPath("~/.claude/CLAUDE.md"),)


def test_target_without_output_or_destinations_is_an_error(tmp_path: Path) -> None:
    body = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
order = ["intro-claude"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "instructions.claude" in str(excinfo.value)


def test_no_sources_is_an_error(tmp_path: Path) -> None:
    body = """
[instructions.claude]
output       = "claude/CLAUDE.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "source" in str(excinfo.value)


def test_source_as_a_plain_array_is_a_loadout_error_not_a_crash(tmp_path: Path) -> None:
    body = """
source = ["a", "b"]

[instructions.claude]
output       = "claude/CLAUDE.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    with pytest.raises(LoadoutError):
        load_manifest(write_manifest(tmp_path, body))


def test_absolute_output_is_an_error(tmp_path: Path) -> None:
    body = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
output       = "/tmp/x.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "output" in str(excinfo.value)


def test_empty_output_is_an_error(tmp_path: Path) -> None:
    body = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
output       = ""
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "output" in str(excinfo.value)


def test_output_escaping_the_root_is_an_error(tmp_path: Path) -> None:
    body = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
output       = "../escaped.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "output" in str(excinfo.value)


def test_zero_instruction_targets_is_an_error(tmp_path: Path) -> None:
    # "instruction" (singular) is a typo for "instructions" — it must not
    # silently parse as a manifest with zero targets.
    body = """
[[source]]
name = "ac"
path = "."

[instruction.claude]
output       = "claude/CLAUDE.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "target" in str(excinfo.value)


def test_instructions_not_a_table_names_the_manifest_path(tmp_path: Path) -> None:
    body = """
instructions = "oops"

[[source]]
name = "ac"
path = "."
"""
    manifest_toml = write_manifest(tmp_path, body)
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(manifest_toml)
    assert str(manifest_toml) in str(excinfo.value)
    assert "[instructions] must be a table" in str(excinfo.value)


def test_permissions_not_a_table_names_the_manifest_path(tmp_path: Path) -> None:
    body = """
permissions = "oops"

[[source]]
name = "ac"
path = "."

[instructions.claude]
output       = "claude/CLAUDE.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]
"""
    manifest_toml = write_manifest(tmp_path, body)
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(manifest_toml)
    assert str(manifest_toml) in str(excinfo.value)
    assert "[permissions] must be a table" in str(excinfo.value)


def test_two_targets_sharing_an_output_is_an_error(tmp_path: Path) -> None:
    body = """
[[source]]
name = "ac"
path = "."

[instructions.claude]
output       = "claude/CLAUDE.md"
destinations = ["~/.claude/CLAUDE.md"]
order        = ["intro-claude"]

[instructions.other]
output       = "claude/CLAUDE.md"
destinations = ["~/.other/CLAUDE.md"]
order        = ["intro-claude"]
"""
    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(write_manifest(tmp_path, body))
    assert "claude/CLAUDE.md" in str(excinfo.value)


def test_permission_target_profile_is_parsed(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
        [[source]]
        name = "s"
        path = "."

        [permissions.claude]
        output  = "claude/settings.json"
        render  = "claude"
        profile = "autonomous"
        """,
    )
    target = load_manifest(manifest).permissions[0]
    assert target.profile == "autonomous"


def test_permission_target_profile_defaults_to_none(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
        [[source]]
        name = "s"
        path = "."

        [permissions.claude]
        output = "claude/settings.json"
        render = "claude"
        """,
    )
    assert load_manifest(manifest).permissions[0].profile is None


def test_permission_target_profile_must_be_a_string(tmp_path: Path) -> None:
    manifest = write_manifest(
        tmp_path,
        """
        [[source]]
        name = "s"
        path = "."

        [permissions.claude]
        output  = "claude/settings.json"
        render  = "claude"
        profile = 3
        """,
    )
    with pytest.raises(LoadoutError, match="profile must be a string"):
        load_manifest(manifest)


SYNC_MANIFEST = '[[source]]\nname = "s"\npath = "."\n\n[claude]\n'


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('[sync]\nmodel_changes = "keep"\n', "model_changes must be one of restore, adopt, refuse"),
        ('[sync]\nmodels = "restore"\n', "[sync] has unknown key(s) models"),
        ('[[sync]]\nmodel_changes = "restore"\n', "[sync] must be a table"),
    ],
)
def test_a_bad_sync_table_is_refused(tmp_path: Path, table: str, message: str) -> None:
    path = write_manifest(tmp_path, SYNC_MANIFEST + "\n" + table)

    with pytest.raises(LoadoutError) as excinfo:
        load_manifest(path)

    assert message in str(excinfo.value)


def test_the_sync_table_sets_the_model_change_policy(tmp_path: Path) -> None:
    adopting = write_manifest(tmp_path / "a", SYNC_MANIFEST + '\n[sync]\nmodel_changes = "adopt"\n')
    absent = write_manifest(tmp_path / "b", SYNC_MANIFEST)

    assert load_manifest(adopting).model_change_policy == "adopt"
    assert load_manifest(absent).model_change_policy == "restore"
