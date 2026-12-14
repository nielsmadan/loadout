"""Kits — shared configuration for a kind of project.

A kit is a source (spec 3): a named bundle of the portable slices that a
project opts into, merged beneath everything the project itself declares. It
resolves by **name**, never by path, because a path in a committed file means
nothing on a colleague's machine and less in CI.

Linked and vendored are the same source resolved from two places, not a primary
path and an escape hatch. What makes vendoring safe is the recorded content hash:
it answers the one question `sync` has to ask before it overwrites anything.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable, Iterable
from pathlib import Path

import tomlkit

from .bundled_kits import BUNDLED, BUNDLED_KITS, bundled_kit
from .containment import no_symlinks as _no_symlinks
from .containment import refuse_external_links
from .errors import LoadoutError
from .gitignore import replace_text
from .kit_catalog import kit_name, load_catalog, sibling_manifests
from .machine import load_machine_config, machine_config_path
from .manifest import load_manifest, manifest_path
from .partials import PARTIALS_SUBDIR, cached_partial_reader
from .project import PROJECT_DIR, load_project_config, project_config_path
from .resolve import ResolvedItem, Slice
from .skills import (
    EXCLUDED_DIRECTORIES,
    describe_project_input_link,
    discover_skills,
    excluded,
    skill_includes,
)
from .sources import Source
from .toml_paths import apply_paths, key_name

HASH_PREFIX = "sha256:"

KITS_SUBDIR = "kits"
KITS = Slice(use="kits", subdir=KITS_SUBDIR, suffix="", directory=True)

# The `source` a vendored kit reports. Parenthesised so it cannot collide
# with a real source name, which is a bare identifier.
VENDORED = "(vendored)"

# A `kits/` directory's shared-part collections, never kits themselves.
PART_DIRECTORIES = frozenset({"instructions", "permissions", "mcp", "skills", PARTIALS_SUBDIR})
# A directory kit's own source documents: an empty one parses as a catalog, which
# it is not (review 5, batch 3.3).
SOURCE_DOCUMENTS = frozenset({"permissions.toml", "mcp.toml"})


def vendored_root(root: Path) -> Path:
    """Vendored kits get a directory of their own, never merged into the
    project's own fragments — otherwise nothing could later tell kit-owned
    content from content you wrote, and sync would be impossible."""
    return root / PROJECT_DIR / KITS_SUBDIR


VERSION_CONTROL = frozenset({".git", ".hg"})


def _part_directory(name: str) -> bool:
    return name.casefold() in PART_DIRECTORIES


RESERVED_NAMES = ", ".join(sorted(PART_DIRECTORIES))


def vendored_names(root: Path) -> tuple[str, ...]:
    """Names with a vendored copy in this project, discovered from the tree.

    Shared-part folders are skipped; a directory holding catalog manifests
    contributes qualified names rather than a name of its own.
    """
    base = vendored_root(root)
    if not base.is_dir():
        return ()
    names: list[str] = []
    for entry in sorted(base.iterdir()):
        if _part_directory(entry.name) and entry.is_dir():
            continue
        if entry.is_file() and entry.suffix == ".toml":
            try:
                load_catalog(entry)
            except LoadoutError:
                continue
            names.append(entry.name.removesuffix(".toml"))
            continue
        if entry.is_dir():
            qualified = []
            for child in sorted(entry.iterdir()):
                if (
                    child.is_file()
                    and child.suffix == ".toml"
                    and child.name not in SOURCE_DOCUMENTS
                ):
                    try:
                        load_catalog(child)
                    except LoadoutError:
                        continue
                    qualified.append(f"{entry.name}/{child.name.removesuffix('.toml')}")
            if qualified:
                names.extend(qualified)
            else:
                names.append(entry.name)
    return tuple(dict.fromkeys(names))


def vendored_catalog_path(root: Path, name: str) -> Path:
    kit_name(name)
    qualifier, slash, _ = name.partition("/")
    if slash and _part_directory(qualifier):
        raise LoadoutError(
            f"{name!r}: the catalog part folders ({RESERVED_NAMES}) are reserved; use an "
            "unqualified kit name or rename the source qualifier"
        )
    directory = vendored_root(root) / name
    return directory.with_name(directory.name + ".toml")


def vendored_path(root: Path, name: str) -> Path:
    manifest = vendored_catalog_path(root, name)
    directory = vendored_root(root) / name
    if _part_directory(directory.name):
        return manifest
    if manifest.exists() and directory.exists():
        raise LoadoutError(f"ambiguous kit {name!r}: both {directory} and {manifest} exist")
    return manifest if manifest.exists() else directory


def contained(root: Path, name: str | None = None) -> None:
    """What every kit command checks before it reads or writes `loadout/`: sync's
    input containment, and no link at all on the way to the config or the copy, since
    both are written and a copy is replaced wholesale."""
    refuse_external_links(root, EXCLUDED_DIRECTORIES, describe_link=describe_project_input_link)
    _no_symlinks(project_config_path(root), root)
    if name is not None:
        _no_symlinks(vendored_path(root, name), root)


class KitNotFound(LoadoutError):
    """No vendored copy, source or bundled kit answers to the name. `offered` is
    what the resolver that looked could have resolved, so the message lists those rather
    than reading the machine's sources again (review 3, batch 4.2)."""

    def __init__(self, message: str, *, offered: Iterable[str] = ()) -> None:
        super().__init__(message)
        self.offered = tuple(offered)


