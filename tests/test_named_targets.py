"""Named global targets beside the default configuration, through the CLI (ADR 0067)."""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from loadout import commands, init_workflow, stealth_commands, stealth_lock
from loadout.cli import main
from loadout.errors import LoadoutError
from loadout.machine import config_dir
from loadout.stealth_record import foreign_claims
from loadout.written import prune_vanished
from registration import register

pytestmark = pytest.mark.integration

HARNESSES = ("claude", "codex", "pi")


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _source(
    folder: Path,
    text: str,
    *,
    skills: tuple[str, ...] = (),
    defaults: dict[str, object] | None = None,
    extra: str = "",
) -> Path:
    blocks = [f'[{name}]\ninstructions = ["work"]\n' for name in HARNESSES]
    if defaults is not None:
        blocks[1] += 'defaults = "base"\n'
        _write(folder / "defaults" / "base.json", json.dumps(defaults))
    manifest = '[[source]]\nname = "synthetic"\npath = "."\n\n' + "\n".join(blocks)
    _write(folder / "loadout.toml", manifest + extra)
    _write(folder / "instructions" / "work.md", f"# {text}\n")
    for skill in skills:
        _write(
            folder / "skills" / skill / "SKILL.md",
            f"---\nname: {skill}\ndescription: {text}\n---\n\n{text}\n",
        )
    return folder


def _declare(*targets: tuple[str, Path, dict[str, Path]]) -> Path:
    lines: list[str] = []
    for name, source, env in targets:
        lines += [f"[targets.{name}]", f"source = {json.dumps(str(source))}"]
        lines += [f"[targets.{name}.env]"]
        lines += [f"{variable} = {json.dumps(str(path))}" for variable, path in env.items()]
    return _write(config_dir() / "targets.toml", "\n".join(lines) + "\n")


def _homes(base: Path) -> dict[str, Path]:
    return {
        "CLAUDE_CONFIG_DIR": base / "claude",
        "CODEX_HOME": base / "codex",
        "PI_CODING_AGENT_DIR": base / "pi",
    }


def _tree(*roots: Path) -> dict[str, bytes]:
    return {
        str(path): path.read_bytes()
        for root in roots
        if root.exists()
        for path in ([root] if root.is_file() else sorted(root.rglob("*")))
        if path.is_file()
    }


class Setup:
    def __init__(self, tmp_path: Path, home: Path) -> None:
        self.tmp = tmp_path
        self.home = home
        self.personal = _source(tmp_path / "personal", "personal", skills=("shared",))
        self.work = _source(tmp_path / "work", "work", skills=("shared",))
        self.homes = _homes(tmp_path / "homes")
        register(self.personal)
        self.declare()

    def declare(self, source: Path | None = None) -> None:
        _declare(("work", source or self.work, self.homes))

    def default_files(self) -> dict[str, bytes]:
        return _tree(self.home / ".claude", self.home / ".codex", self.home / ".pi")

    def target_files(self) -> dict[str, bytes]:
        return _tree(*self.homes.values())

    def default_records(self) -> dict[str, bytes]:
        return _tree(config_dir() / "written")

    def target_record(self) -> Path:
        return config_dir() / "target-written" / "work.json"


