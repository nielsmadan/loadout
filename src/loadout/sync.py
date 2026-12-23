"""What `sync` decides and does: the guard's verdict on each output, writing them,
and retiring what is no longer rendered."""

from __future__ import annotations

import functools
import tempfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, assert_never

from . import git_runner
from .containment import refuse_escaping, within
from .emit import RenderContext, declared_profiles, render_all, render_all_detailed
from .errors import LoadoutError
from .files import (
    Drift,
    DriftKind,
    GuardKind,
    UnparsableDocument,
    applied_document,
    check_all,
    copy_matches,
    describe_copy,
    describe_file,
    document_format,
    merged_texts,
    read_document,
    shown_document,
    unparsable_as,
    write_outputs,
)
from .git_tree import render_inputs, tree_entries, write_snapshot
from .gitignore import appended_lines, remove_lines, require_plain_gitignore
from .json_paths import lookup, with_path, without_path
from .machine import is_registered, registered_at
from .model_changes import (
    KeyChange,
    ModelChange,
    ModelFile,
    covered_by,
    key_changes,
    parsed_document,
    unexplained_changes,
    whole_file_changes,
)
from .output import (
    Copied,
    FrozenFile,
    Merged,
    Output,
    digests,
    file_sha256,
    output_record_paths,
    sha256,
)
from .personal_plan import planned_view
from .project import gitignore_entries
from .retirement import orphan_drift, orphaned, retire, stripped
from .state import SyncState, sync_state
from .surgery import DocumentFormat
from .targets import Enforce
from .toml_paths import contains, key_path
from .unmanaged import describe_unmanaged, unmanaged_entries
from .written import (
    ABSENT,
    WrittenEntry,
    accepts_bytes,
    accepts_digest,
    accepts_document,
    accepts_output,
    accepts_text,
    brief,
    canonical,
    copied_entry,
    frozen_entry,
    key_hashes,
    merged_entry,
    normalise,
    owned_hashes,
    owned_values,
    read_personal,
    record_written,
    text_entry,
)


def _render_variants(
    source_root: Path, profiles: Iterable[str], rebase_to: Path, context: RenderContext
) -> dict[Path, set[str]]:
    variants: dict[Path, set[str]] = {}
    for profile in profiles:
        try:
            rendered = render_all(source_root, profile, context)
        except LoadoutError:
            continue
        for path, content in rendered.items():
            match content:
                case FrozenFile() | Copied():
                    continue  # verbatim by definition, so it has no per-profile form to vary
                case Merged():
                    # The rest of the file is the harness's, so only owned keys vary.
                    key = _rebased(path, source_root, rebase_to)
                    variants.setdefault(key, set()).update(_owned_forms(content))
                case str():
                    key = _rebased(path, source_root, rebase_to)
                    variants.setdefault(key, set()).add(normalise(key, content))
                case _:
                    assert_never(content)
    return variants


def _rebased(path: Path, source_root: Path, rebase_to: Path) -> Path:
    try:
        return rebase_to / path.relative_to(source_root)
    except ValueError:
        return path  # a destination outside the root renders to the same path


def _committed_variants(
    state: SyncState, profiles: Iterable[str], context: RenderContext
) -> dict[Path, set[str]]:
    root = state.root
    try:
        repository = git_runner.toplevel(root)
    except LoadoutError:
        return {}
    if repository is None:
        return {}
    relative = root.resolve().relative_to(repository)
    with tempfile.TemporaryDirectory() as tmp_dir:
        tree = Path(tmp_dir) / "head"
        # What the render reads and nothing else, as `check --staged` writes it out: the
        # whole repository cost 20 s on 64k files (review 4, batch 2.4).
        try:
            entries = tree_entries(repository, "HEAD")
            write_snapshot(repository, tree, render_inputs(repository, relative, entries))
        except (LoadoutError, OSError):
            return {}
        # The committed tree of the registered source is that source at HEAD.
        committed = tree / relative
        if not committed.is_dir():
            return {}
        if is_registered(root, context.registration().source):
            context = replace(context, registration=registered_at(committed))
        return _render_variants(committed, profiles, root, context)