class NoGlobalSource(LoadoutError):
    """No machine config, so no source can offer a kit."""


def kit_sources() -> tuple[Source, ...]:
    """Every source the machine's global manifest declares that offers kits.

    Project scope carries no `[[source]]` list of its own, and must not: a path in
    a committed file is wrong for everyone who is not its author. So a linked
    name resolves through the machine config, which is where this machine's paths
    already live (ADR 0010).
    """
    path = machine_config_path()
    machine = load_machine_config(path)
    if machine is None:
        raise NoGlobalSource(
            f"no machine config at {path}, so a linked kit has nowhere to resolve from; "
            f"run `loadout init global`"
        )
    manifest = load_manifest(manifest_path(machine.source))
    sources = tuple(s for s in manifest.sources if KITS.use in s.use)
    return sources


def resolve_kit(
    name: str, root: Path, *, upstream: Callable[[str], ResolvedItem] | None = None
) -> ResolvedItem:
    """A kit name, resolved the way a fragment name is — one level up.

    A vendored copy stops resolution before the machine config is even read. That
    is what lets a clone build without the kit repo, and it is why switching
    between linked and vendored is not a migration: same source, same list,
    a different place it resolves from.
    """
    local = vendored_path(root, name)
    if local.exists():
        return ResolvedItem(name=name, source=VENDORED, path=local, kind="vendored")

    try:
        return (upstream or resolve_upstream_kit)(name)
    except KitNotFound as error:
        raise LoadoutError(_not_found(name, root, error.offered, configured=True)) from error
    except NoGlobalSource as error:
        raise LoadoutError(_not_found(name, root, (), configured=False)) from error


def source_kit_names(source: Source) -> tuple[str, ...]:
    """Kits a source's `kits/` directory can resolve by name."""
    kits_dir = source.path / KITS_SUBDIR
    if not kits_dir.is_dir():
        return ()
    names: list[str] = []
    for entry in sorted(kits_dir.iterdir()):
        if _part_directory(entry.name) and entry.is_dir():
            continue
        if entry.is_file() and entry.suffix == ".toml":
            try:
                load_catalog(entry)
            except LoadoutError:
                continue
            names.append(entry.name.removesuffix(".toml"))
        elif entry.is_dir():
            names.append(entry.name)
    return tuple(dict.fromkeys(names))


def _not_found(name: str, root: Path, offered: Iterable[str], *, configured: bool) -> str:
    names = sorted(set(offered) | set(vendored_names(root)) | set(BUNDLED_KITS))
    sentences = [f"kit {name!r} not found."]
    if not configured:
        sentences.append(
            "No global source is configured, so only vendored and bundled kits resolve."
        )
    if _part_directory(bare := name.rsplit("/", 1)[-1]):
        sentences.append(
            f"The catalog part folders ({RESERVED_NAMES}) are reserved. Rename a directory "
            f"kit called {bare} and update its references, or use the catalog form {bare}.toml."
        )
    sentences.append(f"Available: {', '.join(names)}.")
    sentences.append("Run 'loadout kit add' to choose.")
    return " ".join(sentences)


