from __future__ import annotations

import contextlib
import json
import shlex
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from .atomic import atomic_install
from .bundled_skill import bundled_skill_path
from .color import BOLD_YELLOW, GREEN, print_styled
from .diffs import diff_lines, report_diff, withheld
from .emit import (
    SKILLS_SUBDIR,
    ProjectKits,
    RenderContext,
    kit_skills,
    model_policy,
    preserved_keys,
    refuse_unregistered_global,
    render_all_detailed,
)
from .errors import LoadoutError, UsageError
from .files import Drift, DriftKind, UnparsableDocument, pi_settings_as_read, refuse_unparsable
from .git_privacy import still_tracked
from .guarded_write import read_bytes
from .kit_catalog import load_catalogs
from .kit_discover import AvailableKit, available_kits
from .kit_vendor import kit_diff, update_vendored_directory, vendor_catalog
from .kits import (
    contained,
    copy_tree,
    declare,
    has_local_edits,
    kit_files,
    record_hash,
    remove_vendored,
    resolve_kit,
    resolve_upstream_kit,
    tree_hash,
    undeclared_config,
    unrecord_hash,
    unrecorded_config,
    validate_directory_partials,
    vendored_files,
    vendored_path,
    write_project_config,
)
from .machine import Registration, config_dir, fixed, registered_at, registration, state_dir
from .manifest import ModelChangePolicy, manifest_path
from .model_changes import (
    ModelChange,
    ModelChangeScope,
    Refusal,
    adopted_line,
    adoptions,
    pending_note,
    read_fragments,
    restored_line,
    withheld_note,
    write_adoptions,
)
from .notices import collect_notices
from .output import FrozenFile, Merged, Output, digests, output_record_paths
from .personal_plan import PersonalView, left_as_is, planned_view, sync_tier
from .personal_sync import (
    NO_REMOVAL,
    Deployed,
    PersonalRun,
    Removal,
    Written,
    finish_writes,
    record_ahead,
    recorded_edits,
    released,
    removal_edits,
    retire_tier,
    stranded_preview,
    write_outputs,
)
from .project import (
    PROJECT_CONFIG_NAME,
    PROJECT_DIR,
    generated_units,
    load_project_config,
    project_config_path,
)
from .resolve import ResolvedItem
from .retirement import orphaned
from .skill_installation import (
    SkillSourceLocation,
    SourceSkillState,
    configured_skill_agents,
    copied_as_written,
    inspect_skill_source,
    install_skill_source,
    uninstall_skill_source,
)
from .skills import discover_skills, same_skill_tree
from .state import SyncState, sync_state
from .stealth_lock import project_lock, same_path
from .sync import (
    Unaccepted,
    classified_drift,
    judged_outputs,
    refuse_unparsable_orphans,
)
from .target_guard import (
    Scope,
    default_scope,
    global_write,
    require_no_target_session,
    target_scope,
)
from .targets import Target
from .unmanaged import unmanaged_entries
from .written import PersonalRecord, prune_vanished, read_personal, record_written

KitMode = Literal["linked", "vendored"]


def _print_skill_location(
    root: Path, profile: str, source_name: str | None
) -> tuple[Path, SkillSourceLocation, tuple[str, ...]]:
    bundle = bundled_skill_path()
    location = inspect_skill_source(root, profile, bundle, source_name)
    agents = configured_skill_agents(root, profile)
    print(f"source {location.source}: {location.path} ({location.state.value})")
    print(f"configured harnesses: {', '.join(agents) if agents else 'none'}")
    return bundle, location, agents


def _confirm_skill_change(action: str, path: Path, yes: bool) -> bool:
    if yes:
        return True
    try:
        response = input(f"{action} the loadout skill at {path} and sync global config? [y/N] ")
    except (EOFError, OSError) as error:
        raise UsageError(f"skill {action} requires --yes when input is not interactive") from error
    return response.strip().lower() in {"y", "yes"}


def cmd_skill_status(root: Path, profile: str, source_name: str | None = None) -> int:
    _print_skill_location(root, profile, source_name)
    return 0


def cmd_skill_install(
    root: Path,
    profile: str,
    source_name: str | None = None,
    *,
    yes: bool = False,
) -> int:
    agents = configured_skill_agents(root, profile)
    if not agents:
        print("configured harnesses: none")
        print("no configured harness receives global skills; no changes made")
        return 0
    bundle, location, _ = _print_skill_location(root, profile, source_name)
    if _refused(location):
        return 1
    if location.state is not SourceSkillState.INSTALLED and not _confirm_skill_change(
        "install", location.path, yes
    ):
        print("declined; no changes made")
        return 0
    changed = install_skill_source(location, bundle)
    print(
        f"{'installed' if changed else 'already installed'} loadout skill in "
        f"source {location.source}: {location.path}"
    )
    if copied_as_written(root, profile):
        print(
            "note: [skills.loadout] render = false can now be removed, so each harness gets "
            "the skill rendered for it"
        )
    return cmd_sync(root, profile=profile)


def cmd_skill_uninstall(
    root: Path,
    profile: str,
    source_name: str | None = None,
    *,
    yes: bool = False,
) -> int:
    _, location, _ = _print_skill_location(root, profile, source_name)
    if location.state is SourceSkillState.MISSING:
        print("loadout skill is not installed; no changes made")
        return 0
    if _refused(location, owned=True):
        return 1
    if not _confirm_skill_change("uninstall", location.path, yes):
        print("declined; no changes made")
        return 0
    with global_write():
        isolation = default_scope().isolation
        removed = uninstall_skill_source(
            location,
            root=root,
            profile=profile,
            enforce=None if isolation is None else isolation.enforce,
        )
    print(
        f"uninstalled loadout skill from source {location.source}: {location.path} "
        f"({len(removed)} generated files removed)"
    )
    return cmd_sync(root, profile=profile)