@dataclass(frozen=True, kw_only=True)
class Unaccepted:
    """A file on disk no baseline accounts for. `kind` is hand-edited when a commit or
    a record says what loadout wrote there, owned-key or owned-key-removed for one of
    loadout's keys in a document it shares, and unknown when nothing does. `orphaned`
    marks a recorded destination this run no longer renders, which sync would retire."""

    path: Path
    kind: GuardKind
    actual: str
    expected: str
    orphaned: bool = False
    # Model keys that changed beside the edit that refused the file (ADR 0060).
    model_keys: tuple[str, ...] = ()


def _text_accepted(
    path: Path,
    actual: str,
    forms: set[str],
    entry: WrittenEntry | None,
    preserved: tuple[str, ...] = (),
) -> bool:
    return normalise(path, actual) in forms or accepts_output(entry, path, actual, preserved)


def _bytes_accepted(data: bytes, expected: bytes | None, entry: WrittenEntry | None) -> bool:
    return data == expected or accepts_bytes(entry, data)


def _owned_forms(merged: Merged) -> set[str]:
    hashes = owned_hashes(merged.document, merged.guarded, merged.format) or {}
    return {f"{key}\0{digest}" for key, digest in hashes.items()}


def _unaccepted_owned(
    path: Path,
    expected: Merged,
    entry: WrittenEntry | None,
    acceptable: Callable[[], Mapping[Path, set[str]]],
    model: ModelFile | None = None,
) -> Unaccepted | ModelChange | None:
    """The owned keys on disk that neither this render, the record nor a variant
    accounts for, each judged alone. A key a per-key entry does not cover is newly
    managed, a source change, and an evicted key is owned only to be stripped. With no
    per-key entry, none at all or one from before per-key hashes, nothing is newly
    managed: a value on disk no variant explains is refused as `unknown` (review 3, 1.2)."""
    keys = expected.guarded
    found = _disk_hashes(path, keys, expected.format)
    if found is None:
        # Unparsable, its own kind: sync refuses it before the guard runs, and check
        # names it as that whatever the guard says (review 4, batch 4.2).
        return None
    text, disk = found
    want = owned_hashes(expected.document, keys, expected.format) or {}
    recorded = dict(entry.owned_sha256) if entry is not None else {}
    if recorded:
        for key in expected.guard_new:
            recorded.setdefault(key, ABSENT)
    unexplained = _unexplained(keys, disk, want, recorded, lambda: acceptable().get(path, set()))
    if not unexplained:
        return None
    if model is not None and recorded:
        changes = unexplained_changes(
            unexplained, text, expected.document, expected.format, model.keys
        )
        if changes:
            return ModelChange(path, tuple(_contested(item, want, recorded) for item in changes))
    removed = all(disk[key] == ABSENT for key in unexplained)
    # The document as check diffs it, so the abort and check show the same lines.
    return Unaccepted(
        path=path,
        kind="unknown" if not recorded else "owned-key-removed" if removed else "owned-key",
        actual=text,
        expected=applied_document(path, expected),
        model_keys=tuple(
            key for key in unexplained if model is not None and covered_by(model.keys, key)
        ),
    )


def _disk_hashes(
    path: Path, keys: Iterable[str], format_name: str
) -> tuple[str, dict[str, str]] | None:
    """A shared document's text and the hash of each of `keys` in it, or None when it
    does not parse, which is its own kind (review 5, batch 3.3)."""
    text = read_document(path, newline=None)
    hashes = None if text is None else owned_hashes(text, keys, format_name)
    return None if text is None or hashes is None else (text, hashes)


def _unexplained(
    keys: Iterable[str],
    disk: Mapping[str, str],
    want: Mapping[str, str],
    recorded: Mapping[str, str],
    forms: Callable[[], set[str]],
) -> list[str]:
    """The owned keys whose value on disk neither what sync writes now (`want`, absent
    when it writes nothing), the record nor a variant accounts for. With a per-key record
    only the keys it covers are judged; with none, every key the file holds."""
    return [
        key
        for key in sorted(keys)
        if disk[key] != want.get(key, ABSENT)
        and (_previously_owned(key, recorded) if recorded else disk[key] != ABSENT)
        and disk[key] != recorded.get(key)
        and f"{key}\0{disk[key]}" not in forms()
    ]


def _previously_owned(key: str, recorded: Mapping[str, str]) -> bool:
    return any(contains(key_path(parent), key_path(key)) for parent in recorded)


