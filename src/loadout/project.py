from __future__ import annotations

import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import containment
from .agent_policy import AgentPolicy, parse_agent_policies
from .errors import LoadoutError
from .gitignore import escape
from .harnesses import DROID_AGENTS_DIRECTORY, KNOWN_HARNESSES, SHARED_PROJECT_SKILLS, SliceOutput
from .item_harnesses import parse_harnesses, refuse_unoffered
from .manifest import COMMON_BLOCK, EXCLUDE_SKILLS, misplaced_sync_table
from .server_policy import ServerPolicy, parse_server_policies
from .skill_policy import SkillPolicy, parse_skill_policies

# Defined beside the containment rules, which need it and nothing else of this module.
PROJECT_DIR = containment.PROJECT_DIR

PROJECT_CONFIG_NAME = "config.toml"


@dataclass(frozen=True)
class ProjectConfig:
    """Which harnesses this project generates configuration for, and which
    kits it opts into.

    Validation lives here, not in load_project_config, so it cannot be bypassed
    by constructing a ProjectConfig directly (as init_project used to) — see the
    milestone 4 fix-wave note on the duplicate-harness defect this closed.

    `vendored` is a tuple of `(name, hash)` pairs rather than a mapping because
    the dataclass is frozen and a mapping is not hashable.

    `instructions` is **one order for the whole project, not one per harness**,
    and that is forced by the harnesses rather than chosen: Codex, Droid,
    OpenCode and Pi all read a repo-root `AGENTS.md` (reference/config.md), so
    one path would have to hold four orders. Beside another harness, Claude's
    `CLAUDE.md` imports that `AGENTS.md` rather than repeating it.
    """

    harnesses: tuple[str, ...]
    kits: tuple[str, ...] = ()
    vendored: tuple[tuple[str, str], ...] = ()
    instructions: tuple[str, ...] = ()
    skill_policies: tuple[SkillPolicy, ...] = ()
    server_policies: tuple[ServerPolicy, ...] = ()
    agent_policies: tuple[AgentPolicy, ...] = ()
    kit_harnesses: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def __post_init__(self) -> None:
        if not self.harnesses:
            raise LoadoutError("at least one harness is required")
        if len(set(self.harnesses)) != len(self.harnesses):
            raise LoadoutError("duplicate harness in the list")
        bad = sorted(set(self.harnesses) - KNOWN_HARNESSES)
        if bad:
            known = ", ".join(sorted(KNOWN_HARNESSES))
            raise LoadoutError(f"unknown harness(es) {', '.join(bad)} (known: {known})")
        if len(set(self.kits)) != len(self.kits):
            raise LoadoutError("duplicate kit in the list")
        if len(set(self.instructions)) != len(self.instructions):
            raise LoadoutError("duplicate instruction fragment in the list")
        for policy in self.skill_policies:
            refuse_unoffered(
                f"skills.{policy.name}", policy.harnesses, self.harnesses, "this project lacks"
            )
            refuse_unoffered(
                f"skills.{policy.name}.name",
                policy.renamed_for,
                self.harnesses,
                "this project lacks",
            )
        for server in self.server_policies:
            refuse_unoffered(
                f"servers.{server.name}", server.harnesses, self.harnesses, "this project lacks"
            )
        for agent in self.agent_policies:
            refuse_unoffered(
                f"agents.{agent.name}", agent.harnesses, self.harnesses, "this project lacks"
            )
        for kit, harnesses in self.kit_harnesses:
            refuse_unoffered(f"[kit.{kit}]", harnesses, self.harnesses, "this project lacks")
        tables = {name for name, _ in self.vendored} | {name for name, _ in self.kit_harnesses}
        orphan = sorted(tables - set(self.kits))
        if orphan:
            raise LoadoutError(
                f"[kit.{orphan[0]}] is for a kit this project does not list; add it to "
                f"`kits` or delete the block"
            )

    def vendored_hash(self, name: str) -> str | None:
        for recorded, digest in self.vendored:
            if recorded == name:
                return digest
        return None


def project_config_path(root: Path) -> Path:
    return root / PROJECT_DIR / PROJECT_CONFIG_NAME


def renamed_kit_spelling(data: dict[str, object], path: Path) -> LoadoutError | None:
    if "templates" in data:
        return LoadoutError(f"{path}: `templates` is now `kits`; rename the key")
    if "template" in data:
        return LoadoutError(f"{path}: `[template.<name>]` is now `[kit.<name>]`; rename the table")
    if (path.parent / "templates").is_dir():
        return LoadoutError(
            f"{path.parent / 'templates'}: `templates/` is now `kits/`; rename the folder"
        )
    return None


