# 0060 — Sync answers a model a harness saved itself

**Status:** accepted (2026-12-02, brief B-32). Replaces ruling D-13's answer (2026-10-29) for
the model and effort keys only. For every other key a harness saves, D-13 stands: drift, with
`preserve` as the way to hand a key to the harness. Amends
[0004](0004-loadout-is-render-only.md): under `adopt`, `sync` writes a source fragment.

## Context

D-13 made a setting a harness saves into a file loadout writes drift on purpose: `check` reports
it and `sync` refuses until the source is changed or `--force` runs. The most common case by far is
a model picked in a session that the harness saves globally: Claude Code's `/model` writes `model`
into `~/.claude/settings.json`, and from then on every `sync`, the git hooks of the global source
among them, refuses as `hand-edited`. A 30-day log of blocking syncs showed the same for Codex,
Cursor, Devin, Droid and Pi. `preserve` was the only way out, and it hands the key to the harness
for good, which is not what a session's choice means either.

## Decision

- **A global setting, `[sync] model_changes`, in the global source's `loadout.toml`**, with three
  values. `restore` (the default, also when the table is absent) writes the source's value back
  without `--force` and prints `restored <key> in <file> (was <value>)`. `adopt` writes the
  harness's value into the source fragment first, prints `adopted <key> into <fragment> (was
  <value>)`, then syncs from the changed source; it runs no git command. `refuse` is D-13.
- **The model and effort keys only**, per global renderer (`MODEL_KEYS`): Claude Code `model`,
  `modelSettings`; Codex `model`, `model_reasoning_effort`; Cursor `selectedModel`, `model`,
  `modelParameters`, `hasChangedDefaultModel`; Devin `agent.model`; Droid `model`,
  `reasoningEffort`, `specModeModel`, `specModeReasoningEffort` under `sessionDefaultSettings`,
  but not its autonomy level, which is permission-shaped; Pi `defaultProvider`, `defaultModel`,
  `defaultThinkingLevel`. OpenCode keeps its model in a file loadout does not write.
- **Only when they are the whole difference.** A whole file matches what loadout could have
  written once the model keys are set aside on both sides; in a shared file every unexplained owned
  key is a model key. Anything else changed beside them is refused as before, with a note naming
  the model change. A key in `preserve` is the harness's and never counts.
- **Global scope only.** A project `config.toml` and a stealth source refuse `[sync]`: these
  harnesses save the model only in the home folder.
- **`adopt` writes before it renders**, into the one fragment that sets the key, else the last one
  the harness block names (`settings`, Codex's `defaults`, or an explicit target's `base`, never
  another slice's fragment), so the file sync writes and the source agree and the next `check` is
  clean. It plans every key first and writes nothing when one has no fragment, is set in two, lives
  in another `[[source]]`, holds what looks like a secret or no JSON value, or gets two different
  values; a write that fails puts back the fragments already written.
- **Only what the harness changed.** The record keeps a hash of each model key sync wrote into a
  whole file, so a model key the source changed since the last sync stays a source change and is
  never adopted back over the source. A key both sides moved is contested: `restore` writes the
  source's value and `adopt` refuses it.
- **`check` reports a model change as a note**, and `check --json` under `model_changes`, not as
  drift, under `restore` and `adopt`; a change `adopt` would refuse is drift.
- **`init global` asks** which value at a terminal when it declares one of these harnesses, with
  `restore` preselected, and writes `restore` otherwise.

## Consequences

The guard stays the one judge: the model check is a second look at a file it would refuse,
compared against the same renders and variants, and never reads the renderer's prior output as a
base (0001). The record (0019) gains a hash per model key for whole files; its whole-file hash
still cannot be compared with the model keys set aside, so a source edited twice before
committing, beside a `/model`, is still refused as `hand-edited`, which fails closed. A record
written before the per-key hashes falls back on its whole-file hash to tell a source change from
the harness's, and treats every key as contested when it cannot. A model key's value is adopted
whole: when the harness changed one entry of an object such as Claude's `modelSettings` and the
source another entry of it since the last sync, `adopt` refuses it as contested rather than merge
the two. A second
machine sharing the source gets an adopted value on its next sync like any other source change,
and its own session choice is put back under `restore`. Under `adopt` from a git hook, the source
repository is left with a modified fragment for the user to commit.