def newly_managed(state: SyncState, outputs: Mapping[Path, Output]) -> list[tuple[Path, str, str]]:
    """Each key a source now manages that the record never covered and the file holds
    with another value: sync overwrites it as a source change, and says so."""
    written = state.written
    found: list[tuple[Path, str, str]] = []
    for path, expected in outputs.items():
        if not isinstance(expected, Merged) or not path.is_file():
            continue
        entry = written.get(path)
        if entry is None or not entry.owned_sha256:
            continue  # with no per-key entry the guard has judged every key already
        recorded = dict(entry.owned_sha256)
        keys = sorted(key for key in expected.guarded if not _previously_owned(key, recorded))
        text = read_document(path, newline=None)
        values = (None if text is None else owned_values(text, keys, expected.format)) or {}
        rendered = owned_values(expected.document, keys, expected.format) or {}
        found += [
            (path, key, brief(key, values[key]))
            for key in keys
            if key in values
            and (key not in rendered or canonical(values[key]) != canonical(rendered[key]))
        ]
    return found


def refuse_unsafe_orphans(
    state: SyncState, orphans: Iterable[Path], outputs: Mapping[Path, Output]
) -> None:
    """Before any orphan is read: the repository may have replaced a path sync wrote
    with a link, and reading it would print whatever the link names."""
    if state.project:
        refuse_escaping(state.root, _in_project(state.root, orphans), outputs)


def _in_project(root: Path, paths: Iterable[Path]) -> list[Path]:
    """The paths the project write rule covers. A root that is also a global source
    renders destinations under ~ too, which are the global scope's and never inside."""
    boundary = root.resolve()
    return [path for path in paths if within(root, path, boundary) is not None]


NO_MODEL_FILES: Mapping[Path, ModelFile] = MappingProxyType({})
NO_MODEL_KEYS: Mapping[Path, tuple[str, ...]] = MappingProxyType({})
NO_PRESERVED: Mapping[Path, tuple[str, ...]] = MappingProxyType({})


def unaccepted_outputs(
    state: SyncState,
    outputs: Mapping[Path, Output],
    sources: Callable[[Path], str] | None = None,
    context: RenderContext | None = None,
) -> list[Unaccepted]:
    return judged_outputs(state, outputs, sources, context).unaccepted


@dataclass(frozen=True)
class Judged:
    unaccepted: list[Unaccepted]
    model_changes: list[ModelChange]


def judged_outputs(  # noqa: PLR0913
    state: SyncState,
    outputs: Mapping[Path, Output],
    sources: Callable[[Path], str] | None = None,
    context: RenderContext | None = None,
    *,
    model_files: Mapping[Path, ModelFile] = NO_MODEL_FILES,
    preserved: Mapping[Path, tuple[str, ...]] = NO_PRESERVED,
) -> Judged:
    """Files matching no output loadout itself could have written.

    The one classifier behind sync's refusal, check's drift kinds and retirement, so
    none of them can disagree about what counts as a hand edit.

    The accept set spans the committed source, the working source, every declared
    profile and the record of what sync last wrote, so an unsynced source edit, a
    synced one and a profile switch all match something. With neither a commit nor a
    record, only the working source remains: a file that does not match it is content
    loadout did not write, and is refused rather than overwritten.

    A recorded destination this run no longer renders is judged the same way, with
    deletion as the change, so an edit made to it after sync wrote it is refused too.

    A file in `models` whose only difference is its model keys is a model change rather
    than a refusal, which `[sync] model_changes` answers (ADR 0060). Against the record,
    a file's `preserved` keys are set aside: its harness keeps them, and the render
    copies them from disk.
    """
    # The third variant, and the only one that knows about a source state which was
    # never committed and has since moved on. See written.py and ADR 0019.
    root = state.root
    # The command's, so the registration it read decides here too (review 5, batch 3.3).
    context = context or RenderContext()
    written = state.written
    orphans = orphaned(written, outputs)
    refuse_unsafe_orphans(state, orphans, outputs)

    # The committed source and every other profile cost a render each, so they are
    # built only once some file matches neither this render nor the record.
    @functools.cache
    def committed() -> dict[Path, set[str]]:
        return _committed_variants(state, declared_profiles(root), context)

    @functools.cache
    def acceptable() -> dict[Path, set[str]]:
        forms = {path: set(found) for path, found in committed().items()}
        for path, found in _render_variants(root, declared_profiles(root), root, context).items():
            forms.setdefault(path, set()).update(found)
        return forms

    def unaccepted(path: Path, actual: str, expected: str) -> Unaccepted:
        baseline = written.get(path) is not None or path in committed()
        return Unaccepted(
            path=path,
            kind="hand-edited" if baseline else "unknown",
            actual=actual,
            expected=expected,
        )

    # One pass: a source copied to several harnesses is read once, and with `sources`
    # once a sync.
    run = _Pass(acceptable, unaccepted, digests(), sources or digests(), model_files, preserved)
    verdicts = [
        found
        for path, expected in outputs.items()
        if path.is_file() and (found := _judged(path, expected, written.get(path), run)) is not None
    ]
    modified = [found for found in verdicts if isinstance(found, Unaccepted)]
    if orphans:
        modified += _unaccepted_orphans(orphans, acceptable)
    changes = [found for found in verdicts if isinstance(found, ModelChange)]
    return Judged(modified, changes)