def _refused(location: SkillSourceLocation, *, owned: bool = False) -> bool:
    """Report a source copy loadout may not change, one it does not own or that was edited.
    Install takes over a copy identical to the bundle; `owned` refuses it too."""
    unowned = {SourceSkillState.CONFLICTING} | ({SourceSkillState.IDENTICAL} if owned else set())
    if location.state not in {*unowned, SourceSkillState.MODIFIED}:
        return False
    detail = (
        "exists and is not owned by loadout"
        if location.state in unowned
        else "was modified after installation"
    )
    print(f"loadout: {location.path} {detail}; no changes made", file=sys.stderr)
    return True


def _display(path: Path, root: Path) -> str:
    """A destination may live outside root (e.g. under ~); relative_to() would raise."""
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _abort_sentences(kinds: set[str], *, shown: bool = True) -> list[str]:
    """What the refused diffs mean, by kind: a removed key shows as `+` lines sync would
    write back, anything else as `-` lines it would destroy (review 3, batch 2.11). A diff
    withheld for a secret shows neither, so the file is named instead (ADR 0032)."""
    sentences = []
    if kinds - {"owned-key-removed"}:
        sentences.append(
            "Sync aborted — the '-' lines would be lost. Port them into the source with "
            "/loadout, or run `loadout sync --force` to discard them."
            if shown
            else WITHHELD_ABORT
        )
    if "owned-key-removed" in kinds:
        sentences.append(
            "Sync aborted — the '+' lines were removed outside loadout and would be written "
            "back. Remove them from the source with /loadout, or run `loadout sync --force` "
            "to write them back."
            if shown
            else WITHHELD_REMOVED_ABORT
        )
    return sentences


WITHHELD_ABORT = (
    "Sync aborted — a file whose diff is not shown was changed outside loadout, and the "
    "change would be lost. Read the file, then port it into the source with /loadout, or run "
    "`loadout sync --force` to discard it."
)
WITHHELD_REMOVED_ABORT = (
    "Sync aborted — keys loadout writes were removed outside loadout from a file whose diff "
    "is not shown, and would be written back. Read the file, then remove them from the source "
    "with /loadout too, or run `loadout sync --force` to write them back."
)

ABORT_DIFF = "sync-abort.diff"


def _abort_diff(scope: Scope) -> str:
    return ABORT_DIFF if scope.target is None else f"sync-abort-{scope.target}.diff"


def _write_full_diff(lines: list[str]) -> Path | None:
    return _write_diff(lines, ABORT_DIFF)


def _write_diff(lines: list[str], name: str) -> Path | None:
    """The untruncated diff, so an abort the terminal shortened stays reviewable; None
    when the state directory cannot hold it, which must not turn the abort into a crash."""
    path = state_dir() / name
    try:
        atomic_install(path, FrozenFile("".join(lines).encode("utf-8"), 0o600), path.parent)
    except OSError:
        return None
    return path


def _source_lock(root: Path, *, held_global: bool) -> contextlib.AbstractContextManager[None]:
    # The global lock is a flock on the config folder, so a second one there would wait on it.
    if held_global and same_path(root, config_dir()):
        return contextlib.nullcontext()
    return project_lock(root)


def cmd_sync(
    root: Path,
    profile: str,
    force: bool = False,
    *,
    from_hook: bool = False,
    removal: Removal = NO_REMOVAL,
) -> int:
    root = root.absolute()
    renders_global = manifest_path(root).is_file()
    with global_write() if renders_global else contextlib.nullcontext():
        # One read of the registration decides the gate, the render and the guard.
        registered = fixed(registration())
        if renders_global:
            require_no_target_session()
        refuse_unregistered_global(root, RenderContext(registration=registered))
        with _source_lock(root, held_global=renders_global):
            scope = default_scope() if renders_global else Scope()
            team, personal = _sync_locked(root, profile, force, registered, removal, scope=scope)
    # A teammate's commit must not make every checkout's hook fail on a personal refusal.
    return team if from_hook else max(team, personal)


def _describe_target(target: Target) -> list[str]:
    return [
        f"target {target.name}: source {target.source}, profile {target.profile}",
        *(f"  {variable}={value}" for variable, value in target.env.items()),
    ]


def cmd_sync_target(name: str, force: bool = False) -> int:
    """Sync one named target: its source's global scope, into its own homes."""
    with global_write(required=True):
        target, scope, notes = target_scope(name, "sync")
        print("\n".join(_describe_target(target)))
        for note in notes:
            print(f"note: {note}")
        registered = registered_at(target.source)
        try:
            with _source_lock(target.source, held_global=True):
                code, _ = _sync_locked(
                    target.source, target.profile, force, registered, NO_REMOVAL, scope=scope
                )
        except UnparsableDocument as error:
            raise LoadoutError(scope.advise(str(error))) from error
    return code


def cmd_check_target(name: str, *, as_json: bool = False) -> int:
    with global_write(required=True):
        target, scope, notes = target_scope(name, "check")
        if not as_json:
            print("\n".join(_describe_target(target)))
        try:
            found = _check_findings(
                target.source, target.profile, registered_at(target.source), scope
            )
        except UnparsableDocument as error:
            raise LoadoutError(scope.advise(str(error))) from error
    found = replace(found, notes=[*notes, *found.notes])
    if not as_json:
        return _report_check(target.source, found, scope)
    result = _result_document(found)
    result["target"] = {
        "name": target.name,
        "source": str(target.source),
        "profile": target.profile,
        "env": {variable: str(value) for variable, value in target.env.items()},
    }
    print(json.dumps(result, indent=2))
    return int(result["exit_code"])


