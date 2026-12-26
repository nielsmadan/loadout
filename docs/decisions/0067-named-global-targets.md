# 0067 — Named global targets

**Status:** accepted 2026-12-23. Supersedes in part
[0031](0031-global-scope-renders-only-from-the-registered-source.md): a source named in
`targets.toml` renders global scope too, through `--target` only. Builds on
[0022](0022-sync-retires-what-it-no-longer-renders.md).

## Context

A machine can run two sets of agents from one account, each with its own configuration and
harness homes. The machine configuration registers one source, and the record of what sync
wrote is kept per source folder. Running a second source by overriding the harness environment
variables shared one registration, let either run retire the other's files, and lost the record
whenever the second source was checked out somewhere else.

## Decision

`targets.toml`, beside the machine configuration, declares named global targets, each with a
source, a profile and the harness homes it writes. `sync --target NAME` and
`check --target NAME` select one for that run only. There is no active target to switch, and
commands without `--target` behave as before.

- A target's record is `target-written/<name>.json`. The name is its identity, so its source
  can move to another checkout or revision. There is no revision pin: a live source's edits
  show on the next check or sync.
- A target writes only inside its declared homes. Those homes may not overlap a native harness
  home, loadout's own folders, the registered source, a target's source or another target's homes. The
  default configuration writes nowhere inside them or over loadout's target files, and no
  harness home it writes into may contain one. Paths are compared by where they resolve and by
  file identity, so a link or another spelling of a folder is the same folder.
- What cannot be read is not taken as empty: an illegible or unlistable record refuses the runs
  that would have to stay out of what it names, as do two record folders that are one folder.
  Pruning deletes a vanished root's record only when everything it names was inside it.
- Targets are declared in one folder. A global run whose `XDG_CONFIG_HOME` selects another
  loadout folder refuses while the usual one declares targets. Only an absent targets file is
  taken to declare none.
- The check runs before anything is written or retired, and `--force` does not answer it.
  An invalid `targets.toml` stops the default sync too, since its homes are unknown.
- A target run also works out where the default writes, and refuses when it cannot. A harness
  variable pointing into a target's home may be that target's session or the default's real
  home, so the run refuses until it has the default's own value. A default that does not render
  refuses too. The exception is a registered source with no manifest, such as a moved checkout:
  then every harness home the default may use and every destination it has recorded must be
  clear of the target's homes, and records that cannot be read refuse.
- A target neither reads nor writes the `.owned` records in its source. Another configuration
  may render that source, so they say nothing about what this target wrote. Its own record
  says which shared keys to strip.
- Global syncs, `init global`, `skill uninstall` and target checks take one lock on loadout's
  configuration folder. A run that cannot take it within 30 seconds writes nothing. The lock is
  not held while `init` waits for an answer.

## Consequences

The default configuration and its records are unchanged, and need no migration. A harness with
no variable that moves its home, such as Antigravity or Cursor's rules, cannot belong to a
target. Targets cover global scope only: not projects, stealth sources or kit fan-out.

Configurations that share a source share its content: under `model_changes = "adopt"`, a
model one of them saved is written to the source and reaches the others.

A new target has no record of files something else put in its homes, so its first sync refuses
the ones that differ, as any first sync does. Moving a home does not move files: sync refuses
until the old ones are removed.

A target's name is its identity: renaming or removing it leaves its files and its record, and
nothing retires them. Delete them by hand. Targets declared in a relocated loadout folder are
known only to runs that use that folder.

Stealth sync and `skill copy` still follow the variables of the session that runs them, and
`init` restoring an interrupted run does not take the lock.