def removed_personal_files(path: Path) -> LoadoutError | None:
    local = path.parent / "permissions.local.toml"
    skills = path.parent / "skills"
    folders = [
        entry
        for entry in sorted(skills.iterdir() if skills.is_dir() else ())
        if entry.is_dir() and entry.name.endswith(".local")
    ]
    permissions = (
        f"{local}: `loadout/permissions.local.toml` is no longer read; personal permissions "
        "come from a stealth source that targets this repository (`loadout stealth init`): "
        "move its rules there and delete the file"
    )
    reasons = [
        *((permissions,) if local.is_file() else ()),
        *(
            f"{folder}: `loadout/skills/<name>.local/` is no longer read; move the skill into a "
            f"stealth source; name its folder `{folder.name}` there to replace the team's "
            f"`{folder.name.removesuffix('.local')}`"
            for folder in folders
        ),
    ]
    return LoadoutError("; ".join(reasons)) if reasons else None


def load_project_config(path: Path) -> ProjectConfig:
    if not path.is_file():
        raise LoadoutError(f"project config not found: {path}")
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except UnicodeDecodeError as error:
        raise LoadoutError(f"{path}: not UTF-8: {error.reason}; re-encode it as UTF-8") from error
    except tomllib.TOMLDecodeError as error:
        raise LoadoutError(f"{path}: invalid TOML: {error}") from error
    if (renamed := renamed_kit_spelling(data, path)) is not None:
        raise renamed
    if (removed := removed_personal_files(path)) is not None:
        raise removed

    if (misplaced := misplaced_sync_table(data, path)) is not None:
        raise misplaced
    unknown = sorted(
        set(data)
        - {
            "harnesses",
            "kits",
            "kit",
            "instructions",
            "skills",
            "servers",
            "agents",
        }
    )
    if unknown:
        harness_keys = any(
            key in KNOWN_HARNESSES | {COMMON_BLOCK, EXCLUDE_SKILLS} for key in unknown
        )
        raise LoadoutError(
            f"{path}: unrecognised key(s) {', '.join(unknown)}; 'harnesses', "
            f"'kits', 'instructions', 'skills', 'servers', 'agents' and [kit.<name>] are the "
            f"keys this file accepts"
            + (
                "; a project config has no harness tables, so to keep a skill from a harness, "
                "list the harnesses that get it in [skills.<name>] harnesses"
                if harness_keys
                else ""
            )
        )

    raw = data.get("harnesses")
    if not isinstance(raw, list) or not all(isinstance(h, str) for h in raw):
        raise LoadoutError(f"{path}: harnesses must be a list of strings")

    raw_kits = data.get("kits", [])
    if not isinstance(raw_kits, list) or not all(isinstance(t, str) and t for t in raw_kits):
        raise LoadoutError(f"{path}: kits must be a list of non-empty strings")

    raw_instructions = data.get("instructions", [])
    if not isinstance(raw_instructions, list) or not all(
        isinstance(t, str) and t for t in raw_instructions
    ):
        raise LoadoutError(f"{path}: instructions must be a list of non-empty strings")

    try:
        return ProjectConfig(
            harnesses=tuple(raw),
            kits=tuple(raw_kits),
            vendored=_parse_provenance(data.get("kit", {})),
            kit_harnesses=parse_kit_harnesses(data.get("kit", {})),
            instructions=tuple(raw_instructions),
            skill_policies=parse_skill_policies(data.get("skills")),
            server_policies=parse_server_policies(data.get("servers")),
            agent_policies=parse_agent_policies(data.get("agents")),
        )
    except LoadoutError as error:
        raise LoadoutError(f"{path}: {error}") from error


def _parse_provenance(raw: object) -> tuple[tuple[str, str], ...]:
    """`[kit.<name>] vendored = "<hash>"` — the content hash of a vendored copy.

    Source rather than generated output, so ADR 0008's prohibition on stamping a
    hash does not reach it: that rule keeps *generated* content a pure function of
    the source, and a hash recorded in the source is the source.
    """
    provenance: list[tuple[str, str]] = []
    for name, block in _kit_tables(raw, ("vendored", "harnesses")):
        if "vendored" not in block:
            continue
        digest = block["vendored"]
        if not isinstance(digest, str) or not digest:
            raise LoadoutError(f"[kit.{name}] vendored must be a non-empty string")
        provenance.append((name, digest))
    return tuple(provenance)


