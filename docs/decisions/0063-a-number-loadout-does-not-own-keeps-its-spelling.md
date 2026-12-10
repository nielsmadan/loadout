# 0063 — A number loadout does not own keeps its spelling

**Status:** accepted (2026-12-10, ledger ST-09, ruled by the user). Supersedes in part
[0048](0048-nested-json-ownership-claude-json-leaves-and-owned-keys-in-shared-documents.md): its
known limit on number spelling in `~/.claude.json` no longer holds.

## Context

Loadout merges its keys into JSON files a harness also writes. Parsing such a file and writing it
back with `json.dumps` re-spelled numbers it does not own: `0.0000123` came back as `1.23e-05`,
`1.50` as `1.5`, and an out-of-range `1e400` as `Infinity`, which is not JSON.

## Decision

Every JSON file loadout merges into is read with each number's text kept (`json_text.KeptNumber`)
and written with that text, by a writer that is otherwise byte for byte `json.dumps(indent=2)`.
A kept number compares and digests as its value. An owned leaf whose value equals the rendered
value keeps the file's spelling, so `1.50` on disk against `1.5` in a fragment is unchanged and
not rewritten. Values loadout writes from a source fragment keep Python's spelling.

## Consequences

- Generated files are unchanged: a document without kept numbers is written exactly as before.
- An owned leaf's bytes can follow the file rather than the source when the two are equal in value.
  Shared documents were never a pure function of the source, so
  [0008](0008-generated-files-carry-no-machine-state.md) is not affected.
- An integer written as `-0` is still written as `0`; only fractional and exponent spellings are
  kept.
