---
title: CLI reference
description: Loadout commands, scope flags, profile selection, stealth sources, init, kit operations, integrations, and exit codes.
---

# CLI reference

Run `loadout --help` or `loadout COMMAND --help` for the installed version's help, and
`loadout --version` for the installed version. Commands default to the current directory. Run
them from the source or repository root, or supply `--root PATH`; `sync` and `check` also work from
a subfolder (see [which folder they act on](#which-folder-sync-and-check-act-on)).

## Render and check

```sh
loadout sync
loadout check
loadout sync --root /path/to/repository
loadout check --root /path/to/repository
loadout sync --global
loadout check --global
loadout sync --global --profile focused
loadout check --global --profile focused
loadout check --staged
```

| Option | Commands | Meaning |
| --- | --- | --- |
| `--root PATH` | `sync`, `check` | Directory containing the source/project configuration, a stealth folder, or a repository a stealth source targets; a `loadout.toml` there renders only when the directory is this machine's registered global source, and then every [project that uses a kit](#kit-changes-across-projects) follows |
| `--global` | `sync`, `check` | Resolve the source and default profile from this machine's configuration, then render every registered [stealth source](#stealth-sources), then every [project that uses a kit](#kit-changes-across-projects) |
| `--target NAME` | `sync`, `check` | Render only the [named target](configuration.md#named-targets) `NAME`: its source's global scope, into its own homes. It takes no `--profile` or `--staged` (exit 2) |
| `--stealth NAME` | `sync`, `check` | Render only the registered stealth source `NAME`, for every target it matches. `kit add`, `kit list` and `kit remove` take it too, to work on that stealth source's kits; see [kits](#kits) |
| `--profile NAME` | `sync`, `check` | Select a global manifest profile; without it, the registered global source uses the machine's profile and any other root uses `default` |
| `--force` | `sync` | Overwrite generated files protected as modified outside Loadout; for stealth sources, see [`--force`](#stealth-sources) |
| `--json` | `check` | Emit `status`, `exit_code`, each out-of-sync `path`, each model change and any notes as JSON; not with `--staged` |
| `--staged` | `check` | Validate what the Git index would commit, rendered in a temporary tree; this is what the pre-commit hook runs. Stealth sources are never part of it |

`--root`, `--global`, `--stealth` and `--target` are mutually exclusive. `--global` without a machine config exits 3 with
``no machine config at <path>; run `loadout init global` first``.

### Named targets

`sync --target NAME` and `check --target NAME` read `targets.toml`, print the target's source,
profile and homes, and act on those alone; no project, stealth source or kit is touched. The
working directory and the machine configuration's source play no part. Drift, `--force` and
`check --json` work as for a global sync, and `--json` adds a `target` object with `name`,
`source`, `profile` and `env`.

Exit 3 covers an unknown name, an invalid `targets.toml`, anything that would write or retire
outside the homes that belong to the run, the default's included, and a target run that cannot
tell where the default writes ([named targets](configuration.md#named-targets)); nothing is
written.
Global syncs and target checks wait up to 30 seconds for each other, then exit 3, `another
loadout process is writing this machine's global configuration`.

### Which folder sync and check act on

Without `--global`, `--stealth` or `--target`, `sync` and `check` start at the working directory, or at
`--root`, and walk up to the nearest folder holding a manifest: a project's `loadout/config.toml`,
or the `loadout.toml` of the registered global source or a registered stealth folder. The walk
stops at the repository's top level, or at the home folder outside a repository, so nothing
outside the repository is picked up; a folder outside both is used as it is. A project below the
repository's top, such as `apps/web` in a monorepo, wins over one at the top when you are inside
it. With no manifest found, the folder is a repository a stealth source targets (below), or the
error is `no manifest found`.

An interrupted sync is completed by the next sync. Ctrl-C stops it with exit 130 and
`sync stopped with Ctrl-C; run it again to finish`; the files it wrote stay, `check` reports the
rest as `source-changed` or `missing`, never as hand-edited, and no partly written file is left.

Every run picks its profile by one rule: `--profile` when given; otherwise the machine config's
`profile` when the root is the registered global source, whether named by `--global`, by `--root`,
by a git hook or by init; otherwise `default`. So a manual sync and a hook-run sync of the global
source render the same profile, and neither retires the other's outputs. A machine config that
cannot be read, a folder in its place included, stops a run at a global source rather than fall
back to `default`, which would retire the profile's outputs; a git hook there stops too, after git
has finished, and says what to run once the config is fixed. A project, hooks included, falls back
to `default`.

`sync` writes generated outputs. It rewrites only files whose bytes change, so an unchanged file
keeps its modification time, prints `wrote <path>` for each one it changed, and ends with
`N written, M unchanged`, or `Up to date.` when nothing changed. It also retires what it wrote
before and no longer renders, printing `retired <path>` and adding `, N retired` to the summary:
an unchanged file is deleted with its `.gitignore` entry, and a shared file loses only the keys
loadout recorded writing. A retired file edited since sync wrote it is refused like any other
hand edit. `check` compares them with the current source and reports
drift without rewriting the generated files, so `check` is the preview of `sync`; there is no
`sync --dry-run`. In Codex's `config.toml`, loadout manages only the MCP servers named by its
source definitions or permissions. Extra servers added by Codex or other tools cause no drift
and survive sync, including `--force`. Each drifted file carries a kind, judged by the same
comparison `sync` uses to refuse an overwrite: `source-changed` (the source moved on; run `sync`), `hand-edited` (it differs
from what sync last wrote, including bytes that are not UTF-8, which are shown with `�` in
their place; port the edit into the source with `/loadout`, or `sync --force` to discard it), `owned-key` (a key loadout writes in a file it shares with the harness, such as a
server in `~/.claude.json`, was edited there; port it with `/loadout`, or `sync --force` to discard
it), `owned-key-removed` (such a key was removed there; remove it from the source too, or
`sync --force` to write it back), `unknown` (no record and no committed baseline to judge by;
review the diff, then port or discard the same way), `missing` (not written yet; listed on
one line with no diff, since its content is the source's),
`orphaned` (sync wrote it, the source no longer produces it, and the next `sync` retires it), or
`unmanaged` (loadout did not write it, but it sits in a folder the harness reads whole, such as a
skills folder or Codex's rules folder; port it with `/loadout`, then delete it — `sync` warns
about it and carries on), `unmanaged-link` (a link loadout did not create in such a folder; it has
nothing to port, so check where it points before deleting it), or `unparsable` (a file loadout shares with a harness, such as
`~/.claude.json`, or in a project `.claude/settings.json`, `.devin/config.json`, `.factory/settings.json` or `opencode.json`, no longer parses, including one that is not even UTF-8, or parses but cannot hold loadout's keys, such as a JSON
array or a TOML scalar where a table goes: fix or delete it and sync, or `sync --force` replaces it
outright, except a personal document a stealth source writes, which only fixing or deleting it
clears; plain `sync` refuses with exit 3 and names the file. One the source no longer renders
has nothing to replace it, so `sync` refuses it with or without `--force` until it is fixed or
deleted). Settings a harness saves itself, such as Claude Code's theme, are drift too; see
[settings a harness saves itself](../troubleshooting.md#settings-a-harness-saves-itself).

A model or effort a harness saves itself, such as Claude Code's `/model`, is not drift unless the
global source sets `model_changes = "refuse"` under [`[sync]`](configuration.md#model-changes).
Under `restore`, the default, `sync` writes the source's value back and prints
`restored <key> in <file> (was <value>)`, or `removed <key> from <file> (was <value>)` for a key
the source does not set. Under `adopt` it first writes the harness's value into the source
fragment, prints `adopted <key> into <fragment> (was <value>)`, or `adopted the removal of <key>
from <fragment> (was <value>)` for a key the harness deleted, and then syncs from the changed
source. A key it cannot adopt prints `WARNING: cannot adopt <key> from <file>: <reason>` and stops
the sync with exit 1, writing nothing; the reasons are in
[configuration](configuration.md#model-changes). `check` prints
`note: <file>: <keys> was changed outside loadout; the next `loadout sync` restores it` (or
`adopts it into the source`) and does not exit 1 for it. Under `adopt`, one key sync cannot adopt
stops the whole adoption, so `check` then reports every model change as drift of the kind the
guard gives it (`hand-edited`, `owned-key` or `owned-key-removed`), with
`note: the next `loadout sync` cannot adopt …`. When the file
changed in another way as well, it is drift of its usual kind, and a refused `sync` adds, on
stderr after the diff, `note: the change to <keys> in <file> would have been restored if nothing
else in the file had changed`. `sync --force` writes the source's value and adopts nothing.

On a terminal, a diff that any command shows is colored: removed lines red, added lines green,
hunk headers cyan and the two file lines bold. `check` also shows each `DRIFT` line in
yellow and the up-to-date line in green, for stealth sources too. Output to a pipe or a file stays plain,
as do `--json` and the complete diff a truncated sync abort keeps; stdout and stderr are judged
separately. `NO_COLOR` set to any non-empty value turns color off and wins over everything else.
`FORCE_COLOR` set to a non-empty value other than `0` or `false` keeps color on a pipe, and
`TERM=dumb` turns it off when `FORCE_COLOR` does not force it.

`check --json` prints one object with `status`, `exit_code`, `drift`, a list of `{"path", "kind"}`
with the same kind per path, `model_changes`, a list of `{"path", "keys", "next_sync"}` where
`next_sync` is `restore` or `adopt`, and `notes`, and exits with the same code as `check`. A model
change alone leaves `status` `clean`:

| `status` | `exit_code` | When |
| --- | --- | --- |
| `clean` | 0 | every generated file matches the source |
| `drift` | 1 | at least one file is listed in `drift` |
| `error` | 2, 3, 4 or 130 | a usage, source or unexpected error, or Ctrl-C; `error` holds the message. When a stealth source takes part, `errors` lists each one instead (see [stealth sources](#stealth-sources)) |

How `sync`
tells its own output from an edit, what it retires, and what it leaves alone is described in
[what sync protects, retires and reports](https://github.com/nielsmadan/loadout/blob/main/docs/tech/sync.md).
A refused `sync` prints the diff for each file it refuses; when the terminal shortens it, the
whole diff is in `$XDG_STATE_HOME/loadout/sync-abort.diff`. A file holding what looks like a secret
is never diffed: one line names it, so read the file directly.

The registered global
source may also hold a project configuration, and then renders both scopes. Any other root holding
a `loadout.toml` is refused with exit 3 before anything is read or written, its project
configuration included. The refusal names its cause: this machine has no registered source (run
`loadout init global <that folder>`), or another one is registered (add `--registration replace`).
A machine config that does not load is reported as its own error instead. `integrate git-hooks install` and the `kit` commands refuse such a root too, rather than installing hooks that would refuse every commit; `check --staged` refuses one in the index the same way, under any case spelling
of its name, since a case-insensitive disk reads `Loadout.toml` as the manifest; a commit that
removes one is not refused for HEAD still holding it. Registering is the
trust decision: `loadout init global <path>` registers a folder, and there is no other way to
render one.

`check --staged` reads the index Git supplies, including `GIT_INDEX_FILE`, and needs git: when it
cannot run git it exits 3 and says so. Its inputs, refusals and timing are in
[Git integration](https://github.com/nielsmadan/loadout/blob/main/docs/tech/git-integration.md).

JSON output (`init --json`, `check --json`) is not covered by a stability promise in 1.0.

Use `--force` only after reviewing the reported output edits and deciding to discard them.
It does not resolve invalid sources or merge a modified vendored kit.

## Stealth sources

Your own agent config in repos you don't control, kept out of git. A stealth source renders your
own configuration into repositories that have not adopted loadout; see the
[stealth sources guide](../guides/stealth.md). Its folder holds a `loadout.toml` with a
`[stealth]` table ([schema](configuration.md#stealth-sources)), and it renders only once
registered.

0.10.0 called a stealth source an overlay. The old spellings are refused with a message that
gives the 0.10.0 `overlay remove` command to run first, then names the new spelling: `loadout
overlay` and `--overlay` with exit 2, an `[overlay]` table with exit 3. The old state is not
migrated: while 0.10.0's `overlays.toml` lists an overlay, `stealth init`, `stealth add`, `stealth remove` and
stealth `sync` and `check` exit 3, and so do `sync`, `check` and `init project` for a target still
holding an overlay's exclude block. `stealth list` exits 0 and, after the list, prints the same
message on stderr as a warning; see
[upgrading from 0.10.0](../guides/stealth.md#upgrading-from-0100).

```sh
loadout stealth init ~/agent-config/work --targets "~/work/app*"
loadout stealth add ~/agent-config/work
loadout stealth add --name work-api
loadout stealth list
loadout check --stealth work
loadout sync --stealth work
loadout stealth remove work --yes
```

| Command | Result |
| --- | --- |
| `stealth init [DIRECTORY] --targets PATTERN... [--name NAME] [--harness NAME]...` | Start a stealth source: write a minimal `loadout.toml` in `DIRECTORY` (default the current directory, created if missing), then register it as `stealth add` does; see below |
| `stealth add [DIRECTORY] [--name NAME]` | Register the stealth source in `DIRECTORY` (default the current directory) under `NAME` (default the folder's name in lowercase; lowercase letters, digits and hyphens, at most 63 characters; any other name is a usage error, exit 2). It loads the manifest first, so a manifest error stops it. Adding a folder again under the name it is registered with changes nothing and prints `stealth source NAME is already registered at FOLDER` (exit 0); a folder whose `stealth remove` is unfinished is refused, naming that command (exit 3). It refuses this machine's registered global source, a name registered to another folder (naming that folder), a folder already registered under another name (under any spelling of its path, such as another case on macOS), and a folder whose earlier record is held under another name |
| `stealth list` | One line per stealth source, with no header: its name, its folder (under your home folder as `~/`), its `targets` patterns and how many checkouts they match now, found as `sync` finds them, such as `work  ~/agent-config/work  ~/work/app*  (3 checkouts)`. A source whose manifest cannot load shows `(cannot load: …)` in place of the patterns and count. A record that no registration names is listed with the command that removes it |
| `stealth remove NAME [--force] [--yes]` | Retire everything the stealth source wrote, then delete its record and registration; see below |

`stealth init` writes only `loadout.toml`: a `[stealth]` table with the `--targets` patterns, one
`[[source]]` entry named after the stealth source with `path = "."`, and an empty table for each
harness. `--targets` is required and repeatable, and is validated as the `[stealth]` table is; a
pattern under your home folder given as an absolute path is written with `~/`. Without it,
`stealth init` exits 2 with an example. The harnesses come from the `--harness` flags; without
them, from the machine config's `harnesses`; without those, from detection: each harness whose
global configuration is present. With none of them it exits 2. It refuses with exit 3, before
writing anything, a folder that already holds a `loadout.toml` (it never overwrites one), the home
folder, a folder that holds a harness home, invalid targets, a target that would hold or be inside
the folder, anything `stealth add` refuses, and 0.10.0 leftovers. A target containing a control
character, or a byte that is not UTF-8, is invalid. `stealth init` and `stealth add` both check each pattern's fixed parent, the
part before its first wildcard: a pattern that can only match inside the stealth folder, such as
`~/agent-config/work/app*` for the folder `~/agent-config/work`, is refused. Which checkouts
match, and whether one holds the stealth folder, is checked again on every `sync` and `check`. It then lists the checkouts the patterns match now and
those it would skip, with the reason, registers the folder without asking, and prints the next
steps: `check --stealth NAME` to preview, then `sync --stealth NAME`. It does not sync, so nothing
is written into a target until you do. It takes no `--yes` (exit 2).

`stealth remove` asks `remove stealth source NAME and retire its N recorded outputs? [y/N]`; declining
exits 0 with `declined; no changes made`. Without a terminal it needs `--yes` and otherwise
exits 2. It works from the record, so it still works when the stealth folder or a target is
gone, and it takes the name of a record whose registration was lost. For a target that is gone it
prints `PATH is gone; nothing there was retired. If you moved it, in its new location delete
FILES and the "loadout stealth NAME" block in .git/info/exclude, and take the stealth source's keys
out of DOCUMENTS`, naming each file the stealth source wrote there and each shared document it
added keys to, and still exits 0; a full `sync` that drops a vanished target says the same. A file
edited since it was written is refused (exit 1) and `--force` retires it anyway, after moving it to
`FILE.backup` (a `FILE.backup` already there makes it refuse that file instead); `--force` also forgets a target
that cannot be reached and strips its `~/.claude.json` servers. While a removal is unfinished the
stealth source is marked `removing`: `sync` and `check` refuse it and `stealth list` says to run
`stealth remove NAME` again. The removal also syncs every adopted clone the stealth source matches
and every clone whose project record names it, and retires the personal files of one that is no
longer adopted. The mark stays until no record names the source, so it can be retried after a
clone failed, was unreachable, or could not be examined (a root git cannot read is skipped with a
note and keeps the mark). In an adopted clone, a personal file loadout wrote that you edited stops
that clone's sync (exit 1) and the abort names `loadout stealth remove NAME --force`. With
`--force`, the removal releases only this stealth source's claims: a file only it wrote is kept as
it is, no longer recorded, and reported as `WARNING: kept PATH: ...`; an edited file another
stealth source still writes, or another source's own, is left as it is and stays that source's,
reported as `WARNING: left PATH as it is: ...`, so the next `sync` stops on it as before. Either
way the removal finishes. `--force` never discards an edited team file in the clone: it still
stops the removal, and the abort says to port the edit with `/loadout` or undo it, then run
`stealth remove NAME` again. A stealth record written by a newer loadout, or one that cannot be
read (without `--force`), stops `stealth remove` with exit 3 before it asks or marks anything.

**Selection.** `sync` and `check` choose stealth sources like this:

- `--stealth NAME`: that stealth source, every target, from anywhere. An unknown name exits 3 and lists
  the registered ones.
- In a registered stealth folder or a subfolder of it, by the working directory or
  `--root`: that stealth source, every target. A folder holding a `[stealth]` table that is not registered is refused, naming
  `stealth add`.
- Inside a target repository, by the working directory or `--root`: that repository, for every
  stealth source whose `targets` match it, found from the repository's top level so a subfolder works.
  When it has no manifest and no stealth source targets it, the error is the usual `no manifest found`.
- In a target repository that has adopted loadout (it holds `loadout/config.toml`), a stealth source
  writes only its Claude MCP servers into `~/.claude.json`; the project's sync renders the rest. A
  stealth source that wrote files there retires them, with the note `adopted loadout; the stealth
  source retired its files here`. Inside such a repository its stealth sources run first and the
  project follows, so the project never finds the stealth source's files.
- `--global`: the global source, then every registered stealth source in name order, then every
  project that uses a kit (see [kit changes across projects](#kit-changes-across-projects)), then
  every adopted clone a stealth source matches or its record names. `sync --stealth NAME` and
  `stealth remove NAME` reach those clones too. A plain `loadout sync` in a clone does not reach other
  clones, and does not retire the personal files of a clone that stopped being adopted: it refuses
  each one (exit 3), naming `loadout sync --stealth NAME` or `loadout stealth remove NAME` as the
  fix. `check --stealth NAME` and `check --global` preview that retirement without writing: under
  `project PATH:`, each personal file sync would retire is `DRIFT (orphaned)`, and one you edited
  is a `note:` that sync keeps it. A missing machine config, or a global source that fails, such as on a fragment it cannot read, is
  reported with exit 3 and the stealth sources and projects still run.
- A `stealth.toml` that does not parse or is invalid is an error everywhere:
  `loadout: <file>: <problem>`, exit 3, an `errors` entry under `--json`, and the global source
  or the project still runs. One that cannot be read at all, such as in a config folder without
  permission, is only a warning in a project, which never depends on machine state.
- With no stealth source registered, every directory behaves as it did before.

A stealth source renders the `default` profile only: `--profile` with `--stealth`, with a stealth source
folder or with a repository that only stealth sources reach is a usage error (exit 2). A failure is
reported per target and makes the exit code nonzero without stopping the other targets. A
combined run exits with the largest code of its parts.

**`--force`** reaches a stealth source only when the selection names it: `--stealth`, its folder, or a
repository the working directory is in. Under `--global` it applies to the global source alone,
and a stealth source's refusal says to run `loadout sync --stealth NAME --force`. `--force` replaces
an owned output edited outside loadout and a pre-existing file at a whole-file destination, and
restores an owned key or rule removed outside loadout. A whole file it replaces is first moved to
`FILE.backup`, and `note: … kept the previous FILE as FILE.backup` says so; when `FILE.backup`
already exists, that file is refused (exit 1) and left as it is, and the rest of the target is
written. It does not take a path the team tracks,
a server the user defined, a path another owner records, a record written by a newer loadout, or
a unit git would not ignore.

**`--staged`** covers the project only. `--stealth` with `--staged` is a usage error (exit 2).

**Output.** Stealth lines start `stealth NAME: ` and show a target as its root with the home
folder shortened to `~`, and paths inside it relative to the root. Notes go to stdout as
`note: stealth NAME: ~/target: text`; errors, refusals and skips go to stderr.

```text
stealth work: ~/agent-config/work: wrote .loadout/opencode-instructions.md
stealth work: ~/work/app1: wrote CLAUDE.local.md
note: stealth work: ~/work/app1: CLAUDE.local.md imports AGENTS.md, because Claude stops reading AGENTS.md once a CLAUDE.local.md exists
stealth work: ~/work/app1: retired .claude/skills/old/SKILL.md
stealth work: ~/work/app1: 2 written, 3 unchanged, 1 retired
stealth work: ~/work/app1: Up to date.
stealth work: ~/.claude.json: 2 servers written, 1 retired
stealth work: ~/work/app4 is gone; nothing there was retired. If you moved it, in its new location delete CLAUDE.local.md and the "loadout stealth work" block in .git/info/exclude, and take the stealth source's keys out of .claude/settings.local.json
stealth work: ~/work/app5: skipped: not a git checkout
note: stealth work: ~/work/app6: the team tracks .codex/config.toml; it is left in place and no longer recorded
stealth work: ~/work/app3: refused: the team tracks opencode.json; the stealth source does not write it
stealth work: ~/work/app3: ERROR: <message>
stealth work: ERROR: <message about the stealth source as a whole>
```

`Up to date.` means nothing was written, retired or refused; a target with a refusal prints
its counts instead.

`check` prints `stealth NAME: ERROR: ~/target: message` for each refusal and error (a refusal
reads `ERROR: ~/target: refused: …`), the same ones `sync` would make, including a path a
committed `.gitignore` re-includes; then `stealth NAME: DRIFT (KIND): ~/target/path` with the
usual diff (none for `missing`), then `stealth NAME: N generated file(s) out of sync:` with one
line per kind, as a project's `check` ends, whose advice names `loadout sync --stealth NAME`; and
`stealth NAME: up to date` when there is neither. Approvals the harness saved are one note per
file and list, naming every rule. It uses the drift kinds above: an owned output
that differs from the source is `source-changed`, one that differs from what was written is
`hand-edited`, a server or key edited in `~/.claude.json` or in a shared document is `owned-key`,
and a file in a skills folder or `.codex/rules` that the stealth source did not write and the team does
not track is `unmanaged`. The file the stealth source writes into its own folder
(`.loadout/opencode-instructions.md`) is judged the same way. A guarded target still gets its
drift and unmanaged report. Under
`--json`, when a stealth source takes part, the object also carries `errors`, a list of `{"stealth", "target", "error"}` where
`target` is an absolute path or `null`, and `status` is `error` when the exit code is 3 or more.
A `~/.claude.json` server is reported at `<file>#projects["<repository>"].mcpServers.<name>`;
a key that is not made only of letters, digits, `_` and `-` is written as a quoted `["…"]`.

`check` adds these notes (exit code unchanged):

- Codex ignores the project's `.codex/` until the project is trusted, and a user-level
  `developer_instructions` is replaced by the stealth source's.
- Pi loads `.pi/` and `.agents/skills` only once the project is trusted, and Pi's "Disable in
  this project" in `/mcp` writes the stealth source's `.pi/mcp.json`.
- A tracked `.opencode/opencode.json` outranks the stealth source's `opencode.json` and names the servers
  and rules it overrides.
- A skill reaches OpenCode twice, through `.claude/skills` or `.agents/skills`.
- A skill is in `.agents/skills` and in Cursor's, Devin's, OpenCode's or Pi's own folder because
  its rendering differs between harnesses, so that harness sees it twice.
- A local branch tracks a stealth path: checking it out replaces the stealth source's copy.
- A permission Claude saved that the stealth source did not write, to add to `permissions.toml` or
  delete; it never causes drift or blocks `sync`. A saved rule that holds a secret is shown as
  `a rule not shown because it holds a secret (<reason>)`.
- The global ignore offer has not been answered and a personal path is only ignored per
  repository, a pattern whose parent folder cannot be listed, and the usual shell-rule notices
  for the stealth source's permissions.

**In an adopted repository** (it holds `loadout/config.toml`), `loadout sync` and `check` render
every registered stealth source whose `targets` match it as a personal tier. A refusal prints as
`refused: stealth NAME: ...` on stderr; a path the team tracks or its `.gitignore` re-includes
prints as `refused: stealth NAME: the team tracks PATH; ...` (or `refused: stealth NAME: PATH would
show in git status: ...`) when one source writes it and without the source when several do. A
personal document that no longer parses is refused alone, as `refused: stealth NAME: FILE is not a
JSON document loadout can write its keys into; ...`, and the team and the rest of the tier still
sync. `sync` prints a skipped harness, a project below the repository's top level that a stealth
source targets, a skill that replaces another in a shared `.agents/skills` folder, a personal skill
that reaches an unselected harness through that folder, and a recorded personal path the team now
tracks or re-includes (left in place and no longer recorded) as `note: ...` on stdout.
A refusal does not stop the sync: everything else is written, and the exit code is 3. A source
that cannot be read, or one being removed, is held: it is named in a `refused:` line, its files
stay, and the exit code is 3. While a source is held, a team permission or MCP file the personal
tier writes into, or a personal instruction document another source still renders, is left as it is
on disk whenever this run would change it, with `refused: stealth NAME: FILE is left as it is while
the source is held, so none of its rules are dropped`. Several sources compose in the registry's order, which is
alphabetical. The git hooks print the same lines but keep the exit code of the team's sync. `check`
reports the same drift and prints neither refusal lines nor these notes. A personal path the team tracks is refused and
a recorded one is left in place and dropped from the record.

**Exit codes for stealth sources.** `1`: an output or a key edited or removed outside loadout (the
guard), drift, or a shared document whose value loadout cannot merge into, such as
`"permissions": "oops"` (`check` reports it as `unparsable` drift; fix the value by hand, since
`--force` never overwrites it). `3`: a manifest or registry error, a record that cannot be read or comes from a
newer loadout, a team-tracked output, a user-defined key or server, a server name the user already
defined, a unit git would not ignore, a git failure, an unsafe target, or a write error. An
unreadable or newer record of any stealth source stops every other stealth source's `sync` and `stealth add`
with `3`, and the global ignore block is left as it is until the record is fixed; fix the file,
or run `loadout stealth remove NAME --force`, or delete a file that names no stealth source. A path that is not a git checkout, a submodule, a
linked worktree, and a recorded target that no longer matches but cannot be examined (its outputs
are kept) are skipped with exit 0. An output the
stealth source recorded that the team starts tracking is left in place, dropped from the record and
noted, with exit 0, whenever the stealth source would retire it.

## Initialise

```sh
loadout init project --harness claude --harness codex --dry-run
loadout init project --harness claude --harness codex
loadout init project --harness opencode --root /path/to/repository
mkdir -p ~/agent-config && loadout init global ~/agent-config
loadout init global --dry-run --json
```

| Option | Commands | Meaning |
| --- | --- | --- |
| `--harness NAME` | `init project`, `init global` | Select a harness: `antigravity`, `claude`, `codex`, `cursor`, `devin`, `droid`, `opencode` or `pi`; repeat for several |
| `--root PATH` | `init project` | Project directory to initialise, used as given, also a folder below the repository's top level such as `apps/web`; default the Loadout or Git root enclosing the current directory |
| `DIR` (positional) | `init global` | Existing directory: a global source, or the directory to hold a new one; default the current directory |
| `--registration keep\|replace` | `init global` | Resolve a conflict with the source this machine already registers |
| `--dry-run` | `init project`, `init global` | Preview without changing the source, Git or any destination; exits 0, or 2 when the plan is incomplete |
| `--yes` | `init project`, `init global` | Apply a fully resolved plan without asking |
| `--json` | `init project`, `init global` | Print one JSON object instead of text; see the status table below |

Scope is a subcommand: `init project` for a repository, `init global` for machine-wide
configuration. Init needs git on PATH for `init global`, which keeps the source in a repository,
and for a project inside a Git repository; without it, init exits 3 saying so before it plans
anything. `sync` and `check` do not need git.

`init project` does not adopt personal items. A file whose name holds `.local`, a path under a
`.local` folder and a path Git ignores stay where they are, with the note `personal; init leaves
it where it is — manage it from a stealth source`; a path a stealth source's record lists stays
too, with `written by stealth source NAME; it keeps rendering them`. An untracked co-owned
settings file, such as an uncommitted `.claude/settings.json`, is still adopted into a private
`loadout/settings/<harness>.json`, as [0030](https://github.com/nielsmadan/loadout/blob/main/docs/decisions/0030-adoption-rulings-recorded.md)
decided. Init refuses with exit 3 while any stealth record is unreadable or newer, in any
repository, until that record is fixed or removed. After init, the project's `loadout sync` renders
every stealth source that targets the repository as a personal tier, as
[stealth selection](#stealth-sources) describes.

**Approval.** Init first shows a read-only preview of the source and output writes, private
exclusions and removals. At a terminal it then asks `Apply this migration? [y/N]`; declining
exits 0 with `declined; no changes made`. Without a terminal, or under `--json`, it needs `--yes`
and otherwise exits 2 with
`init requires --yes after reviewing a --dry-run preview; no changes made`. `--yes` approves resolved operations only: it never chooses a registration or harnesses.

**Harnesses.** Fresh project initialisation uses explicit `--harness` options, then the machine
configuration's `harnesses` default, then discovered project configuration. When none establishes
membership, init asks for the harnesses at a terminal, and otherwise refuses with
`harnesses-required` and names `--harness`. Global initialisation accepts `--harness` and records
its resolved harness list as the project default.

**Global init.** `init global [DIR]` takes the directory as an optional argument, like
`git init [dir]`, and defaults to the current directory, so a bare `init global` adopts the cwd.
The directory must exist; init refuses a missing one with `selected directory must exist`, so
create it first. For a new source, init writes the source into `DIR/loadout/` and registers that
folder in the machine config: `init global ~/agent-config` registers `~/agent-config/loadout`.
Unless `DIR` is already inside a Git repository, init makes `DIR` the source's own repository. The
source admits every category, under the source name `migrated`. Init creates no commit and prints
the command that makes the first one.
Choose a dedicated directory; a new source repository at HOME or the filesystem root is refused.
An existing Loadout manifest is recognized as the source and left intact; repeat init reports no
migration while refreshing the saved harness default.

**Model changes.** A new global source's `loadout.toml` gets a `[sync]` table with
[`model_changes`](configuration.md#model-changes). When init runs at a terminal and declares
Antigravity, Claude Code, Codex, Cursor, Devin, Droid or Pi, it explains the three values and asks
`What should sync do: restore, adopt or refuse? [restore]`; an empty answer takes `restore`, and
any other answer is asked again. Without a terminal, under `--json` or
`--dry-run`, or for a source that declares none of those harnesses, it writes `restore` without
asking. An existing source keeps what it has.

Global init discovers existing configuration in live harness roots and the selected directory.
Under a harness root it reads only the paths loadout manages and leaves everything else alone
unread, so runtime state, `.DS_Store` files and notes never stop it; the
[list](https://github.com/nielsmadan/loadout/blob/main/docs/tech/migration.md#what-discovery-reads)
is per harness. Init always reads the live deployment, never a dotfiles copy of it in the selected
directory, and has no option to point it elsewhere. A `~/.claude` symlinked into a dotfiles repo,
or one made of per-file links, is adopted by de-linking it: loadout's outputs become real files,
everything else links back into the repo, and the repo is left unchanged. Init names each link it
replaced and which later additions to the repo will not appear; see
[symlinked deployments](https://github.com/nielsmadan/loadout/blob/main/docs/tech/migration.md#symlinked-deployments).

A conflicting machine registration needs `--registration replace`, or at a terminal an answer to
the prompt. `--registration keep` is offered only for a source that is already initialised:
keeping another registration while init sets up a new source exits 3 before writing anything, since
the first sync renders global scope, which only the registered source may. A machine config that
does not load is not a conflict: init exits 3 naming it, and `--registration replace` does not
overwrite it.

**Project init.** `init project` adopts only configuration with a known slice destination. It
extracts permissions, instructions, settings, hooks, plugins, MCP servers and skills into canonical
sources, and each harness's subagents into one source agent per name. Harness-specific command
trees stay where their harness reads them; loadout neither moves nor ignores them. A tracked
`CLAUDE.md` or `AGENTS.md` becomes `loadout/instructions/main.md`, and the generated files init
adds to `.gitignore` are removed from the index, which stages their removal; the closing line names
them. Init never creates a project's repository. How it treats symlinked folders, identical copies
across harnesses, `.claude/settings.local.json` and `.agents/skills` is in the
[migration reference](https://github.com/nielsmadan/loadout/blob/main/docs/tech/migration.md).
`init project` needs no machine config: it uses `--harness` or discovery, and closes by noting that
global scope is not configured. When the registered global source keeps its `loadout.toml` at the
repository's top level, the repository can also hold a project: `init project` there previews,
compares and writes the project's outputs alone, and the global ones stay for `sync`. When the
global source is the repository's `loadout/` folder, as `init global` creates it, a project source
would be that same folder, so `init project` refuses and names the global source. `init global`
likewise refuses a directory whose `loadout/` folder is already a project source. Re-running project initialisation on an initialised project reports it as already
initialised and changes nothing; it does not reinterpret an existing source.

**What init leaves for you.** A skill or subagent whose copies differ between harnesses, or a
project `CLAUDE.md` that disagrees with `AGENTS.md`, does not stop init: that one item is left in
place and reported for the `/loadout` skill to merge, and everything else is adopted; see
[what init leaves out](https://github.com/nielsmadan/loadout/blob/main/docs/tech/migration.md#what-init-leaves-out).
When no original states a shell catch-all for OpenCode, or for Pi's permission extension at
global scope, the first render seeds one of `ask` and the preview notes it, for example `OpenCode
will now ask before any shell command no rule allows or denies; set [shell] default in the source to
change that`. Init never loosens a policy to keep the harness's old behaviour; set `[shell] default`
to choose the verdict.
A dot entry at the top of a skills folder, such as the `.system` skills Codex installs for itself,
is the harness's own: init neither adopts it nor stops for it, and it stays where it is, as `sync`
leaves it.
Configuration init cannot carry is refused instead; see
[what init refuses](https://github.com/nielsmadan/loadout/blob/main/docs/tech/migration.md#what-init-refuses).
Loadout 1.0 carries only Pi's shell and MCP rules, so a pi-permission-system config holding any
other key the extension acts on, such as `"write": "deny"`, a top-level `"*"` other than `ask`, or
`"yoloMode": true`, is refused with `uncarried-setting`, naming each key and the file. At project
scope a project value replaces the global one, so any top-level `"*"`, and `yoloMode`,
`piInfrastructureReadPaths`, `authorizerChain` or `shellTools` at any value, is refused too; the
[full table](https://github.com/nielsmadan/loadout/blob/main/docs/reference/pi.md#what-init-reads-from-a-pi-config)
is in the Pi reference. Remove those
keys from the file, or leave Pi out of this init by naming only the other harnesses with
`--harness`. A key that changes only the extension's logs or prompts, such as `debugLog`, is noted
and not carried.
A file holding a secret is adopted as it is: the preview and `--json` (`secrets`) name each source
file that looks like it holds one, so keep the source's remote private or move the secret into an
environment variable; see
[what init keeps private](https://github.com/nielsmadan/loadout/blob/main/docs/tech/migration.md#what-init-keeps-private).

**First render.** Init finishes with the first render. It compares what loadout would write with
what is on disk, writes it and says so when the two match, names a file that only gains loadout's
banner or formatting as `Normalise:`, and shows the diff before applying when they differ
otherwise. A `sync` straight after `init` changes nothing. Init records what it wrote, so the first
`sync` has a baseline. When the root is inside a Git repository, init prints the command that
installs the [Git hooks](#git-hooks); it never installs them itself.

**Convert or put everything back.** Unresolved previews exit 2 without mutation. Before its first
write, init backs up every path it will touch to `$XDG_STATE_HOME/loadout/backups/` (default
`~/.local/state`): file contents and modes, symlinks, directories, and the Git index when it
untracks generated files. It deletes that backup when it succeeds. If applying or the first render
fails, Ctrl-C included, it puts every path back from the backup, removes a repository or folder it
created, deletes the backup and exits 1, or 130 after Ctrl-C. If putting back fails too, the backup
stays and init exits the same way. After such a failure, and when the plan cannot complete
(exit 2), it recommends doing the conversion with the bundled `/loadout` skill. At a terminal it
asks whether to copy the skill into the user skills folder of each harness being converted; without
one, or under `--json`, it prints the command instead. A refusal that only needs `--harness`, a
scope or `--registration` names that option and not the skill. An init killed part way leaves its
backup, and the next `init` puts it back before anything else: at a terminal it asks first, puts
the paths back on yes, says to run init again and exits 0, and exits 2 on no; without a terminal it
exits 2 with `"status": "interrupted"`. See
[convert or put everything back](https://github.com/nielsmadan/loadout/blob/main/docs/tech/migration.md#convert-or-put-everything-back).

`loadout integrate skill copy --harness NAME` (repeatable) copies the bundled skill as it is into
`~/.claude/skills/loadout` for Claude, `~/.factory/skills/loadout` for Droid and
`~/.agents/skills/loadout` for Antigravity, Codex, Cursor, Devin, OpenCode and Pi, following `CLAUDE_CONFIG_DIR` and
`FACTORY_HOME_OVERRIDE`. It is a plain copy: no source holds it and `sync` never touches it. An
identical copy already there is left as it is; one that differs is refused before anything is
copied, exit 3. It then says how to start the skill in each harness.

Under `--json`, `init` prints one JSON object on stdout, whatever happens. It always has
`status` and `exit_code`, the code the command exits with:

| `status` | `exit_code` | When |
| --- | --- | --- |
| `preview` | 0 | `--dry-run`: the plan, with every planned write, `secrets`, and `outputs`, each with its `change`: `identical`, `normalised` (only loadout's banner or formatting differs), `update` or `create` |
| `incomplete` | 2 | the plan needs a choice or a fix; `issues` names each, and unless every issue is a choice an option makes, `recommendation` and `install_command` name the skill and the command that copies it |
| `complete` | 0 | applied; `written` (the source), `rendered` (the generated files), `untracked`, `already_initialized`, `delinked`, `unadopted` and `secrets` |
| `restored` | 1, or 130 | init failed, or Ctrl-C stopped it (130), and put every path back; `error` says why, `restored` names what was put back, and `recommendation` and `install_command` are as for `incomplete` |
| `interrupted` | 2, 1 or 130 | an earlier init was killed part way (2), or this one failed (1) or was stopped with Ctrl-C (130) and could not put everything back; `backup` names the backup and `error` says what to do |
| `error` | 2, 3, 4 or 130 | a usage error (an unknown option or `--harness` name, or a missing `--yes`, included), a source error, an unexpected one, or Ctrl-C before init applied anything (130); `error` holds the message |

## Add a project harness

Add the name to `harnesses` in `loadout/config.toml`, then run `loadout sync`:

```toml
harnesses = ["claude", "opencode", "pi"]
```

The accepted names are `antigravity`, `claude`, `codex`, `cursor`, `devin`, `droid`, `opencode`, and `pi`. `sync` writes the new
harness's outputs and extends `.gitignore` to cover every generated path. Removing a harness from
the list retires its outputs on the next sync and drops their `.gitignore` entries. What each
harness generates is in [project setup](../guides/projects.md#what-sync-generates).

## Kits

A kit stays linked to its source: every sync picks up its current contents unless you vendor it.

```sh
loadout kit add python --linked
loadout kit add python --vendored
loadout kit sync python
loadout kit list
loadout kit remove python
```

All four accept `--root PATH` and work on the project they find there, walking up to the nearest
manifest as [`sync` does](#which-folder-sync-and-check-act-on). In a registered stealth folder or
a subfolder of it, `kit add`, `kit list` and `kit remove` work on that stealth source instead. Anywhere else
they exit 3: kits are applied to projects and stealth sources, and authored in your global source,
as `kits/<name>.toml` manifests or `kits/<name>/` directories. In a repository only stealth
sources target, name the stealth source with `--stealth`, since several can target it.
Bare `kit add` in a project lists the kits your sources offer.

`kit add`, `kit sync` and `kit remove` sync afterwards: in a project, the project as `loadout sync` there would;
with `--stealth NAME` or in a stealth folder, every target of that stealth source, as
`loadout sync --stealth NAME`. `--no-sync` only edits the configuration and prints the command
that applies it, with `--root` when the project is not the one the current folder is in. Declining
`kit sync`'s shared-parts prompt changes nothing and syncs nothing. When the sync stops, on an edited output or a refusal, the kit stays recorded
and the command prints the sync's refusal and exits with its code, as `loadout sync` does.

`kit add`, `kit list` and `kit remove` also take `--stealth NAME`, from anywhere, which cannot be
combined with `--root`:

```sh
loadout kit add react-native --stealth work
loadout kit list --stealth work
```

`kit add NAME --stealth work` adds the name to the `kits` list of the registered stealth source
`work`'s `[stealth]` table, keeping the rest of its `loadout.toml` as written, and prints where
the kit resolves. A stealth source only links kits: `--vendored` exits 2, a kit already listed,
under that name or another spelling of it such as `source/name`, exits 0 and changes nothing, and a name that does not resolve, or a manifest that would not
load with it, exits 3 and leaves the file byte for byte as it was. Without a name it lists the
kits your sources offer and asks for one; without a terminal a missing name exits 2. `kit list
--stealth work` shows each linked kit and where it resolves, and an unresolved one with the
reason, or says how to add one. `--yes` with `--stealth` exits 2, since a stealth source has no
vendored copy to confirm a change to. `kit sync
--stealth` exits 2: a stealth source keeps no vendored copy, so there is nothing to update. See
[linked kits](configuration.md#linked-kits).

| Command | Result |
| --- | --- |
| `add NAME --linked` | Add the kit to the project; it resolves from a source on every render |
| `add NAME --vendored` | Copy the source into the project and record its content hash |
| `add` (bare) | List every resolvable kit and prompt for a name and a mode; without a terminal, a missing name or mode is a usage error (exit 2) |
| `sync NAME` | Update an unchanged vendored copy from the available upstream source; `sync` at the global source does this for every project, see [kit changes across projects](#kit-changes-across-projects) |
| `list` | Show the project's kits, each one's mode, and where it resolves |
| `add NAME --stealth NAME` | Link the kit into the registered stealth source's `[stealth]` table |
| `add`, `sync`, `remove` with `--no-sync` | Edit the configuration only; do not sync afterwards |
| `list --stealth NAME` | Show the stealth source's linked kits and where each resolves |
| `remove NAME` | Take the kit out of `kits` with its `[kit.NAME]` block; for a vendored kit delete the copy, or for a catalog kit its manifest and each part no other vendored kit uses. An edited copy is refused as `add --linked` refuses it (exit 1 with the diff, or 3 for a catalog kit). A name the project does not use exits 3 and lists its kits |
| `remove NAME --stealth NAME` | Take the kit out of the stealth source's `kits`; a name it does not link exits 3 and lists the ones it does |

Adding a kit the project already lists changes its mode in either direction. `--linked` deletes
a vendored copy, so it refuses a copy `kit sync` would refuse as modified, with the same diff and
exit code, and `--yes` does not override it; delete the files the refusal names and run
`--linked` again to discard the edits. For a catalog kit, linking deletes the manifest and each
part no other manifest in `loadout/kits/` uses; a part another vendored kit still uses stays, as it
does when `kit sync` drops a reference, so nothing shared changes and no `--yes` is needed. The
refusal names the manifest and those parts, edited ones included.

When vendoring or syncing a catalog kit would change parts it shares with the project's other
kits, the command lists the affected kits and asks before writing. `--yes` (on `add`
and `sync`) applies the change without asking; without a terminal and without `--yes` it exits 2
and changes nothing. Declining exits 0 with "declined; no changes made".

Run the ordinary `loadout sync` to render the resulting project configuration.
See [kits](../guides/kits.md) for the complete lifecycle.

### Kit changes across projects

A sync at the global source, by `--global` or with the registered source as its root or working
directory, also reaches every project this machine has synced whose `loadout/config.toml` lists a
kit. For each one it prints `project PATH:`, then:

- updates each vendored copy whose source moved and that has no edits of its own, as `kit sync`
  would, and notes `kit NAME: updated from its source`; a catalog update that changes a part
  shared with another vendored kit applies without the `--yes` prompt;
- records the hash of a copy that already equals its source;
- notes a copy with edits of its own, or with no recorded hash, and leaves it as it is;
- syncs the project.

Each note names its project: `note: project PATH: kit NAME: …`. The updated `loadout/kits/` and
`loadout/config.toml` are left uncommitted in each project. A project's exit code feeds the run's,
so one that fails makes it exit 3, with `project PATH: ERROR: …` on stderr, and the rest still run.
`check` at the global source previews the same projects and writes nothing; under `--json` their
drift joins `drift`, their notes join `notes` as `project PATH: …`, and a project that fails is an
`errors` entry with `"stealth": null` and its path as `target`. The projects are the roots in this
machine's sync records, so a project never synced here is not reached; each clone or worktree is
its own project.

In a project, `sync` in a terminal first offers each vendored kit edited since it was vendored to
its source. It shows the diff and the files it would write or remove, names any other kit in the
source that shares a changed part, and asks `Push them to source NAME and update N other
project(s)? [y/N]`. On yes it writes the copy's files into the source, records the hash, syncs the
project, then updates the other projects using any kit the push changed, as above. A push is held,
with a `WARNING` and nothing written, when:

- the source changed too since the copy was vendored, shown with a diff to reconcile by hand;
- the copy does not load, such as a `permissions.toml` that is refused;
- the kit was vendored from a bundled kit, or its source does not resolve;
- a catalog copy lists a part that would replace a different file in the source;
- the copy or the source changed while the question waited.

A copy that already equals its source is recorded without asking. A copy with no recorded hash is
never offered. Without a terminal, and from the [git hooks](#git-hooks), `sync` never pushes and
never reaches other projects.

0.10.0 called a kit a template. The old spellings are refused with a message naming the new one:
`loadout template` and `--tracked` with exit 2; `templates = [...]`, a `[template.NAME]` block, a
`loadout/templates/` folder, `use = ["templates"]` and a source's `templates/` folder with exit 3.
See [upgrading from 0.10.0](../guides/kits.md#upgrading-from-0100).

## Integrations

Commands that wire loadout into another system so it runs automatically.

### Bundled skill

```sh
loadout integrate skill install
loadout integrate skill install --yes
loadout integrate skill status
loadout integrate skill uninstall
loadout integrate skill copy --harness claude --harness codex
```

`install` vendors the version-matched `loadout` skill into the configured global source as a
normal `skills/loadout/` source copy and syncs, so every configured harness gets it. `install`,
`status` and `uninstall` read the machine config and active profile, and accept `--profile NAME`
to override the profile and `--source NAME`. `--source` names a declared `[[source]]` from the
manifest; it is not a directory. An existing copy is selected using the same declared overrides as
rendering, and `--source` must then identify that active source. When no copy exists and several
declared sources offer skills, choose the installation source with `--source`.

`install` and `uninstall` accept `--yes` to apply the displayed change without a prompt; without a
terminal they need it. They operate on the global source and synchronise the selected profile.

An ownership marker, `.loadout-bundle.toml` inside the source copy, records the installed content
hash; the skill renderer never copies it. Reinstalling refreshes an unchanged older copy. A source
copy you edited, or an unowned skill with the same name that differs from the bundled one, is
reported and left alone, and the command exits 1. A source copy loadout does not own but that is
byte for byte the bundled skill, such as one `copy` made that a later `init` adopted, shows as
`identical copy` and `install` takes it over; `uninstall` refuses it. Install leaves the manifest
as it is: when `[skills.loadout]` has the `render = false` that init wrote, install prints a note
that it can now be removed. A generated output edited outside Loadout stops install's sync with
exit 1, as it stops any sync, and stops uninstall before it removes anything, with exit 3.

`uninstall` removes only the owned source copy and the files rendered from it that sync would
accept as its own (the current render, what was committed, or what sync last wrote); unrelated
files in the destination directory survive. When uninstalling an overriding copy, the command also
removes its `loadout` override entry from the manifest that declares it, preserving other entries,
comments and file mode. The earlier source's skill becomes active again and the command's sync
deploys it. An inherited declaration is updated in its declaring parent, affecting every profile
that inherits those sources. Each file is moved aside before it is removed and put back if a later
step fails; one that cannot be put back is left where the error names it.

Invoke the installed skill as `loadout` using the harness's skill syntax. Configuration defaults
to personal rules for the current project; name project scope (`--project`) for committed
repository configuration, or global scope (`--global`) for machine-wide configuration. The skill edits Loadout sources,
applies generic requests to configured harnesses that support them, and runs the matching sync
command. Restart an already-running agent session after first installation so it refreshes its
skill catalog.

`copy` needs no source: it copies the skill into each named harness's user skills folder for a
conversion `init` could not do, as [Initialise](#initialise) describes.

### Git hooks

```sh
loadout integrate git-hooks install --root . --dry-run
loadout integrate git-hooks install --root .
loadout integrate git-hooks install --root . --regenerate
loadout integrate git-hooks status --root .
loadout integrate git-hooks uninstall --root . --yes
```

All three accept `--root`; none takes `--profile`, since each hook resolves the profile when it
runs, the way `sync` does. `install` writes the pre-commit hook, which runs `check --staged`.
`--regenerate` adds the post-checkout and post-merge hooks, which run guarded `sync`, and rewrites
an out-of-date hook loadout wrote. `install --dry-run` prints each hook, its path and what `install`
would do with it, and writes nothing. Hooks are local installation state: a new clone needs
`install` run explicitly.

`install` creates only absent hooks and preserves an existing one, printing the lines to add to it.
In a repository with linked worktrees, the hooks directory is shared by every worktree; `install`
writes it once, from any of them, says it is shared, and the hooks run in each. A hooks directory
outside the repository, such as a global `core.hooksPath`, may serve other repositories, so
`install` writes nothing there and exits 0, printing each block to add by hand, guarded so it runs
only in this repository and its worktrees. In a linked worktree of the registered global source,
post-checkout and post-merge sync nothing and say so; sync from the registered source itself. On a
branch with no loadout config, each hook prints one line saying there is nothing to check or sync,
and exits 0.

`status` prints the effective hooks directory, whether it is outside the repository or shared with
other worktrees, and each hook's state: not installed, installed by loadout, installed by loadout
but out of date, or present and not loadout's.

`uninstall` removes only hooks loadout wrote, identified by the marker on the second line of
the generated script rather than by the command they invoke. A hook without that marker is
never touched, whoever wrote it. A hook that loadout wrote for a different source in the same
repository is left alone too. In a shared hooks directory it says so before removing; a directory
outside the repository is refused. `--yes` skips the confirmation prompt, and is required without
a terminal. See [Git integration](https://github.com/nielsmadan/loadout/blob/main/docs/tech/git-integration.md)
for alternate indexes, worktrees, profiles and what happens when a post-checkout or post-merge
sync fails.

### Shell completions

```sh
loadout integrate completions install
loadout integrate completions install --shell fish
loadout integrate completions status
loadout integrate completions uninstall --shell zsh
```

Completes subcommands and fixed-choice options for bash, zsh and fish. `--shell` defaults to the
shell running loadout, then to `$SHELL`; when neither is one of the three, the command exits 2 and
asks for `--shell`. The script is generated once, at install, so a TAB costs no Python start-up.

| Shell | Installed at | Loaded by |
| --- | --- | --- |
| bash | `${BASH_COMPLETION_USER_DIR:-${XDG_DATA_HOME:-~/.local/share}/bash-completion}/completions/loadout` | bash-completion 2, on demand; otherwise `source` it from `~/.bashrc` |
| zsh | `${XDG_DATA_HOME:-~/.local/share}/zsh/site-functions/_loadout` | `compinit`, once that directory is on `fpath` |
| fish | `${XDG_CONFIG_HOME:-~/.config}/fish/completions/loadout.fish` | fish, automatically |

Loadout never edits a shell startup file; `install` prints the one line to add where one is
needed. `status` reports whether the script is installed and current, since an upgrade can add
commands. `uninstall` removes only a script carrying loadout's marker, and installing over a file
without it is refused.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Success: nothing to do, or a check that found no differences |
| `1` | Drift, a refused safe update, or an init that failed, whether or not it could put everything back |
| `2` | Invalid command-line usage (`--staged` or `--profile` with a stealth selection included), unresolved init choices, missing noninteractive approval (`stealth remove` included), or an interrupted init found by the next one |
| `3` | Source, configuration, or resolution error: missing or invalid input, such as a source file that is not UTF-8, which the message names; an unsafe destination, or a folder loadout cannot write into, which the message names; or an ownership collision, including a stealth output the team tracks; a `refused:` line for a stealth source's personal tier in an adopted repository, or a source held there, the sync otherwise completing (a git hook keeps the team's code) |
| `4` | Unexpected internal error, with a traceback |
| `130` | Stopped with Ctrl-C, without a traceback. `init` puts back every path it changed, or tries to; stopped before it applies anything, it has changed nothing. A Ctrl-C after the conversion finished lets init complete and exit `0`, saying so |

A modified vendored kit is a source change. `check` can report it without failing solely
for that reason. `kit sync` on a directory kit you edited prints the diff, changes
nothing and exits `1`; so does `kit add NAME --linked`, which would delete the copy.