def resolve_upstream_kit(name: str, *, offering: tuple[Source, ...] | None = None) -> ResolvedItem:
    kit_name(name)
    bundled = bundled_kit(name)
    if bundled is not None and not machine_config_path().exists():
        return _bundled_kit(name, bundled)
    sources = kit_sources() if offering is None else offering
    bare = name
    if "/" in name:
        qualifier, bare = name.split("/")
        sources = tuple(s for s in sources if s.name == qualifier)
        if not sources:
            raise LoadoutError(f"unknown source {qualifier!r} in {name!r}")
    hits: list[ResolvedItem] = []
    searched: list[str] = []
    suffixes = (".toml",) if _part_directory(bare) else ("", ".toml")
    for source in sources:
        for suffix in suffixes:
            candidate = source.path / KITS_SUBDIR / (bare + suffix)
            searched.append(str(candidate))
            if candidate.exists() or candidate.is_symlink():
                if not candidate.resolve().is_relative_to((source.path / KITS_SUBDIR).resolve()):
                    raise LoadoutError(f"kit name escapes its source: {name!r}")
                if suffix and not candidate.is_file():
                    raise LoadoutError(f"kit manifest is not a file: {candidate}")
                if not suffix and not candidate.is_dir():
                    raise LoadoutError(f"kit is not a directory: {candidate}")
                hits.append(ResolvedItem(bare, source.name, candidate))
    if len(hits) > 1:
        raise LoadoutError(
            f"{name!r} is ambiguous across sources or formats: "
            + ", ".join(str(h.path) for h in hits)
        )
    if hits:
        return hits[0]
    if bundled is not None:
        return _bundled_kit(name, bundled)
    raise KitNotFound(
        f"kits not found: {name!r}. Searched {', '.join(searched) or '(no source offers kits)'}.",
        offered=(offer for source in sources for offer in source_kit_names(source)),
    )


def upstream_or_none(name: str) -> ResolvedItem | None:
    """The kit a vendored copy of `name` came from, or None when nothing resolves it."""
    try:
        return resolve_upstream_kit(name)
    except LoadoutError:
        return None


def _bundled_kit(name: str, path: Path) -> ResolvedItem:
    if not (path / "instructions.md").is_file():
        raise LoadoutError(f"bundled kit missing at {path}; reinstall the loadout package")
    return ResolvedItem(name=name, source=BUNDLED, path=path, kind="bundled")


def declare(root: Path, name: str) -> bool:
    """Add a name to the project config, preserving its TOML syntax tree."""
    path = project_config_path(root)
    _no_symlinks(path, root)
    config = load_project_config(path)
    if name in config.kits:
        return False
    kit_name(name)
    document = tomlkit.parse(path.read_text(encoding="utf-8"))
    document["kits"] = [*config.kits, name]
    replace_text(path, tomlkit.dumps(document), root)
    return True


def record_hash(root: Path, name: str, digest: str) -> None:
    """Record the content hash of a vendored copy, replacing any earlier one."""
    path = project_config_path(root)
    _no_symlinks(path, root)
    key = key_name(("kit", name, "vendored"))
    document = f"[{key_name(('kit', name))}]\nvendored = {json.dumps(digest)}\n"
    replace_text(
        path, apply_paths(path.read_text(encoding="utf-8"), frozenset({key}), document), root
    )


def _catalog_parts(manifest: Path) -> tuple[tuple[str, Path], ...]:
    try:
        return load_catalog(manifest).parts
    except LoadoutError:
        return ()


def owned_parts(local: Path, upstream: Path | None) -> tuple[Path, ...]:
    """Parts of a vendored manifest or its upstream that are here and no sibling uses."""
    try:
        others = {
            part for sibling in sibling_manifests(local) for _, part in load_catalog(sibling).parts
        }
    except (LoadoutError, OSError) as error:
        raise LoadoutError(f"cannot determine which kit parts are shared: {error}") from error
    relocated = (
        ()
        if upstream is None
        else (
            local.parent / part.relative_to(upstream.parent)
            for kind, part in _catalog_parts(upstream)
            if kind != PARTIALS_SUBDIR
        )
    )
    candidates = dict.fromkeys((*(part for _, part in _catalog_parts(local)), *relocated))
    return tuple(part for part in candidates if part not in others and part.exists())


