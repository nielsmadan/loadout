"""What one global run may write and retire, so the default configuration and every named
target stay out of each other's files (ADR 0067). Nothing here is answered by `--force`."""

from __future__ import annotations

import contextlib
import os
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from .destinations import resolve_destination
from .emit import RenderContext, render_global
from .errors import LoadoutError
from .machine import (
    MachineConfig,
    Registration,
    config_dir,
    load_machine_config,
    machine_config_path,
    registered_at,
)
from .manifest import MANIFEST_NAME
from .output import output_record_paths
from .personal import PersonalTier
from .stealth_lock import global_lock, same_path
from .targets import (
    NATIVE_HOMES,
    RELOCATION_VARIABLES,
    Identity,
    Target,
    declared_home,
    default_homes,
    identities,
    is_inside,
    load_targets,
    locations,
    overlaps,
    resolved,
    targets_path,
)
from .written import legible_destinations, written_state_path

_SHOWN = 8


def global_write(*, required: bool = False) -> contextlib.AbstractContextManager[None]:
    """The lock every global write takes; once targets are declared it is never skipped."""
    return global_lock(config_dir(), required=required or targets_path().exists())


def _owner(places: Iterable[Path], homes: Iterable[tuple[Path, str]]) -> str | None:
    """Whose home holds one of `places`."""
    places = tuple(places)
    return next(
        (owner for home, owner in homes if any(is_inside(place, home) for place in places)), None
    )


def _gone(path: Path) -> bool:
    """Whether there is nothing at `path`. One that cannot be looked at is still there."""
    try:
        path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


@dataclass(frozen=True)
class Isolation:
    label: str
    # The only folders this configuration writes into; None for the default, which may
    # write anywhere but into a target's.
    own: tuple[Path, ...] | None = None
    foreign: tuple[tuple[Path, str], ...] = ()
    claimed: Mapping[Identity, str] = field(default_factory=dict)
    # The harness homes the environment relocates the default configuration into.
    relocated: tuple[Path, ...] = ()
    advice: str = ""

    def _outside(self, path: Path) -> bool:
        return self.own is not None and not all(
            any(is_inside(place, home) for home in self.own) for place in locations(path)
        )

    def refusal(self, path: Path) -> str | None:
        if self._outside(path):
            return f"{path} is outside {self.label}'s homes"
        if owner := _owner(locations(path), self.foreign):
            return f"{path} is inside {owner}"
        if found := next(
            (self.claimed[key] for key in identities(path) if key in self.claimed), None
        ):
            return f"{path} is recorded by {found}"
        return None

    def enforce(self, writes: Iterable[Path], orphans: Iterable[Path]) -> frozenset[Path]:
        """Refuse before anything is written when an output, or a retirement that would
        change a file, is not this configuration's. Returns the refused orphans already
        gone, which are forgotten without being touched."""
        writes, orphans = tuple(writes), tuple(orphans)
        refused = [reason for path in writes if (reason := self.refusal(path)) is not None]
        stale = {path: reason for path in orphans if (reason := self.refusal(path)) is not None}
        present = tuple(path for path in orphans if not _gone(path))
        refused += _overlapping_homes(self.relocated, (*writes, *present), self.foreign)
        refused += [
            f"{reason}, so it cannot be retired; move or delete it yourself"
            for path, reason in stale.items()
            if path in present
        ]
        if refused:
            shown = "\n  ".join(sorted(refused)[:_SHOWN])
            more = f"\n  and {len(refused) - _SHOWN} more" if len(refused) > _SHOWN else ""
            advice = (
                self.advice
                or f"Give each configuration its own destinations (see {targets_path()})."
            )
            raise LoadoutError(
                f"{self.label} would write outside what belongs to it, so nothing was "
                f"written:\n  {shown}{more}\n{advice}"
            )
        return frozenset(path for path in stale if path not in present)


def _expanded(value: str) -> Path:
    """A variable's folder, with `~` read as the destination templates read it."""
    try:
        return Path(value).expanduser()
    except RuntimeError:
        return Path(value)


