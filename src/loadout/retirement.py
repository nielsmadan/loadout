"""Retiring what sync wrote before and no longer renders (ADR 0022).

A candidate is a destination in the written record that this run does not render.
Whether it is still loadout's own output is the guard's question, answered once in
`sync.unaccepted_outputs`; nothing here judges content.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from collections.abc import Set as AbstractSet
from pathlib import Path

from .files import (
    Drift,
    UnparsableDocument,
    atomic_write,
    describe_file,
    document_format,
    read_document,
    shown_document,
)
from .output import Output
from .skills import SKILL_DOCUMENT
from .stealth_lock import harness_lock
from .surgery import EMPTY, apply
from .written import WrittenEntry, owned_values


def orphaned(
    written: Mapping[Path, WrittenEntry], outputs: Mapping[Path, Output]
) -> dict[Path, WrittenEntry]:
    return {path: entry for path, entry in written.items() if path not in outputs}


def stripped(path: Path, entry: WrittenEntry, existing: str) -> str:
    """The shared file without the keys loadout recorded writing, and nothing else."""
    format_name = document_format(path)
    return apply(existing, frozenset(entry.owned), EMPTY[format_name], format_name=format_name)


def orphan_drift(orphans: Mapping[Path, WrittenEntry]) -> list[Drift]:
    """What retiring would change, as drift."""
    drift: list[Drift] = []

    def retires(path: Path, actual: str, expected: str) -> None:
        drift.append(Drift(path=path, actual=actual, expected=expected, kind="orphaned"))

    for path, entry in sorted(orphans.items()):
        if not path.is_file():
            continue
        if entry.kind == "merged":
            existing = read_document(path)
            held = (
                None
                if existing is None
                else owned_values(existing, entry.owned, document_format(path))
            )
            if existing is None or held is None:
                # Retiring strips keys, never the document, so no diff says what it does.
                drift.append(Drift(path=path, actual="", expected="", kind="unparsable"))
                continue
            remaining = stripped(path, entry, existing)
            if remaining != existing:
                retires(path, existing, remaining)
        elif entry.kind == "text":
            retires(path, read_document(path) or shown_document(path), "")
        else:
            retires(path, describe_file(path), "(absent)\n")
    return drift


def retire(
    orphans: Mapping[Path, WrittenEntry],
    recorded: Iterable[Path],
    *,
    within: Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> list[Path]:
    """Delete each orphaned file, or strip loadout's keys from a shared one.

    Returns the paths changed on disk. An orphan already gone needs only its folders pruned.
    With `within`, every folder a deletion emptied below that root goes, not only skill folders.
    """
    skill_folders = {path.parent for path in recorded if path.name == SKILL_DOCUMENT}
    retired: list[Path] = []
    for path, entry in sorted(orphans.items()):
        if not path.is_file():
            # Deleted by a sync stopped before it pruned, or by hand: prune what it emptied.
            prune_emptied(path, skill_folders=skill_folders, within=within)
            continue
        with harness_lock(path, environ):
            if entry.kind == "merged":
                existing = read_document(path)
                if existing is None:
                    raise UnparsableDocument(path, document_format(path), orphaned=True)
                remaining = stripped(path, entry, existing)
                if remaining == existing:
                    continue
                atomic_write(path, remaining)
            else:
                path.unlink()
                prune_emptied(path, skill_folders=skill_folders, within=within)
        retired.append(path)
    return retired


def prune_emptied(
    path: Path, *, skill_folders: AbstractSet[Path] = frozenset(), within: Path | None = None
) -> None:
    """Remove the folders deleting `path` emptied, walking up.

    The walk stops at the first folder still holding something, at the skill folder `path` sits
    in, or, with `within`, just below that root. It never removes `.git` or the home folder.
    """
    last = next((parent for parent in path.parents if parent in skill_folders), None)
    if within is not None and path.parent != within and path.is_relative_to(within):
        last = within / path.relative_to(within).parts[0]
    if last is None:
        return
    for directory in path.parents:
        if directory.name == ".git" or Path.home().is_relative_to(directory):
            return
        try:
            directory.rmdir()
        except OSError:
            return
        if directory == last:
            return
