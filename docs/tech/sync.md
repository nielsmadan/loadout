# What sync protects, retires and reports

`sync` writes generated files; `check` asks the same questions without writing. This page is how
both decide what a file on disk is. The drift kinds `check` reports, and the advice for each, are
listed in the [CLI reference](../user/reference/cli.md#render-and-check).

## An interrupted sync

Sync is not transactional: it writes the outputs one by one, records them, then retires orphans,
and an interrupt stops it wherever it is. Each step leaves a state the next sync finishes:

- **Writing.** Each file is replaced atomically, and Ctrl-C waits until a temporary file's name
  is held, so its cleanup always runs. What each output holds is recorded only after every output,
  so the record still describes the previous sync; a file written since equals what the source
  renders, which the guard accepts.
- **Recording.** The record is replaced atomically: the previous one or the new one.
- **Retiring.** The record still names every orphan until retirement ends. An orphan already
  deleted is skipped, and the skill folder it emptied is pruned then.

## Files modified outside loadout

Generated files look like ordinary files, so they get hand-edited, and the edit is then lost on
the next `sync`. Before writing, `sync` compares each file against every output loadout itself
could have produced: rendered from the committed source and from the working tree, under every
declared profile. A file matching none of them was written by something else, so `sync` names it
with the kind `check` would report, changes nothing, and exits 1. It prints the same diff `check`
does alongside the name: the `-` lines are the ones that exist only on disk, and for a key removed
outside loadout the `+` lines are what sync would write back, so a permission a harness granted
itself at runtime is reported verbatim rather than silently discarded. When the terminal shortens
that diff, the whole of it goes to `$XDG_STATE_HOME/loadout/sync-abort.diff` (mode 0600), which the
next such abort replaces and the next sync that completes removes; when that directory cannot be
written, the abort says so by leaving the line out and still exits 1. A file holding a value the
credential check recognises is never diffed, there, in `check`, in `kit sync` or in the init
preview: one line names it and counts the lines that differ, so read the file directly
([0032](../decisions/0032-a-file-holding-a-secret-is-never-diffed.md)). Port the edit into the
source with the bundled `/loadout` skill, or pass `--force` to discard it.

Comparison is by parsed document for JSON targets, not by bytes, so a harness re-serialising its
own config in a different key order does not read as an edit. In a file loadout shares with its
harness, such as `~/.claude.json` or `~/.codex/config.toml`, only the keys loadout writes are
compared, each on its own: the harness may change the rest, while an edit to one of loadout's keys,
such as a server added to `mcpServers` with `claude mcp add`, stops sync and is reported by `check`
as `owned-key`, and deleting one, such as `codex mcp remove` of the last server, as
`owned-key-removed`. A key the source manages for the first time, beside keys sync has already
recorded writing there, is a source change: sync overwrites it and says so, as
`now managed: model in ~/.codex/config.toml (was "gpt-5")`. With no record of the file at all, on a
first sync or with the record deleted, a value one of loadout's keys already holds is overwritten
only when this render or the committed source accounts for it; anything else is refused as
`unknown`, while a key the file does not hold yet is simply added. A key listed under `$remove` is
never an edit, since the harness may write it back, not even when the file stops being rendered and
the key is stripped with the rest, and moving it from `$remove` to a value opts it in like any
newly managed key. When a slice stops rendering into a shared file, each of its keys still there is
judged the same way before sync strips it, so a server added by hand stops the retirement as
`owned-key` instead of going with it.

Antigravity's global `permissions` key uses the first-write guard even when Loadout
already owns model settings beside it. Enabling policy management on a settings-only
source must not silently erase a local deny. A missing policy can be added directly.
A conflicting one needs adoption or explicit replacement.

Codex's `mcp_servers` table is shared per server. Loadout owns only the server names its
definitions or MCP permissions render, and remembers those names in the written record.
Servers added by Codex or another tool are left alone: they cause no drift and survive
`sync --force` and retirement. Removing a server from loadout's source removes that server
only; editing or deleting a managed server outside loadout still stops sync.

Older records hash the entire `mcp_servers` table and cannot identify its individual servers.
On upgrade, loadout starts recording the names it currently renders and leaves other names
alone, including previously managed servers already removed from the source. Their ownership
cannot be proved from the old record. A managed server that differs from both the current and
committed source still stops sync; the old whole-table hash cannot vouch for its value alone.
Explicit `$remove` ownership has no hash and is retained, so a requested eviction of the
whole `mcp_servers` table still applies during retirement.

A tool that rewrites loadout's output in its own spelling reads as an edit too, since loadout
accepts no alternate spelling of a value. hooklinesinker rewrites the hook entries loadout renders,
writing an absolute path where loadout writes `~/`, so each rewrite is drift. The fix belongs to
the tool that rewrites the file.

There is a third comparison beside those two renders: what `sync` recorded writing there last,
kept per root under `$XDG_CONFIG_HOME/loadout/written/`. Without it, editing a source twice before
committing would leave an output rendered from a state that is neither baseline, and `sync` would
refuse a file it had written itself. For a file loadout writes whole the record only ever widens
acceptance: delete it and the guard falls back to the two renders, warning and all. For a file it
shares with a harness, deleting it makes the guard stricter, as described above. `sync` deletes the
record of any root that no longer exists; a root it cannot examine, such as one a sandbox hides,
keeps its record. `check` never changes machine state.

Against the record, a whole file's `preserve` keys, the preset's and the user's alike, are set
aside. The record keeps a second hash of the file without them (`unpreserved_sha256`) beside the
whole-file one, and the guard compares the file without them, so a key the harness added, changed
or removed there is never an edit, even when the source changed the same file since. Pi's
`lastChangelogVersion` is the common case: Pi advances it on upgrade, whatever the source does
meanwhile. Against the render nothing is set aside, since the render copies the key from disk.
Retiring a file still compares it whole: nothing carries a preserved key over once the file is
deleted, so a change the harness made to one since the last sync is refused as `hand-edited`. A
key removed from `preserve` is judged whole again too. A record written by 0.13.0 or earlier has
only the whole-file hash, taken with whatever preserved keys the file held then, so the guard also
tries the file with each set of them left in. That accepts every file such a record accepted, and
a preserved key the harness added since, but not one it changed since; the next sync records both
hashes.

The guard needs neither git nor git on PATH; `check --staged`, which reads the index, exits 3 and
names git when it cannot run it. Outside a repository, or before the first commit, the working
source and the record are the baseline: an unsynced source edit leaves the output matching what was
recorded, while a hand edit does not. On the very first `sync`, with neither a commit nor a record,
a file that does not match the working source is refused until you pass `--force`.

Two cases warn without anything being wrong. The first `sync` over config that predates loadout:
adoption is the one time loadout overwrites a file it has never written. And a destination shared
between machines through a symlinked config repo: one machine's record cannot vouch for the
other's write.

`check` asks the same question and says which answer applies, rather than sending you to `sync`
where `sync` is about to refuse.

### A model a harness saved itself

A model or effort picked in a session is the one edit sync answers without being asked
([0060](../decisions/0060-sync-answers-a-model-a-harness-saved-itself.md)). Each global harness
file holding one has its model keys in `MODEL_KEYS` (`harnesses.py`), by renderer, and
`[sync] model_changes` in the global manifest picks the answer: `restore` (the default), `adopt` or
`refuse`. Under `refuse` the guard runs exactly as above.

Otherwise, a file the guard would refuse is judged once more, with the model keys set aside:

- **A file loadout writes whole** (Claude's, Droid's and Pi's `settings.json`): the document on
  disk, with every model key removed (and a table that held nothing else), is compared with this
  render and every variant the guard accepts, with the same keys removed. A match makes the model
  keys that differ candidates. The record keeps a hash of each of the file's own model keys,
  judged one key at a time (`model_sha256`), and a key still holding that value was changed by the
  source, not the harness: it is a source change, which sync writes and `check` reports as
  `source-changed`, and never adopted. A key the harness and the source both moved is contested:
  `restore` writes the source's value, and `adopt` refuses it. A record from before these hashes
  falls back on its whole-file hash: the set of keys that, put back to this render's values, gives
  the file sync recorded is the harness's; when no set does, every key is contested. A source
  edited twice before committing, beside a `/model`, is still refused as `hand-edited`. A file with
  no baseline at all (`unknown`) is never a model change.
- **A file loadout shares** (Antigravity's `antigravity-cli/settings.json`, Codex's `config.toml`, Cursor's `cli-config.json`, Devin's
  `config.json`): the owned keys the guard could not explain are a model change when every one is a
  model key, or below one; one whose rendered value also moved from the record is contested. A model key the source does not set is not owned, so the harness's value
  is never compared at all.

A model change is not a refusal. Under `restore` sync writes the rendered file as usual, which puts
the source's values back, and prints one line per key. Under `adopt` sync writes each changed key's
value on disk into a fragment first: the one fragment of the harness block's `settings` (Codex's
`defaults`, or an explicit target's `base`) that sets the key, else the last one named; then it
renders, guards and writes again from the changed source. A key it just adopted that still differs
then means something besides the fragments decides it, such as a profile overlay, and sync stops
with exit 1 before writing the files; any other change left is the source's, which sync writes. A
key the harness deleted is deleted from the fragment. The plan is made, and checked whole, before
anything is written: it refuses, with nothing written, a key with no fragment, one two fragments
set, a fragment another `[[source]]` holds (by the source it resolved from, or a folder inside the
global source that another source names), a value that looks like a secret or has no JSON form, a
contested key, two files adopting different values for one key, a fragment with a scalar on the
key's path, and a key the composed fragments would still not render as the harness has it. One
refusal stops the whole adoption. Writing is all or nothing: each fragment is checked to be unchanged
since it was read, written without following a link out of the global source, and put back byte
for byte when a later one fails. A key in `preserve` is copied from disk by the render, so it never
differs and never counts.

A refused file whose model keys also changed gets a note naming the keys it would have restored
or adopted. `check` leaves a model change out of `drift`, unless setting the harness's keys aside
still leaves a difference from this render (a source change beside it), and lists it under
`model_changes` with a note. Under `adopt` it plans the adoption without writing, and when the plan
refuses any key, every model change is drift of the kind the guard gives it, since the sync stops. Only the destinations in the home folder take
part, never a generated `output` inside the source, and `check` asks the registration question
before it reads the manifest (0031). Project scope has no model keys: these harnesses save the
model only in their home folder.

## Outputs the source no longer produces

Remove a skill, a harness or the last MCP server from the source, and `sync` retires what it wrote
for them before: it deletes each file, takes a skill's folder with it, and drops the file's
`.gitignore` entry, printing `retired <path>`. In a file loadout shares with its harness, such as
`~/.codex/config.toml`, it removes only the keys it recorded writing and leaves the rest.

Only provably loadout's own, unchanged output is retired. The record above is the proof: a file it
does not list is never touched, however generated it looks. A file edited since loadout wrote it is
refused like any other hand edit, and `--force` retires it anyway. A skill folder holding a file
loadout never wrote keeps that file and the folder. `check` reports each pending retirement as
`orphaned`.

## Files loadout did not write, in folders it manages

Some folders are read whole: Codex reads every file in `~/.codex/rules/`, and every harness reads
every folder in its skills directory. A file there that loadout did not write takes effect beside
the source; Codex writing a new approval to `~/.codex/rules/default.rules` is the common case.
`check` reports it as `unmanaged` and exits 1; `sync` names it in a warning and carries on, since it
overwrites nothing there. Port it into the source with the bundled `/loadout` skill, then delete
it. A folder of files is reported once, as the folder. A link there is reported as
`unmanaged-link` with where it points, and never read: check the target, then delete the link. A
project folder reached through a link, such as `.claude/agents -> ../.git`, is reported the same
way and never scanned.

Not reported:

- a file another loadout source wrote;
- a dot entry such as `.DS_Store`, or Codex's own `.system` skills;
- what a harness writes there itself: Claude Code's `skills/synced`, its copy of your claude.ai
  account's skills, and Droid's two mission droids in `~/.factory/droids/`. A source skill or agent
  that would render onto one of those is refused with exit 3; rename it;
- an entry no harness reading the folder would load, such as a `README.md` beside the skills in a
  Claude, Codex, Cursor, Devin or Droid skills folder (not Claude's when OpenCode is selected, since
  OpenCode reads that folder too and loads it), a folder holding no `SKILL.md`, or a Claude agent file without
  frontmatter. Init leaves those in place too.

The rule per harness is in
[config.md](../reference/config.md#what-a-harness-loads-from-a-skills-or-agents-folder).

## Permission files with no rules

A file that holds nothing but permission rules is written only when it has one, in both scopes:
Codex's `permissions.rules` needs a shell rule Codex can express, and Claude's
`mcp-permissions.json` needs an `[mcp]` rule. Once its last rule is gone, the next sync removes a
file loadout wrote, unless it was edited since. Pi's global permission file is always written,
since even empty it makes `bash` ask; its project file is written only with a rule or a stated
`[shell] default`. Keys inside shared files such as `settings.json` and `opencode.json` are always
written, empty when there are no rules. Sync does not create `~/.codex/config.toml` just to leave
it empty.

## Files a harness locks

Two files sync rewrites are ones a harness saves under a lock of its own, and both use
proper-lockfile: Claude Code's `~/.claude.json` ([claude-code.md](../reference/claude-code.md)) and Pi's global
`settings.json` ([pi.md](../reference/pi.md)). The lock is a directory, `<file>.lock`, made with `mkdir` at the
path the harness derives, without resolving links, so a symlinked file is locked beside the link.

The global sync takes that lock around writing such a file and around retiring it, after a
`flock` of its own on the file's resolved path (`stealth_lock.harness_lock`). What the lock covers
differs between the two files:

- `~/.claude.json` is merged, so inside the lock sync reads it again, merges loadout's keys into
  what it finds, compares the result with what is there and replaces it atomically. Claude's own
  keys saved meanwhile survive.
- Pi's `settings.json` is rendered whole before the lock, carrying `lastChangelogVersion` from the
  file as sync read it before rendering. Inside the lock sync reads the file again and compares it
  with those bytes; if Pi saved it in between, sync writes nothing to it and exits 3, `Pi saved
  <file> during the sync, so it was not written; run sync again`.

A lock already held is waited on for up to 15 seconds; then sync exits 3 naming the directory,
`<Harness> holds <file>.lock; close the <Harness> session that is saving, or wait, then run sync
again`, and has written nothing to that file. Both harnesses take over a lock whose mtime is more
than ten seconds old (proper-lockfile's `stale`), and so does loadout: it removes such a directory,
provided it is still the one it looked at with the same mtime, makes its own, and prints `note:
took over <file>.lock, untouched for N s; the session that held it is gone` on stderr, so
`init --json` keeps one JSON document on stdout (`stealth_lock.HARNESS_LOCK_STALE_SECONDS`,
[0062](../decisions/0062-loadout-takes-over-a-harness-lock-its-holder-abandoned.md)). A live holder refreshes its lock every five seconds,
so a younger lock is waited on. loadout touches its own every five seconds while it holds it, as
proper-lockfile does for its holder, and only while the directory is still the one it made and
carries the mtime it last set. What is still written without the lock, or judged before it, is listed in
[architecture.md](architecture.md#known-gaps).

Droid also locks its global `settings.json`, with a protocol of its own that loadout does not join
yet; see [architecture.md](architecture.md#known-gaps).

## Named targets

A [named target](../user/reference/configuration.md#named-targets) is a global render with its
own environment and record
([0067](../decisions/0067-named-global-targets.md)). `targets.py` reads `targets.toml` and
holds the path comparison; `target_guard.py` decides what a run may write and retire.

- The target's destinations resolve against the process environment with every harness
  relocation replaced by its `env`. loadout's own folders still come from the process.
- `Isolation.enforce` runs on the planned outputs and orphans before the guard, `adopt` or any
  write, in `sync`, `check`, `init global` and `skill uninstall`. A target run accepts only
  paths inside its homes that no root record or other target's record names. A default run
  refuses paths inside a target's home, over loadout's targets file or target records, or in a
  target's record. An orphan that would be refused and is already gone is dropped from the
  record once the run goes ahead.
- Records are read with `legible_destinations`: one that cannot be read, or a record folder that
  cannot be listed, refuses. `written/` and `target-written/` resolving to one folder refuses.
- `default_scope` also refuses when the registered source overlaps a target's home.
- `require_no_target_session` refuses any global run whose `XDG_CONFIG_HOME` selects another
  loadout folder while the usual one declares targets, or cannot say whether it does.
- A target run refuses when a relocation variable points into any target's home. It then
  renders the default configuration and refuses if that writes into the target's home, or if
  it does not render. With no machine config, or no manifest in the registered source, there
  is nothing to render: the native and relocated harness homes and every root record's
  destinations must be clear of the target's homes, in either direction.
- A relocation of `XDG_CONFIG_HOME` covers every home derived from it: OpenCode's, Devin's and
  Cursor's (`harnesses.DERIVED_DEFAULTS`).
- The record is `$XDG_CONFIG_HOME/loadout/target-written/<name>.json`. A link or a second hard
  link there is refused. `prune_vanished` does not run for a target. It
  deletes a vanished root's record only when everything it names is inside that root, so a
  moved global source's destinations stay claimed whatever is registered. A record it keeps,
  or cannot interpret, counts for targets alone: unmanaged reporting and stealth claims skip
  every vanished root, and a stealth source's list of clones skips the kept ones.
- `stealth_lock.global_lock` is a `flock` on the configuration folder, so it adds no file.
  Project and kit notices do not run for a target.

## Numbers in a JSON file loadout shares

A JSON file loadout merges into (`~/.claude.json`, a settings file a harness also writes, a
project's co-owned file, a stealth source's shared document) is read with each number's text kept
(`json_text.KeptNumber`) and written back with that text, so `0.0000123`, `1.50`, `1e400` and
`-0.0` stay as the harness wrote them; everything else is written byte for byte as
`json.dumps(indent=2)` writes it. A kept number compares and digests as its value, so an owned key
whose source says `1.5` and whose file says `1.50` is unchanged, and the file's spelling stays
(`json_text.kept_spelling`,
[0063](../decisions/0063-a-number-loadout-does-not-own-keeps-its-spelling.md)). A value loadout
writes from a source fragment keeps Python's spelling. An integer written as `-0` still comes back
as `0`.

## Stealth sources

A [stealth source](../user/guides/stealth.md) renders into repositories that have not adopted loadout
([0045](../decisions/0045-an-overlay-source-renders-into-repositories-that-have-not-adopted-loadout.md)),
and, in one that has, writes only its Claude servers while the project's sync renders the rest (see
[the personal tier](#the-personal-tier-in-an-adopted-repository)). It shares the guard, the drift kinds and the diffs with everything above, and keeps its own
record, claims and ignore lines. Code: `stealth_*.py`, `claude_json.py`, `exclude.py`,
`json_paths.py`.

### The stealth record

One record per stealth folder, at `$XDG_CONFIG_HOME/loadout/stealth-written/<key>.json`, where
`<key>` is the first 16 hex digits of the SHA-256 of the folder's resolved path. It is not stored
in `written/`, so `prune_vanished` never sees it and a deleted target does not take its record
with it. It holds, as JSON (`version` 2):

- the `HOME` the targets were matched under;
- the stealth-folder files it wrote (OpenCode's instructions file);
- per target: the git common directory, the device (`st_dev`) of the root, the name of its
  `info/exclude` block, each whole file it wrote with its digest, each shared document with
  the digests of its owned keys and the entries of its owned rules, with the keys and rules still
  pending, and the `~/.claude.json` leaves, per file, with their digests and the digests still
  pending.

The decoder rejects an unknown key, so a new field means a `version` bump. A record with a newer
`version` is `newer`: every command that needs it refuses (exit 3, `was written by a newer
loadout; upgrade loadout`), `--force` included. An unreadable record is refused with exit 3 until
`--force` treats it as empty. Another stealth source's unreadable or newer record blocks `sync` and
`stealth add` for the others, because their claims cannot be checked; the message names the file
and offers `loadout stealth remove NAME --force`. `stealth remove` of a different stealth source still
works. A record is decoded again before it replaces the file, written with `fsync`, and not
replaced if it would not read back as written. A record whose stored folder no longer hashes to
its file name (the folder was moved or renamed) is still found, by the stored folder or by the file
name, and is written under the new name by the next write. The answer to the global-ignore offer
is not in `stealth-written/`, where every `*.json` is read as a record: it is
`$XDG_CONFIG_HOME/loadout/stealth-global-ignore.json`. Nothing in a generated file names the record
([0008](../decisions/0008-generated-files-carry-no-machine-state.md)).

Two exceptions to 0008 are bounded: `CLAUDE.local.md` may start with `@AGENTS.md`, and OpenCode's
`opencode.json` names a file in the stealth folder by absolute path
([0049](../decisions/0049-the-conditional-agents-md-line-and-opencode-instructions-by-absolute-path.md)).

### The guard and claims

A whole file is judged as above: against the record, and against the render. A file with no
record at a stealth destination is `unknown`, refused until `--force`, and the refusal names where
its text belongs. Under `--force`, a whole file that would be replaced or deleted while it holds
content loadout did not write (`unknown`, or `hand-edited`) is first copied to `<file>.backup`
(`stealth_plan.backup_of`, written with `O_EXCL`); the plan lists those as `backups`. A file whose
`.backup` already exists is refused and kept out of the writes, deletes and new record, while the
rest of the target proceeds. Shared documents are judged by key and have no backup. A shared document is judged
key by key and rule by rule ([configuration](../user/reference/configuration.md#owned-documents)):
`owned-key` and `owned-key-removed` are guard findings (exit 1, `--force` overwrites); a key the
stealth source would write that holds a different value it did not write is `user-defined`, refused with
exit 3 and not overridden by `--force`. Diffs go through `diffs.diff_lines`, so a file holding
a secret is withheld ([0032](../decisions/0032-a-file-holding-a-secret-is-never-diffed.md)). A
guard finding on any output holds back the whole target: nothing is written to it, `check` still
reports its drift and unmanaged files, and the `~/.claude.json` servers are not compared.

Each path has one owner. A path that another stealth source's record, or a project or the global source
in `written/`, holds is refused as `claimed`; a skill folder is claimed whole, so a stealth source
never writes a file into a folder another owner records anything in. A path the team tracks is
refused as `tracked`: a unit is a file, or a skill folder, and a unit is tracked when git lists
it or anything below it. The check runs again for each target just before it writes and deletes,
and **no flag overrides it**, `--force` and `stealth remove --force` included. The git facts are
asked for the same units the plan collapses paths to (`stealth_plan.plan_units`), and a path also
counts as tracked when its own path below the root is listed, so a different spelling of a unit
cannot skip the check. Tracked names are compared case-insensitively, as a case-insensitive disk
reads them. A recorded output
that the team starts tracking is never retired: whenever the stealth source would retire it (under
`stealth remove`, for a target no longer matched, or for an output the source stopped rendering),
it is left in place, dropped from the record and noted with exit 0, so the record lets the
repository go. A unit that a committed `.gitignore` re-includes (`!/CLAUDE.local.md`) is refused
as `unignored` while planning, so `check` reports what `sync` refuses.

### Scoped retirement

A run retires only what its scope covers. Syncing from inside a target handles that target alone.
A full run (`--stealth`, the stealth folder, `--global`) also retires the recorded targets its
patterns no longer match. A recorded target that is errored, refused, skipped or unreachable is
left wholly untouched: its files, documents, `~/.claude.json` leaves, record entry and exclude
lines. Only a target that is positively gone, or healthy and no longer matched, is retired. A
recorded target that no longer matches and cannot be examined is reported as skipped (exit 0).

- **Gone is decided by device.** A target is gone when `lstat` of its root raises
  `FileNotFoundError` and the nearest existing ancestor has the `st_dev` the record holds for the
  root. A different device, or any other error, makes it unreachable: an unmounted volume, an empty
  mount point or an unreadable folder is never read as removal. A deleted parent tree is still gone.
- **A pattern whose fixed parent cannot be listed** makes its recorded targets unreachable, with a
  note.
- **HOME must be the same.** When the record's `HOME` differs from the run's, nothing is retired
  (exit 3, naming the `HOME` to run with). When the patterns match no folder at all while the
  record names targets, nothing is retired unless `--force`.
- **A git failure is not absence.** `git` reporting that a folder with a `.git` entry is not a
  repository (dubious ownership, an unreadable git directory) is `git-failed`, never `not a
  checkout`. A folder with no `.git` entry is a note.
- **The `~/.claude.json` leaves outlive their target.** They are stripped when the target is
  gone, because the record holds them under the config file's path as Claude derives it. After a
  `CLAUDE_CONFIG_DIR` change the old file's leaves are retired too, but only under the record's
  `HOME`: a run under another `HOME` keeps them. A recorded path that resolves, or is the same
  file, as the current one is the current one, and its leaves are re-recorded under that spelling.
- **`stealth remove` retires everything** from the record alone, and the stealth-folder file only
  after every recorded target was retired or dropped.
- **Retirement removes the folders it emptied.** After deleting a file in a target, or in an
  adopted clone's personal tier, it removes each parent folder left empty, walking up and stopping
  at the first folder that still holds something and below the target's root, so a folder such as
  `.codex/` holding a file loadout never wrote stays. It never removes the root, `.git` or the
  home folder (`retirement.prune_emptied`). Global retirement prunes only an emptied skill folder.
- **A target that has adopted loadout gets only its Claude servers.** A target that holds
  `loadout/config.toml` renders only its `~/.claude.json` servers, and the files recorded there retire
  through the normal plan, in a scoped run too, with the note `adopted loadout; the stealth source
  retired its files here` on the first such run. In a run that also renders the project, the stealth
  source part runs first, so the project never adopts the stealth source's keys as foreign ones
  ([0052](../decisions/0052-a-target-that-adopts-loadout-is-retired-by-the-overlay.md)).
- **A clone that stops being adopted is released by the fan-out.** When a project record names a
  stealth source but its root no longer holds `loadout/config.toml` and still probes as a safe,
  top-level checkout, an unscoped `sync --stealth`, `sync --global` or `stealth remove` retires the
  personal files recorded there (in `sync`, before the stealth sources run; one edited since
  loadout wrote it is kept, with a warning, and no longer recorded; one the team tracks or its
  `.gitignore` re-includes is left in place and no longer recorded, with a note), drops the personal
  exclude block and the `.gitignore` lines sync appended for files now gone, and clears the record's
  personal fields. A plain `loadout sync` there does not. An unscoped `check --stealth` or
  `check --global` previews it without writing: each recorded personal file sync would retire is
  `DRIFT (orphaned)` under `project PATH:`, and each one edited since is a `note:` that sync keeps
  it (`personal_sync.stranded_preview`). A root whose record names the source but
  that git cannot probe or that is not a safe top-level checkout, with or without
  `loadout/config.toml`, is skipped with a `note:` naming it. `stealth
  remove` finishes only once no record names the source and no such root was skipped; a record
  listing or read that fails keeps it marked `removing`.

### Order and crashes

For each target, in this order:

1. The record is saved with the entries about to be written, so a crash leaves a record that
   claims too much, never too little. A whole file keeps its old entry until the final record.
   A shared document keeps its old keys and rules, and the keys and rules about to be written
   are pending, as are the leaves, with digests. The stealth-folder file is recorded as soon as
   it is written, before any target.
2. The stealth source's block in `info/exclude` is written with every path it is about to write.
3. Sync asks git (`check-ignore --no-index`) about each unit it will write. A unit that would
   still show is dropped with a refusal (exit 3).
4. Files are written, then deleted; shared documents are replaced only if their bytes are those
   that were judged, and a whole file only if it still passes the guard (unless `--force`); a
   mismatch is re-planned.
5. The block is shortened, after the deletes, and the final record is saved.

So an interrupted run can leave a path ignored that does not exist, never one that exists and is
shown, and the next run finishes it: a file equal to its render is accepted, a pending leaf, key
or rule equal to its value is adopted, a pending one that is absent is created rather than judged
removed, and an orphan already deleted is skipped. A pending leaf or key that holds any other
value was never written by loadout: one still rendered is refused as the user's, and one being
retired is left as it is, even with `--force`, and dropped from the record. Leaves and
shared-document keys are judged by one set of rules (`json_paths.wanted_verdict` and
`dropped_verdict`).

The global ignore block is recomputed from every stealth record after each run, and left as it
is while any record cannot be read or is newer, since that record's paths would otherwise drop
out of it.

### Locks

- One `flock` on `$XDG_CONFIG_HOME/loadout/` for a whole global write: a global `sync`,
  `sync --target`, `check --target`, `init global` and `skill uninstall`. Once `targets.toml`
  exists, a folder that cannot be locked refuses; without it, the run carries on unlocked. It is
  taken before the source folder's lock, and it is that lock when the source is the
  configuration folder.
- One `flock` per stealth folder for the whole run, in
  `$XDG_STATE_HOME/loadout/stealth-locks/stealth-<key>.lock`.
- One `flock` on the project folder itself for a whole `loadout sync` of a project, so two syncs of one clone do not interleave. It is a lock on the directory, not a file in
  the state folder, so a sync leaves `HOME` and the state folder untouched. Only "would block" is
  an error: if the filesystem refuses the lock (NFS, `ENOLCK`, `ENOTSUP`) or the folder cannot be
  opened, sync carries on unlocked, the same stance as `record_written`. Two concurrent syncs there
  can interleave their record writes, and the next sync repairs it. The stealth-folder lock and
  this one are never held at once: the stealth part of a run releases its lock before any project
  sync starts.
- One `flock` per file edited in a read-modify-write: each `info/exclude`, the global ignore file,
  `stealth.toml` and `~/.claude.json`, keyed by the file's resolved path, with the PID written in.
  Git reads `info/exclude` and takes no lock on it (it writes the file only when a repository is
  created from its template), so there is no git lock to follow
  ([0047](../decisions/0047-writing-info-exclude-inside-git-despite-containment-protected.md)).
- For `~/.claude.json`, also Claude Code's own: the directory `<path>.lock`, made with `mkdir`
  at the path Claude derives, without resolving links
  ([0048](../decisions/0048-nested-json-ownership-claude-json-leaves-and-owned-keys-in-shared-documents.md)),
  the same lock the global sync takes ([Files a harness locks](#files-a-harness-locks)).
  The bytes are compared again just before the rename, inside both locks.

Nesting runs one way: the stealth-folder lock, then a file's lock, then Claude's directory.
`flock` is not reentrant across descriptors, so a function that takes a file's lock itself is
called without an outer one: `exclude.write_global_block` takes the global ignore file's lock and
computes the personal units inside it from a callback that is given the file's current user lines,
so that read-modify-write is one. `claude_json_locks` is keyed by the file's resolved path for
`flock` and by the unresolved path for Claude's directory. It removes that directory only if its
inode is still the one it made, since Claude takes over a lock older than ten seconds.

A wait ends after 30 seconds (15 for Claude's lock) with an error naming the holder where known.
Neither lock is ever broken, and no message tells the user to delete one.

### The personal tier in an adopted repository

In a repository that holds `loadout/config.toml`, the project's sync renders every registered
stealth source whose targets match it as a personal tier in the same pass
([0058](../decisions/0058-a-stealth-source-reaches-adopted-repositories.md)). The project's record
(`written/`) gains document-level fields: the personal paths with the source that produced each,
the personal paths about to be written (pending), the sources that contributed anything,
the `.gitignore` lines sync appended, the personal files loadout created (so one that ends up empty
is deleted) and the git common dir. Code: `personal.py` (the tier and its composition),
`personal_plan.py` (what a run writes, holds, releases and refuses), `personal_sync.py` (writing,
recording and retiring), `exclude.py`, `written.py`.

- **Several sources compose in the registry's order**, which is alphabetical by name. Nothing
  else orders them: the first wins a name or a settings key and the others are refused naming it.
- **Record first.** The personal paths are recorded as pending before any personal file is written.
  If the record cannot be written, the personal tier is skipped with a `refused:` line and the team
  syncs alone, exit 3.
- **The exclude block is keyed by root.** The block in the common dir's `info/exclude` is named for
  the worktree root, so the block of a clone that was moved or deleted can be recognised and dropped.
A linked worktree is not a target (`stealth_targets.py`, `_skip` returns `linked-worktree`) and has
no personal tier, so it writes no block. It lists the units only the
  personal tier produces, found by also rendering the team config alone. It is written before the
  files and a line is dropped only once its unit is gone from disk or the team renders it. Writing
  a block also drops any other personal block in that file whose root no longer exists (a moved
  clone), and a root whose
  path holds a newline is not a target. `prune_vanished` drops a vanished root's block before its
  record, and deletes the record even when the block cannot be dropped, since the common dir is
  usually gone with the root.
- **`.gitignore` is not used for personal units.** A `.gitignore` line the team render no longer
  produces is removed only when it is one sync appended, and only when this run no longer writes the
  path or the path is gone.
- **A source can be held.** A source whose health is unknown (an unreadable manifest, an unresolved
  kit, an unreadable registry, a git probe that failed where a source could match, or a `removing`
  source in a repository its targets match) keeps every personal path, key and exclude line
  recorded: the record does not name each key's source, so the hold is conservative and another
  source's removed key lingers until the held one is fixed. Held sources stay in the contributors, so
  `stealth remove` still reaches the clone. A held source exits 3; the team render does not fail.
  While a source is held, `personal_plan._held_documents` also leaves on disk, unwritten and with a
  `refused:` line, every existing team permission or non-Claude MCP document and every Claude, Codex,
  Droid or Pi personal instruction document whose bytes this run would change: the held source's
  rules or fragments are not rendered, so writing would drop its denies. A frozen personal document
  joins `held`; a frozen team document only leaves the outputs and the record view.
- **Owned keys.** A personal key-owned document (`.claude/settings.local.json`,
  `.factory/settings.local.json`, the `instructions` key of `opencode.json`, keys of
  `.codex/config.toml`) owns the union of what it renders now and what the record says it owned
  last time, so a dropped key is stripped. A personal-only file loadout created that ends up empty is
  deleted, not left as `{}`. Untracked co-owned *project* settings are a different mechanism and
  keep [0030](../decisions/0030-adoption-rulings-recorded.md)'s handling.
- **An unparsable personal document is refused alone.** A personal key-owned document that no
  longer parses is left as it is with `refused: stealth NAME: FILE is not a JSON document loadout
  can write its keys into` (or `remove its keys from`, once nothing renders it), and a recorded one
  stays in the record, held; one loadout never wrote into is not recorded. Everything else, team
  outputs included, is written, and sync exits 3; `check` reports it as `unparsable`, with advice
  that `--force` does not replace one a stealth source writes. Only a team document that does not
  parse stops the whole sync, and `--force` replaces only those.
- **OpenCode's personal instructions have a second writer.** The `instructions` entry project sync
  adds to `opencode.json` points at `<stealth folder>/.loadout/opencode-instructions.md`, which only
  the stealth side writes (`stealth_render.opencode_shared`). A project sync, and so a git hook,
  adds the entry without writing the file, so after an OpenCode instruction is added or edited the
  file is missing or stale until `sync --stealth NAME` or `sync --global` runs.
- **Tracked or re-included units** follow the stealth rule: never written, refused (exit 3), and a
  recorded one is left in place, dropped from the record and noted. A team output that carries
  personal content and is tracked is written with the team-only bytes.
- **Refusals do not abort.** Clashes and a failed composition for one harness are refused for that
  harness or unit; everything else is written and sync exits 3. A git hook prints the lines and keeps
  the team's code. `check` renders with the same tier, so its drift matches `sync`, and prints neither
  personal refusals nor the personal `note:` lines; `sync` prints both.
- **Reach.** The stealth side, not the project's plain sync, retires a clone's tier when the
  source stopped matching or the clone stopped being adopted ([scoped retirement](#scoped-retirement)),
  and `stealth remove` finishes only when no record names the source. A plain sync in a clone that
  stopped being adopted refuses each recorded personal path as claimed by the clone's own root, and
  that refusal names `sync --stealth NAME` and `stealth remove NAME` (`stealth_plan._split`).
  Re-rendering the project once per contributor to attribute paths is accepted for now: it costs one
  render per extra source, only in clones with two or more, and is done once a run
  (`personal_plan.rendered_by`). Every attribution reads it through one ladder,
  `personal_plan.owner`: the first source in registry order whose render writes the path, else the
  recorded owner, else the first held source. So the recorded owner, the source a tracked-path
  refusal names (`personal_plan.sole_sources`, only when one source writes the unit) and the source
  an unparsable refusal names all agree; the previous owner is kept only for a path no contributor
  renders now, such as a held one, and a path two sources write moves to the remaining one when the
  first is removed. An unparsable refusal names `loadout stealth remove N` as the rerun only when
  its document belongs to N, the source being removed; otherwise it names `loadout sync`.
- **`stealth remove N --force` releases only N's claims.** The removal's clone sync leaves N out of
  the tier. A recorded personal file that was edited since is refused as usual, and the abort names
  `loadout stealth remove N --force` instead of the plain sync advice, which holds N in that clone.
  With `--force`, a file only N wrote is kept on disk, dropped from the record and reported as
  `WARNING: kept PATH`; any other edited personal file, one another source still writes or another
  source's own, is left as it is and still recorded under that source, reported as `WARNING: left
  PATH as it is`, and the next plain sync stops on it as before. Either way the clone exits 0, so
  the removal can finish. `--force` does not reach the guard for team files: an edited one still
  stops the clone, and the abort says to port the edit with `/loadout` or undo it, then run the
  removal again.

### Known limitations

- **An owned rule edited on disk reads as one removed plus a saved approval.** Rules are compared
  as strings, so an edited string cannot be told from an approval Claude or Droid saved. `sync
  --force` writes the original back and carries the edited text; delete that line by hand. The
  fix would need ownership by position, which a list does not give.
- **Pi's `/mcp` "Disable in this project" writes into the stealth source's `.pi/mcp.json`**
  ([pi.md](../reference/pi.md#server-definitions)), which the stealth source owns whole, so it shows as `hand-edited`.
  `check` says so; make the change in the stealth source.
- **The Droid user-level merge is not established.** The stealth source's `.factory/mcp.json` is written
  whole, and a server name that `~/.factory/mcp.json` already defines is refused. Not
  established: no probe of how Droid merges a project `mcp.json` with the user's was run, and the
  earlier probe round (Droid 0.251.0) covered `settings.json` and `settings.local.json` only.
  Droid 1.1.0 ships no docs folder next to its binary. Its bundled code, read with `strings`,
  loads each folder's `mcp.json` through `loadMcp` and merges two layers' `mcpServers` by server
  name, the later layer winning. Which layer a project's `.factory/mcp.json` is, and whether the
  user's file is another, was not read, and nothing was run.
- **The crash edge of one digest per whole file.** A whole file, and the stealth-folder file, keep
  one digest. A crash after such a file is written and before its record is saved, followed by an
  edit of the source before the next run, reads as an edit outside loadout (exit 1; `--force`
  clears it). Shared documents and leaves carry pending digests, so they recover.
- **A key restored with `--force` moves to the end of its object.** When an owned key such as
  `model` was deleted from `.claude/settings.local.json` (or another shared document) and
  `sync --force` writes it back, it goes after the keys the user kept, not at its old position.
  The record stores which keys loadout owns, not where they sat, and the values are the same.
- **Adding and then removing the `info/exclude` block restores the file byte for byte only when
  the file ends with exactly one newline.** More trailing blank lines lose one, and a file with
  no final newline gains one.
- **A branch switch can replace a stealth file.** If a local branch tracks one of its paths,
  checking it out replaces the stealth source's copy and drops edits made to it; `check` names the
  branch. The next `sync` writes the copy again, unless the team now tracks the path, which it
  refuses.
