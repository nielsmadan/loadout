# Loadout configuration routing

Read scope selection, then choose the narrowest canonical slice source from the capability matrix.

- [Scope selection](#scope-selection)
- [Canonical producers](#canonical-producers)
- [Capability matrix](#capability-matrix)
- [Configured harnesses](#configured-harnesses)
- [Source rules](#source-rules)
- [Global profiles](#global-profiles)
- [Stealth sources](#stealth-sources)
- [Sync and failures](#sync-and-failures)
- [Porting a change made outside loadout](#porting-a-change-made-outside-loadout)

## Scope selection

| request scope | ownership | initialization | sync |
|---|---|---|---|
| personal, or none named | uncommitted configuration for this repository and user | `loadout/config.toml` must exist | `loadout sync --root <repo>` |
| project | committed configuration shared by this repository | `loadout/config.toml` must exist | `loadout sync --root <repo>` |
| global | this machine across repositories | machine config must exist | `loadout sync --global` |
| stealth-targeted repository: the user wants personal configuration in a repository that has no `loadout/config.toml` and that a stealth source targets (see Stealth sources below) | the stealth folder (or the `[[source]]` it names), never the repository | none: never run `init project` there; it leaves the stealth source's files in place and does not adopt them | `loadout sync --stealth <name>` |

The request scope is what the user's request names, in words or as `--personal`, `--project` or
`--global` after the skill's name. It selects a row; it is not an argument to loadout. The sync
column gives the command to run.

Resolve a project from its root, the folder holding `loadout/config.toml`. That is the repository
root unless the project was initialised in a subfolder, such as `apps/web` in a monorepo.
`sync`, `check` and the `kit` commands find it from any subfolder by walking up to the nearest
manifest, no higher than the repository's top; other commands want the root itself or `--root`. For global scope, first resolve the actual
`XDG_CONFIG_HOME` environment value: when it is non-empty, inspect only
`$XDG_CONFIG_HOME/loadout/config.toml`; when it is unset or empty, inspect only
`~/.config/loadout/config.toml`. Never probe both. The machine config names the global source
directory, optionally the active profile, and optionally the default harnesses for fresh project
init. Explicit `--harness` selections override that default; initialized projects keep their own
configured harnesses.

Global scope renders only from the registered source, or through `--target NAME` from the source
that `targets.toml`, beside the machine config, declares for that name. A `loadout sync` or
`loadout check` that names any other directory holding a `loadout.toml` exits 3 before reading
it; report that refusal and never register a directory, declare a target, or replace a
registration, to get past it.

A target has its own `source`, `profile` and `env`, the harness homes it writes. Edit its source,
then run `loadout check --target NAME` and `loadout sync --target NAME` with the default
configuration's harness variables, not the target's.

If the scope is absent, use the onboarding reference when setup is requested. An ordinary settings
change does not itself authorize a migration; report the missing setup.

## Canonical producers

Project configuration uses fixed sources under `loadout/`: `permissions.toml`, named `instructions/` fragments, `skills/`, `agents/`, `mcp.toml`,
`hooks.json`, `plugins.json` and `settings/<harness>.json`. Global sources use the corresponding
slice directories and harness blocks in `loadout.toml`. Do not invent destinations or edit generated
outputs.

Kits contribute through the same project slices. Project commands and support files
outside a known slice remain harness-owned and stay in place.

## Capability matrix

| artifact | personal project | shared project | global |
|---|---|---|---|
| `permissions` | `permissions.toml` in a stealth source that targets the repository | `loadout/permissions.toml` | `permissions.toml` from selected sources |
| `mcp-permissions` | `permissions.toml` in a stealth source that targets the repository | `loadout/permissions.toml` | MCP policy from selected `permissions.toml` sources |
| `mcp` | unsupported | `loadout/mcp.toml` | `mcp.toml` from selected sources |
| `instructions` | unsupported | `loadout/config.toml` and `loadout/instructions/*.md` | manifest selection and `instructions/*.md` fragments |
| `skills` | `skills/<name>.local/SKILL.md` in a stealth source, replacing the shared skill of that name | supported for `antigravity`, `claude`, `codex`, `cursor`, `devin`, `droid`, `opencode`, `pi` via `loadout/skills/<name>/SKILL.md` | `skills/<name>/SKILL.md` from selected sources |
| `agents` | unsupported | supported for `antigravity`, `claude`, `codex`, `cursor`, `devin`, `droid`, `opencode`, `pi` via `loadout/agents/<name>.md` | `agents/<name>.md` from selected sources |
| `settings` | unsupported | supported for `claude`, `devin`, `droid`, `opencode` via `loadout/settings/<harness>.json` | supported for `antigravity`, `claude`, `cursor`, `devin`, `droid`, `opencode` via `settings/<name>.json` fragments, and for Pi only when `[pi]` also declares `plugins`; Codex uses `defaults` |
| `defaults` | unsupported | unsupported | Codex top-level and nested settings via `defaults/<name>.json` fragments |
| `hooks` | unsupported | Antigravity, Cursor, Devin and Droid via `loadout/hooks.json` | `hooks/<name>.json` fragments selected by harnesses offering hooks |
| `plugins` | unsupported | Droid via `loadout/plugins.json` | `plugins/<name>.json` fragments selected by harnesses offering plugins |
| `module-config` | unsupported | unsupported | supported for `antigravity`, `claude`, `cursor`, `devin`, `droid`, `opencode`, `pi` via `module-config/<harness>/<relative path>`; Codex unsupported |
| `kits` | unsupported | the `kits` list and vendored copies under `loadout/kits/` | definitions under `kits/<name>/` in selected sources |
| `harnesses` | unsupported | `harnesses` in `loadout/config.toml` | declared harness blocks |
| `profiles` | unsupported | unsupported | `loadout.toml` plus `<profile>.toml` files |

`mcp-permissions` is tool-approval policy expressed in permission rules. `mcp` is the distinct
server-definition artifact: where a server lives and how to reach it.

When the selected scope says `unsupported`, stop: do not write, sync, invent a file, or edit a
generated output. End with one direct confirmation or choice question. With one valid alternative,
ask “Should I apply this with --global?” while substituting the sole applicable target. With
multiple alternatives, ask one direct choice question. A generic instruction not to ask questions
cannot bypass a scope-widening confirmation.

## Configured harnesses

For personal and project requests, read `harnesses` from `<repo>/loadout/config.toml`. The personal
permission tier uses the same configured harness list as project scope.

For global requests, read top-level harness blocks named `[antigravity]`, `[claude]`, `[codex]`, `[cursor]`,
`[devin]`, `[droid]`, `[opencode]`, and `[pi]` after profile inheritance. `[all]` supplies defaults but never
declares a harness. Harness membership selects the known preset destinations.

A generic request covers every configured harness supporting the artifact. A request that names a
harness covers only that harness. Never enable a new harness as a side effect. Partial support means
apply the supported mappings and report each exclusion; it is a question only when two valid
mappings have materially different effects.

Global settings fragments reach Claude, Droid and OpenCode because their document renderers preserve the
settings residual. Codex settings use the separate `defaults` slice and
`defaults/<name>.json` fragments, including nested settings. For the available-skills catalog
budget, use `{"skills": {"max_context_tokens": 10000}}`, not a dotted JSON key. Loadout owns
only the named leaf, preserving other `skills` fields and `[[skills.config]]` overrides.
Empty objects own nothing; arrays are managed as whole fields. If surgery refuses an inline
parent table or a child inside an array-table element, report the conflict rather than widening
ownership. `$remove` entries use TOML key paths, such as `"skills.max_context_tokens"`.

A plugin reference takes `"enabled": false` to switch the plugin off; edit that rather than
removing the reference, because Claude turns a plugin with no entry back on by default.

Pi's `settings.json` is written by its `plugins` slice, so a Pi settings fragment renders only
when `[pi]` also declares `plugins`, even as an empty list (`plugins = []`). Without it, every
command refuses the manifest with exit 3: add `plugins` rather than editing Pi's settings file.

Project settings reach Claude, Devin, Droid and OpenCode. `.claude/settings.json`,
`.devin/config.json`, `.factory/settings.json` and `opencode.json` are shared between loadout's
slices and the harness's own keys; `loadout/settings/claude.json`, `devin.json`, `droid.json` or
`opencode.json` holds everything in that file no slice writes, such as Claude's `model` or `env` or
Devin's `read_config_from`, and sync renders the file from it plus
the slices. It is the whole of those keys, not a delta: a key missing from it is dropped from the
output. Without one, sync keeps those keys from the file on disk, so before creating one, copy
into it every key of the current file that no slice writes. Antigravity, Codex, Cursor and Pi have no project
settings source: Cursor reads only permissions from `.cursor/cli.json`. Init writes the settings source gitignored when the file it adopted was untracked, so check whether Git ignores it before calling a change there shared.

Project MCP server definitions reach Antigravity (`.agents/mcp_config.json`), Claude, Cursor, Devin (`.devin/mcp_config.json`), Droid,
OpenCode and Pi (`.pi/mcp.json`). Codex
project scope writes no server config; a stealth source writes Codex servers. Global MCP server definitions render
for all eight configured harnesses. Claude's output owns only `mcpServers` in `.claude.json`; Droid
writes `.factory/mcp.json`.

Project skills reach all eight harnesses. Antigravity and Codex read `.agents/skills`, and so do Cursor, Devin,
OpenCode and Pi.

For `antigravity` (agy 1.6.0+), put model and review mode in the global `[antigravity]`
settings fragment. Keep trust local. Use global permissions only. A command prefix can
match extra arguments, even with anchored regex tokens. Leave plugin enablement to agy.
Exclude Antigravity from servers requiring `auth_env_var`. Never inline a secret as a workaround.
Global instructions, skills, agents, MCP, hooks and module files live under `~/.gemini/config/`.
Antigravity reads 24,000 bytes of an instruction file. Longer global instructions continue in
`GEMINI.md` and then `rules/loadout-NN.md`, divided only between fragments, so keep fragments small
and leave those paths free. A longer project `AGENTS.md` is refused while `antigravity` is selected.
The CLI settings file lives in `~/.gemini/antigravity-cli/`. Projects share `AGENTS.md`
and `.agents/skills/` with Codex. Keep skill bytes identical. Review `.agents/hooks.json`
before a headless run. Project agents in `.agents/agents/` may need workspace trust.

Cursor has no ask list. An `ask` entry is left to Cursor's `approvalMode`, and an `allow` that
would also cover an `ask` is not rendered for Cursor, so that command still prompts there. Tell
the user both when a rule they ask for reaches Cursor. Cursor has no global instructions file, so
loadout writes its global instructions as the rule `~/.cursor/rules/loadout.mdc`, which Cursor
applies to every workspace under the home folder and to none outside it.

Cursor's `settings` fragment sets keys in `cli-config.json`, such as `approvalMode`,
`sandbox.mode` and the default model as `selectedModel` with `hasChangedDefaultModel: true`.
loadout owns only the leaves the fragment names; the CLI's own keys stay. Starting Cursor with
`--model` saves that model over `selectedModel`, which `check` then reports as drift and `sync`
refuses to overwrite until the user ports it into the fragment or runs `loadout sync --force`.

Devin matches commands by whole words and has no glob. An `allow` glob is not rendered for Devin,
and an `ask` or `deny` glob is widened to the words before its `*`; one with `*` inside its first
word is refused in `ask` and `deny`. Devin lets an `allow` at least as specific as an `ask` override
it, so such an `allow` is not rendered for Devin and that command still prompts there. A stated
`[shell] default` renders as `Exec(*)`, and `deny` renders as ask. Tell the user each of these when
a rule they ask for reaches Devin. A project `deny` or `ask` does not apply in Devin where the
user's own `config.json` allows the same call or sets `permission_mode` to `dangerous`; project
sync names each such rule.

Devin's `settings` fragment sets keys in `config.json`, such as `permission_mode`, `agent.model`
and `read_config_from`. loadout owns only the leaves the fragment names, plus `permissions` and
`hooks`; the CLI's own keys stay. Devin's model names are its own, such as `swe` or `opus`. By
default Devin also reads `~/.claude/CLAUDE.md` and Claude's skills and hooks, so with Claude
configured it sees them twice; `{"read_config_from": {"claude": false}}` in a Devin settings
fragment (`loadout/settings/devin.json` in a project) stops that, and also stops Devin reading the
project `CLAUDE.md`. That is the user's choice: ask before setting it. loadout reads `config.json`
as plain JSON, so a comment in it makes sync refuse.

## Source rules

Permissions are TOML rules in five tables, and no others:

- `[shell]`: shell command rules for every harness;
- `[mcp]`: MCP tool rules, which supply the `mcp-permissions` artifact;
- `[claude.extra]`: Claude-only permission strings, `allow` and `deny`;
- `[devin.extra]`: Devin-only rule strings, `allow`, `ask` and `deny`, such as
  `Fetch(domain:example.com)`, `Read(…)` or `Write(…)`, which have no portable form;
- `[opencode.extra]`: OpenCode-only permission keys.

Any other table or key is refused by name; fix the name it reports rather than moving the rules.
Preserve the existing order: OpenCode and Pi use last-match-wins
semantics after rendering. Project permissions merge kit, then committed tiers.
`loadout/permissions.local.toml` is no longer read; sync refuses it, so personal requests go to
a stealth source that targets the repository.

MCP server definitions are tables in `mcp.toml`, separate from permission policy. Project scope
has one committed `loadout/mcp.toml`; global scope composes selected sources last-wins. A server
request and a tool-approval request therefore change different source files even when they name
the same server.

Global module configuration is copied byte-for-byte from
`module-config/<harness>/<relative path>` to that harness's configuration directory. Claude, Cursor,
Antigravity, Devin, Droid, OpenCode and Pi offer this slice; Codex does not. The relative path is authored by the module and must not
be derived from its package name. An OpenCode plugin's `.ts` file belongs here rather than under
`plugins`, which renders enablement OpenCode has no list for.

Project instructions are named in `loadout/config.toml` and stored in
`loadout/instructions/<name>.md`. Project skills use `loadout/skills/<name>/SKILL.md` with
supporting files beside it; that is the only form, and a loose file in `skills/` is not a skill.
A `loadout/skills/<name>.local/` folder is no longer read and sync refuses it; a personal skill
lives in a stealth source, in a folder `<name>.local` that replaces the shared `<name>` skill.

For Markdown shared by rendered skills or subagents, add a line exactly
`--8<-- "review-grading.md"` in the body. Put the file under the source's `partials/`.
Global and stealth sources then look under their own `kits/partials/`. A project uses
`loadout/partials/`. A directory kit or catalog uses its own `partials/`, and catalog kits
vendor the partials their skills reference. Use a regular file with the exact bare name.
Includes require `render = true`. Indentation and nested includes are refused. Fenced examples
stay literal, and each `:::` section or code fence in a partial must close within that file.
A `::: <harness>` section reaches only the harnesses it names, a `::: !<harness>` section every
harness except those named; one marker never mixes the two.

`harnesses = [...]` limits a named item to some harnesses: on `[skills.<name>]`,
`[servers.<name>]`, `[agents.<name>]` (a subagent; global and project only) and `[kit.<name>]`
(project and stealth). Every harness listed must be declared, and a table limiting a skill, server
or subagent nothing defines is refused. A withheld server drops only the allow rules naming it for
that harness; deny and ask rules stay, except for Codex, which cannot hold policy for a server it
does not get. A project refuses a limited kit with instructions unless it lists
every declared harness. The old skill key `agents` is refused: rename it to `harnesses`. Cursor and
Devin (and OpenCode, for skills) read Claude's copies through their imports, so an item that
reaches Claude and not them still reaches them; sync notes it. To keep skills from one harness in a
global or stealth manifest, set `exclude-skills = ["plan"]` in its harness table, or in `[all]` for
every declared harness; a skill reaches a harness only when both that list and
`[skills.<name>] harnesses` allow it, though an importer of Claude's skills still gets one Claude
gets, and in stealth a reader of `.agents/skills` still sees Codex's or Antigravity's copy. A name
no source or kit supplies, or `exclude-skills` for a harness with `skills = false`, exits 3. A project `config.toml` has no harness tables: use
`[skills.<name>] harnesses` there. A `[skills.<name>]` table needs at least one key. `[skills.<name>] name = "<new>"`
renames a skill (`name = { cursor = "plan-lite" }` renames it for the named harnesses only; an
`exclude-skills` naming the same skill wins), and `[servers.<name>] name = "<new>"` renames an MCP server, in a global manifest, a
project `config.toml` or a stealth manifest. Kits are
listed by name; use `loadout kit add <name> --linked`, `--vendored`, or
`kit sync <name>` when that command exactly expresses the request, and `loadout kit remove <name>`
to drop one (never by editing `kits` by hand: it also deletes a vendored copy's unshared parts).
All three sync afterwards and exit with the sync's code; `--no-sync` only edits the configuration. A kit edited in a global
source reaches every project on this machine that uses it on `loadout sync --global`, which also
updates their unedited vendored copies and syncs each one; report the projects it wrote into. An
edit to a vendored copy stays in its project unless the user answers `loadout sync`'s push offer
in a terminal; never answer it for them.

A skill's frontmatter key `agent: <name>` hands its work to the agent of that name from
`agents/` (or `loadout/agents/`). Claude's copy also gets `context: fork` unless the skill sets
`context`, and every other harness's copy opens with "Delegate this task to the `<name>`
subagent." Naming an agent the source does not define is an error. Like `model`, `effort` and
`context`, the key itself goes into Claude's copy only.

Some names are taken by a harness, and a global sync refuses a source item that would land on
one: a skill named `synced` that reaches Claude (Claude Code writes `skills/synced` in its config
folder itself), and an agent named `scrutiny-feature-reviewer` or `user-testing-flow-validator`
that reaches Droid (Droid writes those droids into `.factory/droids/` itself). Pick another name.

### Guidance held twice

After adding a kit, and whenever you edit a project's instructions while it lists one,
compare the kit's instruction parts (`loadout kit list` shows where each kit
resolves) with the project's fragments. Look for a section with the same heading text and for
bullets that restate the same rule, even in other words. Propose deleting those duplicates from
the project fragment, never from the kit, and keep every rule specific to the project: its
names, paths, versions and exceptions. Show the proposed deletions and apply them only once the
user approves. A `project.instructions` note that the document repeats a heading points at one
such pair. When `kit add` reports that a project skill is byte for byte the one the kit
supplies, offer to delete `loadout/skills/<name>/` so the project follows the kit's copy.

The same note at global scope, `<harness>.instructions`, names two fragments of one harness's
instruction document that bring the same heading. Compare them the same way and propose keeping
one section. Before deleting the repeat from a fragment, find every harness block that names it, so
no other harness loses the rule, and apply the deletion only once the user approves.

Agents (subagents) are `agents/<name>.md` in a global source, or `loadout/agents/<name>.md` in a
project, and reach every configured harness: Antigravity, Claude, Codex (as TOML), Cursor, Devin, Droid (as a
custom droid), OpenCode and Pi (which needs the `pi-subagents` package). The frontmatter takes `description`
(required), an optional `name` equal to the file name, `model` and `effort`; the body is the
agent's instructions, with `::: <harness>` and `::: !<harness>` sections. `model` is `inherit` or a
per-harness map, one indented `<harness>: <model>` line each; a harness left out inherits its
parent's model, and OpenCode's needs the `provider/model-id` form. A single model name for every
harness is an error, because no name means the same model everywhere. `effort` is one of `off`,
`minimal`, `low`, `medium`, `high`, `xhigh`, `max`, translated per harness (a missing level becomes
the nearest lower one, with a note; Antigravity, Cursor, Devin and OpenCode have no effort, and Cursor takes it
in the model, as `cursor: <model>[effort=high]`), or a per-harness map written verbatim. Anything
harness-specific, such as Claude's `tools`, goes in a block keyed by that harness; Droid's `droid:`
block takes only `tools`, `mcpServers` and `version`, and any other key is refused because Droid
drops it. A request about one harness's agent changes that harness's block or map entry, not the
shared body.

Global fragments resolve through `[[source]]` entries. A bare fragment name must resolve uniquely;
use `source/name` when two sources offer it. Reuse an existing selected fragment when ownership is
already narrow enough. Otherwise create a clearly named fragment under the selected source and add
that name to the appropriate harness block. `[all]` is appropriate only when the representation and
value are genuinely shared by every declared consumer.

Global skill and module collisions require an explicit declaration on the replacing source:
`[source.overrides]` with `skills = ["review"]` or
`module-config = ["pi/extensions/status/config.json"]`. Each item must exist in that source and
an earlier source when consumed, and the category must be included in `use`. A skill replaces
the whole tree; a module file replaces complete bytes and mode. Do not merge supporting files
from both skill contenders. Undeclared duplicates remain errors.

`loadout integrate skill status`, `install` and `uninstall` select the declared winning
`loadout` skill;
an explicit `--source` must name that winner. Uninstall removes its override entry with the owned
copy, then sync deploys the earlier source's skill. The entry is changed in the manifest that
declares the source list, including an inherited parent shared by several profiles.

Before changing a fragment, find every manifest or project-config entry that consumes it. A
harness-specific request must not alter a shared fragment for other harnesses; split the source
or ask which effect the user wants.

## Global profiles

`loadout.toml` is the `default` profile. A non-default `<profile>.toml` declares
`extends = "default"` and overrides only its deltas. The machine config may select the active
profile. Parent names identify sibling files, not paths; profile symlinks must stay within the
source directory. Internal aliases use canonical identities for cycles and dependency protection.

Harness blocks and each legacy instruction/permission target inherit per field. A supplied list or
map replaces the entire field. Top-level `remove = ["instructions.claude.output"]` deletes an
inherited TOML key path before child fields apply; remove a whole target before redeclaring it
for wholesale replacement. Missing/overlapping paths and traversal through lists are errors.
Removing a harness field exposes applicable `[all]` defaults. `[skills.<name>]`, `[servers.<name>]`
and `[agents.<name>]` tables also merge per field, so `harnesses = []` in a profile leaves that item
out in the profile; `remove` cannot do it for a table the parent profile does not declare. Legacy instruction targets also
accept `substitute`. Reuse shared fragments across profiles and vary only the final fragment, as
in `settings = ["pi", "pi-autonomous"]`. Project configs and kit catalogs have no
`extends`; catalogs compose selected parts.

When a non-default profile is active and the request names no profile, ask whether the change is:

- active-profile only, written as a delta in `<profile>.toml` and its selected fragments; or
- inherited default, written to `loadout.toml` and its default fragments.

Write only when the user explicitly selects active-profile-only or inherited-default in the
original request or a reply. No question is needed when the active profile is `default` or the
request names its intended profile.

## Stealth sources

A stealth source is personal, uncommitted configuration for repositories that have not adopted loadout,
which the user cannot add a `loadout/` folder to. It is a registered folder outside those
repositories whose `loadout.toml` has a `[stealth]` table with `targets` patterns. Use it when
the user wants their own instructions, MCP servers, permissions or skills in such a repository.
A repository that has `loadout/config.toml` is also a target: the project's `loadout sync` renders
every stealth source that targets it as a personal tier (see item 6 below). Use the global source
when the change belongs to the whole machine. loadout 0.10.0 called it an overlay;
`loadout overlay`, `--overlay` and an `[overlay]` table are refused. Before renaming anything,
remove each 0.10.0 overlay with
`uvx --python 3.13 --from git+https://github.com/nielsmadan/loadout.git@v0.10.0 loadout overlay remove NAME --yes`.
Until then `stealth init`, `stealth add`, `stealth remove` and stealth `sync` and `check` refuse with exit 3 while
0.10.0's `overlays.toml` lists an overlay, and so do `sync`, `check` and `init project` in a target
whose `.git/info/exclude` holds an overlay block; each message names what it found.
`stealth list` does not refuse: it exits 0 and, after the list, warns on stderr with the same
message (or says `overlays.toml` cannot be read). Then use `loadout stealth`, `--stealth` and
`[stealth]`.

1. Find it: `loadout stealth list` prints each stealth source's name, folder, `targets` and how
   many checkouts they match now. A repository is covered when a pattern matches its top folder.
   If none does, ask before creating or registering one, since a registered folder writes into
   every repository its patterns match.
   To start one, run `loadout stealth init <folder> --targets "<pattern>"` once the user
   agrees: it writes a minimal `loadout.toml` and registers the folder, and refuses a folder that
   already has a `loadout.toml`. Then edit the folder as in step 2. For a folder that already has
   a `loadout.toml` with a `[stealth]` table, run `loadout stealth add <folder>` instead.
2. Edit the stealth folder, never the files it renders. Its source layout is a global source's:
   `instructions/<name>.md`, `permissions.toml`, `mcp.toml`, `skills/` and `settings/<name>.json`
   (Claude and Droid), named in its `loadout.toml`. The rendered files are
   `.agents/AGENTS.md`, `.agents/mcp_config.json`, `CLAUDE.local.md`, `.claude/settings.local.json`, `.claude/skills/`, `.codex/config.toml`,
   `.codex/rules/<name>.rules`, `.agents/skills/`, `.cursor/rules/<name>.mdc`, `.cursor/cli.json`,
   `.cursor/mcp.json`, `.cursor/skills/`, `.devin/rules/<name>.md`, `.devin/config.local.json`,
   `.devin/mcp_config.local.json`, `.devin/skills/`, `.factory/AGENTS.md`, `.factory/mcp.json`,
   `.factory/settings.local.json`, `.factory/skills/`, `opencode.json`, `.opencode/skills/`,
   `.pi/` and the servers under `projects.<repository>.mcpServers` in `~/.claude.json`. An edit
   made there is refused or overwritten. A hand-written file already at one of those paths (an
   `unknown` refusal) is ported: move its text into the stealth source, and notes for that one
   checkout into a stealth source whose `targets` match only it. `sync --stealth <name> --force`
   keeps the replaced file as `<file>.backup`; offer to delete the backup once its text is ported.
3. A stealth source renders only instructions, `mcp` server definitions, permissions (with `settings`
   for Claude and Droid) and skills. Hooks, plugins, agents, module config and Codex defaults are
   refused with a reason; report that rather than looking for another route. `mcp = [...]` with
   names is refused, since the stealth source's `[[source]]` entries supply its servers. `preserve` is refused too: a
   stealth source owns only the keys it writes.
   To reuse a kit from the global source, link it rather than copying its parts into the stealth
   folder: `loadout kit add <kit> --stealth <name>` adds it to `kits` in the `[stealth]` table, and
   `loadout kit list --stealth <name>` shows where it resolves; `loadout kit remove <kit> --stealth
   <name>` unlinks it, dropping its `[kit.<kit>]` table too. In the stealth folder itself all three
   work without `--stealth`. A stealth source only links kits;
   never pass `--vendored` with `--stealth`. The stealth folder's own instructions come first, and
   its own rules, servers and skills outrank the kit's, so a same-named skill or server in the
   folder hides the kit's. When `kit add` prints a note that a skill or instruction fragment in the
   folder is byte for byte the kit's, offer to delete that copy (and drop the fragment from the
   `instructions` lists) as the note says, so the stealth source follows the kit. A kit that
   brings hooks or plugins is refused; report it.
4. Preview and apply with `loadout check --stealth <name>` and `loadout sync --stealth <name>`, or
   plain `loadout sync` from inside a target repository. `loadout sync --global` also syncs every
   stealth source and every project that uses a kit, but `--force` then reaches only the global
   source.
5. A key in a stealth source's settings fragment that the harness rewrites (Claude's `/model`, say) is
   an owned key edited outside loadout. Port the harness's value into the stealth source's
   `settings/<name>.json` and sync. `preserve` is refused in a stealth source, so the key cannot be
   handed to the harness: removing it from the fragment makes the next sync delete it from the
   file, the harness's value with it. Do that only when the user asks, and say so first.
   `[sync] model_changes` covers only the global source's files, never a stealth source's.
6. In a repository that has adopted loadout (it has `loadout/config.toml`), a stealth source writes
   only its Claude MCP servers into `~/.claude.json`; the project's `loadout sync` renders the rest, as a
   personal tier merged into the same pass, for the harnesses both declare (a `note:` names the
   skipped ones). Stealth files written there before adoption retire on the next sync, before the
   project syncs. When `check` there prints `adopted loadout; the stealth source retired its files
   here`, run `loadout sync` before porting anything: the stealth source's files in it are the
   user's personal configuration, never the project's, and must not be ported into `loadout/`. The
   project has no personal files: `loadout/permissions.local.toml` and `loadout/skills/<name>.local/`
   are refused with exit 3, so move their content into a stealth source that targets the repository.
   - The team's name wins. A `refused: stealth <name>: its skill|server <x> clashes with the team's
     ...` line (exit 3, the rest still written) gives the fix: add `[skills.<x>] name = "<new>"` or
     `[servers.<x>] name = "<new>"` to the stealth manifest, or name a skill's folder `<x>.local` to
     replace the team's. An alias matches `[A-Za-z0-9][A-Za-z0-9_.-]*` and does not end in `.local`.
     A renamed server's rules from the same kit or source follow it; rules in the manifest's own
     folder and native `[claude.extra]` / `[devin.extra]` / `[opencode.extra]` entries do not, so write those with the
     new name.
   - Several stealth sources compose in alphabetical order of their names; the first wins a name.
   - A source that cannot be read (a broken manifest, an unresolved kit) is held with a `refused:`
     line and exit 3: its files stay until it is fixed, and a team permission file or shared personal
     instruction document it wrote into is left as it is on disk, with its own `refused:` line. Run
     from a git hook the sync keeps the team's exit code.
   - `loadout sync --stealth <name>`, `--global` and `loadout stealth remove <name>` also sync the
     adopted clones the source matches; a plain `loadout sync` does not. `stealth remove` keeps the
     `removing` mark until every clone is done, so run it again after a failure. When a clone stops
     it because the user edited a personal file, show the diff and ask: `loadout stealth remove
     <name> --force` keeps that file as it is and finishes; it stops managing a file only that
     source wrote, and leaves one another source writes managed by that source. An edited team file
     still stops it: port the edit with /loadout or undo it, then run the removal again.
   - A personal document that no longer parses (such as `.claude/settings.local.json`) is refused
     alone with exit 3; the team still syncs. `sync --force` does not replace it: tell the user to
     fix or delete it.
7. Stealth refusals have their own meaning. A path the team tracks, a path another owner records,
   a key or server the user defined and a path git would not ignore (exit 3) cannot be forced:
   report them. An output or key edited outside loadout (exit 1) follows “Porting a change made
   outside loadout”, with `--stealth <name>` in place of `--root`. A note `saved by the harness, not in
   the stealth source: <file>: <list>: <rules>` lists approvals Claude or Droid saved: ask whether to add them to the stealth source's
   `permissions.toml` or delete them; it never blocks sync. When the note lists `a rule not shown because it
   holds a secret`, that saved rule holds a credential; tell the user to read the file, and never copy the rule into `permissions.toml`.
8. `loadout stealth remove <name>` retires everything the stealth source wrote. Run it only when the user
   asks. Never edit `stealth.toml`, a repository's `.git/info/exclude` or `~/.claude.json` by
   hand to get past a refusal.

## Sync and failures

Run sync only after source edits are valid. For project and personal changes use
`loadout sync --root <repo>`. For global changes that explicitly name a profile, use
`loadout sync --global --profile <name>`; otherwise use `loadout sync --global` for the active
profile.

If the skill introduced invalid source, correct it and retry. If source was already invalid,
report that validation error without broadening the request into an unrelated repair. If sync
refuses an output modified outside loadout, keep the requested source edit and port the outside
change as the next section describes before syncing again.

For a permission error, verify the exact blocked path using the running environment's sandbox
diagnostics, report that path and verdict, and stop. Do not relocate the source or weaken the
operation to work around a real denial.

Finish by naming changed source files, configured harnesses reached, unsupported or excluded
harnesses, and whether sync completed.

## Porting a change made outside loadout

The source is the only place configuration lives. A change made in a harness's own UI or CLI, such
as a Codex approval, `claude mcp add` or an installer adding a hook, is ported into the source and
the harness copy then replaced or deleted. Never leave it in the harness beside the source. Loadout
flags these changes; it does not merge them.

1. Run `loadout check --json` with the scope's `--root <repo>`, `--global` or `--stealth <name>`, and read each
   drifted path's `kind`. `hand-edited` and `unknown` are outputs that differ from what loadout
   would write. `owned-key` is a key loadout writes in a file it shares with the harness, such as
   `mcpServers` in `~/.claude.json`, edited there; only those keys are compared.
   `owned-key-removed` is such a key deleted there, as by `codex mcp remove`: ask whether to
   remove it from the source too, or to write it back. `unmanaged` is a file or folder loadout
   did not write, inside a folder its harness reads whole: a skill folder, a file in an agents
   folder such as `~/.claude/agents/`, or a Codex rules file such as
   `~/.codex/rules/default.rules`.
   `unmanaged-link` is a link loadout did not create there; it has no content to port, so show
   the user where it points and ask before deleting it. Never read through it.
   `unparsable` is a file loadout shares with the harness that no longer parses: there is nothing
   to port from it, so tell the user and ask before replacing it with `loadout sync --force`, or,
   for one the source no longer renders, before deleting it.
   `source-changed`, `missing` and `orphaned` need only a sync.
2. Read the change. `loadout check` without `--json` prints each diff: `-` lines exist only on
   disk, `+` lines only in the source. It cuts each diff at 40 lines and says how many more there
   are; for the rest, read the file on disk and the source directly. For an `unmanaged` path, read
   the file or folder itself.
   A file holding a secret is never diffed: loadout prints its name, how many lines differ and
   why it counts as a secret. Compare the file on disk with the source directly to find the
   change, or better, move the secret into an environment variable (`auth_env_var = "<NAME>"`
   for a server's token, or `${NAME}` where the harness reads one), as “Secrets in the adopted
   source” in [onboarding](onboarding.md) describes, and never print the value back to the user.
3. Port each change into the source that owns it:
   - a global harness file goes to the global source, a project file to the project source, and a
     project `*.local*` file to a stealth source that targets the repository. For a stealth output or key (the scope is
     `--stealth <name>`), none of these applies: the owning source is the stealth folder, or the
     `[[source]]` its `loadout.toml` names, even though the file sits in the target repository.
     Never write `loadout/` into the target repository and never run `init project` there;
   - a new entry goes to the `default` profile, and an entry a profile defines goes back to that
     profile;
   - a structured entry (a permission, an MCP server, a hook, a setting) is written in its slice
     source's own form, not the harness's spelling: a Codex `prefix_rule` approval becomes a
     `[shell]` entry in `permissions.toml`. A Devin rule with no portable form, such as the
     `Fetch(domain:*)` a web-fetch approval saves into `config.json`, goes to `[devin.extra]` in
     the same list, as written;
   - for prose (instructions, a skill), decide whether the change applies to every harness or only
     to the one it was made in, and keep a harness-only change in a `::: <harness>` section,
     or a change for every harness but one in a `::: !<harness>` section.
4. Tell the user which harnesses the ported change now reaches. An approval clicked in one harness
   becomes a rule for every configured harness that supports it.
5. A `+` line missing from disk is an entry removed outside loadout. Ask whether to remove it from
   the source or restore it; do not decide.
6. Delete an `unmanaged` file or folder once its content is in the source.
7. Sync. When the harness copy still differs from the new render, sync refuses and writes
   nothing; show that diff, and run `sync --force` only after the user approves discarding it.
   Sync also cuts each diff at 40 lines, and when it cut one it writes the complete diff to
   `sync-abort.diff` in `$XDG_STATE_HOME/loadout/` (`~/.local/state/loadout/` when that is unset)
   and names the file: read it in full before asking for `--force`. For a file whose diff is
   withheld because it holds a secret, which neither the terminal nor that file shows, read the
   file on disk and compare it with the source first: `--force` replaces whatever it holds.

### Settings a harness saves itself

A model or effort picked in a session is not ported. `[sync] model_changes` in the global
`loadout.toml` answers it: `restore` (the default) puts the source's value back, `adopt` writes
the harness's value into the fragment first, and only `refuse` makes it drift. The keys are
Claude's `model` and `modelSettings`, Codex's `model` and `model_reasoning_effort`, Cursor's
`selectedModel`, `model`, `modelParameters` and `hasChangedDefaultModel`, Devin's `agent.model`,
Droid's `model`, `reasoningEffort`, `specModeModel` and `specModeReasoningEffort` under
`sessionDefaultSettings`, and Pi's `defaultProvider`, `defaultModel` and `defaultThinkingLevel`.
A `check` note that one `was changed outside loadout` is not drift: tell the user what the next
sync does and change nothing. When a refused sync adds `note: the change to <keys> in <file>
would have been restored` (or `adopted`), only the other edits in that file need porting; the model
keys follow the setting once they are ported. A `WARNING: cannot adopt <key> from <file>: <reason>`,
or a `check` note that the next sync cannot adopt one, needs what the reason names: declare the
settings fragment, keep the key in one fragment, or port the value by hand when it lives in another
source or looks like a secret. When the source changed the key too since the last sync, ask the user
which value to keep: edit the fragment to that value, or run `loadout sync --force` to keep the
source's. To keep a session's model for good under `restore`, edit the
fragment's value, or set `model_changes = "adopt"` when the user wants that every time.

Every other setting harness commands save into files loadout writes is drift: the source owns
those keys. Claude's and Droid's `settings.json`, OpenCode's `opencode.json`, Pi's `settings.json`
and pi-permission-system's `config.json` are written whole, so any key the harness adds or
changes there is `hand-edited`, set in the source or not. Codex's `config.toml` and Devin's
`config.json` compare only the keys the source sets, as `owned-key` or `owned-key-removed`.

| harness | action | key | file |
|---|---|---|---|
| Claude | `/plugin` at user scope | `enabledPlugins`, `extraKnownMarketplaces` | `~/.claude/settings.json` |
| Claude | `/theme`, `/config` | `theme` and other keys | `~/.claude/settings.json` |
| Claude | making auto mode the default | `permissions.defaultMode` | `~/.claude/settings.json` |
| Codex | approving an MCP tool for good | `mcp_servers.<server>.tools.<tool>.approval_mode` | `~/.codex/config.toml` |
| Codex | the plugin browser | `plugins."<name>@<marketplace>"` | `~/.codex/config.toml` |
| Droid | the autonomy picker (`/model` and effort are model changes) | `sessionDefaultSettings` | `~/.factory/settings.json` |
| Droid | `/settings`; plugin and marketplace installs | `theme` and other keys; `enabledPlugins`, `extraKnownMarketplaces` | `~/.factory/settings.json` |
| OpenCode | desktop app shell setting; `opencode plugin add`; `opencode mcp add --global` | `shell`, `plugins`, `mcp` | `~/.config/opencode/opencode.json` |
| Pi | `/settings`, `/scoped-models`; `pi install`, `pi config` | `theme`, `modelThinkingLevels`, `enabledModels`; `packages` | `~/.pi/agent/settings.json` |
| Pi | `/permission-system` | `yoloMode`, `debugLog`, `permissionReviewLog` | `~/.pi/agent/extensions/pi-permission-system/config.json` |
| Pi | `/mcp`: enable, disable, exposure; "Disable in this project" | `enabled`, `exposure`, `toolExposure` in a server's entry; an override entry | `~/.pi/agent/mcp.json`, `.pi/mcp.json` |

Not drift: OpenCode's TUI model pick (`~/.local/state/opencode/model.json`) and TUI settings
(`~/.config/opencode/cli.json`), which loadout does not write; Droid's `trustedFolders` and Pi's
`lastChangelogVersion`, which the presets preserve; every key of Cursor's `cli-config.json`
except `permissions` and the keys a settings fragment sets, which the CLI rewrites with its own
defaults and loadout does not own; the keys
Devin writes into its `config.json` itself (`version`, `devin`, `shell`, `theme_mode`); Pi's `settings.json` when `[pi]` does not
declare `plugins`; Codex keys the source does not set; Claude's project
`.claude/settings.local.json`, which a project source does not write.

Ask the user which answer they want:

1. Port the value into the source that owns the key and sync: the settings, `defaults` or
   `plugins` fragment, or `[mcp]` policy in `permissions.toml` for a Codex tool approval. Every
   machine gets it.
2. Hand the key to the harness (not for a stealth source, which refuses `preserve`; see Stealth sources):
   remove it from the fragment, if it is there, and add it to that harness block's `preserve`, such as `preserve = ["theme"]` under `[claude]`, then
   sync. Sync copies a preserved key from the file on disk, so a fresh machine starts without it.
   `preserve` takes top-level keys only (preserving `modelSettings` hands over every model's entry)
   and refuses a key the source or a slice writes: `permissions`, Claude's `hooks` and
   `enabledPlugins` and Droid's `enabledPlugins` when those slices are declared, and Pi's
   `packages`. Those can only be ported. Pi's `/mcp` changes sit inside `mcpServers`, beyond
`preserve`, and the source has no form for exposure; a server turned off ports as an `[mcp]` deny
rule (`"docs/*"`). pi-permission-system's keys have no place in the source,
   so preserving is the only answer for them. For Codex, removing the key from `defaults` is
   enough, and `[codex] preserve` is a configuration error; the next sync deletes it from
   `config.toml`, refusing while Codex's value differs from loadout's until the user approves
   `--force`.