def _isolated(
    root: Path, scope: Scope, before: SyncState, view: PersonalView
) -> tuple[SyncState, PersonalView, frozenset[Path]]:
    """Refuse what is not this configuration's before the guard, which may write adopted
    values, and whatever `--force` says. Returns the stale entries passed over, set aside
    here and dropped from the record only once the run goes ahead."""
    if scope.isolation is None:
        return before, view, frozenset()
    gone = scope.isolation.enforce(
        (*view.outputs, *output_record_paths(view.outputs)),
        orphaned(view.written, view.outputs),
    )
    kept = {path: entry for path, entry in view.written.items() if path not in gone}
    remaining = {path: entry for path, entry in before.written.items() if path not in gone}
    return replace(before, written=remaining), replace(view, written=kept), gone


def _forget_stale(root: Path, gone: frozenset[Path], scope: Scope) -> None:
    if gone:
        record_written(root, {}, dropped=gone, target=scope.target)


def _sync_locked(  # noqa: PLR0913
    root: Path,
    profile: str,
    force: bool,
    registered: Callable[[], Registration],
    removal: Removal,
    *,
    scope: Scope,
    adopted: frozenset[tuple[Path, str]] = frozenset(),
) -> tuple[int, int]:
    context = scope.context(registered, sync_tier(root, removal.retiring))
    models = model_policy(root, profile, context)
    preserved = preserved_keys(root, profile, context)
    if scope.target is None:
        prune_vanished()
    read = pi_settings_as_read(scope.environ)
    # Rendered once and reused for the guard, the write and the record, so what is
    # recorded is provably what was written rather than a third render of it.
    rendered, project = render_all_detailed(root, profile, context)
    # The root as sync finds it, before writing anything.
    before = sync_state(root, scope.target, scope.environ)
    record = read_personal(root, target=scope.target)
    view = planned_view(
        root, rendered, project, before.written, record, context=context, retiring=removal.retiring
    )
    before, view, gone = _isolated(root, scope, before, view)
    documents = {
        path: output for path in view.personal if isinstance(output := view.outputs[path], Merged)
    }
    as_read = {path: read_bytes(path) for path in documents}
    state = replace(before, written=view.written)
    refuse_unparsable_orphans(state, view.outputs)
    # Each copied source is hashed once a sync: by the guard, the writer and the record.
    sources = digests()
    guarded = _Guarded(view)
    if not force:
        run_guard = _GuardRun(state, view, record, sources, context, models, preserved, scope)
        found = _guard(run_guard, removal)
        if found is None:
            return 1, 0
        guarded = found
        rerender = _answer_model_changes(root, guarded.model_changes, models, adopted, scope)
        if rerender is None:
            return 1, 0
        if rerender:
            # The source now holds the harness's values: render from it again.
            return _sync_locked(
                root, profile, force, registered, removal, scope=scope, adopted=rerender
            )
    view = guarded.view
    _forget_stale(root, gone, scope)
    common: Path | None = None
    if view.active:
        view, common = record_ahead(root, view, (rendered, project), before, record)
    run = PersonalRun(
        root,
        context,
        view,
        replace(before, written=view.written),
        record,
        common,
        models.record_keys,
        preserved,
    )
    deployed = write_outputs(
        run,
        {path: output for path, output in documents.items() if path in view.personal},
        as_read,
        sources,
        read,
    )
    _report_deployed(root, deployed)
    for change in guarded.model_changes:
        for item in change.changes:
            print(restored_line(_display(change.path, root), item))
    done = finish_writes(run, deployed)
    # Only the abort it described made the full diff worth keeping.
    with contextlib.suppress(OSError):
        (state_dir() / _abort_diff(scope)).unlink(missing_ok=True)
    _report_written(root, view, deployed, done)
    _report_notices(root, profile, context)
    # Reported, never stopped on: sync overwrites nothing there, so stopping would
    # only block the outputs it does own.
    # The state as sync left it: the record from before names what was just retired
    # (review 5, batch 2.6).
    after = sync_state(root, scope.target, scope.environ)
    for path in unmanaged_entries(after, view.outputs, profile):
        advice = UNMANAGED_LINK_ADVICE if path.is_symlink() else UNMANAGED_ADVICE
        print(f"WARNING: {_display(path, root)} is {advice}", file=sys.stderr)
    for unit in _tracked_outputs(root, view.team) if before.project else ():
        print(f"WARNING: {still_tracked_note(unit)}", file=sys.stderr)
    _report_kept(root, guarded.kept)
    _report_left(root, guarded.left)
    refusals = (*view.report.refusals, *view.refusals, *deployed.refusals)
    for note in (*view.report.notes, *view.notes):
        print(f"note: {note}")
    for refusal in refusals:
        print(refusal, file=sys.stderr)
    return 0, 3 if refusals or view.report.held else 0


@dataclass(frozen=True)
class _GuardRun:
    state: SyncState
    view: PersonalView
    record: PersonalRecord
    sources: Callable[[Path], str]
    context: RenderContext
    models: ModelChangeScope
    preserved: Mapping[Path, tuple[str, ...]]
    scope: Scope


@dataclass(frozen=True)
class _Guarded:
    view: PersonalView
    kept: frozenset[Path] = frozenset()
    left: frozenset[Path] = frozenset()
    model_changes: tuple[ModelChange, ...] = ()


def _guard(run: _GuardRun, removal: Removal) -> _Guarded | None:
    root, view, models = run.state.root, run.view, run.models
    refuse_unparsable(view.outputs)
    judged = judged_outputs(
        run.state,
        view.outputs,
        run.sources,
        run.context,
        model_files=models.judged,
        preserved=run.preserved,
    )
    modified = judged.unaccepted
    edits = removal_edits(run.record, modified, removal)
    blocking = [item for item in modified if item.path not in {*edits.released, *edits.left}]
    if blocking:
        _report_abort(
            root, blocking, sentences=not removal.retiring, models=models, scope=run.scope
        )
        if removal.retiring:
            personal = recorded_edits(run.record, modified)
            _report_removal_way_out(root, min(removal.retiring), blocking, personal)
        return None
    return _Guarded(
        left_as_is(released(view, edits.released), edits.left),
        edits.released,
        edits.left,
        tuple(judged.model_changes),
    )