def unaccepted_against_record(
    outputs: Mapping[Path, Output],
    written: Mapping[Path, WrittenEntry],
    orphans: Mapping[Path, WrittenEntry],
    sources: Callable[[Path], str] | None = None,
) -> list[Unaccepted]:
    # This render's own forms, since `_unaccepted_text` accepts a path with none.
    forms = {
        path: {normalise(path, content)}
        for path, content in outputs.items()
        if isinstance(content, str)
    }

    def unaccepted(path: Path, actual: str, expected: str) -> Unaccepted:
        kind: GuardKind = "hand-edited" if written.get(path) is not None else "unknown"
        return Unaccepted(path=path, kind=kind, actual=actual, expected=expected)

    run = _Pass(
        lambda: forms, unaccepted, digests(), sources or digests(), NO_MODEL_FILES, NO_PRESERVED
    )
    modified = [
        found
        for path, expected in outputs.items()
        if path.is_file()
        and isinstance(found := _judged(path, expected, written.get(path), run), Unaccepted)
    ]
    return modified + _unaccepted_orphans(orphans, lambda: forms)


@dataclass(frozen=True)
class _Recorded:
    """A file's record entry, and the keys its harness keeps for itself, which a record
    hash leaves out."""

    entry: WrittenEntry | None
    preserved: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Pass:
    """What one run of the guard shares across its outputs: the variants it builds only
    when asked, how it names a refusal, and the file digests it has already read."""

    acceptable: Callable[[], Mapping[Path, set[str]]]
    unaccepted: Callable[[Path, str, str], Unaccepted]
    digest: Callable[[Path], str]
    # Copied sources alone: sync rewrites a destination after the guard has hashed it.
    sources: Callable[[Path], str]
    model_files: Mapping[Path, ModelFile]
    preserved: Mapping[Path, tuple[str, ...]]


def _judged(
    path: Path, expected: Output, entry: WrittenEntry | None, run: _Pass
) -> Unaccepted | ModelChange | None:
    """The guard's verdict on one output already on disk: None when something loadout
    could have written accounts for it."""
    acceptable, unaccepted, digest = run.acceptable, run.unaccepted, run.digest
    match expected:
        case FrozenFile():
            accepted = _bytes_accepted(path.read_bytes(), expected.content, entry)
            return (
                None if accepted else unaccepted(path, describe_file(path), describe_copy(expected))
            )
        case Copied():
            # A copied file has no per-profile form, so it is compared against its
            # source directly. check_all only *reports* drift; this is the guard
            # that stops sync overwriting a hand edit, and it has to cover a
            # supporting file just as much as a SKILL.md.
            found = digest(path)
            accepted = found == run.sources(expected.source) or accepts_digest(entry, found)
            return (
                None if accepted else unaccepted(path, describe_file(path), describe_copy(expected))
            )
        case Merged():
            # Applying replaces only the owned keys, so only they can carry an edit
            # sync would destroy; the harness's own keys pass through untouched.
            return _unaccepted_owned(path, expected, entry, acceptable, run.model_files.get(path))
        case str():
            recorded = _Recorded(entry, run.preserved.get(path, ()))
            refused = _unaccepted_text(path, expected, recorded, acceptable, unaccepted)
            model = run.model_files.get(path)
            if refused is None or model is None or refused.kind == "unknown":
                return refused
            forms = acceptable().get(path, set())
            return _model_text_change(refused, expected, forms, model, recorded)
        case _:
            assert_never(expected)


