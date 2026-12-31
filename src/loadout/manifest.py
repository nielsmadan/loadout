from __future__ import annotations

import copy
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal, cast

from .agent_policy import AgentPolicy, parse_agent_policies
from .errors import LoadoutError
from .harnesses import DIRECTORY_SLICES, GLOBAL_PRESET, KNOWN_HARNESSES, SliceOutput
from .item_harnesses import refuse_unoffered
from .overlay_leftovers import FIRST_REMOVE
from .server_policy import ServerPolicy, parse_server_policies
from .skill_policy import SkillPolicy, parse_skill_policies, with_exclusions
from .sources import Source, SourceParser, parse_sources
from .toml_paths import contains, key_path

MANIFEST_NAME = "loadout.toml"

DEFAULT_PROFILE = "default"


def manifest_path(root: Path) -> Path:
    return root / MANIFEST_NAME


def profile_path(root: Path, profile: str) -> Path:
    """`loadout.toml` is the default profile and the marker of a loadout root.

    Every other profile is a sibling beside it, so a source with one profile has
    one file and root detection is unchanged.
    """
    if not profile or profile in {".", ".."} or "/" in profile or "\\" in profile:
        raise LoadoutError(f"profile name must name a sibling file: {profile!r}")
    if profile == DEFAULT_PROFILE:
        return manifest_path(root)
    return root / f"{profile}.toml"


def declared_profile_files(root: Path) -> set[str]:
    return {
        p.stem
        for p in root.glob("*.toml")
        if p.name != MANIFEST_NAME and "extends" in _read_toml(p)
    }


@dataclass(frozen=True)
class InstructionTarget:
    """One generated instruction file, its fragment order, and where it deploys.

    `path` is the in-repo output location; it is None when the target only
    deploys to `destinations` (see `_output_path`)."""

    path: PurePosixPath | None
    fragments: tuple[str, ...]
    destinations: tuple[PurePosixPath, ...]
    name: str = ""
    profile: str | None = None
    # Fragment swaps this target applies, declared in the manifest rather than
    # inferred from a filename: {"git-policy": "git-policy.autonomous"}. Lets a
    # profile change two entries of a ten-entry order without restating it.
    substitute: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class SkillsTarget:
    """Which agent gets the skill trees, and the directory they land in.

    A skill is discovered rather than named, so this carries no list: the
    manifest decides *whether* an agent gets skills, and the source directory
    decides *which*.
    """

    harness: str
    destinations: tuple[PurePosixPath, ...]


@dataclass(frozen=True)
class AgentsTarget:
    """Which harness gets the source's agents, and the directory they land in.

    Like skills, discovered rather than named: the directory is the declaration."""

    harness: str
    destinations: tuple[PurePosixPath, ...]


@dataclass(frozen=True)
class ModuleConfigTarget:
    """Which agent gets the module-config tree, and the root it lands under.

    Carries no list for the same reason `SkillsTarget` does not: the relative
    path inside the source tree is the declaration.
    """

    harness: str
    destinations: tuple[PurePosixPath, ...]


@dataclass(frozen=True)
class PermissionTarget:
    """One generated permission file, its renderer, and its base document.

    `path` is the in-repo output location; it is None when the target only
    deploys to `destinations` (see `_output_path`).

    `base` names a file; `settings` names fragments of the settings slice that
    compose into the same document. They are two spellings of one input and
    cannot both be given."""

    name: str
    path: PurePosixPath | None
    renderer: str
    base: PurePosixPath | None = None
    settings: tuple[str, ...] = ()
    # This slice's own fragments, when it contributes one key rather than
    # transforming the document. Distinct from `settings`, which is the residual
    # the whole file starts from and is the same for every slice of an agent.
    content: tuple[str, ...] = ()
    # Set when this slice contributes one key's value rather than transforming
    # the whole document.
    owned_key: str | None = None
    content_slice: str | None = None
    preserve: tuple[str, ...] = ()
    select_all: bool = True
    profile: str | None = None
    destinations: tuple[PurePosixPath, ...] = ()
    # Which agent owns this target, when it came from an agent block. Several of
    # one agent's slices may write one file and compose into it; two *different*
    # owners naming one path is still a collision.
    harness: str | None = None