def _harness_homes(environ: Mapping[str, str]) -> tuple[Path, ...]:
    """Each harness home a relocation in `environ` names."""
    return tuple(
        home
        for variable in RELOCATION_VARIABLES
        if (value := environ.get(variable))
        for home in default_homes(variable, _expanded(value))
    )


def _overlapping_homes(
    relocated: Iterable[Path], used: Iterable[Path], foreign: Iterable[tuple[Path, str]]
) -> list[str]:
    """A relocated home the default writes into overlaps a target's home whichever of the
    two holds the other."""
    relocated, foreign = tuple(relocated), tuple(foreign)
    if not relocated or not foreign:
        return []
    places = tuple(place for path in used for place in locations(path))
    return [
        f"the default configuration's home {home} overlaps {owner}"
        for home in relocated
        if any(is_inside(place, resolved(home)) for place in places)
        for taken, owner in foreign
        if overlaps(resolved(home), taken)
    ]


@dataclass(frozen=True)
class Scope:
    """The configuration a global run belongs to: the default, or one named target."""

    target: str | None = None
    environ: Mapping[str, str] | None = None
    isolation: Isolation | None = None

    @property
    def sync(self) -> str:
        return "loadout sync" if self.target is None else f"loadout sync --target {self.target}"

    def context(
        self, registration: Callable[[], Registration], personal: PersonalTier
    ) -> RenderContext:
        if self.environ is None:
            return RenderContext(registration=registration, personal=personal)
        return RenderContext(
            destination=partial(resolve_destination, environ=self.environ),
            registration=registration,
            personal=personal,
            target=self.target,
            environ=self.environ,
        )

    def advise(self, text: str) -> str:
        """`text` with each sync command it suggests naming this configuration's."""
        return text.replace("`loadout sync", f"`{self.sync}")


def _record_files(folder: Path) -> tuple[Path, ...]:
    """Every record in `folder`, refusing one that cannot be listed rather than reading
    it as empty."""
    try:
        names = os.listdir(folder)
    except FileNotFoundError:
        return ()
    except OSError as error:
        raise LoadoutError(
            f"{folder}: cannot be listed ({error.strerror}), so what its records own is unknown "
            "and nothing was written"
        ) from None
    return tuple(folder / name for name in sorted(names) if name.endswith(".json"))


def _destinations(record: Path) -> tuple[Path, ...]:
    """What `record` names, none when there is no record, refusing one that cannot say."""
    if _gone(record):
        return ()
    recorded = legible_destinations(record)
    if recorded is None:
        raise LoadoutError(
            f"the record {record} cannot be read, so what it owns is unknown and nothing was "
            "written; delete it if its configuration no longer writes there"
        )
    return recorded


def _claims(records: Iterable[tuple[Path, str]]) -> dict[Identity, str]:
    return {
        key: owner
        for record, owner in records
        for path in _destinations(record)
        for key in identities(path)
    }


def _target_records(targets: Iterable[str]) -> list[tuple[Path, str]]:
    return [
        (written_state_path(Path(), target=name), f"target {name}'s record") for name in targets
    ]


def _homes(targets: Iterable[Target]) -> tuple[tuple[Path, str], ...]:
    return tuple(
        (resolved(home), f"target {target.name}'s home {home}")
        for target in targets
        for home in target.homes
    )


def _record_places() -> tuple[tuple[Path, str], ...]:
    """The files of loadout's own that a target's state lives in."""
    return (
        (resolved(config_dir() / "target-written"), "loadout's target records"),
        (resolved(targets_path()), "loadout's targets file"),
    )


def _pointing(homes: Iterable[tuple[Path, str]]) -> dict[str, str]:
    """Each harness variable pointing into a target's home, with whose."""
    homes = tuple(homes)
    return {
        variable: owner
        for variable in RELOCATION_VARIABLES
        if (value := os.environ.get(variable))
        if (owner := _owner((resolved(declared_home(variable, _expanded(value))),), homes))
    }


def _shown(pointing: Mapping[str, str]) -> str:
    return "; ".join(f"{variable} points into {owner}" for variable, owner in pointing.items())