def _unaccepted_text(
    path: Path,
    expected: str,
    recorded: _Recorded,
    acceptable: Callable[[], Mapping[Path, set[str]]],
    unaccepted: Callable[[Path, str, str], Unaccepted],
) -> Unaccepted | None:
    actual = read_document(path, newline=None)
    if actual is None:
        # Not UTF-8, so nothing loadout writes matches it (review 4, batch 1.5).
        return unaccepted(path, shown_document(path), expected)
    entry, preserved = recorded.entry, recorded.preserved
    if _text_accepted(path, actual, {normalise(path, expected)}, entry, preserved):
        return None
    # The other variants cost a render each, so they are read only now.
    forms = acceptable().get(path, set())
    if forms and not _text_accepted(path, actual, forms, entry, preserved):
        return unaccepted(path, actual, expected)
    return None


def _model_text_change(
    found: Unaccepted,
    expected: str,
    forms: set[str],
    model: ModelFile,
    recorded: _Recorded,
) -> Unaccepted | ModelChange | None:
    """The model keys the harness changed in a whole file, or the refusal naming them."""
    format_name = document_format(found.path)
    changes = whole_file_changes(found.actual, expected, forms, model.keys, format_name)
    if changes is None:
        disk = parsed_document(found.actual, format_name)
        want = parsed_document(expected, format_name)
        differing = () if disk is None or want is None else key_changes(disk, want, model.keys)
        harness = _harness_changes(found.actual, expected, differing, recorded, format_name)
        return replace(found, model_keys=tuple(item.key for item in harness))
    harness = _harness_changes(found.actual, expected, changes, recorded, format_name)
    return ModelChange(found.path, harness) if harness else None


def _harness_changes(
    actual: str,
    expected: str,
    changes: tuple[KeyChange, ...],
    recorded_as: _Recorded,
    format_name: DocumentFormat,
) -> tuple[KeyChange, ...]:
    """The changes the harness made, not the source: a key still holding what sync last
    wrote there is the source's, and one both moved is contested."""
    entry = recorded_as.entry
    keys = [item.key for item in changes]
    recorded = dict(entry.model_sha256) if entry is not None else {}
    if recorded:
        disk = key_hashes(actual, keys, format_name)
        want = key_hashes(expected, keys, format_name)
        return tuple(
            _contested(item, want, recorded)
            for item in changes
            if disk.get(item.key) != recorded.get(item.key)
        )
    # A record from before per-key hashes: the whole-file hash still says what was written,
    # and when it cannot, every change is contested so `adopt` takes none of them.
    harness = _matching_whole_file_hash(actual, expected, changes, recorded_as, format_name)
    return tuple(replace(item, contested=True) for item in changes) if harness is None else harness


def _contested(item: KeyChange, want: Mapping[str, str], recorded: Mapping[str, str]) -> KeyChange:
    moved = item.key in recorded and want.get(item.key) != recorded[item.key]
    return replace(item, contested=moved)


def _matching_whole_file_hash(
    actual: str,
    expected: str,
    changes: tuple[KeyChange, ...],
    recorded_as: _Recorded,
    format_name: DocumentFormat,
) -> tuple[KeyChange, ...] | None:
    """The changes that, set back to this render's values, give the file sync recorded
    writing; None when no such set does."""
    entry = recorded_as.entry
    disk, want = parsed_document(actual, format_name), parsed_document(expected, format_name)
    if entry is None or entry.norm_sha256 is None or disk is None or want is None:
        return None
    for size in range(1, len(changes) + 1):
        for chosen in combinations(changes, size):
            candidate = functools.reduce(_set_from(want), chosen, disk)
            if accepts_document(entry, candidate, recorded_as.preserved):
                return chosen
    return None


def _set_from(
    source: Mapping[str, Any],
) -> Callable[[dict[str, Any], KeyChange], dict[str, Any]]:
    def setting(document: dict[str, Any], item: KeyChange) -> dict[str, Any]:
        path = key_path(item.key)
        present, value = lookup(source, path)
        return with_path(document, path, value) if present else without_path(document, path)

    return setting


