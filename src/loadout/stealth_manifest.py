from __future__ import annotations

import tomllib
from dataclasses import dataclass, replace
from functools import cached_property
from pathlib import Path
from typing import Any

from . import stealth_seams
from .composition import joined
from .emit import (
    ProjectKits,
    global_servers,
    kit_skill_limits,
    layered_servers,
    settings_document,
    skill_trees,
)
from .errors import LoadoutError
from .harnesses import KNOWN_HARNESSES
from .item_harnesses import refuse_unoffered
from .manifest import (
    COMMON_BLOCK,
    EXCLUDE_SKILLS,
    MANIFEST_NAME,
    Manifest,
    PermissionTarget,
    exclusion_contradiction,
    exclusion_label,
    misplaced_sync_table,
    renamed_overlay_table,
)
from .permissions.rules import Rules
from .project import parse_kit_harnesses
from .server_policy import HarnessView, harness_view, refuse_unknown_servers
from .servers import Server
from .skill_policy import refuse_unknown_skill_names
from .skills import Skill
from .sources import SourceParser, parse_stealth_sources
from .stealth_kits import (
    parse_kit_names,
    resolve_stealth_kits,
    stealth_instruction_sources,
    stealth_rules,
    stealth_servers,
    stealth_skill_trees,
)
from .stealth_preset import STEALTH_PRESET

STEALTH_TABLE = "stealth"
KITS_KEY = "kits"

_SLICES = frozenset({"instructions", "mcp", "permissions", "skills"})

STEALTH_SLICES: dict[str, frozenset[str]] = dict.fromkeys(KNOWN_HARNESSES, _SLICES)
STEALTH_SLICES["antigravity"] = frozenset(STEALTH_PRESET["antigravity"])

STEALTH_EXTRAS: dict[str, frozenset[str]] = {
    harness: frozenset(
        {"settings", "substitute", EXCLUDE_SKILLS}
        if harness in ("claude", "droid")
        else {"substitute", EXCLUDE_SKILLS}
    )
    for harness in KNOWN_HARNESSES
}

_STEALTH_KEYS = ("targets", KITS_KEY)

_CONTROL = frozenset(map(chr, (*range(0x20), 0x7F)))

_NO_DESTINATION = "would need a destination the team's config does not merge, so a stealth source cannot write it additively"

_REFUSED_KEYS = {
    "hooks": _NO_DESTINATION,
    "plugins": _NO_DESTINATION,
    "agents": _NO_DESTINATION,
    "module-config": _NO_DESTINATION,
    "defaults": _NO_DESTINATION,
    "preserve": "a stealth source owns only the keys it writes",
    "profile": "a stealth source has one profile, its loadout.toml",
}

_MCP_REFUSAL = (
    "servers are not picked by name; the `[[source]]` entries supply them "
    "- remove the list, or set `mcp = false`"
)


@dataclass(frozen=True)
class StealthSettings:
    targets: tuple[str, ...]


@dataclass(frozen=True)
class StealthManifest:
    folder: Path
    settings: StealthSettings
    manifest: Manifest
    harnesses: tuple[str, ...]
    kit_names: tuple[str, ...] = ()
    instructions_off: frozenset[str] = frozenset()
    kit_harnesses: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @cached_property
    def kits(self) -> ProjectKits:
        return resolve_stealth_kits(self.kit_names, self.folder / MANIFEST_NAME, self.kit_harnesses)

    @cached_property
    def skill_limits(self) -> dict[str, tuple[str, ...]]:
        own = (skill.name for skill in skill_trees(self.manifest))
        harnesses = (item.harness for item in self.manifest.skills)
        try:
            names = tuple(skill.name for skill in self.skill_trees)
            where = "neither the source nor its kits"
            refuse_unknown_skill_names(self.manifest.skill_policies, names, where)
            return kit_skill_limits(self.kits, own, harnesses)
        except LoadoutError as error:
            raise LoadoutError(f"{self.folder / MANIFEST_NAME}: {error}") from error

    @cached_property
    def rules(self) -> Rules:
        return stealth_rules(self.manifest, self.kits)

    @cached_property
    def servers(self) -> dict[str, Server]:
        servers = stealth_servers(self.manifest, self.kits)
        try:
            refuse_unknown_servers(
                self.manifest.server_policies,
                layered_servers(self.kits, global_servers(self.manifest)),
                "neither the source nor its kits",
            )
        except LoadoutError as error:
            raise LoadoutError(f"{self.folder / MANIFEST_NAME}: {error}") from error
        return servers

    @cached_property
    def skill_trees(self) -> tuple[Skill, ...]:
        return stealth_skill_trees(self.manifest, self.kits)

    @cached_property
    def _views(self) -> dict[str, HarnessView]:
        return {}

    def view(self, harness: str) -> HarnessView:
        """The rules and servers this harness gets from the stealth source and the kits
        that reach it."""
        if harness not in self._views:
            kits = self.kits.for_harness(harness)
            whole = kits.paths == self.kits.paths
            self._views[harness] = harness_view(
                self.rules if whole else stealth_rules(self.manifest, kits),
                self.servers if whole else stealth_servers(self.manifest, kits),
                self.manifest.server_policies,
                harness,
                self.servers,
            )
        return self._views[harness]

    def takes_kit_instructions(self, harness: str) -> bool:
        return harness in self.harnesses and harness not in self.instructions_off

    def instruction_fragments(self, harness: str) -> str | None:
        paths = stealth_instruction_sources(
            self.manifest,
            self.kits.for_harness(harness),
            harness,
            kit_parts=self.takes_kit_instructions(harness),
        )
        return joined(paths) if paths else None

    def settings_fragment(self, target: PermissionTarget) -> dict[str, Any]:
        return settings_document(target, self.manifest, self.folder)