def _unset(pointing: Iterable[str]) -> str:
    return "env " + " ".join(f"-u {variable}" for variable in pointing)


def _default_config() -> MachineConfig | None:
    path = machine_config_path()
    if path.is_symlink() and not path.exists():
        raise LoadoutError(f"{path}: is a link to a file that does not exist")
    return load_machine_config(path, require_source=False)


def _require_outside_source(source: Path, targets: Iterable[Target]) -> None:
    place = resolved(source)
    for home, owner in _homes(targets):
        if overlaps(place, home):
            raise LoadoutError(
                f"the default configuration's source {source} overlaps {owner}, so nothing "
                "was written; a target may not write into a configuration's source"
            )


def require_no_target_session() -> None:
    """With `XDG_CONFIG_HOME` selecting another loadout folder, as a target's session does,
    the targets declared in the usual one are not this run's to read, so nothing could keep
    it out of their homes."""
    if not os.environ.get("XDG_CONFIG_HOME"):
        return
    usual = {name: value for name, value in os.environ.items() if name != "XDG_CONFIG_HOME"}
    if same_path(config_dir(usual), config_dir()):
        return
    try:
        declared = load_targets(usual)
    except LoadoutError as error:
        raise LoadoutError(
            "cannot tell whether targets are declared in the usual loadout folder, which "
            f"XDG_CONFIG_HOME selects away from, so nothing was written: {error}"
        ) from error
    if declared:
        raise LoadoutError(
            f"XDG_CONFIG_HOME selects {config_dir()} as loadout's folder while targets are "
            f"declared in {targets_path(usual)}, so this run cannot be kept out of their "
            "homes and nothing was written; run the command again with "
            "`env -u XDG_CONFIG_HOME`"
        )


def default_scope(registering: Path | None = None) -> Scope:
    """What a default run may write; `registering` is the source `init` is about to register,
    compared in place of the one registered now."""
    require_no_target_session()
    targets = load_targets()
    if not targets:
        return Scope()
    _require_separate_records()
    for name in targets:
        _require_own_record(name)
    source = registering
    if source is None and (config := _default_config()) is not None:
        source = config.source
    if source is not None:
        _require_outside_source(source, targets.values())
    homes = _homes(targets.values())
    pointing = _pointing(homes)
    advice = (
        f"{_shown(pointing)}: run this with the default configuration's own values of these "
        f"variables (when it uses the usual homes, after `{_unset(pointing)}`)."
        if pointing
        else ""
    )
    return Scope(
        isolation=Isolation(
            "the default configuration",
            foreign=(*homes, *_record_places()),
            claimed=_claims(_target_records(targets)),
            relocated=_harness_homes(os.environ),
            advice=advice,
        )
    )


def target_scope(name: str, command: str) -> tuple[Target, Scope, tuple[str, ...]]:
    """The named target, what it may write, and notes on what could not be compared."""
    require_no_target_session()
    targets = load_targets()
    target = targets.get(name)
    if target is None:
        declared = ", ".join(sorted(targets)) or "none"
        raise LoadoutError(f"no target {name!r} in {targets_path()} (declared targets: {declared})")
    if not (target.source / MANIFEST_NAME).is_file():
        raise LoadoutError(f"target {name}: source {target.source} holds no {MANIFEST_NAME}")
    _require_own_record(name)
    _require_separate_records()
    notes = _require_default_outside(target, targets.values(), command)
    records = [
        *((record, f"the record {record}") for record in _record_files(config_dir() / "written")),
        *_target_records(other for other in targets if other != name),
    ]
    isolation = Isolation(
        f"target {name}",
        own=tuple(map(resolved, target.homes)),
        claimed=_claims(records),
        advice=(
            f"A target writes only into the homes targets.{name}.env names in {targets_path()}: "
            "add a harness's variable there or drop it from the source. Delete a record whose "
            "configuration no longer writes there."
        ),
    )
    return target, Scope(name, target.environment(os.environ), isolation), notes


