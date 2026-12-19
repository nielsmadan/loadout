from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "DERIVED_DEFAULTS",
    "DIRECTORY_SLICES",
    "DROID_AGENTS_DIRECTORY",
    "GLOBAL_PRESET",
    "KNOWN_HARNESSES",
    "SHARED_SKILL_READERS",
    "SliceOutput",
]


@dataclass(frozen=True)
class SliceOutput:
    """Where one slice of one agent's configuration is written.

    **`destination` and `output` are two different kinds of path, not a primary
    and a fallback.** `destination` is a machine path template resolved at render
    time, so a relocated harness is followed without editing a manifest (ADR
    0011). `output` is relative to the scope's root, which `_target_paths`
    resolves against — the global source directory for `GLOBAL_PRESET`, the
    project for `PROJECT_PRESET`. Global scope uses `output` only where a slice
    is staged for a merge step outside loadout; project scope uses it for
    everything, and sets no destinations at all.

    `source_slice` names the slice supplying this one's own content.

    `owned_key` makes this slice a **contributor**: its renderer produces the
    value of that key and the loop assigns it, rather than transforming the
    whole document. Settings is the residual every file starts from, so it is
    never a `source_slice` — spec 1 §3's ownership map, made executable.

    `preserve` names foreign top-level keys this destination's other owner
    maintains. It is preset-level so a harness-specific runtime key does not
    have to be rediscovered and restated in every manifest.

    `preserve_foreign` is project scope's residual: the existing file becomes the
    renderer's base. It is **not** a spelling of `PermissionTarget.preserve`, and
    merging the two reorders keys:

    | | `preserve` | `preserve_foreign` |
    |---|---|---|
    | input | key names from the manifest | the whole existing file |
    | when | re-read after render, appended last | handed in as the base, keys keep position |
    | guard | errors if a named key is generated | none |

    `takes_settings` says this slice's renderer writes its keys *into* a residual
    document, so a manifest's `settings` fragment is its base. Declared rather than
    inferred from the destination's filename: the renderer's shape decides it, and
    a slice that cannot use one has to say so loudly instead of dropping it.
    """

    renderer: str | None = None
    destination: str | None = None
    output: str | None = None
    source_slice: str | None = None
    owned_key: str | None = None
    preserve: tuple[str, ...] = ()
    preserve_foreign: bool = False
    takes_settings: bool = False


# Slices whose directory is the declaration: one named item per entry, no value to set.
DIRECTORY_SLICES = ("skills", "agents")
# Factory calls its subagents droids, and keeps them in a folder of that name.
DROID_AGENTS_DIRECTORY = "droids"
ANTIGRAVITY_CONFIG = "~/.gemini/config"
ANTIGRAVITY_SETTINGS = "~/.gemini/antigravity-cli/settings.json"
ANTIGRAVITY_TRUST = "trustedWorkspaces"
SHARED_PROJECT_SKILLS = ".agents/skills"
# The harnesses that read the cross-harness `.agents/skills` folder, at both scopes.
SHARED_SKILL_READERS = ("antigravity", "codex", "cursor", "devin", "opencode", "pi")
DISPLAY_NAMES = {
    "antigravity": "Antigravity",
    "claude": "Claude",
    "codex": "Codex",
    "cursor": "Cursor",
    "devin": "Devin",
    "droid": "Droid",
    "opencode": "OpenCode",
    "pi": "Pi",
}
# What each harness reads of what loadout writes for Claude, through its own import: Cursor's
# third-party imports, Devin's claude import and OpenCode's scan of Claude's skills folders.
CLAUDE_IMPORTS: dict[str, frozenset[str]] = {
    "cursor": frozenset({"skills", "agents", "hooks", "instructions"}),
    "devin": frozenset({"skills", "hooks", "mcp"}),
    "opencode": frozenset({"skills"}),
}