def _unaccepted_orphans(
    orphans: Mapping[Path, WrittenEntry], acceptable: Callable[[], Mapping[Path, set[str]]]
) -> list[Unaccepted]:
    """Each orphan edited since sync wrote it. The record answers first: the variants
    cost a render each, and an orphan sync left as it was needs none of them."""
    modified: list[Unaccepted] = []
    for path, entry in sorted(orphans.items()):
        if not path.is_file():
            continue
        if entry.kind == "merged":
            if (found := _unaccepted_merged_orphan(path, entry, acceptable)) is not None:
                modified.append(found)
        elif entry.kind == "text":
            actual = read_document(path, newline=None)
            if actual is None or (
                not accepts_text(entry, path, actual)
                and normalise(path, actual) not in acceptable().get(path, set())
            ):
                shown = shown_document(path) if actual is None else actual
                modified.append(
                    Unaccepted(
                        path=path, kind="hand-edited", actual=shown, expected="", orphaned=True
                    )
                )
        elif not accepts_digest(entry, file_sha256(path)):
            modified.append(
                Unaccepted(
                    path=path,
                    kind="hand-edited",
                    actual=describe_file(path),
                    expected="(absent)\n",
                    orphaned=True,
                )
            )
    return modified


def _unaccepted_merged_orphan(
    path: Path, entry: WrittenEntry, acceptable: Callable[[], Mapping[Path, set[str]]]
) -> Unaccepted | None:
    """Retiring strips every key loadout recorded writing, so each one still on disk is
    judged first, against its recorded hash or, with none, the variants (review 3, 1.1).
    A key owned only to be evicted has no hash and is stripped whatever it holds, as a
    live sync strips it (review 4, batch 2.1)."""
    recorded = dict(entry.owned_sha256)
    keys = entry.guarded
    found = _disk_hashes(path, keys, document_format(path))
    if found is None:
        return None
    text, disk = found
    # Retiring wants every key gone.
    unexplained = _unexplained(keys, disk, {}, recorded, lambda: acceptable().get(path, set()))
    if not unexplained:
        return None
    return Unaccepted(
        path=path,
        kind="owned-key" if recorded else "unknown",
        actual=text,
        expected=stripped(path, entry, text),
        orphaned=True,
    )


def refuse_unparsable_orphans(state: SyncState, outputs: Mapping[Path, Output]) -> None:
    """Retiring a shared document strips loadout's keys from it, which one that no longer
    parses cannot have done to it, forced or not."""
    for path, entry in sorted(orphaned(state.written, outputs).items()):
        format_name = document_format(path)
        if entry.kind == "merged" and unparsable_as(path, format_name, entry.owned):
            raise UnparsableDocument(path, format_name, orphaned=True)


def retire_orphans(
    state: SyncState,
    outputs: Mapping[Path, Output],
    ignored: Mapping[Path, Output] | None = None,
    unlisted: frozenset[Path] = frozenset(),
) -> tuple[list[Path], int]:
    """Retire every recorded destination this run no longer renders, once the guard
    has passed or been forced, and forget them. Returns the paths changed on disk and
    how many `.gitignore` entries were dropped. The record read before deploying names
    the same orphans: deploying records only what this run renders. `ignored` is what
    `.gitignore` lists, when that is less than `outputs`; `unlisted` are paths sync never
    lists there, so a line naming one is not sync's to drop."""
    root = state.root
    orphans = orphaned(state.written, outputs)
    if not orphans:
        return [], 0
    retired = retire(orphans, state.written, environ=state.environ)
    record_written(root, {}, dropped=orphans, target=state.target)
    if not state.project:
        return retired, 0
    # Gone, whether retiring deleted it just now or it was deleted by hand before.
    deleted = [
        path
        for path, entry in orphans.items()
        if entry.kind != "merged" and not path.exists() and path not in unlisted
    ]
    listed = outputs if ignored is None else ignored
    unwanted = set(gitignore_entries(root, deleted)) - set(gitignore_entries(root, listed))
    return retired, remove_lines(root, unwanted)