def _adopt(
    root: Path, changes: Sequence[ModelChange], models: ModelChangeScope, scope: Scope
) -> bool:
    """Write the harness's values into the source before rendering from it (ADR 0060)."""
    contents = read_fragments(changes, models.files)
    found, refusals = adoptions(changes, models.files, contents)
    if refusals:
        for refusal in refusals:
            print(f"WARNING: {_refusal_line(root, refusal)}", file=sys.stderr)
        print(
            scope.advise(
                "\nSync aborted — nothing was written. Fix what the warnings name, or run "
                "`loadout sync --force` to put the source's values back."
            ),
            file=sys.stderr,
        )
        return False
    write_adoptions(found, contents, models.root)
    for adoption in found:
        for item in adoption.changes:
            print(adopted_line(_display(adoption.fragment, root), item))
    return True


def _refusal_line(root: Path, refusal: Refusal) -> str:
    named = " and ".join(_display(fragment, root) for fragment in refusal.fragments)
    reason = f"{named} {refusal.reason}" if named else refusal.reason
    return f"cannot adopt {refusal.key} from {_display(refusal.path, root)}: {reason}"


def _answer_model_changes(
    root: Path,
    changes: Sequence[ModelChange],
    models: ModelChangeScope,
    adopted: frozenset[tuple[Path, str]],
    scope: Scope,
) -> frozenset[tuple[Path, str]] | None:
    """The keys just adopted, to render again from; empty to go on writing; None to stop.
    After adopting, a key still differing means something else decides it."""
    if adopted:
        unadopted = [change for change in changes if _holds(change, adopted)]
        if unadopted:
            _report_unadopted(root, unadopted, scope)
            return None
        return frozenset()
    if not changes or models.policy != "adopt":
        return frozenset()
    if not _adopt(root, changes, models, scope):
        return None
    return frozenset((change.path, item.key) for change in changes for item in change.changes)


def _holds(change: ModelChange, adopted: frozenset[tuple[Path, str]]) -> bool:
    return any((change.path, item.key) in adopted for item in change.changes)


def _report_unadopted(root: Path, changes: Sequence[ModelChange], scope: Scope) -> None:
    for change in changes:
        keys = ", ".join(item.key for item in change.changes)
        verb = "differ" if len(change.changes) > 1 else "differs"
        print(
            f"WARNING: {_display(change.path, root)}: {keys} still {verb} after adopting, so "
            "something besides the source fragments decides it",
            file=sys.stderr,
        )
    print(
        scope.advise(
            "\nSync aborted — the source fragments hold the adopted values, but the files were "
            "not written. Find what overrides them, or run `loadout sync --force` to write the "
            "source's values."
        ),
        file=sys.stderr,
    )


def _report_deployed(root: Path, deployed: Deployed) -> None:
    for path in deployed.written:
        print(f"wrote {_display(path, root)}")
    for path, key, was in deployed.managed:
        print(f"now managed: {key} in {_display(path, root)} (was {was})")


def _report_written(root: Path, view: PersonalView, deployed: Deployed, done: Written) -> None:
    for path in done.retired:
        print(f"retired {_display(path, root)}")
    print(_sync_summary(view.outputs, deployed.written, done.retired))
    if deployed.ignored:
        print(f"added {deployed.ignored} entries to .gitignore")
    if done.unignored:
        print(f"removed {done.unignored} entries from .gitignore")


def _report_removal_way_out(
    root: Path, name: str, blocking: Sequence[Unaccepted], personal: frozenset[Path]
) -> None:
    force = " --force" if personal else ""
    others = [_display(item.path, root) for item in blocking if item.path not in personal]
    if not others:
        print(
            f"\nTo finish removing stealth {name} and keep the edited file, run "
            f"`loadout stealth remove {name} --force`.",
            file=sys.stderr,
        )
        return
    print(
        f"\nTo finish removing stealth {name}, port the edit to {', '.join(others)} into the "
        f"project source with /loadout, or undo it as the diff shows, then run "
        f"`loadout stealth remove {name}{force}` again.",
        file=sys.stderr,
    )


def _report_kept(root: Path, kept: Iterable[Path]) -> None:
    for path in sorted(kept):
        print(
            f"WARNING: kept {_display(path, root)}: it was modified since loadout wrote it, "
            "and loadout no longer manages it",
            file=sys.stderr,
        )


def _report_left(root: Path, left: Iterable[Path]) -> None:
    for path in sorted(left):
        print(
            f"WARNING: left {_display(path, root)} as it is: it was modified since loadout wrote "
            "it, and loadout still manages it, so the next `loadout sync` stops on it",
            file=sys.stderr,
        )


def stranded_result(root: Path, sync: str) -> dict[str, Any]:
    retired, kept = stranded_preview(root)
    return {
        "status": "drift" if retired else "clean",
        "exit_code": 1 if retired else 0,
        "drift": [{"path": str(path), "kind": "orphaned"} for path in retired],
        "notes": [
            f"{_display(path, root)} was modified since loadout wrote it; `{sync}` keeps it "
            "and stops managing it"
            for path in kept
        ],
    }


def check_stranded(root: Path, sync: str) -> int:
    result = stranded_result(root, sync)
    for note in result["notes"]:
        print(f"note: {note}")
    if not result["drift"]:
        print("no personal file to retire")
        return 0
    for item in result["drift"]:
        print(f"DRIFT (orphaned): {_display(Path(item['path']), root)}", file=sys.stderr)
    print(
        f"\nthis project no longer adopts loadout; run `{sync}` to retire the personal files "
        "loadout wrote here",
        file=sys.stderr,
    )
    return 1


