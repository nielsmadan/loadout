---
title: Configuration files
description: The machine configuration, the global manifest, project configuration, stealth sources, the permissions format, and the source layouts.
---

# Configuration files

Loadout uses TOML for source selection and permission rules, Markdown for instructions, skills and
subagents, and JSON for native configuration fragments. This page is the schema. What `sync` does
with the files it writes is described in [project setup](../guides/projects.md) and in the
[sync reference](https://github.com/nielsmadan/loadout/blob/main/docs/tech/sync.md).

## Machine configuration

```toml title="~/.config/loadout/config.toml"
source = "~/agent-config/loadout"
profile = "default"
harnesses = ["claude", "codex"]
```

When `XDG_CONFIG_HOME` is set, the location is `$XDG_CONFIG_HOME/loadout/config.toml`.

| Key | Meaning |
| --- | --- |
| `source` | Required. The directory holding the global `loadout.toml`; absolute or `~/`, and it must exist. A relative path is an error, since it would register whatever folder a command runs in |
| `profile` | Optional. The active profile at the registered source; without it, `default` |
| `harnesses` | Optional. The harnesses a fresh `init project` and `stealth init` select when no `--harness` is given. Non-empty, no duplicates, supported names only |

Any other key is an error, so a typo fails loudly. `loadout init global` writes this file;
the folder it names is the one source that may render global scope. A `--harness` given to
`init project` overrides the `harnesses` default, and an existing project keeps the harnesses in its
own config.

A missing machine config is not an error: the machine has no global scope, which is correct for
someone who only uses project scope.

The file is machine state: never version-controlled and never generated. It is not the only thing
loadout keeps on the machine. `sync` records what it wrote, per root, in
`$XDG_CONFIG_HOME/loadout/written/` (a stealth source's own record is in `stealth-written/`, and the
stealth sources themselves are registered in [`stealth.toml`](#stealthtoml); a
[named target's](#named-targets) record is in `target-written/`), and init's backups and a refused sync's full diff,
`sync-abort.diff` (`sync-abort-<name>.diff` for a target), and the lock files sync takes, in `stealth-locks/`, live under
`$XDG_STATE_HOME/loadout/` (`~/.local/state/loadout/` when unset).
None of it is stamped into a generated file
([0008](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0008-generated-files-carry-no-machine-state.md);
see also [0010](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0010-a-machine-config-locates-the-global-source.md)
and [0021](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0021-global-init-records-project-harness-defaults.md)).
A destination template also reads environment variables at render time; see
[destination templates](#destination-templates).

## Named targets

A named target is a second global configuration on the same machine, with its own source,
profile and harness homes. It does not replace the machine configuration's source, and nothing
switches between them: each run names the one it means.

```toml title="~/.config/loadout/targets.toml"
[targets.work]
source = "~/agent-config/work"
profile = "default"

[targets.work.env]
CLAUDE_CONFIG_DIR = "~/agent-homes/work/claude"
CODEX_HOME = "~/agent-homes/work/codex"
PI_CODING_AGENT_DIR = "~/agent-homes/work/pi"
```

The file sits beside `config.toml`. Run `loadout sync --target work` and
`loadout check --target work`; see [named targets](../guides/global.md#named-targets).

| Key | Meaning |
| --- | --- |
| `source` | Required. The directory holding the target's `loadout.toml`; absolute or `~/`, with no `..` |
| `profile` | Optional; without it, `default`. The machine configuration's `profile` does not apply |
| `env` | Required and non-empty. The harness homes the target writes, each absolute or `~/`, with no `..` |

A target name is 1 to 64 lowercase letters, digits, `_` or `-`, starting with a letter or
digit. `env` takes only the variables that move a harness's home: `CLAUDE_CONFIG_DIR`,
`CODEX_HOME`, `PI_CODING_AGENT_DIR`, `CURSOR_CONFIG_DIR`, `XDG_CONFIG_HOME` (OpenCode and
Devin) and `FACTORY_HOME_OVERRIDE` (Droid, whose home is `.factory` inside it). A target run
ignores these variables as the shell has them set, and resolves every other variable as usual.
Start each harness with the same values, or it will not read what the target wrote.

A target writes only inside the homes it names. A source that renders anywhere else is refused
before anything is written, so give a variable for every harness the source declares.
Antigravity, and Cursor's rules, skills, agents, hooks and MCP servers, have fixed homes, so a
target cannot include them.

Global runs also refuse when `XDG_CONFIG_HOME` selects a loadout folder other than
`~/.config/loadout` while the `targets.toml` there declares targets, as in a target's own
session. Unset it (`env -u XDG_CONFIG_HOME`), or keep the declarations in one folder.

A target run needs to see where the default configuration writes. It refuses when one of
these variables points into a target's home, as in a shell or agent session started with a
target's values, since that may also be where the default really writes. Run it with the
default's own values; when the default uses the usual homes, unset them:

```sh
env -u CLAUDE_CONFIG_DIR -u CODEX_HOME loadout sync --target work
```

It also refuses when the default configuration does not render, so fix that first. A
registered source that has moved or lost its `loadout.toml` does not block a target, as long as
no harness home the default may use and nothing it has recorded overlaps the target's homes.

No home may overlap another target's home, any target's source, the registered source, a
harness's usual home (such as `~/.claude` or `~/.config/opencode`) or loadout's own folders,
including by way of a symlink. The default
configuration may not write inside a target's home either, and a harness home it writes into,
relocated by a variable, may not contain a target's home. These checks run before anything is
written, `--force` does not override them, and an invalid `targets.toml` stops the default
`sync` too.

A record that cannot be read refuses the runs that would have to stay out of what it names.
Delete it only if its configuration no longer writes there. A target is known by its name:
renaming or removing one leaves its files and `target-written/<name>.json`, which you delete by
hand.

## Global manifest

A global source contains `loadout.toml`:

```toml
[[source]]
name = "personal"
path = "."

[all]
instructions = ["workflow"]

[claude]
settings = "claude"

[codex]
defaults = "codex"

[opencode]
[pi]
```

This example also requires `instructions/workflow.md`, `settings/claude.json`, and
`defaults/codex.json` in the source. Remove a named selection if you do not need it.

A `loadout.toml` renders only from this machine's registered source, the directory the machine
config names, or through `--target` from the source a [named target](#named-targets) declares.
Anywhere else, a project included, a root `loadout.toml` is refused with exit 3
before anything is read or written, so a cloned repository or a pull request cannot write under
your home directory
([0031](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0031-global-scope-renders-only-from-the-registered-source.md)).
A top-level key the manifest does not read, whether a table or a value, is refused by name.

A manifest needs at least one `[[source]]` and at least one target: a harness block such as
`[codex]`, an `[instructions.<name>]` target or a `[permissions.<name>]` target. With none, it is
refused with `no [<harness>], [instructions.<harness>] or [permissions.<name>] targets declared`.

### Source entries

| Field | Meaning |
| --- | --- |
| `name` | Name used to qualify fragments and kits, as `name/fragment` |
| `path` | Source directory: absolute, `~/`, or relative to the manifest. It must exist |
| `use` | Optional list of the categories this source contributes; without it, every category |
| `overrides` | Optional table of skills, agents or module files this source replaces in an earlier one |

The categories `use` accepts are `instructions`, `settings`, `permissions`, `hooks`, `mcp`,
`plugins`, `defaults`, `skills`, `agents`, `module-config` and `kits`.

Loadout does not fetch, version or distribute a source. Getting a shared repository onto your disk
is git's job.

### Several sources

`[[source]]` is an ordered list:

```toml
[[source]]
name = "company"          # a repo you cloned; loadout never fetches it
path = "~/src/acme-loadout"

[[source]]
name = "me"
path = "."

[source.overrides]
skills = ["review"]
module-config = ["pi/extensions/status/config.json"]
```

- **Permissions** merge every contributing `permissions.toml`. A source without one contributes no
  rules, and when no source has one the permission outputs render as they would from an empty file.
  Merging is union with **deny wins**: a deny in any source beats an allow in any other, in either
  order. Order still matters for emission, since OpenCode and Pi resolve last-match-wins, so
  entries from earlier sources are emitted first.
- **`[shell] default`** resolves the same way: the strictest value any source states wins. A source
  that omits the key casts no vote, so it never tightens one that set it
  ([0016](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0016-a-catch-all-is-stated-only-where-the-document-carries-it.md)).
- **MCP server definitions** use the last source for each server name.
- **Named fragments** need a name only one source declares, or a `source/name` qualifier. An
  unqualified name that more than one source declares is refused, naming the candidates.
- **Skills, subagents and module files** need an explicit override to replace an earlier source's.
  Each override selects the replacing source's complete skill tree, agent file or module file. It
  must name an item this source offers and an earlier source also offers; an undeclared collision
  is an error. Module paths include the harness name. An override category must be in that
  source's `use`.

See [composition](../guides/composition.md) and the
[composition rules](https://github.com/nielsmadan/loadout/blob/main/docs/tech/composition.md).

### Harness blocks

A harness block names a harness and the slices it takes. Destinations come from a built-in preset,
so a manifest never spells out a machine path.

| Key | Value |
| --- | --- |
| `instructions` | Ordered list of Markdown fragment names |
| `settings` | JSON settings fragment name or ordered list; an error under `[codex]`, whose settings are `defaults` |
| `defaults` | Codex defaults fragment name or ordered list |
| `hooks` | Hook fragment name or ordered list |
| `plugins` | Plugin fragment name or ordered list, for supporting harnesses |
| `substitute` | Map from selected instruction name to replacement name |
| `exclude-skills` | Skills this harness does not get; see [skill policy](#skill-policy) |
| `preserve` | Foreign top-level keys to carry forward where the target supports them; an error under `[codex]`, where loadout already leaves the keys it does not own alone |
| `permissions`, `mcp-permissions`, `mcp`, `skills`, `agents`, `module-config` | Automatic; `true` is the same as leaving the key out, `false` opts out, and `permissions = []` (or `mcp-permissions = []`, `mcp = []`) selects no rules. Any other value, such as a list of names, is an error |

`[codex]` and `[pi]` with no keys are complete declarations. An unknown harness name, or a slice a
harness does not offer, is an error listing what is available.

**Automatic slices.** `permissions`, `mcp-permissions`, `mcp`, `skills`, `agents` and
`module-config` render without being asked for, for harnesses that offer them, because none has an
authoring decision to make. For the last three the directory is the declaration, so dropping a
tree in renders it. Any of them takes `= false` to opt out; an absent key, or `= true`, means automatic:

```toml
[codex]
skills = false
mcp = false
```

`permissions = []` keeps the permissions target but selects none of the source's rules, so its
lists render empty while the settings around them still render: an autonomous profile's
`settings.json` with no `deny` for the classifier to defer to. `permissions = false` instead stops
managing the file, and the settings riding on it go too. Antigravity manages its settings
independently, so a named settings fragment still applies with `permissions = false`.

**Named slices.** `instructions` must be named, since it needs an order and alphabetical is wrong.
`settings` must be named because it is an input rather than an output. `hooks` and `plugins` must
be named because which hooks run and which plugins are on are authoring decisions, so an absent key
means loadout does not manage them, not none. `defaults` must be named for the reason given under
[Codex defaults](#codex-defaults).

`[all]` supplies defaults to the harnesses you declared, so shared configuration is written once:

```toml
[all]
instructions = ["intro-shared", "web-fetching.shared"]

[codex]
[pi]
```

It does not declare harnesses: a harness still has to be named, or adding `[all]` would enable
every harness. Each harness's own key replaces the `[all]` default. A default a harness has no
slice for is ignored; a key a harness block names itself is still checked.

`substitute` swaps one fragment for another without restating a list, and works in
`[instructions.<name>]` targets too:

```toml
[claude]
substitute = { git-policy = "git-policy.autonomous" }
```

Nothing is inferred from a filename: `git-policy.autonomous.md` is just a name, and the swap is
declared where it applies. When two fragments of one instruction document bring the same heading,
`check` and `sync` print a note naming the heading and both fragments. It never fails either
command.

### Hooks and plugins

`hooks` and `plugins` take fragment names, resolved as `<source>/hooks/<name>.json` and
`<source>/plugins/<name>.json` and deep-merged in order: maps merge key by key, lists concatenate,
and `null` removes. A plugin reference takes `enabled = false` to switch it off, so a profile
switches one off with a one-key fragment overlay instead of restating a list:
`{"plugins": {"my-tools": {"enabled": false}}}`. Claude and Droid render it as `false`; Codex and
Pi leave the plugin out. See [plugins](https://github.com/nielsmadan/loadout/blob/main/docs/tech/plugins.md)
for what a plugin reference holds and what each harness makes of it.

Pi's plugin declaration shares `settings.json` with `lastChangelogVersion`, a cursor Pi updates
after upgrades. The built-in Pi preset preserves that live key; it does not belong in a settings
fragment, and loadout refuses a fragment that tries to manage it. Pi's `settings` fragments are
written only through that document, so they render only when `[pi]` declares `plugins`, even as
`plugins = []`. `settings` under `[pi]` without `plugins` is a configuration error, exit 3, in
every command that reads the manifest. A `settings` list in `[all]` does not count: it reaches Pi
only when `[pi]` declares `plugins`.

### Module configuration

`module-config` carries a module's own content: Pi's `pi-statusline.json`, a Claude hook script
the `hooks` slice names by path, an OpenCode plugin's `.ts` file. Files under
`<source>/module-config/<harness>/` are copied verbatim to the same relative path beneath that
harness's config directory, keeping the module's formatting and any executable bit. The path is
authored rather than derived because it has to be: `pi-subagents` reads
`extensions/subagent/config.json`. Module configuration renders for Antigravity, Claude, Cursor, Devin, Droid,
OpenCode and Pi. See [module config](https://github.com/nielsmadan/loadout/blob/main/docs/tech/module-config.md).

### Codex defaults

`defaults` (Codex only) manages selected keys of `~/.codex/config.toml`, a file loadout does not
own, and it strips every key it manages. A machine that never asked for it must never have its
hand-maintained Codex settings touched, so absence means loadout manages none of them. It takes
fragment names resolved as `<source>/defaults/<name>.json`, whose objects become TOML tables:

```toml
[codex]
defaults = "codex"        # defaults/codex.json: model, model_reasoning_effort, …
```

Nested objects own their leaf fields, not the entire parent table. This fragment sets the
available-skills catalog budget without managing other `skills` settings:

```json
{
  "skills": {
    "max_context_tokens": 10000
  }
}
```

It renders `max_context_tokens = 10000` under `[skills]` and preserves `[[skills.config]]`
overrides. An empty object owns nothing. Arrays are owned as a whole field, not element by element.
Use nested JSON objects, not a literal `"skills.max_context_tokens"` JSON key: that is a distinct,
quoted TOML key. See
[nested Codex defaults](https://github.com/nielsmadan/loadout/blob/main/docs/reference/codex.md#nested-defaults).

Because the key names are yours rather than a set loadout could enumerate, the slice keeps an
owned-key record beside its fragment, `defaults/<name>.owned`, generated and committed. It is what
lets removing a key from the fragment remove it from `config.toml`, instead of stranding it there
with nothing able to say it was ever managed. Edit the fragment, never the record; `loadout check`
reports a record that disagrees with it
([0017](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0017-ownership-may-be-declared-instead-of-derived.md)).
Records identify their TOML-path format with `# loadout-owned-format: 2`. An unversioned record is
read as literal top-level names, so an old dotted name cannot claim a nested setting. An unknown
record version is refused before destinations are written.

The record covers a key you stop managing. A key something else keeps writing back needs the
opposite: to stay owned and never carry a value. `$remove` says that:

```json
{
  "model": "gpt-6-astra",
  "$remove": ["developer_instructions"]
}
```

Every sync strips those keys from the destination, body and all if the value spans lines. `null`
cannot mean this: it drops the key from the fragment, which un-owns it rather than evicting it. A
key both given a value and listed in `$remove` is an error. Entries use TOML key paths, so
`"skills.max_context_tokens"` removes only that field. Parent/child ownership conflicts, including
conflicts with another slice, are refused.

### Cursor settings

Cursor keeps its settings in `cli-config.json`, beside the `permissions` loadout writes and the
state the CLI writes itself: sign-in, caches, prompt counters. `settings` under `[cursor]` names
fragments resolved as `<source>/settings/<name>.json`, and loadout sets the keys they hold and
leaves every other key alone:

```toml
[cursor]
settings = "cursor"        # settings/cursor.json
```

```json
{
  "approvalMode": "unrestricted",
  "sandbox": { "mode": "disabled" },
  "selectedModel": {
    "modelId": "claude-sonnet-5-5",
    "parameters": [{ "id": "reasoning_effort", "value": "medium" }]
  },
  "hasChangedDefaultModel": true
}
```

As with [Codex defaults](#codex-defaults), a nested object owns its leaves rather than the whole
object, so `sandbox.mode` is set and the CLI's other `sandbox` keys stay. An array is owned whole.
The slice keeps an owned-key record beside the fragment, `settings/<name>.owned`, so a key you
remove from the fragment is removed from `cli-config.json`, and a table left empty goes with it.
`$remove` is not accepted here: leaving a key out of the fragment stops managing it. The fragment
cannot set `permissions`, which the permissions slice writes, and settings render only while that
slice does, so `permissions = false` under `[cursor]` is an error and `permissions = []` is not.

The default model is `selectedModel`: a model id from Cursor's parameterised list with its
parameters, which Cursor reads before anything else in the file. `hasChangedDefaultModel: true`
keeps Cursor from replacing it with the server's default. The `model` object beside it is display
data the CLI fills in itself, so leave it out of the fragment. Starting Cursor with `--model`,
headless `-p` runs included, saves that model over `selectedModel`. `check` then reports it as an
owned key edited outside loadout, and `sync` stops there, as it does for any such key: put the
model in the fragment to keep it, or run `loadout sync --force` to put yours back.

### Antigravity settings

With `agy` 1.6.0 or newer, put this table in the global `loadout.toml`:

```toml
[antigravity]
settings = "antigravity"
permissions = false
```

For example, `settings/antigravity.json` can contain:

```json
{
  "agentMode": "plan",
  "useG1Credits": false
}
```

Set `model` to a label from `agy models` to manage the default. Loadout owns the leaves
you name in `~/.gemini/antigravity-cli/settings.json`. Keep `trustedWorkspaces` local and
leave `permissions = false` to preserve your existing policy. To manage global policy,
remove that line and define the rules in `permissions.toml`. A project cannot distribute that policy.
If you enable permissions after managing only the model, sync stops on a conflicting
local policy. Review and port its rules before replacing it. With a settings fragment
still active, disabling permission management leaves the last policy in place.
To clear the rules explicitly, select `permissions = []` first.
Use `hooks.json` for hooks. Module files go under `~/.gemini/config/`.

For an HTTP MCP server, Antigravity 1.6.1 sends environment references in headers
literally. Loadout refuses `auth_env_var` for Antigravity. Use a server supporting OAuth
or restrict the server to other harnesses with `[servers.NAME].harnesses`. Keep tokens
out of versioned headers. When you select Antigravity during init, imported servers
using token variables stay limited to the harnesses that defined them. Init leaves
directory-form agents and versioned skills in place with their supporting files.

### Devin settings

Devin keeps its settings in `config.json`, beside the `permissions` and `hooks` loadout writes and
the keys the CLI writes itself, such as `version` and `theme_mode`. `settings` under `[devin]`
names fragments resolved as `<source>/settings/<name>.json`, and loadout sets the keys they hold
and leaves every other key alone:

```toml
[devin]
settings = "devin"        # settings/devin.json
```

```json
{
  "permission_mode": "accept-edits",
  "agent": { "model": "swe" },
  "read_config_from": { "claude": false }
}
```

Ownership works as for [Cursor settings](#cursor-settings): a nested object owns its leaves, so
`agent.model` is set and Devin's other `agent` keys stay, and the `settings/<name>.owned` record
removes a key you take out of the fragment. The fragment cannot set `permissions` or `hooks`, which
their own slices write. Model names are Devin's, such as `swe` or `opus`. `read_config_from` turns
off the files Devin reads from other tools; see
[harness support](harnesses.md#devin-cli).

Loadout reads `config.json` as plain JSON, so a comment in it makes `sync` refuse.

### Where harness blocks write

Each destination in the preset carries that harness's config-directory variable:
`${CLAUDE_CONFIG_DIR:-~/.claude}`, `${CODEX_HOME:-~/.codex}`,
`${FACTORY_HOME_OVERRIDE:-~}/.factory`, `${XDG_CONFIG_HOME:-~/.config}/opencode`,
`${XDG_CONFIG_HOME:-~/.config}/devin` and `${PI_CODING_AGENT_DIR:-~/.pi/agent}`. Relocating a harness is followed automatically, and with the
variable unset each resolves to that harness's own default. The paths per harness are in
[harness support](harnesses.md).

Cursor has no instructions file in its config folder, so its global instructions are the rule
`~/.cursor/rules/loadout.mdc`. Cursor reads `.cursor/rules/` in every folder above a workspace, so
the rule applies to every workspace under the home folder and to none outside it, and it stays in
the home folder when `CURSOR_CONFIG_DIR` moves the rest of Cursor's config. Any instructions
destination ending in `.mdc`, including one in an `[instructions.<name>]` target, starts with the
`alwaysApply: true` frontmatter Cursor needs before the generated header.

### Model changes

```toml
[sync]
model_changes = "restore"
```

`model_changes` says what `sync` does when a harness saves its own model or effort into a file
loadout writes, such as Claude Code's `/model` writing `model` into `~/.claude/settings.json`:

| Value | What sync does |
| --- | --- |
| `restore` | The default, also when `[sync]` is absent. Writes the source's value back and prints `restored <key> in <file> (was <value>)`, or `removed <key> from <file> (was <value>)` for a key the source does not set |
| `adopt` | Writes the harness's value into the source fragment that sets the key, or the last fragment the harness block names, prints `adopted <key> into <fragment> (was <value>)`, or `adopted the removal of <key> from <fragment> (was <value>)` for a key the harness deleted, then syncs from the changed source. Runs no git command |
| `refuse` | Treats it as an edit: `hand-edited` or `owned-key`, until the source is changed or `sync --force` runs |

The keys are the model and effort ones only: Claude Code's `model` and `modelSettings`; Codex's
`model` and `model_reasoning_effort`; Cursor's `selectedModel`, `model`, `modelParameters` and
`hasChangedDefaultModel`; Antigravity's `model`, Devin's `agent.model`; Droid's `model`, `reasoningEffort`,
`specModeModel` and `specModeReasoningEffort` under `sessionDefaultSettings`; and Pi's
`defaultProvider`, `defaultModel` and `defaultThinkingLevel`. In Antigravity's, Codex's, Cursor's and Devin's
shared files a key counts only when the source sets it, since loadout leaves the others to the
harness.

`restore` and `adopt` apply only when these keys are the whole difference; anything else changed
beside them is refused as usual, with a note naming the model keys. A model key the source changed
since the last sync is a source change, never adopted. A key in `preserve` is never touched.

`adopt` writes into the harness block's `settings` fragments, Codex's `defaults`, or the `base`
file of an explicit `[permissions.<name>]` target, and never into another slice's fragment. It
plans every key before it writes, and stops with exit 1, writing nothing, when it cannot adopt one:

- no such fragment is declared;
- two fragments set the key;
- the fragment belongs to another `[[source]]`, whether its folder is beside the global source or
  inside it;
- the value looks like a secret or has no JSON form;
- two files adopt different values for one key;
- the source changed the key too since the last sync;
- a later fragment, such as one setting the parent table to `null`, would still decide the key;
- a fragment holds something other than a table on the key's path.

It stops with exit 3 when a fragment changed while sync ran or cannot be written, putting back any
fragment it already wrote. An adopted fragment is rewritten as JSON with two-space indentation.

`[sync]` takes no other key, and any other value is refused with the three listed. It belongs to
the global source alone: a project `config.toml` and a stealth source refuse it. A profile file
that extends `loadout.toml` inherits it. A source without `[sync]`, such as one made before the
setting existed, gets `restore`. `init global` asks which value to write when it runs in a terminal
and declares one of these harnesses, and writes `restore` otherwise. The setting covers the
harness files in the home folder only, not a generated file an `output` puts inside the source.

### Skill policy

A skill reaches every configured harness that consumes its source. `[skills.<name>]` narrows or
renames one, in a global manifest, in a project's `config.toml` and in a stealth manifest alike:

```toml
[skills.review]
harnesses = ["claude", "droid"]
render = false

[skills.figma]
name = "figma-work"
```

| Key | Meaning |
| --- | --- |
| `harnesses` | Optional. The harnesses that get the skill; see [harness limits](#harness-limits) |
| `render` | Optional, default `true`. `false` copies the skill as written to each harness instead of rendering it per harness |
| `name` | Optional. Renders the skill under this name: its folder and its frontmatter `name`. A table keyed by harness renames it for those harnesses only. See [aliases](#aliases) |

A table needs at least one key. A rendered skill has its `::: <harness>` sections, `:concept[…]` and
frontmatter selected per harness (see [skills](#skills)). With `render = false`, `SKILL.md` and its
supporting files are copied byte for byte, except the top-level frontmatter `name:` line of a skill
that also has a `name`. Init writes `render = false` for every skill it adopts, so each harness
keeps reading the skill exactly as it was. Before 1.0 the key was `agents`; it is refused with
"`agents` is now `harnesses`; rename the key".

**Excluding skills per harness.** In a global or stealth manifest, `exclude-skills` in a harness
table, or in `[all]` for every declared harness, keeps the named skills from that harness:

```toml
[cursor]
exclude-skills = ["plan", "review"]
```

- A skill reaches a harness only when both its `[skills.<name>]` harnesses and the harness's
  `exclude-skills` allow it.
- A harness's own list replaces the `[all]` list, and a [profile](#profiles)'s list replaces the
  one it inherits.
- A name that no source or kit supplies exits 3, listing the skill names.
- `exclude-skills` in a table whose harness has `skills = false`, set there or in `[all]`, exits 3
  as contradictory. An `[all]` list does not reach a harness with `skills = false`.
- A skill excluded from a harness that reads Claude's skills (Cursor always, Devin and OpenCode
  when their import is on) still reaches it through Claude's copy while Claude gets it; `check`
  says so.
- In a stealth manifest, a skill excluded from a harness that reads `.agents/skills` (Cursor,
  Devin, OpenCode, Pi) still reaches it through Codex's or Antigravity's copy there; `check` names
  the excluding harness that still sees it.

A project's `config.toml` has no harness tables, so `exclude-skills` is global and stealth only;
in a project, list the harnesses that get a skill in `[skills.<name>] harnesses`.

### Harness limits

Every named item reaches every configured harness that consumes it, unless its table lists
`harnesses`. The same key works on four tables:

```toml
[skills.review]
harnesses = ["claude", "droid"]

[servers.bellhop]
harnesses = ["claude"]

[agents.reviewer]
harnesses = ["claude"]

[kit.design]
harnesses = ["claude", "codex"]
```

| Table | Where | What the list limits |
| --- | --- | --- |
| `[skills.<name>]` | global, project, stealth | the harnesses the skill is written for |
| `[servers.<name>]` | global, project, stealth | the harnesses the MCP server is defined for, and the allow rules naming it |
| `[agents.<name>]` | global, project | the harnesses the subagent is written for; a stealth source renders none, so the table is refused there |
| `[kit.<name>]` | project, stealth | everything the kit contributes: instructions, skills, MCP servers, permission rules, `hooks.json` and `plugins.json` |

An empty list reaches no harness. Every harness listed must be one the scope declares, with the
matching slice active in a global manifest (an active mcp slice for a server, or a hand-written
target with a server renderer), and a table that limits a skill, server or subagent nothing defines
is refused, so a misspelt name cannot leave the real one unlimited. The table is matched by the
name it is keyed by, the one before any [alias](#aliases).

**MCP rules follow the server.** A harness that does not get a server loses the `allow` rules naming
it, from every tier. Its `deny` and `ask` rules stay: the harness may still get a server of that name
some other way, from its own config or the other scope, and losing them would widen what it may do.
Codex is the exception: it keeps a server's approval rules inside the server's own definition, so
policy for a server it does not get would declare a server with no command, which Codex refuses to
load. Its deny and ask rules for that server are left out instead, and sync says so.

**Limited kits.** A kit's instructions go into the one instruction document every project harness
reads, so a project refuses a limited kit with instructions unless the limit lists every declared
harness; an empty list keeps the instructions out instead. When two kits ship a skill of the same
name and the later, winning kit's limit would keep it from a harness the earlier copy reaches, the
render is refused, naming both `[kit.<name>]` tables; rename the skill in one kit, or give both
kits the same harnesses. A skill the project or stealth
source defines under the same name replaces the kit's and carries no kit limit.

**Where a limit cannot hold, sync says so.** Cursor reads Claude's skills, subagents, hooks and
`CLAUDE.local.md`, and Devin Claude's skills, hooks and MCP servers, while their imports are on, as
they are by default; OpenCode reads Claude's skills unless `OPENCODE_DISABLE_CLAUDE_CODE` or
`OPENCODE_DISABLE_CLAUDE_CODE_SKILLS` is set. An item that ends up reaching Claude and not a
declared Cursor, Devin or OpenCode is noted, since that harness gets it through Claude's copy. A
skill that reaches Codex or Antigravity and misses another declared harness that reads `.agents/skills` (Cursor,
Devin, OpenCode unless `OPENCODE_DISABLE_EXTERNAL_SKILLS` is set, Pi) is noted too, because the
copy lands in that shared folder.

### Aliases

`name = "<new>"` renames what a source or kit defines, so a name the team already uses does not
clash. `[skills.<name>]` renames a skill and `[servers.<name>]` an MCP server; a servers table
accepts `name` and [`harnesses`](#harness-limits):

```toml
[servers.figma]
name = "figma-work"
```

A skill's `name` also takes a table keyed by harness. The harnesses it names get the skill under
the new folder and frontmatter `name`, which Cursor requires to match; every other harness keeps the
original:

```toml
[skills.plan]
name = { cursor = "plan-lite" }
```

A key that is not a known harness exits 3, as does a harness the scope does not declare with an
active skills slice. When a harness's [`exclude-skills`](#skill-policy) names the same skill, the
exclusion wins and that harness gets neither name. A harness that also reads another harness's
copy, Cursor through Claude's skills or a reader of `.agents/skills` through Codex's or Antigravity's
copy, sees both names; `check` says so. Server names take the string form only, and a table there
exits 3.

An alias matches `[A-Za-z0-9][A-Za-z0-9_.-]*` and may not end in `.local`. It may not repeat its
own name or the name of another table, or be claimed by two tables; those are refused when the
file is read. An alias that lands on a skill or server that exists is refused when rendering,
naming the file that declares it. An alias applies wherever its table is read: in a stealth source
it applies in every repository the source targets.

A permission rule that names a renamed server follows it (`figma/*` becomes `figma-work/*`) when the
rule comes from the same kit or source that defines the server. A rule in the declaring scope's own
permissions, meaning the `[[source]]` whose path is the manifest's own folder in a global or stealth
manifest, is not rewritten: write it with the new name. Native `[claude.extra]`, `[devin.extra]` and
`[opencode.extra]` entries do not follow a rename either, because loadout passes them through without parsing them; edit
those by hand. For the same reason, neither a native extra nor an own rule left under a server's old
name is withheld by that server's [harness limit](#harness-limits).

### Profiles

A profile is a file. `loadout.toml` is the default profile, and is also what marks a directory as a
loadout source. Every other profile is a sibling file beside it, and a sibling file declares its
profile whether or not any target names it:

```toml
# autonomous.toml
extends = "default"

[instructions.claude]
order = ["intro-claude", "web-fetching", "git-policy.autonomous"]
```

`extends` names a sibling profile to start from, and the file states only what differs. Profile
names cannot contain paths; profile symlinks must resolve within the same source directory, and
internal aliases use their canonical paths for cycle detection and source protection. Harness
blocks, `[all]`, and each `[instructions.<name>]` and `[permissions.<name>]` target merge per
field. Omitted fields inherit, including `output`, `destinations` and the renderer. A supplied
field replaces its complete value: lists do not append, and maps such as `substitute` replace as a
unit. `[]` means empty. A cycle in `extends` is an error naming the cycle.

`[skills.<name>]`, `[servers.<name>]` and `[agents.<name>]` tables merge per field the same way,
so a profile can narrow an item or leave it out: `harnesses = []` leaves it out in this profile.

```toml title="focused.toml"
extends = "default"

[skills.review]
harnesses = []
```

`[kit.<name>]` tables belong to project and stealth configs, which have no profiles.

Top-level `remove` deletes inherited keys before the child profile's fields apply:

```toml
extends = "default"
remove = ["instructions.claude.output"]

[instructions.claude]
destinations = ["~/.claude/CLAUDE.md"]
```

Paths use TOML key syntax, including quoted names. Missing paths, overlapping removals and paths
through lists are errors. `remove = ["skills.review"]` fails when the profile it extends has no
`[skills.review]` table; the error names `harnesses = []` as the way to leave the skill out. `remove` requires `extends`. To replace a target wholesale, remove
`instructions.claude` and then declare its complete replacement. Removing a harness field exposes
any applicable `[all]` default; existing slice `false` values still disable automatic slices.

`[instructions.<name>]` and `[permissions.<name>]` targets also accept a `profile` key, which
selects the targets that render for the active profile:

- The active profile is `--profile NAME` when given, else the machine config's `profile` at the
  registered global source, else `default`.
- A target declaring `profile = X` renders only when the active profile is `X`.
- A target with no `profile` renders under every active profile, so the rest of the manifest keeps
  rendering when the machine switches to `--profile autonomous`.
- An active profile that neither a target nor a sibling file declares is an error listing the
  declared profiles. `default` is always valid.
- Two targets may share a destination only if their profiles make them mutually exclusive. A
  target with no `profile` collides with any other selected target naming the same destination,
  so to let two targets take turns writing one destination, both must declare a `profile`.

### Explicit output targets

Harness blocks use built-in destinations. A target can also be declared with its paths spelled out,
and the two forms can be mixed:

```toml
[instructions.claude]
output       = "claude/CLAUDE.md"
destinations = ["${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md"]
profile      = "default"
order        = ["intro-claude", "web-fetching", "git-policy"]

[instructions.claude-autonomous]
output       = "claude/CLAUDE.autonomous.md"
destinations = ["${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md"]
profile      = "autonomous"
order        = ["intro-claude", "web-fetching", "git-policy.autonomous"]

[permissions.claude]
output = "claude/settings.json"
render = "claude"
base   = "claude/settings.base.json"

[permissions.opencode]
output   = "opencode/opencode.json"
render   = "opencode"
base     = "opencode/opencode.base.json"
preserve = ["mcp"]
```

Both instruction targets declare a `profile` because they share a destination; a target that
shares its destination with no other needs none.

| Field | Targets | Meaning |
| --- | --- | --- |
| `output` | both | Where the generated file is written, relative to the manifest root; not absolute, empty, or escaping the root with `..` |
| `destinations` | both | Where else the document is written: machine paths, with `~` expanded. `sync` and `check` write and diff each one like `output` |
| `order` | instructions | The fragment names composed into the document, in order |
| `substitute` | instructions | As in a harness block |
| `profile` | both | The profile this target renders under; see [profiles](#profiles) |
| `render` | permissions | The renderer: `claude`, `claude-mcp-permissions`, `codex`, `codex-mcp-permissions`, `droid`, `opencode` or `pi` |
| `base` | permissions | Optional JSON file, relative to the manifest root, that the renderer starts from |
| `settings` | permissions | Optional settings fragment name or ordered list |
| `preserve` | permissions | Optional top-level keys to copy forward from the file about to be overwritten |

- `render` names one of the permission renderers above. The other names in loadout's renderer
  list belong to the presets' hooks, plugins, servers and project slices; an unknown name is an
  error listing them all.
- `base` carries hand-maintained keys (model, hooks, `defaultMode`, and so on) through into the
  output untouched. It must be an existing input file, never a path that is itself a generated
  `output`
  ([0001](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0001-render-never-reads-its-own-output.md)).
- `settings` names fragments resolved as `<source>/settings/<name>.json` across every source that
  offers settings. A list composes them with a deep merge (maps merge recursively, lists
  concatenate, `null` removes a key). It is the same input as `base` by a different spelling, so
  giving both is an error. Prefer it: a profile's delta becomes
  `settings = ["claude", "claude-autonomous"]` instead of a copy of the whole document.
- `preserve` is for keys owned by some other generator, such as `mcp` in `opencode.json`. A key
  named in `preserve` must not also be one the renderer generates. Each output path is read and
  rendered on its own, so a target writing several files carries each one's foreign keys back into
  that same file.
- A target always renders the source's rules. To render one holding none, with its settings still
  around it, declare the harness in a harness block with `permissions = []`; a `rules` key is an
  error.
- No two targets, of either kind, may share an `output`, and among the targets selected for the
  active profile no two may share a destination; that is an error naming both.

Each output path is rendered separately, so the bytes are identical everywhere unless `preserve`
carries different foreign keys into different files.

Generated permission files carry no in-file marker: `claude/settings.json` (generated) and
`claude/settings.base.json` (hand-maintained, the `base`) look alike. Edit the `base` file, never
the `output`: anything put directly into a generated output is replaced at the next `sync`.

### Destination templates

A destination may read an environment variable, as `${VAR}` or `${VAR:-fallback}`:

```toml
[instructions.claude]
destinations = ["${CLAUDE_CONFIG_DIR:-~/.claude}/CLAUDE.md"]
order        = ["intro-claude"]
```

This is how a destination follows a harness that keeps its config somewhere other than the
default; the [harness reference](https://github.com/nielsmadan/loadout/blob/main/docs/reference/overview.md#relocating-the-config-directory)
lists the variable each harness reads. A variable that is unset or empty takes the fallback, and an
empty fallback counts as no fallback, so neither `${VAR}` nor `${VAR:-}` can resolve to nothing.

A destination is a template, resolved once per render rather than when the manifest is parsed
([0011](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0011-a-destination-follows-a-relocated-harness.md)):

- Only the targets the active profile selects are resolved, so a variable that a profile you never
  run depends on does not have to be set on this machine.
- `${...}` and `~` resolve together, and the result must be an absolute path with no `..`
  components. Two destinations that resolve to the same file collide even when their templates
  differ.
- Every substitution is textual and single-pass: a variable's value is never rescanned for further
  references.

Only `${VAR}` and `${VAR:-fallback}` are substituted. Anything else brace-shaped, such as
`${VAR-fallback}` without the colon, `${VAR:?msg}`, a nested `${A:-${B}}` or an unclosed `${`, is
an error rather than literal text. A bare `$` with no brace is left alone, so a literal `${`
cannot be expressed in a destination.

### Global source layout

```text
source/
├── loadout.toml            the default profile
├── focused.toml            another profile, optional
├── permissions.toml
├── mcp.toml
├── instructions/           <name>.md fragments
├── settings/               <name>.json fragments
├── defaults/               <name>.json Codex fragments and their <name>.owned records
├── hooks/                  <name>.json fragments
├── plugins/                <name>.json fragments
├── skills/                 <name>/SKILL.md with supporting files
├── agents/                 <name>.md subagents
├── module-config/          <harness>/<path>, copied verbatim
└── kits/                   <name>.toml manifests, <name>/ directories, and shared parts
```

Only create the directories your configuration uses. Profiles live beside `loadout.toml`; slice
directories belong under the selected source paths.

## Project configuration

```toml title="loadout/config.toml"
harnesses = ["claude", "codex"]
instructions = ["project", "testing"]
kits = ["python"]

[skills.review]
harnesses = ["claude"]

[kit.python]
vendored = "sha256:9f2a1c4e…"
harnesses = ["claude"]
```

| Field | Meaning |
| --- | --- |
| `harnesses` | Non-empty list of supported harness names |
| `instructions` | Ordered project instruction fragment names, from `loadout/instructions/` |
| `kits` | Ordered kit names |
| `[skills.NAME]` | `harnesses`, `render` and `name` for one skill; see [skill policy](#skill-policy) |
| `[servers.NAME]` | `name` and `harnesses` for one MCP server; see [aliases](#aliases) and [harness limits](#harness-limits) |
| `[agents.NAME]` | `harnesses` for one subagent; see [harness limits](#harness-limits) |
| `[kit.NAME].vendored` | Content hash maintained by `kit add --vendored` and `kit sync` |
| `[kit.NAME].harnesses` | The harnesses a listed kit contributes to; see [harness limits](#harness-limits) |

Any other key is refused by name, `[sync]` among them: [model changes](#model-changes) are set
in the global source. The project file has no source-path list or profile inheritance. Shared
sources reach projects through kits.

### Project source layout

```text
loadout/config.toml              configured harnesses, instructions, skill policy and kits
loadout/permissions.toml         shared permission rules, optional
loadout/instructions/            ordered instruction fragments
loadout/skills/                  skills, one folder each, with supporting files
loadout/agents/                  subagents, one Markdown file each
loadout/mcp.toml                 MCP server definitions, optional
loadout/hooks.json               hook declarations, for Antigravity, Cursor, Devin and Droid
loadout/plugins.json             plugin declarations, for Droid
loadout/settings/<harness>.json  the rest of a shared settings file, for claude, devin, droid or opencode
loadout/kits/                    vendored kits
```

A missing `permissions.toml` means the same as an empty one. `loadout/` must be a real folder, and
the files in it are read only there; see [links](../guides/projects.md#links-and-gitignore).

The project has no personal files. A `loadout/permissions.local.toml`, or a
`loadout/skills/<name>.local/` folder, is no longer read: sync refuses it by name with exit 3, in
one refusal that names every such file and folder, and points to a [stealth source](#stealth-sources) that targets the repository. Your own rules and
skills live there, and [reach the clone](#adopted-repositories) when the team has adopted loadout.

## Stealth sources

A **stealth source** is a folder registered on this machine whose `loadout.toml` renders
personal, never-committed configuration into repositories. In a repository that has not adopted
loadout it writes the files itself; in one that has, the project's sync renders it as a personal
tier (see [adopted repositories](#adopted-repositories)). The [stealth sources guide](../guides/stealth.md) walks through one; this section is the schema.
[`loadout stealth init`](cli.md#stealth-sources) writes a minimal one and registers it.

```toml title="~/agent-config/work/loadout.toml"
[stealth]
targets = ["~/work/app*"]

[[source]]
name = "work"
path = "."

[all]
instructions = ["work"]

[claude]
settings = "local"

[codex]
[opencode]
```

It is a global-style manifest (`[[source]]`, `[all]`, one table per harness, the same validation) plus
a `[stealth]` table. A `loadout.toml` that holds a `[stealth]` table renders only when registered;
see [`stealth.toml`](#stealthtoml).

### The `[stealth]` table

| Key | Meaning |
| --- | --- |
| `targets` | Required, non-empty list of absolute or `~/` patterns. Expanded again on every run. Each match must be the top of a git checkout |
| `kits` | Optional list of [kit](#kits) names the stealth source links; see [linked kits](#linked-kits) |

Any other key is refused by name. A pattern may use `*`, `?` and `[...]`. A match that is not a
git checkout, a bare repository, a submodule or a linked worktree is skipped with a message, not
an error, so a broad pattern does not fail every run. A repository that has adopted loadout (it
holds `loadout/config.toml`) is a target too; see [adopted repositories](#adopted-repositories). A match that is the home folder, holds a
harness home or the stealth folder, is inside the stealth folder, or has a `.git` of its own but
is not the top of its checkout, is refused with exit 3. A pattern whose fixed parent folder
cannot be listed is reported, and its targets are neither written nor retired. Targets are
compared by file identity, so spelling and case do not matter.

### Allowed slices

A stealth source renders four slices, for every harness: `instructions`, `mcp` (server definitions),
`permissions` and `skills`. Claude and Droid also accept `settings`, which names a fragment of
the rest of their settings file, and every harness accepts `substitute` and
[`exclude-skills`](#skill-policy). A key in `[all]` applies to
each declared harness that allows it, and is refused only when none does.

| Named in the manifest | Result |
| --- | --- |
| `hooks`, `plugins`, `agents`, `module-config`, `defaults` | Refused: would need a destination the team's config does not merge, so a stealth source cannot write it additively |
| `mcp = [...]` | Refused, an empty list included: servers are not picked by name; the `[[source]]` entries supply them. Only `mcp = false` switches the slice off |
| Claude `mcp-permissions` | Refused: Claude's MCP approvals are in `permissions` |
| `preserve` | Refused: a stealth source owns only the keys it writes |
| `profile`, `extends`, `remove` | Refused: a stealth source has one profile, its `loadout.toml` |
| `[sync]` | Refused: [model changes](#model-changes) are set in the global source's `loadout.toml`, for the harness files in the home folder |
| `[instructions.*]`, `[permissions.*]` | Refused: a stealth source writes only to its fixed destinations; declare harness tables instead |
| any other key | Refused: a stealth source does not render it |

A source folder that holds `agents/` or `module-config/` is not an error: the stealth source renders
neither. A stealth source renders the `default` profile only, and a slice with nothing to write writes
nothing.

### Linked kits

`kits = ["react-native"]` in the `[stealth]` table links [kits](#kits) into the stealth source.
`loadout kit add <kit> --stealth <name>` writes the entry for you, and
`loadout kit list --stealth <name>` shows where each one resolves. A name resolves as a
project's linked kit does: the `kits/` folder of a source the machine's global manifest declares,
then the bundled kits. Every sync picks up the kit's current contents, and a change to it shows in
`check` as `source-changed`.

A stealth source only links kits. `--vendored` is a usage error, and `[kit.<name>] vendored` is
refused, since a stealth folder keeps no vendored copy. A `[kit.<name>]` table takes only
`harnesses`, for a kit listed in `kits`, and limits what the kit contributes to those harnesses
([harness limits](#harness-limits)); Cursor reads Claude's `CLAUDE.local.md`, so a kit's instructions
limited to Claude still reach it, and sync says so. A `kits` key at the top level of the file is
refused with where it belongs.

A linked kit contributes to every declared harness, or to those its table lists, beneath the
stealth source's own content:

- **Instructions:** its instruction parts follow the stealth source's own fragments in each
  instruction document. `instructions = false` in a harness table keeps them out of that harness.
- **Permissions:** its rules are the lowest tier, so a deny in the stealth source's
  `permissions.toml` beats a kit's allow.
- **MCP servers and skills:** a server or skill the stealth source defines under the same name
  replaces the kit's.

A slice switched off with `= false` takes nothing from the kit either. A kit that brings
`hooks.json` or `plugins.json` is refused, naming the file, for the same reason those slices are.
Removing a name from `kits` retires what it rendered on the next sync.

### Destinations

Each destination is relative to the target's root. The files a stealth source owns whole are marked
(whole); in the three shared documents the stealth source owns only the keys and rules it renders
(see [owned documents](#owned-documents)). The table is where a stealth source writes in a
repository that has not adopted loadout. In an [adopted repository](#adopted-repositories) the
instructions and skills go to the destinations in the table, while permission rules and every
harness's servers except Claude's are merged into the files the project renders; Claude's servers
still go to `~/.claude.json`.

| Harness | Instructions | MCP servers | Permissions and settings | Skills |
| --- | --- | --- | --- | --- |
| Antigravity | `.agents/AGENTS.md` (whole) | `.agents/mcp_config.json` (whole) | No project policy or settings | `.agents/skills/<name>/` |
| Claude | `CLAUDE.local.md` (whole) | `~/.claude.json`, one server at a time under `projects.<root>.mcpServers` | `.claude/settings.local.json` (shared) | `.claude/skills/<name>/` |
| Codex | `developer_instructions` in `.codex/config.toml` (whole) | `mcp_servers` in `.codex/config.toml` | `.codex/rules/<name>.rules` (whole) | `.agents/skills/<name>/` |
| Cursor | `.cursor/rules/<name>.mdc` (whole) | `.cursor/mcp.json` (whole) | `.cursor/cli.json` (whole) | `.cursor/skills/<name>/` |
| Devin | `.devin/rules/<name>.md` (whole) | `.devin/mcp_config.local.json` (whole) | `.devin/config.local.json` (whole) | `.devin/skills/<name>/` |
| Droid | `.factory/AGENTS.md` (whole) | `.factory/mcp.json` (whole) | `.factory/settings.local.json` (shared) | `.factory/skills/<name>/` |
| OpenCode | `instructions` in `opencode.json` (shared), naming a file in the stealth folder | `mcp` in `opencode.json` | `permission` in `opencode.json` | `.opencode/skills/<name>/` |
| Pi | `.pi/APPEND_SYSTEM.md` (whole) | `.pi/mcp.json` (whole) | `.pi/extensions/pi-permission-system/config.json` (whole) | `.pi/skills/<name>/` |

- Skills are rendered as at project scope. When Antigravity, Codex, Cursor, Devin, OpenCode and Pi render a
  skill identically, one `.agents/skills/<name>/` copy serves them all.
- Codex's `.codex/config.toml` holds the instructions and the servers together, and Codex applies
  it only in a trusted project. A project `developer_instructions` replaces the user-level one. The
  rules file is written only when the stealth source has a shell rule Codex can express.
- An MCP approval for a server the stealth source does not define is not written to Codex, because a
  project table of that name would merge into the user's server.
- Cursor's instructions are a rule named for the stealth source, with `alwaysApply: true`, so
  they load in every session. Its `cli.json` holds only `permissions`, and is written only when
  the stealth source has a rule Cursor can hold: an `ask` is left to Cursor's `approvalMode`, as
  at project scope. With its third-party imports on (the default) Cursor also reads
  `CLAUDE.local.md` and `.claude/skills/`, so a stealth source that declares Claude too reaches it
  twice; `check` says so.
- Devin's instructions are a rule named for the stealth source, starting with
  `trigger: always_on`, so they load in every session. Its servers and permissions go to the
  `.local.` files Devin treats as personal.
- OpenCode's `opencode.json` is written at the repository root, where a tracked
  `.opencode/opencode.json` outranks it. The `instructions` entry names
  `<stealth folder>/.loadout/opencode-instructions.md`, a file the stealth source renders into its own
  folder and records. The `permission` object has no `"*"` catch-all unless the stealth source's
  permissions state `[shell] default`.
- Pi's permission file is written only when the stealth source has a rule or a stated `[shell] default`.
- `CLAUDE.local.md` starts with `@AGENTS.md` when the target has an `AGENTS.md` and no other
  memory file Claude would load: no `CLAUDE.md` or `.claude/CLAUDE.md` at the target or above it,
  and no `CLAUDE.local.md` above it. Claude reads `AGENTS.md` only when it finds none of these, and
  the stealth source's own `CLAUDE.local.md` is one. Claude's user memory file does not count.
- A path the team tracks is never written. `CLAUDE.local.md`, `.claude/settings.local.json` and
  `.factory/settings.local.json` can be ignored in every repository; see
  [stealth sources](../guides/stealth.md#what-stays-out-of-git).

### Adopted repositories

A target that holds `loadout/config.toml` is rendered by the project's `loadout sync`, not by the
stealth source's own run. The project sync takes every registered stealth source whose `targets`
match the repository as a personal tier, in the same pass, so each file in the clone has one
writer. Everything the source renders reaches the clone, for the harnesses both the project and the
source declare; `sync` prints a `note:` naming the ones skipped. The source's per-harness
choices hold: `mcp = false`, its permission targets and its skill policy. A project whose
`loadout/config.toml` is below the repository's top level has no personal tier, with a note when a
stealth source targets that folder or the repository's top.

- **Destinations.** Permission rules merge into the team's rendered permission files, every
  harness included. Claude and Droid `settings` fragments go to `.claude/settings.local.json` and
  `.factory/settings.local.json`, owning only their keys. Instructions go only to the destinations
  in the table above that the team does not write: never `AGENTS.md` or `CLAUDE.md`. Codex servers
  and instructions go to `.codex/config.toml`, which the project does not write. A personal Claude
  server goes to `~/.claude.json` under the repository's key, still written by the stealth
  machinery, and never to `.mcp.json`; a git hook never touches it.
- **The team's name wins.** A personal skill or server with the same name as one the team renders
  is refused, with the one-line fix `rename yours with [skills.<name>] name = "<new>" in
  <manifest>`. A skill folder named `<name>.local` in the stealth source replaces the team's
  `<name>` instead, for the harnesses the source renders it for. Where a harness the source did not
  select reads the same shared `.agents/skills` folder, the personal copy wins there too and a note
  names that harness. Any personal skill the source renders for Codex lands in `.agents/skills`, so
  one note also names each harness the project declares that reads that folder and the source does
  not select.
- **Several sources compose alphabetically.** Sources are taken in the registry's order, which is
  by name. Rules merge, deny beating ask beating allow; instructions for one destination are one
  document in that order; on a server, skill or settings key two sources both set, the first wins
  and the second is refused naming the first.
- **`refused:` lines and exit 3.** A refusal prints `refused: stealth <name>: ...` on stderr and
  the sync exits 3, but everything else is still written. A path the team tracks or re-includes
  that several sources write into is refused without a name, as `refused: the team tracks <path>;
  ...` or `refused: <path> would show in git status: ...`. A personal document that no longer
  parses is refused alone, and the team still syncs. Run from a git hook, the same refusals
  print and the hook keeps the exit code of the team's sync, so a teammate's commit cannot fail every
  checkout. A composition that fails for one harness is refused for that harness alone.
- **A source that cannot be read is held.** A manifest that does not parse, a kit that does not
  resolve, an unreadable registry, a failed git probe where a source could match, and a source
  being removed (only in repositories its targets match) make that source unknown. Its files and
  keys recorded earlier are kept, its exclude lines stay, and sync exits 3 until it is fixed. While
  any source is held, no recorded personal key is stripped, and a team permission or MCP file the
  personal tier writes into (`.claude/settings.json`, `.cursor/cli.json`,
  `.codex/rules/permissions.rules`, `opencode.json`, Pi's config and the like) or a personal
  instruction document another source still renders (`CLAUDE.local.md`, `.codex/config.toml`,
  `.factory/AGENTS.md`, `.pi/APPEND_SYSTEM.md`) is left exactly as it is on disk when this run
  would change it, with a `refused:` line naming the file and the held source, so a held source's
  deny never drops out.
- **Hidden from git.** Project sync keeps a block in the repository's `.git/info/exclude`, named
  for the repository's root, that lists each unit only the personal tier produces; `.gitignore` is not
  changed for them. A line is dropped only after its unit is gone from disk, or once the team renders that unit itself. A path the team tracks, or a
  committed `.gitignore` re-includes, is never written: it is refused (exit 3), and one recorded
  earlier is left in place and dropped from the record.
- **Several clones.** `sync` takes a lock on the project folder. On a filesystem that refuses locks
  it carries on without one. `sync --stealth NAME`, `sync --global` and `stealth remove NAME` also
  sync the adopted clones `NAME` matches and those whose record names it; a clone that is no longer
  adopted has its personal files retired. A plain `loadout sync` does neither; in a clone no longer
  adopted it refuses each personal file, naming `loadout sync --stealth NAME` as the fix.

Removing a kit from the stealth source, or a source from the registry, retires what it rendered
into the clone on the next such sync.

### Owned documents

`.claude/settings.local.json`, `.factory/settings.local.json` and `opencode.json` often exist
already and hold keys that are not the stealth source's. The stealth source owns two kinds of part, and nothing
else in the file is judged, written or retired:

| Document | Owned keys | Owned rules |
| --- | --- | --- |
| `.claude/settings.local.json` | The keys of the `settings` fragment, at the top level and under `permissions` except `allow`, `ask` and `deny` | The entries it writes into `permissions.allow`, `permissions.ask` and `permissions.deny` |
| `.factory/settings.local.json` | The keys of the `settings` fragment, except the three command lists | The entries it writes into `commandAllowlist`, `commandDenylist` and `commandBlocklist` |
| `opencode.json` | `permission`, `mcp` and `instructions` | none |

- **Saved approvals are kept.** A rule already in a list that the stealth source did not write, such as a
  Claude "don't ask again" approval, stays after the stealth source's own entries, and `check` lists
  them, one note per file and list, as `saved by the harness, not in the stealth source: <file>: <list>:
  <rule>, <rule>; add them to the stealth source's permissions.toml or delete them`. The same applies to a command-list entry Droid saved. It is not
  drift and never blocks `sync`. A rule that holds a secret, such as a token in a `curl` header,
  is listed as `a rule not shown because it holds a secret (<reason>)`; read the file for it.
- **A rule the stealth source no longer renders is removed.** So is an owned key the source stopped
  setting, so a removed rule or setting never comes back from disk.
- **A key the stealth source would write that already holds a different value, and was not written by the
  stealth source, is refused**, naming it, with exit 3 and even under `--force`. The same value is adopted.
- **An owned key edited outside loadout** is `owned-key`; a key, or a rule that is still rendered,
  that was removed is `owned-key-removed`. Both are refused with exit 1 until `--force`. An owned
  rule that was edited reads as a removed rule plus a saved approval, so `--force` restores the
  original and keeps the edited text; delete the edited line yourself.
- **A file is rendered only when the stealth source has content for it.** Saved approvals alone never
  make the stealth source take a file over.
- **Retirement strips the owned parts.** The file is deleted only when the stealth source created it and
  nothing is left but `{}`. When a whole target is retired, a file left behind is also taken out
  of the stealth source's `info/exclude` block, so `git status` shows what is left in it.

Every other destination is a whole file the stealth source owns. If one already exists at that path and
loadout never wrote it, `sync` refuses it as `unknown` (exit 1) and names where its text belongs:
in the stealth source, or, for notes about this one checkout, in a stealth source that targets only
it. `sync --force` first moves the file to `<file>.backup` and says so, then writes the render;
`git status` shows the backup. An existing `<file>.backup` makes `--force` refuse that file and
leave both as they are; the other files are still written.

### `stealth.toml`

Stealth sources are registered in `$XDG_CONFIG_HOME/loadout/stealth.toml` (`~/.config/loadout/` when
unset), beside the machine config but separate from it. `loadout stealth add` and
`loadout stealth remove` manage it; edit it by hand only to repair it.

```toml title="~/.config/loadout/stealth.toml"
[stealth.work]
path = "/Users/me/agent-config/work"
```

Tables are sorted by name, which matches `[a-z0-9][a-z0-9-]{0,62}`. `path` is absolute and
resolved when registered. `removing = true` is written while a `stealth remove` is unfinished, and
`sync` and `check` then refuse that stealth source. A missing file registers nothing. Any other key, a
folder registered twice, a bad name or a relative path is an error naming the file, and so is a
file that does not parse. Every `sync` and `check` reports that error with exit 3 and still runs
the global source or the project. A file that cannot be read is a warning in a project instead. What a
stealth source wrote is recorded in `$XDG_CONFIG_HOME/loadout/stealth-written/`, one file per stealth source
folder; see [the sync reference](https://github.com/nielsmadan/loadout/blob/main/docs/tech/sync.md#stealth-sources).

## Skills

A skill is a folder holding `SKILL.md`, with supporting files beside it, in `skills/` in a global
source or `loadout/skills/` in a project:

```text
loadout/skills/review/SKILL.md
loadout/skills/review/reference.md
```

That is the only skill form. A skill's folder name, like an agent's file name, may not hold a
control character such as a line break, or a `/`, or be `.` or `..`, since it becomes a path and a
`.gitignore` line. A file directly in `skills/` is not a skill: `README.md` and dotfiles are skipped
silently, and any other loose file is skipped with a notice from `sync` and `check`.

Loadout renders `::: <harness>` sections and `:concept[…]` separately for each selected harness.
A section opened with `::: claude` or `::: claude codex` reaches only the harnesses it names; one
opened with `::: !claude` or `::: !claude !codex` reaches every harness except those named. A bare
`:::` closes it, sections nest, and a marker inside a code fence stays literal. A marker names
harnesses one way only, so `::: claude !codex` is refused, as is a name that is not a harness
or a `!` with no name directly after it.
Frontmatter that only Claude reads (`model`, `effort`, `context` and `agent`) goes into Claude's
copy only; a harness block such as `droid:` with `model: …` under it sets a key for that harness.
A skill with `agent: reviewer` hands its work to the `reviewer` subagent from `agents/`: Claude's
copy also gets `context: fork`, and every other harness's copy opens with "Delegate this task to
the `reviewer` subagent." Naming an agent the source does not define is an error for a rendered
skill.

A kit contributes `skills/` as a tier beneath the project, so a skill the project defines
under the same name replaces the kit's.

## Partials

Put repeated Markdown in a partial and use the following line in a rendered `SKILL.md` or
subagent body.

```markdown
--8<-- "review-grading.md"
```

Use the exact filename with `.md`, double quotes, a single space after `--8<--`, and no surrounding
whitespace. The filename is a single path segment. A slash, backslash, `..` or symlink is refused.

| Document | Lookup directories, in order |
| --- | --- |
| Global skill or subagent, or a stealth skill | `<source>/partials/`, then `<source>/kits/partials/` |
| Project skill or subagent | `loadout/partials/` |
| Directory-kit skill | `kits/<kit>/partials/` |
| Catalog-kit skill | `partials/` beside that catalog's manifest |

The directive borrows its single-line spelling from PyMdown Extensions Snippets. Loadout
leaves fenced examples literal and refuses missing files, indentation and nested includes.
Partials can contain `::: <harness>` and `::: !<harness>` sections and code fences, each closed
within the partial.
Loadout strips exactly one trailing newline before inserting the text. Keep skill-specific
paragraphs beside the include. [PyMdown Extensions Snippets](https://facelessuser.github.io/pymdown-extensions/extensions/snippets/)

Include errors report the referring file and line. An include requires `render = true`.
Supporting files are copied byte for byte. Unused partials can stay in `partials/`, and skill
discovery uses `skills/`. Editing a partial changes each generated copy that includes it.
`check` reports drift on those copies. `init` adopts complete skill text.

## Subagents

A subagent is one Markdown file, `agents/<name>.md` in a global source or `loadout/agents/<name>.md`
in a project, and it reaches every configured harness: Claude, Codex (as `<name>.toml`), Cursor,
Antigravity, Devin, Droid (as a custom droid), OpenCode and Pi (read by the `pi-subagents` package, which Pi needs
installed).

```markdown
---
description: Reviews a diff for defects.
model:
  claude: sonnet
  codex: gpt-5.5
  opencode: anthropic/claude-sonnet-5-5
effort: high
claude:
  tools: Read, Grep
---

Review the staged diff.
```

The body is the agent's instructions, with `::: <harness>` sections as in a skill. The file name is
the agent's name; a `name` field must match it. `model` is `inherit` or a map per harness, and a
harness it leaves out inherits; one name for every harness is refused, since no model name means
the same thing in all eight. `effort` is one word from `off` to `max`, translated per harness, or a
map. A harness lacking the level gets the nearest lower one, and Antigravity, Cursor, Devin and OpenCode none, each with a
note; Cursor takes effort in the model instead, as `cursor: claude-opus-5[effort=high]`.
A block keyed by a harness holds what only that harness reads; Droid's `droid:` block takes only
`tools`, `mcpServers` and `version`, since Droid drops any other key when it rewrites its droids
folder. Droid's copy is written in the form Droid itself writes, so creating or editing a droid in
`/droids` leaves it unchanged. Removing or renaming the file retires the old agent everywhere. `[agents.<name>] harnesses = [...]`
keeps one to some harnesses ([harness limits](#harness-limits)); a rendered skill whose `agent:` it
keeps from one of the skill's harnesses is refused. Details:
[models](https://github.com/nielsmadan/loadout/blob/main/docs/reference/models.md#what-loadout-does).

## MCP server definitions

`mcp.toml` declares servers, at the root of a global source or as `loadout/mcp.toml` in a project:

```toml
[jina]
transport = "http"
url = "https://mcp.jina.ai/v1"
auth_env_var = "JINA_API_KEY"      # the NAME of an environment variable, never a token

[context7]
transport = "stdio"
command = "npx"
args = ["-y", "@upstash/context7-mcp"]
```

`transport` is `"http"` (needs `url`, optionally `auth_env_var`) or `"stdio"` (needs `command`,
optionally a string array `args` and a table of strings `env`); anything else is refused at parse time. `auth_env_var` names a
variable; the value it holds never reaches a rendered file.

This is distinct from `[mcp]` in `permissions.toml`, which controls which of a server's tools may
be called, not which servers exist. Where each harness receives servers is in
[harness support](harnesses.md); full detail is in
[servers](https://github.com/nielsmadan/loadout/blob/main/docs/tech/servers.md).

## Kits

A project names kits in `config.toml` (`kits = [...]`), by name and never by path. A name
resolves to `loadout/kits/<name>/` or `loadout/kits/<name>.toml` when the project vendored
it, then to the `kits/` folder of a source the machine's global manifest declares, and finally
to the bundled `frontend` or `backend` kit. With no machine config, the bundled kits come
first. Two sources offering one name is an error unless it is qualified as `source/name`. The bundled kits ship in the package and work
offline; they add no dependencies, permission grants, models or credentials.

Kits contribute instructions, skills, MCP servers and permissions through the same project
slices as directly authored source, as a tier beneath the project, so anything the project
declares outranks them. A vendored copy is source, not generated output: `check` reports one you
edited without failing, and `kit sync` and `sync --global` leave it as it is
([0014](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0014-a-vendored-template-is-source-not-output.md)).
`sync` in the project, in a terminal, offers to push the edit back to the kit
([0057](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0057-one-sync-reaches-every-project-and-a-vendored-edit-can-be-pushed-back.md)).

In a global source, a kit is either a directory, `kits/<name>/`, holding its own files
such as `instructions.md`, `permissions.toml`, `mcp.toml` and `skills/`, or a manifest,
`kits/<name>.toml`, that selects shared parts:

```toml
# kits/nextjs.toml
skills = ["review-typescript"]
instructions = ["typescript", "nextjs"]
mcp = ["github"]
permissions = ["node"]
```

Parts live under `kits/skills/`, `kits/instructions/`, `kits/mcp/` and
`kits/permissions/`, separate from the source's active folders, and several manifests can
reference the same part. Vendoring keeps one shared copy of a part; an update to a shared part
lists every affected kit and asks first, and a locally modified copy blocks it. See [kits](../guides/kits.md) and the
[kits reference](https://github.com/nielsmadan/loadout/blob/main/docs/tech/kits.md).

0.10.0 called a kit a template. Its spellings, `templates = [...]`, `[template.NAME]`,
`loadout/templates/`, a source's `templates/` folder and `templates` in `use`, are refused with an
error naming the new one
([0053](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0053-overlays-become-stealth-sources-and-templates-become-kits.md)).

## Permission rules

```toml
[shell]
default = "ask"
allow = ["git status", "git diff"]
ask = ["git commit"]
deny = ["git push"]

[mcp]
allow = ["docs/search"]
ask = ["docs/update"]
deny = ["docs/delete"]
```

- Shell entries are command strings. The renderer adapts their representation to each harness.
- MCP entries use `server/tool` or `server/*`.
- `allow`, `ask`, and `deny` are lists; omitted lists are empty.
- Any other table or key is refused by name, so a typo such as `[shel]` stops the sync instead of
  dropping its rules. `[opencode.extra]` takes any key.
- The strictest decision wins when the same entry appears in several tiers.
- An omitted shell default casts no vote in composition. An explicitly stated default does.
- `[shell] default` is rendered for OpenCode, Pi and Devin, which writes it as `Exec(*)` and
  renders `deny` as ask. Claude and Codex use native settings;
  Droid uses session autonomy; Cursor uses `approvalMode`. `loadout sync` names the targets a stated default does not reach.
  `default = "allow"` with a deny list is weaker than it looks; see
  [the catch-all default](https://github.com/nielsmadan/loadout/blob/main/docs/reference/overview.md#the-catch-all-default).
- A bare `"*"` shell entry is invalid. Use the `default` key for a catch-all.
- A plain shell entry is a prefix: `"git status"` also matches `git status --short`. An entry
  starting with `=` is exact: `"=git status"` matches that command and nothing longer. An exact
  entry may not contain `*`.

Exact entries render exactly for Claude, Cursor, Devin, OpenCode, and Pi. Codex and Droid cannot match a whole
command, so Loadout omits an exact `allow` or `ask` for them, leaving the command to their own
approval, and renders an exact `deny` as its prefix, which blocks more rather than less.
`loadout sync` reports each one.

Antigravity does not take the shell default: commands no rule matches go to its
`agentMode`, which the settings slice sets, and `loadout sync` reports the default as
not rendered. Antigravity omits exact allows, widens exact denies to word prefixes, and
refuses an exact ask unless a rule for the same command requires review or denial. A trailing glob in
an allow cannot safely become a word prefix because the prefix also allows the bare
command. Use a plain prefix when that is what you want. Ask and deny globs widen to
the preceding whole words. A restriction with no safe prefix stops sync.

Trailing shell globs can be represented by Claude, Cursor, OpenCode, and Pi. Loadout skips them for
Codex's literal prefix rules and Droid's literal permission lists. Cursor's `*` stops at `/`, so a
Cursor deny glob past the first word is widened to its word prefix. Devin has no glob: Loadout
leaves out an `allow` glob, widens an `ask` or `deny` glob to the words before its `*`, and refuses
one whose `*` is inside the first word in `ask` or `deny`.

Cursor has no `ask` list. An `ask` entry is left to Cursor's `approvalMode`, and an `allow` that
would also cover an `ask` is left out for Cursor, so that command still prompts. Devin lets an
`allow` at least as specific as an `ask` override it, so such an `allow` is left out for Devin too.
`loadout sync` reports each of these. Different matching behavior remains visible in the
[harness reference](harnesses.md#permission-portability).

The same format serves a global source's `permissions.toml`, a project's `loadout/permissions.toml`,
a kit's `permissions.toml`, and a stealth source's `permissions.toml`. In a project the tiers are
kit and shared, then every stealth source that targets the repository, merged with deny winning.

### Harness-specific entries

Native additions can be carried alongside portable rules:

```toml
[claude.extra]
allow = ["Read(//tmp/**)"]

[devin.extra]
allow = ["Fetch(domain:docs.example.com)"]
ask = ["Write(/etc/**)"]
deny = ["Read(~/.ssh/**)"]

[opencode.extra]
webfetch = "allow"
```

`[claude.extra]` takes `allow` and `deny`, and `[devin.extra]` takes `allow`, `ask` and `deny`:
lists of rule strings in that harness's own syntax, written after the portable rules in the same
list. They are passed through as written, so loadout checks only that each is a string, and for
Devin a non-empty one, which makes them the home for a rule the portable tables cannot say, such as Devin's
`Fetch(domain:*)` or `Read(…)`. Across tiers they combine like the portable rules: every tier's
entries are kept, and where one string is in two of Devin's lists the strictest wins, deny over ask
over allow. Init adopts any Devin rule with no portable form into `[devin.extra]`.

These entries are specific to their harness. Keep portable rules in the shared shell/MCP
sections whenever those sections express the behavior you need.