def _lenient_data(folder: Path) -> dict[str, object]:
    try:
        with (folder / MANIFEST_NAME).open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}


def holds_stealth(folder: Path) -> bool:
    return isinstance(_lenient_data(folder).get(STEALTH_TABLE), dict)


def renamed_table(folder: Path) -> LoadoutError | None:
    return renamed_overlay_table(_lenient_data(folder), folder / MANIFEST_NAME)


def _storable(pattern: str) -> bool:
    try:
        pattern.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return not _CONTROL & set(pattern)


def _parse_settings(raw: object, path: Path) -> StealthSettings:
    if not isinstance(raw, dict):
        raise LoadoutError(f"{path}: [{STEALTH_TABLE}] must be a table")
    stray = sorted(key for key in raw if key not in _STEALTH_KEYS)
    if stray:
        raise LoadoutError(
            f"{path}: [{STEALTH_TABLE}] has unknown key(s) {', '.join(stray)} "
            f"(allowed: targets, kits)"
        )
    targets = raw.get("targets")
    if (
        not isinstance(targets, list)
        or not targets
        or not all(isinstance(t, str) and t.startswith(("/", "~/")) for t in targets)
    ):
        raise LoadoutError(
            f"{path}: [{STEALTH_TABLE}] targets must be a non-empty list of absolute or "
            f'"~/" patterns'
        )
    unstorable = next((t for t in targets if not _storable(t)), None)
    if unstorable is not None:
        raise LoadoutError(
            f"{path}: [{STEALTH_TABLE}] targets: the pattern {unstorable!r} holds a control "
            "character or a byte that is not UTF-8, which a target path cannot use"
        )
    return StealthSettings(targets=tuple(targets))


def parse_targets(targets: list[str], path: Path) -> StealthSettings:
    return _parse_settings({"targets": targets}, path)


def _reason(harness: str | None, key: str) -> str:
    if key == "mcp-permissions" and harness in (None, "claude"):
        return "Claude's MCP approvals are in `permissions`"
    if harness == "antigravity" and key in {"permissions", "settings"}:
        return "Antigravity's project permissions are managed by Antigravity outside the checkout"
    return _REFUSED_KEYS.get(key, "a stealth source does not render it")


def misplaced_kits(path: Path) -> LoadoutError:
    return LoadoutError(
        f"{path}: kits belongs in the [{STEALTH_TABLE}] table, beside targets; move it there"
    )


def _refuse_top_level(data: dict[str, object], path: Path) -> None:
    kits = data.get("kit")
    vendored = sorted(
        name
        for name, block in (kits.items() if isinstance(kits, dict) else ())
        if isinstance(block, dict) and "vendored" in block
    )
    if vendored:
        raise LoadoutError(
            f"{path}: [kit.{vendored[0]}] vendored is refused: a stealth source links its kits "
            "and keeps no vendored copy, so there is no content hash to record"
        )
    if isinstance(data.get("agents"), dict):
        raise LoadoutError(
            f"{path}: [agents.*] is refused: a stealth source renders no subagents, so there "
            "is nothing for it to limit"
        )
    if (misplaced := misplaced_sync_table(data, path)) is not None:
        raise misplaced
    if "extends" in data or "remove" in data:
        raise LoadoutError(
            f"{path}: extends and remove are refused: a stealth source has one profile, its loadout.toml"
        )
    stale = sorted(
        key for key in ("instructions", "permissions") if isinstance(data.get(key), dict)
    )
    if stale:
        raise LoadoutError(
            f"{path}: [{stale[0]}.*] is refused: a stealth source writes only to its fixed "
            f"destinations; declare harness tables instead"
        )


def _refuse_key(path: Path, harness: str, key: str, value: object) -> None:
    allowed = STEALTH_SLICES[harness] | STEALTH_EXTRAS[harness]
    if key in allowed:
        if key == "mcp" and value is not False:
            raise LoadoutError(f"{path}: {harness}.mcp: {_MCP_REFUSAL}")
        return
    if harness == "antigravity" and key == "permissions" and value is False:
        return
    raise LoadoutError(
        f"{path}: {harness}.{key} is refused in a stealth source: {_reason(harness, key)}"
    )


def _common_block(data: dict[str, object], path: Path) -> dict[str, object]:
    common = data.get(COMMON_BLOCK, {})
    if not isinstance(common, dict):
        raise LoadoutError(f"{path}: [{COMMON_BLOCK}] must be a table")
    return common