def deploy(  # noqa: PLR0913
    state: SyncState,
    outputs: Mapping[Path, Output],
    sources: Callable[[Path], str] | None = None,
    read: Mapping[Path, bytes | None] | None = None,
    *,
    ignored: Mapping[Path, Output] | None = None,
    model_keys: Mapping[Path, tuple[str, ...]] = NO_MODEL_KEYS,
    preserved: Mapping[Path, tuple[str, ...]] = NO_PRESERVED,
) -> tuple[list[Path], int]:
    """Write rendered outputs, record them, and ignore them: what sync does once the
    guard has passed, shared with init's first render. Returns the paths written and
    how many `.gitignore` entries were added; the record keeps the entries themselves.
    `ignored` is what `.gitignore` lists, when that is not `outputs`; `model_keys` are
    the model keys to record per file (ADR 0060), and `preserved` the keys each file's
    record hash leaves out."""
    root = state.root
    if state.project:
        require_plain_gitignore(root)
        orphans = orphaned(state.written, outputs)
        refuse_escaping(
            root, _in_project(root, (*outputs, *output_record_paths(outputs), *orphans)), outputs
        )
    sources = sources or digests()
    written = write_outputs(outputs, sources, read, state.environ)
    # A shared document that would stay empty is never created, so it is no record of
    # loadout's to undo (review 3, batch 2.5), and an entry from when it was is dropped:
    # its hashes would judge the next one the harness makes (review 4, batch 2.2).
    recorded = _entries_for(outputs, sources, model_keys, preserved)
    record_written(
        root,
        {path: entry for path, entry in recorded.items() if path.is_file()},
        dropped=[path for path in recorded if not path.is_file()],
        target=state.target,
    )
    if not state.project:
        return written, 0
    # Root-anchored, the form init's migration writes: a bare "CLAUDE.md"
    # would also ignore loadout/instructions/native/claude/CLAUDE.md, and
    # `git add loadout` then silently drops that source from the index.
    entries = list(gitignore_entries(root, outputs if ignored is None else ignored))
    appended = appended_lines(root, entries)
    if appended:
        lines = read_personal(root).gitignored
        record_written(root, {}, gitignored=dict.fromkeys((*lines, *appended)))
    return written, len(appended)


@dataclass(frozen=True, kw_only=True)
class RenderedChange:
    """One output against the file on disk. `kind` is identical, normalised (equal once
    loadout's banner and formatting are set aside), update or create;
    `actual` and `expected` are text for a diff, or a size and digest for a copy.
    `sha256` is the digest of the bytes the output writes, whichever it is."""

    path: Path
    kind: Literal["identical", "normalised", "update", "create"]
    actual: str
    expected: str
    sha256: str = ""


def compare_with_disk(outputs: Mapping[Path, Output]) -> list[RenderedChange]:
    """What writing `outputs` would do, judged the way the guard judges a change:
    equal under `normalise` is identical, so a banner or a JSON re-serialisation is
    not a difference."""
    texts: dict[Path, str] = {}
    copies: dict[Path, FrozenFile | Copied] = {}
    for path, content in outputs.items():
        match content:
            case FrozenFile() | Copied():
                copies[path] = content
            case Merged():
                texts.update(merged_texts(path, content))
            case str():
                texts[path] = content
            case _:
                assert_never(content)
    changes = [_text_change(path, expected) for path, expected in texts.items()]
    changes += [_copy_change(path, copy) for path, copy in copies.items()]
    return changes


def _text_change(path: Path, expected: str) -> RenderedChange:
    digest = sha256(expected.encode())
    if not path.is_file():
        return RenderedChange(path=path, kind="create", actual="", expected=expected, sha256=digest)
    actual = read_document(path) or shown_document(path)
    kind: Literal["identical", "normalised", "update"] = (
        "identical"
        if actual == expected
        # Only loadout's banner or a re-serialisation differs: nothing of the user's changes.
        else "normalised"
        if normalise(path, actual) == normalise(path, expected)
        else "update"
    )
    return RenderedChange(path=path, kind=kind, actual=actual, expected=expected, sha256=digest)


def _copy_change(path: Path, copy: FrozenFile | Copied) -> RenderedChange:
    expected = describe_copy(copy)
    digest = sha256(copy.content) if isinstance(copy, FrozenFile) else file_sha256(copy.source)
    if not path.is_file():
        return RenderedChange(path=path, kind="create", actual="", expected=expected, sha256=digest)
    kind: Literal["identical", "update"] = "identical" if copy_matches(path, copy) else "update"
    return RenderedChange(
        path=path, kind=kind, actual=describe_file(path), expected=expected, sha256=digest
    )