@dataclass(frozen=True)
class Manifest:
    sources: tuple[Source, ...]
    targets: tuple[InstructionTarget, ...]
    permissions: tuple[PermissionTarget, ...] = ()
    skills: tuple[SkillsTarget, ...] = ()
    skill_policies: tuple[SkillPolicy, ...] = ()
    module_config: tuple[ModuleConfigTarget, ...] = ()
    config_paths: tuple[Path, ...] = ()
    agents: tuple[AgentsTarget, ...] = ()
    server_policies: tuple[ServerPolicy, ...] = ()
    agent_policies: tuple[AgentPolicy, ...] = ()
    model_change_policy: ModelChangePolicy = "restore"


ModelChangePolicy = Literal["restore", "adopt", "refuse"]
MODEL_CHANGE_POLICIES: tuple[ModelChangePolicy, ...] = ("restore", "adopt", "refuse")
DEFAULT_MODEL_CHANGE_POLICY: ModelChangePolicy = "restore"
SYNC_TABLE = "sync"
MODEL_CHANGES_KEY = "model_changes"


def _parse_sync(raw: object, path: Path) -> ModelChangePolicy:
    if raw is None:
        return DEFAULT_MODEL_CHANGE_POLICY
    if not isinstance(raw, dict):
        raise LoadoutError(f"{path}: [{SYNC_TABLE}] must be a table")
    unknown = sorted(key for key in raw if key != MODEL_CHANGES_KEY)
    if unknown:
        raise LoadoutError(
            f"{path}: [{SYNC_TABLE}] has unknown key(s) {', '.join(unknown)}; "
            f"{MODEL_CHANGES_KEY} is the one key it takes"
        )
    value = raw.get(MODEL_CHANGES_KEY, DEFAULT_MODEL_CHANGE_POLICY)
    if value not in MODEL_CHANGE_POLICIES:
        raise LoadoutError(
            f"{path}: [{SYNC_TABLE}] {MODEL_CHANGES_KEY} must be one of "
            f"{', '.join(MODEL_CHANGE_POLICIES)}, got {value!r}"
        )
    return cast(ModelChangePolicy, value)


def misplaced_sync_table(data: Mapping[str, object], path: Path) -> LoadoutError | None:
    """A project config or stealth source naming `[sync]`, which only the global source sets."""
    if SYNC_TABLE not in data:
        return None
    return LoadoutError(
        f"{path}: [{SYNC_TABLE}] is refused: {MODEL_CHANGES_KEY} is set in the global "
        "source's loadout.toml, for the harness files in your home folder"
    )


def _require(block: dict[str, object], key: str, label: str) -> object:
    if key not in block:
        raise LoadoutError(f"{label} is missing required key {key!r}")
    return block[key]