def retire_personal(root: Path) -> int:
    root = root.absolute()
    prune_vanished()
    with project_lock(root):
        done = retire_tier(root)
    for path in done.retired:
        print(f"retired {_display(path, root)}")
    if done.unignored:
        print(f"removed {done.unignored} entries from .gitignore")
    for note in done.notes:
        print(f"note: {note}")
    _report_kept(root, done.kept)
    return 0


def _report_abort(
    root: Path,
    modified: Sequence[Unaccepted],
    *,
    sentences: bool = True,
    models: ModelChangeScope,
    scope: Scope,
) -> None:
    full: list[str] = []
    truncated = False
    shown: set[str] = set()
    unshown: set[str] = set()
    for item in modified:
        rel = _display(item.path, root)
        state = " and is no longer rendered" if item.orphaned else ""
        print(
            f"WARNING: {rel} was modified outside loadout{state} ({item.kind})",
            file=sys.stderr,
        )
        # Tight context: on a 16k settings.json the one runtime-added entry
        # should be readable without scrolling past the whole document.
        lines = diff_lines(rel, item.actual, item.expected, context=1)
        full.extend(lines)
        truncated = report_diff(lines) or truncated
        (unshown if withheld(lines) else shown).add(item.kind)
        if item.model_keys and models.policy != "refuse":
            adopting = models.policy == "adopt"
            note = withheld_note(rel, item.model_keys, adopting=adopting)
            print(f"note: {note}", file=sys.stderr)
    for sentence in (
        [*_abort_sentences(shown), *_abort_sentences(unshown, shown=False)] if sentences else []
    ):
        print(f"\n{scope.advise(sentence)}", file=sys.stderr)
    # A blocking prompt the reader cannot see all of is one they learn to
    # skip, and skipping this one means reaching for --force, which is the
    # thing it exists to prevent. Whatever the terminal truncates, the file
    # holds in full — the decision stays reviewable.
    if truncated and (kept := _write_diff(full, _abort_diff(scope))) is not None:
        print(f"\nThe complete diff is at {kept}", file=sys.stderr)


def still_tracked_note(unit: str) -> str:
    return (
        f"{unit} is generated but Git still tracks it, so it shows loadout's writes as "
        f"changes; untrack it and keep the files with `git rm -r --cached -- {shlex.quote(unit)}`"
    )


def _tracked_outputs(root: Path, written: Iterable[Path]) -> tuple[str, ...]:
    return still_tracked(root, generated_units(root, written))


def _sync_summary(outputs: Mapping[Path, Output], written: list[Path], retired: list[Path]) -> str:
    paths = {*outputs, *output_record_paths(outputs)}
    if not written and not retired:
        return "Up to date."
    summary = f"{len(written)} written, {len(paths) - len(written)} unchanged"
    return f"{summary}, {len(retired)} retired" if retired else summary


def _report_notices(root: Path, profile: str, context: RenderContext) -> None:
    """Advisory findings, on the same terms as a diverged vendored kit.

    A notice describes a source that rendered successfully while doing less than
    it says — a plugin left switched off, a hook that cannot fire. The output is
    correct, so this never moves an exit code; treating it as drift would fail a
    render that did the right thing with what it was given.

    Until this existed the four reports behind it reached nobody, and one was
    visible only by opening the generated JavaScript.
    """
    for notice in collect_notices(root, profile, context.environ, context=context):
        print(f"note: {notice.render()}")


def _check_notes(root: Path, profile: str, context: RenderContext) -> list[str]:
    """Advisory findings, then each generated path Git still tracks: the files are as
    rendered, so that is a note rather than drift, as it is for sync."""
    state = sync_state(root, context.target, context.environ)
    recorded = read_personal(root, target=context.target)
    kept = {*recorded.personal, *recorded.pending}
    tracked = (
        _tracked_outputs(root, [path for path in state.written if path not in kept])
        if state.project
        else ()
    )
    found = collect_notices(root, profile, context.environ, context=context)
    return [
        *(notice.render() for notice in found),
        *map(still_tracked_note, tracked),
    ]


UNMANAGED_ADVICE = (
    "not written by loadout, in a folder the harness reads whole; port it into the source "
    "with /loadout, then delete it"
)
UNMANAGED_LINK_ADVICE = (
    "a link loadout did not create, in a folder the harness reads whole; check where it "
    "points, then delete it"
)
DRIFT_ADVICE: dict[DriftKind, str] = {
    "source-changed": "the source changed since the last sync; run `{sync}`",
    "missing": "not on disk; run `{sync}`",
    "hand-edited": "edited outside loadout; port the edit into the source with /loadout, or run "
    "`{sync} --force` to discard it",
    "unknown": "no record of what loadout wrote here and no committed baseline, so a source "
    "change cannot be told from a hand edit; review the diff, then port what to keep into the "
    "source with /loadout, or run `{sync} --force` to discard it",
    "owned-key": "a key loadout writes in a file it shares was edited outside loadout; port "
    "the edit into the source with /loadout first, or run `{sync} --force` to discard it",
    "owned-key-removed": "a key loadout writes in a file it shares was removed outside loadout; "
    "remove it from the source with /loadout too, or run `{sync} --force` to write it back",
    "orphaned": "written by loadout but no longer rendered; run `{sync}` to retire it",
    "unmanaged": UNMANAGED_ADVICE,
    "unmanaged-link": UNMANAGED_LINK_ADVICE,
    "unparsable": "a file loadout shares with a harness no longer parses; fix or delete it, then "
    "run `{sync}`; `{sync} --force` replaces one the source still renders, but not one a stealth "
    "source writes",
}


@dataclass(frozen=True)
class _CheckFindings:
    drift: list[Drift]
    model_changes: list[ModelChange]
    notes: list[str]
    policy: ModelChangePolicy


