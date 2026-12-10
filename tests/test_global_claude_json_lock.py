from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import pytest

import loadout
from loadout import stealth_lock
from registration import register

pytestmark = pytest.mark.integration


def _source(root: Path) -> Path:
    root.mkdir()
    (root / "mcp.toml").write_text('[docs]\ntransport = "stdio"\ncommand = "docs-mcp"\n')
    (root / "loadout.toml").write_text(
        '[[source]]\nname = "s"\npath = "."\n\n[claude]\nmcp = true\n'
    )
    return register(root)


def _add_server(root: Path) -> None:
    with (root / "mcp.toml").open("a") as handle:
        handle.write('\n[more]\ntransport = "stdio"\ncommand = "more-mcp"\n')


def test_a_global_sync_waits_for_claudes_lock_then_fails_without_writing(
    tmp_path: Path, fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = _source(tmp_path / "source")
    assert loadout.main(["sync", "--root", str(root)]) == 0
    document = fake_home / ".claude.json"
    before = document.read_bytes()
    _add_server(root)
    lock_dir = Path(f"{document}.lock")
    lock_dir.mkdir()
    monkeypatch.setattr(stealth_lock, "HARNESS_LOCK_WAIT_SECONDS", 0.3)
    capsys.readouterr()

    started = time.monotonic()
    assert loadout.main(["sync", "--root", str(root)]) == 3
    elapsed = time.monotonic() - started

    assert 0.3 <= elapsed < 10
    assert str(lock_dir) in capsys.readouterr().err
    assert document.read_bytes() == before
    assert lock_dir.is_dir()


def test_a_global_sync_writes_claude_json_and_leaves_no_lock_directory(
    tmp_path: Path, fake_home: Path
) -> None:
    root = _source(tmp_path / "source")
    assert loadout.main(["sync", "--root", str(root)]) == 0
    document = fake_home / ".claude.json"
    before = document.read_bytes()
    _add_server(root)

    assert loadout.main(["sync", "--root", str(root)]) == 0

    assert b"more-mcp" in document.read_bytes()
    assert document.read_bytes() != before
    assert not Path(f"{document}.lock").exists()


def test_a_symlinked_claude_json_is_locked_beside_the_link_not_its_target(
    tmp_path: Path, fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = _source(tmp_path / "source")
    assert loadout.main(["sync", "--root", str(root)]) == 0
    link = fake_home / ".claude.json"
    target = tmp_path / "elsewhere" / "claude-state.json"
    target.parent.mkdir()
    link.rename(target)
    link.symlink_to(target)
    before = target.read_bytes()
    _add_server(root)
    lock_dir = Path(f"{link}.lock")
    lock_dir.mkdir()
    monkeypatch.setattr(stealth_lock, "HARNESS_LOCK_WAIT_SECONDS", 0.3)
    capsys.readouterr()

    assert loadout.main(["sync", "--root", str(root)]) == 3

    assert str(lock_dir) in capsys.readouterr().err
    assert target.read_bytes() == before
    assert not Path(f"{target}.lock").exists()


def test_a_sync_that_retires_the_global_claude_json_output_waits_for_claudes_lock(
    tmp_path: Path, fake_home: Path, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    root = _source(tmp_path / "source")
    assert loadout.main(["sync", "--root", str(root)]) == 0
    document = fake_home / ".claude.json"
    before = document.read_bytes()
    assert b"docs-mcp" in before
    (root / "loadout.toml").write_text(
        '[[source]]\nname = "s"\npath = "."\n\n[claude]\nmcp = false\n'
    )
    lock_dir = Path(f"{document}.lock")
    lock_dir.mkdir()
    monkeypatch.setattr(stealth_lock, "HARNESS_LOCK_WAIT_SECONDS", 0.3)
    capsys.readouterr()

    assert loadout.main(["sync", "--root", str(root)]) == 3

    assert str(lock_dir) in capsys.readouterr().err
    assert document.read_bytes() == before
    assert lock_dir.is_dir()


def test_a_claude_config_dir_that_does_not_exist_yet_is_created_and_written(
    tmp_path: Path, fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_dir = tmp_path / "claude-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config_dir))
    root = _source(tmp_path / "source")

    assert loadout.main(["sync", "--root", str(root)]) == 0

    assert "docs" in (config_dir / ".claude.json").read_text(encoding="utf-8")
    assert not (config_dir / ".claude.json.lock").exists()


def _servers(home: Path) -> list[str]:
    return sorted(json.loads((home / ".claude.json").read_text(encoding="utf-8"))["mcpServers"])


def test_a_lock_untouched_past_claudes_stale_time_is_taken_over_with_a_note(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _source(tmp_path / "source")
    assert loadout.main(["sync", "--root", str(root)]) == 0
    _add_server(root)
    lock_dir = Path(f"{fake_home / '.claude.json'}.lock")
    lock_dir.mkdir()
    abandoned = time.time() - 30
    os.utime(lock_dir, (abandoned, abandoned))
    capsys.readouterr()

    assert loadout.main(["sync", "--root", str(root)]) == 0

    note = re.compile(
        rf"note: took over {re.escape(str(lock_dir))}, untouched for 3\d s; "
        "the session that held it is gone"
    )
    assert any(note.fullmatch(line) for line in capsys.readouterr().err.splitlines())
    assert _servers(fake_home) == ["docs", "more"]
    assert not lock_dir.exists()


def test_a_lock_its_holder_keeps_refreshing_is_waited_on_and_never_taken_over(
    tmp_path: Path,
    fake_home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _source(tmp_path / "source")
    assert loadout.main(["sync", "--root", str(root)]) == 0
    _add_server(root)
    lock_dir = Path(f"{fake_home / '.claude.json'}.lock")
    lock_dir.mkdir()
    monkeypatch.setattr(stealth_lock, "HARNESS_LOCK_STALE_SECONDS", 0.5)
    monkeypatch.setattr(stealth_lock, "HARNESS_LOCK_WAIT_SECONDS", 1.5)
    done = threading.Event()

    def refresh() -> None:
        while not done.wait(0.1):
            os.utime(lock_dir)

    holder = threading.Thread(target=refresh)
    holder.start()
    capsys.readouterr()
    try:
        started = time.monotonic()
        assert loadout.main(["sync", "--root", str(root)]) == 3
        elapsed = time.monotonic() - started
    finally:
        done.set()
        holder.join()

    assert elapsed >= 1.5
    captured = capsys.readouterr()
    assert f"Claude Code holds {lock_dir}" in captured.err
    assert "took over" not in captured.err
    assert _servers(fake_home) == ["docs"]
    assert lock_dir.is_dir()


def test_a_young_lock_released_during_the_wait_is_waited_out(
    tmp_path: Path,
    fake_home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = _source(tmp_path / "source")
    assert loadout.main(["sync", "--root", str(root)]) == 0
    _add_server(root)
    lock_dir = Path(f"{fake_home / '.claude.json'}.lock")
    lock_dir.mkdir()
    found_held: list[bool] = []
    take_over = stealth_lock._take_over_if_abandoned

    def watched(path: Path) -> bool:
        found_held.append(path.is_dir())
        return take_over(path)

    monkeypatch.setattr(stealth_lock, "_take_over_if_abandoned", watched)
    release = threading.Timer(0.5, lock_dir.rmdir)
    release.start()
    capsys.readouterr()
    try:
        started = time.monotonic()
        assert loadout.main(["sync", "--root", str(root)]) == 0
        elapsed = time.monotonic() - started
    finally:
        release.join()

    assert elapsed >= 0.5
    assert found_held[0] is True
    assert "took over" not in capsys.readouterr().err
    assert _servers(fake_home) == ["docs", "more"]
    assert not lock_dir.exists()
