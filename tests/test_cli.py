from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import loadout
from loadout.errors import LoadoutError
from registration import register

pytestmark = pytest.mark.integration


def _init_repo(root: Path) -> None:
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for key, value in (("user.name", "Fixture"), ("user.email", "fixture@example.invalid")):
        subprocess.run(["git", "-C", str(root), "config", key, value], check=True)


def _write_machine_config(xdg_home: Path, source: Path, profile: str | None = None) -> Path:
    config_path = xdg_home / "loadout" / "config.toml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f'source = "{source}"']
    if profile is not None:
        lines.append(f'profile = "{profile}"')
    config_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return config_path


def test_version_is_exposed() -> None:
    assert isinstance(loadout.__version__, str)
    assert loadout.__version__


def test_version_flag_prints_the_package_version(capsys) -> None:
    with pytest.raises(SystemExit) as exit_info:
        loadout.main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"loadout {loadout.__version__}"


def test_no_args_prints_usage_and_returns_2(capsys) -> None:
    assert loadout.main([]) == 2
    assert "usage" in capsys.readouterr().err.lower()


def _global_skill_root(tmp_path: Path, monkeypatch, *, sources: tuple[str, ...] = ("main",)):
    root = tmp_path / "global"
    root.mkdir()
    blocks: list[str] = []
    for name in sources:
        source = root / name
        source.mkdir()
        (source / "permissions.toml").write_text("[shell]\n", encoding="utf-8")
        blocks.append(f'[[source]]\nname = "{name}"\npath = "{name}"')
    (root / "loadout.toml").write_text(
        "\n\n".join([*blocks, "[claude]", "[codex]"]) + "\n",
        encoding="utf-8",
    )
    xdg = tmp_path / "xdg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    _write_machine_config(xdg, root)
    return root


def test_skill_without_a_subcommand_is_a_usage_error(capsys) -> None:
    assert loadout.main(["integrate", "skill"]) == 2
    assert "usage" in capsys.readouterr().err.lower()


def test_skill_install_vendors_into_the_global_source_and_syncs(
    tmp_path: Path, monkeypatch, fake_home: Path, capsys
) -> None:
    root = _global_skill_root(tmp_path, monkeypatch)
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 0
    out = capsys.readouterr().out
    assert str(root / "main" / "skills" / "loadout") in out
    assert "claude, codex" in out
    assert (root / "main" / "skills" / "loadout" / "SKILL.md").is_file()
    assert (fake_home / ".claude" / "skills" / "loadout" / "SKILL.md").is_file()
    assert (fake_home / ".codex" / "skills" / "loadout" / "SKILL.md").is_file()