def _kit_tables(
    raw: object, accepted: tuple[str, ...]
) -> tuple[tuple[str, dict[str, object]], ...]:
    if not isinstance(raw, dict):
        raise LoadoutError("[kit.<name>] must be a table per kit")
    tables: list[tuple[str, dict[str, object]]] = []
    for name, block in raw.items():
        if not isinstance(block, dict):
            raise LoadoutError(f"[kit.{name}] must be a table")
        if not block:
            keys = " or ".join(f"'{key}'" for key in accepted)
            raise LoadoutError(f"[kit.{name}] is empty; set {keys}, or remove the table")
        stray = sorted(set(block) - set(accepted))
        if stray:
            keys = " and ".join(f"'{key}'" for key in accepted)
            raise LoadoutError(
                f"[kit.{name}] has unrecognised key(s) {', '.join(stray)}; "
                f"{keys} {'is the only key' if len(accepted) == 1 else 'are the keys'} it "
                "accepts — a kit is referenced by name, never by path"
            )
        tables.append((name, block))
    return tuple(tables)


def parse_kit_harnesses(
    raw: object, accepted: tuple[str, ...] = ("vendored", "harnesses")
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """`[kit.<name>] harnesses = [...]`: the harnesses a kit's contributions reach."""
    return tuple(
        (name, harnesses)
        for name, block in _kit_tables(raw, accepted)
        if (harnesses := parse_harnesses(block, f"[kit.{name}] harnesses")) is not None
    )


# The project-scope twin of GLOBAL_PRESET: same type, separate table. Separate
# because a destination here is a path inside the repo, and project scope must
# never name a machine path — a path in a committed file is wrong for everyone
# who is not its author, which is the same reason project scope carries no
# [[source]] list (see kits.py:kit_sources). So every entry sets
# `output` and none sets `destination`; `test_project_preset` pins that.
#
# Three renderers are project-specific and must stay that way: they differ from
# their global namesakes only in emitted key order (PROJECT_CATEGORIES), which
# reads as duplication and is not — see ADR 0006 and renderers.py.
PROJECT_PRESET: dict[str, dict[str, SliceOutput]] = {
    "antigravity": {
        "instructions": SliceOutput(output="AGENTS.md"),
        "skills": SliceOutput(output=SHARED_PROJECT_SKILLS),
        "agents": SliceOutput(output=".agents/agents"),
        "hooks": SliceOutput(
            renderer="antigravity-hooks", output=".agents/hooks.json", source_slice="hooks"
        ),
        "mcp": SliceOutput(renderer="antigravity-servers", output=".agents/mcp_config.json"),
    },
    "claude": {
        "permissions": SliceOutput(
            renderer="claude-project",
            output=".claude/settings.json",
            preserve_foreign=True,
        ),
        "mcp-permissions": SliceOutput(
            renderer="claude-mcp-permissions", output=".claude/mcp-permissions.json"
        ),
        # A whole file of its own — .mcp.json is Claude's project MCP config,
        # never shared with settings.json or mcp-permissions.json.
        "mcp": SliceOutput(renderer="claude-project-servers", output=".mcp.json"),
        "instructions": SliceOutput(output="CLAUDE.md"),
        "skills": SliceOutput(output=".claude/skills"),
        "agents": SliceOutput(output=".claude/agents"),
    },
    "codex": {
        "permissions": SliceOutput(
            renderer="codex-project", output=".codex/rules/permissions.rules"
        ),
        "instructions": SliceOutput(output="AGENTS.md"),
        "skills": SliceOutput(output=SHARED_PROJECT_SKILLS),
        "agents": SliceOutput(output=".codex/agents"),
        # No mcp entry: only a stealth source writes [mcp_servers.*]; see docs/tech/servers.md.
    },
    "cursor": {
        # Cursor reads only permissions from a project cli.json.
        "permissions": SliceOutput(renderer="cursor-project", output=".cursor/cli.json"),
        "hooks": SliceOutput(
            renderer="cursor-hooks", output=".cursor/hooks.json", source_slice="hooks"
        ),
        "mcp": SliceOutput(renderer="cursor-servers", output=".cursor/mcp.json"),
        # Cursor reads AGENTS.md whether or not third-party imports are on, so a
        # rules file of its own would put the same instructions in front of it twice.
        "instructions": SliceOutput(output="AGENTS.md"),
        "skills": SliceOutput(output=".cursor/skills"),
        "agents": SliceOutput(output=".cursor/agents"),
    },
    "devin": {
        # The file also holds read_config_from and plugin governance, which stay.
        "permissions": SliceOutput(
            renderer="devin-project", output=".devin/config.json", preserve_foreign=True
        ),
        "hooks": SliceOutput(
            renderer="devin-project-hooks", output=".devin/hooks.v1.json", source_slice="hooks"
        ),
        "mcp": SliceOutput(renderer="devin-servers", output=".devin/mcp_config.json"),
        "instructions": SliceOutput(output="AGENTS.md"),
        "skills": SliceOutput(output=".devin/skills"),
        "agents": SliceOutput(output=".devin/agents"),
    },
    "droid": {
        "permissions": SliceOutput(
            renderer="droid", output=".factory/settings.json", preserve_foreign=True
        ),
        "hooks": SliceOutput(
            renderer="droid-hooks",
            output=".factory/hooks.json",
            source_slice="hooks",
        ),
        "plugins": SliceOutput(
            renderer="droid-plugins",
            output=".factory/settings.json",
            source_slice="plugins",
        ),
        "mcp": SliceOutput(renderer="droid-servers", output=".factory/mcp.json"),
        "instructions": SliceOutput(output="AGENTS.md"),
        "skills": SliceOutput(output=".factory/skills"),
        "agents": SliceOutput(output=f".factory/{DROID_AGENTS_DIRECTORY}"),
    },
    "opencode": {
        "permissions": SliceOutput(
            renderer="opencode", output="opencode.json", preserve_foreign=True
        ),
        # One key of the same document `permissions` writes — see
        # compose_permission_document's grouping in emit.py:render_project.
        "mcp": SliceOutput(renderer="opencode-servers", output="opencode.json", owned_key="mcp"),
        "instructions": SliceOutput(output="AGENTS.md"),
        # Its own directory, never `.claude/skills` — OpenCode reads both, and a
        # skill written twice under one name is resolved by a race rather than by
        # precedence. See reference/opencode.md; the env flag is required setup.
        "skills": SliceOutput(output=".opencode/skills"),
        "agents": SliceOutput(output=".opencode/agents"),
    },
    "pi": {
        "permissions": SliceOutput(
            renderer="pi-project",
            output=".pi/extensions/pi-permission-system/config.json",
        ),
        # Three agents, one path, on purpose — see ProjectConfig.instructions.
        "instructions": SliceOutput(output="AGENTS.md"),
        "skills": SliceOutput(output=".pi/skills"),
        "agents": SliceOutput(output=".pi/agents"),
        # Pi's built-in MCP reads it only once the project is trusted.
        "mcp": SliceOutput(renderer="pi-servers", output=".pi/mcp.json"),
    },
}


def writes_shared_skills(harness: str) -> bool:
    spec = PROJECT_PRESET[harness].get("skills")
    return spec is not None and spec.output == SHARED_PROJECT_SKILLS


def project_slices(harnesses: Iterable[str]) -> tuple[tuple[str, str, SliceOutput], ...]:
    """Every (agent, slice, output) these harnesses generate, in preset order."""
    return tuple(
        (harness, name, spec)
        for harness in harnesses
        for name, spec in PROJECT_PRESET[harness].items()
    )


def gitignore_entries(root: Path, written: Iterable[Path]) -> tuple[str, ...]:
    """The root-anchored `.gitignore` lines for what sync wrote, and nothing else.

    A skill's files collapse to its folder, never the skills directory, because
    loadout owns only the folders it writes: a skill installed there by hand has
    to stay visible to git beside them. Every harness's skills directory counts, so
    a retired harness's skill folder maps to the entry that was added for it.
    """
    return tuple(
        escape(f"/{unit}/" if folder else f"/{unit}") for unit, folder in _units(root, written)
    )


def generated_units(root: Path, written: Iterable[Path]) -> tuple[str, ...]:
    """The root-relative paths `gitignore_entries` ignores, a skill folder for its files."""
    return tuple(unit for unit, _ in _units(root, written))


def _units(root: Path, written: Iterable[Path]) -> tuple[tuple[str, bool], ...]:
    skill_dirs = tuple(
        PurePosixPath(spec.output)
        for _, name, spec in project_slices(PROJECT_PRESET)
        if name == "skills" and spec.output is not None
    )

    def unit(path: Path) -> tuple[str, bool]:
        relative = PurePosixPath(path.relative_to(root).as_posix())
        for directory in skill_dirs:
            if relative.is_relative_to(directory) and relative != directory:
                return f"{directory}/{relative.relative_to(directory).parts[0]}", True
        return str(relative), False

    return tuple(dict.fromkeys(unit(path) for path in written if path.is_relative_to(root)))


def project_outputs(
    config: ProjectConfig, harnesses: Iterable[str] | None = None
) -> tuple[str, ...]:
    """Every in-repo path this project's presets can generate, folders included: what
    `check --staged` treats as generated, and what the early link check allows as a
    link's target.

    The instruction documents count only when something could produce them, so a
    hand-written `CLAUDE.md` in a project with no instructions stays the user's. A
    listed kit counts without being resolved, since resolution needs the
    machine config and can fail for reasons neither caller should care about.

    Deduplicated because four harnesses share one `AGENTS.md`, and
    order-preserving for the reason `dedupe()` is: never a set().
    """
    selected = tuple(config.harnesses if harnesses is None else harnesses)
    writes_instructions = bool(config.instructions or config.kits)
    paths = [
        spec.output
        for _, name, spec in project_slices(selected)
        if spec.output is not None and (name != "instructions" or writes_instructions)
    ]
    return tuple(dict.fromkeys(paths))