def _entries_for(
    outputs: Mapping[Path, Output],
    sources: Callable[[Path], str] | None = None,
    model_keys: Mapping[Path, tuple[str, ...]] = NO_MODEL_KEYS,
    preserved: Mapping[Path, tuple[str, ...]] = NO_PRESERVED,
) -> dict[Path, WrittenEntry]:
    entries: dict[Path, WrittenEntry] = {}
    digest = sources or digests()
    for path, content in outputs.items():
        match content:
            case FrozenFile():
                entries[path] = frozen_entry(content.content)
            case Copied():
                entries[path] = copied_entry(content.source, digest)
            case Merged():
                entries[path] = merged_entry(content)
            case str():
                entries[path] = text_entry(
                    path, content, model_keys.get(path, ()), preserved.get(path, ())
                )
            case _:
                assert_never(content)
    return entries


@dataclass(frozen=True)
class ClassifiedDrift:
    drift: list[Drift]
    model_changes: list[ModelChange]
    # Each model change's drift, under the kind the guard gives it when no policy answers.
    held: Mapping[Path, Drift]


def classified_drift(  # noqa: PLR0913
    root: Path,
    profile: str,
    context: RenderContext | None = None,
    model_files: Mapping[Path, ModelFile] = NO_MODEL_FILES,
    preserved: Mapping[Path, tuple[str, ...]] = NO_PRESERVED,
    *,
    enforce: Enforce | None = None,
) -> ClassifiedDrift:
    """Every drifted path, retirements included, with its kind from the guard's verdict.

    A merged output the guard refuses has an edited owned key. An orphan the guard
    accepts is orphaned; one it refuses is hand-edited, because sync will refuse it. A
    model change is not drift: sync answers it without being asked (ADR 0060), unless
    the source changed too.
    """
    context = context or RenderContext()
    rendered, project = render_all_detailed(root, profile, context)
    found_state = sync_state(root, context.target, context.environ)
    record = read_personal(root, target=context.target)
    view = planned_view(root, rendered, project, found_state.written, record)
    outputs = view.outputs
    state = replace(found_state, written=view.written)
    orphans = orphaned(state.written, outputs)
    if enforce is not None:
        enforce((*outputs, *output_record_paths(outputs)), orphans)
    # First, since it refuses an unsafe orphan before any orphan is read, as the reads
    # below would.
    judged = judged_outputs(
        state, outputs, context=context, model_files=model_files, preserved=preserved
    )
    verdicts = {u.path: u.kind for u in judged.unaccepted}
    changed = {change.path: change for change in judged.model_changes}
    every = check_all(outputs)
    drift = [
        item
        for item in every
        if item.path not in changed or _beyond_model_keys(item, changed[item.path])
    ]
    held = {
        item.path: replace(item, kind=_refused_kind(outputs[item.path], changed[item.path]))
        for item in every
        if item.path in changed
    }
    drift += orphan_drift(orphans)
    drift += [
        Drift(path=path, actual="", expected="", kind="unparsable") for path in view.unparsable
    ]
    # A held source's recorded files are still loadout's, as sync's record keeps them.
    accounted = {p: e for p, e in found_state.written.items() if p not in view.released}
    found = unmanaged_entries(replace(found_state, written=accounted), outputs, profile)
    unmanaged = set(found)
    drift += [
        Drift(path=path, actual=describe_unmanaged(path), expected="", kind="unmanaged")
        for path in found
    ]

    def kind(item: Drift) -> DriftKind:
        path = item.path
        if item.kind == "unparsable":
            return item.kind
        if path in unmanaged:
            return "unmanaged-link" if path.is_symlink() else "unmanaged"
        if not path.exists():
            return "missing"
        if path in orphans:
            return verdicts.get(path, "orphaned")
        return verdicts.get(path, "source-changed")

    drift = [replace(item, kind=kind(item)) for item in drift]
    return ClassifiedDrift(drift, judged.model_changes, held)


def _refused_kind(output: Output, change: ModelChange) -> GuardKind:
    """The kind the guard gives this change when no policy answers it."""
    if not isinstance(output, Merged):
        return "hand-edited"
    removed = all(not item.on_disk[0] for item in change.changes)
    return "owned-key-removed" if removed else "owned-key"


def _beyond_model_keys(item: Drift, change: ModelChange) -> bool:
    """Whether the source changed the file too, beside the keys the harness changed."""
    keys = tuple(entry.key for entry in change.changes)
    format_name = document_format(item.path)
    return whole_file_changes(item.actual, item.expected, (), keys, format_name) is None
