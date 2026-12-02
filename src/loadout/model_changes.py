"""What sync does with a model or effort a harness saved into a file loadout writes (ADR 0060)."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .atomic import atomic_install
from .documents import merge_documents
from .errors import LoadoutError
from .json_paths import lookup, with_path, without_path
from .manifest import ModelChangePolicy
from .output import FrozenFile
from .surgery import DocumentFormat
from .toml_paths import contains, key_path
from .written import brief, canonical, hidden_value, looks_secret


@dataclass(frozen=True)
class ModelFile:
    keys: tuple[str, ...]
    # The fragments its source composes it from, resolved and in order: where `adopt` writes.
    fragments: tuple[Path, ...]
    # What to declare when there is no fragment, for adopt's refusal.
    declare: str
    # Fragments another `[[source]]` holds, which `adopt` never writes.
    foreign: frozenset[Path] = frozenset()


@dataclass(frozen=True)
class ModelChangeScope:
    policy: ModelChangePolicy
    # Every home harness file holding model keys, whatever the policy: the record hashes them.
    files: Mapping[Path, ModelFile]
    # The registered global source, resolved: no fragment write leaves it.
    root: Path

    @property
    def judged(self) -> Mapping[Path, ModelFile]:
        """The files the guard looks at again; none under `refuse`, as before ADR 0060."""
        return {} if self.policy == "refuse" else self.files

    @property
    def record_keys(self) -> dict[Path, tuple[str, ...]]:
        return {path: file.keys for path, file in self.files.items()}


@dataclass(frozen=True)
class KeyChange:
    key: str
    on_disk: tuple[bool, Any]
    rendered: tuple[bool, Any]
    # The source changed it too since the last sync, so `adopt` would undo the source's edit.
    contested: bool = False


@dataclass(frozen=True)
class ModelChange:
    path: Path
    changes: tuple[KeyChange, ...]


@dataclass(frozen=True)
class Adoption:
    fragment: Path
    document: dict[str, Any]
    changes: tuple[KeyChange, ...]


@dataclass(frozen=True)
class Refusal:
    path: Path
    key: str
    reason: str
    # Named before the reason when it is about them.
    fragments: tuple[Path, ...] = ()


def covered_by(keys: Iterable[str], key: str) -> bool:
    path = key_path(key)
    return any(contains(key_path(covered), path) for covered in keys)


def key_changes(
    disk: Mapping[str, Any], rendered: Mapping[str, Any], keys: Iterable[str]
) -> tuple[KeyChange, ...]:
    found = ((key, lookup(disk, key_path(key)), lookup(rendered, key_path(key))) for key in keys)
    return tuple(
        KeyChange(key, on_disk, wanted)
        for key, on_disk, wanted in found
        if on_disk[0] != wanted[0] or canonical(on_disk[1]) != canonical(wanted[1])
    )


def without_model_keys(document: Mapping[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    result = dict(document)
    for key in keys:
        result = _without_pruning(result, key_path(key))
    return result


def _without_pruning(document: Mapping[str, Any], path: tuple[str, ...]) -> dict[str, Any]:
    # A table left empty goes too, so a harness dropping it compares equal to one keeping it.
    head, rest = path[0], path[1:]
    if head not in document:
        return dict(document)
    child = document[head]
    if rest and not isinstance(child, Mapping):
        return dict(document)
    remaining = _without_pruning(child, rest) if rest else {}
    if remaining:
        return {**document, head: remaining}
    return {key: value for key, value in document.items() if key != head}


def parsed_document(text: str, format_name: DocumentFormat) -> dict[str, Any] | None:
    try:
        document = json.loads(text) if format_name == "json" else tomllib.loads(text)
    except (ValueError, tomllib.TOMLDecodeError):
        return None
    return document if isinstance(document, dict) else None


def whole_file_changes(
    actual: str,
    expected: str,
    forms: Iterable[str],
    keys: tuple[str, ...],
    format_name: DocumentFormat,
) -> tuple[KeyChange, ...] | None:
    """The model keys that differ, when nothing else does; None when something else does."""
    disk, want = parsed_document(actual, format_name), parsed_document(expected, format_name)
    if disk is None or want is None:
        return None
    left = canonical(without_model_keys(disk, keys))
    variants = (want, *filter(None, (parsed_document(form, format_name) for form in forms)))
    if all(left != canonical(without_model_keys(variant, keys)) for variant in variants):
        return None
    return key_changes(disk, want, keys)


def unexplained_changes(
    unexplained: Iterable[str],
    disk: str,
    expected: str,
    format_name: DocumentFormat,
    keys: tuple[str, ...],
) -> tuple[KeyChange, ...] | None:
    """For a file loadout shares: the edited owned keys, when every one is a model key."""
    edited = tuple(unexplained)
    if not all(covered_by(keys, key) for key in edited):
        return None
    on_disk = parsed_document(disk, format_name)
    want = parsed_document(expected, format_name)
    if on_disk is None or want is None:
        return None
    return key_changes(on_disk, want, edited)


def read_fragments(
    changes: Iterable[ModelChange], files: Mapping[Path, ModelFile]
) -> dict[Path, dict[str, Any]]:
    return {
        fragment: _read_fragment(fragment)
        for change in changes
        for fragment in files[change.path].fragments
    }


def _read_fragment(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise LoadoutError(f"cannot read {path}: {error.strerror or error}") from error
    except ValueError as error:
        raise LoadoutError(f"{path}: invalid JSON: {error}") from error
    if not isinstance(document, dict):
        raise LoadoutError(f"{path}: must be a JSON object")
    return document


def adoptions(
    changes: Iterable[ModelChange],
    files: Mapping[Path, ModelFile],
    contents: Mapping[Path, dict[str, Any]],
) -> tuple[list[Adoption], list[Refusal]]:
    """Each fragment `adopt` rewrites, with its new content, and each key it cannot adopt.
    Any refusal stops the whole adoption, so the plan is checked whole before a write."""
    documents = dict(contents)
    taken: dict[Path, list[KeyChange]] = {}
    refusals: list[Refusal] = []
    for change in changes:
        file = files[change.path]
        for item in change.changes:
            target = _target(change.path, item, file, contents)
            if isinstance(target, Refusal):
                refusals.append(target)
                continue
            clash = next((other for other in taken.get(target, ()) if other.key == item.key), None)
            if clash is not None and canonical(clash.on_disk) != canonical(item.on_disk):
                reason = "another file adopts a different value for it"
                refusals.append(Refusal(change.path, item.key, reason))
                continue
            try:
                documents[target] = _adopted(documents[target], item)
            except LoadoutError:
                reason = "holds something other than a table on its path"
                refusals.append(Refusal(change.path, item.key, reason, (target,)))
                continue
            taken.setdefault(target, []).append(item)
    if not refusals:
        refusals = [
            refusal
            for change in changes
            for refusal in _overridden(change, files[change.path], documents)
        ]
    if refusals:
        return [], refusals
    return [Adoption(path, documents[path], tuple(items)) for path, items in taken.items()], []


def _adopted(document: dict[str, Any], item: KeyChange) -> dict[str, Any]:
    path = key_path(item.key)
    present, value = item.on_disk
    return with_path(document, path, value) if present else without_path(document, path)


def _overridden(
    change: ModelChange, file: ModelFile, documents: Mapping[Path, dict[str, Any]]
) -> list[Refusal]:
    """Each adopted key the composed fragments would not render as the harness has it."""
    composed = merge_documents(*(documents[fragment] for fragment in file.fragments))
    reason = (
        "another fragment decides it after the one adopt writes, so the harness would not get it"
    )
    return [
        Refusal(change.path, item.key, reason)
        for item in change.changes
        if canonical(lookup(composed, key_path(item.key))) != canonical(item.on_disk)
    ]


def _target(
    path: Path, item: KeyChange, file: ModelFile, contents: Mapping[Path, dict[str, Any]]
) -> Path | Refusal:
    """The fragment that takes this key, or why none can."""
    if not file.fragments:
        declare = f"no fragment is declared to adopt it into; declare {file.declare}"
        return Refusal(path, item.key, declare)
    if (refused := _value_refusal(item)) is not None:
        return Refusal(path, item.key, refused)
    setting = tuple(f for f in file.fragments if lookup(contents[f], key_path(item.key))[0])
    if len(setting) > 1:
        return Refusal(path, item.key, "both set it; keep it in one of them", setting)
    target = setting[0] if setting else file.fragments[-1]
    if target in file.foreign:
        reason = "is in another source, which sync does not write into"
        return Refusal(path, item.key, reason, (target,))
    return target


def _value_refusal(item: KeyChange) -> str | None:
    present, value = item.on_disk
    if item.contested:
        return "the source changed it too since the last sync"
    if present and looks_secret(item.key, value):
        return "its value looks like a secret, which sync does not write into the source"
    if present and not _json_value(value):
        return "its value has no JSON form"
    return None


def _json_value(value: object) -> bool:
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError):
        return False
    return True


def write_adoptions(
    found: Iterable[Adoption], contents: Mapping[Path, dict[str, Any]], root: Path
) -> None:
    """All or nothing: a fragment changed since it was read, or one that cannot be written,
    puts back the ones already written."""
    written: list[tuple[Path, FrozenFile]] = []
    for adoption in found:
        fragment = adoption.fragment
        try:
            before = FrozenFile(fragment.read_bytes(), fragment.stat().st_mode & 0o7777)
            if json.loads(before.content) != contents[fragment]:
                raise _Changed
            text = json.dumps(adoption.document, indent=2, ensure_ascii=False, allow_nan=False)
            atomic_install(fragment, FrozenFile(f"{text}\n".encode(), before.mode), root)
        except (_Changed, OSError, ValueError, LoadoutError) as error:
            raise LoadoutError(
                f"cannot write the adopted model change into {fragment}: {_why(error)}; "
                f"{_put_back(written, root)}"
            ) from error
        written.append((fragment, before))


class _Changed(Exception):
    pass


def _why(error: Exception) -> str:
    if isinstance(error, _Changed):
        return "it changed while sync ran"
    if isinstance(error, OSError):
        return str(error.strerror or error)
    return str(error)


def _put_back(written: list[tuple[Path, FrozenFile]], root: Path) -> str:
    failed = []
    for path, before in reversed(written):
        try:
            atomic_install(path, before, root)
        except (OSError, LoadoutError):
            failed.append(path)
    if failed:
        return (
            f"could not put back {', '.join(map(str, failed))}, which now holds the adopted value"
        )
    return "no fragment was changed"


def _shown(key: str, state: tuple[bool, Any]) -> str:
    found, value = state
    if not found:
        return "unset"
    if isinstance(value, str) and not hidden_value(key, value):
        return value if value.isprintable() else json.dumps(value)
    return brief(key, value)


def restored_line(path: str, item: KeyChange) -> str:
    was = _shown(item.key, item.on_disk)
    if not item.rendered[0]:
        return f"removed {item.key} from {path} (was {was})"
    return f"restored {item.key} in {path} (was {was})"


def adopted_line(fragment: str, item: KeyChange) -> str:
    was = _shown(item.key, item.rendered)
    if not item.on_disk[0]:
        return f"adopted the removal of {item.key} from {fragment} (was {was})"
    return f"adopted {item.key} into {fragment} (was {was})"


def pending_note(path: str, change: ModelChange, *, adopting: bool) -> str:
    keys = ", ".join(item.key for item in change.changes)
    several = len(change.changes) > 1
    verb, them = ("were", "them") if several else ("was", "it")
    action = f"adopts {them} into the source" if adopting else f"restores {them}"
    return f"{path}: {keys} {verb} changed outside loadout; the next `loadout sync` {action}"


def withheld_note(path: str, keys: Iterable[str], *, adopting: bool) -> str:
    done = "adopted" if adopting else "restored"
    return (
        f"the change to {', '.join(keys)} in {path} would have been {done} if nothing else in "
        "the file had changed"
    )