def test_skill_install_over_an_edited_output_stops_its_sync_with_exit_1(
    tmp_path: Path, monkeypatch, fake_home: Path, capsys
) -> None:
    """Review 4, batch 3.6: the README gave this exit 3, which is uninstall's."""
    _global_skill_root(tmp_path, monkeypatch)
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 0
    output = fake_home / ".claude" / "skills" / "loadout" / "SKILL.md"
    output.write_text("my edit\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 1

    assert "was modified outside loadout" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "my edit\n"


def test_skill_uninstall_refused_over_an_edited_output_is_a_source_error(
    tmp_path: Path, monkeypatch, fake_home: Path, capsys
) -> None:
    """Review 2.10: a LoadoutError exits 3 here as everywhere else."""
    _global_skill_root(tmp_path, monkeypatch)
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 0
    output = fake_home / ".claude" / "skills" / "loadout" / "SKILL.md"
    output.write_text("my edit\n", encoding="utf-8")
    capsys.readouterr()

    assert loadout.main(["integrate", "skill", "uninstall", "--yes"]) == 3

    assert "was modified outside loadout" in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "my edit\n"


def test_skill_status_reports_the_source_copy_and_configured_agents(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _global_skill_root(tmp_path, monkeypatch)
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 0
    capsys.readouterr()
    assert loadout.main(["integrate", "skill", "status"]) == 0
    out = capsys.readouterr().out
    assert "installed" in out
    assert "claude, codex" in out


def test_skill_install_asks_before_writing_the_named_source(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = _global_skill_root(tmp_path, monkeypatch)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    assert loadout.main(["integrate", "skill", "install"]) == 0
    out = capsys.readouterr().out
    assert str(root / "main" / "skills" / "loadout") in out
    assert "declined" in out
    assert not (root / "main" / "skills" / "loadout").exists()


def test_skill_install_requires_yes_without_interactive_input(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    _global_skill_root(tmp_path, monkeypatch)

    def no_input(prompt: str) -> str:
        raise EOFError

    monkeypatch.setattr("builtins.input", no_input)
    assert loadout.main(["integrate", "skill", "install"]) == 2
    assert "--yes" in capsys.readouterr().err


def test_skill_install_requires_source_when_the_manifest_has_several(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = _global_skill_root(tmp_path, monkeypatch, sources=("one", "two"))
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 3
    assert "--source" in capsys.readouterr().err
    assert loadout.main(["integrate", "skill", "install", "--source", "two", "--yes"]) == 0
    assert (root / "two" / "skills" / "loadout" / "SKILL.md").is_file()


def test_skill_install_with_no_configured_agents_does_not_choose_or_change_a_source(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = _global_skill_root(tmp_path, monkeypatch, sources=("one", "two"))
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            "[claude]\n\n[codex]\n",
            "[claude]\nskills = false\n\n[codex]\nskills = false\n",
        ),
        encoding="utf-8",
    )
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 0
    assert "no configured harness" in capsys.readouterr().out
    assert not (root / "one" / "skills" / "loadout").exists()
    assert not (root / "two" / "skills" / "loadout").exists()


def test_skill_install_conflict_is_reported_without_overwriting_or_syncing(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    root = _global_skill_root(tmp_path, monkeypatch)
    skill = root / "main" / "skills" / "loadout"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("mine\n", encoding="utf-8")
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 1
    captured = capsys.readouterr()
    assert "not owned" in captured.err
    assert "wrote " not in captured.out
    assert (skill / "SKILL.md").read_text(encoding="utf-8") == "mine\n"


def test_skill_uninstall_removes_source_and_synced_outputs(
    tmp_path: Path, monkeypatch, fake_home: Path, capsys
) -> None:
    root = _global_skill_root(tmp_path, monkeypatch)
    assert loadout.main(["integrate", "skill", "install", "--yes"]) == 0
    capsys.readouterr()
    assert loadout.main(["integrate", "skill", "uninstall", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "uninstalled" in out
    assert not (root / "main" / "skills" / "loadout").exists()
    assert not (fake_home / ".claude" / "skills" / "loadout" / "SKILL.md").exists()


def test_sync_writes_files_and_returns_0(root: Path, capsys) -> None:
    register(root)
    assert loadout.main(["sync", "--root", str(root), "--force"]) == 0
    assert (root / "out" / "shared.md").is_file()
    assert "shared.md" in capsys.readouterr().out


def test_sync_default_profile_omits_the_variant_target(root: Path, fake_home: Path) -> None:
    register(root)
    assert loadout.main(["sync", "--root", str(root), "--force"]) == 0
    assert (root / "out" / "primary.md").is_file()
    written = (fake_home / ".harness-a" / "PRIMARY.md").read_text(encoding="utf-8")
    assert "The default variant." in written


def test_sync_profile_variant_selects_the_variant_target(root: Path, fake_home: Path) -> None:
    register(root)
    assert loadout.main(["sync", "--root", str(root), "--profile", "variant", "--force"]) == 0
    written = (fake_home / ".harness-a" / "PRIMARY.md").read_text(encoding="utf-8")
    assert "The variant." in written
    # instructions.primary declares profile = "default", so it is mutually exclusive
    # with instructions.primary-variant — both name ~/.harness-a/PRIMARY.md, and only
    # one of them may be selected at a time.
    assert not (root / "out" / "primary.md").is_file()
    # The real-world case profile filtering exists for: on a machine running a
    # non-default profile, every target that does NOT declare one must still render
    # and must never disappear when the active profile changes.
    unprofiled_outputs = (
        "out/shared.md",
        "perm/claude.json",
        "perm/claude-mcp.json",
        "perm/codex.rules",
        "perm/codex-mcp.toml",
        "perm/opencode.json",
        "perm/pi.json",
    )
    for output in unprofiled_outputs:
        assert (root / output).is_file(), output
    assert (fake_home / ".claude" / "settings.json").is_file()


def test_check_returns_0_when_clean(root: Path) -> None:
    register(root)
    loadout.main(["sync", "--root", str(root), "--force"])
    assert loadout.main(["check", "--root", str(root)]) == 0


def test_check_returns_1_and_diffs_on_drift(root: Path, capsys) -> None:
    register(root)
    loadout.main(["sync", "--root", str(root), "--force"])
    (root / "out" / "shared.md").write_text("tampered\n")
    assert loadout.main(["check", "--root", str(root)]) == 1
    err = capsys.readouterr().err
    assert "DRIFT" in err
    assert "tampered" in err


def test_check_drift_depends_on_the_active_profile(root: Path, capsys) -> None:
    """Syncing under 'default' leaves the shared destination holding the default
    document, so check is clean under 'default' and reports drift under 'variant',
    which expects the other document at that same path."""
    register(root)
    assert loadout.main(["sync", "--root", str(root), "--force"]) == 0
    assert loadout.main(["check", "--root", str(root)]) == 0
    capsys.readouterr()
    assert loadout.main(["check", "--root", str(root), "--profile", "variant"]) == 1
    err = capsys.readouterr().err
    assert "DRIFT" in err
    assert "PRIMARY.md" in err


def test_missing_manifest_returns_3(tmp_path: Path, capsys) -> None:
    assert loadout.main(["sync", "--root", str(tmp_path)]) == 3
    assert "manifest" in capsys.readouterr().err


def test_missing_fragment_file_returns_3(root: Path, capsys) -> None:
    register(root)
    (root / "instructions" / "shared.md").unlink()
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert "shared" in capsys.readouterr().err


def test_unexpected_exception_returns_4_with_traceback(root: Path, monkeypatch, capsys) -> None:
    def boom(_root: Path, *, profile: str, force: bool) -> int:
        raise ValueError("kaboom")

    monkeypatch.setattr(loadout.kit_fanout, "cmd_sync", boom)
    assert loadout.main(["sync", "--root", str(root)]) == 4
    err = capsys.readouterr().err
    assert "Traceback (most recent call last)" in err
    assert "ValueError: kaboom" in err


def test_loadout_error_still_returns_3(root: Path, monkeypatch, capsys) -> None:
    def fail(_root: Path, *, profile: str, force: bool) -> int:
        raise LoadoutError("deliberate failure")

    monkeypatch.setattr(loadout.kit_fanout, "cmd_sync", fail)
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert "deliberate failure" in capsys.readouterr().err


def test_explain_is_not_a_command(root: Path, capsys) -> None:
    """Removed for 1.0: it resolved one slice of nine and nothing after `init global`."""
    assert loadout.main(["explain", "shared", "--root", str(root)]) == 2
    assert "invalid choice: 'explain'" in capsys.readouterr().err


def test_harness_is_not_a_command(root: Path, capsys) -> None:
    """Removed for 1.0: adding a harness is a `harnesses` list edit plus `sync`."""
    assert loadout.main(["harness", "add", "pi", "--root", str(root)]) == 2
    assert "invalid choice: 'harness'" in capsys.readouterr().err


def test_sync_with_unknown_fragment_returns_3(root: Path, capsys) -> None:
    register(root)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace('"intro"', '"no-such-fragment"'),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert "no-such-fragment" in capsys.readouterr().err


def test_sync_with_ambiguous_fragment_returns_3(root: Path, capsys) -> None:
    register(root)
    second = root / "second" / "instructions"
    second.mkdir(parents=True)
    (second / "shared.md").write_text("duplicate\n", encoding="utf-8")
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            '[[source]]\nname = "test"\npath = "."',
            '[[source]]\nname = "test"\npath = "."\n\n[[source]]\nname = "second"\npath = "second"',
        ),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    err = capsys.readouterr().err
    assert "test/shared" in err
    assert "second/shared" in err


def test_source_as_a_plain_array_returns_3_not_4(root: Path, capsys) -> None:
    register(root)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            '[[source]]\nname = "test"\npath = "."', 'source = ["a", "b"]'
        ),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert capsys.readouterr().err == "loadout: [[source]] entries must be tables, got 'a'\n"


def test_absolute_output_returns_3_and_writes_nothing_outside_root(
    root: Path, tmp_path: Path, capsys
) -> None:
    register(root)
    escape_target = tmp_path.parent / "loadout-escape-absolute.md"
    escape_target.unlink(missing_ok=True)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'output       = "out/primary.md"', f'output       = "{escape_target}"'
        ),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert capsys.readouterr().err == (
        "loadout: instructions.primary: output must be a relative path inside the repo root, "
        f"got '{escape_target}'\n"
    )
    assert not escape_target.exists()


def test_empty_output_returns_3_not_4(root: Path, capsys) -> None:
    register(root)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'output       = "out/primary.md"', 'output       = ""'
        ),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert capsys.readouterr().err == (
        "loadout: instructions.primary: output must be a relative path inside the repo root, "
        "got ''\n"
    )


def test_output_escaping_the_root_returns_3_and_writes_nothing_outside_root(
    root: Path, capsys
) -> None:
    register(root)
    escape_target = root.parent / "escaped.md"
    escape_target.unlink(missing_ok=True)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'output       = "out/primary.md"', 'output       = "../escaped.md"'
        ),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert capsys.readouterr().err == (
        "loadout: instructions.primary: output must be a relative path inside the repo root, "
        "got '../escaped.md'\n"
    )
    assert not escape_target.exists()


def test_zero_targets_of_either_kind_returns_3_not_0(root: Path, capsys) -> None:
    register(root)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8")
        .replace("[instructions.primary]", "[instruction.primary]")
        .replace("[instructions.primary-variant]", "[instruction.primary-variant]")
        .replace("[instructions.shared]", "[instruction.shared]")
        .replace("[permissions.", "[permission."),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert "unknown top-level key(s) instruction, permission" in capsys.readouterr().err


def test_duplicate_output_across_targets_returns_3_not_0(root: Path, capsys) -> None:
    register(root)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'output       = "out/shared.md"', 'output       = "out/primary.md"'
        ),
        encoding="utf-8",
    )
    assert loadout.main(["sync", "--root", str(root)]) == 3
    assert "out/primary.md" in capsys.readouterr().err