def _check_findings(
    root: Path, profile: str, registered: Callable[[], Registration], scope: Scope
) -> _CheckFindings:
    """What `check` reports, text and JSON alike; a change adopt would refuse is drift."""
    context = scope.context(registered, sync_tier(root))
    models = model_policy(root, profile, context)
    found = classified_drift(
        root,
        profile,
        context,
        models.judged,
        preserved_keys(root, profile, context),
        enforce=None if scope.isolation is None else scope.isolation.enforce,
    )
    adopting = models.policy == "adopt"
    refusals: list[Refusal] = []
    if adopting and found.model_changes:
        contents = read_fragments(found.model_changes, models.files)
        _, refusals = adoptions(found.model_changes, models.files, contents)
    # One refusal stops the whole adoption, so every change waits on it.
    held = {path: found.held[path] for path in (found.held if refusals else {})}
    changes = [change for change in found.model_changes if change.path not in held]
    drift = [held.pop(item.path, item) for item in found.drift]
    notes = [
        *_check_notes(root, profile, context),
        *(
            pending_note(_display(change.path, root), change, adopting=adopting)
            for change in changes
        ),
        *(f"the next `loadout sync` {_refusal_line(root, refusal)}" for refusal in refusals),
    ]
    advised = list(map(scope.advise, notes))
    return _CheckFindings([*drift, *held.values()], changes, advised, models.policy)


def _root_findings(root: Path, profile: str) -> tuple[_CheckFindings, Scope]:
    """A root's own check, held to the named targets' homes when it renders global scope."""
    renders_global = manifest_path(root).is_file()
    if renders_global:
        require_no_target_session()
    registered = fixed(registration())
    refuse_unregistered_global(root, RenderContext(registration=registered))
    scope = default_scope() if renders_global else Scope()
    return _check_findings(root, profile, registered, scope), scope


def check_result(root: Path, profile: str) -> dict[str, Any]:
    return _result_document(_root_findings(root, profile)[0])


def _result_document(found: _CheckFindings) -> dict[str, Any]:
    drift = found.drift
    return {
        "status": "drift" if drift else "clean",
        "exit_code": 1 if drift else 0,
        "drift": [{"path": str(d.path), "kind": d.kind} for d in drift],
        "model_changes": [
            {
                "path": str(change.path),
                "keys": [item.key for item in change.changes],
                "next_sync": found.policy,
            }
            for change in found.model_changes
        ],
        "notes": found.notes,
    }


def _check_json(root: Path, profile: str) -> int:
    result = check_result(root, profile)
    print(json.dumps(result, indent=2))
    return int(result["exit_code"])


def cmd_check(root: Path, profile: str, *, as_json: bool = False) -> int:
    if as_json:
        return _check_json(root, profile)
    # `check` used to end every drift with "run `loadout sync`" even where sync was
    # about to refuse, sending the reader in a circle and teaching them --force. Ask
    # the guard the same question sync will, and say which answer applies.
    found, scope = _root_findings(root, profile)
    return _report_check(root, found, scope)


def _report_check(root: Path, found: _CheckFindings, scope: Scope) -> int:
    drift = found.drift
    for note in found.notes:
        print(f"note: {note}")
    if not drift:
        print_styled("generated files are up to date", GREEN, sys.stdout)
        return 0
    for item in drift:
        rel = _display(item.path, root)
        print_styled(f"DRIFT ({item.kind}): {rel}", BOLD_YELLOW, sys.stderr)
        if item.kind != "missing":
            report_diff(list(diff_lines(rel, item.actual, item.expected, context=3)))
    summary = drift_summary(drift, scope.sync)
    print(f"\n{summary[0]}", file=sys.stderr)
    for line in summary[1:]:
        print(line, file=sys.stderr)
    return 1


def drift_summary(
    drift: Sequence[Drift],
    sync: str = "loadout sync",
    advice: Mapping[DriftKind, str] = DRIFT_ADVICE,
) -> list[str]:
    lines = [f"{len(drift)} generated file(s) out of sync:"]
    for kind, template in advice.items():
        count = sum(1 for item in drift if item.kind == kind)
        if count:
            lines.append(f"  {count} {kind}: {template.format(sync=sync)}.")
    return lines


def _vendored_state(root: Path, name: str, recorded: str | None) -> str:
    """How a vendored copy stands against the hash recorded when it was vendored."""
    if recorded is None:
        return "no recorded hash"
    if tree_hash(vendored_path(root, name)) == recorded:
        return "clean"
    return "modified"


def cmd_kit_list(root: Path) -> int:
    contained(root)
    config = load_project_config(project_config_path(root))
    if not config.kits:
        print(
            f"no kits in this project — add one with `loadout kit add <name> --linked` "
            f"(or `--vendored`), or list it in {PROJECT_DIR}/{PROJECT_CONFIG_NAME}"
        )
        return 0
    for name in config.kits:
        try:
            found = resolve_kit(name, root)
        except LoadoutError as error:
            # Reported rather than raised: `list` is the command you reach for
            # *because* something is wrong, so one broken name must not hide the rest.
            print(f"{name}: unresolved")
            print(f"    {error}")
            continue
        if found.kind == "vendored":
            print(f"{name}: vendored, {_vendored_state(root, name, config.vendored_hash(name))}")
        else:
            print(f"{name}: linked, from source {found.source}")
        print(f"    {_display(found.path, root)}")
    return 0


def cmd_kit_add(root: Path, name: str | None, mode: KitMode | None, *, yes: bool = False) -> int:
    chosen, code, identical = _add_kit(root, name, mode, yes=yes)
    if code == 0:
        if identical is None:
            identical = _identical_skills(root, resolve_kit(chosen, root).path)
        for skill in identical:
            print(identical_skill_note(chosen, skill))
    return code


