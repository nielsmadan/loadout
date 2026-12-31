from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from . import antigravity_limits, json_text
from .agent_policy import agents_for, refuse_unknown_agents, refuse_unreached_agents
from .composition import HEADER, compose, for_destination, fragment_paths, load_fragment, render
from .containment import is_read_through, refuse_escaping, refuse_external_links
from .destinations import resolve_destination
from .documents import merge_documents
from .errors import LoadoutError
from .harnesses import (
    ANTIGRAVITY_CONFIG,
    ANTIGRAVITY_SETTINGS,
    DIRECTORY_SLICES,
    MODEL_KEYS,
    SHARED_PROJECT_SKILLS,
    SHARED_SKILL_READERS,
    SliceOutput,
)
from .item_harnesses import reaches
from .kit_catalog import Catalog, contribution_paths, load_catalogs
from .kits import resolve_kit, resolve_upstream_kit
from .machine import Registration, is_registered, registration, unregistered
from .manifest import (
    DEFAULT_MODEL_CHANGE_POLICY,
    MANIFEST_NAME,
    InstructionTarget,
    Manifest,
    ModuleConfigTarget,
    PermissionTarget,
    SkillsTarget,
    declared_profile_files,
    declaring_file,
    load_manifest,
    load_profile,
    manifest_path,
    target_harness,
)
from .model_changes import ModelChangeScope, ModelFile
from .module_config import MODULE_CONFIG_SUBDIR, discover_module_config
from .output import Copied, FrozenFile, Merged, Output, SharedText, output_record_paths
from .partials import SOURCE_PARTIAL_FOLDERS, ReadPartial, cached_partial_reader, load_partial
from .permissions.merge import merge_rules
from .permissions.renderers import (
    MCP_NAMESPACE_HARNESS,
    REMOVE_KEY,
    RENDERERS,
    DocumentJsonSpec,
    DocumentTextSpec,
    JsonSpec,
    MergedJsonSpec,
    MergedTomlSpec,
    TextSpec,
    ValueSpec,
    ValuesSpec,
    cursor_permissions,
    evicted_keys,
    refuse_mcp_namespace_overlap,
    render_pi_project,
)
from .permissions.rules import EMPTY_RULES, Rules, parse_rules
from .personal import (
    NO_PERSONAL,
    PersonalInputs,
    PersonalParts,
    PersonalReport,
    PersonalSkill,
    PersonalSkills,
    PersonalTier,
    TeamViews,
    claude_server_selection,
    opencode_instruction_paths,
    personal_documents,
    personal_inputs,
    personal_parts,
    personal_skills,
)
from .project import (
    PROJECT_CONFIG_NAME,
    PROJECT_DIR,
    PROJECT_PRESET,
    ProjectConfig,
    load_project_config,
    project_config_path,
    project_slices,
    writes_shared_skills,
)
from .record import owned_now, read_record, render_record
from .resolve import INSTRUCTIONS, SETTINGS, ResolvedItem, json_slice, resolve_item
from .runtime_paths import ANTIGRAVITY_MODULE_RESERVED, antigravity_private_paths, harness_owned
from .server_policy import (
    HarnessView,
    ServerPolicy,
    aliased_rules,
    aliased_servers,
    harness_view,
    refuse_unknown_servers,
    without_server_rules,
)
from .servers import SERVERS_SOURCE, Server, parse_servers
from .skill_policy import (
    SkillPolicy,
    check_skill_aliases,
    named_placements,
    placed_skill,
    reaching_skill_harnesses,
    refuse_unknown_skill_names,
    refuse_unknown_skills,
    render_skill_for,
    selected_skill_harnesses,
)
from .skills import (
    EXCLUDED_DIRECTORIES,
    SKILL_DOCUMENT,
    Skill,
    check_skill_agents,
    describe_project_input_link,
    discover_skills,
    render_skill,
    skill_source,
)
from .sources import Source, SourceParser, parse_sources, select_overrides
from .stealth_preset import TargetFacts, target_facts
from .stealth_registry import find_by_folder, load_registry, stealth_path, unregistered_stealth
from .subagents import (
    AGENTS_SUBDIR,
    Agent,
    agent_file_name,
    discover_agents,
    parse_agent,
    render_agent,
)
from .surgery import concat_documents
from .targets import Identity, identities, load_targets, target_of_source
from .toml_paths import key_name, leaf_values, overlapping_keys
from .worktrees import linked_worktree_source
from .written import WrittenEntry, codex_server_ownership, read_written, recorded_keys

PERMISSIONS_SOURCE = "permissions.toml"
PROJECT_DOCUMENTS = {"hooks": "hooks.json", "plugins": "plugins.json"}


@dataclass(frozen=True)
class RenderContext:
    """What a render reads from outside the source: where a destination lands, where a
    kit that is not vendored comes from, how a manifest's sources are found, and
    which root may render global scope."""

    destination: Callable[[str, str], Path] = resolve_destination
    upstream: Callable[[str], ResolvedItem] = resolve_upstream_kit
    sources: SourceParser = parse_sources
    registration: Callable[[], Registration] = registration
    personal: PersonalTier = NO_PERSONAL
    # A named target's render: global scope alone, its keys owned by its own record.
    target: str | None = None
    environ: Mapping[str, str] | None = None


@dataclass(frozen=True)
class ProjectRender:
    outputs: dict[Path, Output]
    team: dict[Path, Output]
    report: PersonalReport


def refuse_unregistered_global(root: Path, context: RenderContext | None = None) -> None:
    """Global scope writes anywhere under HOME, so it renders only from the source this
    machine registered; a cloned or PR-added `loadout.toml` stops here, before any of it
    is read (ADR 0031)."""
    refuse_unregistered_manifest(root, held=manifest_path(root).is_file(), context=context)


def _stealth_refusal(root: Path) -> LoadoutError | None:
    from .stealth_manifest import (  # noqa: PLC0415 - stealth_manifest imports emit
        holds_stealth,
        renamed_table,
    )

    if (renamed := renamed_table(root)) is not None:
        return renamed
    if not holds_stealth(root):
        return None
    if (found := find_by_folder(load_registry(stealth_path()), root.resolve())) is not None:
        return LoadoutError(
            f"{root} is the registered stealth source {found.name}; sync and check it with "
            f"`loadout sync --stealth {found.name}`; other commands do not apply to a stealth folder"
        )
    return unregistered_stealth(root)


def refuse_unregistered_manifest(
    root: Path,
    *,
    held: bool,
    context: RenderContext | None = None,
    staged_as: str | None = None,
) -> None:
    """As `refuse_unregistered_global`, where `held` says whether the manifest is in the
    snapshot a caller renders, such as the index, in place of the disk (review 4, 2.3).
    The remedy fits the cause (review 5, batch 4.1): a linked worktree of the registered
    source runs there, and a manifest only the index holds, `staged_as`, is unstaged."""
    if not held:
        return
    found = (context or RenderContext()).registration()
    if is_registered(root, found.source):
        return
    if (refusal := _stealth_refusal(root)) is not None:
        raise refusal
    if names := target_of_source(root, load_targets().values()):
        which = f"target {names[0]}" if len(names) == 1 else f"targets {', '.join(names)}"
        raise LoadoutError(
            f"{root} is the source of {which}, not this machine's registered source; "
            f"run `loadout sync --target {names[0]}` or `loadout check --target {names[0]}`"
        )
    if (source := linked_worktree_source(root, found)) is not None:
        raise LoadoutError(
            f"{root} is a linked worktree of the registered source {source}; run this from {source}"
        )
    if staged_as is not None and found.error is None:
        raise LoadoutError(
            f"{root}: the index holds a global setup ({staged_as}), but this folder is not "
            f"this machine's registered source; if it should not carry one, unstage it with "
            f"`git rm --cached -- {staged_as}`"
        )
    raise unregistered(root, found)


@dataclass(frozen=True)
class ProjectKits:
    """A project's kits, resolved once per render."""

    paths: tuple[Path, ...] = ()
    catalogs: Mapping[Path, Catalog] = field(default_factory=dict)
    # A kit's `[kit.<name>] harnesses`, by its resolved path; a kit absent here reaches all.
    limits: Mapping[Path, tuple[str, ...]] = field(default_factory=dict)
    # The name each path was listed under, for messages; empty when built from paths alone.
    names: Mapping[Path, str] = field(default_factory=dict)

    def contributions(self, slice_name: str) -> tuple[Path, ...]:
        return contribution_paths(self.paths, slice_name, catalogs=self.catalogs)

    def name(self, path: Path) -> str:
        return self.names.get(path, path.name)

    def _keeping(self, keep: Callable[[Path], bool]) -> ProjectKits:
        return ProjectKits(
            tuple(path for path in self.paths if keep(path)), self.catalogs, self.limits, self.names
        )

    def for_harness(self, harness: str) -> ProjectKits:
        return self._keeping(lambda path: reaches(self.limits.get(path), harness))

    def reaching_any(self) -> ProjectKits:
        return self._keeping(lambda path: self.limits.get(path) != ())


def project_kits(root: Path, config: ProjectConfig, context: RenderContext) -> ProjectKits:
    paths = tuple(resolve_kit(name, root, upstream=context.upstream).path for name in config.kits)
    return ProjectKits(
        paths,
        load_catalogs(paths),
        kit_limits(config.kits, paths, config.kit_harnesses),
        dict(zip(paths, config.kits, strict=True)),
    )


def kit_limits(
    names: tuple[str, ...],
    paths: tuple[Path, ...],
    harnesses: tuple[tuple[str, tuple[str, ...]], ...],
) -> dict[Path, tuple[str, ...]]:
    limited = dict(harnesses)
    return {path: limited[name] for name, path in zip(names, paths, strict=True) if name in limited}


def permission_sources(manifest: Manifest) -> tuple[Source, ...]:
    """Every source offering permissions.toml, in manifest order.

    Order is load-bearing, not incidental: `merge_rules` resolves a decision
    order-independently but keeps emission order from tier order, and OpenCode
    and Pi are last-match-wins. So the manifest's `[[source]]` order is the tier
    order — lowest priority first. A source without the file contributes no
    tier, so a manifest with none renders as one whose file is empty.
    """
    return tuple(
        source
        for source in manifest.sources
        if "permissions" in source.use and (source.path / PERMISSIONS_SOURCE).is_file()
    )


def global_rules(manifest: Manifest) -> Rules:
    """Every permission source's rules merged, lowest priority first."""
    return merge_rules(
        *(
            aliased_rules(
                parse_rules(source.path / PERMISSIONS_SOURCE), _source_renames(source, manifest)
            )
            for source in permission_sources(manifest)
        )
    )