def _require_separate_records() -> None:
    """The default's records and the targets' are never one folder under two names."""
    default, named = config_dir() / "written", config_dir() / "target-written"
    with contextlib.suppress(FileNotFoundError):
        if os.path.samefile(default, named):
            raise LoadoutError(
                f"{default} and {named} are the same folder, so one configuration's records "
                "would be the other's, and nothing was written; separate them"
            )


def _require_own_record(name: str) -> None:
    """A target's record is its own plain file, never another configuration's by a link."""
    record = written_state_path(Path(), target=name)
    aliased = record.parent.is_symlink() or record.is_symlink()
    if not aliased and record.exists():
        aliased = not record.is_file() or record.stat().st_nlink > 1
    if aliased:
        raise LoadoutError(
            f"target {name}: its record {record} is a link or not a plain file, so it may be "
            "another configuration's; remove it"
        )


def _require_unambiguous_homes(name: str, homes: Iterable[tuple[Path, str]], command: str) -> None:
    """A variable pointing into a target's home may come from that target's session or be
    where the default really writes, and nothing tells the two apart."""
    if not (pointing := _pointing(homes)):
        return
    raise LoadoutError(
        f"{_shown(pointing)}, so this run cannot tell where the default configuration writes, "
        "and nothing was written. Run it with the default configuration's own values of these "
        f"variables (when it uses the usual homes: `{_unset(pointing)} loadout {command} "
        f"--target {name}`). If the default configuration does write there, give the target "
        "another home"
    )


def _missing(source: Path) -> bool:
    """Whether there is no manifest to render. One that cannot be looked at is not missing."""
    try:
        (source / MANIFEST_NAME).stat()
    except (FileNotFoundError, NotADirectoryError):
        return True
    return False


def _require_disjoint_unrendered(target: Target) -> None:
    """With no source to render, every home the default may write and every file it has
    recorded must be clear of the target's homes."""
    homes = _homes((target,))

    def overlapped(places: Iterable[Path]) -> str | None:
        return next(
            (owner for place in places for home, owner in homes if overlaps(place, home)), None
        )

    relocated = _harness_homes(os.environ)
    if relative := next((home for home in relocated if not home.is_absolute()), None):
        raise LoadoutError(f"the default configuration's home {relative} is relative")
    native = tuple(Path.home() / relative for relative in NATIVE_HOMES)
    for home in (*native, *relocated):
        if owner := overlapped((resolved(home),)):
            raise LoadoutError(f"the default configuration's home {home} overlaps {owner}")
    for record in _record_files(config_dir() / "written"):
        for path in _destinations(record):
            if owner := overlapped(locations(path)):
                raise LoadoutError(f"the record {record} names {path}, which overlaps {owner}")


def _require_default_outside(
    target: Target, targets: Iterable[Target], command: str
) -> tuple[str, ...]:
    """Refuse a target whose homes hold something the default configuration writes, synced
    before or not, or whenever that cannot be checked."""
    targets = tuple(targets)
    _require_unambiguous_homes(target.name, _homes(targets), command)
    try:
        config = _default_config()
        outputs = None
        if config is None or _missing(config.source):
            _require_disjoint_unrendered(target)
        else:
            context = RenderContext(registration=registered_at(config.source))
            outputs = render_global(config.source, config.profile or "default", context)
    except (LoadoutError, OSError, ValueError) as error:
        raise LoadoutError(
            f"cannot check that the default configuration stays out of target {target.name}'s "
            f"homes, so nothing was written: {error}"
        ) from error
    if config is None:
        return ()
    _require_outside_source(config.source, targets)
    if outputs is None:
        note = (
            f"the default configuration's source {config.source} holds no {MANIFEST_NAME}; "
            f"its harness homes and records stay out of target {target.name}'s homes"
        )
        return (note,)
    written = (*outputs, *output_record_paths(outputs))
    homes = (*_homes((target,)), *_record_places())
    for path in written:
        if owner := _owner(locations(path), homes):
            raise LoadoutError(
                f"the default configuration writes {path}, inside {owner}, so nothing was "
                "written; give each its own destinations"
            )
    if found := _overlapping_homes(_harness_homes(os.environ), written, _homes((target,))):
        raise LoadoutError(f"{found[0]}, so nothing was written; give each its own destinations")
    return ()
