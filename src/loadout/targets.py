"""Named global targets: `targets.toml` beside the machine config, each with its own
source, profile and harness homes (ADR 0067)."""

from __future__ import annotations

import os
import re
import tomllib
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .errors import LoadoutError
from .harnesses import DERIVED_DEFAULTS
from .machine import config_dir, state_dir
from .stealth_lock import same_path

TARGETS_NAME = "targets.toml"

# Refuses a write or retirement that is not the running configuration's.
Enforce = Callable[[Iterable[Path], Iterable[Path]], object]

# The variables loadout's destination templates relocate a harness by.
RELOCATION_VARIABLES = (
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "PI_CODING_AGENT_DIR",
    "CURSOR_CONFIG_DIR",
    "XDG_CONFIG_HOME",
    "FACTORY_HOME_OVERRIDE",
)

# Where an unrelocated harness keeps its configuration, all the default configuration's.
NATIVE_HOMES = (
    ".claude",
    ".claude.json",
    ".codex",
    ".agents",
    ".pi",
    ".cursor",
    ".gemini",
    ".factory",
    ".config/opencode",
    ".config/devin",
    ".config/cursor",
)

_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")


@dataclass(frozen=True)
class Target:
    name: str
    source: Path
    profile: str
    env: Mapping[str, Path]

    @property
    def homes(self) -> tuple[Path, ...]:
        return tuple(declared_home(variable, value) for variable, value in self.env.items())

    def environment(self, base: Mapping[str, str]) -> dict[str, str]:
        """What this target's destinations resolve against: `base` with every harness
        relocation dropped, then the target's own."""
        kept = {name: value for name, value in base.items() if name not in RELOCATION_VARIABLES}
        return {**kept, **{name: str(value) for name, value in self.env.items()}}


def declared_home(variable: str, value: Path) -> Path:
    """The folder a target writes when it sets `variable` to `value`."""
    return value / ".factory" if variable == "FACTORY_HOME_OVERRIDE" else value


def default_homes(variable: str, value: Path) -> tuple[Path, ...]:
    """The harness homes the default configuration has when `variable` is `value`."""
    if variable != "XDG_CONFIG_HOME":
        return (declared_home(variable, value),)
    derived = (name for base, name in DERIVED_DEFAULTS.values() if base == variable)
    return tuple(value / name for name in ("opencode", "devin", *derived))


def targets_path(env: Mapping[str, str] | None = None) -> Path:
    return config_dir(env) / TARGETS_NAME


def load_targets(env: Mapping[str, str] | None = None) -> dict[str, Target]:
    """Every declared target, isolated from the native homes and each other, or none when
    there is no targets file. Any invalid entry fails the whole file: its homes are what
    every other configuration must stay out of."""
    environ = os.environ if env is None else env
    path = targets_path(environ)
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except FileNotFoundError:
        for part in (path, *path.parents):
            if part.is_symlink() and not part.exists():
                raise LoadoutError(f"{part}: is a link to a file that does not exist") from None
        return {}
    except UnicodeDecodeError as error:
        raise LoadoutError(f"{path}: not UTF-8: {error.reason}") from error
    except tomllib.TOMLDecodeError as error:
        raise LoadoutError(f"{path}: invalid TOML: {error}") from error
    except OSError as error:
        raise LoadoutError(f"{path}: cannot be read: {error.strerror or error}") from error
    if unknown := sorted(set(data) - {"targets"}):
        raise LoadoutError(f"{path}: unknown key(s) {', '.join(unknown)}")
    declared = data.get("targets", {})
    if not isinstance(declared, dict):
        raise LoadoutError(f"{path}: targets must be a table of [targets.NAME] tables")
    home = environ.get("HOME") or str(Path.home())
    targets = {name: _target(path, name, raw, home) for name, raw in declared.items()}
    _require_isolated(path, targets, Path(home), environ)
    return targets


