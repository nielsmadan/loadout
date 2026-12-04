# Where each harness keeps each kind of configuration

Harness configuration divides into eight kinds — **settings, instructions, permissions, hooks,
mcp, plugins, skills, agents**. Each harness stores them in a different place, and the boundaries
between them differ too: what is one file on one harness is three on another.

**Antigravity is recorded here but is not a target** — loadout emits nothing for it, per
[0012](../decisions/0012-antigravity-is-dropped-until-it-matures.md). Its column stays because
the verified negatives below are precisely what a decision to re-add would have to overturn.

Cursor CLI was added 2026-11-08 and has a Summary column only; its per-kind detail is in
[cursor.md](cursor.md), against the 2026.11.05 bundle.

Devin CLI was added 2026-11-20 and has a Summary column only; its per-kind detail is in
[devin.md](devin.md), against 3000.14.30821.

This page records *where things are*. Matcher semantics and rendering behaviour live in the
per-harness pages; [overview.md](overview.md) indexes those.

A module's *own* configuration is not one of the eight and gets no row in the summary — it
belongs to the module rather than the harness, and only Pi's is enumerated here. See
[module config](#module-config).

**Verified 2026-08-09**, hooks section updated 2026-08-11 and Droid added 2026-09-14,
against Claude Code 2.1.226, codex-cli 0.147.0, Factory Droid 0.218.2, OpenCode 1.18.15, Pi
0.84.1 and Antigravity (`agy`) 1.1.11, by inspecting installed binaries and shipped docs — not
by reading upstream documentation, except for Droid, whose rows rest on Factory's published
configuration documentation alongside inspection of the installed 0.218.2 CLI. Method per
harness: `strings` over the Claude, Codex, Droid, OpenCode and `agy` binaries; the JavaScript
bundle and shipped `docs/` for Pi. Droid's binary carries its bundled JavaScript, so its settings
class is readable — but that class nests under `general` where the file is flat, so key *paths*
from it are not evidence about the file. See [droid.md](droid.md#shell-permissions).

Two caveats on that. Pi's evidence comes from the **0.80.10** tree on disk while the running
binary reports 0.84.1, so Pi's rows are one minor version behind. And a blank cell means **not
found**, not "does not exist" — per [AGENTS.md](../../AGENTS.md), absence of a Claude-style
filename in another harness proves nothing.

## Summary

| | Claude | Codex | Cursor | Devin | Droid | OpenCode | Pi | Antigravity |
|---|---|---|---|---|---|---|---|---|
| settings | ✓ | ✓ | ✓ | ✓ user only | ✓ | ✓ | ✓ | ✓ |
| instructions | ✓ | ✓ | ✓ project only | ✓ | ✓ | ✓ | ✓ | ✓ |
| permissions | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| hooks | ✓ declarative | ✓ declarative | ✓ declarative | ✓ declarative | ✓ declarative | ✓ **in code** | ✓ **in code** | ✓ declarative |
| mcp | ✓ CLI only | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| plugins | ✓ | ✓ | ✓ app-installed | ✓ account-installed | ✓ | ✓ npm | ✓ | ✓ |
| skills | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ project only |
| agents | ✓ | ✓ TOML | ✓ | ✓ | ✓ | ✓ | ✓ via `pi-subagents` | not verified |

Four structural facts fall out of the detail below, and each matters more than any individual
path.

**There is a cross-harness `.agents/` convention.** See
the section below — it is the single most consequential finding here, because for some slices
one write covers three harnesses.

**Slice boundaries are not file boundaries.** Claude puts settings, permissions and hooks in one
`settings.json`. OpenCode puts settings, permissions, instructions and mcp in one
`opencode.json`. Droid puts settings, permissions, and plugin declarations in `settings.json`
while keeping hooks and MCP definitions separate. Codex splits settings (`config.toml`),
permissions (`rules/`) and hooks (`hooks.json`) into three. Pi splits them four ways. Any design
assuming one slice ↔ one file is wrong on four of six harnesses.

**All seven supported harnesses have hooks; five declare them and two register them in code.**
Claude, Codex, Cursor, Devin and Droid take a JSON document of events. OpenCode and Pi have no hooks *file*, which is
not the same as having no hooks — both expose a documented event API that a TypeScript
plugin/extension subscribes to, and Pi's is larger than Claude's.

**Only Claude and OpenCode have a verified machine-wide managed tier.** Droid's is not verified;
Codex, Pi and Antigravity have none.

## What loadout writes is narrower than this page, and the preset is not a capability map

`GLOBAL_PRESET` in `src/loadout/harnesses.py` is lopsided, and reading it as a capability map gets
the answer wrong. It records what is **built**, and a slice missing from it may be unbuilt,
impossible, or — as both entries in the table this section used to carry turned out to be —
neither.

Both are now closed, in opposite directions, and **both were wrong the same way**: a key whose
name matched a slice was read as that slice's mechanism. Keep the shape in mind before adding a
row here.

### `opencode.instructions` — retracted, and built

The row said OpenCode takes instructions as a *list of paths inside a settings key*, needing a
shape loadout had never written: a document written somewhere plus a key pointing at it. That
describes a real OpenCode feature and not the one that mattered. Upstream's rules page keeps the
two under separate headings — see [instructions](#instructions) for both quotes.

The global rules document is `~/.config/opencode/AGENTS.md`, the same shape as the other three
harnesses, and it landed as **one preset entry** on 2026-08-15. What the wrong reason cost was
not effort: OpenCode v1's documented fallback is `~/.claude/CLAUDE.md` (2.2.5 has none; see
[opencode.md](opencode.md)), which loadout also writes,
so the missing slice presented as a harness reading a perfectly valid instruction document meant
for a different one.

### `mcp` — retracted as a gap, and built

Until 2026-08-24 this section explained why **the mcp table above lists where server
*definitions* live** while **the `mcp` slice in `GLOBAL_PRESET` rendered tool-approval *policy***
— two things sharing one word, one of them missing, both accurate in isolation and manufacturing
a false gap when read together.

Both halves are now closed, in the direction the vocabulary always meant. The policy slice renamed
to **`mcp-permissions`** — its outputs already said so (`mcp-permissions.json`,
`mcp-permissions.toml`) — which freed `mcp` for what the table below, and every upstream document,
already meant by it: server definitions. `mcp` now renders `<source>/mcp.toml` to nine of the ten
harness/scope destinations, all but Codex's project scope; see [servers.md](../tech/servers.md) for the
slice — the format, why Pi's project destination is `.pi/mcp.json`, why Codex's project source
has none (only a stealth source writes one), and how Claude's global entry co-owns `.claude.json`.

`~/ac/mcp/servers.toml` already kept the two apart in its own header: *"This file defines which
servers EXIST. Which of their tools may be called is the separate `[mcp]` section of
permissions/permissions.toml"*. The distinction was load-bearing in the live system before loadout
had a model for either half; now loadout's own naming matches it.

**`~/ac` cut over on 2026-08-29** (`48126e0`). `loadout/mcp.toml` is the source, the manifest
carries no `preserve = ["mcp"]`, and `mcp/servers.toml` and `mcp/sync.py` are gone. See
[scopes.md](../scopes.md#still-open).

An earlier version of this section listed `opencode.mcp` and `pi.mcp` as unbuilt destinations. It
was wrong, and wrong in the way this page exists to prevent: it read a capability table and a
build artifact as though one word meant the same thing in both, and produced a confident gap from
the mismatch. The preset is the artifact a reader reaches for first and it cannot distinguish
"this harness cannot" from "nobody has built it yet" — but neither can a table whose column
headings quietly disagree with the code's vocabulary.

## The `.agents/` convention

Four of the six harnesses recorded here read a shared, harness-neutral directory — `~/.agents/` globally and
`.agents/` in a project. Coverage is per slice, not all-or-nothing:

| slice | Claude | Codex | Droid | OpenCode | Pi | Antigravity |
|---|---|---|---|---|---|---|
| skills | | `~/.agents/skills/`, `.agents/skills/` | | `~/.agents/skills/`, `.agents/skills/` | `~/.agents/skills/`, `.agents/skills/` | `.agents/skills/`, `.agents/skills.json` |
| plugins | | `~/.agents/plugins/`, `.agents/plugins/` | | | | `.agents/plugins/` |
| instructions | | | | | | `.agents/rules/` |
| hooks | | | | | | `.agents/hooks.json` |

Cursor and Devin, which have no column here, read it too: both read `~/.agents/skills/` and
`.agents/skills/`, and Devin also reads agents from `~/.agents/agents/` and `.agents/agents/`
([cursor.md](cursor.md), [devin.md](devin.md#skills)).

**Claude reads nothing under `.agents/`** — zero occurrences in the 2.1.226 bundle. Droid uses
its own `.factory` paths for the slices Loadout supports. Antigravity
is the broadest adopter, with `rules/`, `hooks.json`, `plugins/`, `skills/`, `skills.json` and
`agents/` beneath it.

The practical consequence for the skills slice: writing `~/.agents/skills/<name>/` once serves
Codex, OpenCode and Pi, and `.agents/skills/` serves Codex, OpenCode, Pi and Antigravity at project
scope (OpenCode's project row corrected 2026-08-16 from upstream) — leaving only Claude and Droid
needing their own directories. Loadout's project preset writes Codex's skills there, and
Cursor's, Devin's, OpenCode's and Pi's too when their rendered copies are byte-identical to Codex's. Pi can
additionally be *configured* to read `~/.claude/skills` and `~/.codex/skills` directly, so a Pi
user who already has Claude skills need not copy them.

This is the clearest illustration of why the never-generalise-from-Claude rule exists. Reasoning
from Claude's layout, this convention is invisible.

## settings

| harness | global | project |
|---|---|---|
| Claude | `~/.claude/settings.json` | `.claude/settings.json`, `.claude/settings.local.json` |
| Codex | `~/.codex/config.toml` | `.codex/config.toml` |
| Droid | `~/.factory/settings.json` | `.factory/settings.json` |
| OpenCode | `~/.config/opencode/opencode.json` | `opencode.json` at repo root |
| Pi | `~/.pi/agent/settings.json` | `.pi/settings.json` |
| Antigravity | `~/.gemini/antigravity-cli/settings.json` | |

Observed top-level keys, to show how little the vocabularies overlap:

- **Claude** — `$schema`, `cleanupPeriodDays`, `skillListingBudgetFraction`, `env`,
  `attribution`, `permissions`, `model`, `hooks`, `statusLine`, `enabledPlugins`, `sandbox`,
  `effortLevel`, `awaySummaryEnabled`, `autoMemoryEnabled`, `skipAutoPermissionPrompt`,
  `skipWorkflowUsageWarning`
- **Droid** — `model`, `commandAllowlist`, `commandDenylist`, `commandBlocklist`,
  `enabledPlugins`, `extraKnownMarketplaces`
- **OpenCode** — `$schema`, `model`, `provider`, `permission`, `mcp`
- **Pi** — `lastChangelogVersion`, `theme`, `defaultProvider`, `defaultModel`,
  `defaultThinkingLevel`, `enabledModels`, `packages`
- **Antigravity** — `~/.gemini/antigravity-cli/settings.json` held only `permissions`

Pi's `lastChangelogVersion` is present in the file but is not part of its settings vocabulary:
verified negative against Pi 0.84.1's shipped `docs/settings.md` **All Settings** enumeration.
`dist/modes/interactive/interactive-mode.js:getChangelogForDisplay` reads it as the last-seen
changelog cursor and writes the running version after an update. loadout therefore preserves it
from the live destination and refuses it in a versioned settings fragment.

`model` is the only key name shared by more than one harness, and its values are drawn from
different vocabularies (`opus` vs `openrouter/deepseek/deepseek-v4-flash-0731`), so even that one
does not translate.

`~/.gemini/settings.json` also exists but was **empty** on this machine, so its schema and its
relationship to the `antigravity-cli/` one are unverified.

## instructions

| harness | global | project |
|---|---|---|
| Claude | `~/.claude/CLAUDE.md` | `CLAUDE.md`, `CLAUDE.local.md` |
| Codex | `~/.codex/AGENTS.md` | `AGENTS.md` |
| Droid | `~/.factory/AGENTS.md` | `AGENTS.md` |
| OpenCode | `~/.config/opencode/AGENTS.md` | `AGENTS.md`; also `CLAUDE.md`, `opencode.md` |
| Pi | `~/.pi/agent/AGENTS.md` | `AGENTS.md` |
| Antigravity | `~/.gemini/GEMINI.md` | `.agents/rules/` |

**OpenCode has two mechanisms and they are not alternatives.** The table row is the global rules
document — upstream: *"You can also have global rules in a `~/.config/opencode/AGENTS.md` file.
This gets applied across all opencode sessions."* Separately, the `instructions` key in
`opencode.json` takes a **list of paths**, confirmed by the bundled example
`"instructions": ["AGENTS.md", "docs/style.md"]`, and upstream frames it as a way to *"reuse
existing rules rather than having to duplicate them to AGENTS.md"* — globs and remote URLs
included. loadout renders the first and leaves the second alone; pointing it at loadout's own
output would restate the document it already writes.

**The fallback matters, because loadout writes it.** Upstream's precedence is local files, then
`~/.config/opencode/AGENTS.md`, then `~/.claude/CLAUDE.md` *"used if no
`~/.config/opencode/AGENTS.md` exists"*. Until 2026-08-15 loadout wrote no OpenCode instruction
document, so OpenCode read Claude's — Claude's fragment order and Claude-specific fragments — and
nothing looked broken. Verified on this machine that day: no `~/.config/opencode/AGENTS.md`
existed, and `~/.claude/CLAUDE.md` began `# Global CLAUDE.md`.

The four `AGENTS.md`-family documents are typically byte-identical, which is why extraction can
collapse them into one fragment by exact comparison rather than judgement.

**Claude reads a project `AGENTS.md` only as a fallback.** Upstream
([memory](https://code.claude.com/docs/en/memory), fetched 2026-10-11): *"By default, Claude reads
`AGENTS.md` only when you have no `CLAUDE.md` or `CLAUDE.local.md` in your working directory or above
it."* Reading it at all needs v2.1.277, and the **Project instructions** setting can turn it off. So
with Claude and another harness, loadout writes the content to `AGENTS.md` and a `CLAUDE.md` holding
only its banner and `@AGENTS.md`, which upstream covers for every setting: *"Keeping the import never
makes Claude read `AGENTS.md` twice, whichever **Project instructions** value you use."* The banner is
an HTML comment, and *"Block-level HTML comments (`<!-- maintainer notes -->`) in CLAUDE.md files are
stripped before the content is injected into Claude's context."* For a `CLAUDE.md` symlinked to
`AGENTS.md`, upstream says *"Either way Claude reads the content once."* Global scope keeps
`~/.claude/CLAUDE.md`: Claude loads every `AGENTS.md` in the working directory and above it, so a
`~/.claude/AGENTS.md` or `~/AGENTS.md` would reach every project under `HOME`.

## permissions

| harness | global | project |
|---|---|---|
| Claude | `~/.claude/settings.json` → `permissions` | `.claude/settings.json`, `.claude/settings.local.json` |
| Codex | `~/.codex/rules/*.rules` (directory, read whole) | `.codex/rules/*.rules` |
| Droid | `~/.factory/settings.json` → command lists | `.factory/settings.json` → command lists |
| OpenCode | `~/.config/opencode/opencode.json` → `permission` | `opencode.json` → `permission` |
| Pi | `~/.pi/agent/extensions/pi-permission-system/config.json` | `.pi/extensions/pi-permission-system/config.json` |
| Antigravity | `~/.gemini/antigravity-cli/settings.json` → `permissions` | none known |

Matcher semantics, pattern shapes and resolution order are
in the per-harness pages — do not re-derive them from these paths.

Codex and Pi are the two that give permissions their own file. The other four share a file with
settings, which is why those targets need a `base` document and the rest do not.

## hooks

| harness | global | project |
|---|---|---|
| Claude | `~/.claude/settings.json` → `hooks` | `.claude/settings.json` → `hooks` |
| Codex | `~/.codex/hooks.json` → `hooks` | |
| Droid | `~/.factory/hooks.json`, events at the top level | `.factory/hooks.json`, events at the top level |
| OpenCode | **in code** — `~/.config/opencode/plugins/*.ts` | |
| Pi | **in code** — `~/.pi/agent/extensions/*.ts` | |
| Antigravity | `~/.gemini/config/hooks.json` | `.agents/hooks.json` |

**Claude, Codex, and Droid use the same declarative entry shape.** Each is a map of event name
→ list of entries, each `{matcher?, hooks: [{type, command, timeout}]}`. Claude and Codex put that
map under a `hooks` key; Droid's standalone `hooks.json` is the map itself, and Droid reads a
`hooks` key only in `settings.json` (Factory's hooks reference, fetched 2026-10-31; see
[droid.md](droid.md#hooks)). Codex's `hooks.json` must have the key: rust-v0.165.0 parses it as
`HooksFile` (`codex-rs/config/src/hook_config.rs`), `deny_unknown_fields` with `description` and
`hooks`. Observed events:

**Claude — 31 hook events**, from the 2.1.226 binary. Extracted by *shape*
(`Name:{summary:"…"`), not by naming candidates, so the query could return names nobody
predicted — and it did:

`ConfigChange`, `CwdChanged`, `DirectoryAdded`, `Elicitation`, `ElicitationResult`,
`FileChanged`, `InstructionsLoaded`, `MessageDisplay`, `Notification`, `PermissionDenied`,
`PermissionRequest`, `PostCompact`, `PostToolBatch`, `PostToolUse`, `PostToolUseFailure`,
`PreCompact`, `PreToolUse`, `SessionEnd`, `SessionStart`, `Setup`, `Stop`, `StopFailure`,
`SubagentStart`, `SubagentStop`, `TaskCompleted`, `TaskCreated`, `TeammateIdle`,
`UserPromptExpansion`, `UserPromptSubmit`, `WorktreeCreate`, `WorktreeRemove`

Each carries a description — `PermissionDenied` is "After auto mode classifier denies a tool
call", `Setup` is "Repo setup hooks for init and maintenance", `InstructionsLoaded` is "When an
instruction file (CLAUDE.md or rule) is loaded". **20 of the 31 additionally have an
event-specific output schema** (`hookEventName:<fn>("…")`), and those 20 are a clean subset — no
event has a schema without a summary.

**Codex — at least 11, and the real number is not established.** `PermissionRequest`,
`PostCompact`, `PostToolUse`, `PreCompact`, `PreToolUse`, `SessionEnd`, `SessionStart`, `Stop`,
`SubagentStart`, `SubagentStop`, `UserPromptSubmit`. Every one is also in Claude's list.

That figure came from a query naming its own candidates, so it is a **lower bound, not an
enumeration** — it could only return names already guessed. Codex is a Rust binary with no
JS-style container to read openly, and locating its variant table was attempted and failed. So
**"Codex has no events Claude lacks" is unsupported**: it holds only within the seeded
intersection. An earlier version of this page asserted a strict subset. It should not have.

Codex does carry Claude's hook *I/O* vocabulary — `hookSpecificOutput`, `permissionDecision`,
`permissionDecisionReason`, `updatedInput`, `additionalContext`, `hook_event_name`, `tool_input`
— and honours exit code 2. Those are **presence** claims, which a seeded query establishes
perfectly well; it is completeness a seeded query cannot establish.

**Droid — nine documented events:** `PreToolUse`, `PostToolUse`, `UserPromptSubmit`,
`Notification`, `Stop`, `SubagentStop`, `PreCompact`, `SessionStart`, and `SessionEnd`.
Loadout writes the document directly and accepts the `FACTORY_` and `DROID_` variable
namespaces.

Only 11 of Claude's 31 and 9 of Codex's 11 are configured on this machine. **Configuration is a
lower bound on capability, and so is a search that names what it expects to find.**

`matcher` appears only on Claude: every entry in `~/.codex/hooks.json` is `{hooks: [...]}` alone
— though that is configuration again, so it is not proof Codex lacks the concept.

On Claude, 6 of the 11 configured event lists contain entries with **no `matcher` key**, so
`matcher` cannot serve as a merge key for those lists.

### What a hook object actually carries

From a survey of **263 hook objects across 22 public repositories** — so these are counts about
that corpus, not about the harness's capability, and not about what users in general do.

`type` is present on all 263. Three kinds appear:

| `type` | count | carries |
|---|---|---|
| `command` | 259 | `command`, plus `timeout`, `statusMessage`, `async`, `blocking`, `if`, `name`, `shell` |
| `http` | 2 | `url`, `headers`, `allowedEnvVars` |
| `prompt` | 2 | `prompt`, `model` — **no command at all**; it is model-evaluated |

Field frequency on `command` hooks: `statusMessage` **172**, `async` 70, `if` 12, `blocking` 12.
`statusMessage` is the one worth noticing — a mainstream field on two thirds of hooks that
appears nowhere in `~/ac`, which is precisely why the survey was needed and why this machine
could not have supplied it.

**`$CLAUDE_PROJECT_DIR` appears in 202 of the 263.** No other `*_PROJECT_DIR` variable was found
for any harness — but that search named an ALL_CAPS token with a known suffix, so the absence is
only as strong as the spelling assumption behind it. A harness using `PROJECT_ROOT`, a lowercase
name, or no variable at all would not have appeared. Treat it as "none found under this
spelling", not as an enumeration.

Four names in the survey are absent from Claude's 31 — `PostTurn`, `PreTurn`, `PreLLM`,
`PreCommit` — and all four come from **one file**, which references `.opencode` 97 times against
`.claude` 11 and points its hook commands into `.opencode/hooks/`. The likely reading is another
tool's vocabulary in a Claude-shaped file, not invented Claude events. One file is evidence about
a file, not about people.

### OpenCode and Pi register hooks in code

Neither has a hooks *file*; both have a documented event API. This is a different mechanism, not
a missing one — and Pi's surface is larger than Claude's.

- **Pi** — `docs/extensions.md` (2,336 lines) documents ~24 events across eight groups:
  `project_trust`, `resources_discover`, `session_start`, `session_info_changed`,
  `session_before_switch`, `session_before_fork`, `session_before_compact`, `session_before_tree`,
  `session_shutdown`, `before_agent_start`, `agent_start`, `turn_start`, `message_start`,
  `tool_execution_start`, `context`, `before_provider_headers`, `before_provider_request`,
  `after_provider_response`, `model_select`, `thinking_level_select`, `tool_call`, `tool_result`,
  `user_bash`, `input`, `render`. Pi's own docs call these hooks.
- **OpenCode** — a plugin returns handlers keyed `tool.execute.before`, `tool.execute.after`,
  `chat.message`, `chat.params`, `permission.ask`, `auth`, plus a catch-all `event` stream.

Several Pi events have no Claude analogue in either direction — `before_provider_request` can
rewrite the system prompt, `render` transforms display — so this is not a subset relationship.

loadout bridges both by **generating the code**: a plugin for OpenCode, an extension for Pi. The
event mapping, what each can and cannot express, and the payload fields neither can supply are in
[hooks-adapters.md](../tech/hooks-adapters.md).

## mcp

| harness | global | project |
|---|---|---|
| Claude | `claude mcp add-json` CLI; state in `${CLAUDE_CONFIG_DIR:-~}/.claude.json` | `.mcp.json` |
| Codex | `~/.codex/config.toml` → `[mcp_servers.*]` | `.codex/config.toml` |
| Droid | `~/.factory/mcp.json` → `mcpServers` | `.factory/mcp.json` → `mcpServers` |
| OpenCode | `~/.config/opencode/opencode.json` → `mcp` | `opencode.json` → `mcp` |
| Pi | `~/.pi/agent/mcp.json` | `.pi/mcp.json` |
| Antigravity | `~/.gemini/config/mcp_config.json` | |

**Pi 1.4.0 has built-in MCP.** Its shipped `docs/mcp.md`: "Pi reads user-level servers from
`~/.pi/agent/mcp.json` and project servers from `.pi/mcp.json`. Project configuration is read only
after project trust is granted. A project entry replaces a user-level entry with the same name."

The `pi-mcp-adapter` package, which reads `.mcp.json` and several tool-agnostic paths, is not
supported in 1.0, because the same page says an installed adapter displaces the built-in: "An
installed extension that registers `/mcp`, such as `pi-mcp-adapter`, replaces the built-in MCP
support for sessions. Pi then does not read `mcp.json` or connect its servers in a session". See
[pi.md](pi.md#mcp-targets-are-tool-names) for the tool names policy matches.

**Claude looked like the exception and is not.** `${CLAUDE_CONFIG_DIR:-~}/.claude.json` carries
a top-level `mcpServers` map — where `claude mcp add-json --scope user` writes — so loadout owns
that one key and leaves the rest of the file to the harness, exactly as it does for Codex's
`config.toml`. It staged an input file for `claude mcp add-json` until 2026-09-04; see
[servers.md](../tech/servers.md#claudes-global-entry-writes-claudejson) for why that was wrong and what
it cost.

**loadout's own `mcp` slice reproduces this table's shape rather than fighting it.** It writes `.mcp.json`
directly at Claude's project scope and owns `mcpServers` in `.claude.json` globally, writes
Droid's `mcp.json` and OpenCode's `mcp` key at both scopes and Pi's global `mcp.json`, and writes
Codex's global `[mcp_servers.*]` into `config.toml` directly, owning that key and leaving the rest
of the file alone. See [servers.md](../tech/servers.md).

## plugins

| harness | global | project |
|---|---|---|
| Claude | `~/.claude/plugins/`, enabled via `settings.json` → `enabledPlugins` | |
| Codex | `~/.codex/plugins/`, `~/.agents/plugins/` | `.agents/plugins/` |
| Droid | `~/.factory/settings.json` → `enabledPlugins`, `extraKnownMarketplaces` | `.factory/settings.json` |
| OpenCode | `~/.config/opencode/plugins/*.ts`, plus npm `package.json` | |
| Pi | `~/.pi/agent/settings.json` → `packages`; `./extensions` | |
| Antigravity | `~/.gemini/config/plugins/` | `.agents/plugins/` |

Plugins are consistently **two things**: content on disk, and a declaration that it is on.

**Claude, Codex, and Droid converge**: all address a plugin as `<name>@<marketplace>` and need the
marketplace registered separately.

- Claude — `settings.json` → `"enabledPlugins": {"superpowers@claude-plugins-official": true}`,
  with marketplaces in `~/.claude/plugins/known_marketplaces.json`, a harness-managed file
  carrying `lastUpdated` and `installLocation`.
- Codex — `config.toml` → `[plugins."nono@nolabs-ai"] enabled = true`, with
  `[marketplaces.nolabs-ai] source_type = "local"` in the *same* file.
- Droid — `settings.json` → `enabledPlugins`, with used registrations in
  `extraKnownMarketplaces` in the same file.

**Pi and OpenCode do not.** Pi has no marketplace concept: `packages` references a source
directly (`npm:`, `git:`, or a path), as a string or an object. OpenCode has no enablement list
at all — a plugin is on because its `.ts` file exists, with dependencies in an npm
`package.json`.

What loadout renders from one portable reference, and what it reports instead of writing, is in
[plugins.md](../tech/plugins.md).

## skills

| harness | global | project |
|---|---|---|
| Claude | `~/.claude/skills/<name>/` | `.claude/skills/<name>/` |
| Codex | `~/.agents/skills/<name>/`, legacy `~/.codex/skills/<name>/` | `.agents/skills/<name>/` |
| Droid | `~/.factory/skills/<name>/` | `.factory/skills/<name>/` |
| OpenCode | `~/.config/opencode/skills/<name>/`, `~/.claude/skills/`, `~/.agents/skills/` | `.opencode/skills/`, `.claude/skills/`, `.agents/skills/` |
| Pi | `~/.pi/agent/skills/`, `~/.agents/skills/` | `.pi/skills/`, `.agents/skills/` |
| Antigravity | **none** | `.agents/skills/`, `.agents/skills.json` |

Codex scans `.agents/skills` from the current directory through the repository root and also
reads the user-scoped `~/.agents/skills`. Verified against the
[official skills reference](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills),
2026-09-08. This supersedes the earlier binary-based claim that no project convention exists.
Loadout's global preset still renders Codex skills to `${CODEX_HOME:-~/.codex}/skills`, the legacy
location; the project preset routes Codex through `.agents/skills`.

Loadout authors project skills in one canonical catalog:

```text
loadout/skills/review/SKILL.md
loadout/skills/review/reference.md
```

`<name>/SKILL.md` is the only skill form; supporting files sit beside it. A loose file directly
in `skills/` is not a skill — `README.md` silently, anything else with a notice. A skill targets
every configured harness by default; `[skills.review] harnesses = ["claude", "droid"]` restricts it.
A `<name>.local/` folder under a project's `skills/` is refused (`project.py`,
`load_project_config`); a personal replacement belongs in a stealth source.
The same forms apply to global source catalogs without the `loadout/` prefix, where a
`<name>.local/SKILL.md` tree replaces the complete public skill.

Codex, OpenCode, and Pi can share `.agents/skills` only when their rendered documents are
byte-identical. Harness-specific sections and concept expansion still run before that decision.

**The OpenCode row was previously two blanks and both were wrong.** Its project cell was empty
and its global cell omitted `~/.claude/skills/`. Source: upstream `https://opencode.ai/docs/skills/`,
read 2026-08-16, which lists six locations in pairs — project and global for each of
`.opencode/`, `.claude/` and `.agents/`. **Evidence tier is upstream docs, not the binary**: the
1.18.15 bundle and OpenCode's shipped docs both live under `~/.opencode`, which this machine's
sandbox refuses. That makes the six locations solid as *presence* and unconfirmed as an
exhaustive list, so nothing should assume there is no seventh.

**How the three roots resolve against each other is not documented**, and it matters: loadout
writes per-harness copies under the same skill name, so a harness reading two of these roots
sees the name twice. Upstream's only statement is a troubleshooting item — *"Ensure skill names
are unique across all locations"* — which reads as "duplicates are your problem" rather than a
precedence rule. Treated as unverified until a probe settles it; see
[scopes.md](../scopes.md#still-open).

**Antigravity has no global skills directory** — a verified negative rather than a blank. The
1.1.11 binary contains no home-relative skills path of any kind: no `~/.agents/`, no
`~/.gemini/**/skills`. Every skills path in it is project-relative `.agents/skills/` or its own
bundled `assets/external/skills/` and `antigravity-cli/builtin/skills/`.

Every other harness has its own skills directory at global scope, so `~/.agents/skills/` is an
*additional* location for Codex, OpenCode and Pi rather than the only one. At project scope the
reverse holds: `.agents/skills/` is the only option for Codex and Antigravity, while OpenCode and
Pi — which both read it — have `.opencode/skills/` and `.pi/skills/` as alternatives.

All seven have a skills mechanism. An earlier draft of this page recorded Pi and Antigravity as
having none, on the evidence that no skills were *installed* for them on this machine — a
mistake, and exactly the inference the never-generalise rule forbids.

Pi's shipped `docs/skills.md` is the most explicit of the seven and worth reading directly. Two
details from it that no other harness documents:

- Discovery differs by directory. In `~/.pi/agent/skills/` and `.pi/skills/`, a bare root `.md`
  file is discovered as a skill; in `~/.agents/skills/` and `.agents/skills/` root `.md` files
  are **ignored** and each skill must be a directory. Pi 1.4.0's `docs/skills.md:63` no longer
  says so, only "Pi accepts some standalone Markdown skills"; the rule is now in its code (below).
- Project `.agents/skills/` is searched in `cwd` **and every ancestor** up to the git repo root,
  or the filesystem root outside a repo.

### What a harness loads from a skills or agents folder

`check` reports an entry loadout did not write in a skills or agents folder as `unmanaged`, because
the harness would load it beside the source. An entry no harness reading the folder can load as an
item is not reported, and init leaves it in place (`harness_ignores` in `unmanaged.py`). Verified
2026-10-24 against Claude Code 2.1.310 and Droid 0.249.0 (binaries), Pi 1.4.0 (shipped `dist`),
and Codex 0.164.0 (`rust-v0.164.0` source; one of its strings, "skills scan reached its traversal
limit", is in the installed binary) and OpenCode 2.1.4 (`v2.1.4` source; the installed binary is
not readable from the sandbox, so its build from that tag is unconfirmed).

| entry at the top of the folder | Claude | Codex | Droid | OpenCode | Pi |
|---|---|---|---|---|---|
| a regular file in `skills/` | ignored | ignored, except `SKILL.md` | ignored | **a `*.md` is loaded** | **loaded** with a `description`, in its own folders |
| a folder with no `SKILL.md` at any depth | ignored | ignored | ignored | ignored | ignored, except `.md` files in `.agents` folders |
| an agent `.md` without frontmatter | skipped | not checked | **loaded** | not checked | not checked |

- Claude reads each skill folder's own `SKILL.md`, one level deep:
  `if(!Se.isDirectory()&&!Se.isSymbolicLink())return null;`. An agent whose frontmatter has no
  `name` is skipped: `if(!ve){if(!Se.name)return null;`.
- Codex collects every `SKILL.md` up to six levels down (`loader/mod.rs:24`,
  `MAX_SCAN_DEPTH: usize = 6`), matched by name only: `discovery.rs:144`,
  `if entry.path.basename().as_deref() == Some(SKILLS_FILENAME)`.
- Droid lists only folders and links in a skills folder,
  `filter((d)=>d.isDirectory()||d.isSymbolicLink())`, and recurses until a `SKILL.md`. It loads every
  `.md` in `droids/`, `filter((f)=>f.endsWith(".md"))`, naming one without frontmatter after its
  file: `name:u.name||$t.basename(a,".md")`.
- OpenCode loads root `.md` files as skills, with or without frontmatter
  (`core/src/config/plugin/skill-scan.ts:34`, `if (item.depth === 0)`), and `SKILL.md` up to six
  levels down (`:7`, `const MAX_DEPTH = 6`). Its `skills.mdx` says only `skills/*/SKILL.md`; the
  code wins. The same scan covers `.claude/skills` and `.agents/skills`.
- Pi collects root `.md` files in its own folders and `.md` files below the root in `.agents`
  folders (`dist/core/package-manager.js:258`,
  `((mode === "pi" && dir === root) || (mode === "agents" && dir !== root))`), and keeps one only
  with a description (`dist/core/skills.js:233`, `if (!isDeclaredSkill && !hasDescription) {`).

So a loose file is unreported in a Claude, Codex or Droid skills folder, in OpenCode's and Pi's own
only when it is not a `.md`, and in `.agents/skills`, where Pi reads no root file, when OpenCode
would not load it either; a folder holding no `SKILL.md` is unreported everywhere except as a folder of
`.md` files in an `.agents/skills` folder, which Pi reads; and an agent file without frontmatter is
unreported only in Claude's agents folder. Each harness reading the folder must ignore the entry, so
`.agents/skills` counts Codex, OpenCode and Pi, and Claude's skills folders count OpenCode too when
it is selected: its compatibility scan runs the same skill scan over each Claude and `.agents`
root's `skills` (`core/src/config/plugin/compatibility.ts:43`,
`[...roots.claude, ...roots.agents].map((root) => path.join(root, "skills"))`), so a root `.md` in
`.claude/skills` is an OpenCode skill. In global scope the scan follows a link at the top
of the folder, which init's de-link leaves for each entry it does not write.

Pi also accepts extra skill directories in settings, and documents `~/.claude/skills` and
`~/.codex/skills` as the intended values.

## agents

Subagents: a named prompt with its own model that the main agent delegates to.

| harness | global | project | format | identity |
|---|---|---|---|---|
| Claude | `~/.claude/agents/` | `.claude/agents/` | Markdown + frontmatter | `name` |
| Codex | `~/.codex/agents/` | `.codex/agents/` | TOML, body in `developer_instructions` | `name` |
| Droid | `~/.factory/droids/` | `.factory/droids/` | Markdown + frontmatter | `name`, file name if absent |
| OpenCode | `~/.config/opencode/agents/` | `.opencode/agents/` | Markdown + frontmatter | file name |
| Pi | `~/.pi/agent/agents/` | `.pi/agents/` | Markdown, **`pi-subagents` package** | `name` |

Verified 2026-10-13 against each harness's source or binary; the quotes are in
[models.md](models.md). Pi core has no subagents: these paths are read by the `pi-subagents`
package (nicobailon), which also reads `~/.agents/` and a project's legacy `.agents/`, and skips
everything under `.agents/skills/` so the skills loadout writes there are not read as agents.

Codex, OpenCode and `pi-subagents` read subdirectories of their agents folder; Droid's 0.240.1
loader does not (`readdir(t)).filter((m)=>m.endsWith(".md"))`); Claude's was not checked. loadout
writes one file per agent at the top level, named after the agent, so a name and its file name
always agree. That matters for Droid in particular: the same binary's save routine writes
`${name}.md` and unlinks other `.md` files (*"Failed to delete orphaned droid file"*); which actions
reach it was not established.

## module config

Distinct from both plugins (enablement) and settings (the harness's own file): the
configuration an installed module reads for itself. Pi fixes the directory and leaves the
filename to each module, so there are two shapes in use and neither is derivable from a
module's name. Enumerated, with the verified negatives, in
[module-config.md](../tech/module-config.md); loadout renders it at global scope for Claude, Droid,
OpenCode and Pi.

## Managed / enterprise tier

| harness | path | evidence |
|---|---|---|
| Claude | `/Library/Application Support/ClaudeCode/` | 103 `managed-settings` references |
| OpenCode | `/Library/Application Support/opencode/` | path present in bundle |
| Droid | not verified | Factory documentation and Droid 0.218.2 inspection did not establish this tier |
| Codex | none | 0 references, no `/Library` path |
| Pi | none | 0 references |
| Antigravity | none | 0 references |

Only Claude has an explicit managed-settings mechanism. OpenCode has the directory but no
`managed-settings`-style naming, so what it reads there is unverified.

## Not verified

Each is a real gap, not a judgement that the feature is absent:

- `~/.gemini/settings.json` schema — the file was empty on this machine, and its relationship to
  `~/.gemini/antigravity-cli/settings.json` is unknown.
- Plugin **enablement** mechanism for Antigravity. It has a marketplace and did not reveal how a
  plugin is switched on. (Codex's was established on 2026-08-10 and is in the plugins table
  above.)
- What OpenCode reads from `/Library/Application Support/opencode/`.
- Project-scope paths for mcp on Pi and Antigravity, and for hooks on Codex, OpenCode and Pi.
- Whether Codex's `~/.agents/plugins/` is read at global scope or only resolved as a marketplace
  script path.
- Droid's machine-wide managed tier. Factory documents an org-managed settings layer
  ([hierarchical settings](https://docs.factory.ai/docs/enterprise/hierarchical-settings-and-org-control)),
  but neither that page nor the 0.218.2 CLI established the on-disk path it occupies.
- Pi's rows reflect 0.80.10 on disk; the running binary reports 0.84.1.