def _declared(data: dict[str, object]) -> dict[str, dict[str, object]]:
    return {h: b for h, b in data.items() if h in KNOWN_HARNESSES and isinstance(b, dict)}


def _filtered_data(data: dict[str, object], path: Path) -> dict[str, object]:
    declared = _declared(data)
    common = _common_block(data, path)
    for harness, block in declared.items():
        for key, value in block.items():
            _refuse_key(path, harness, key, value)
    for key, value in common.items():
        allowing = [h for h in declared if key in STEALTH_SLICES[h] | STEALTH_EXTRAS[h]]
        if not allowing:
            raise LoadoutError(
                f"{path}: [{COMMON_BLOCK}] {key} applies to no declared harness: "
                f"{_reason(None, key)}"
            )
        if key == "mcp" and value is not False:
            raise LoadoutError(f"{path}: [{COMMON_BLOCK}] mcp: {_MCP_REFUSAL}")
    if EXCLUDE_SKILLS in common and common.get("skills") is False:
        raise LoadoutError(f"{path}: {exclusion_contradiction(exclusion_label(COMMON_BLOCK))}")
    rest = {k: v for k, v in data.items() if k != COMMON_BLOCK}
    return {
        **rest,
        **{
            harness: {
                **{
                    k: v
                    for k, v in common.items()
                    if k in STEALTH_SLICES[harness] | STEALTH_EXTRAS[harness]
                    and not (k == EXCLUDE_SKILLS and {**common, **block}.get("skills") is False)
                },
                **block,
            }
            for harness, block in declared.items()
        },
    }


def _slice_of(target: PermissionTarget) -> str:
    harness = target.harness or ""
    return "permissions" if target.name == harness else target.name.removeprefix(f"{harness}-")


def _restricted(manifest: Manifest) -> Manifest:
    return replace(
        manifest,
        permissions=tuple(
            t
            for t in manifest.permissions
            if _slice_of(t) in STEALTH_SLICES.get(t.harness or "", ())
        ),
        module_config=(),
        agents=(),
    )


def load_stealth_manifest(
    folder: Path, *, sources: SourceParser = parse_stealth_sources
) -> StealthManifest:
    path = folder / MANIFEST_NAME
    return stealth_manifest_from(folder, stealth_seams.read_toml(path), sources=sources)


def _stealth_table(data: dict[str, object], path: Path) -> dict[str, object]:
    if (renamed := renamed_overlay_table(data, path)) is not None:
        raise renamed
    if KITS_KEY in data:
        raise misplaced_kits(path)
    table = data.get(STEALTH_TABLE)
    if table is None:
        raise LoadoutError(f"{path}: no [{STEALTH_TABLE}] table")
    if not isinstance(table, dict):
        raise LoadoutError(f"{path}: [{STEALTH_TABLE}] must be a table")
    return table


def linked_kit_names(data: dict[str, object], path: Path) -> tuple[str, ...]:
    table = _stealth_table(data, path)
    return parse_kit_names(table[KITS_KEY], path) if KITS_KEY in table else ()


def stealth_manifest_from(
    folder: Path, data: dict[str, object], *, sources: SourceParser = parse_stealth_sources
) -> StealthManifest:
    path = folder / MANIFEST_NAME
    settings = _parse_settings(_stealth_table(data, path), path)
    kit_names = linked_kit_names(data, path)
    rest = {k: v for k, v in data.items() if k != STEALTH_TABLE}
    _refuse_top_level(rest, path)
    kit_harnesses = _stealth_kit_harnesses(rest.pop("kit", {}), path, kit_names)
    filtered = _filtered_data(rest, path)
    built = stealth_seams.build_manifest(filtered, path, sources=sources)
    declared = _declared(filtered)
    return StealthManifest(
        folder=folder,
        settings=settings,
        manifest=_restricted(built),
        harnesses=tuple(sorted(declared)),
        kit_names=kit_names,
        instructions_off=frozenset(
            harness for harness, block in declared.items() if block.get("instructions") is False
        ),
        kit_harnesses=_declared_kit_harnesses(kit_harnesses, tuple(declared), path),
    )


def _stealth_kit_harnesses(
    raw: object, path: Path, kit_names: tuple[str, ...]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    try:
        parsed = parse_kit_harnesses(raw, ("harnesses",))
    except LoadoutError as error:
        raise LoadoutError(f"{path}: {error}") from error
    unlinked = sorted({name for name, _ in parsed} - set(kit_names))
    if unlinked:
        raise LoadoutError(
            f"{path}: [kit.{unlinked[0]}] limits a kit this stealth source does not link; add "
            f"it to `kits` in [{STEALTH_TABLE}] or delete the table"
        )
    return parsed


def _declared_kit_harnesses(
    parsed: tuple[tuple[str, tuple[str, ...]], ...], declared: tuple[str, ...], path: Path
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    for name, harnesses in parsed:
        try:
            refuse_unoffered(f"[kit.{name}]", harnesses, declared, "this stealth source lacks")
        except LoadoutError as error:
            raise LoadoutError(f"{path}: {error}") from error
    return parsed