@pytest.mark.migration_integration
def test_init_sync_check_round_trips_for_a_project_only_repo(tmp_path: Path, capsys) -> None:
    _init_repo(tmp_path)
    assert (
        loadout.main(
            [
                "init",
                "project",
                "--yes",
                "--harness",
                "claude",
                "--harness",
                "opencode",
                "--root",
                str(tmp_path),
            ]
        )
        == 0
    )
    capsys.readouterr()

    assert loadout.main(["sync", "--root", str(tmp_path)]) == 0
    assert {p.name for p in (tmp_path / "loadout").iterdir()} == {
        "config.toml",
        "permissions.toml",
    }
    assert (tmp_path / ".gitignore").read_text().splitlines() == [
        "/.claude/settings.json",
        "/opencode.json",
    ]
    assert (tmp_path / ".claude" / "settings.json").is_file()
    assert (tmp_path / "opencode.json").is_file()

    assert loadout.main(["check", "--root", str(tmp_path)]) == 0


@pytest.mark.migration_integration
def test_init_adopts_a_tracked_instruction_file_and_untracks_it(tmp_path: Path, capsys) -> None:
    _init_repo(tmp_path)
    (tmp_path / "CLAUDE.md").write_text("# project rules\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "CLAUDE.md"], check=True)

    assert (
        loadout.main(["init", "project", "--yes", "--harness", "claude", "--root", str(tmp_path)])
        == 0
    )
    out = capsys.readouterr().out
    assert "Untrack (generated, now ignored): CLAUDE.md" in out
    assert (tmp_path / "loadout/instructions/main.md").read_text() == "# project rules\n"
    assert 'instructions = ["main"]' in (tmp_path / "loadout/config.toml").read_text()


def test_init_rejects_duplicate_harnesses(tmp_path: Path, capsys) -> None:
    _init_repo(tmp_path)

    assert (
        loadout.main(
            [
                "init",
                "project",
                "--yes",
                "--harness",
                "claude",
                "--harness",
                "claude",
                "--root",
                str(tmp_path),
            ]
        )
        == 3
    )
    assert "distinct" in capsys.readouterr().err
    assert not (tmp_path / "loadout" / "config.toml").exists()


def test_global_without_a_machine_config_names_init(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    assert loadout.main(["check", "--global"]) == 3
    err = capsys.readouterr().err
    assert str(tmp_path / "cfg" / "loadout" / "config.toml") in err
    assert "loadout init global" in err


def test_global_and_root_are_mutually_exclusive(capsys) -> None:
    assert loadout.main(["sync", "--global", "--root", "."]) == 2


def test_global_uses_the_configured_source(root: Path, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    _write_machine_config(tmp_path / "xdg", root)

    assert loadout.main(["sync", "--global", "--force"]) == 0
    assert (root / "out" / "shared.md").is_file()


def test_global_applies_the_configured_profile(
    root: Path, tmp_path, monkeypatch, fake_home: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    _write_machine_config(tmp_path / "xdg", root, profile="variant")

    assert loadout.main(["sync", "--global", "--force"]) == 0
    assert "The variant." in (fake_home / ".harness-a" / "PRIMARY.md").read_text(encoding="utf-8")
    assert not (root / "out" / "primary.md").is_file()


def test_global_explicit_profile_overrides_the_machine_config(
    root: Path, tmp_path, monkeypatch, fake_home: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    _write_machine_config(tmp_path / "xdg", root, profile="variant")

    assert loadout.main(["sync", "--global", "--profile", "default", "--force"]) == 0
    assert (root / "out" / "primary.md").is_file()
    written = (fake_home / ".harness-a" / "PRIMARY.md").read_text(encoding="utf-8")
    assert "The default variant." in written


def test_global_with_no_configured_profile_falls_back_to_default(
    root: Path, tmp_path, monkeypatch, fake_home: Path
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    _write_machine_config(tmp_path / "xdg", root)

    assert loadout.main(["sync", "--global", "--force"]) == 0
    assert (root / "out" / "primary.md").is_file()
    written = (fake_home / ".harness-a" / "PRIMARY.md").read_text(encoding="utf-8")
    assert "The default variant." in written


def test_sync_succeeds_under_a_non_utf8_locale(root: Path, monkeypatch) -> None:
    # Fragments contain non-ASCII characters (em-dash, ellipsis). Under a
    # locale whose default encoding is ASCII, file I/O must still work
    # because loadout always opens files as UTF-8 explicitly.
    register(root)
    monkeypatch.setenv("LC_ALL", "C")
    monkeypatch.setenv("LANG", "C")
    monkeypatch.setenv("PYTHONCOERCECLOCALE", "0")
    monkeypatch.setenv("PYTHONUTF8", "0")
    result = subprocess.run(
        [sys.executable, "-m", "loadout", "sync", "--root", str(root), "--force"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert (root / "out" / "shared.md").read_text(encoding="utf-8")


class _NoTTY:
    def isatty(self) -> bool:
        return False

    def readline(self, *args: object, **kwargs: object) -> str:
        raise AssertionError("must not read from stdin when it is not a TTY")


@pytest.mark.migration_integration
def test_init_global_creates_the_source_and_machine_config(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    source_parent = tmp_path / "home"
    source_parent.mkdir()
    _init_repo(source_parent)

    assert loadout.main(["init", "global", str(source_parent), "--harness", "claude", "--yes"]) == 0

    out = capsys.readouterr().out
    loadout_dir = source_parent / "loadout"
    assert (loadout_dir / "loadout.toml").is_file()
    assert (tmp_path / "cfg" / "loadout" / "config.toml").is_file()
    assert "Migration complete" in out


@pytest.mark.migration_integration
def test_init_global_adopts_a_root_manifest_and_syncs_it(
    root: Path, fake_home: Path, monkeypatch, capsys
) -> None:
    xdg_home = fake_home / "cfg"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg_home))

    assert loadout.main(["init", "global", str(root), "--yes"]) == 0

    out = capsys.readouterr().out
    config_path = xdg_home / "loadout" / "config.toml"
    assert config_path.read_text(encoding="utf-8") == (
        f'source = "{root.resolve()}"\n'
        'harnesses = ["antigravity", "claude", "codex", "cursor", "devin", "droid", "opencode", "pi"]\n'
    )
    assert "adopted" in out
    assert not (root / "loadout" / "loadout.toml").exists()

    assert loadout.main(["sync", "--global", "--force"]) == 0
    assert (root / "out" / "shared.md").is_file()


def test_init_global_without_source_defaults_to_cwd_and_requires_agents(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(sys, "stdin", _NoTTY())

    monkeypatch.chdir(tmp_path)
    assert loadout.main(["init", "global"]) == 2

    err = capsys.readouterr().err
    assert "harnesses-required: Select the configured harnesses with --harness NAME" in err
    assert not (tmp_path / "cfg" / "loadout" / "config.toml").exists()


def test_bare_init_prints_usage_naming_the_two_scopes(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.chdir(tmp_path)
    assert loadout.main(["init"]) == 2
    err = capsys.readouterr().err
    assert "project" in err
    assert "global" in err


def test_init_project_rejects_global_only_flags(tmp_path: Path) -> None:
    assert (
        loadout.main(["init", "project", "--registration", "replace", "--root", str(tmp_path)]) == 2
    )


def test_init_global_rejects_project_only_flags(tmp_path: Path, capsys) -> None:
    assert loadout.main(["init", "global", "--root", str(tmp_path)]) == 2
    assert "unrecognized arguments: --root" in capsys.readouterr().err


def test_init_global_takes_no_force_flag(tmp_path: Path, capsys) -> None:
    assert loadout.main(["init", "global", "--force"]) == 2
    assert "unrecognized arguments: --force" in capsys.readouterr().err


def test_init_global_takes_its_directory_as_an_argument_not_source(tmp_path: Path, capsys) -> None:
    assert loadout.main(["init", "global", "--source", str(tmp_path)]) == 2
    assert "unrecognized arguments: --source" in capsys.readouterr().err


def test_init_project_no_longer_takes_a_starter(tmp_path: Path, capsys) -> None:
    assert (
        loadout.main(
            [
                "init",
                "project",
                "--harness",
                "claude",
                "--root",
                str(tmp_path),
                "--starter",
                "backend",
            ]
        )
        == 2
    )
    assert "unrecognized arguments: --starter backend" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.migration_integration
def test_init_notes_a_missing_machine_config(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    _init_repo(tmp_path)

    assert (
        loadout.main(["init", "project", "--yes", "--harness", "claude", "--root", str(tmp_path)])
        == 0
    )

    out = capsys.readouterr().out
    assert "init global" in out
    assert (tmp_path / "loadout" / "config.toml").is_file()


def _instructions_only_project(root: Path) -> Path:
    (root / "loadout" / "instructions").mkdir(parents=True)
    quoted = ", ".join(f'"{h}"' for h in ("claude", "codex", "droid", "opencode", "pi"))
    (root / "loadout" / "config.toml").write_text(
        f'harnesses = [{quoted}]\ninstructions = ["main"]\n', encoding="utf-8"
    )
    (root / "loadout" / "instructions" / "main.md").write_text("# Main\n", encoding="utf-8")
    return root


def _generated(root: Path) -> dict[Path, bytes]:
    return {
        path.relative_to(root): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and path.relative_to(root).parts[0] != "loadout"
    }


def test_a_project_without_permissions_toml_syncs_as_if_it_were_empty(tmp_path: Path) -> None:
    absent = _instructions_only_project(tmp_path / "absent")
    empty = _instructions_only_project(tmp_path / "empty")
    (empty / "loadout" / "permissions.toml").write_text("", encoding="utf-8")

    assert loadout.main(["sync", "--root", str(absent)]) == 0
    assert loadout.main(["sync", "--root", str(empty)]) == 0

    assert Path(".claude/settings.json") in _generated(absent)
    assert _generated(absent) == _generated(empty)


def _check(root: Path, capsys, *extra: str) -> tuple[int, str]:
    code = loadout.main(["check", "--root", str(root), *extra])
    return code, capsys.readouterr().out


def test_check_json_names_each_drifted_path_with_the_plain_exit_code(root: Path, capsys) -> None:
    register(root)
    assert loadout.main(["sync", "--root", str(root), "--force"]) == 0
    (root / "out" / "shared.md").write_text("tampered\n")
    capsys.readouterr()

    plain, _ = _check(root, capsys)
    code, out = _check(root, capsys, "--json")

    assert code == plain == 1
    result = json.loads(out)
    assert result["status"] == "drift"
    assert result["exit_code"] == 1
    assert result["drift"] == [{"path": str(root / "out" / "shared.md"), "kind": "hand-edited"}]


def test_check_json_on_a_clean_tree_is_an_empty_result(root: Path, capsys) -> None:
    register(root)
    assert loadout.main(["sync", "--root", str(root), "--force"]) == 0
    capsys.readouterr()

    plain, _ = _check(root, capsys)
    code, out = _check(root, capsys, "--json")

    assert code == plain == 0
    result = json.loads(out)
    assert (result["status"], result["drift"]) == ("clean", [])
    assert any("[shell] default" in note for note in result["notes"])


def test_check_json_reports_an_error_as_json(tmp_path: Path, capsys) -> None:
    code, out = _check(tmp_path, capsys, "--json")
    assert code == 3
    envelope = json.loads(out)
    assert (envelope["status"], envelope["exit_code"]) == ("error", 3)
    assert envelope["error"]


def test_check_json_is_not_offered_with_staged(root: Path, capsys) -> None:
    assert loadout.main(["check", "--root", str(root), "--staged", "--json"]) == 2
    assert "--json is not available with --staged" in capsys.readouterr().err


def test_sync_help_points_at_check_as_its_preview(capsys) -> None:
    with pytest.raises(SystemExit):
        loadout.main(["sync", "--help"])
    assert "preview with `loadout check`" in " ".join(capsys.readouterr().out.split())


def _help(capsys, *command: str) -> str:
    with pytest.raises(SystemExit):
        loadout.main([*command, "--help"])
    return " ".join(capsys.readouterr().out.split())


@pytest.mark.parametrize("command", ["sync", "check"])
def test_sync_and_check_help_name_both_scopes(command: str, capsys) -> None:
    assert "a project's generated files, or this machine's with --global" in _help(capsys, command)


@pytest.mark.parametrize("command", ["add", "list", "sync"])
def test_kit_help_names_a_project_as_the_root(command: str, capsys) -> None:
    assert (
        "--root ROOT a folder in the project, or in a registered stealth folder; the command "
        "walks up to the nearest manifest (default: cwd)"
    ) in _help(capsys, "kit", command)


def test_integrate_skill_help_names_the_copy_outside_any_source(capsys) -> None:
    help_text = _help(capsys, "integrate", "skill")

    assert "copy the skill into each harness's user skills folder, outside any source" in help_text


def test_a_kit_command_outside_a_project_says_where_kits_are_authored(
    tmp_path: Path, capsys
) -> None:
    """A global source authors a kit as a `kits/<name>/` folder or a `<name>.toml`."""
    (tmp_path / "loadout.toml").write_text('[[source]]\nname = "s"\npath = "."\n')

    assert loadout.main(["kit", "list", "--root", str(tmp_path)]) == 3

    assert capsys.readouterr().err.strip() == (
        "loadout: kit commands manage a project's kits, or a stealth source's with "
        "`--stealth NAME`; to author one, add a `kits/<name>/` folder or `kits/<name>.toml` "
        "manifest to your global source. To see the kits your sources offer, run "
        "`loadout kit add` with no name in a project."
    )