# Destinations carry each harness's config-directory variable rather than a
# literal path. The variables differ in name and in kind, and two of OpenCode's
# look right and are not — see docs/reference/overview.md, which records how each
# was verified. Keeping them here means a manifest never spells one out.
GLOBAL_PRESET: dict[str, dict[str, SliceOutput]] = {
    "antigravity": {
        "skills": SliceOutput(destination=f"{ANTIGRAVITY_CONFIG}/skills"),
        "agents": SliceOutput(destination=f"{ANTIGRAVITY_CONFIG}/agents"),
        "instructions": SliceOutput(destination=f"{ANTIGRAVITY_CONFIG}/AGENTS.md"),
        "module-config": SliceOutput(destination=ANTIGRAVITY_CONFIG),
        "permissions": SliceOutput(renderer="antigravity", destination=ANTIGRAVITY_SETTINGS),
        "settings": SliceOutput(
            renderer="antigravity-settings",
            destination=ANTIGRAVITY_SETTINGS,
            takes_settings=True,
            preserve=(ANTIGRAVITY_TRUST,),
        ),
        "hooks": SliceOutput(
            renderer="antigravity-hooks",
            destination=f"{ANTIGRAVITY_CONFIG}/hooks.json",
            source_slice="hooks",
        ),
        "mcp": SliceOutput(
            renderer="antigravity-servers", destination=f"{ANTIGRAVITY_CONFIG}/mcp_config.json"
        ),
    },
    "claude": {
        "skills": SliceOutput(destination="${CLAUDE_CONFIG_DIR:-~/.claude}/skills"),
        "agents": SliceOutput(destination="${CLAUDE_CONFIG_DIR:-~/.claude}/agents"),
        # A root, not a file — see the pi entry below. Claude's case is hook
        # scripts: the hooks slice registers a command by path, and this puts the
        # script at that path. Two slices, one for the declaration and one for the
        # file it names.
        "module-config": SliceOutput(destination="${CLAUDE_CONFIG_DIR:-~/.claude}"),
        "instructions": SliceOutput(destination="${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md"),
        "permissions": SliceOutput(
            renderer="claude",
            destination="${CLAUDE_CONFIG_DIR:-~/.claude}/settings.json",
            takes_settings=True,
        ),
        "mcp-permissions": SliceOutput(
            renderer="claude-mcp-permissions",
            destination="${CLAUDE_CONFIG_DIR:-~/.claude}/mcp-permissions.json",
        ),
        # Shares settings.json with permissions and the settings residual, so it
        # contributes one key rather than transforming the document.
        "hooks": SliceOutput(
            renderer="claude-hooks",
            destination="${CLAUDE_CONFIG_DIR:-~/.claude}/settings.json",
            takes_settings=True,
            source_slice="hooks",
            owned_key="hooks",
        ),
        # The fourth slice landing in settings.json. Enablement only: the
        # marketplace a plugin comes from is registered in
        # ~/.claude/plugins/known_marketplaces.json, which carries `lastUpdated`
        # and `installLocation`, so ADR 0008 forbids rendering it. loadout
        # reports it instead — `plugins.unregistered_marketplaces`.
        "plugins": SliceOutput(
            renderer="claude-plugins",
            destination="${CLAUDE_CONFIG_DIR:-~/.claude}/settings.json",
            takes_settings=True,
            source_slice="plugins",
            owned_key="enabledPlugins",
        ),
        # Owns one key of a file the harness keeps ~100 others in. Staged for
        # `claude mcp add-json` until 2026-09-04, which could add a server but
        # never update or remove one; apply_json closes that. The owned set is
        # static, so no record is needed — unlike Codex, whose key names are the
        # user's. See docs/tech/servers.md.
        "mcp": SliceOutput(
            renderer="claude-servers",
            destination="${CLAUDE_CONFIG_DIR:-~}/.claude.json",
        ),
    },
    "codex": {
        "skills": SliceOutput(destination="${CODEX_HOME:-~/.codex}/skills"),
        "agents": SliceOutput(destination="${CODEX_HOME:-~/.codex}/agents"),
        "instructions": SliceOutput(destination="${CODEX_HOME:-~/.codex}/AGENTS.md"),
        "permissions": SliceOutput(
            renderer="codex",
            destination="${CODEX_HOME:-~/.codex}/rules/permissions.rules",
        ),
        # Codex is the one harness whose hooks have a file of their own, so this
        # lands without agent-first rendering. Claude's `hooks` key shares
        # settings.json with permissions and settings, which needs two slices to
        # compose into one document — spec 1 §3, not yet built.
        # `hooks` is the only key loadout writes here, so the residual is empty.
        # That is a claim about what loadout writes, not about the file: a
        # hand-made hooks.json may carry keys neither of us anticipated — Cursor's
        # equivalent has a `version` — and this drops them. `preserve` is the
        # mechanism if one is ever identified; none is, so none is named.
        "hooks": SliceOutput(
            renderer="codex-hooks",
            destination="${CODEX_HOME:-~/.codex}/hooks.json",
            source_slice="hooks",
            owned_key="hooks",
        ),
        # Definitions and approval policy land in the same `[mcp_servers.<name>]`
        # table, so one renderer emits both: two slices would declare the table
        # twice and Codex would refuse to parse its own config.
        "mcp": SliceOutput(
            renderer="codex-config",
            destination="${CODEX_HOME:-~/.codex}/config.toml",
        ),
        # Opt-in, not automatic: it strips every key it manages, so a machine that
        # never asked for it must never have its hand-maintained settings touched.
        # Ownership here is derived from the fragment — the key names are the
        # user's, not a set loadout could know — so it carries an owned-key record
        # beside its fragment. See `_attach_records`.
        "defaults": SliceOutput(
            renderer="codex-settings",
            destination="${CODEX_HOME:-~/.codex}/config.toml",
            source_slice="defaults",
        ),
        # The same destination, disjoint keys. config.toml also holds
        # `[projects.…]` Codex writes itself and a block another tool manages, so
        # loadout declares what it owns and strips only that (ADR 0017) rather
        # than rewriting the file from a base it could not hold.
        "plugins": SliceOutput(
            renderer="codex-plugins",
            destination="${CODEX_HOME:-~/.codex}/config.toml",
            source_slice="plugins",
        ),
    },
    "cursor": {
        # Only cli-config.json follows CURSOR_CONFIG_DIR. The 2026.11.05 bundle joins
        # mcp.json, hooks.json and the skills and agents folders onto the home
        # directory itself, so a relocated Cursor still reads them from ~/.cursor —
        # see docs/reference/cursor.md#destinations.
        "skills": SliceOutput(destination="~/.cursor/skills"),
        "agents": SliceOutput(destination="~/.cursor/agents"),
        # Cursor has no config-directory instructions file. Its rules loader reads
        # `.cursor/rules/` in every ancestor of the workspace, so a rule in the home
        # folder applies to every workspace beneath it.
        "instructions": SliceOutput(destination="~/.cursor/rules/loadout.mdc"),
        # A root for hook scripts: user hooks run from ~/.cursor/.
        "module-config": SliceOutput(destination="~/.cursor"),
        # A file the CLI rewrites with its own defaults and state on every start, so
        # loadout owns `permissions` and the leaves a settings fragment names, and
        # nothing else.
        "permissions": SliceOutput(
            renderer="cursor",
            destination="${CURSOR_CONFIG_DIR:-~/.cursor}/cli-config.json",
            takes_settings=True,
        ),
        "hooks": SliceOutput(
            renderer="cursor-hooks", destination="~/.cursor/hooks.json", source_slice="hooks"
        ),
        "mcp": SliceOutput(renderer="cursor-servers", destination="~/.cursor/mcp.json"),
    },
    "devin": {
        "skills": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/devin/skills"),
        "agents": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/devin/agents"),
        "module-config": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/devin"),
        "instructions": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/devin/AGENTS.md"),
        # A file the CLI writes its own state into, so loadout owns `permissions`, the
        # leaves a settings fragment names and, from the hooks slice, `hooks`.
        "permissions": SliceOutput(
            renderer="devin",
            destination="${XDG_CONFIG_HOME:-~/.config}/devin/config.json",
            takes_settings=True,
        ),
        # Devin reads global hooks only from this key; a hooks.v1.json beside it is
        # project-only.
        "hooks": SliceOutput(
            renderer="devin-hooks",
            destination="${XDG_CONFIG_HOME:-~/.config}/devin/config.json",
            source_slice="hooks",
        ),
        "mcp": SliceOutput(
            renderer="devin-servers",
            destination="${XDG_CONFIG_HOME:-~/.config}/devin/mcp_config.json",
        ),
    },
    "droid": {
        "skills": SliceOutput(destination="${FACTORY_HOME_OVERRIDE:-~}/.factory/skills"),
        "agents": SliceOutput(
            destination=f"${{FACTORY_HOME_OVERRIDE:-~}}/.factory/{DROID_AGENTS_DIRECTORY}"
        ),
        "module-config": SliceOutput(destination="${FACTORY_HOME_OVERRIDE:-~}/.factory"),
        "instructions": SliceOutput(destination="${FACTORY_HOME_OVERRIDE:-~}/.factory/AGENTS.md"),
        "permissions": SliceOutput(
            renderer="droid",
            destination="${FACTORY_HOME_OVERRIDE:-~}/.factory/settings.json",
            takes_settings=True,
            # Droid records per-repository trust decisions here, including
            # timestamps it advances itself. That is runtime state, not a
            # versioned setting, so carry it from the live destination.
            preserve=("trustedFolders",),
        ),
        "hooks": SliceOutput(
            renderer="droid-hooks",
            destination="${FACTORY_HOME_OVERRIDE:-~}/.factory/hooks.json",
            source_slice="hooks",
        ),
        "plugins": SliceOutput(
            renderer="droid-plugins",
            destination="${FACTORY_HOME_OVERRIDE:-~}/.factory/settings.json",
            takes_settings=True,
            source_slice="plugins",
        ),
        "mcp": SliceOutput(
            renderer="droid-servers",
            destination="${FACTORY_HOME_OVERRIDE:-~}/.factory/mcp.json",
        ),
    },
    "opencode": {
        "skills": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/opencode/skills"),
        "agents": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/opencode/agents"),
        # A root, as for claude and pi. Here it carries plugin `.ts` files: a
        # plugin is on because its file is in `plugins/`, so there is no
        # enablement list and the plugins slice has nothing to render — the file
        # itself is the content, and content is this slice's job.
        "module-config": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/opencode"),
        # A document at a path, exactly like the other three — *not* the
        # `instructions` key in opencode.json, which is a separate feature for
        # including rule files someone else already wrote (globs and remote URLs
        # among them). Upstream calls this one "global rules … applied across all
        # opencode sessions".
        #
        # Until this existed OpenCode fell back to `~/.claude/CLAUDE.md`, which
        # loadout also writes — so it was reading Claude's document, with Claude's
        # fragments in it, and nothing looked broken.
        "instructions": SliceOutput(destination="${XDG_CONFIG_HOME:-~/.config}/opencode/AGENTS.md"),
        "permissions": SliceOutput(
            renderer="opencode",
            destination="${XDG_CONFIG_HOME:-~/.config}/opencode/opencode.json",
            takes_settings=True,
        ),
        # No hooks *file* — OpenCode registers hooks in code, so loadout
        # generates the code. The file is a plugin, auto-discovered from
        # `plugins/`, and it owns itself: nothing composes into a JS module.
        "hooks": SliceOutput(
            renderer="opencode-hooks",
            destination=("${XDG_CONFIG_HOME:-~/.config}/opencode/plugins/loadout-hooks.js"),
            source_slice="hooks",
        ),
        # Same renderer as project scope's `mcp`, one key of a document
        # `permission` also owns.
        "mcp": SliceOutput(
            renderer="opencode-servers",
            destination="${XDG_CONFIG_HOME:-~/.config}/opencode/opencode.json",
            takes_settings=True,
            owned_key="mcp",
        ),
    },
    "pi": {
        "skills": SliceOutput(destination="${PI_CODING_AGENT_DIR:-~/.pi/agent}/skills"),
        "agents": SliceOutput(destination="${PI_CODING_AGENT_DIR:-~/.pi/agent}/agents"),
        # The destination is a *root*, not a file: each path under
        # <source>/module-config/pi/ lands beneath it as authored. Pi fixes the
        # directory and never the filename, and a module's directory need not
        # even match its package — pi-subagents reads extensions/subagent/ — so
        # there is nothing here to derive a filename from.
        "module-config": SliceOutput(destination="${PI_CODING_AGENT_DIR:-~/.pi/agent}"),
        "instructions": SliceOutput(destination="${PI_CODING_AGENT_DIR:-~/.pi/agent}/AGENTS.md"),
        "permissions": SliceOutput(
            renderer="pi",
            destination=(
                "${PI_CODING_AGENT_DIR:-~/.pi/agent}/extensions/pi-permission-system/config.json"
            ),
        ),
        # Pi's extension directory, the same one the permission system lives in.
        # A single `.ts` file is Pi's documented simplest extension shape, and
        # jiti loads it without a build step.
        "hooks": SliceOutput(
            renderer="pi-hooks",
            destination="${PI_CODING_AGENT_DIR:-~/.pi/agent}/extensions/loadout-hooks.ts",
            source_slice="hooks",
        ),
        # Pi has no marketplace concept: a package names its own source and
        # enablement is installation. So this is the one harness where the
        # portable reference's `source` is what gets rendered.
        "plugins": SliceOutput(
            renderer="pi-plugins",
            destination="${PI_CODING_AGENT_DIR:-~/.pi/agent}/settings.json",
            takes_settings=True,
            source_slice="plugins",
            owned_key="packages",
            preserve=("lastChangelogVersion",),
        ),
        # The file Pi's built-in MCP reads, written whole. `/mcp` saves enable and
        # exposure changes into it, which is drift.
        "mcp": SliceOutput(
            renderer="pi-servers", destination="${PI_CODING_AGENT_DIR:-~/.pi/agent}/mcp.json"
        ),
    },
}