def identical_skill_note(kit: str, skill: str) -> str:
    copy = f"{PROJECT_DIR}/{SKILLS_SUBDIR}/{skill}"
    return (
        f"{copy} is byte for byte the skill {kit} already supplies; while it is there it "
        f"replaces the kit's and stops following it, so delete it to take the "
        f"kit's: rm -r {copy}"
    )


def _identical_skills(root: Path, path: Path) -> tuple[str, ...]:
    """The project skills a kit supplies with the same files and bytes."""
    offered = kit_skills(ProjectKits((path,), load_catalogs((path,))))
    return tuple(
        skill.name
        for skill in discover_skills(root / PROJECT_DIR / SKILLS_SUBDIR)
        if skill.name in offered and same_skill_tree(skill, offered[skill.name])
    )


def _add_kit(
    root: Path, name: str | None, mode: KitMode | None, *, yes: bool = False
) -> tuple[str, int, tuple[str, ...] | None]:
    """Choose a kit and how this project uses it, and the name chosen.

    Bare `add` enumerates every resolvable kit and prompts for a name and a
    mode; with a name, `--linked` or `--vendored` pins the mode for scripts.
    Adding a kit the project already lists changes its mode — the one path a config
    file edit cannot express, because vendoring copies a tree and records a hash.
    """
    if not sys.stdin.isatty():
        if name is None:
            raise UsageError(
                "`kit add` needs a name when not attached to a terminal: "
                "`loadout kit add <name> --linked` or `--vendored`"
            )
        if mode is None:
            raise UsageError(
                "`kit add` needs a mode when not attached to a terminal: "
                f"`loadout kit add {name} --linked` or `--vendored`"
            )
    contained(root)
    if name is None:
        name = _choose_kit(root)
    contained(root, name)
    if mode is None:
        mode = _choose_mode(name)

    config = load_project_config(project_config_path(root))
    local = vendored_path(root, name)
    is_vendored = local.exists()
    listed = name in config.kits

    if mode == "linked":
        code, identical = _add_linked(root, name, local, listed, config.vendored_hash(name))
        return name, code, identical

    if is_vendored:
        if listed:
            raise LoadoutError(
                f"{name} is already vendored at {_display(local, root)}; run "
                f"`loadout kit sync {name}` to update it"
            )
        if local.is_dir():
            validate_directory_partials(local)
        digest = tree_hash(local)
        declare(root, name)
        if config.vendored_hash(name) is None:
            record_hash(root, name, digest)
        print(f"adopted the existing vendored copy of {name} at {_display(local, root)}")
        return name, 0, None
    return name, _make_vendored(root, name, yes=yes), None


def _add_linked(
    root: Path, name: str, local: Path, listed: bool, recorded: str | None
) -> tuple[int, tuple[str, ...]]:
    is_vendored = local.exists()
    if is_vendored and not listed:
        raise LoadoutError(
            f"{name} has a vendored copy at {_display(local, root)} but is not "
            f"listed in `kits`; use `--vendored` to adopt it, or delete the copy first"
        )
    found = resolve_upstream_kit(name) if is_vendored else resolve_kit(name, root)
    if found.path.is_dir():
        validate_directory_partials(found.path)
    identical = _identical_skills(root, found.path)
    if is_vendored:
        return _make_linked(root, name, found), identical
    if listed:
        return _keep_linked(root, name, recorded, found), identical
    declare(root, name)
    print(f"linked {name} in {PROJECT_DIR}/{PROJECT_CONFIG_NAME}")
    print(f"resolves from source {found.source}: {_display(found.path, root)}")
    return 0, identical


def _choose_kit(root: Path) -> str:
    # Never empty: the bundled kits are always on offer.
    return choose_kit(available_kits(root))


def choose_kit(options: tuple[AvailableKit, ...]) -> str:
    print("Available kits:")
    for index, option in enumerate(options, 1):
        # `(bundled)` and `(vendored)` come parenthesised; a source's name does not.
        label = option.source if option.kind != "source" else f"({option.source})"
        print(f"  {index}. {option.name}  {label}")
    span = f"1-{len(options)}"
    try:
        choice = input(f"Kit [{span}]: ").strip()
    except (EOFError, OSError):
        choice = ""
    # An explicit answer only: Enter or the end of input never picks one for the user.
    if not choice:
        raise UsageError(f"choose a kit by number ({span})")
    try:
        index = int(choice)
    except ValueError:
        raise UsageError(f"choose a kit by number ({span}), not {choice!r}") from None
    if not 1 <= index <= len(options):
        raise UsageError(f"no kit {index}; choose {span}")
    return options[index - 1].name


def _choose_mode(name: str) -> KitMode:
    try:
        choice = input(f"Use {name} as linked or vendored? [linked/vendored] ").strip().lower()
    except (EOFError, OSError):
        choice = ""
    modes: dict[str, KitMode] = {"linked": "linked", "vendored": "vendored"}
    if choice not in modes:
        raise UsageError(f"choose linked or vendored for {name}, not {choice!r}")
    return modes[choice]


def _make_vendored(root: Path, name: str, *, yes: bool = False) -> int:
    found = resolve_kit(name, root)
    local = vendored_path(root, name)
    if found.path.is_file():
        if vendor_catalog(root, name, found, yes=yes):
            print(f"vendored {name}")
        return 0
    copy_tree(found.path, local)
    declare(root, name)
    record_hash(root, name, tree_hash(local))
    print(f"vendored {name} from source {found.source} into {_display(local, root)}")
    for relative in kit_files(local):
        print(f"    {relative}")
    return 0


def _keep_linked(root: Path, name: str, recorded: str | None, found: ResolvedItem) -> int:
    if recorded is not None:
        unrecord_hash(root, name)
    print(f"{name} is already linked; resolves from source {found.source}")
    print(f"    {_display(found.path, root)}")
    return 0


