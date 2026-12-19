---
title: Configuring your harnesses
description: Learn where instructions, permissions, skills, tools, settings, hooks, plugins, and module files belong.
---

# Put each kind of configuration in its source

A **slice** is one kind of harness configuration. Instructions, permissions, skills, MCP servers,
and settings each have their own source shape.

Start with [global setup](global.md) or [project setup](projects.md), then add the slices you need.
The [support table](../reference/harnesses.md) shows which harnesses and scopes receive each one.

## Instructions

Global fragments live under a source's `instructions/` directory. Select their order in the
global manifest:

```toml
[claude]
instructions = ["workflow", "testing"]
```

The source `init global` writes, named `migrated`, has no `use` list and so offers every
category; a source with a `use` list offers only the categories it names. When several sources
offer one fragment name, qualify it with the source, for example `migrated/workflow`.

Project fragments live in `loadout/instructions/`; their order belongs in
`loadout/config.toml`. See [composition](composition.md).

## Permissions

Put shared shell and MCP tool-approval rules in `permissions.toml`:

```toml
[shell]
allow = ["git status", "git diff"]
ask = ["git commit"]
deny = ["git push"]

[mcp]
allow = ["docs/search"]
ask = ["docs/update"]
```

MCP entries use `server/tool` or `server/*`. Check the
[portability notes](../reference/harnesses.md#permission-portability) when rules overlap.

The project version is `loadout/permissions.toml`. Personal project rules go in a
[stealth source](stealth.md) that targets the repository.

`[shell] default = "ask"` specifies the fallback decision for OpenCode, Pi and Devin. Claude's
default mode is a native setting; Codex's approval policy is separate; Droid uses session
autonomy.
A bare `"*"` permission entry is rejected. See the
[permissions syntax](../reference/configuration.md#permission-rules).

## Skills

Add a skill tree under the source:

```text
skills/review/
├── SKILL.md
└── references/
    └── conventions.md
```

For a project, use `loadout/skills/review/`. The directory itself declares the skill.
Global harness blocks can opt out with `skills = false`. A file directly in `skills/` is not a
skill: `sync` and `check` name it and skip it, except `README.md` and dotfiles, which they skip
without a word.

Loadout supports harness-specific content inside skill Markdown:

```markdown
::: claude
Use the Claude-specific workflow here.
:::

::: opencode
Use the OpenCode-specific workflow here.
:::

::: !claude
Use this everywhere except Claude.
:::
```

A `!` before a name inverts the section: `::: !claude !codex` reaches every harness but those two.
One marker uses plain names or `!` names, never both.

Keep supporting files in the same tree. They travel with the skill. Project skills render to
`.claude/skills/` for Claude, `.agents/skills/` for Codex and Antigravity and `.factory/skills/` for Droid.
Cursor, Devin, OpenCode and Pi read `.agents/skills/` too, so when Codex or Antigravity is selected and they would
get the same bytes, the skill is written there once for all of them; otherwise they get
`.cursor/skills/`, `.devin/skills/`, `.opencode/skills/` and `.pi/skills/`.

For the bundled configuration skill, see [global setup](global.md#configure-through-your-agent).

### Share a block of Markdown

Put a block that several skills use in `partials/review-grading.md` in the source. In a
project, put the file at `loadout/partials/review-grading.md`. Add this line wherever each
skill needs the block.

```markdown
--8<-- "review-grading.md"
```

Use the same line in a subagent body to share the block with it. Put any skill-specific
paragraphs above or below the include. Run `loadout check` to preview which generated files
will change, then `loadout sync`. See the [partials reference](../reference/configuration.md#partials)
for lookup paths and syntax.

## Agents

A subagent is one Markdown file: `agents/<name>.md` in a global source, or
`loadout/agents/<name>.md` in a project. The file name is the agent's name.

```markdown title="agents/reviewer.md"
---
description: Reviews a diff for defects.
model:
  claude: sonnet
effort: high
---

Review the staged diff.
```

The body becomes the agent's instructions, with `::: <harness>` sections as in a skill. `model`
is `inherit` or a map per harness; a harness it leaves out inherits. `effort` runs from `off` to
`max` and is translated to each harness's own scale; a harness without that level gets the
nearest lower one, or none, and `sync` prints a note saying so.

Every configured harness receives it: Claude in `agents/`, Codex as a TOML file in `agents/`,
Cursor and Devin in `agents/`, Droid in `droids/`, OpenCode in `agents/`, and Pi in `agents/` for the `pi-subagents` package,
which Pi needs installed. The [support table](../reference/harnesses.md) lists the paths at
both scopes. In a global manifest the slice is automatic; opt a harness block out with
`agents = false`. Removing or renaming the file retires the old agent everywhere.

## MCP server definitions

Server definitions live in `mcp.toml`, distinct from tool-approval policy in
`permissions.toml`:

```toml title="mcp.toml"
[docs]
transport = "http"
url = "https://mcp.example.com"
auth_env_var = "DOCS_API_TOKEN"

[local-tools]
transport = "stdio"
command = "my-mcp-server"
args = ["--stdio"]
```

Use your actual server URL or command. `auth_env_var` is the environment variable's name,
not the secret value.

At project scope, the file is `loadout/mcp.toml`. Claude receives `.mcp.json`, Cursor receives
`.cursor/mcp.json`, Devin receives `.devin/mcp_config.json`, Droid receives `.factory/mcp.json`, OpenCode receives its `mcp` configuration key, and Pi receives
`.pi/mcp.json`, which it reads once you trust the project.

At global scope, Loadout writes the selected harness's server configuration, including Claude's
`.claude.json` and the owned server tables in Codex's `config.toml`.

## Native settings and defaults

JSON settings fragments belong under `settings/`. For example:

```json title="settings/claude.json"
{
  "permissions": {
    "defaultMode": "default"
  }
}
```

Select the fragment:

```toml
[claude]
settings = "claude"
```

Claude, Droid, and OpenCode carry native settings alongside rendered slices. Antigravity, Cursor and Devin set
the keys a fragment names in a file their CLI also writes; see
[Devin settings](../reference/configuration.md#devin-settings). Codex top-level
settings use a separate, explicitly selected `defaults` slice:

```json title="defaults/codex.json"
{
  "model_reasoning_effort": "high"
}
```

```toml
[codex]
defaults = "codex"
```

The keys and values inside these fragments follow the harness's schema. Loadout records owned
key names beside fragments when needed so removing a previously managed key removes it from
the destination too. Keep those records with the source.

## Hooks

Select JSON hook fragments from `hooks/`:

```toml
[claude]
hooks = ["session"]

[codex]
hooks = ["session"]
```

A fragment uses event names and hook definitions:

```json title="hooks/session.json"
{
  "SessionStart": [
    {
      "hooks": [
        {
          "type": "command",
          "command": "printf ready"
        }
      ]
    }
  ]
}
```

Claude, Codex, and Droid receive native hook configuration. Cursor receives its own `hooks.json`,
translated the way Cursor translates Claude's hooks. Devin receives Claude's shape with tool
matchers translated to Devin's tool names, in the `hooks` key of its `config.json` and in a
project's `.devin/hooks.v1.json`. OpenCode and Pi receive generated adapters
for supported command hooks. Event mapping and payload differences matter, so test hooks in
each harness you enable. Hook scripts can travel through module configuration.

Antigravity uses a named hook with native matchers. In a project, place the named
hooks under `antigravity` in `loadout/hooks.json`. In a global hooks fragment selected by
`[antigravity]`, use the named hooks directly, without the outer `antigravity` key.
This project example runs before a shell command:

```json
{
  "antigravity": {
    "review": {
      "PreToolUse": [
        {
          "matcher": "run_command",
          "hooks": [{"type": "command", "command": "./loadout/review.sh"}]
        }
      ]
    }
  }
}
```

## Plugins

A global `plugins/` fragment declares enablement and package references:

```json title="plugins/tools.json"
{
  "plugins": {
    "my-tools": {
      "marketplace": "my-marketplace",
      "source": "git:github.com/example/my-tools"
    }
  }
}
```

Replace the example identifiers with an installed plugin and its actual marketplace/source,
then select the fragment:

```toml
[claude]
plugins = "tools"

[pi]
plugins = "tools"
```

Claude, Codex, and Droid render marketplace-based enablement. Pi renders package references.
Add `"enabled": false` to a reference to switch the plugin off: Claude and Droid record it as off,
and Codex and Pi leave it out.
Installing packages and registering Claude marketplaces remain part of your harness setup.

OpenCode plugin files go through module configuration rather than this enablement slice.

## Module configuration and scripts

Place a file at its required relative path under `module-config/<harness>/`:

```text
module-config/
├── claude/hooks/session.sh
├── opencode/plugins/my-plugin.ts
└── pi/extensions/my-extension/config.json
```

Loadout copies it beneath the corresponding global harness directory, preserving bytes and
executable permissions. The consuming module determines the filename.

The slice is automatic for Antigravity, Claude, Cursor, Devin, Droid, OpenCode, and Pi; opt out with
`module-config = false`.
Files must not collide with another slice's output.