@pytest.fixture
def setup(tmp_path: Path, fake_home: Path) -> Setup:
    return Setup(tmp_path, fake_home)


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def _ok(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    code, output = _run(capsys, *argv)
    assert code == 0, output
    return output


DEFAULT_SYNC = ("sync", "--global")
TARGET_SYNC = ("sync", "--target", "work")


def test_alternating_renders_keep_outputs_and_records_apart(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    default, records = setup.default_files(), setup.default_records()

    output = _ok(capsys, *TARGET_SYNC)

    assert f"target work: source {setup.work}, profile default" in output
    assert f"CODEX_HOME={setup.homes['CODEX_HOME']}" in output
    assert setup.default_files() == default
    assert setup.default_records() == records
    target, record = setup.target_files(), setup.target_record().read_bytes()
    assert "# work" in (setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md").read_text()

    assert "Up to date." in _ok(capsys, *DEFAULT_SYNC)
    assert setup.target_files() == target
    assert setup.target_record().read_bytes() == record
    assert "Up to date." in _ok(capsys, *TARGET_SYNC)
    assert setup.default_files() == default
    assert setup.default_records() == records
    assert "# personal" in (setup.home / ".claude" / "CLAUDE.md").read_text()


def test_a_target_ignores_the_harness_variables_that_point_elsewhere(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(setup.tmp / "elsewhere"))

    _ok(capsys, *TARGET_SYNC)

    assert (setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md").is_file()
    assert not (setup.tmp / "elsewhere").exists()


def test_a_new_source_revision_retires_only_the_targets_files_and_keys(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    keys: dict[str, object] = {"project_doc_max_bytes": 100, "hide_agent_reasoning": True}
    _source(setup.personal, "personal", skills=("shared",), defaults=keys)
    _source(setup.work, "work", skills=("shared",), defaults=keys)
    _ok(capsys, *DEFAULT_SYNC)
    _ok(capsys, *TARGET_SYNC)
    default, records = setup.default_files(), setup.default_records()
    revised = _source(setup.tmp / "work-v2", "revised", defaults={"hide_agent_reasoning": True})
    setup.declare(revised)

    code, check = _run(capsys, "check", "--target", "work")
    output = _ok(capsys, *TARGET_SYNC)

    assert code == 1
    assert "orphaned" in check
    assert f"retired {setup.homes['CLAUDE_CONFIG_DIR']}/skills/shared/SKILL.md" in output
    assert not (setup.homes["CLAUDE_CONFIG_DIR"] / "skills" / "shared").exists()
    config = (setup.homes["CODEX_HOME"] / "config.toml").read_text()
    assert "hide_agent_reasoning = true" in config
    assert "project_doc_max_bytes" not in config
    assert setup.default_files() == default
    assert setup.default_records() == records
    assert not list(revised.rglob("*.owned")) + list(setup.work.rglob("*.owned"))


def test_an_edit_to_a_targets_live_source_shows_on_the_next_check_and_sync(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    _ok(capsys, *TARGET_SYNC)
    default, records = setup.default_files(), setup.default_records()
    _write(setup.work / "instructions" / "work.md", "# edited in place\n")

    code, check = _run(capsys, "check", "--target", "work")

    assert code == 1
    assert "DRIFT (source-changed)" in check
    assert "run `loadout sync --target work`" in check
    _ok(capsys, "check", "--global")
    _ok(capsys, *TARGET_SYNC)
    assert "# edited in place" in (setup.homes["CODEX_HOME"] / "AGENTS.md").read_text()
    _ok(capsys, "check", "--target", "work")
    assert setup.default_files() == default
    assert setup.default_records() == records


def test_a_hand_edit_is_reported_and_forced_for_its_own_configuration(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    _ok(capsys, *TARGET_SYNC)
    edited = _write(setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md", "mine\n")

    code, check = _run(capsys, "check", "--target", "work")
    refused, abort = _run(capsys, *TARGET_SYNC)

    assert (code, refused) == (1, 1)
    assert "DRIFT (hand-edited)" in check
    assert "`loadout sync --target work --force`" in abort
    assert edited.read_text() == "mine\n"
    _ok(capsys, "check", "--global")
    _ok(capsys, *TARGET_SYNC, "--force")
    assert "# work" in edited.read_text()


def test_check_json_names_the_target_and_its_homes(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["check", "--target", "work", "--json"])

    result = json.loads(capsys.readouterr().out)
    assert code == 1
    assert result["target"] == {
        "name": "work",
        "source": str(setup.work),
        "profile": "default",
        "env": {variable: str(path) for variable, path in setup.homes.items()},
    }
    assert {item["kind"] for item in result["drift"]} == {"missing"}


@pytest.mark.parametrize(
    "place",
    [
        "home/.claude",
        "home/.CODEX/nested",
        "home",
        "link-to-native",
        "home/.config",
        "home/.config/loadout",
    ],
)
def test_a_home_overlapping_the_default_is_refused_before_anything_is_written(
    setup: Setup, capsys: pytest.CaptureFixture[str], place: str
) -> None:
    (setup.home / ".claude").mkdir(exist_ok=True)
    (setup.tmp / "link-to-native").symlink_to(setup.home / ".claude")
    path = setup.home / place[5:] if place.startswith("home/") else setup.tmp / place
    setup.homes["CLAUDE_CONFIG_DIR"] = setup.home if place == "home" else path
    setup.declare()
    before = _tree(setup.home)

    for argv in (TARGET_SYNC, (*TARGET_SYNC, "--force"), DEFAULT_SYNC):
        code, output = _run(capsys, *argv)
        assert code == 3, output
        assert "overlaps" in output

    assert _tree(setup.home) == before


@pytest.mark.parametrize("alias", ["nested", "symlink", "case"])
def test_two_targets_may_not_share_a_home(
    setup: Setup, capsys: pytest.CaptureFixture[str], alias: str
) -> None:
    claude = setup.homes["CLAUDE_CONFIG_DIR"]
    claude.mkdir(parents=True)
    (setup.tmp / "alias").symlink_to(claude)
    other = {
        "nested": claude / "inner",
        "symlink": setup.tmp / "alias",
        "case": claude.parent / "CLAUDE",
    }[alias]
    _declare(("work", setup.work, setup.homes), ("other", setup.work, {"CODEX_HOME": other}))

    code, output = _run(capsys, *TARGET_SYNC)

    assert code == 3
    assert "overlaps target work's home" in output
    assert not setup.target_files()


@pytest.mark.parametrize("force", [(), ("--force",)])
def test_a_link_out_of_a_targets_home_is_refused(
    setup: Setup, capsys: pytest.CaptureFixture[str], force: tuple[str, ...]
) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    default = setup.default_files()
    claude = setup.homes["CLAUDE_CONFIG_DIR"]
    claude.mkdir(parents=True)
    (claude / "skills").symlink_to(setup.home / ".claude" / "skills")

    code, output = _run(capsys, *TARGET_SYNC, *force)

    assert code == 3
    assert "is outside target work's homes" in output
    assert setup.default_files() == default
    assert not (claude / "CLAUDE.md").exists()


def test_a_source_change_adding_an_output_outside_the_homes_writes_nothing(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _ok(capsys, *TARGET_SYNC)
    before, record = setup.target_files(), setup.target_record().read_bytes()
    _source(setup.work, "changed", extra='\n[cursor]\ninstructions = ["work"]\n')

    code, output = _run(capsys, *TARGET_SYNC, "--force")

    assert code == 3
    assert f"{setup.home}/.cursor/rules/loadout.mdc is outside target work's homes" in output
    assert setup.target_files() == before
    assert setup.target_record().read_bytes() == record
    assert not (setup.home / ".cursor").exists()


def test_the_default_run_from_a_targets_session_writes_and_retires_nothing(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    _ok(capsys, *TARGET_SYNC)
    default, records = setup.default_files(), setup.default_records()
    target = setup.target_files()
    for variable, path in setup.homes.items():
        monkeypatch.setenv(variable, str(path))

    for argv in (DEFAULT_SYNC, (*DEFAULT_SYNC, "--force"), ("check", "--global")):
        code, output = _run(capsys, *argv)
        assert code == 3, output
        assert "the default configuration would write outside" in output

    assert setup.default_files() == default
    assert setup.default_records() == records
    assert setup.target_files() == target


def _state(setup: Setup) -> tuple[dict[str, bytes], ...]:
    return (
        setup.default_files(),
        setup.target_files(),
        setup.default_records(),
        _tree(config_dir() / "target-written"),
    )


def _assert_refused_unchanged(
    setup: Setup, capsys: pytest.CaptureFixture[str], message: str
) -> str:
    before = _state(setup)
    for argv in (TARGET_SYNC, (*TARGET_SYNC, "--force"), ("check", "--target", "work")):
        code, output = _run(capsys, *argv)
        assert code == 3, output
        assert message in output
    assert _state(setup) == before
    return output


@pytest.mark.parametrize("source", ["present", "missing"])
def test_a_first_target_sync_refuses_a_variable_that_points_into_its_home(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    home = setup.homes["CLAUDE_CONFIG_DIR"]
    _write(home / "CLAUDE.md", "hand written\n")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    if source == "missing":
        setup.personal.rename(setup.tmp / "moved-away")

    output = _assert_refused_unchanged(
        setup, capsys, "CLAUDE_CONFIG_DIR points into target work's home"
    )

    assert "env -u CLAUDE_CONFIG_DIR loadout check --target work" in output
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    _ok(capsys, *TARGET_SYNC, "--force")


@pytest.mark.parametrize("broken", ["render", "manifest", "config", "unreadable"])
def test_a_first_target_sync_refuses_when_the_default_cannot_be_checked(
    setup: Setup, capsys: pytest.CaptureFixture[str], request: pytest.FixtureRequest, broken: str
) -> None:
    if broken == "render":
        (setup.personal / "instructions" / "work.md").unlink()
    elif broken == "manifest":
        _write(setup.personal / "loadout.toml", "[claude")
    elif broken == "config":
        _write(config_dir() / "config.toml", "source = [")
    else:
        if os.geteuid() == 0:
            pytest.skip("root reads a mode-000 folder")
        setup.personal.chmod(0)
        request.addfinalizer(lambda: setup.personal.chmod(0o755))

    _assert_refused_unchanged(
        setup, capsys, "cannot check that the default configuration stays out of target work's"
    )


@pytest.mark.parametrize("relocation", ["containing", "inside", "relative"])
def test_a_missing_default_source_refuses_a_relocated_home_that_overlaps(
    setup: Setup,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    relocation: str,
) -> None:
    value, message = {
        "containing": (str(setup.tmp / "homes"), "overlaps target work's home"),
        "inside": (str(setup.homes["CODEX_HOME"] / "nested"), "CODEX_HOME points into"),
        "relative": ("homes", "is relative"),
    }[relocation]
    _write(setup.homes["CODEX_HOME"] / "AGENTS.md", "hand written\n")
    monkeypatch.setenv("CODEX_HOME", value)
    setup.personal.rename(setup.tmp / "moved-away")

    _assert_refused_unchanged(setup, capsys, message)


@pytest.mark.parametrize("record", ["naming", "illegible", "unlistable"])
def test_a_missing_default_source_refuses_on_what_its_records_say(
    setup: Setup, capsys: pytest.CaptureFixture[str], request: pytest.FixtureRequest, record: str
) -> None:
    named = str(setup.homes["CLAUDE_CONFIG_DIR"] / "old.md")
    entries = {named: {"kind": "text"}}
    text = json.dumps({"version": 1, "written": entries}) if record == "naming" else "{"
    records = config_dir() / "written"
    _write(records / "0000000000000000.json", text)
    setup.personal.rename(setup.tmp / "moved-away")
    if record == "unlistable":
        if os.geteuid() == 0:
            pytest.skip("root reads a mode-000 folder")
        records.chmod(0)
        request.addfinalizer(lambda: records.chmod(0o755))
    message = {
        "naming": "overlaps target work's home",
        "illegible": "cannot be read",
        "unlistable": "Permission denied",
    }[record]

    before = setup.target_files()
    for argv in (TARGET_SYNC, (*TARGET_SYNC, "--force"), ("check", "--target", "work")):
        code, output = _run(capsys, *argv)
        assert code == 3, output
        assert message in output
    assert setup.target_files() == before
    assert not setup.target_record().exists()


@pytest.mark.parametrize("first", ["default", "target"])
def test_a_literal_default_destination_in_a_targets_home_is_refused_in_either_order(
    setup: Setup, capsys: pytest.CaptureFixture[str], first: str
) -> None:
    literal = setup.homes["CLAUDE_CONFIG_DIR"] / "NOTES.md"
    _source(
        setup.personal,
        "personal",
        extra=f'\n[instructions.literal]\ndestinations = ["{literal}"]\norder = ["work"]\n',
    )
    order = [DEFAULT_SYNC, TARGET_SYNC] if first == "default" else [TARGET_SYNC, DEFAULT_SYNC]

    results = {argv: _run(capsys, *argv) for argv in order}

    assert results[DEFAULT_SYNC][0] == 3
    assert f"{literal} is inside target work's home" in results[DEFAULT_SYNC][1]
    assert results[TARGET_SYNC][0] == 3
    assert f"the default configuration writes {literal}" in results[TARGET_SYNC][1]
    assert not setup.target_files()
    assert not setup.default_files()


def test_a_default_record_naming_a_targets_home_blocks_until_forgotten(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (config_dir() / "targets.toml").unlink()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(setup.homes["CLAUDE_CONFIG_DIR"]))
    _ok(capsys, *DEFAULT_SYNC)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    setup.declare()
    stale = setup.homes["CLAUDE_CONFIG_DIR"]
    left = setup.target_files()

    code, default = _run(capsys, *DEFAULT_SYNC)
    assert code == 3
    assert "so it cannot be retired; move or delete it yourself" in default
    assert setup.target_files() == left
    shutil.rmtree(stale)
    code, target = _run(capsys, *TARGET_SYNC)
    assert code == 3
    assert "is recorded by the record" in target
    assert "Delete a record whose configuration no longer writes there" in target
    assert not setup.target_files()

    _ok(capsys, *DEFAULT_SYNC)
    _ok(capsys, *TARGET_SYNC)

    assert "# work" in (stale / "CLAUDE.md").read_text()


def test_a_moved_home_keeps_the_old_files_until_the_operator_removes_them(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _ok(capsys, *TARGET_SYNC)
    old = setup.homes["CLAUDE_CONFIG_DIR"]
    kept = _tree(old)
    setup.homes["CLAUDE_CONFIG_DIR"] = setup.tmp / "moved"
    setup.declare()

    code, output = _run(capsys, *TARGET_SYNC, "--force")

    assert code == 3
    assert f"{old}/CLAUDE.md is outside target work's homes, so it cannot be retired" in output
    assert _tree(old) == kept
    assert not (setup.tmp / "moved").exists()
    shutil.rmtree(old)
    _ok(capsys, *TARGET_SYNC)
    assert str(old) not in setup.target_record().read_text()
    assert (setup.tmp / "moved" / "CLAUDE.md").is_file()


def test_two_targets_sharing_a_source_own_only_what_each_wrote(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _source(setup.work, "work", defaults={"project_doc_max_bytes": 100})
    _write(setup.work / "defaults" / "base.owned", "hide_agent_reasoning\n")
    other = {"CODEX_HOME": setup.tmp / "other" / "codex"}
    homes = {**_homes(setup.tmp / "other"), **other}
    _declare(("work", setup.work, setup.homes), ("other", setup.work, homes))
    mine = _write(setup.homes["CODEX_HOME"] / "config.toml", "hide_agent_reasoning = false\n")

    _ok(capsys, *TARGET_SYNC)
    _ok(capsys, "sync", "--target", "other")

    assert "hide_agent_reasoning = false" in mine.read_text()
    assert (setup.work / "defaults" / "base.owned").read_text() == "hide_agent_reasoning\n"
    _write(setup.work / "defaults" / "base.json", "{}")
    second = other["CODEX_HOME"] / "config.toml"
    untouched = second.read_bytes()
    _ok(capsys, *TARGET_SYNC)
    assert "project_doc_max_bytes" not in mine.read_text()
    assert "hide_agent_reasoning = false" in mine.read_text()
    assert second.read_bytes() == untouched
    _ok(capsys, "sync", "--target", "other")
    assert "project_doc_max_bytes" not in second.read_text()


@contextmanager
def _held_lock() -> Iterator[None]:
    descriptor = os.open(config_dir(), os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally:
        os.close(descriptor)


@pytest.mark.parametrize("argv", [DEFAULT_SYNC, TARGET_SYNC, ("check", "--target", "work")])
def test_a_second_writer_reports_busy_before_writing(
    setup: Setup,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: tuple[str, ...],
) -> None:
    monkeypatch.setattr(stealth_lock, "LOCK_TIMEOUT_SECONDS", 0.2)

    with _held_lock():
        code, output = _run(capsys, *argv)

    assert code == 3
    assert "another loadout process is writing this machine's global configuration" in output
    assert not setup.target_files()
    assert not setup.default_files()


def test_concurrent_processes_serialize_and_both_finish(setup: Setup) -> None:
    def start(argv: tuple[str, ...]) -> subprocess.Popen[str]:
        return subprocess.Popen(
            [sys.executable, "-m", "loadout", *argv],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    with _held_lock():
        running = [start(argv) for argv in (DEFAULT_SYNC, TARGET_SYNC, TARGET_SYNC)]
        for process in running:
            with pytest.raises(subprocess.TimeoutExpired):
                process.wait(timeout=1)
        assert not setup.target_files()
        assert not setup.default_files()
    finished = [(process.communicate(timeout=60)[0], process.returncode) for process in running]

    assert [code for _, code in finished] == [0, 0, 0], finished
    assert "# personal" in (setup.home / ".claude" / "CLAUDE.md").read_text()
    assert "# work" in (setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md").read_text()
    assert str(setup.homes["CLAUDE_CONFIG_DIR"]) in setup.target_record().read_text()
    assert str(setup.tmp / "homes") not in str(setup.default_records())


def test_a_failed_render_writes_nothing(setup: Setup, capsys: pytest.CaptureFixture[str]) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    _ok(capsys, *TARGET_SYNC)
    files = (setup.default_files(), setup.target_files())
    records = (setup.default_records(), setup.target_record().read_bytes())
    (setup.work / "instructions" / "work.md").unlink()

    code, output = _run(capsys, *TARGET_SYNC, "--force")

    assert code == 3, output
    assert output.startswith("target work: source ")
    assert "instructions not found" in output
    assert (setup.default_files(), setup.target_files()) == files
    assert (setup.default_records(), setup.target_record().read_bytes()) == records


@pytest.mark.parametrize("synced", [True, False])
def test_a_target_syncs_when_the_default_checkout_has_moved(
    setup: Setup, capsys: pytest.CaptureFixture[str], synced: bool
) -> None:
    if synced:
        _ok(capsys, *DEFAULT_SYNC)
    default, records = setup.default_files(), setup.default_records()
    setup.personal.rename(setup.tmp / "moved-away")

    output = _ok(capsys, *TARGET_SYNC)

    assert "note: the default configuration's source" in output
    assert (setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md").is_file()
    assert setup.default_files() == default
    assert setup.default_records() == records


def test_a_targets_source_points_a_plain_sync_to_its_target(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = _run(capsys, "sync", "--root", str(setup.work))

    assert code == 3
    assert "run `loadout sync --target work`" in output
    assert not setup.default_files()


@pytest.mark.parametrize("linked", ["symlink", "hardlink"])
def test_a_target_record_aliasing_another_record_is_refused(
    setup: Setup, capsys: pytest.CaptureFixture[str], linked: str
) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    records = setup.default_records()
    (default,) = (config_dir() / "written").glob("*.json")
    setup.target_record().parent.mkdir(parents=True)
    if linked == "symlink":
        setup.target_record().symlink_to(default)
    else:
        setup.target_record().hardlink_to(default)

    code, output = _run(capsys, *TARGET_SYNC)

    assert code == 3
    assert "may be another configuration's" in output
    assert setup.default_records() == records
    assert not setup.target_files()


@pytest.mark.parametrize(
    ("argv", "code", "message"),
    [
        (("sync", "--target", "absent"), 3, "no target 'absent'"),
        (("sync", "--target", "../work"), 3, "no target '../work'"),
        ((*TARGET_SYNC, "--profile", "x"), 2, "--profile cannot be used with --target"),
        (("check", "--target", "work", "--staged"), 2, "--staged cannot be used with --target"),
        ((*TARGET_SYNC, "--global"), 2, "not allowed with argument"),
    ],
)
def test_target_arguments_are_refused(
    setup: Setup,
    capsys: pytest.CaptureFixture[str],
    argv: tuple[str, ...],
    code: int,
    message: str,
) -> None:
    found, output = _run(capsys, *argv)

    assert found == code, output
    assert message in output
    assert not setup.target_files()


def test_init_global_may_not_write_into_a_targets_home(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (config_dir() / "config.toml").unlink()
    claude = setup.homes["CLAUDE_CONFIG_DIR"]
    existing = _write(claude / "CLAUDE.md", "# kept\n")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    (setup.tmp / "adopted").mkdir()

    code, output = _run(
        capsys, "init", "global", str(setup.tmp / "adopted"), "--harness", "claude", "--yes"
    )

    assert code == 3, output
    assert "is inside target work's home" in output
    assert existing.read_text() == "# kept\n"
    assert not (config_dir() / "config.toml").exists()


def test_skill_uninstall_may_not_remove_a_targets_copy(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _ok(capsys, "integrate", "skill", "install", "--yes")
    shutil.copytree(setup.personal / "skills" / "loadout", setup.work / "skills" / "loadout")
    _ok(capsys, *TARGET_SYNC)
    target = setup.target_files()
    for variable, path in setup.homes.items():
        monkeypatch.setenv(variable, str(path))

    code, output = _run(capsys, "integrate", "skill", "uninstall", "--yes")

    assert code == 3, output
    assert "is inside target work's home" in output
    assert setup.target_files() == target
    assert (setup.personal / "skills" / "loadout" / "SKILL.md").is_file()


def test_a_target_renders_the_profile_it_names(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(setup.work / "lean.toml", 'extends = "loadout"\n\n[claude]\nskills = false\n')
    targets = config_dir() / "targets.toml"
    targets.write_text(
        targets.read_text().replace("[targets.work]\n", '[targets.work]\nprofile = "lean"\n')
    )

    output = _ok(capsys, *TARGET_SYNC)

    assert "profile lean" in output
    assert (setup.homes["CODEX_HOME"] / "skills" / "shared" / "SKILL.md").is_file()
    assert not (setup.homes["CLAUDE_CONFIG_DIR"] / "skills").exists()


def test_a_target_naming_a_profile_its_source_does_not_have_writes_nothing(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    targets = config_dir() / "targets.toml"
    targets.write_text(
        targets.read_text().replace("[targets.work]\n", '[targets.work]\nprofile = "leen"\n')
    )

    code, output = _run(capsys, *TARGET_SYNC)

    assert code == 3, output
    assert "unknown profile" in output
    assert not setup.target_files()


def test_advice_about_a_targets_files_names_the_target(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _source(setup.work, "work", defaults={"project_doc_max_bytes": 100})
    _write(setup.work / "settings" / "base.json", json.dumps({"model": "first"}))
    manifest = setup.work / "loadout.toml"
    manifest.write_text(manifest.read_text().replace("[claude]\n", '[claude]\nsettings = "base"\n'))
    _ok(capsys, *TARGET_SYNC)
    settings = setup.homes["CLAUDE_CONFIG_DIR"] / "settings.json"
    settings.write_text(settings.read_text().replace('"first"', '"second"'))

    note = _ok(capsys, "check", "--target", "work")
    _write(setup.homes["CODEX_HOME"] / "config.toml", "[")
    code, broken = _run(capsys, *TARGET_SYNC)

    assert "the next `loadout sync --target work`" in note
    assert code == 3
    assert "run `loadout sync --target work --force` to replace it" in broken


@pytest.mark.parametrize("alias", [False, True])
@pytest.mark.parametrize("first", ["default", "target"])
def test_a_default_home_containing_a_targets_home_is_refused_in_either_order(
    setup: Setup,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    first: str,
    alias: bool,
) -> None:
    outer = setup.tmp / "homes"
    outer.mkdir()
    (setup.tmp / "outer-link").symlink_to(outer)
    used = setup.tmp / "outer-link" if alias else outer
    monkeypatch.setenv("CODEX_HOME", str(used))
    order = [DEFAULT_SYNC, TARGET_SYNC] if first == "default" else [TARGET_SYNC, DEFAULT_SYNC]

    results = {argv: _run(capsys, *argv) for argv in order}

    for code, output in results.values():
        assert code == 3, output
        assert str(used) in output
    assert not setup.target_files()
    assert not setup.default_files()


def test_a_default_home_the_default_does_not_write_into_may_contain_a_targets_home(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CURSOR_CONFIG_DIR", str(setup.tmp / "homes"))

    _ok(capsys, *DEFAULT_SYNC)
    _ok(capsys, *TARGET_SYNC)


def test_a_default_source_in_loadouts_own_folder_does_not_wait_on_itself(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stealth_lock, "LOCK_TIMEOUT_SECONDS", 0.2)
    register(_source(config_dir(), "kept with the config"))

    _ok(capsys, *DEFAULT_SYNC)

    assert "kept with the config" in (setup.home / ".claude" / "CLAUDE.md").read_text()


def _lock_is_free() -> bool:
    descriptor = os.open(config_dir(), os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    finally:
        os.close(descriptor)
    return True


@pytest.mark.parametrize("argv", [DEFAULT_SYNC, TARGET_SYNC])
def test_the_global_lock_is_held_while_outputs_are_written(
    setup: Setup,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: tuple[str, ...],
) -> None:
    free: list[bool] = []
    write = commands.write_outputs

    def probed(*args, **kwargs):
        free.append(_lock_is_free())
        return write(*args, **kwargs)

    monkeypatch.setattr(commands, "write_outputs", probed)

    _ok(capsys, *argv)

    assert free == [False]


def test_the_lock_is_released_before_init_offers_the_skill(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (config_dir() / "config.toml").unlink()
    _write(setup.home / ".claude" / "CLAUDE.md", "# kept\n")
    free: list[bool] = []

    def fail(prepared):
        raise LoadoutError("synthetic failure")

    monkeypatch.setattr(init_workflow, "apply_migration", fail)
    monkeypatch.setattr(
        init_workflow, "_offer_skill", lambda *_args, **_kwargs: free.append(_lock_is_free())
    )
    (setup.tmp / "adopted").mkdir()

    code, output = _run(
        capsys, "init", "global", str(setup.tmp / "adopted"), "--harness", "claude", "--yes"
    )

    assert code == 1, output
    assert free == [True]


def test_a_record_naming_a_file_in_another_targets_home_blocks_that_target(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    other = _homes(setup.tmp / "other-homes")
    _declare(("work", setup.work, setup.homes), ("other", setup.work, other))
    named = str(setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md")
    record = {"version": 1, "written": {named: {"kind": "text"}}}
    _write(config_dir() / "target-written" / "other.json", json.dumps(record))

    _assert_refused_unchanged(setup, capsys, "CLAUDE.md is recorded by target other's record")

    assert not setup.target_files()


@pytest.mark.parametrize("record", ["illegible", "newer", "unlistable"])
def test_the_default_refuses_when_its_targets_records_cannot_be_read(
    setup: Setup, capsys: pytest.CaptureFixture[str], request: pytest.FixtureRequest, record: str
) -> None:
    _ok(capsys, *TARGET_SYNC)
    path = setup.target_record()
    if record == "unlistable":
        if os.geteuid() == 0:
            pytest.skip("root reads a mode-000 folder")
        path.parent.chmod(0)
        request.addfinalizer(lambda: path.parent.chmod(0o755))
    else:
        path.write_text("{" if record == "illegible" else '{"version": 99, "written": {}}')

    for argv in (DEFAULT_SYNC, (*DEFAULT_SYNC, "--force")):
        code, output = _run(capsys, *argv)
        assert code == 3, output
        assert "cannot be read" in output or "Permission denied" in output
    assert not setup.default_files()


@pytest.mark.parametrize("place", ["targets.toml", "target-written/work.json"])
def test_the_default_may_not_write_over_loadouts_target_files(
    setup: Setup, capsys: pytest.CaptureFixture[str], place: str
) -> None:
    destination = config_dir() / place
    literal = f'\n[instructions.literal]\ndestinations = ["{destination}"]\norder = ["work"]\n'
    _source(setup.personal, "personal", extra=literal)
    declared = (config_dir() / "targets.toml").read_bytes()

    code, output = _run(capsys, *DEFAULT_SYNC, "--force")

    assert code == 3, output
    assert f"{destination} is inside loadout's target" in output
    assert (config_dir() / "targets.toml").read_bytes() == declared
    assert not setup.default_files()


def test_records_folders_that_are_one_folder_are_refused(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    (config_dir() / "target-written").mkdir()
    (config_dir() / "written").symlink_to(config_dir() / "target-written")

    for argv in (DEFAULT_SYNC, TARGET_SYNC):
        code, output = _run(capsys, *argv)
        assert code == 3, output
        assert "are the same folder" in output
    assert not setup.target_files()
    assert not setup.default_files()


@pytest.mark.parametrize("which", ["registered", "another-targets", "own"])
def test_a_targets_home_may_not_overlap_a_configurations_source(
    setup: Setup, capsys: pytest.CaptureFixture[str], which: str
) -> None:
    other = _source(setup.tmp / "other", "other")
    source = {"registered": setup.personal, "another-targets": other, "own": setup.work}[which]
    homes = {**setup.homes, "CLAUDE_CONFIG_DIR": source / "claude"}
    targets = [("work", setup.work, homes)]
    if which == "another-targets":
        targets.append(("other", other, _homes(setup.tmp / "other-homes")))
    _declare(*targets)
    before = _tree(source)

    for argv in (DEFAULT_SYNC, TARGET_SYNC):
        code, output = _run(capsys, *argv)
        assert code == 3, output
        assert "source" in output
        assert "overlaps" in output
    assert _tree(source) == before
    assert not setup.default_files()


def test_init_global_from_a_targets_session_is_refused(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    xdg = setup.tmp / "xdg-home"
    _declare(("work", setup.work, {**setup.homes, "XDG_CONFIG_HOME": xdg}))
    _write(setup.home / ".claude" / "CLAUDE.md", "# kept\n")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    (setup.tmp / "adopted").mkdir()

    code, output = _run(
        capsys, "init", "global", str(setup.tmp / "adopted"), "--harness", "claude", "--yes"
    )

    assert code == 3, output
    assert "XDG_CONFIG_HOME selects " in output
    assert not xdg.exists()


def test_a_missing_default_config_still_keeps_relocated_homes_apart(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (config_dir() / "config.toml").unlink()
    monkeypatch.setenv("CODEX_HOME", str(setup.tmp / "homes"))

    _assert_refused_unchanged(setup, capsys, "overlaps target work's home")


def test_a_default_config_that_links_nowhere_is_refused(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    config = config_dir() / "config.toml"
    config.unlink()
    config.symlink_to(setup.tmp / "nowhere.toml")

    _assert_refused_unchanged(setup, capsys, "is a link to a file that does not exist")


def test_the_registered_profile_is_the_one_compared_with_a_target(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    literal = setup.homes["CLAUDE_CONFIG_DIR"] / "NOTES.md"
    _write(
        setup.personal / "noted.toml",
        'extends = "loadout"\n\n[instructions.literal]\n'
        f'destinations = ["{literal}"]\norder = ["work"]\n',
    )
    register(setup.personal, "noted")

    _assert_refused_unchanged(setup, capsys, f"the default configuration writes {literal}")


def test_a_stale_entry_stays_recorded_until_the_sync_goes_ahead(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _ok(capsys, *TARGET_SYNC)
    record = setup.target_record()
    document = json.loads(record.read_text())
    stale = str(setup.tmp / "elsewhere" / "gone.md")
    document["written"][stale] = {"kind": "text"}
    record.write_text(json.dumps(document))
    edited = setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md"
    edited.write_text("edited by hand\n")

    code, output = _run(capsys, *TARGET_SYNC)
    assert code == 1, output
    assert stale in record.read_text()

    _ok(capsys, *TARGET_SYNC, "--force")
    assert stale not in record.read_text()


def test_a_target_ignores_the_project_setup_beside_its_source(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(setup.work / "loadout" / "config.toml", "harnesses = [")

    _ok(capsys, *TARGET_SYNC)

    assert "# work" in (setup.homes["CLAUDE_CONFIG_DIR"] / "CLAUDE.md").read_text()


@pytest.mark.parametrize("argv", [DEFAULT_SYNC, TARGET_SYNC, ("check", "--target", "work")])
def test_a_command_from_a_targets_session_says_so(
    setup: Setup,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    argv: tuple[str, ...],
) -> None:
    xdg = setup.tmp / "xdg-home"
    _declare(("work", setup.work, {**setup.homes, "XDG_CONFIG_HOME": xdg}))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))

    code, output = _run(capsys, *argv)

    assert code == 3, output
    assert "XDG_CONFIG_HOME selects " in output
    assert not setup.target_files()
    assert not setup.default_files()


@pytest.mark.parametrize("registry", ["unreadable", "unsearchable", "dangling", "invalid"])
def test_a_relocated_default_refuses_when_the_usual_targets_file_cannot_be_read(
    setup: Setup,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    registry: str,
) -> None:
    usual = config_dir() / "targets.toml"
    if registry in ("unreadable", "unsearchable"):
        if os.geteuid() == 0:
            pytest.skip("root reads what has mode 000")
        denied = usual if registry == "unreadable" else usual.parent
        mode = denied.stat().st_mode
        denied.chmod(0)
        request.addfinalizer(lambda: denied.chmod(mode))
    elif registry == "dangling":
        usual.unlink()
        usual.symlink_to(setup.tmp / "nowhere.toml")
    else:
        usual.write_text("[targets.")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(setup.tmp / "relocated"))
    register(setup.personal)

    code, output = _run(capsys, *DEFAULT_SYNC, "--force")

    assert code == 3, output
    assert "cannot tell whether targets are declared in the usual loadout folder" in output
    assert not setup.default_files()


def test_a_relocated_default_syncs_when_there_is_no_usual_targets_file(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    (config_dir() / "targets.toml").unlink()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(setup.tmp / "relocated"))
    register(setup.personal)

    _ok(capsys, *DEFAULT_SYNC)

    assert "# personal" in (setup.home / ".claude" / "CLAUDE.md").read_text()


def test_init_global_compares_the_source_it_registers(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    overlapping = setup.homes["CLAUDE_CONFIG_DIR"].parent / "source"
    overlapping.mkdir(parents=True)
    _declare(
        (
            "work",
            setup.work,
            {**setup.homes, "CLAUDE_CONFIG_DIR": overlapping / "loadout" / "claude"},
        )
    )
    (config_dir() / "config.toml").unlink()
    _write(setup.home / ".claude" / "CLAUDE.md", "# kept\n")
    clean = setup.tmp / "clean"
    clean.mkdir()
    options = ("--harness", "claude", "--yes")

    code, output = _run(capsys, "init", "global", str(overlapping), *options)

    assert code == 3, output
    assert "overlaps target work's home" in output
    assert not (config_dir() / "config.toml").exists()
    register(overlapping / "loadout")
    _ok(capsys, "init", "global", str(clean), "--registration", "replace", *options)


def _project(folder: Path) -> Path:
    _write(folder / "loadout" / "config.toml", 'harnesses = ["claude"]\n')
    return folder


def _default_writes_into_the_later_targets_home(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> Path:
    literal = setup.homes["CLAUDE_CONFIG_DIR"] / "NOTES.md"
    _source(
        setup.personal,
        "personal",
        extra=f'\n[instructions.literal]\ndestinations = ["{literal}"]\norder = ["work"]\n',
    )
    (config_dir() / "targets.toml").unlink()
    _ok(capsys, *DEFAULT_SYNC)
    setup.declare()
    return literal


@pytest.mark.parametrize("pruned_by", ["project-sync", "personal-retirement", "stealth-clones"])
def test_pruning_keeps_what_a_moved_default_source_wrote(
    setup: Setup, capsys: pytest.CaptureFixture[str], pruned_by: str
) -> None:
    literal = _default_writes_into_the_later_targets_home(setup, capsys)
    records, written = setup.default_records(), literal.read_bytes()
    setup.personal.rename(setup.tmp / "moved-away")
    project = _project(setup.tmp / "project")
    prune = {
        "project-sync": lambda: main(["sync", "--root", str(project)]),
        "personal-retirement": lambda: commands.retire_personal(project),
        "stealth-clones": lambda: stealth_commands.adopted_clones([]),
    }[pruned_by]

    prune()
    capsys.readouterr()
    code, output = _run(capsys, *TARGET_SYNC, "--force")

    assert code == 3, output
    assert f"names {literal}" in output
    assert literal.read_bytes() == written
    assert records.items() <= setup.default_records().items()
    assert not setup.target_record().exists()


@pytest.mark.parametrize("registered", ["elsewhere", "nothing", "a-link-now-gone"])
def test_pruning_keeps_those_claims_whatever_is_registered(
    setup: Setup, capsys: pytest.CaptureFixture[str], registered: str
) -> None:
    link = setup.tmp / "registered"
    link.symlink_to(setup.personal)
    if registered == "a-link-now-gone":
        register(link)
    literal = _default_writes_into_the_later_targets_home(setup, capsys)
    written = literal.read_bytes()
    setup.personal.rename(setup.tmp / "moved-away")
    if registered == "elsewhere":
        register(setup.tmp / "not-cloned-yet")
    elif registered == "nothing":
        (config_dir() / "config.toml").unlink()
    else:
        link.unlink()

    prune_vanished()
    code, output = _run(capsys, *TARGET_SYNC, "--force")

    assert code == 3, output
    assert f"names {literal}" in output
    assert literal.read_bytes() == written


@pytest.mark.parametrize("config", ["invalid", "dangling"])
def test_pruning_deletes_nothing_when_the_registered_source_is_unknown(
    setup: Setup, capsys: pytest.CaptureFixture[str], config: str
) -> None:
    _ok(capsys, *DEFAULT_SYNC)
    records = setup.default_records()
    setup.personal.rename(setup.tmp / "moved-away")
    path = config_dir() / "config.toml"
    if config == "invalid":
        path.write_text("source = [")
    else:
        path.unlink()
        path.symlink_to(setup.tmp / "nowhere.toml")

    prune_vanished()

    assert setup.default_records() == records


def test_pruning_keeps_a_registered_source_named_through_a_link(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    link = setup.tmp / "registered"
    link.symlink_to(setup.personal)
    register(link)
    _ok(capsys, *DEFAULT_SYNC)
    records = setup.default_records()
    setup.personal.rename(setup.tmp / "moved-away")

    prune_vanished()

    assert setup.default_records() == records


@pytest.mark.parametrize("command", ["init", "sync"])
def test_another_loadout_folder_cannot_write_into_the_usual_ones_targets(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    _ok(capsys, *TARGET_SYNC)
    files = setup.target_files()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(setup.tmp / "separate-account"))
    for variable, home in setup.homes.items():
        monkeypatch.setenv(variable, str(home))
    (setup.tmp / "adopted").mkdir()
    if command == "sync":
        register(setup.personal)
    argv = {
        "init": ("init", "global", str(setup.tmp / "adopted"), "--harness", "claude", "--yes"),
        "sync": (*DEFAULT_SYNC, "--force"),
    }[command]

    code, output = _run(capsys, *argv)

    assert code == 3, output
    assert "XDG_CONFIG_HOME selects " in output
    assert setup.target_files() == files


def test_a_dangling_usual_loadout_folder_is_not_an_absent_targets_file(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    usual = config_dir()
    usual.rename(setup.tmp / "kept-config")
    usual.symlink_to(setup.tmp / "unmounted")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(setup.tmp / "relocated"))
    register(setup.personal)

    code, output = _run(capsys, *DEFAULT_SYNC, "--force")

    assert code == 3, output
    assert "is a link to a file that does not exist" in output
    assert not setup.default_files()


def test_check_of_a_root_from_another_loadout_folder_says_why(
    setup: Setup, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(setup.tmp / "xdg-home"))

    code, output = _run(capsys, "check", "--root", str(setup.personal))

    assert code == 3, output
    assert "XDG_CONFIG_HOME selects " in output


@pytest.mark.parametrize("kept", ["newer-version", "entry-without-a-kind"])
def test_pruning_keeps_a_record_it_cannot_interpret(
    setup: Setup, capsys: pytest.CaptureFixture[str], kept: str
) -> None:
    literal = _default_writes_into_the_later_targets_home(setup, capsys)
    (record,) = (config_dir() / "written").glob("*.json")
    document = json.loads(record.read_text())
    if kept == "newer-version":
        document["version"] = 99
    else:
        document["written"] = {str(literal): {}}
    record.write_text(json.dumps(document))
    written = literal.read_bytes()
    setup.personal.rename(setup.tmp / "moved-away")

    prune_vanished()
    code, output = _run(capsys, *TARGET_SYNC, "--force")

    assert record.is_file()
    assert code == 3, output
    assert literal.read_bytes() == written


def test_a_moved_sources_leftovers_are_still_reported_as_unmanaged(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    (config_dir() / "targets.toml").unlink()
    _ok(capsys, *DEFAULT_SYNC)
    moved = setup.tmp / "moved"
    setup.personal.rename(moved)
    shutil.rmtree(moved / "skills" / "shared")
    register(moved)

    synced = _ok(capsys, *DEFAULT_SYNC)
    code, checked = _run(capsys, "check", "--global")

    assert "skills/shared" in synced
    assert "not written by loadout" in synced
    assert code == 1, checked


def test_a_moved_sources_record_claims_nothing_from_a_stealth_source(
    setup: Setup, capsys: pytest.CaptureFixture[str]
) -> None:
    (config_dir() / "targets.toml").unlink()
    _ok(capsys, *DEFAULT_SYNC)
    written = setup.home / ".claude" / "CLAUDE.md"
    assert written in foreign_claims(setup.tmp / "stealth").paths
    setup.personal.rename(setup.tmp / "moved-away")

    prune_vanished()

    assert written not in foreign_claims(setup.tmp / "stealth").paths
