---
title: Troubleshooting
description: Resolve drift, protected edits, missing sources, kit update conflicts, and harness setup notices.
---

# Troubleshooting

Start with the matching check command:

```sh
loadout check
loadout check --global
```

Run the first from the project root. Use the second for the machine-wide source.

## Files modified outside Loadout

Sync protects files whose content it cannot recognise as a Loadout-generated version.
It reports a diff and refuses to overwrite the edits.

1. Read the reported diff.
2. Move changes you want to retain into the appropriate Loadout source.
3. Run `loadout sync` again.
4. If the remaining output-only edits should be discarded, rerun sync with `--force`.

A file that holds a secret is never diffed. In place of its diff, sync prints one line naming
the file and counting the lines that differ, and its abort message says to read the file. Open
the file itself for step 1, then carry on with steps 2 to 4.

A harness granting a permission interactively can change a generated file. Record that grant
in `permissions.toml`, or in a [stealth source](guides/stealth.md)'s `permissions.toml` when it is yours alone, so it survives future syncs.

Loadout compares current output with the working source, committed source when available, and
what it last recorded writing. A destination shared between machines can still trigger a warning,
because one machine's record does not identify another machine's writes.

Outside a git repository or before a first commit, the working source and the record are the
baseline, so protection does not depend on git. On a first sync with no record yet, any file that
does not match the working source is refused. Review the named files when adopting an existing
setup, then pass `--force` once.

## Check reports drift

`check` labels each drifted file. `source-changed` and `missing` mean the source is ahead: run
the matching `loadout sync`, then check again.

`hand-edited` means the file was edited directly; follow the protected-edits steps above. This
includes a file the source no longer produces: sync refuses to retire it until you move the edit
into the source, delete the file yourself, or pass `--force`.
`orphaned` means loadout wrote the file and the source no longer produces it; the next `sync`
retires it.
`owned-key` means a key loadout writes in a file it shares with the harness, such as a server in
`~/.claude.json` added with `claude mcp add`, was edited there; port it into the source with
`/loadout`, or pass `--force` to discard it. `owned-key-removed` means such a key was removed
there: remove it from the source too, or pass `--force` to write it back.
`unknown` means loadout has neither a record of what it wrote nor a committed baseline, so it cannot
tell a source change from a hand edit: read the diff before syncing.
`unmanaged` is a file loadout did not write in a folder the harness reads whole, such as a skills
folder; port it and delete it. `unmanaged-link` is a link there; check where it points before
deleting it. `unparsable` is a shared file, global or a project's `.claude/settings.json`,
`.factory/settings.json` or `opencode.json`, that no longer parses, or is not even UTF-8: plain
`sync` refuses it with exit 3 and names it. Fix or delete it, then sync, or run `sync --force` to
replace it; one the source no longer renders has nothing to replace it with, so only fixing or
deleting it helps.

## Settings a harness saves itself

Some harness commands save a setting into a file loadout writes. Claude Code's `/model`, for
example, writes `model` into `~/.claude/settings.json`. Loadout owns that file, so the change is
drift like any other edit: `check` reports it and `sync` refuses to overwrite it.

Which keys count depends on the file. Claude Code's and Droid's `settings.json`, OpenCode's
`opencode.json` and Pi's `settings.json` are written whole, so any key the harness adds or changes
there is `hand-edited`, whether the source sets it or not. Codex's `config.toml`, Cursor's
`cli-config.json` and Devin's `config.json` are shared: loadout compares only the keys the source
sets, reports a change to one as `owned-key`, and leaves every other key to the harness.

### A model or effort picked in a session

The model and effort keys are the exception. `[sync] model_changes` in the global source's
`loadout.toml` decides what sync does when a harness saves one of them:

| Harness | Keys |
| --- | --- |
| Claude Code | `model`, `modelSettings` |
| Codex | `model`, `model_reasoning_effort` |
| Cursor CLI | `selectedModel`, `model`, `modelParameters`, `hasChangedDefaultModel` |
| Antigravity | `model` |
| Devin CLI | `agent.model` |
| Droid | `model`, `reasoningEffort`, `specModeModel` and `specModeReasoningEffort` under `sessionDefaultSettings`; not the autonomy level |
| Pi | `defaultProvider`, `defaultModel`, `defaultThinkingLevel` |