def _target(path: Path, name: str, raw: object, home: str) -> Target:
    label = f"{path}: targets.{name}"
    if not _NAME.fullmatch(name):
        raise LoadoutError(
            f"{path}: target name {name!r} must be 1 to 64 lowercase letters, digits, `_` "
            "or `-`, starting with a letter or digit"
        )
    if not isinstance(raw, dict):
        raise LoadoutError(f"{label}: must be a table")
    if unknown := sorted(set(raw) - {"source", "profile", "env"}):
        raise LoadoutError(f"{label}: unknown key(s) {', '.join(unknown)}")
    profile = raw.get("profile", "default")
    if not isinstance(profile, str) or not profile:
        raise LoadoutError(f"{label}: profile must be a non-empty string")
    env = raw.get("env")
    if not isinstance(env, dict) or not env:
        raise LoadoutError(f"{label}: env must be a non-empty table naming the target's homes")
    if unknown := sorted(set(env) - set(RELOCATION_VARIABLES)):
        raise LoadoutError(
            f"{label}.env: unknown variable(s) {', '.join(unknown)} "
            f"(known: {', '.join(RELOCATION_VARIABLES)})"
        )
    return Target(
        name=name,
        source=_absolute(raw.get("source"), f"{label}: source", home),
        profile=profile,
        env={
            variable: _absolute(env[variable], f"{label}.env.{variable}", home) for variable in env
        },
    )


def _absolute(value: object, label: str, home: str) -> Path:
    if not isinstance(value, str) or not value:
        raise LoadoutError(f"{label} must be a non-empty string naming a directory")
    expanded = home + value[1:] if value == "~" or value.startswith("~/") else value
    found = Path(expanded)
    if not found.is_absolute() or ".." in found.parts:
        raise LoadoutError(f"{label}: {value!r} must be an absolute or ~/ path with no '..'")
    return found


def _require_isolated(
    path: Path, targets: Mapping[str, Target], home: Path, environ: Mapping[str, str]
) -> None:
    reserved = [
        *((home / relative, f"the native home {home / relative}") for relative in NATIVE_HOMES),
        (config_dir(environ), f"loadout's configuration folder {config_dir(environ)}"),
        (state_dir(environ), f"loadout's state folder {state_dir(environ)}"),
    ]
    taken = [(resolved(place), owner) for place, owner in reserved]
    for name, target in targets.items():
        homes = [resolved(place) for place in target.homes]
        sources = [
            (resolved(other.source), f"target {other.name}'s source {other.source}")
            for other in targets.values()
        ]
        for place in homes:
            for other, owner in (*taken, *sources):
                if overlaps(place, other):
                    raise LoadoutError(f"{path}: targets.{name}: home {place} overlaps {owner}")
        taken += [(place, f"target {name}'s home {place}") for place in homes]


def resolved(path: Path) -> Path:
    return Path(os.path.realpath(path))


def locations(path: Path) -> tuple[Path, ...]:
    """Where a write through `path` lands: the file it names, and the entry itself, which
    a replace or an unlink changes when it is a link."""
    entry = resolved(path.parent) / path.name
    return tuple(dict.fromkeys((resolved(path), entry)))


def _fold(name: str) -> str:
    return unicodedata.normalize("NFD", name).casefold()


def _exists(path: Path) -> bool:
    try:
        path.stat()
    except OSError:
        return False
    return True


def overlaps(left: Path, right: Path) -> bool:
    """Whether either of two resolved paths is the other or inside it."""
    return is_inside(left, right) or is_inside(right, left)


def is_inside(path: Path, root: Path) -> bool:
    """Whether `path` is `root` or inside it, both already resolved. Compared by file
    identity as far as `root` exists and by case-folded name below that, so another
    spelling of one folder is still that folder."""
    anchor = next((place for place in (root, *root.parents) if _exists(place)), None)
    if anchor is None:
        return path.is_relative_to(root)
    tail = tuple(map(_fold, root.relative_to(anchor).parts))
    for candidate in (path, *path.parents):
        if _exists(candidate) and os.path.samefile(candidate, anchor):
            rest = path.relative_to(candidate).parts
            if tuple(map(_fold, rest[: len(tail)])) == tail:
                return True
    return False


Identity = tuple[object, ...]


def identities(path: Path) -> frozenset[Identity]:
    """What names the file at `path`, present or not, so two spellings of it share one."""
    found: set[Identity] = set()
    for place in locations(path):
        found.add(("path", *map(_fold, place.parts)))
        try:
            parent = place.parent.stat()
        except OSError:
            continue
        found.add(("entry", parent.st_dev, parent.st_ino, _fold(place.name)))
    try:
        status = path.stat()
    except OSError:
        return frozenset(found)
    return frozenset({*found, ("inode", status.st_dev, status.st_ino)})


def target_of_source(root: Path, targets: Iterable[Target]) -> tuple[str, ...]:
    return tuple(target.name for target in targets if same_path(target.source, root))