def _str_list(value: object, label: str, key: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise LoadoutError(f"{label}: {key} must be a list of strings")
    return tuple(str(v) for v in value)


def _destinations(value: object, label: str) -> tuple[PurePosixPath, ...]:
    """A destination is a template, resolved per render by `resolve_destination`.
    Only its machine-independent shape can be checked here."""
    raw = _str_list(value, label, "destinations")
    for entry in raw:
        if not entry:
            raise LoadoutError(f"{label}: destination must be a non-empty path")
    return tuple(PurePosixPath(entry) for entry in raw)


def _output_path(
    output: object,
    label: str,
    claimed: set[PurePosixPath],
    has_destinations: bool,
) -> PurePosixPath | None:
    if output is None:
        if not has_destinations:
            raise LoadoutError(
                f"{label}: must declare 'output', a non-empty 'destinations', or both — "
                f"otherwise it generates nothing"
            )
        return None
    if not isinstance(output, str):
        raise LoadoutError(f"{label}: output must be a string")
    out = PurePosixPath(output)
    if out.is_absolute() or not output or ".." in out.parts or out == PurePosixPath("."):
        raise LoadoutError(
            f"{label}: output must be a relative path inside the repo root, got {output!r}"
        )
    if out in claimed:
        raise LoadoutError(f"{label}: output {output!r} is already claimed by another target")
    claimed.add(out)
    return out


def _parse_instructions(
    raw_instructions: object, path: Path, claimed: set[PurePosixPath]
) -> tuple[InstructionTarget, ...]:
    if not isinstance(raw_instructions, dict):
        raise LoadoutError(f"{path}: [instructions] must be a table")

    targets: list[InstructionTarget] = []
    for agent, block in sorted(raw_instructions.items()):
        if not isinstance(block, dict):
            raise LoadoutError(f"instructions.{agent} must be a table")
        label = f"instructions.{agent}"
        destinations = _destinations(block.get("destinations", []), label)
        out = _output_path(block.get("output"), label, claimed, bool(destinations))
        order = _str_list(_require(block, "order", agent), label, "order")
        profile = block.get("profile")
        if profile is not None and not isinstance(profile, str):
            raise LoadoutError(f"instructions.{agent}: profile must be a string")
        targets.append(
            InstructionTarget(
                path=out,
                fragments=order,
                destinations=destinations,
                name=agent,
                profile=profile,
                substitute=_parse_substitute(block.get("substitute"), label),
            )
        )
    return tuple(targets)


def _parse_substitute(raw: object, label: str) -> tuple[tuple[str, str], ...]:
    """Fragment swaps, `{from = "to"}`.

    Declared here rather than encoded in filenames: a name like
    `git-policy.autonomous` is then just a name, and nothing has to infer which
    part of it is a variant tag.
    """
    if raw is None:
        return ()
    if not isinstance(raw, dict) or not all(isinstance(v, str) for v in raw.values()):
        raise LoadoutError(f"{label}: substitute must be a table of fragment -> fragment")
    return tuple((str(k), v) for k, v in raw.items())


def _parse_settings(raw: object, label: str, base: PurePosixPath | None) -> tuple[str, ...]:
    """Fragment names of the settings slice — one input, two spellings.

    A string is the single-fragment case; a list composes in order. `base` names
    the same document by path, so giving both is ambiguous rather than additive.
    """
    if raw is None:
        settings: tuple[str, ...] = ()
    elif isinstance(raw, str):
        settings = (raw,)
    elif isinstance(raw, list) and all(isinstance(v, str) for v in raw):
        settings = tuple(raw)
    else:
        raise LoadoutError(f"{label}: settings must be a string or a list of strings")
    if settings and base is not None:
        raise LoadoutError(
            f"{label}: base and settings are two spellings of the same input; give one. "
            f"`settings` names fragments of the settings slice, `base` names a file path."
        )
    return settings


def _parse_permissions(
    raw_permissions: object, path: Path, claimed: set[PurePosixPath]
) -> tuple[PermissionTarget, ...]:
    if not isinstance(raw_permissions, dict):
        raise LoadoutError(f"{path}: [permissions] must be a table")

    permissions: list[PermissionTarget] = []
    for name, block in sorted(raw_permissions.items()):
        label = f"permissions.{name}"
        if not isinstance(block, dict):
            raise LoadoutError(f"{label} must be a table")
        destinations = _destinations(block.get("destinations", []), label)
        out = _output_path(block.get("output"), label, claimed, bool(destinations))

        renderer = block.get("render")
        if not isinstance(renderer, str) or not renderer:
            raise LoadoutError(f"{label}: render must be a non-empty string")

        raw_base = block.get("base")
        if raw_base is not None and not isinstance(raw_base, str):
            raise LoadoutError(f"{label}: base must be a string")
        base = PurePosixPath(raw_base) if raw_base else None
        if base is not None and (base.is_absolute() or ".." in base.parts):
            raise LoadoutError(f"{label}: base must be a relative path inside the repo root")

        settings = _parse_settings(block.get("settings"), label, base)

        raw_preserve = block.get("preserve", [])
        if not isinstance(raw_preserve, list) or not all(isinstance(v, str) for v in raw_preserve):
            raise LoadoutError(f"{label}: preserve must be a list of strings")

        if "rules" in block:
            raise LoadoutError(
                f"{label}: unknown key 'rules'. To render a target with no permission rules, "
                "declare its harness in a harness block with `permissions = []`"
            )

        profile = block.get("profile")
        if profile is not None and not isinstance(profile, str):
            raise LoadoutError(f"{label}: profile must be a string")

        permissions.append(
            PermissionTarget(
                name=name,
                path=out,
                renderer=renderer,
                base=base,
                settings=settings,
                preserve=tuple(raw_preserve),
                profile=profile,
                destinations=destinations,
            )
        )
    return tuple(permissions)


def _read_toml(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise LoadoutError(f"manifest not found: {path}")
    try:
        with path.open("rb") as handle:
            data: dict[str, object] = tomllib.load(handle)
    except UnicodeDecodeError as error:
        raise LoadoutError(f"{path}: not UTF-8: {error.reason}; re-encode it as UTF-8") from error
    except tomllib.TOMLDecodeError as error:
        raise LoadoutError(f"{path}: invalid TOML: {error}") from error
    return data


def renamed_overlay_table(data: dict[str, object], path: Path) -> LoadoutError | None:
    if "overlay" not in data:
        return None
    return LoadoutError(
        f"{path}: `[overlay]` is now `[stealth]`; {FIRST_REMOVE}, then rename the table"
    )


def _remove_inherited(merged: dict[str, object], data: dict[str, object]) -> None:
    if "remove" not in data:
        return
    if "extends" not in data:
        raise LoadoutError("profile remove requires extends")
    names = _str_list(data["remove"], "profile", "remove")
    paths = [key_path(name) for name in names]
    for index, path in enumerate(paths):
        if any(contains(other, path) or contains(path, other) for other in paths[:index]):
            raise LoadoutError(f"profile remove paths overlap: {names[index]!r}")
        missing = f"profile remove path does not exist: {names[index]!r}{_leave_out_hint(path)}"
        parent = merged
        for key in path[:-1]:
            if key not in parent:
                raise LoadoutError(missing)
            child = parent[key]
            if not isinstance(child, dict):
                raise LoadoutError(f"profile remove path must traverse tables: {names[index]!r}")
            parent = child
        if path[-1] not in parent:
            raise LoadoutError(missing)
        del parent[path[-1]]


def _leave_out_hint(path: tuple[str, ...]) -> str:
    match path:
        case ("skills" | "servers" | "agents") as kind, name:
            return f"; to leave {kind}.{name} out of this profile, set `[{kind}.{name}] harnesses = []`"
        case _:
            return ""


def _inherit_fields(existing: object, value: object) -> object:
    if isinstance(existing, dict) and isinstance(value, dict):
        return {**existing, **copy.deepcopy(value)}
    return copy.deepcopy(value)


def _resolve_extends(path: Path) -> tuple[dict[str, object], tuple[Path, ...]]:
    """Flatten a profile onto the one it extends, so it states only deltas.

    Blocks merge **per key**, so a profile naming one key inherits the rest —
    otherwise adding a `substitute` would mean restating the instruction order
    it exists to avoid restating. Absent means inherit; an explicit `[]` means
    empty, which is the convention `permissions = []` already set.
    """
    seen: list[Path] = []
    chain: list[dict[str, object]] = []
    root = path.parent.resolve()
    current = path.resolve()
    while True:
        if current.parent != root:
            raise LoadoutError(f"profile manifest escapes source root {root}: {current}")
        if current in seen:
            cycle = " -> ".join(
                DEFAULT_PROFILE if p.name == MANIFEST_NAME else p.stem for p in [*seen, current]
            )
            raise LoadoutError(f"profile extends cycle: {cycle}")
        seen.append(current)
        data = _read_toml(current)
        chain.append(data)
        parent = data.get("extends")
        if parent is None:
            break
        if not isinstance(parent, str):
            raise LoadoutError(f"{current}: extends must be a string")
        current = profile_path(root, parent).resolve()

    merged: dict[str, object] = {}
    for data in reversed(chain):
        _remove_inherited(merged, data)
        for key, value in data.items():
            if key in {"extends", "remove"}:
                continue
            existing = merged.get(key)
            if key in {"instructions", "permissions", "skills", "servers", "agents"} and isinstance(
                value, dict
            ):
                targets = dict(existing) if isinstance(existing, dict) else {}
                for name, fields in value.items():
                    targets[name] = _inherit_fields(targets.get(name), fields)
                merged[key] = targets
            else:
                merged[key] = _inherit_fields(existing, value)
    return merged, tuple(seen)


def load_profile(
    root: Path, profile: str = DEFAULT_PROFILE, *, sources: SourceParser = parse_sources
) -> Manifest:
    """The manifest for one profile.

    A profile is a file — `loadout.toml` for the default, `<profile>.toml`
    beside it otherwise. When that file is absent the profile is declared the
    older way, with `profile = "<name>"` on individual targets inside
    `loadout.toml`, so fall back to it and let target selection do the work.
    Both spellings parse during the transition.
    """
    path = profile_path(root, profile)
    if not path.is_file():
        path = manifest_path(root)
    return load_manifest(path, sources=sources)


def load_manifest(path: Path, *, sources: SourceParser = parse_sources) -> Manifest:
    data, config_paths = _resolve_extends(path)
    return _build_manifest(data, path, config_paths=config_paths, sources=sources)


COMMON_BLOCK = "all"

RESERVED_KEYS = frozenset(
    {
        "source",
        "instructions",
        "permissions",
        "skills",
        "servers",
        "agents",
        "extends",
        "remove",
        SYNC_TABLE,
        COMMON_BLOCK,
    }
)

# permissions, mcp-permissions, skills and module-config render with no authoring
# decision to make, so an agent block that names none of them still gets them. For
# skills and module-config the directory is the declaration (spec 4a §2): dropping a
# tree in renders it everywhere. instructions and settings must be
# named: instructions need an `order` (spec 1 §7 — alphabetical demonstrably
# fails), and settings names an input rather than an output.
AUTOMATIC_SLICES = ("permissions", "mcp-permissions", "mcp", "skills", "agents", "module-config")


def _agent_slice_names(
    agent: str, block: dict[str, object], offered: Mapping[str, SliceOutput]
) -> list[str]:
    """Which slices this agent renders: what it names, plus the automatic ones.

    `<slice> = false` switches an automatic slice off. It is the only way to say
    "not this one" — an absent key means *automatic*, and `[]` already means
    "render with no rules selected", which is a different thing that renders a
    file. Needed when a harness stops reading what loadout writes: the renderer
    is still a capability, so it stays, and the manifest is where one machine
    says it has no use for it.
    """
    disabled = {k for k, v in block.items() if v is False}
    named = [k for k in block if k in offered and k not in disabled]
    automatic = [s for s in AUTOMATIC_SLICES if s in offered and s not in block]
    return named + automatic


EXCLUDE_SKILLS = "exclude-skills"
AGENT_EXTRAS = ("settings", "preserve", "substitute", EXCLUDE_SKILLS)

RULE_SELECTING_SLICES = frozenset({"permissions", "mcp-permissions", "mcp"})


def _check_automatic_values(
    path: Path, agent: str, declared: dict[str, object], block: dict[str, object]
) -> None:
    for key, value in block.items():
        if key not in AUTOMATIC_SLICES or isinstance(value, bool):
            continue
        if value == [] and key in RULE_SELECTING_SLICES:
            continue
        where = f"{agent}.{key}" if key in declared else f"[{COMMON_BLOCK}] {key}"
        choices = "true, false or []" if key in RULE_SELECTING_SLICES else "true or false"
        raise LoadoutError(
            f"{path}: {where} takes {choices}, not {value!r}; an automatic slice renders "
            "everything its sources offer, so it cannot pick items by name"
        )


def _check_block(
    agent: str, declared: dict[str, object], offered: Mapping[str, SliceOutput]
) -> None:
    # Only what the agent block itself names is checked. A key from [all]
    # that this agent has no slice for is simply not for it — [all] is a
    # default, so it applies where it applies. An unknown key the agent
    # named is still a typo worth catching.
    stray = sorted(k for k in declared if k not in offered and k not in AGENT_EXTRAS)
    if stray:
        raise LoadoutError(
            f"{agent}: unknown slice(s) {', '.join(stray)} "
            f"(this harness offers: {', '.join(sorted(offered))})"
        )
    if agent == "codex" and "settings" in declared:
        raise LoadoutError(
            "codex: `settings` renders nothing for Codex, whose config.toml keys come from "
            "`defaults`; move the fragment to defaults/<name>.json and name it under `defaults`"
        )
    if agent == "codex" and "preserve" in declared:
        raise LoadoutError(
            "codex: preserve has nothing to keep, because loadout compares only the keys it "
            "owns in Codex's config.toml and leaves the others as they are; remove it"
        )


def _require_settings_read(
    agent: str,
    declared: dict[str, object],
    offered: Mapping[str, SliceOutput],
    names: list[str],
) -> None:
    """A `settings` fragment has to reach a slice whose renderer reads one, and is read
    only when the block declares such a slice: Pi's is `plugins`, which is not automatic.

    Which slices those are is declared by the preset, not inferred from the
    destination's filename: writing into a residual is a property of the renderer,
    and a filename match silently dropped the fragment for every other slice —
    including, before this, leaking a whole settings document into `hooks.json` for
    the two harnesses whose hooks file sits beside a `settings.json`.

    Raised rather than ignored, because silently discarding declared configuration
    is the wrong default for a tool whose output governs command execution.
    """
    readers = sorted(name for name, spec in offered.items() if spec.takes_settings)
    if declared.get("settings") is None or any(name in readers for name in names):
        return
    if len(readers) == 1:
        raise LoadoutError(
            f"{agent}: `settings` renders only through the {readers[0]} slice; declare "
            f"`{readers[0]}` under [{agent}], even as an empty list"
        )
    if readers:
        raise LoadoutError(
            f"{agent}: `settings` renders only through the {' or '.join(readers)} slices; "
            f"declare one of them under [{agent}]"
        )
    raise LoadoutError(
        f"{agent}: `settings` names a fragment, but no slice this harness offers reads one "
        f"(slices that do: "
        f"{', '.join(sorted(n for n, s in offered.items() if s.takes_settings)) or 'none'})"
    )


def _parse_agents(
    data: dict[str, object],
    path: Path,
    claimed: set[PurePosixPath],
) -> tuple[
    tuple[InstructionTarget, ...],
    tuple[PermissionTarget, ...],
    tuple[SkillsTarget, ...],
    tuple[ModuleConfigTarget, ...],
    tuple[AgentsTarget, ...],
]:
    """Agent-keyed blocks: `[claude]` with slices beneath it.

    Each slice becomes the same target the older spelling declares by hand; the
    preset supplies the renderer and destination so a manifest never repeats a
    machine path. Both spellings coexist during the transition.
    """
    unknown = sorted(k for k in data if k not in RESERVED_KEYS and k not in KNOWN_HARNESSES)
    if unknown:
        tables = ", ".join(sorted(KNOWN_HARNESSES))
        keys = ", ".join(sorted(RESERVED_KEYS))
        raise LoadoutError(
            f"{path}: unknown top-level key(s) {', '.join(unknown)} "
            f"(harness tables: {tables}; other keys: {keys})"
        )

    common = data.get(COMMON_BLOCK, {})
    if not isinstance(common, dict):
        raise LoadoutError(f"{path}: [{COMMON_BLOCK}] must be a table")

    targets: list[InstructionTarget] = []
    permissions: list[PermissionTarget] = []
    skills: list[SkillsTarget] = []
    module_config: list[ModuleConfigTarget] = []
    agent_definitions: list[AgentsTarget] = []
    for agent in sorted(KNOWN_HARNESSES):
        declared = data.get(agent)
        if declared is None:
            # [all] supplies defaults to the agents you named; it does not name
            # them. Otherwise declaring it would silently enable every harness.
            continue
        if not isinstance(declared, dict):
            raise LoadoutError(f"{path}: [{agent}] must be a table")
        block = {**common, **declared}
        offered = GLOBAL_PRESET[agent]
        _check_block(agent, declared, offered)
        block = {k: v for k, v in block.items() if k in offered or k in AGENT_EXTRAS}
        _check_automatic_values(path, agent, declared, block)
        names = _agent_slice_names(agent, block, offered)
        _require_settings_read(agent, declared, offered, names)
        for slice_name in names:
            spec = offered[slice_name]
            label = f"{agent}.{slice_name}"
            destinations = (
                (PurePosixPath(spec.destination),) if spec.destination is not None else ()
            )
            out = PurePosixPath(spec.output) if spec.output is not None else None
            if out is not None:
                if out in claimed:
                    raise LoadoutError(f"{label}: output {str(out)!r} is already claimed")
                claimed.add(out)
            if slice_name in DIRECTORY_SLICES:
                _add_directory_target(slice_name, agent, destinations, skills, agent_definitions)
                continue
            if slice_name == "module-config":
                module_config.append(ModuleConfigTarget(harness=agent, destinations=destinations))
                continue
            if slice_name == "instructions":
                targets.append(
                    InstructionTarget(
                        path=out,
                        fragments=tuple(_str_list(block[slice_name], label, "instructions")),
                        destinations=destinations,
                        name=agent,
                        substitute=_parse_substitute(block.get("substitute"), label),
                    )
                )
                continue
            raw_select = block.get(slice_name)
            preserve = tuple(
                dict.fromkeys(
                    (*spec.preserve, *_str_list(block.get("preserve", []), label, "preserve"))
                )
            )
            permissions.append(
                PermissionTarget(
                    harness=agent,
                    name=agent if slice_name == "permissions" else f"{agent}-{slice_name}",
                    path=out,
                    renderer=spec.renderer or "",
                    settings=(
                        _parse_settings(block.get("settings"), label, None)
                        if spec.takes_settings
                        else ()
                    ),
                    content=(
                        _parse_settings(block.get(spec.source_slice), label, None)
                        if spec.source_slice is not None
                        else ()
                    ),
                    owned_key=spec.owned_key,
                    content_slice=spec.source_slice,
                    preserve=preserve,
                    select_all=raw_select != [],
                    destinations=destinations,
                )
            )
    return (
        tuple(targets),
        tuple(permissions),
        tuple(skills),
        tuple(module_config),
        tuple(agent_definitions),
    )


def _skill_exclusions(
    data: dict[str, object], skill_harnesses: set[str]
) -> dict[str, tuple[str, ...]]:
    """Each skill-rendering harness's `exclude-skills`, from its own table or `[all]`."""
    raw_common = data.get(COMMON_BLOCK, {})
    common = raw_common if isinstance(raw_common, dict) else {}
    tables = {
        COMMON_BLOCK: common,
        **{h: t for h in sorted(KNOWN_HARNESSES) if isinstance(t := data.get(h), dict)},
    }
    lists = {
        name: _exclusion_list(
            table[EXCLUDE_SKILLS], name, skills_off={**common, **table}.get("skills") is False
        )
        for name, table in tables.items()
        if EXCLUDE_SKILLS in table
    }
    return {
        harness: lists[harness] if harness in lists else lists[COMMON_BLOCK]
        for harness in sorted(skill_harnesses)
        if harness in lists or COMMON_BLOCK in lists
    }


def _exclusion_list(value: object, name: str, *, skills_off: bool) -> tuple[str, ...]:
    label = exclusion_label(name)
    names = _str_list(value, label, EXCLUDE_SKILLS)
    if not all(names):
        raise LoadoutError(f"{label}: a skill name must be non-empty")
    if len(names) != len(set(names)):
        raise LoadoutError(f"{label} contains duplicates")
    if skills_off:
        raise exclusion_contradiction(label)
    return names


def exclusion_label(name: str) -> str:
    return (
        f"[{COMMON_BLOCK}] {EXCLUDE_SKILLS}" if name == COMMON_BLOCK else f"{name}.{EXCLUDE_SKILLS}"
    )


def exclusion_contradiction(label: str) -> LoadoutError:
    return LoadoutError(
        f"{label} contradicts skills = false: with no skills there is nothing to exclude; "
        "remove one of them"
    )


def _add_directory_target(
    slice_name: str,
    agent: str,
    destinations: tuple[PurePosixPath, ...],
    skills: list[SkillsTarget],
    agents: list[AgentsTarget],
) -> None:
    if slice_name == "skills":
        skills.append(SkillsTarget(harness=agent, destinations=destinations))
    else:
        agents.append(AgentsTarget(harness=agent, destinations=destinations))


def _build_manifest(
    data: dict[str, object],
    path: Path,
    *,
    config_paths: tuple[Path, ...] = (),
    sources: SourceParser = parse_sources,
) -> Manifest:
    if (renamed := renamed_overlay_table(data, path)) is not None:
        raise renamed
    raw_sources = data.get("source")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise LoadoutError(f"{path}: at least one [[source]] entry is required")
    parsed_sources = sources(list(raw_sources), path.parent)

    claimed: set[PurePosixPath] = set()
    model_change_policy = _parse_sync(data.get(SYNC_TABLE), path)
    targets = _parse_instructions(data.get("instructions", {}), path, claimed)
    permissions = _parse_permissions(data.get("permissions", {}), path, claimed)
    (
        agent_targets,
        agent_permissions,
        agent_skills,
        agent_module_config,
        agent_definitions,
    ) = _parse_agents(data, path, claimed)
    targets += agent_targets
    permissions += agent_permissions

    for target in permissions:
        if target.base is not None and target.base in claimed:
            raise LoadoutError(
                f"permissions.{target.name}: base {str(target.base)!r} is a generated "
                f"output; a base must be an input, never something loadout writes"
            )

    if not targets and not permissions and not agent_skills and not agent_module_config:
        raise LoadoutError(
            f"{path}: no [<harness>], [instructions.<harness>] or [permissions.<name>] targets declared"
        )
    try:
        skill_policies = with_exclusions(
            parse_skill_policies(data.get("skills")),
            _skill_exclusions(data, {target.harness for target in agent_skills}),
        )
        server_policies = parse_server_policies(data.get("servers"))
        agent_policies = parse_agent_policies(data.get("agents"))
        skill_harnesses = {target.harness for target in agent_skills}
        for policy in skill_policies:
            refuse_unoffered(
                f"skills.{policy.name}",
                policy.harnesses,
                skill_harnesses,
                "without an active skills slice",
            )
            refuse_unoffered(
                f"skills.{policy.name}.name",
                policy.renamed_for,
                skill_harnesses,
                "without an active skills slice",
            )
        mcp_harnesses = mcp_slice_harnesses(permissions)
        for server in server_policies:
            refuse_unoffered(
                f"servers.{server.name}",
                server.harnesses,
                mcp_harnesses,
                "without an active mcp slice",
            )
        agent_harnesses = {target.harness for target in agent_definitions}
        for agent in agent_policies:
            refuse_unoffered(
                f"agents.{agent.name}",
                agent.harnesses,
                agent_harnesses,
                "without an active agents slice",
            )
    except LoadoutError as error:
        chain = " + ".join(str(declared) for declared in config_paths or (path,))
        raise LoadoutError(f"{chain}: {error}") from error

    return Manifest(
        sources=parsed_sources,
        targets=targets,
        permissions=permissions,
        skills=agent_skills,
        skill_policies=skill_policies,
        module_config=agent_module_config,
        config_paths=config_paths or (path,),
        agents=agent_definitions,
        server_policies=server_policies,
        agent_policies=agent_policies,
        model_change_policy=model_change_policy,
    )


def target_harness(target: PermissionTarget) -> str | None:
    """The harness a permission target renders for; a hand-written `[permissions.<name>]`
    target names none, and its renderer's prefix says which."""
    if target.harness is not None:
        return target.harness
    prefix = target.renderer.split("-", 1)[0]
    return prefix if prefix in KNOWN_HARNESSES else None


def _renders_servers(target: PermissionTarget) -> bool:
    if target.harness is not None:
        return target.name == f"{target.harness}-mcp"
    return target.renderer.endswith("-servers") or target.renderer == "codex-config"


def mcp_slice_harnesses(permissions: Iterable[PermissionTarget]) -> frozenset[str]:
    """The harnesses some target writes MCP servers for: an agent block's active mcp slice,
    or a hand-written target with a server renderer."""
    return frozenset(
        harness
        for target in permissions
        if _renders_servers(target) and (harness := target_harness(target)) is not None
    )


def declaring_file(manifest: Manifest) -> Path:
    return manifest.config_paths[0] if manifest.config_paths else Path(MANIFEST_NAME)