- **`restore`**, the default: sync writes the source's value back without `--force` and says so,
  `restored model in ~/.claude/settings.json (was claude-sonnet-5-5)`. A key the source does not
  set is removed: `removed model from … (was …)`.
- **`adopt`**: sync first writes the harness's value into the source fragment that sets the key,
  or the last fragment the harness block names when none does, prints
  `adopted model into settings/claude.json (was opus)`, then syncs from the changed source. The
  change shows in the source repository's `git status`; loadout commits nothing. Every other
  machine gets the value on its next sync. Sync stops and writes nothing when it cannot adopt a
  key, for example when no fragment is declared, the fragment belongs to another `[[source]]`,
  the value looks like a secret, or the source changed the key too since the last sync; the
  [configuration reference](reference/configuration.md#model-changes) lists every case.
- **`refuse`**: a model change is drift like any other edit, and the answers below apply.

```toml
[sync]
model_changes = "adopt"
```

The setting applies only when the model keys are the whole difference. If anything else in the
file changed too, sync refuses as usual and a note names the model keys it would have restored
or adopted. Under `restore` and `adopt`, `check` reports a model change as a note, not drift, and
`check --json` lists it under `model_changes`; a change `adopt` would refuse is drift. A model key
the source changed since the last sync, rather than the harness, is a source change like any
other. A key named in `preserve` is the harness's and the
setting never touches it. The setting covers the global harness files only: a harness saves the
model in its home folder, never in a project. `sync --force` adopts nothing.

### Any other key

There are two answers:

1. **Keep the setting in the source.** Port the new value into the fragment that sets it, such as
   the settings or Codex `defaults` fragment, or ask the `/loadout` skill to, then run
   `loadout sync`. Every machine gets the value, and the next change made in the harness is drift
   again.
2. **Hand the key to the harness.** Remove it from the source, if it is there, and name it in the
   harness block's `preserve`. Sync then copies the key from the file on disk into the file it
   writes, and `check` no longer reports changes to it, even when the source changed the same
   file since the last sync. One exception after upgrading from 0.13.0: until the first sync,
   a preserved key the harness changed, such as Pi's `lastChangelogVersion` after a Pi upgrade,
   is still `hand-edited` if the source changed that file too. Run `loadout sync --force` once:
   it keeps the preserved key and writes the source's change.

   ```toml
   [claude]
   settings = "claude"
   preserve = ["theme"]
   ```

   `preserve` takes top-level keys only, so preserving `modelSettings` hands Claude Code the whole
   key, every model's entry in it. A key the source still sets, or one a slice writes, such as
   `permissions`, or `enabledPlugins` when `[claude]` declares `plugins`, is refused with
   `preserve names generated key(s)`. A preserved key is copied from this machine's file, so a
   fresh machine starts without it until the harness writes it there.

   Codex needs no `preserve`, and `[codex] preserve` is a configuration error. Remove the key
   from the `defaults` fragment: the next `sync` deletes it from `config.toml`, and from then on
   it is Codex's. While Codex's value differs from the one loadout wrote, that sync refuses;
   `sync --force` deletes the key anyway.

What each harness writes, by the version checked:

| Harness | Action | Key | File | `check` reports |
| --- | --- | --- | --- | --- |
| Claude Code 2.1.312 | `/model` | `model` | `~/.claude/settings.json` | a model change; `hand-edited` under `refuse` |
| | `/effort`, or the effort in `/model` | `modelSettings` (`<model>.effortLevel`) | same | a model change; `hand-edited` under `refuse` |
| | `/plugin` install, enable or disable at user scope | `enabledPlugins` | same | `hand-edited` |
| | `/plugin marketplace add` | `extraKnownMarketplaces` | same | `hand-edited` |
| | `/theme`, `/config` | `theme` and the other keys the panel sets | same | `hand-edited` |
| | Making auto mode the default | `permissions` (`defaultMode`) | same | `hand-edited`; `permissions` cannot be preserved, so set `defaultMode` under `permissions` in the settings fragment |
| | Starting after an upgrade that retires a model name | `model` | same | a model change; `hand-edited` under `refuse` |
| | `claude mcp add --scope user` | `mcpServers` | `~/.claude.json` | `owned-key` |
| Codex 0.165.0 | `/model` | `model`, `model_reasoning_effort` | `~/.codex/config.toml` | a model change when `defaults` sets them, as it does after `init` adopts them; under `refuse`, `owned-key`, or `owned-key-removed` when Codex deletes one; nothing when `defaults` does not set them |
| | Approving an MCP tool for good | `mcp_servers.<server>.tools.<tool>.approval_mode` | same | `owned-key` for a server the source defines |
| | Installing, enabling or disabling a plugin | `plugins."<name>@<marketplace>"` | same | `owned-key` when `[codex]` declares `plugins` |
| | Service tier, theme, status line | `service_tier`, `tui` | same | `owned-key` when `defaults` sets them, as it does after `init` adopts them; nothing otherwise |
| | Trusting a project | `projects` | same | nothing; `init` leaves it to Codex |
| Cursor CLI 2026.11.05 | `/model`, `--model` | `selectedModel`, `model`, `modelParameters`, `hasChangedDefaultModel` | `cli-config.json` | a model change for a key the settings fragment sets; `owned-key` under `refuse`; nothing otherwise |
| | Any start of the CLI, `/sandbox` and other settings | `version`, `editor`, `approvalMode` and the other keys | same | `owned-key` for a key the settings fragment sets; nothing otherwise (the start was observed in a container) |
| | "Add to allowlist" at an approval prompt | `permissions` | same | a change to the key loadout owns (read from the bundle, not observed) |
| Antigravity 1.6.1 | `/model` | `model` | `antigravity-cli/settings.json` | A managed model change when a settings fragment names it |
| Devin CLI 3000.14.30821 | `/model` | `agent.model` | `config.json` | a model change when a settings fragment sets it; `owned-key` under `refuse`; nothing otherwise |
| | The first command that loads config, and the first signed-in run | `version`, `devin`, `shell`, `theme_mode` | `config.json` | nothing; loadout leaves these keys to Devin |
| | Turning subagents off in a session | `subagents_enabled` | same | `owned-key` when a settings fragment sets it; nothing otherwise |
| | "Allow globally" at an approval prompt | `permissions` | same | a change to the key loadout owns (from Devin's docs, not observed) |
| Droid 0.251.0 | `/model`, and the reasoning-effort picker | `sessionDefaultSettings` (`model`, `reasoningEffort`, `specModeModel`, `specModeReasoningEffort`) | `~/.factory/settings.json` | a model change; `hand-edited` under `refuse` |
| | The autonomy picker | `sessionDefaultSettings`, its autonomy level | same | `hand-edited` |
| | `/settings` | `theme` and the other keys it sets | same | `hand-edited` |
| | Installing or enabling a plugin, adding a marketplace | `enabledPlugins`, `extraKnownMarketplaces` | same | `hand-edited` |
| | Trusting a folder | `trustedFolders` | same | nothing; loadout preserves it |
| OpenCode 2.2.0 | Picking a model in the TUI | recent and favourite models | `~/.local/state/opencode/model.json` | nothing; loadout does not write it |
| | TUI settings | | `~/.config/opencode/cli.json` | nothing; loadout does not write it |
| | The desktop app's shell setting | `shell` | `~/.config/opencode/opencode.json` | `hand-edited` |
| | `opencode plugin add`, `opencode mcp add --global` | `plugins`, `mcp` | same | `hand-edited` |
| Pi 1.4.0 | `/model`, then Ctrl+S | `defaultProvider`, `defaultModel` | `~/.pi/agent/settings.json` | a model change; `hand-edited` under `refuse` |
| | `/thinking`, then Ctrl+S | `defaultThinkingLevel` | same | a model change; `hand-edited` under `refuse` |
| | `/settings`, `/scoped-models` | `theme`, `modelThinkingLevels`, `enabledModels` and others | same | `hand-edited` |
| | `pi install`, `pi config` | `packages` | same | `hand-edited`; `packages` belongs to the `plugins` slice and cannot be preserved |
| | Starting after an upgrade | `lastChangelogVersion` | same | nothing; loadout preserves it |
| | pi-permission-system's `/permission-system` | `yoloMode`, `debugLog`, `permissionReviewLog` | `~/.pi/agent/extensions/pi-permission-system/config.json` | `hand-edited`; the source has no place for these keys, so preserve them |
| | `/mcp`: enable, disable, or change exposure | `enabled`, `exposure`, `toolExposure` in a server's entry | `~/.pi/agent/mcp.json`, or `.pi/mcp.json` for a project server | `hand-edited`; `preserve` cannot reach inside `mcpServers`. Turn a server off with an `[mcp]` deny rule such as `"docs/*"`; exposure has no source form in 1.0 |
| | `/mcp` "Disable in this project" | an override entry in `mcpServers` | `.pi/mcp.json` | `hand-edited`, once the project has servers in `loadout/mcp.toml`; the same deny rule in the project's `permissions.toml` is the source's form |

Loadout writes Pi's `settings.json` only when `[pi]` declares `plugins`; without it, none of the
Pi rows on that file is drift. A `[pi] settings` fragment without `plugins` is a configuration
error that every command reports, exit 3, so sync stops before it could retire the file; add
`plugins = []` to keep the settings.

At project scope, Claude Code saves a "don't ask again" permission to `.claude/settings.local.json`,
which a project source does not write (a [stealth source](guides/stealth.md) does, and keeps it); record it in a stealth source's `permissions.toml` to keep it with the source. A
plugin enabled at project scope goes into `.claude/settings.json` or `.factory/settings.json`.
Claude Code's `enabledPlugins` there stays as the harness wrote it until the project has a
`loadout/settings/claude.json`; from then on that file holds every key no slice writes, and a key
the harness adds is `hand-edited`. Droid's project `enabledPlugins` belongs to the `plugins` slice,
so a plugin enabled there is `hand-edited`: declare it in `loadout/plugins.json`.

## A stealth source refuses a target or an output

Messages from a stealth source start `stealth NAME:` and name the target. Each refusal leaves the rest of that
target's outputs, and the other targets, to proceed unless noted. See the
[stealth sources guide](guides/stealth.md).

| Message | Cause and fix |
| --- | --- |
| `the team tracks X; the stealth source does not write it` (exit 3) | A commit or branch now tracks that path. The stealth source never writes or retires a tracked path, and `--force` does not change that; take the output out of the stealth source, or stop tracking the path |
| `X is written by stealth source OTHER; the stealth source does not write it` (exit 3) | Another stealth source, a project or the global source records that path. Each path has one owner |
| `X would show in git status: …` (exit 3) | After the `info/exclude` block was written, git would still show the path, because a later `!` line in an ignore file re-includes it or nothing ignores it. Remove that line |
| `X exists and loadout did not write it` or `X was edited outside loadout` (exit 1) | A guard finding; the whole target is held back. Port the edit into the stealth source, or `sync --stealth NAME --force`. For a file that existed before the stealth source, `--force` replaces it and the exclude block then hides what was there |
| `… already holds a value the stealth source did not write` or `MCP server S … was not written by loadout` (exit 3) | A key in a shared document, or a server in `~/.claude.json`, has a different value that the stealth source never wrote. `--force` does not replace it; remove it, or move it into the stealth source |
| `F already defines the MCP server S, which the stealth source also defines` (exit 3) | A user-level file of Codex, Cursor, Devin, Droid, OpenCode or Pi defines that name; the stealth source would merge into or replace it. Rename one |
| `the stealth record F cannot be read` or `… was written by a newer loadout; upgrade loadout` (exit 3) | Fix the file; `--force` treats an unreadable record as empty, and never a newer one. Another stealth source's bad record blocks `sync`: run `loadout stealth remove NAME --force` for it, or delete it when the message says it names no stealth source |
| `another loadout process (pid N) is syncing …`, `another process holds L; wait for it to finish …` or `Claude Code holds F.lock` (exit 3) | A concurrent run (with no live loadout pid to name, the lock file `L` is named instead), or a Claude session saving `~/.claude.json`. Wait and run again. A `F.lock` left by a killed process is taken over once it is more than 10 seconds old, with a note ([below](#sync-waits-then-fails-naming-a-lock)) |
| `Claude Code reads F, not …/.claude.json` (exit 3) | A legacy `.config.json` or `CLAUDE_CODE_CUSTOM_OAUTH_URL` makes Claude read another file. Move the legacy file, or unset the variable |
| `the targets were matched under HOME …` (exit 3) | The record was written under another `HOME`. Nothing is retired; run with that `HOME` |
| `skipped: …` | The folder is not a git checkout, is a submodule or a linked worktree, or is a bare repository. Nothing was written and the exit code is unchanged. `skipped: …` with a git error, or an unsafe target, is exit 3 |

## `overlay` is now `stealth`

loadout 0.10.0 called a stealth source an overlay. This version refuses the old spellings, and
each refusal first tells you to remove the old overlay with 0.10.0 (`R` below is
`` `uvx --python 3.13 --from git+https://github.com/nielsmadan/loadout.git@v0.10.0 loadout overlay remove NAME --yes` ``):

| Message | Fix |
| --- | --- |
| `` `overlay` is now `stealth`; first remove any overlay 0.10.0 registered with R, then use `loadout stealth add`, `list` or `remove` `` (exit 2) | Run R for each overlay, then use `loadout stealth` |
| `` `--overlay` is now `--stealth`; first remove any overlay 0.10.0 registered with R, then use `loadout sync --stealth NAME` `` (exit 2) | Run R for each overlay, then use `--stealth NAME` with `sync` and `check` |
| `` F: `[overlay]` is now `[stealth]`; first remove any overlay 0.10.0 registered with R, then rename the table `` (exit 3) | Run R for each overlay, then rename the table in that `loadout.toml` |
| `` F still registers the 0.10.0 overlay NAME; remove it first with R `` (exit 3) | `~/.config/loadout/overlays.toml` lists an overlay. Run R for each name |
| `` F is 0.10.0's overlay registry and cannot be read (…) `` (exit 3) | Fix `overlays.toml` and run R, or delete it if no overlay is left |
| `` WARNING: F still registers the 0.10.0 overlay NAME; remove it first with R `` (from `stealth list`, exit 0) | As above; `stealth list` prints its list and then this warning, or the cannot-be-read message, instead of refusing |
| `` F still holds the 0.10.0 overlay block NAME; remove it first with R `` (exit 3) | That repository's `.git/info/exclude` has a `# >>> loadout overlay NAME` block. Run R |

This version does not migrate what 0.10.0 recorded for an overlay; it only looks for it so that
it can refuse. While `overlays.toml` lists an overlay, `stealth init`, `stealth add`, `stealth remove` and the
stealth part of `sync` and `check` refuse (a project or the global source still syncs, with exit
3); `stealth list` still lists, then warns. A target whose `.git/info/exclude` still has an
overlay block is refused on its own, while the other targets sync; `init project` refuses there too, so the overlay's personal files are not
adopted into the team's source. Run R for each overlay `loadout overlay list` printed, ideally
before upgrading; see [upgrading from 0.10.0](guides/stealth.md#upgrading-from-0100), which also
says what to delete by hand.

## Sync or check refuses a global setup

A folder holding a `loadout.toml` renders only if it is this machine's registered global source.
Anywhere else, `sync` and `check` exit 3 before reading it, and say why: this machine has no
registered source, so run `loadout init global <folder>` to register this one; or another source
is registered, so add `--registration replace` to register this one instead. A machine config
that does not load is reported as its own error, by `init global` too, which never replaces it:
fix the key it names, or delete the file and run `loadout init global` again, or, when it cannot
be read, fix the file's or its folder's permissions.

A machine config kept as a symlink, such as one into a dotfiles repository, is read through the
link by every command. Loadout never writes through it: `init global` of the source it already
registers changes nothing there, and an init that would change the registration exits 3, naming
the link's target and printing the lines to put in it. Add them yourself, or replace the link
with a regular file and run init again.

A folder a [named target](reference/configuration.md#named-targets) declares as its source
renders through `loadout sync --target NAME`, which the refusal names.

## A named target refuses to sync

Every refusal below exits 3 and writes nothing, and `--force` does not answer any of them.

- `… would write outside what belongs to it`: a path is outside the target's homes, inside
  another configuration's, or recorded by it. Give each configuration its own destinations. To
  drop a harness the target has no home for, remove it from the target's source or add its
  variable to `env`.
- `… points into target NAME's home, so this run cannot tell …`: the shell has a target's
  harness variables. Run the command with the `env -u …` form the message prints.
- `XDG_CONFIG_HOME selects … while targets are declared in …`: run the command with
  `env -u XDG_CONFIG_HOME`.
- `cannot check that the default configuration stays out of …`: the default configuration does
  not render, or its records cannot be read. Fix what the message names first.
- `the record … cannot be read`: delete it only if its configuration no longer writes there.
- `another loadout process is writing this machine's global configuration`: wait for it, then
  run again.

## Sync waits, then fails naming a `.lock`

`Claude Code holds …/.claude.json.lock` or `Pi holds …/settings.json.lock` (exit 3), after sync
has waited about 15 seconds. The harness was saving that file, `~/.claude.json` or Pi's
`settings.json`, and holds its lock; sync waits for it and writes nothing to the file without it.
Close the session that is saving, or wait, then run sync again.

A lock directory can outlive the process that made it, when a harness or sync is killed mid-save.
Claude Code and Pi treat a lock directory untouched for more than 10 seconds as stale and reclaim
it, and so does sync, with `note: took over …/.claude.json.lock, untouched for N s; the session
that held it is gone`. A session that is still saving touches its lock every 5 seconds, so sync
waits for it instead. If sync keeps failing while no `claude` or `pi` process is running here,
something else is still refreshing the lock, such as a session on another machine or in a
container that shares this home folder.

`Pi saved …/settings.json during the sync, so it was not written; run sync again` (exit 3) means
Pi saved its settings while sync was rendering them. Sync wrote nothing to the file; run it again.

## Sync refuses a skill or agent name

```text
loadout: Claude Code writes /home/you/.claude/skills/synced itself; rename the skill 'synced' so the two do not overwrite each other
```

A few names belong to a harness, which writes them into a folder Loadout writes too: Claude Code's
`synced` skill, and Droid's `scrutiny-feature-reviewer` and `user-testing-flow-validator` droids.
A global skill or agent with one of those names would overwrite the harness's file, or be
overwritten by it, so `sync` and `check` exit 3 before writing anything. Rename the skill or agent
in the source and sync again.

## Sync notes a repeated heading

```text
note: claude.instructions: the instruction document repeats the heading "## Testing", from instructions/workflow.md and instructions/claude.md; keep one section, with /loadout
```

Two fragments selected into one instruction document each bring the same Markdown heading, so
the harness reads that section twice. Merge the two sections into one fragment, or ask the
`/loadout` skill to. The note is advisory: sync still writes, and `check`'s exit code is
unaffected. See [composition](guides/composition.md#combine-sources).

## A skill named README, or a skill that stopped updating

A skill is `skills/<name>/SKILL.md`. Older versions also read every `skills/*.md` file as a skill,
so a `skills/README.md` rendered as a skill named `README`. Loadout no longer renders those files,
and the next `sync` retires the folders it wrote for them, such as `~/.claude/skills/README/`,
unless you edited them. A skill you kept as `skills/<name>.md` must move to
`skills/<name>/SKILL.md`; `sync` and `check` name any loose file they skip.

## No global configuration

Run:

```sh
mkdir -p ~/agent-config
loadout init global ~/agent-config
```

`init global` needs the directory to exist; it refuses a missing one with `selected directory
must exist`. Then configure the created source as described in [global setup](guides/global.md).
A project-only setup does not require global configuration.

If a machine configuration already exists, inspect its `source` path first.
`loadout init global --registration replace` is for deliberately replacing that machine selection.

## No targets declared

A manifest must declare at least one `[<harness>]` block. `init global` writes one for each harness
it adopted; if they were removed, add one back as in the
[harness-block example](guides/global.md#choose-your-harnesses).

## A fragment cannot be found

Check the name against the selected source's directory:

- `instructions = ["workflow"]` needs `instructions/workflow.md`.
- `settings = "claude"` needs `settings/claude.json`.
- A relative source path is resolved from the manifest directory; absolute and `~/` paths are
  used as they are.
- A source's `use` list may exclude the requested slice.

If several sources offer the same name, loadout does not pick one: it refuses the unqualified
name and lists the candidates it found. Qualify it with the source name, such as
`migrated/workflow` for the source `init global` wrote, to choose. A command for
inspecting resolution directly is not available in 1.0.

## A kit cannot be found

Loadout first checks the project's vendored copy in `loadout/kits/`, then the `kits/`
folder of each source declared by the machine's global manifest, where a kit is either a
`<name>/` directory or a `<name>.toml` catalog manifest, then the bundled kits (`frontend` and
`backend`), which ship with loadout and also resolve on a machine with no global configuration.

Run `loadout kit list` and inspect those sources. Clone or update an external source using
your normal git workflow. Loadout does not fetch it automatically.

If two sources offer the same name, use a qualified name such as `company/python`.

## A vendored kit will not update

`loadout kit sync NAME` refuses to overwrite a copy that has changed since it was
vendored, or whose original hash cannot be verified. It prints a diff for you to reconcile.
`loadout sync --global` leaves such a copy as it is too, with a note. If the changes belong in
the kit, run `loadout sync` in the project in a terminal to [push them back](guides/kits.md#push-an-edit-back).

Keep project-specific changes in project fragments rather than editing the shared kit
copy where possible. See [kit updates](guides/kits.md#update-a-vendored-kit).

A modified vendored source is not itself generated-file drift. `check` reports it without
failing solely for that reason.

## A removed skill or file is still present

When the source stops producing a file Loadout wrote, such as a removed skill or a disabled
output, `check` reports it as `orphaned` and the next `sync` deletes it, printing
`retired <path>`. A file you edited since Loadout wrote it is refused instead, as described under
[check reports drift](#check-reports-drift). A file Loadout never wrote is left alone; in a folder
the harness reads whole, such as a skills folder, `check` reports it as `unmanaged` so you can
port it into the source and delete it.

The bundled `loadout integrate skill uninstall` command has its own ownership-aware cleanup for
the skill it installed.

## A harness misses part of the configuration

Check the [support table](reference/harnesses.md). Some slices are global-only, and some depend
on a harness extension or adapter.

For OpenCode skills, check
[`OPENCODE_DISABLE_CLAUDE_CODE_SKILLS`](reference/harnesses.md#opencode-skills).
After installing new skills or changing harness startup configuration, restart the agent session.

## Init could not convert a setup

When init fails part way it puts every file it changed back and exits 1. Your setup is as it was
before, and init kept no backup. When it cannot plan the conversion, it exits 2 without changing
anything. Either way it recommends the bundled `/loadout` skill, which can do the conversion with
you. At a terminal it offers to copy the skill into your current setup. Without one, it prints the
command instead, for example `loadout integrate skill copy --harness claude`. Then start the skill
in that harness and ask it to set up loadout. A different `loadout` skill already in one of those
folders is refused rather than overwritten; remove it, or use the copy that is there.

## An earlier init was stopped part way

An init killed before it finished leaves its changes in place and a backup in
`$XDG_STATE_HOME/loadout/backups/`, and every later init stops there until it is put back. Run
`loadout init project` or `loadout init global` at a terminal and answer yes: it puts back every
path that init changed, losing any edit made to those paths since, and then exits. Run init again
to adopt. Without a terminal, init exits 2 and says so. A backup from another version of loadout
cannot be put back; init names its directory, which you delete.

## Unexpected internal error

Exit code `4` includes a traceback. Report it in the
[issue tracker](https://github.com/nielsmadan/loadout/issues) with the command, Loadout revision,
and a minimal configuration that reproduces it. Remove secrets and private source content from
the report.
