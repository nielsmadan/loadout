# 0068 — Long Antigravity instructions are split at fragments

**Status:** accepted 2026-12-30. Builds on [0066](0066-antigravity-returns.md).

## Context

Antigravity reads 24,000 bytes of an instruction file and drops the rest without an error. All its
active rules also share a budget past which whole files are replaced by their paths
([evidence](../reference/antigravity.md#instruction-limits)). A longer global document lost its
end, and nothing in `sync` or `check` showed it.

## Decision

Split a global document that is too long, only between source fragments, over `AGENTS.md`, `GEMINI.md`
and then `rules/loadout-NN.md`. Refuse what still would not arrive whole, naming the path, its size,
the limit and what to do. Never divide a project's `AGENTS.md`: refuse it when Antigravity is one of
the project's harnesses.

- **`GEMINI.md` before `rules/`,** because it loads before the project's instructions and `rules/`
  after them. Global text stays ahead of the project's for as long as two files hold it.
- **Between fragments,** because cutting Markdown elsewhere can separate a rule from its heading.
- **By path, not by harness name,** so a hand-written target is covered and a document shared with
  another harness is divided only where Antigravity reads it.
- **Refused, not warned about.** A warning leaves the agent without the instructions it was given.
- **Only what Loadout renders is refused.** Files it did not write share the budget, but refusing on
  their account would stop every other harness's sync, so they get a note.
- **A taken `GEMINI.md` is refused,** not skipped for `rules/`: skipping it would reorder the text.

## Consequences

A document within the limit renders the same bytes as before. A source that needs a third file has its
last fragments read after the project's. A project that lists Antigravity and has a longer `AGENTS.md`
stops syncing, for its other harnesses too, until it is shortened. Global and project files can still
exceed the shared budget together, which no single render can see.

`init global` leaves in place what the limits would refuse, and a `GEMINI.md`, and says so.