GlobalView = Callable[[PermissionTarget], HarnessView]

# Codex keys a server's approval policy off its definition table, so policy for a server it
# is not given would declare a server with no command, and Codex refuses that config.
CODEX_POLICY_RENDERERS = frozenset({"codex-config", "codex-mcp-permissions"})


def renderable_rules(view: HarnessView, renderers: Iterable[str]) -> Rules:
    """The rules a target can carry: a Codex policy renderer drops every rule naming a server
    withheld from Codex, not only its allows."""
    if CODEX_POLICY_RENDERERS.isdisjoint(renderers):
        return view.rules
    return without_server_rules(view.rules, view.withheld)


def global_view(manifest: Manifest) -> GlobalView:
    """What each target's harness gets of the global rules and servers; a target whose
    harness is unknown gets all of them."""
    every_rule = global_rules(manifest)
    defined = global_servers(manifest)
    every_server = aliased_in(declaring_file(manifest), defined, manifest.server_policies)
    try:
        refuse_unknown_servers(manifest.server_policies, defined, "no source")
    except LoadoutError as error:
        raise LoadoutError(f"{declaring_file(manifest)}: {error}") from error

    def view(target: PermissionTarget) -> HarnessView:
        harness = target_harness(target)
        if harness is None:
            return HarnessView(every_rule, every_server)
        return harness_view(every_rule, every_server, manifest.server_policies, harness)

    return view


def _defined_renames(
    policies: tuple[ServerPolicy, ...], defined: Mapping[str, Server]
) -> dict[str, str]:
    return {
        policy.name: policy.alias
        for policy in policies
        if policy.alias is not None and policy.name in defined
    }


def _source_renames(source: Source, manifest: Manifest) -> dict[str, str]:
    if (
        not manifest.server_policies
        or "mcp" not in source.use
        or source.path.resolve() == declaring_file(manifest).parent.resolve()
    ):
        return {}
    return _defined_renames(manifest.server_policies, parse_servers(source.path / SERVERS_SOURCE))


def aliased_in(
    declared: Path, servers: Mapping[str, Server], policies: tuple[ServerPolicy, ...]
) -> dict[str, Server]:
    try:
        return aliased_servers(servers, policies)
    except LoadoutError as error:
        raise LoadoutError(f"{declared}: {error}") from error


