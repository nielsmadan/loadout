from __future__ import annotations

import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from fixture_root import PROJECT_HARNESSES, build_project_root, build_root

PASSTHROUGH_ENV = frozenset(
    {
        "PATH",
        "LANG",
        "LC_ALL",
        "LC_CTYPE",
        "TMPDIR",
        "TMP",
        "TEMP",
        "LOADOUT_QA_REPORT_DIR",
    }
)


def _set_home(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))


def pytest_sessionstart(session: pytest.Session) -> None:
    session_home = TemporaryDirectory(prefix="loadout-test-home-")
    session.config.add_cleanup(session_home.cleanup)
    isolation = pytest.MonkeyPatch()
    session.config.add_cleanup(isolation.undo)
    for variable in tuple(os.environ):
        if variable not in PASSTHROUGH_ENV:
            isolation.delenv(variable)
    _set_home(isolation, Path(session_home.name))
    isolation.setenv("GIT_CONFIG_NOSYSTEM", "1")
    isolation.setenv("GIT_TERMINAL_PROMPT", "0")


@pytest.fixture(autouse=True)
def fake_home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Give each test its own home and Git configuration."""
    home = tmp_path_factory.mktemp("home")
    _set_home(monkeypatch, home)
    return home


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return build_root(tmp_path)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return build_project_root(tmp_path)


@pytest.fixture
def bare_project(project: Path) -> Path:
    """The project fixture with its vendored kit stripped out.

    The shared fixture carries one so the expected output proves a kit
    reaches the generated files at all. A test about a kit *arriving* has to
    start from none, or it is asserting against a kit it did not put there.
    """
    shutil.rmtree(project / "loadout" / "kits")
    quoted = ", ".join(f'"{harness}"' for harness in PROJECT_HARNESSES)
    (project / "loadout" / "config.toml").write_text(f"harnesses = [{quoted}]\n", encoding="utf-8")
    return project
