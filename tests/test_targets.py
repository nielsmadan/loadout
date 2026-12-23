"""Reading `targets.toml`, and whether one path lies inside another (ADR 0067)."""

from __future__ import annotations

from pathlib import Path

import pytest

from loadout.errors import LoadoutError
from loadout.harnesses import DERIVED_DEFAULTS
from loadout.targets import default_homes, is_inside, load_targets

VALID = """\
[targets.work]
source = "~/work-source"
[targets.work.env]
CODEX_HOME = "~/homes/codex"
FACTORY_HOME_OVERRIDE = "~/homes/factory"
"""


def _load(tmp_path: Path, text: str) -> object:
    config = tmp_path / "config" / "loadout"
    config.mkdir(parents=True)
    (config / "targets.toml").write_text(text, encoding="utf-8")
    environ = {"HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path / "config")}
    return load_targets(environ)


def test_a_target_takes_the_default_profile_and_the_folders_it_writes(tmp_path: Path) -> None:
    targets = load_targets({"HOME": str(tmp_path)})
    assert targets == {}

    (found,) = _load(tmp_path, VALID).values()  # type: ignore[attr-defined]

    assert (found.name, found.source, found.profile) == (
        "work",
        tmp_path / "work-source",
        "default",
    )
    assert found.homes == (tmp_path / "homes/codex", tmp_path / "homes/factory/.factory")
    assert found.environment({"CLAUDE_CONFIG_DIR": "/elsewhere", "PATH": "/bin"}) == {
        "PATH": "/bin",
        "CODEX_HOME": str(tmp_path / "homes/codex"),
        "FACTORY_HOME_OVERRIDE": str(tmp_path / "homes/factory"),
    }


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("targets.work", 'targets."../work"', "target name '../work' must be"),
        ("targets.work", "targets.Work", "target name 'Work' must be"),
        ('source = "~/work-source"', 'source = "relative"', "absolute or ~/ path"),
        ('source = "~/work-source"', 'source = "~/a/../b"', "with no '..'"),
        ("source =", "sauce =", "unknown key(s) sauce"),
        ("CODEX_HOME", "CODEX_HOEM", "unknown variable(s) CODEX_HOEM"),
        ('CODEX_HOME = "~/homes/codex"', 'CODEX_HOME = ""', "non-empty string"),
        ("[targets.work]", "[other]\n[targets.work]", "unknown key(s) other"),
        (VALID, '[targets.work]\nsource = "~/s"\n', "env must be a non-empty table"),
        (VALID, "[targets", "invalid TOML"),
    ],
)
def test_an_invalid_targets_file_is_refused(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    text = VALID.replace(old, new)

    with pytest.raises(LoadoutError) as refused:
        _load(tmp_path, text)

    assert message in str(refused.value)


def test_is_inside_compares_folders_by_identity_and_missing_names_without_case(
    tmp_path: Path,
) -> None:
    real = tmp_path.resolve()
    (real / "home").mkdir()

    assert is_inside(real / "home" / "new" / "file", real / "home")
    assert is_inside(real / "home" / "NEW" / "file", real / "home" / "new")
    assert is_inside(real / "home", real / "home")
    assert not is_inside(real / "home-two", real / "home")
    assert not is_inside(real / "home", real / "home" / "new")


@pytest.mark.parametrize(("variable", "derived"), DERIVED_DEFAULTS.items())
def test_a_relocation_covers_every_home_derived_from_it(
    variable: str, derived: tuple[str, str], tmp_path: Path
) -> None:
    base, name = derived

    assert tmp_path / name in default_homes(base, tmp_path), variable