def _load_base(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise LoadoutError(f"base document not found: {path}")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise LoadoutError(f"{path}: invalid JSON: {error}") from error
    if not isinstance(document, dict):
        raise LoadoutError(f"{path}: base document must be a JSON object")
    permissions = document.get("permissions")
    if permissions is not None and not isinstance(permissions, dict):
        raise LoadoutError(f"{path}: base document's permissions must be a JSON object")
    return document


def _load_existing(path: Path) -> dict[str, Any]:
    """Foreign keys in a harness's own config file, carried forward.

    Only keys loadout does not generate survive: every renderer assigns its owned
    key unconditionally, so the owned subtree is always regenerated and can never
    feed back. See ADR 0001's amendment. A file that does not parse has none to carry;
    sync refuses it unless forced (`SharedText`).
    """
    if not path.is_file():
        return {}
    try:
        document = json_text.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return document if isinstance(document, dict) else {}


def _preserved(path: Path, keys: tuple[str, ...]) -> dict[str, Any]:
    if not keys or not path.is_file():
        return {}
    try:
        existing = json_text.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise LoadoutError(f"{path}: invalid JSON: {error}") from error
    if not isinstance(existing, dict):
        raise LoadoutError(f"{path}: existing output must be a JSON object")
    return {key: existing[key] for key in keys if key in existing}


def _resolve_renderer(
    name: str, label: str
) -> (
    JsonSpec
    | TextSpec
    | ValueSpec
    | ValuesSpec
    | DocumentTextSpec
    | DocumentJsonSpec
    | MergedTomlSpec
    | MergedJsonSpec
):
    spec = RENDERERS.get(name)
    if spec is None:
        known = ", ".join(sorted(RENDERERS))
        raise LoadoutError(f"{label}: unknown renderer {name!r} (known: {known})")
    return spec


def _serialize_json(document: dict[str, Any], ensure_ascii: bool = False) -> str:
    """Serialisation is a property of the file, not of one contributing slice.

    A document composed only of key contributors has no transformer to take a
    setting from, so the default stands rather than being inherited from
    whichever slice happened to run.
    """
    return json_text.dumps(document, ensure_ascii=ensure_ascii) + "\n"


def settings_document(target: PermissionTarget, manifest: Manifest, root: Path) -> dict[str, Any]:
    """The document this target's renderer writes its own keys into.

    Settings is the **residual** slice, not a peer of the others: permissions
    owns `permissions.allow`/`deny`/`ask`, and settings owns everything else in
    the same file. Each owning slice regenerates its keys unconditionally, so
    generated content can never feed back (ADR 0001) while hand-maintained keys
    survive untouched.

    `base` names a file and `settings` names fragments that compose into one —
    two spellings of the same input, so at most one is set.
    """
    if target.settings:
        parts = [
            _load_base(resolve_item(manifest.sources, name, SETTINGS).path)
            for name in target.settings
        ]
        return merge_documents(*parts)
    return _load_base(root / str(target.base)) if target.base else {}


def slice_document(names: tuple[str, ...], slice_name: str, manifest: Manifest) -> dict[str, Any]:
    """Compose one slice's fragments into a document."""
    kind = json_slice(slice_name)
    return merge_documents(
        *(_load_base(resolve_item(manifest.sources, name, kind).path) for name in names)
    )


def global_servers(manifest: Manifest) -> dict[str, Server]:
    """Every server every source offering mcp.toml declares, last source wins."""
    servers: dict[str, Server] = {}
    for source in manifest.sources:
        if "mcp" in source.use:
            servers.update(parse_servers(source.path / SERVERS_SOURCE))
    return servers


def _permission_content(
    target: PermissionTarget, servers: dict[str, Server], manifest: Manifest
) -> dict[str, Any]:
    """What a permission-shaped target renders from, besides Rules.

    The servers renderers take `dict[str, Server]` rather than a fragment
    composition — there is no `content_slice` to name, since a server has one
    source of truth (mcp.toml), not fragments to merge.
    """
    if target.renderer.endswith("-servers") or target.renderer == "codex-config":
        return dict(servers)
    if target.content_slice is not None:
        return slice_document(target.content, target.content_slice, manifest)
    return {}


def _refuse_composition(
    contributors: list[tuple[PermissionTarget, dict[str, Any], dict[str, Any]]],
    path: Path,
    description: str,
    suffix: str,
) -> None:
    """A file with a single owner cannot take a second slice.

    Threading through a renderer that builds its document from scratch would
    silently discard everything rendered before it, so this refuses instead.
    """
    if len(contributors) == 1:
        return
    first = contributors[0][0]
    others = ", ".join(target.name for target, _, _ in contributors[1:])
    raise LoadoutError(
        f"permissions.{first.name}: {path} {description}, so it cannot compose "
        f"with {others}; {suffix}"
    )


def _compose_merged(
    contributors: list[tuple[PermissionTarget, dict[str, Any], dict[str, Any]]],
    rules: Rules,
    path: Path,
) -> Merged | None:
    """Every slice writing this file, unioned into one application.

    Applying each slice on its own would mean the second read the first's result —
    ADR 0001's feedback loop, one layer down — so the declared keys are unioned and
    the fragments concatenated, and `write_all` touches the destination once.
    """
    specs = [
        _resolve_renderer(target.renderer, f"permissions.{target.name}")
        for target, _, _ in contributors
    ]
    if not any(isinstance(spec, MergedTomlSpec | MergedJsonSpec) for spec in specs):
        return None

    first = contributors[0][0]
    plain = ", ".join(
        target.name
        for (target, _, _), spec in zip(contributors, specs, strict=True)
        if not isinstance(spec, MergedTomlSpec | MergedJsonSpec)
    )
    if plain:
        raise LoadoutError(
            f"permissions.{first.name}: {path} is merged into a file loadout does not "
            f"own, so it cannot compose with {plain}, which rewrite it whole"
        )

    json_specs = [spec for spec in specs if isinstance(spec, MergedJsonSpec)]
    if json_specs:
        if len(json_specs) != len(specs):
            raise LoadoutError(
                f"permissions.{first.name}: {path} is JSON to one slice and TOML to another"
            )
        owned_keys: frozenset[str] = frozenset()
        residuals: dict[str, Any] = {}
        rendered: dict[str, Any] = {}
        for (target, residual, content), json_spec in zip(contributors, json_specs, strict=True):
            taken = sorted(owned_keys & json_spec.owns)
            if taken:
                raise LoadoutError(
                    f"permissions.{target.name}: {', '.join(taken)} is already owned by "
                    f"another slice writing {path}"
                )
            owned_keys |= json_spec.owns
            residuals.update(residual)
            rendered.update(json_spec.fn(rules if target.select_all else EMPTY_RULES, content))
        settings = frozenset().union(
            *(
                _settings_leaves(target, residual, owned_keys, spec.reserved_settings)
                for (target, residual, _), spec in zip(contributors, json_specs, strict=True)
            )
        )
        document = json.dumps({**residuals, **rendered}, indent=2, ensure_ascii=False)
        guard_new = frozenset(key for spec in json_specs if spec.guard_new for key in spec.owns)
        return Merged(owned_keys | settings, document, format="json", guard_new=guard_new)

    owned: set[str] = set()
    fragments: list[str] = []
    for (target, _, content), spec in zip(contributors, specs, strict=True):
        assert isinstance(spec, MergedTomlSpec)
        declared = spec.owns(content) if callable(spec.owns) else spec.owns
        clash = overlapping_keys(frozenset(owned), declared)
        if clash:
            raise LoadoutError(
                f"permissions.{target.name}: {sorted(clash)} is already owned by another "
                f"slice writing {path}; two slices declaring one key cannot both be "
                f"stripped and rewritten"
            )
        owned |= declared
        fragments.append(spec.fn(rules, content))
    return Merged(frozenset(owned), concat_documents(tuple(fragments)))


def _apply_value_renderer(
    spec: ValueSpec | ValuesSpec,
    target: PermissionTarget,
    content: dict[str, Any],
    document: dict[str, Any],
    label: str,
) -> None:
    if isinstance(spec, ValueSpec):
        if target.owned_key is None:
            raise LoadoutError(
                f"{label}: its renderer produces one key's value, but the preset "
                f"names no owned_key for it to be written under"
            )
        document[target.owned_key] = spec.fn(content)
        return
    if target.owned_key is not None:
        raise LoadoutError(
            f"{label}: its renderer produces several keys, but the preset "
            f"names owned_key {target.owned_key!r}"
        )
    document.update(spec.fn(content))


def _settings_leaves(
    target: PermissionTarget,
    residual: dict[str, Any],
    generated: frozenset[str],
    reserved: frozenset[str] = frozenset(),
) -> frozenset[str]:
    """The leaves a settings fragment sets in a file the harness shares with its own state.

    Owned one leaf at a time, so a table the harness also writes keeps its other keys.
    """
    if REMOVE_KEY in residual:
        raise LoadoutError(
            f"permissions.{target.name}: `{REMOVE_KEY}` is Codex defaults vocabulary; a "
            "settings fragment stops managing a key when the fragment leaves it out"
        )
    clash = sorted(set(residual) & generated)
    if clash:
        raise LoadoutError(
            f"permissions.{target.name}: the settings fragment sets {', '.join(clash)}, "
            f"which the {target.name} slice generates; remove it from the fragment"
        )
    if protected := sorted(set(residual) & reserved):
        raise LoadoutError(
            f"permissions.{target.name}: the settings fragment cannot manage {', '.join(protected)}"
        )
    return frozenset(key_name(path) for path, _ in leaf_values(residual))


def _attach_records(
    document: str | Merged,
    contributors: list[tuple[PermissionTarget, dict[str, Any], dict[str, Any]]],
    manifest: Manifest,
    *,
    previous: frozenset[str] | None = None,
) -> str | Merged:
    """Union the recorded keys into what gets stripped, and say what to record next.

    A renderer whose `owns` is a function of its content has *derived* ownership,
    which cannot express a removal on its own: drop a key from the fragment and it
    is no longer named, so nothing strips it and it survives every later run. The
    record is the other half — what was written last time — and the union of the
    two is what makes deletion work (ADR 0017).

    The record sits beside the fragment it belongs to. A slice composing several
    fragments keeps one record, beside the first, because the keys belong to the
    composed document rather than to any one fragment.

    With `previous`, the keys a named target wrote to this document before, that fragment
    record is neither read nor written: it sits in a source other configurations may
    render, so it says nothing about what this one wrote.
    """
    if not isinstance(document, Merged):
        return document

    shared = previous is None
    owned = document.owned
    evicted = document.evicted
    records: list[tuple[Path, str]] = []
    for target, residual, content in contributors:
        spec = _resolve_renderer(target.renderer, f"permissions.{target.name}")
        if isinstance(spec, MergedJsonSpec) and target.settings:
            first = resolve_item(manifest.sources, target.settings[0], SETTINGS)
            path = first.path.with_suffix(".owned")
            present = _settings_leaves(target, residual, spec.owns, spec.reserved_settings)
            recorded = read_record(path) if shared else frozenset()
            if spec.reserved_settings and (
                protected := overlapping_keys(recorded, spec.reserved_settings)
            ):
                raise LoadoutError(f"{path}: the settings record cannot manage {sorted(protected)}")
            owned |= owned_now(recorded, present)
            records.append((path, render_record(present)))
            continue
        if not isinstance(spec, MergedTomlSpec) or not callable(spec.owns):
            continue
        if not target.content or target.content_slice is None:
            continue
        first = resolve_item(manifest.sources, target.content[0], json_slice(target.content_slice))
        path = first.path.with_suffix(".owned")
        # The keys this fragment manages, which is what `owns` computes — not the
        # fragment's raw keys. `$remove` is vocabulary rather than a destination key,
        # and recording it would have loadout stripping a key named `$remove`.
        present = spec.owns(content)
        recorded = read_record(path) if shared else frozenset()
        clash = overlapping_keys(recorded, owned - present)
        if clash:
            raise LoadoutError(f"{path}: {sorted(clash)} is already owned by another slice")
        owned |= owned_now(recorded, present)
        evicted |= evicted_keys(content)
        records.append((path, render_record(present)))
    if previous is not None:
        owned |= previous - overlapping_keys(previous, owned)
        records = []
    elif not records:
        return document
    return replace(document, owned=owned, records=tuple(records), evicted=evicted)


def compose_permission_document(
    contributors: list[tuple[PermissionTarget, dict[str, Any], dict[str, Any]]],
    rules: Rules,
    path: Path,
) -> str | Merged:
    """Render every slice that writes this one file, composed into one document.

    Slices **thread** rather than merge: each renderer takes the document built
    so far and returns it with its own key written in, preserving everything
    else. That is the contract renderers already had, and it is why composition
    needs no merge rule — `render_claude` keeps `permissions` at its position in
    the residual and puts the owned lists ahead of hand-maintained keys inside
    it, which merging separate documents would undo.

    **Order is residual-first, and it is load-bearing.** The settings slice
    supplies the starting document; every owning slice overwrites its own key
    afterwards, unconditionally. Run the other way round, a stale `hooks` key
    left in a settings fragment would win against the hooks slice — ADR 0001
    feeding back through a side door. Extraction produces exactly that fragment
    on first run (spec 2), so this is a real case rather than a hypothetical.
    """
    first, _, _ = contributors[0]
    spec = _resolve_renderer(first.renderer, f"permissions.{first.name}")

    if isinstance(spec, TextSpec):
        _refuse_composition(
            contributors, path, "is rendered as text", "a text target owns its whole file"
        )
        return spec.fn(rules if first.select_all else EMPTY_RULES)

    merged = _compose_merged(contributors, rules, path)
    if merged is not None:
        return merged

    if isinstance(spec, DocumentTextSpec | DocumentJsonSpec):
        # A generated adapter is a JavaScript module and `.mcp.json` a whole
        # JSON document — either way there is no second slice to compose into
        # it, and no residual it could preserve.
        _refuse_composition(
            contributors, path, "is rendered as a whole document", "it owns its whole file"
        )
        if isinstance(spec, DocumentTextSpec):
            return spec.fn(contributors[0][2])
        return _serialize_json(spec.fn(contributors[0][2]))

    # The residual is the whole file minus every owned key, and it is the same
    # for each slice of an agent, so it is taken once rather than per slice.
    document: dict[str, Any] = dict(contributors[0][1])
    preserve: tuple[str, ...] = ()
    for target, _, content in contributors:
        label = f"permissions.{target.name}"
        target_spec = _resolve_renderer(target.renderer, label)
        owned_key = target.owned_key
        preserve = tuple(dict.fromkeys((*preserve, *target.preserve)))

        if isinstance(target_spec, ValueSpec | ValuesSpec):
            _apply_value_renderer(target_spec, target, content, document, label)
            continue
        if owned_key is not None:
            raise LoadoutError(
                f"{label}: the preset gives it owned_key {owned_key!r}, so its renderer "
                f"must produce that key's value rather than a whole document"
            )
        if isinstance(
            target_spec,
            TextSpec | DocumentTextSpec | DocumentJsonSpec | MergedTomlSpec | MergedJsonSpec,
        ):
            raise LoadoutError(
                f"{label}: a whole-file renderer cannot compose with another slice writing {path}"
            )
        assert isinstance(target_spec, JsonSpec)
        if len(contributors) > 1 and target_spec.owns_whole_file:
            raise LoadoutError(
                f"{label}: its renderer builds {path} from scratch, so that file has one "
                f"owner and cannot compose with another slice"
            )
        document = target_spec.fn(rules if target.select_all else EMPTY_RULES, document)
        spec = target_spec

    overlap = [k for k in preserve if k in document]
    if overlap:
        raise LoadoutError(
            f"permissions.{first.name}: preserve names generated key(s) "
            f"{', '.join(overlap)}; preserve may only carry foreign keys"
        )
    # Foreign keys are appended AFTER rendering so the owned key keeps its
    # position ahead of them.
    document.update(_preserved(path, preserve))
    return _serialize_json(document, ensure_ascii=isinstance(spec, JsonSpec) and spec.ensure_ascii)


def _declared_profiles(manifest: Manifest) -> set[str]:
    declared = {t.profile for t in manifest.targets if t.profile}
    declared |= {t.profile for t in manifest.permissions if t.profile}
    return declared


def selected_target(target: InstructionTarget | PermissionTarget, profile: str) -> bool:
    return target.profile is None or target.profile == profile


@dataclass(frozen=True)
class _Expansion:
    """What a render has produced so far, and which source claimed each path: one
    expansion step adds to both."""

    outputs: dict[Path, Output]
    claimed: dict[Path, str]
    read_partial: ReadPartial = field(default_factory=cached_partial_reader)
    copied_skills: dict[Skill, str | FrozenFile] = field(default_factory=dict)


def _refuse_owned(path: Path, kind: str, name: str, owned: Mapping[Path, str]) -> None:
    if (harness := owned.get(path)) is not None:
        raise LoadoutError(
            f"{harness} writes {path} itself; rename the {kind} {name!r} so the two do not "
            "overwrite each other"
        )


def _claim(path: Path, owner: str, claimed: dict[Path, str]) -> None:
    previous = claimed.get(path)
    if previous is not None:
        raise LoadoutError(f"destination {path} is claimed by both {previous} and {owner}")
    claimed[path] = owner


def _target_label(target: InstructionTarget | PermissionTarget) -> str:
    """How the target is spelled in the manifest, for errors that send the reader there."""
    if isinstance(target, PermissionTarget):
        return f"permissions.{target.name}"
    if target.name:
        return f"instructions.{target.name}"
    return f"instructions[{', '.join(target.fragments)}]"


def _owner_label(target: InstructionTarget | PermissionTarget) -> str:
    if target.path is not None:
        return str(target.path)
    return _target_label(target)


def _target_paths(
    target: InstructionTarget | PermissionTarget, root: Path, context: RenderContext
) -> list[Path]:
    paths: list[Path] = []
    if target.path is not None:
        paths.append(root / str(target.path))
    label = _target_label(target)
    paths.extend(context.destination(str(d), label) for d in target.destinations)
    return paths


def _require_same_owner(first: PermissionTarget, second: PermissionTarget, path: Path) -> None:
    """Several slices of one agent may compose into one file; two owners may not.

    `agent` is None for the hand-written spelling, where every target names its
    own file, so any second contributor there is the collision it always was.
    """
    if first.harness is None or second.harness is None or first.harness != second.harness:
        raise LoadoutError(
            f"destination {path} is claimed by both permissions.{first.name} "
            f"and permissions.{second.name}"
        )


@dataclass(frozen=True)
class _Oversized:
    """An instruction document past what Antigravity reads of one file."""

    path: Path
    fragments: tuple[Path, ...]
    owner: str
    reason: str


def _expand_instructions(
    target: InstructionTarget,
    manifest: Manifest,
    root: Path,
    state: _Expansion,
    context: RenderContext,
) -> list[_Oversized]:
    """Every file the target names, bar one Antigravity would cut. That one is claimed here
    and written by `_expand_oversized`, once every other output has claimed its path."""
    content = render(target, manifest)
    owner = _target_label(target)
    config = context.destination(ANTIGRAVITY_CONFIG, owner)
    oversized: list[_Oversized] = []
    paths = _target_paths(target, root, context)
    places = antigravity_limits.instruction_places(paths, config)
    for path in paths:
        _claim(path, _owner_label(target), state.claimed)
        place = places.get(path)
        text = for_destination(place or path, content)
        reason = antigravity_limits.cut_reason(place, text.encode()) if place else None
        if reason is None:
            state.outputs[path] = text
        elif path.name != "AGENTS.md":
            raise LoadoutError(f"{owner}: {reason}; shorten it, or give the target fewer fragments")
        else:
            oversized.append(_Oversized(path, fragment_paths(target, manifest), owner, reason))
    return oversized


def _expand_oversized(oversized: Sequence[_Oversized], state: _Expansion) -> None:
    """Each document as several files, none of them one another output already writes,
    through a link or under another spelling included."""
    if not oversized:
        return
    first = {item.path for item in oversized}
    taken: dict[Identity, tuple[Path, str]] = {
        identity: (path, owner)
        for path, owner in state.claimed.items()
        if path not in first
        for identity in identities(path)
    }
    for item in oversized:
        fragments = [(path, load_fragment(path)) for path in item.fragments]
        sources = {identity: path for path in item.fragments for identity in identities(path)}
        parts = antigravity_limits.split(item.path.parent, fragments, item.owner)
        for path, text in parts.items():
            found = identities(path)
            problem = _occupied(path, found, taken, sources)
            if problem is None and path != item.path:
                problem = _unwritable(path)
            if problem is not None:
                raise LoadoutError(
                    f"{item.owner}: {item.reason}, so it is divided, but {problem}; shorten the "
                    "instructions or free that path"
                )
            if path != item.path:
                _claim(path, item.owner, state.claimed)
            taken.update(dict.fromkeys(found, (path, item.owner)))
            state.outputs[path] = text


def _occupied(
    path: Path,
    found: frozenset[Identity],
    taken: Mapping[Identity, tuple[Path, str]],
    sources: Mapping[Identity, Path],
) -> str | None:
    if (source := next((sources[i] for i in found if i in sources), None)) is not None:
        return f"{path} is the same file as {source}, which it is rendered from"
    if (written := next((taken[i] for i in found if i in taken), None)) is None:
        return None
    other, owner = written
    if path == other:
        return f"{path} is already written by {owner}"
    return f"{path} is the same file as {other}, which {owner} writes"


def _unwritable(path: Path) -> str | None:
    """Why a part cannot be created, found before the parts ahead of it are written."""
    for place in (path, path.parent):
        if place.is_symlink() and not place.exists():
            return f"{place} is a link to something that does not exist"
    if path.is_dir():
        return f"{path} is a folder"
    if path.parent.exists() and not path.parent.is_dir():
        return f"{path.parent} is not a folder"
    return None


def _refuse_unread_instructions(state: _Expansion, context: RenderContext) -> None:
    config = context.destination(ANTIGRAVITY_CONFIG, "antigravity.instructions")
    places = antigravity_limits.instruction_places(state.outputs, config)
    antigravity_limits.refuse_past_limits(
        [
            antigravity_limits.InstructionFile(
                path,
                place,
                output.encode() if isinstance(output, str) else output.read_bytes(),
                state.claimed[path],
            )
            for path, place in places.items()
            if isinstance(output := state.outputs[path], str | Copied)
        ]
    )


def declared_profiles(root: Path) -> set[str]:
    """Every profile this root names, plus the implicit 'default'."""
    profiles = {"default"}
    path = manifest_path(root)
    if path.is_file():
        profiles |= _declared_profiles(load_manifest(path))
        profiles |= declared_profile_files(root)
    return profiles


def _owns_its_file(target: PermissionTarget) -> bool:
    """Whether this renderer writes a whole file rather than one key of a foreign one."""
    spec = _resolve_renderer(target.renderer, f"permissions.{target.name}")
    return not isinstance(spec, MergedJsonSpec)


def _rule_less(renderer: str, rules: Rules) -> bool:
    """Whether a whole permission file would hold no rule, and so is not written.

    Global Pi's file is not among these: its empty render still makes `bash` ask.
    """
    if renderer in {"codex", "codex-project"}:
        spec = RENDERERS[renderer]
        assert isinstance(spec, TextSpec)
        return "prefix_rule(" not in spec.fn(rules)
    if renderer == "claude-mcp-permissions":
        return not (rules.mcp_allow or rules.mcp_ask or rules.mcp_deny)
    if renderer == "pi-project":
        return render_pi_project(rules, {}) == {"permission": {"bash": {}}}
    if renderer == "cursor-project":
        return cursor_permissions(rules) == {"allow": [], "deny": []}
    return False


def model_policy(root: Path, profile: str, context: RenderContext) -> ModelChangeScope:
    """`[sync] model_changes` and the home harness files holding model keys (ADR 0060)."""
    home = root.resolve()
    if not manifest_path(root).is_file():
        return ModelChangeScope(DEFAULT_MODEL_CHANGE_POLICY, {}, home)
    refuse_unregistered_global(root, context)
    manifest = load_profile(root, profile, sources=context.sources)
    own = {source.name for source in manifest.sources if source.path.resolve() == home}
    others = [source.path.resolve() for source in manifest.sources if source.name not in own]
    found: dict[Path, ModelFile] = {}
    for target in manifest.permissions:
        keys = MODEL_KEYS.get(target.renderer)
        if keys is None or not selected_target(target, profile):
            continue
        fragments = _model_fragments(target, manifest, root)
        foreign = frozenset(
            path
            for path, source in fragments
            if (source is not None and source not in own)
            or not path.is_relative_to(home)
            or any(path.is_relative_to(other) and other != home for other in others)
        )
        model = ModelFile(keys, tuple(path for path, _ in fragments), _declaration(target), foreign)
        label = _target_label(target)
        # Destinations only: an `output` inside the source is not a file a harness saves.
        for destination in target.destinations:
            found.setdefault(context.destination(str(destination), label), model)
    return ModelChangeScope(manifest.model_change_policy, found, home)


def preserved_keys(root: Path, profile: str, context: RenderContext) -> dict[Path, tuple[str, ...]]:
    """Each file's `preserve` keys, preset and user alike: the keys its harness keeps for
    itself, which the render copies from disk and the guard sets aside against the record."""
    if not manifest_path(root).is_file():
        return {}
    manifest = load_profile(root, profile, sources=context.sources)
    found: dict[Path, tuple[str, ...]] = {}
    for target in manifest.permissions:
        if not target.preserve or not selected_target(target, profile):
            continue
        for path in _target_paths(target, root, context):
            found[path] = tuple(dict.fromkeys((*found.get(path, ()), *target.preserve)))
    return found


def _model_fragments(
    target: PermissionTarget, manifest: Manifest, root: Path
) -> tuple[tuple[Path, str | None], ...]:
    """Each fragment with the source it came from; a `base` file is the root's own."""
    if target.settings:
        items = (resolve_item(manifest.sources, n, SETTINGS) for n in target.settings)
        return tuple((item.path.resolve(), item.source) for item in items)
    if target.base is not None:
        return (((root / str(target.base)).resolve(), None),)
    # Codex's model keys are its defaults; any other slice's content holds other keys.
    if target.renderer == "codex-settings" and target.content_slice is not None:
        kind = json_slice(target.content_slice)
        items = (resolve_item(manifest.sources, n, kind) for n in target.content)
        return tuple((item.path.resolve(), item.source) for item in items)
    return ()


def _declaration(target: PermissionTarget) -> str:
    if target.harness is None:
        return f'base = "<file>" under [permissions.{target.name}]'
    key = "defaults" if target.renderer == "codex-settings" else "settings"
    return f'{key} = "<name>" under [{target.harness}], with {key}/<name>.json in the source'


def render_global(
    root: Path, profile: str = "default", context: RenderContext | None = None
) -> dict[Path, Output]:
    context = context or RenderContext()
    refuse_unregistered_global(root, context)
    manifest = load_profile(root, profile, sources=context.sources)
    declared = _declared_profiles(manifest) | declared_profile_files(root)
    if profile != "default" and profile not in declared:
        known = ", ".join(sorted(declared)) or "none"
        raise LoadoutError(f"unknown profile {profile!r} (declared: {known})")

    outputs: dict[Path, Output] = {}
    claimed: dict[Path, str] = {}
    expansion = _Expansion(outputs, claimed)
    oversized: list[_Oversized] = []
    for t in manifest.targets:
        if selected_target(t, profile):
            oversized.extend(_expand_instructions(t, manifest, root, expansion, context))

    selected_permissions = [t for t in manifest.permissions if selected_target(t, profile)]
    if selected_permissions:
        view = global_view(manifest)
        groups: dict[Path, list[tuple[PermissionTarget, dict[str, Any], dict[str, Any]]]] = {}
        for target in selected_permissions:
            target_view = view(target)
            rules = renderable_rules(target_view, (target.renderer,))
            servers = dict(target_view.servers)
            # A source offering no mcp.toml contributes no tier, the same as a
            # kit offering no permissions.toml — nothing to write,
            # mirroring render_project's identical guard.
            #
            # A merged slice is the exception and must still write: it owns a key
            # inside a file it does not own, so rendering nothing leaves the last
            # server registered forever. Skipping here is how "delete the only
            # server" silently did nothing.
            #
            # A whole permission file with no rule in it is not written either.
            if _owns_its_file(target) and (
                (target.renderer.endswith("-servers") and not servers)
                or _rule_less(target.renderer, rules if target.select_all else EMPTY_RULES)
            ):
                continue
            if harness := MCP_NAMESPACE_HARNESS.get(target.renderer):
                refuse_mcp_namespace_overlap(harness, rules, servers)
            content = _permission_content(target, servers, manifest)
            residual = settings_document(target, manifest, root)
            for path in _target_paths(target, root, context):
                group = groups.setdefault(path, [])
                if group:
                    _require_same_owner(group[0][0], target, path)
                else:
                    _claim(path, _owner_label(target), claimed)
                group.append((target, residual, content))
        written = read_written(root, target=context.target)
        for path, contributors in groups.items():
            group_rules = renderable_rules(
                view(contributors[0][0]), (target.renderer for target, _, _ in contributors)
            )
            document = _attach_records(
                compose_permission_document(contributors, group_rules, path),
                contributors,
                manifest,
                previous=None if context.target is None else recorded_keys(written.get(path)),
            )
            outputs[path] = (
                codex_server_ownership(
                    document,
                    written.get(path),
                    renders_servers=any(
                        target.renderer == "codex-config" for target, _, _ in contributors
                    ),
                )
                if isinstance(document, Merged)
                else document
            )

    _expand_every_skill(manifest, expansion, context)
    _expand_agents(manifest, expansion, context)
    # After skills and agents, so a module-config path that lands on a rendered
    # destination collides with it rather than depending on which ran first.
    for module_config_target in manifest.module_config:
        _expand_module_config(module_config_target, manifest, expansion, context)
    _expand_oversized(oversized, expansion)
    _refuse_unread_instructions(expansion, context)
    return outputs


SKILLS_SUBDIR = "skills"


def _source_partial_folders(source: Path) -> tuple[Path, ...]:
    return tuple(source / folder for folder in SOURCE_PARTIAL_FOLDERS)


def skill_trees(manifest: Manifest) -> tuple[Skill, ...]:
    offerings = [
        (
            source,
            discover_skills(
                source.path / SKILLS_SUBDIR, partial_folders=_source_partial_folders(source.path)
            ),
        )
        for source in manifest.sources
        if SKILLS_SUBDIR in source.use
    ]
    selected = select_overrides(
        SKILLS_SUBDIR, ((source, {skill.name for skill in skills}) for source, skills in offerings)
    )
    return tuple(
        sorted(
            (
                skill
                for source, skills in offerings
                for skill in skills
                if selected[skill.name] == source
            ),
            key=lambda skill: skill.name,
        )
    )


def _expand_every_skill(
    manifest: Manifest,
    state: _Expansion,
    context: RenderContext,
) -> None:
    if not manifest.skills:
        return
    trees = skill_trees(manifest)
    try:
        refuse_unknown_skill_names(manifest.skill_policies, (s.name for s in trees), "no source")
    except LoadoutError as error:
        raise LoadoutError(f"{declaring_file(manifest)}: {error}") from error
    _check_skill_agents(trees, manifest.skill_policies, source_agents(manifest))
    available = tuple(item.harness for item in manifest.skills)
    refuse_unreached_agents(
        (
            (skill, selected_skill_harnesses(skill.name, available, manifest.skill_policies))
            for skill in trees
            if render_skill_for(skill.name, manifest.skill_policies)
        ),
        (target.harness for target in manifest.agents),
        manifest.agent_policies,
    )
    for skills_target in manifest.skills:
        _expand_skills(skills_target, manifest, trees, state, context)


def _expand_skills(
    target: SkillsTarget,
    manifest: Manifest,
    trees: tuple[Skill, ...],
    state: _Expansion,
    context: RenderContext,
) -> None:
    available = tuple(item.harness for item in manifest.skills)
    check_skill_aliases(declaring_file(manifest), trees, manifest.skill_policies)
    owned = harness_owned(context.destination)
    for destination in target.destinations:
        base = context.destination(str(destination), f"{target.harness}.skills")
        for skill in trees:
            if target.harness not in selected_skill_harnesses(
                skill.name, available, manifest.skill_policies
            ):
                continue
            placed = placed_skill(skill, target.harness, manifest.skill_policies)
            _refuse_owned(base / placed.name, "skill", placed.name, owned)
            render = render_skill_for(skill.name, manifest.skill_policies)
            _write_skill(placed, target.harness, base, state, render=render)


def _check_skill_agents(
    trees: tuple[Skill, ...], policies: tuple[SkillPolicy, ...], agents: tuple[Agent, ...]
) -> None:
    """A copied skill is the user's document as written, so only a rendered one is held
    to naming an agent loadout defines."""
    rendered = tuple(skill for skill in trees if render_skill_for(skill.name, policies))
    check_skill_agents(rendered, frozenset(agent.name for agent in agents))


def source_agents(manifest: Manifest) -> tuple[Agent, ...]:
    offerings = [
        (source, discover_agents(source.path / AGENTS_SUBDIR))
        for source in manifest.sources
        if AGENTS_SUBDIR in source.use
    ]
    selected = select_overrides(
        AGENTS_SUBDIR, ((source, {path.stem for path in paths}) for source, paths in offerings)
    )
    return tuple(
        parse_agent(path, partial_folders=_source_partial_folders(path.parent.parent))
        for path in sorted(
            (
                path
                for source, paths in offerings
                for path in paths
                if selected[path.stem] == source
            ),
            key=lambda path: path.stem,
        )
    )


def _expand_agents(
    manifest: Manifest,
    state: _Expansion,
    context: RenderContext,
) -> None:
    agents = source_agents(manifest) if manifest.agents else ()
    if manifest.agents:
        try:
            refuse_unknown_agents(manifest.agent_policies, agents, "no source")
        except LoadoutError as error:
            raise LoadoutError(f"{declaring_file(manifest)}: {error}") from error
    owned = harness_owned(context.destination)
    for target in manifest.agents:
        label = f"{target.harness}.{AGENTS_SUBDIR}"
        reaching = agents_for(agents, manifest.agent_policies, target.harness)
        for destination in target.destinations:
            base = context.destination(str(destination), label)
            _write_agents(reaching, target.harness, base, state, owned)


def _write_agents(
    agents: tuple[Agent, ...],
    harness: str,
    base: Path,
    state: _Expansion,
    owned: Mapping[Path, str] | None = None,
) -> None:
    outputs, claimed = state.outputs, state.claimed
    for agent in agents:
        path = base / agent_file_name(agent.name, harness)
        _refuse_owned(path, "agent", agent.name, owned or {})
        _claim(path, f"{harness}.{AGENTS_SUBDIR}", claimed)
        outputs[path] = render_agent(agent, harness, read_partial=state.read_partial)


def _expand_project_agents(root: Path, config: ProjectConfig, state: _Expansion) -> None:
    agents = project_agents(root)
    try:
        refuse_unknown_agents(
            config.agent_policies, agents, f"nothing in {PROJECT_DIR}/{AGENTS_SUBDIR}"
        )
    except LoadoutError as error:
        raise LoadoutError(f"{project_config_path(root)}: {error}") from error
    for harness, slice_name, spec in project_slices(config.harnesses):
        if slice_name == AGENTS_SUBDIR and spec.output is not None:
            reaching = agents_for(agents, config.agent_policies, harness)
            _write_agents(reaching, harness, root / spec.output, state)


def project_agents(root: Path) -> tuple[Agent, ...]:
    return tuple(parse_agent(path) for path in discover_agents(root / PROJECT_DIR / AGENTS_SUBDIR))


def module_config_files(manifest: Manifest, agent: str) -> tuple[tuple[PurePosixPath, Path], ...]:
    seen: dict[PurePosixPath, str] = {}
    collected: dict[PurePosixPath, Path] = {}
    for source in manifest.sources:
        if MODULE_CONFIG_SUBDIR not in source.use:
            continue
        agent_root = source.path / MODULE_CONFIG_SUBDIR / agent
        offered = discover_module_config(agent_root)
        overrides = {
            PurePosixPath(name).relative_to(agent)
            for name in source.override_names(MODULE_CONFIG_SUBDIR)
            if PurePosixPath(name).parts[0] == agent
        }
        for relative in sorted(overrides):
            if relative not in offered:
                raise LoadoutError(
                    f"source {source.name!r}: override {agent}/{relative} has no replacing item"
                )
            if relative not in seen:
                raise LoadoutError(
                    f"source {source.name!r}: override {agent}/{relative} has no earlier contender"
                )
        for relative in offered:
            if relative in seen and relative not in overrides:
                raise LoadoutError(
                    f"module config {str(relative)!r} for {agent} is offered by both "
                    f"{seen[relative]!r} and {source.name!r}; declare "
                    "source.overrides.module-config, rename one, or drop it from a source's `use`"
                )
            seen[relative] = source.name
            collected[relative] = agent_root / Path(str(relative))
    return tuple(sorted(collected.items(), key=lambda item: str(item[0])))


def _expand_module_config(
    target: ModuleConfigTarget,
    manifest: Manifest,
    state: _Expansion,
    context: RenderContext,
) -> None:
    outputs, claimed = state.outputs, state.claimed
    files = module_config_files(manifest, target.harness)
    if not files:
        return
    label = f"{target.harness}.{MODULE_CONFIG_SUBDIR}"
    for destination in target.destinations:
        base = context.destination(str(destination), label)
        protected = (
            antigravity_private_paths(base, context.destination(ANTIGRAVITY_SETTINGS, label))
            if target.harness == "antigravity"
            else ()
        )
        for relative, source in files:
            path = base / Path(str(relative))
            canonical = path.resolve() if protected else path
            if protected and (
                relative.parts[0].casefold() in ANTIGRAVITY_MODULE_RESERVED
                or any(canonical.is_relative_to(root) for root in protected)
            ):
                raise LoadoutError(
                    f"{label}: {relative} belongs to Antigravity's configuration manager"
                )
            _claim(path, label, claimed)
            outputs[path] = Copied(source=source)


def render_all(
    root: Path, profile: str = "default", context: RenderContext | None = None
) -> dict[Path, Output]:
    return render_all_detailed(root, profile, context or RenderContext())[0]


def render_all_detailed(
    root: Path, profile: str, context: RenderContext
) -> tuple[dict[Path, Output], ProjectRender | None]:
    outputs: dict[Path, Output] = {}
    has_global = manifest_path(root).is_file()
    has_project = context.target is None and project_config_path(root).is_file()

    if not has_global and not has_project:
        raise LoadoutError(
            f"no manifest found in {root}: expected {MANIFEST_NAME} "
            f"or {PROJECT_DIR}/{PROJECT_CONFIG_NAME}"
        )

    global_outputs = render_global(root, profile, context) if has_global else {}
    outputs.update(global_outputs)
    if not has_project:
        return outputs, None
    project = render_project_detailed(root, context)
    collisions = sorted(str(p) for p in project.outputs if p in outputs)
    if collisions:
        raise LoadoutError(
            f"path collision between global and project scope: {', '.join(collisions)}"
        )
    outputs.update(project.outputs)
    return outputs, project


def refuse_project_inputs(root: Path) -> None:
    """Refuse a project whose inputs sync would not read: a `loadout/` that is a link, or
    a link out of it. Init asks the same question of a source it would adopt as it is."""
    refuse_external_links(root, EXCLUDED_DIRECTORIES, describe_link=describe_project_input_link)


def render_project(root: Path, context: RenderContext | None = None) -> dict[Path, Output]:
    return render_project_detailed(root, context or RenderContext()).outputs


def render_project_detailed(root: Path, context: RenderContext) -> ProjectRender:
    outputs, inputs = _render_project(root, context, context.personal)
    if not inputs.report.contributors and not inputs.report.held:
        return ProjectRender(outputs, outputs, inputs.report)
    team, _ = _render_project(root, context, NO_PERSONAL)
    return ProjectRender(outputs, team, inputs.report)


def _render_project(
    root: Path, context: RenderContext, tier: PersonalTier
) -> tuple[dict[Path, Output], PersonalInputs]:
    refuse_project_inputs(root)
    config = load_project_config(project_config_path(root))
    # Before any output is read: a shared document's keys loadout does not own are read
    # from disk, and parsing a linked one would tell what its target holds.
    shared = [
        root / spec.output
        for _, _, spec in project_slices(config.harnesses)
        if spec.preserve_foreign and spec.output is not None
    ]
    refuse_escaping(root, shared)
    kits = project_kits(root, config, context)
    rendered, inputs = _render_project_slices(root, config, kits, tier)
    outputs = {
        path: SharedText(output) if path in shared and isinstance(output, str) else output
        for path, output in rendered.items()
    }
    # Before anything compares or shows these: a diff of a file outside the project
    # would print it.
    refuse_escaping(root, (*outputs, *output_record_paths(outputs)), outputs)
    return outputs, inputs


def project_rules(root: Path, kits: ProjectKits, policies: tuple[ServerPolicy, ...] = ()) -> Rules:
    """The permission tiers project scope merges, lowest first.

    Kits are the lowest tier, in listed order: a kit describes a kind
    of work, and anything the project itself says outranks it. A kit offering
    no permissions contributes no tier rather than failing — its `use` already says
    which slices it offers, and one slice is a legitimate kit.

    Shared with `project_notices` so the verdict a notice names is the one that
    actually rendered, the way `permission_sources` guarantees it at global scope.
    """
    source = root / PROJECT_DIR / PERMISSIONS_SOURCE
    own = (parse_rules(source),) if source.is_file() else ()
    return layered_rules(kits, own, policies)


def team_views(root: Path, config: ProjectConfig, kits: ProjectKits) -> TeamViews:
    policies = config.server_policies
    defined = layered_servers(kits, parse_servers(root / PROJECT_DIR / SERVERS_SOURCE))
    every_server = aliased_in(project_config_path(root), defined, policies)
    try:
        refuse_unknown_servers(policies, defined, "neither the project nor its kits")
    except LoadoutError as error:
        raise LoadoutError(f"{project_config_path(root)}: {error}") from error
    layers: dict[tuple[Path, ...], tuple[Rules, dict[str, Server]]] = {}
    views: dict[str, HarnessView] = {}
    for harness in config.harnesses:
        reaching = kits.for_harness(harness)
        if reaching.paths not in layers:
            layers[reaching.paths] = (
                project_rules(root, reaching, policies),
                every_server
                if reaching.paths == kits.paths
                else project_servers(root, reaching, policies),
            )
        views[harness] = harness_view(*layers[reaching.paths], policies, harness, every_server)
    return TeamViews(
        rules={harness: view.rules for harness, view in views.items()},
        servers={harness: view.servers for harness, view in views.items()},
        every_server=every_server,
    )


def layered_rules(
    kits: ProjectKits, own: Iterable[Rules], policies: tuple[ServerPolicy, ...] = ()
) -> Rules:
    if not policies:
        return merge_rules(
            *(parse_rules(contributed) for contributed in kits.contributions("permissions")), *own
        )
    tiers: list[Rules] = []
    for kit in kits.paths:
        renames = _defined_renames(policies, _kit_servers(kits, kit))
        tiers.extend(
            aliased_rules(parse_rules(contributed), renames)
            for contributed in contribution_paths((kit,), "permissions", catalogs=kits.catalogs)
        )
    return merge_rules(*tiers, *own)


def _kit_servers(kits: ProjectKits, kit: Path) -> dict[str, Server]:
    return {
        name: server
        for contributed in contribution_paths((kit,), "mcp", catalogs=kits.catalogs)
        for name, server in parse_servers(contributed).items()
    }


def _retired_keys(
    root: Path, config: ProjectConfig, contributes: Callable[[str, str], bool]
) -> dict[Path, set[str]]:
    """Keys a slice owns but will not write this time, by path.

    A co-owner of the same path runs with `preserve_foreign`, so anything left
    behind is read back as foreign and survives every later render — delete the
    fragment and its keys stay forever, which is the ADR 0001 feed-back shape
    `render_global` already guards against. Retiring them is what makes a removal
    take effect. Keys of slices that *do* run are deliberately absent: rewriting
    them in the base keeps their position, and key order is load-bearing.
    """
    retired: dict[Path, set[str]] = {}
    for agent, slice_name, spec in project_slices(config.harnesses):
        if spec.output is None or contributes(agent, slice_name):
            continue
        keys = retired.setdefault(root / spec.output, set())
        if spec.owned_key:
            keys.add(spec.owned_key)
        renderer = RENDERERS.get(spec.renderer or "")
        if isinstance(renderer, ValuesSpec):
            keys.update(renderer.owns)
    return retired


def project_owned_keys(harnesses: tuple[str, ...], output: str) -> frozenset[str]:
    """Every top-level key some slice of these harnesses writes into one project file."""
    keys: set[str] = set()
    for _agent, _slice, spec in project_slices(harnesses):
        if spec.output != output:
            continue
        if spec.owned_key:
            keys.add(spec.owned_key)
        renderer = RENDERERS.get(spec.renderer or "")
        if isinstance(renderer, ValuesSpec):
            keys.update(renderer.owns)
        elif isinstance(renderer, JsonSpec):
            keys.update(renderer.fn(EMPTY_RULES, {}))
    return frozenset(keys)


def trial_render(
    root: Path, harness: str, rules: Rules, servers: Mapping[str, Server]
) -> LoadoutError | None:
    for _agent, slice_name, spec in project_slices((harness,)):
        if spec.output is None or slice_name not in {"permissions", "mcp"}:
            continue
        if slice_name == "mcp" and not servers:
            continue
        contributor = PermissionTarget(
            harness=harness,
            name=harness if slice_name == "permissions" else f"{harness}-{slice_name}",
            path=None,
            renderer=spec.renderer or "",
            owned_key=spec.owned_key,
            content_slice=spec.source_slice,
        )
        content = dict(servers) if slice_name == "mcp" else {}
        try:
            if _rule_less(spec.renderer or "", rules):
                continue
            compose_permission_document([(contributor, {}, content)], rules, root / spec.output)
        except LoadoutError as error:
            return error
    return None


def _render_project_slices(
    root: Path, config: ProjectConfig, kits: ProjectKits, tier: PersonalTier
) -> tuple[dict[Path, Output], PersonalInputs]:
    team = team_views(root, config, kits)
    team_servers = team.every_server
    inputs = personal_inputs(
        tier,
        config.harnesses,
        team,
        lambda harness, rules, servers: trial_render(root, harness, rules, servers),
    )

    parts = personal_parts(tier, config.harnesses)
    instructions = project_instructions(root, config, kits)
    refuse_partial_instructions(config, kits)
    project_documents = harness_documents(root, config.harnesses, kits)

    def _contributes(agent: str, slice_name: str) -> bool:
        """Whether this slice has anything to write this time."""
        if slice_name == "mcp":
            return bool(inputs.servers[agent])
        if (agent, slice_name) in project_documents:
            return project_documents[agent, slice_name][1]
        return True

    retired = _retired_keys(root, config, _contributes)

    outputs: dict[Path, Output] = {}
    # Project scope claims its paths for the same reason global scope does, and
    # for one it does not: the `.agents/` convention table reads as an invitation
    # to serve two harnesses from one directory, which is right for instructions
    # and wrong for skills. `opencode.md` forbids exactly that edit in prose, and
    # prose does not stop anyone — without this the second agent silently
    # overwrote the first and the render succeeded.
    claimed: dict[Path, str] = {}
    expansion = _Expansion(outputs, claimed)
    # Grouped by path, the way render_global groups its contributors: OpenCode's
    # mcp slice writes the "mcp" key into the same opencode.json the permissions
    # slice writes "permission" into, so both must reach compose_permission_document
    # together rather than each overwriting the other's call.
    groups: dict[Path, list[tuple[PermissionTarget, dict[str, Any], dict[str, Any]]]] = {}
    skills = _expand_skill_catalog(root, config, kits, tier, expansion)
    for agent, slice_name, spec in project_slices(config.harnesses):
        if spec.output is None:
            continue
        path = root / spec.output
        if slice_name in DIRECTORY_SLICES:
            # Directories: skills went through the catalog above, agents below.
            continue
        if slice_name == "instructions":
            # Several agents name one document and that is not a collision here:
            # the order is the project's, not the agent's, so every one of them
            # renders the same bytes. Skipping the repeat rather than claiming
            # the path is what makes `AGENTS.md` shared instead of contested.
            # Beside another harness, Claude's CLAUDE.md imports it instead.
            if instructions is not None:
                outputs[path] = (
                    CLAUDE_IMPORT
                    if agent == "claude" and _imports_agents(root, config)
                    else instructions
                )
            continue
        if not _contributes(agent, slice_name):
            # A source offering no mcp.toml contributes no tier, the same as a
            # kit offering no permissions.toml — nothing to write. The keys
            # it owns were retired above rather than left in the co-owner's base.
            continue
        rules, servers = inputs.rules[agent], inputs.servers[agent]
        if _rule_less(spec.renderer or "", rules):
            continue
        if harness := MCP_NAMESPACE_HARNESS.get(spec.renderer or ""):
            refuse_mcp_namespace_overlap(harness, rules, servers)
        owner = f"{agent}.{slice_name}"
        contributor = PermissionTarget(
            harness=agent,
            name=agent if slice_name == "permissions" else f"{agent}-{slice_name}",
            path=None,
            renderer=spec.renderer or "",
            owned_key=spec.owned_key,
            content_slice=spec.source_slice,
        )
        residual = _slice_residual(root, agent, path, spec, retired.get(path, set()))
        if agent == "opencode" and slice_name == "permissions":
            residual = _with_personal_instructions(
                residual, opencode_instruction_paths(parts), held=bool(inputs.report.held)
            )
        content = (
            dict(servers)
            if slice_name == "mcp"
            else project_documents[agent, slice_name][0]
            if (agent, slice_name) in project_documents
            else {}
        )
        group = groups.setdefault(path, [])
        if group:
            _require_same_owner(group[0][0], contributor, path)
        else:
            _claim(path, owner, claimed)
        group.append((contributor, residual, content))
    _expand_project_agents(root, config, expansion)
    for path, contributors in groups.items():
        # No records here: a record is tied to a source-slice fragment, and project
        # scope renders from the project's own config rather than the global
        # manifest's sources. No project slice has derived ownership today.
        agent = contributors[0][0].harness or ""
        outputs[path] = compose_permission_document(contributors, inputs.rules[agent], path)
    documents = _personal_documents(root, parts, inputs, outputs)
    claude, claude_refusals = claude_server_selection(tier.matched, config.harnesses, team_servers)
    return {**outputs, **documents}, _with_personal_report(
        tier,
        inputs,
        (*claude_refusals, *skills.refusals, *parts.refusals),
        skills.notes,
        frozenset(
            {
                *(name for name, servers in claude.items() if servers),
                *(placed.source for placed in skills.skills),
                *parts.contributors,
            }
        ),
    )


def _slice_residual(
    root: Path, agent: str, path: Path, spec: SliceOutput, drop: set[str]
) -> dict[str, Any]:
    residual = _project_residual(root, agent, path) if spec.preserve_foreign else {}
    return {key: value for key, value in residual.items() if key not in drop}


def _personal_documents(
    root: Path, parts: PersonalParts, inputs: PersonalInputs, team: Mapping[Path, Output]
) -> dict[Path, Output]:
    if not parts.contributors and not inputs.added.get("codex") and not inputs.report.held:
        return {}
    recorded = read_written(root)
    return personal_documents(
        root, parts, inputs, lambda: _personal_facts(root, team, recorded), recorded
    )


def _with_personal_report(
    tier: PersonalTier,
    inputs: PersonalInputs,
    refusals: tuple[str, ...],
    notes: tuple[str, ...],
    added: frozenset[str],
) -> PersonalInputs:
    report = inputs.report
    contributors = {*report.contributors, *added}
    return replace(
        inputs,
        report=replace(
            report,
            refusals=tuple(dict.fromkeys((*refusals, *report.refusals))),
            notes=(*report.notes, *notes),
            contributors=tuple(name for name, _ in tier.matched if name in contributors),
        ),
    )


def _personal_entry(entry: object) -> bool:
    return isinstance(entry, str) and PurePosixPath(entry).parts[-2:] == (
        ".loadout",
        "opencode-instructions.md",
    )


def _with_personal_instructions(
    residual: dict[str, Any], personal: tuple[str, ...], *, held: bool
) -> dict[str, Any]:
    current = residual.get("instructions")
    if not isinstance(current, list):
        return {**residual, "instructions": list(personal)} if personal else residual
    kept = current if held else [entry for entry in current if not _personal_entry(entry)]
    wanted = [*kept, *(entry for entry in personal if entry not in kept)]
    if wanted:
        return {**residual, "instructions": wanted}
    return {key: value for key, value in residual.items() if key != "instructions"}


def _personal_facts(
    root: Path, team: Mapping[Path, Output], recorded: Mapping[Path, WrittenEntry]
) -> TargetFacts:
    resolved = root.resolve()

    def present(path: Path) -> bool:
        if not path.is_relative_to(resolved):
            return path.is_file()
        local = root / path.relative_to(resolved)
        if local in team:
            return True
        return local not in recorded and path.is_file()

    return target_facts(root, present)


PROJECT_SETTINGS_DIR = "settings"


def project_settings_path(root: Path, agent: str) -> Path:
    return root / PROJECT_DIR / PROJECT_SETTINGS_DIR / f"{agent}.json"


def _project_residual(root: Path, agent: str, path: Path) -> dict[str, Any]:
    """The keys of a co-owned file no slice writes: the project's settings source when it
    has one, so a clone renders them too, else whatever the file already holds."""
    settings = project_settings_path(root, agent)
    return _load_base(settings) if settings.is_file() else _load_existing(path)


def refuse_partial_instructions(config: ProjectConfig, kits: ProjectKits) -> None:
    """Every harness of a project reads its one instruction document (Claude through the
    CLAUDE.md that imports AGENTS.md), so a kit's instructions cannot reach only some."""
    for name, path in zip(config.kits, kits.paths, strict=True):
        limit = kits.limits.get(path)
        missing = [h for h in config.harnesses if limit and h not in limit]
        if missing and contribution_paths((path,), "instructions", catalogs=kits.catalogs):
            document = (
                "AGENTS.md, which Claude reads through CLAUDE.md"
                if "claude" in config.harnesses
                else "AGENTS.md"
            )
            raise LoadoutError(
                f"[kit.{name}] harnesses leaves out {', '.join(missing)}, but the kit's "
                f"instructions go into {document}, and {', '.join(config.harnesses)} all read "
                f"it; list every one of them, or move the instructions to a kit without a limit"
            )


def harness_documents(
    root: Path, harnesses: Iterable[str], kits: ProjectKits
) -> dict[tuple[str, str], tuple[dict[str, Any], bool]]:
    """Each harness's hooks and plugins documents, from the kits that reach it."""
    by_kits: dict[tuple[Path, ...], dict[str, tuple[dict[str, Any], bool]]] = {}
    documents: dict[tuple[str, str], tuple[dict[str, Any], bool]] = {}
    for harness in harnesses:
        reaching = kits.for_harness(harness)
        if reaching.paths not in by_kits:
            by_kits[reaching.paths] = {
                name: project_slice_document(root, name, reaching) for name in PROJECT_DOCUMENTS
            }
        for name, document in by_kits[reaching.paths].items():
            documents[harness, name] = (
                _hooks_for(harness, *document) if name == "hooks" else document
            )
    return documents


def _hooks_for(
    harness: str, document: dict[str, Any], supplied: bool
) -> tuple[dict[str, Any], bool]:
    if harness == "antigravity":
        native = document.get("antigravity", {})
        if not isinstance(native, dict):
            raise LoadoutError("hooks.json: antigravity must contain an object of named hooks")
        return native, "antigravity" in document
    if "antigravity" in document:
        common = {name: value for name, value in document.items() if name != "antigravity"}
        return common, bool(common)
    return document, supplied


def project_slice_document(
    root: Path, slice_name: str, kits: ProjectKits
) -> tuple[dict[str, Any], bool]:
    paths = list(kits.contributions(slice_name))
    local = root / PROJECT_DIR / PROJECT_DOCUMENTS[slice_name]
    if local.is_file():
        paths.append(local)
    return merge_documents(*(_load_base(path) for path in paths)), bool(paths)


def _kit_skill_offerings(kits: ProjectKits) -> tuple[tuple[Path, Skill], ...]:
    return tuple(
        (kit, skill)
        for kit in kits.paths
        for skill in (
            kits.catalogs[kit].skills()
            if kit in kits.catalogs
            else discover_skills(kit / SKILLS_SUBDIR)
        )
    )


def kit_skills(kits: ProjectKits) -> dict[str, Skill]:
    """Each kit's skill trees by name, in kit order, a later kit's winning."""
    return {skill.name: skill for _, skill in _kit_skill_offerings(kits)}


def kit_skill_limits(
    kits: ProjectKits, own: Iterable[str], harnesses: Iterable[str]
) -> dict[str, tuple[str, ...]]:
    """The harnesses each skill reaches when the kit supplying it is limited. The kit whose
    copy wins decides, and a skill of the same name from the project itself has no limit."""
    offerings = _kit_skill_offerings(kits) if kits.limits else ()
    return _kit_skill_limits(offerings, kits, own, harnesses)


def _kit_skill_limits(
    offerings: Iterable[tuple[Path, Skill]],
    kits: ProjectKits,
    own: Iterable[str],
    harnesses: Iterable[str],
) -> dict[str, tuple[str, ...]]:
    if not kits.limits:
        return {}
    declared = frozenset(harnesses)
    offered: dict[str, list[Path]] = {}
    for kit, skill in offerings:
        offered.setdefault(skill.name, []).append(kit)
    mine = frozenset(own)

    def reach(kit: Path) -> frozenset[str]:
        limit = kits.limits.get(kit)
        return declared if limit is None else declared.intersection(limit)

    limits: dict[str, tuple[str, ...]] = {}
    for name, offering in offered.items():
        winner = offering[-1]
        limit = kits.limits.get(winner)
        if name in mine or limit is None:
            continue
        for earlier in offering[:-1]:
            if missing := sorted(reach(earlier) - reach(winner)):
                raise LoadoutError(
                    f"[kit.{kits.name(earlier)}] and [kit.{kits.name(winner)}] both ship the "
                    f"skill {name}; [kit.{kits.name(winner)}]'s copy wins, and its harnesses "
                    f"keep it from {', '.join(missing)}, which "
                    f"[kit.{kits.name(earlier)}]'s copy reaches; rename the skill in one of "
                    "the kits, or give both kits the same harnesses"
                )
        limits[name] = limit
    return limits


def project_skill_trees(root: Path, kits: ProjectKits) -> tuple[Skill, ...]:
    """Collect skill trees in kit order, then replace matching names from the project."""
    return layered_skill_trees(kits, discover_skills(root / PROJECT_DIR / SKILLS_SUBDIR))


def layered_skill_trees(kits: ProjectKits, own: Iterable[Skill]) -> tuple[Skill, ...]:
    return _layered_skills(_kit_skill_offerings(kits), own)


def _layered_skills(
    offerings: Iterable[tuple[Path, Skill]], own: Iterable[Skill]
) -> tuple[Skill, ...]:
    collected = {skill.name: skill for _, skill in offerings}
    for skill in own:
        collected[skill.name] = skill
    return tuple(sorted(collected.values(), key=lambda s: s.name))


def team_render_servers(root: Path) -> dict[str, Server]:
    refuse_project_inputs(root)
    config = load_project_config(project_config_path(root))
    kits = project_kits(root, config, RenderContext())
    return project_servers(root, kits, config.server_policies)


def project_servers(
    root: Path, kits: ProjectKits, policies: tuple[ServerPolicy, ...] = ()
) -> dict[str, Server]:
    """Every server this project defines, kits first and the project last.

    Same tier rule as permissions, instructions and skills: a kit
    sits beneath the project, so a project server of the same name
    replaces the kit's rather than merging with it.
    """
    servers = layered_servers(kits, parse_servers(root / PROJECT_DIR / SERVERS_SOURCE))
    return aliased_in(project_config_path(root), servers, policies)


def layered_servers(kits: ProjectKits, own: Mapping[str, Server]) -> dict[str, Server]:
    collected: dict[str, Server] = {}
    for contributed in kits.contributions("mcp"):
        collected.update(parse_servers(contributed))
    collected.update(own)
    return collected


def _write_skill(
    skill: Skill,
    agent: str,
    base: Path,
    state: _Expansion,
    *,
    render: bool = True,
) -> None:
    outputs, claimed = state.outputs, state.claimed
    directory = base / skill.name
    document = directory / SKILL_DOCUMENT
    _claim(document, f"{agent}.skills", claimed)
    if render:
        outputs[document] = render_skill(skill, agent, read_partial=state.read_partial)
    else:
        if skill not in state.copied_skills:
            state.copied_skills[skill] = skill_source(skill)
        outputs[document] = state.copied_skills[skill]
    for relative in skill.supporting:
        path = directory / relative
        _claim(path, f"{agent}.skills", claimed)
        outputs[path] = Copied(source=skill.supporting_root / relative)


def skill_agents(
    skill: Skill,
    selected: tuple[str, ...],
    rendered: bool,
    *,
    read_partial: ReadPartial = load_partial,
) -> list[str]:
    writers = [agent for agent in selected if writes_shared_skills(agent)]
    if not writers:
        return list(selected)
    writer, *other_writers = writers
    readers = [agent for agent in selected if agent in SHARED_SKILL_READERS]
    if len(readers) == 1:
        return list(selected)
    if not rendered:
        return [writer, *(agent for agent in selected if agent not in readers)]
    documents = {agent: render_skill(skill, agent, read_partial=read_partial) for agent in readers}
    for agent in other_writers:
        if documents[agent] != documents[writer]:
            raise LoadoutError(
                f"{SHARED_PROJECT_SKILLS}/{skill.name}/{SKILL_DOCUMENT} differs for "
                f"{writer} and {agent}, which write to the same folder"
            )
    if len(set(documents.values())) == 1:
        return [writer, *(agent for agent in selected if agent not in readers)]
    return [agent for agent in selected if agent not in other_writers]


def skill_harnesses(config: ProjectConfig) -> tuple[str, ...]:
    return tuple(agent for agent in config.harnesses if "skills" in PROJECT_PRESET[agent])


TeamSkill = tuple[Skill, tuple[str, ...], bool]


def team_skills(
    root: Path, config: ProjectConfig, kits: ProjectKits
) -> tuple[tuple[Skill, ...], tuple[TeamSkill, ...]]:
    """The project's skill trees, and each one as it renders: aliased, the harnesses it
    reaches, and whether it is rendered per harness."""
    own = discover_skills(root / PROJECT_DIR / SKILLS_SUBDIR)
    offerings = _kit_skill_offerings(kits)
    trees = _layered_skills(offerings, own)
    available = skill_harnesses(config)
    try:
        refuse_unknown_skills(
            config.skill_policies, (s.name for s in trees), "neither the project nor its kits"
        )
        limits = _kit_skill_limits(offerings, kits, (s.name for s in own), available)
    except LoadoutError as error:
        raise LoadoutError(f"{project_config_path(root)}: {error}") from error
    check_skill_aliases(project_config_path(root), trees, config.skill_policies)
    return trees, tuple(
        (placed, harnesses, render_skill_for(original.name, config.skill_policies))
        for original in trees
        for placed, harnesses in named_placements(
            original,
            reaching_skill_harnesses(original.name, available, config.skill_policies, limits),
            config.skill_policies,
        )
    )


def _place_skill(
    root: Path, skill: Skill, selected: tuple[str, ...], rendered: bool, state: _Expansion
) -> None:
    for agent in skill_agents(skill, selected, rendered, read_partial=state.read_partial):
        spec = PROJECT_PRESET[agent]["skills"]
        assert spec.output is not None
        _write_skill(skill, agent, root / spec.output, state, render=rendered)


def _expand_skill_catalog(
    root: Path,
    config: ProjectConfig,
    kits: ProjectKits,
    tier: PersonalTier,
    state: _Expansion,
) -> PersonalSkills:
    trees, team = team_skills(root, config, kits)
    _check_skill_agents(trees, config.skill_policies, project_agents(root))
    refuse_unreached_agents(
        ((skill, selected) for skill, selected, rendered in team if rendered),
        (h for h in config.harnesses if AGENTS_SUBDIR in PROJECT_PRESET[h]),
        config.agent_policies,
    )
    selected = {skill.name: harnesses for skill, harnesses, _ in team}
    offered = personal_skills(tier, skill_harnesses(config), selected)
    widened = tuple(_replacing_shared_folder(placed, selected) for placed in offered.skills)
    personal, refusals = _renderable_skills(root, widened, state)
    _expand_project_catalog(root, team, personal, state)
    return PersonalSkills(
        personal,
        (*offered.refusals, *refusals),
        (
            *(
                _shared_folder_note(placed, original)
                for placed, original in zip(widened, offered.skills, strict=True)
                if placed in personal and placed.agents != original.agents
            ),
            *(
                _shared_reader_note(placed, readers)
                for placed in personal
                if (readers := _unselected_readers(placed, skill_harnesses(config)))
            ),
        ),
    )


def _unselected_readers(placed: PersonalSkill, declared: Sequence[str]) -> tuple[str, ...]:
    if not any(writes_shared_skills(agent) for agent in placed.agents):
        return ()
    return tuple(
        agent for agent in declared if agent in SHARED_SKILL_READERS and agent not in placed.agents
    )


def _shared_reader_note(placed: PersonalSkill, readers: Sequence[str]) -> str:
    return (
        f"stealth {placed.source}: its skill {placed.skill.name} is written to "
        f"{SHARED_PROJECT_SKILLS}, so the personal copy also reaches "
        f"{', '.join(readers)}"
    )


def _replacing_shared_folder(
    placed: PersonalSkill, team: Mapping[str, tuple[str, ...]]
) -> PersonalSkill:
    selected = team.get(placed.skill.name, ())
    shared = frozenset(SHARED_SKILL_READERS)
    if not (
        placed.skill.local
        and any(writes_shared_skills(agent) for agent in (*placed.agents, *selected))
        and shared.intersection(placed.agents)
        and shared.intersection(selected)
    ):
        return placed
    readers = (agent for agent in selected if agent in shared and agent not in placed.agents)
    return replace(placed, agents=(*placed.agents, *readers))


def _shared_folder_note(placed: PersonalSkill, original: PersonalSkill) -> str:
    readers = [agent for agent in placed.agents if agent not in original.agents]
    return (
        f"stealth {placed.source}: its skill {placed.skill.name} replaces the team's in "
        f"{SHARED_PROJECT_SKILLS}, so the personal copy also reaches "
        f"{', '.join(readers)}"
    )


def _renderable_skills(
    root: Path, personal: tuple[PersonalSkill, ...], state: _Expansion
) -> tuple[tuple[PersonalSkill, ...], tuple[str, ...]]:
    failed: dict[str, str] = {}
    for placed in personal:
        if placed.source in failed:
            continue
        try:
            trial = _Expansion({}, {}, state.read_partial, state.copied_skills)
            _place_skill(root, placed.skill, placed.agents, placed.rendered, trial)
        except (LoadoutError, OSError) as error:
            failed[placed.source] = (
                f"refused: stealth {placed.source}: {error}; none of its skills render"
            )
    return (
        tuple(placed for placed in personal if placed.source not in failed),
        tuple(failed.values()),
    )


def _expand_project_catalog(
    root: Path,
    team: tuple[tuple[Skill, tuple[str, ...], bool], ...],
    personal: tuple[PersonalSkill, ...],
    state: _Expansion,
) -> None:
    replaced: dict[str, set[str]] = {}
    for placed in personal:
        if placed.skill.local:
            replaced.setdefault(placed.skill.name, set()).update(placed.agents)
    for skill, selected, rendered in team:
        kept = tuple(agent for agent in selected if agent not in replaced.get(skill.name, ()))
        _place_skill(root, skill, kept, rendered, state)
    for placed in personal:
        _place_skill(root, placed.skill, placed.agents, placed.rendered, state)


# Claude reads AGENTS.md only when no CLAUDE.md is on the path, so with another
# harness present the content lives in AGENTS.md and CLAUDE.md imports it.
CLAUDE_IMPORT = f"{HEADER}\n\n@AGENTS.md\n"


def _imports_agents(root: Path, config: ProjectConfig) -> bool:
    """A CLAUDE.md linked to AGENTS.md is that document; writing the stub through
    the link would replace the content."""
    linked = is_read_through(root, PurePosixPath("CLAUDE.md"))
    return set(config.harnesses) != {"claude"} and not linked


def project_instruction_sources(
    root: Path, config: ProjectConfig, kits: ProjectKits
) -> tuple[Path, ...]:
    """The fragments of the project's instruction document, in order.

    The project's own fragments come first and the kits' parts after, in
    kit order, so the document opens with what is specific to this project
    (ruling D-11). Selecting a kit includes its instruction parts automatically.
    """
    source = Source(name=PROJECT_DIR, path=root / PROJECT_DIR, use=frozenset({INSTRUCTIONS.use}))
    return (
        *(resolve_item((source,), name, INSTRUCTIONS).path for name in config.instructions),
        *kits.reaching_any().contributions("instructions"),
    )


def project_instructions(root: Path, config: ProjectConfig, kits: ProjectKits) -> str | None:
    """The project's instruction document, or None when it declares none."""
    blocks = [load_fragment(path) for path in project_instruction_sources(root, config, kits)]
    if not blocks:
        return None
    content = compose(blocks)
    if "antigravity" in config.harnesses:
        antigravity_limits.refuse_cut(
            root / str(PROJECT_PRESET["antigravity"]["instructions"].output),
            content.encode(),
            "project instructions",
            "shorten them, move detail into a skill, or leave antigravity out of the project: "
            f"`harnesses` in {project_config_path(root)}, or `--harness` for `loadout init`",
        )
    return content