def vendored_files(root: Path, name: str, upstream: Path | None) -> tuple[Path, ...]:
    """The vendored copy's files; with `upstream`, also the parts its source names that sit
    where the copy would put them, which an edited copy's refusal lists for deletion."""
    local = vendored_path(root, name)
    if local.is_file():
        upstream_manifest = upstream if upstream is not None and upstream.is_file() else None
        return (local, *sorted(owned_parts(local, upstream_manifest)))
    return (local,)


def remove_vendored(root: Path, name: str) -> None:
    """Delete an unedited vendored copy's own files, and each part folder that leaves empty."""
    files = vendored_files(root, name, None)
    for path in files:
        _no_symlinks(path, root)
    history = (
        next((p for p in sorted(files[0].rglob("*")) if p.name in VERSION_CONTROL), None)
        if files[0].is_dir()
        else None
    )
    if history is not None:
        raise LoadoutError(
            f"{history.relative_to(root)} is version control inside the vendored copy of {name}, "
            "which the copy's hash does not cover; move it out of the copy, then run the "
            "command again"
        )
    for path in files:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    base = vendored_root(root)
    for path in files[1:]:
        folder = path.parent
        while (
            folder != base
            and folder.is_relative_to(base)
            and folder.is_dir()
            and not any(folder.iterdir())
        ):
            folder.rmdir()
            folder = folder.parent


def _without_block(text: str, key: str) -> str:
    updated = apply_paths(text, frozenset({key}), "")
    # The blank line `record_hash` put before the block stays with the section above it.
    if updated == text or text.endswith("\n\n") or not updated.strip():
        return updated
    return updated.rstrip("\n") + "\n"


def unrecorded_config(root: Path, name: str) -> str:
    """The project config without the kit's recorded hash; a `harnesses` limit beside it
    stays, and the `[kit.<name>]` block goes only when nothing else is in it."""
    path = project_config_path(root)
    _no_symlinks(path, root)
    limited = dict(load_project_config(path).kit_harnesses)
    key = key_name(("kit", name, "vendored") if name in limited else ("kit", name))
    return _without_block(path.read_text(encoding="utf-8"), key)


def without_kit(text: str, name: str, *, table: str | None = None) -> str:
    """`text` with the kit's name out of the `kits` list, in `table` when given, the list gone
    once empty, and its `[kit.<name>]` block gone."""
    document = tomlkit.parse(text)
    holder = document if table is None else document[table]
    assert isinstance(holder, dict)
    kits = holder["kits"]
    assert isinstance(kits, list)
    del kits[kits.index(name)]
    if not kits:
        del holder["kits"]
    return _without_block(tomlkit.dumps(document), key_name(("kit", name)))


def undeclared_config(root: Path, name: str) -> str:
    """The project config without the kit: its name out of `kits` and its `[kit.<name>]` block gone."""
    path = project_config_path(root)
    _no_symlinks(path, root)
    return without_kit(path.read_text(encoding="utf-8"), name)


def write_project_config(root: Path, text: str) -> None:
    replace_text(project_config_path(root), text, root)


def unrecord_hash(root: Path, name: str) -> None:
    """Drop the recorded hash so the kit resolves from a source."""
    write_project_config(root, unrecorded_config(root, name))


def copy_tree(source: Path, destination: Path, *, kit: bool = True) -> None:
    """Copy bytes and modes; replace directories, but refuse conflicting catalog files."""
    if source.is_file():
        files = load_catalog(source).files()
        for path in files:
            target = (
                destination
                if path == source
                else destination.parent / path.relative_to(source.parent)
            )
            if target.exists() and target.read_bytes() != path.read_bytes():
                raise LoadoutError(f"catalog copy would replace existing content: {target}")
        for path in files:
            target = (
                destination
                if path == source
                else destination.parent / path.relative_to(source.parent)
            )
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
            shutil.copymode(path, target)
        return
    if kit:
        validate_directory_partials(source)
    files = kit_files(source) if kit else _directory_files(source)
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    for relative in files:
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
        shutil.copymode(source / relative, target)