def _make_linked(root: Path, name: str, found: ResolvedItem) -> int:
    """A vendored copy becomes linked: drop the copy and its recorded hash once
    the source can still resolve the name, so the switch never strands the project."""
    if _refuse_edited_copy(root, name, found.path, LINKING):
        return 1
    # Worked out first, so a config it cannot edit refuses before the copy is gone.
    unrecorded = unrecorded_config(root, name)
    remove_vendored(root, name)
    write_project_config(root, unrecorded)
    print(f"changed {name} to linked; resolves from source {found.source}")
    print(f"    {_display(found.path, root)}")
    return 0


@dataclass(frozen=True)
class CopyDeletion:
    """How a command that deletes a vendored copy words its refusal of an edited one;
    `keep` and `command` are templates on `{name}`."""

    refused: str
    refused_sentence: str
    deletes: str
    keep: str
    keep_short: str
    command: str


LINKING = CopyDeletion(
    refused="switch to linked refused",
    refused_sentence="Switch to linked refused",
    deletes="linking deletes the copy",
    keep="leave {name} vendored",
    keep_short="Keep it vendored",
    command="loadout kit add {name} --linked",
)
REMOVING = CopyDeletion(
    refused="removal refused",
    refused_sentence="Removal refused",
    deletes="removing the kit deletes the copy",
    keep="keep {name}",
    keep_short="Keep the kit",
    command="loadout kit remove {name}",
)


def _refuse_edited_copy(
    root: Path, name: str, upstream: Path | None, deletion: CopyDeletion
) -> bool:
    """Refuse, with the diff, to delete a vendored copy that holds edits; True when refused."""
    local = vendored_path(root, name)
    recorded = load_project_config(project_config_path(root)).vendored_hash(name)
    if not has_local_edits(local, recorded, upstream):
        return False
    doomed = ", ".join(_display(path, root) for path in vendored_files(root, name, upstream))
    discard = f"delete {doomed} and run `{deletion.command.format(name=name)}`"
    if local.is_file() or upstream is None:
        raise LoadoutError(
            f"{name}: vendored copy is modified or has no recorded provenance; "
            f"{deletion.refused}. {deletion.keep_short}, or {discard} to discard the edits"
        )
    _report_local_edits(name, local, upstream, unverifiable=recorded is None)
    print(
        f"\n{deletion.refused_sentence} — the '-' lines above are in "
        f"your copy, not the source, and {deletion.deletes}. To keep them, "
        f"{deletion.keep.format(name=name)}; "
        f"to discard them, {discard}.",
        file=sys.stderr,
    )
    return True


def cmd_kit_remove(root: Path, name: str) -> int:
    """Take a kit out of the project, deleting a vendored copy that holds no edits."""
    contained(root, name)
    config = load_project_config(project_config_path(root))
    if name not in config.kits:
        used = ", ".join(config.kits)
        listing = f"its kits are {used}" if used else "it uses no kits"
        raise LoadoutError(f"{name} is not a kit of this project; {listing}")
    vendored = vendored_path(root, name).exists()
    if vendored:
        try:
            upstream: Path | None = resolve_upstream_kit(name).path
        except LoadoutError:
            upstream = None
        if _refuse_edited_copy(root, name, upstream, REMOVING):
            return 1
    # Worked out first, so a config it cannot edit refuses before the copy is gone.
    updated = undeclared_config(root, name)
    if vendored:
        remove_vendored(root, name)
    write_project_config(root, updated)
    copy = " and its vendored copy" if vendored else ""
    print(f"removed {name}{copy} from {PROJECT_DIR}/{PROJECT_CONFIG_NAME}")
    return 0


def _report_local_edits(name: str, local: Path, upstream: Path, *, unverifiable: bool) -> None:
    state = "has no recorded provenance" if unverifiable else "was modified after it was vendored"
    print(f"WARNING: the vendored copy of {name} {state}", file=sys.stderr)
    report_diff(kit_diff(local, upstream, name))


def cmd_kit_sync(root: Path, name: str, *, yes: bool = False) -> int:
    """Update a vendored copy from its source, refusing rather than merging."""
    contained(root, name)
    config = load_project_config(project_config_path(root))
    local = vendored_path(root, name)
    if local.is_file():
        if vendor_catalog(root, name, resolve_upstream_kit(name), update=True, yes=yes):
            print(f"updated {name}")
        return 0
    if not local.is_dir() and name not in config.kits:
        raise LoadoutError(
            f"{name} is not listed in loadout/config.toml, so there is nothing to sync; "
            f"run `loadout kit add {name}` to add it"
        )
    if not local.is_dir():
        raise LoadoutError(
            f"{name} is not vendored, so there is nothing to sync — it resolves from a "
            f"source on every render. Run `loadout kit add {name} --vendored` to copy it in."
        )

    update = update_vendored_directory(root, name)
    if update.state in {"edited", "unverifiable"}:
        _report_local_edits(
            name, local, update.upstream, unverifiable=update.state == "unverifiable"
        )
        if update.state == "unverifiable":
            print(
                f"\nSync refused — with no recorded hash, nothing can tell your edits from "
                f"the source's, so the '-' lines above may be either. Commit your copy first "
                f"if you want to keep them, or delete {_display(local, root)} and run "
                f"`loadout kit add {name} --vendored` to take the source wholesale.",
                file=sys.stderr,
            )
        else:
            print(
                f"\nSync refused — the '-' lines above exist only in your copy and would be "
                f"lost. Move them upstream, or delete {_display(local, root)} and run "
                f"`loadout kit add {name} --vendored` to take the upstream wholesale.",
                file=sys.stderr,
            )
        return 1
    if update.state == "current":
        print(f"{name} is up to date")
        return 0
    print(f"updated {name} from source, {len(update.changed)} file(s) changed")
    report_diff([line for diff in update.changed for line in diff])
    return 0
