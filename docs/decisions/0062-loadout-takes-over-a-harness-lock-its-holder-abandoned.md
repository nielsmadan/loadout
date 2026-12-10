# 0062 — Loadout takes over a harness lock its holder abandoned

**Status:** accepted (2026-12-10, ledger ST-06, ruled by the user). Supersedes in part
[0048](0048-nested-json-ownership-claude-json-leaves-and-owned-keys-in-shared-documents.md): "It
never breaks either lock" no longer holds for the harness's lock.

## Context

Claude Code and Pi save their files under proper-lockfile with its default `stale` of ten seconds:
a holder refreshes its lock directory's mtime every five seconds, and a lock untouched for longer
is taken over. Loadout joined that lock but never took one over. A harness that crashed mid-save
left a lock directory behind, and every sync then waited 15 seconds and exited 3, naming a
session that no longer existed. The harness itself would have taken the lock over.

## Decision

A harness lock directory whose mtime is more than ten seconds old is taken over the way
proper-lockfile does it: removed, provided it is still the directory loadout looked at with the
same mtime, then made again by loadout and refreshed every five seconds. Sync prints `note: took
over <file>.lock, untouched for N s; the session that held it is gone` on stderr. A younger lock
is waited on as before. Loadout's own `flock` is unchanged and still never broken.

## Consequences

- An abandoned lock no longer blocks sync, so removing it by hand is no longer the remedy.
- The note goes to stderr, so `init --json` keeps a single JSON document on stdout.
- A lock refreshed by a live session elsewhere, such as another machine or a container sharing the
  home folder, is still waited on and still ends in exit 3.