def kit_divergence(root: Path) -> list[str]:
    """Vendored kits whose content no longer matches the recorded hash.

    Reported rather than failed: a vendored copy is source, and a user editing
    their own source is not drift. See ADR 0014.
    """
    path = project_config_path(root)
    if not path.is_file():
        return []
    config = load_project_config(path)
    return [
        name
        for name in config.kits
        if (recorded := config.vendored_hash(name)) is not None
        and (local := vendored_path(root, name)).exists()
        and tree_hash(local) != recorded
    ]


def has_local_edits(local: Path, recorded: str | None, upstream: Path | None) -> bool:
    """A copy whose hash differs from the recorded one, or with none recorded, from upstream's."""
    current = tree_hash(local)
    return current != recorded and not (
        recorded is None and upstream is not None and current == tree_hash(upstream)
    )


def unverifiable_kits(root: Path) -> list[str]:
    """Vendored copies with no recorded hash, so nothing can vouch for them.

    A distinct state from divergence, and it has to be reported separately
    because it is the *absence* of the evidence divergence is measured against:
    `kit_divergence` can only speak about copies it has a base for, so a
    missing hash reads there as "no divergence" rather than "cannot say".

    `loadout harness add` produced exactly this state until it stopped rewriting
    the config from scratch, so repos are in it today with nothing to tell them.
    """
    path = project_config_path(root)
    if not path.is_file():
        return []
    config = load_project_config(path)
    return [
        name
        for name in config.kits
        if config.vendored_hash(name) is None and vendored_path(root, name).exists()
    ]


def kit_files(tree: Path) -> tuple[Path, ...]:
    """Sorted content paths relative to the directory or manifest parent, excluding build output."""
    if tree.is_file():
        return tuple(p.relative_to(tree.parent) for p in load_catalog(tree).files())
    _refuse_partial_links(tree)
    return _directory_files(tree)


def validate_directory_partials(tree: Path) -> None:
    read_partial = cached_partial_reader()
    for skill in discover_skills(tree / "skills"):
        document = skill.document
        for line, name in skill_includes(document.read_bytes(), str(document)):
            read_partial(name, f"{document}:{line}", skill.partial_folders)


def _refuse_partial_links(tree: Path) -> None:
    folder = tree / PARTIALS_SUBDIR
    if not folder.exists() and not folder.is_symlink():
        return
    try:
        _no_symlinks(folder, tree)
    except LoadoutError as error:
        raise LoadoutError(f"{describe_project_input_link(folder, tree)}: {error}") from error
    if link := next((path for path in sorted(folder.rglob("*")) if path.is_symlink()), None):
        raise LoadoutError(f"path is a symlink: {describe_project_input_link(link, tree)}")


def _directory_files(tree: Path) -> tuple[Path, ...]:
    if not tree.is_dir():
        return ()
    return tuple(
        sorted(
            item.relative_to(tree)
            for item in tree.rglob("*")
            if item.is_file() and not excluded(item.relative_to(tree))
        )
    )


def kit_base(tree: Path) -> Path:
    """The folder a kit's `kit_files` are relative to: a catalog manifest's folder."""
    return tree.parent if tree.is_file() else tree


def tree_hash(tree: Path, *, kit: bool = True) -> str:
    """A content hash of a kit, independent of where the tree sits.

    Path-independent by construction — only paths *relative* to the kit root
    are hashed — so vendoring does not change the hash, which is what lets one
    recorded value compare a copy against its upstream.

    A git SHA would not do: a kit may come from a plain directory with no
    repository behind it.
    """
    digest = hashlib.sha256()
    for relative in kit_files(tree) if kit else _directory_files(tree):
        path = kit_base(tree) / relative
        payload = path.read_bytes()
        digest.update(relative.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(b"x" if path.stat().st_mode & 0o111 else b"-")
        digest.update(b"\0")
        # The length pins the boundary, so no arrangement of bytes across two
        # files can collide with a different arrangement across two others.
        digest.update(str(len(payload)).encode("ascii"))
        digest.update(b"\0")
        digest.update(payload)
        digest.update(b"\0")
    return HASH_PREFIX + digest.hexdigest()