# The keys a harness saves when its model or effort is changed in a session, by the
# global renderer of the file it saves them into. `[sync] model_changes` decides what
# sync does with a change to them (ADR 0060). Droid's autonomy level beside them is
# permission-shaped, so it is not one of them.
_CLAUDE_MODEL_KEYS = ("model", "modelSettings")
_DROID_MODEL_KEYS = (
    "sessionDefaultSettings.model",
    "sessionDefaultSettings.reasoningEffort",
    "sessionDefaultSettings.specModeModel",
    "sessionDefaultSettings.specModeReasoningEffort",
)
# Every slice that writes the file with its settings fragment, so the keys are covered with
# `permissions = false` too.
MODEL_KEYS: dict[str, tuple[str, ...]] = {
    "antigravity-settings": ("model",),
    "claude": _CLAUDE_MODEL_KEYS,
    "claude-hooks": _CLAUDE_MODEL_KEYS,
    "claude-plugins": _CLAUDE_MODEL_KEYS,
    "codex-settings": ("model", "model_reasoning_effort"),
    "cursor": ("selectedModel", "model", "modelParameters", "hasChangedDefaultModel"),
    "devin": ("agent.model",),
    "droid": _DROID_MODEL_KEYS,
    "droid-plugins": _DROID_MODEL_KEYS,
    "pi-plugins": ("defaultProvider", "defaultModel", "defaultThinkingLevel"),
}
MODEL_HARNESSES = frozenset(
    harness
    for harness, slices in GLOBAL_PRESET.items()
    if any(spec.renderer in MODEL_KEYS for spec in slices.values())
)


# Cursor has no plugins slice: plugins are installed by the app, with no enablement
# key in a file. Devin has none either: a user's plugins are kept in their Devin
# account.

# A config-directory variable whose own default depends on another variable. Unset,
# CURSOR_CONFIG_DIR falls back to $XDG_CONFIG_HOME/cursor when that is set, on every
# platform, and only then to ~/.cursor.
DERIVED_DEFAULTS = {"CURSOR_CONFIG_DIR": ("XDG_CONFIG_HOME", "cursor")}

# OpenCode has no plugins slice, and that is a finding rather than an omission: a
# plugin is on there because a file exists in `~/.config/opencode/plugins/`, and
# its dependencies live in an npm manifest `npm`/`bun` owns. There is no
# enablement list to render, so naming `plugins` under `[opencode]` is an error
# listing what that agent does offer.

KNOWN_HARNESSES = frozenset(GLOBAL_PRESET)
