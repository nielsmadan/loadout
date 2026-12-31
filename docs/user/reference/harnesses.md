---
title: Harness support
description: What this version of Loadout renders for Antigravity, Claude Code, Codex, Cursor CLI, Devin CLI, Factory Droid, OpenCode, and Pi, including portability limits.
---

# Harness support

Loadout targets Antigravity, Claude Code, Codex, Cursor CLI, Devin CLI, Factory Droid, OpenCode, and Pi. These tables describe **what Loadout
renders**, not the complete capability of each harness.

They are checked against this project's
[global preset](https://github.com/nielsmadan/loadout/blob/main/src/loadout/harnesses.py) and
[project preset](https://github.com/nielsmadan/loadout/blob/main/src/loadout/project.py).
An absent output is an implementation limit of Loadout.

## Global scope

| Configuration | Claude Code | Codex | Cursor CLI | Devin CLI | Factory Droid | OpenCode | Pi | Antigravity |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Instructions | Yes | Yes | The rule `~/.cursor/rules/loadout.mdc` | Yes | Yes | Yes | Yes | `~/.gemini/config/AGENTS.md`, [split when too long](#antigravity) |
| Shell permissions | Yes | Yes | `permissions` in `cli-config.json` | `permissions` in `config.json` | Yes | Yes | Permission extension | Global `permissions` |
| MCP tool policy | Yes | Yes, with server config | Yes, in the permission lists | Yes, in the permission lists | Not rendered | Yes | Permission extension | `mcp(server/tool)` |
| MCP server definitions | Yes | Yes | Yes | Yes | Yes | Yes | Yes | `mcp_config.json` |
| Skills | Yes | Yes | Yes | Yes | Yes | Yes | Yes | `~/.gemini/config/skills/` |
| Agents | `~/.claude/agents/` | `~/.codex/agents/`, as TOML | `~/.cursor/agents/` | `~/.config/devin/agents/` | `~/.factory/droids/` | `~/.config/opencode/agents/` | `~/.pi/agent/agents/`, read by `pi-subagents` | `~/.gemini/config/agents/` |
| Native settings | JSON settings | Defaults slice | Named keys in `cli-config.json` | Named keys in `config.json` | JSON settings | JSON settings | JSON settings with plugins selected | Named keys in `settings.json` |
| Hooks | Native document | Native document | Native document | `hooks` in `config.json` | Native document | Command-hook adapter | Command-hook adapter | Named native hooks |
| Plugin declarations | Marketplace enablement | Enablement and registrations | Not rendered | Not rendered | Enablement and registrations | Plugin files via module-config | Package references | Not rendered |
| Module files | Yes | Not rendered | Yes | Yes | Yes | Yes | Yes | Yes |

Pi needs the permission extension, pi-permission-system, to apply the generated permissions.
Loadout renders configuration; it does not install that extension.

Loadout renders Pi's MCP servers and policy for Pi's built-in MCP. `pi-mcp-adapter` is not
supported in 1.0: when installed it replaces the built-in, so Pi does not read the servers
loadout writes, and the policy does not govern the adapter's tool.

Claude's global MCP servers are written into the owned `mcpServers` key in `.claude.json`.
Codex's server definitions and policy share the owned `mcp_servers` tables in `config.toml`.
Unrelated state in those co-owned files is preserved.

## Project scope

| Configuration | Claude Code | Codex | Cursor CLI | Devin CLI | Factory Droid | OpenCode | Pi | Antigravity |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Instructions | `CLAUDE.md` | `AGENTS.md` | `AGENTS.md` | `AGENTS.md` | `AGENTS.md` | `AGENTS.md` | `AGENTS.md` | `AGENTS.md` |
| Shell permissions | Yes | Yes | `.cursor/cli.json` | `.devin/config.json` | Yes | Yes | Permission extension | Not rendered |
| MCP tool policy | Yes | Not rendered | Yes, in `.cursor/cli.json` | Yes, in `.devin/config.json` | Not rendered | Yes | Permission extension | Not rendered |
| MCP definitions | `.mcp.json` | Not rendered | `.cursor/mcp.json` | `.devin/mcp_config.json` | `.factory/mcp.json` | `opencode.json` | `.pi/mcp.json`, read once the project is trusted | `.agents/mcp_config.json` |
| Skills | `.claude/skills/` | `.agents/skills/` | `.cursor/skills/`, or shared `.agents/skills/` | `.devin/skills/`, or shared `.agents/skills/` | `.factory/skills/` | `.opencode/skills/`, or shared `.agents/skills/` | `.pi/skills/`, or shared `.agents/skills/` | `.agents/skills/` |
| Agents | `.claude/agents/` | `.codex/agents/`, as TOML | `.cursor/agents/` | `.devin/agents/` | `.factory/droids/` | `.opencode/agents/` | `.pi/agents/`, read by `pi-subagents` | `.agents/agents/` |
| Hooks | Not rendered | Not rendered | `.cursor/hooks.json` | `.devin/hooks.v1.json` | `.factory/hooks.json` | Not rendered | Not rendered | `.agents/hooks.json` |
| Plugin declarations | Not rendered | Not rendered | Not rendered | Not rendered | `.factory/settings.json` | Not rendered | Not rendered | Not rendered |

Codex and Antigravity share `.agents/skills/`. If both receive a skill, its rendered
bytes must match. Cursor, Devin, OpenCode and Pi can share this copy too. A harness with
a different rendering and its own skills folder can use that folder.

`loadout/settings/claude.json`, `devin.json`, `droid.json` and `opencode.json` supply the native
settings keys of `.claude/settings.json`, `.devin/config.json`, `.factory/settings.json` and
`opencode.json` that no slice writes. Project scope has no output for Codex defaults, Pi settings
or module files. Project kits contribute permissions, instructions, skills, MCP definitions, hooks
for Antigravity, Cursor, Devin and Droid, and Droid's plugins.

## Stealth scope

A [stealth source](../guides/stealth.md) renders instructions, MCP servers and skills for
all eight harnesses, plus permissions for all except Antigravity, into repositories that have not adopted loadout. In a repository that has, the
project's sync renders the same source as a personal tier. Nothing else is rendered. Codex gets MCP
servers there, which project scope does not render. The files are in the
[destination table](configuration.md#destinations).

## Permission portability

| Behavior | Claude Code | Codex | Cursor CLI | Devin CLI | Factory Droid | OpenCode | Pi | Antigravity |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Native decision order | Deny, ask, allow | Most restrictive | Deny over allow, no ask list | Deny, ask, allow; an allow as specific as an ask beats it | Native lists | Last match | Last match | Deny, ask, allow |
| Command matching | Patterns | Literal prefixes | Word prefixes and globs | Word prefixes and exact commands | Literal list entries | Globs | Globs | Word prefixes |
| Loadout trailing shell globs | Rendered | Skipped | Rendered; a deny glob past the first word widened, reported | Allow skipped; ask and deny widened to the words before `*`; reported | Skipped and reported | Rendered | Rendered | Allow skipped, ask and deny widened or refused |
| Loadout exact shell entries (`=`) | Rendered | Allow and ask omitted, deny widened, reported | Rendered as `cmd:args` | Rendered as `ExecExact(…)` | Allow and ask omitted, deny widened, reported | Rendered | Rendered | Prefix limitations apply |
| Loadout shell catch-all | Native settings instead | Separate approval setting | `approvalMode` instead | Rendered as `Exec(*)`; `deny` as ask | Session autonomy instead | Rendered | Rendered | `command(*)` when compatible with explicit rules |

Loadout expands bare commands where a harness needs a second rule for arguments and emits
rules in the order required by last-match matchers. It cannot make every matcher equivalent.

Allowing a command that launches other commands, such as a shell interpreter, can make narrower
deny rules ineffective. Review broad permissions using the harness's actual enforcement model.

The [maintainer's matching research](https://github.com/nielsmadan/loadout/blob/main/docs/reference/overview.md)
records the version-specific evidence and detailed examples.

## Antigravity

Use `agy` 1.6.0 or later. Set `harnesses = ["antigravity"]` in a project. With Codex,
use `harnesses = ["antigravity", "codex"]` and keep shared skill variants identical.
Review project hooks before opening a checkout. Headless runs can execute hooks even
before you trust the workspace. Project agents may require trust. To verify MCP startup,
check the running session. In 1.6.1, `agy mcp list` showed only the global server even
when both servers started.

Antigravity reads only the first 24,000 bytes of an instruction file and drops the rest
without an error, and all its active rules share a budget of 20,000 tokens, past which it
replaces the largest files with their bare paths. In `agy` 1.6.2 a file counted as its bytes
divided by three, rounded up — a file in `rules/` without its YAML frontmatter — and a
project's `AGENTS.md` counted towards the budget too.

Loadout splits the global instructions between source fragments when they are too long for
one file, over `~/.gemini/config/AGENTS.md`, then `GEMINI.md`, then `rules/loadout-01.md` and
so on. Each file takes whole fragments, in order, until the next one does not fit; cutting
elsewhere could separate a rule from its heading. In `agy` 1.6.2, `AGENTS.md` and `GEMINI.md`
load before a project's instructions and the `rules/` files after them, so a source that
needs a third file has its last fragments read after the project's. A `GEMINI.md` that is
already taken is refused rather than skipped for `rules/`, since skipping it would reorder
the text.

Loadout refuses, before anything is written:

- a project's `AGENTS.md` past the byte limit, when Antigravity is one of the project's
  harnesses. It can be shared with other harnesses, so it is never divided: shorten it,
  move detail into a skill, or leave Antigravity out of the project's `harnesses`
- a global fragment too large for a file of its own: divide the source into smaller
  fragments and list them in order
- global files Loadout renders that together exceed the budget: shorten what they are
  rendered from, or move detail into a skill

Files Loadout did not write, `~/.gemini/AGENTS.md` and `~/.gemini/GEMINI.md` included, get a
note from `sync` and `check` when they pass a limit, if the source writes Antigravity
instructions. No single render can compare the global files with a project's, so leave room
for the project's instructions yourself.

Use [global settings](configuration.md#antigravity-settings) for the model and review mode.
An anchored command regex can still allow extra arguments. Project permissions live under
`~/.gemini/config/projects/` on each machine. Manage plugin enablement in Antigravity,
which maintains its own `config.json`.

## OpenCode skills

OpenCode also discovers Claude skill directories by default. When Loadout renders different
skill content for each harness, disable that overlapping discovery in your shell:

```sh
export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1
```

Add the setting to your shell configuration and start a new session. Loadout's `check` command
reports when neither this variable nor the broader `OPENCODE_DISABLE_CLAUDE_CODE` is enabled.

OpenCode also scans `.agents/skills/`, where a project's Codex skills land. When a project skill's
Codex and OpenCode variants differ, also set:

```sh
export OPENCODE_DISABLE_EXTERNAL_SKILLS=1
```

`check` reports a differing project skill while this variable is unset. Restricting the skill's
`agents` so that only one of the two gets it also clears the report.

## Cursor CLI

Cursor's global permissions live in `cli-config.json`, a file the CLI also fills with its own
defaults and state. Loadout owns its `permissions` key, plus the keys a `settings` fragment names
(`approvalMode`, `sandbox.mode`, the default model), and leaves the rest alone; see
[Cursor settings](configuration.md#cursor-settings). Cursor has no ask list: an `ask` falls to
Cursor's `approvalMode`, and an allow that would cover an ask is left out so the command still
prompts. `sync` reports both.

Cursor has no global instructions file. Loadout writes the rule `~/.cursor/rules/loadout.mdc`,
which Cursor applies to every workspace under the home folder, because it reads `.cursor/rules/`
in each folder above the workspace.

By default Cursor also reads Claude's and Codex's skills, agents and hooks, and a project's
`CLAUDE.md`. Loadout writes Cursor's own copies, so with Claude selected too Cursor can see a skill
twice. Hooks are written the way Cursor itself translates Claude's, so Cursor drops the imported
duplicate. To stop the import, turn off **Include Third-Party Plugins, Skills, and Other Configs**
in Cursor's settings.

## Devin CLI

Devin keeps its global permissions, hooks and settings in one `config.json`, which the CLI also
writes its own keys into. Loadout owns the `permissions` and `hooks` keys, plus the keys a
`settings` fragment names, such as `permission_mode`, `agent.model` or `read_config_from`, and
leaves the rest alone. It reads the file as plain JSON, so a comment in `config.json` makes `sync`
refuse.

Devin matches a command by whole words from its start and has no globs. An allow glob is left out,
and an ask or deny glob is widened to the words before its `*`. Devin lets an allow at least as
specific as an ask override it, so Loadout leaves such an allow out and the command still prompts.
`sync` reports each of these.

In Devin 3000.14, a project deny or ask does not apply where your own `config.json` allows the same
call, or while it sets `permission_mode` to `dangerous`. Loadout still writes the project file,
since it binds for anyone without that allow, and project `sync` names each rule your config
overrides.

Hooks keep Claude's shape. Claude's tool names in a matcher become Devin's, so `Bash` becomes
`^exec$`. An `http` hook, and a matcher on an event that has no tool, are left out and reported. A
hook that uses a `$CLAUDE_*` variable is refused, since Devin sets `DEVIN_PROJECT_DIR` instead.
Agents carry no effort, and their model names are Devin's, such as `swe` or `opus`.

By default Devin also reads `~/.claude/CLAUDE.md`, Claude's skills and hooks, and Codex's and
Cursor's skills folders. Loadout writes Devin's own copies, so with Claude selected too Devin can
see instructions, skills and hooks twice, and `sync` says so. To stop the Claude import, turn it
off in a Devin settings fragment, `settings/devin.json` selected by `settings = "devin"` under
`[devin]`, or `loadout/settings/devin.json` in a project:

```json
{ "read_config_from": { "claude": false } }
```

Devin then no longer reads a project's `CLAUDE.md` either.

## Global destination roots

| Harness | Default directory | Relocation variable |
| --- | --- | --- |
| Claude Code | `~/.claude/` | `CLAUDE_CONFIG_DIR` |
| Codex | `~/.codex/` | `CODEX_HOME` |
| Factory Droid | `~/.factory/` | `FACTORY_HOME_OVERRIDE` |
| OpenCode | `~/.config/opencode/` | `XDG_CONFIG_HOME` |
| Cursor CLI | `~/.cursor/` | `CURSOR_CONFIG_DIR`, for `cli-config.json` only |
| Antigravity | `~/.gemini/config/`, `~/.gemini/antigravity-cli/` | Fixed under the home directory |
| Devin CLI | `~/.config/devin/` | `XDG_CONFIG_HOME` |
| Pi | `~/.pi/agent/` | `PI_CODING_AGENT_DIR` |

Claude's global MCP file defaults to `~/.claude.json`. With CLAUDE_CONFIG_DIR set, Loadout
places `.claude.json` under that directory, alongside the relocated configuration.

For OpenCode, XDG_CONFIG_HOME is the parent configuration directory. Loadout appends
`opencode/`. `OPENCODE_CONFIG_DIR` is a different mechanism and does not relocate these
Loadout destinations. Devin works the same way: Loadout appends `devin/` to XDG_CONFIG_HOME.

For Cursor, `CURSOR_CONFIG_DIR` moves only `cli-config.json`; unset, Cursor uses
`$XDG_CONFIG_HOME/cursor/` when XDG_CONFIG_HOME is set, and Loadout follows it. Cursor keeps
`mcp.json`, `hooks.json`, `skills/` and `agents/` in `~/.cursor/` regardless, and so does Loadout.

For Droid, `FACTORY_HOME_OVERRIDE` is the parent home directory. Loadout appends `.factory/`.
