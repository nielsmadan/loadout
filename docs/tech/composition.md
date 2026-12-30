# Composition and inheritance

Configuration inheritance chooses what to render. Artifact composition combines the chosen
inputs. Their operators differ because lists of fragment names, lists of hooks and permission
rules describe different operations.

| mechanism | omission | explicit list/map value | removal or collision |
|---|---|---|---|
| profile `extends`, harness fields, legacy targets and `[all]` defaults | inherit | replace the complete field; `[]` is empty | profile `remove` deletes inherited TOML key paths before child fields apply |
| instruction fragment order | select no unnamed content | concatenate selected prose in order | `substitute` replaces a fragment by name |
| settings/hooks/plugins/defaults fragments | keep previous value | maps merge recursively; arrays append, including duplicates | JSON `null` deletes; later scalar/type wins |
| portable permission sources | no vote | union in tier order | identical rules use deny > ask > allow, and so do identical `[devin.extra]` strings; catch-all uses strictest stated value |
| global named fragments | search participating sources | source qualification selects exactly one item | duplicate unqualified names fail |
| global skills/module files | collect offered items | whole item replacement through `source.overrides` | undeclared duplicate names/paths fail |
| skill catalog variants | public skill targets configured consumers | `<name>.local/` replaces the whole skill (global and stealth catalogs; a project refuses it); `agents` narrows consumers | a loose file in `skills/` is not a skill and is reported |
| skill frontmatter harness block | inherit shared keys, except Claude-only `model`, `effort`, `context`, `agent` outside Claude | harness value replaces the shared value | all harness blocks are stripped after selection |
| MCP server definitions | keep other servers | later source replaces the whole same-named server | source order determines the winner |
| project kit skills/MCP | keep other entries | later kit, then project, replaces the whole named entry | project declarations supply the highest tier |

Permission strictness applies to identical portable rule entries and identical `[devin.extra]`
strings. Pattern overlap still follows the harness matcher, `claude.extra` is a plain union, which
Claude resolves itself, and `opencode.extra` keeps last-tier precedence. Instruction ordering arranges
prose; loadout does not interpret contradictory sentences.

## Antigravity's limits

Antigravity [cuts an instruction file after 24,000 bytes](../reference/antigravity.md#instruction-limits)
without an error. `antigravity_limits.py` holds its limits, and `emit.py` applies them by path, so a
target that also writes another harness's file keeps that one whole.

- **Global.** A document past the limit at `~/.gemini/config/AGENTS.md` is written as `AGENTS.md`, then
  `GEMINI.md`, then `rules/loadout-01.md` and so on. Each takes whole fragments, in order, until the
  next one does not fit. The first two load before a project's instructions and the rules after them, so
  a source that needs a third file has its last fragments read after the project's.
- **Refused before anything is written:** a fragment too large for a file of its own; a part that would
  land in a source fragment or in a file another output writes, also through a link or another letter
  case; an overflow into a link to nothing, a folder, or a `rules` that is no folder; any other
  instruction file there past the limit, such as an explicit destination or a `module-config` rule;
  and global files that together exceed the shared budget.
- **Project.** `AGENTS.md` is shared, so it is never divided: past the limit it is refused when
  `antigravity` is among the project's harnesses, and rendered as ever when it is not.
- **`.agents/AGENTS.md`.** A stealth source past the limit is refused for that target. In an adopted
  project the personal sources are taken in order, and one whose instructions no longer fit beside
  the earlier ones is refused by name while the others render.
- **Beside files Loadout did not write.** They share the budget, and a render does not read them. So
  when the source writes Antigravity instructions or `module-config`, `sync` and `check` end with a
  note if the global files on the machine exceed a limit. The note also covers `~/.gemini/AGENTS.md`
  and `~/.gemini/GEMINI.md`, which are never refused: Gemini CLI reads the second one too.
- **Which rules count.** Only a `.md` directly in `rules/` that Antigravity always loads. The common
  ways to write `trigger` are read. A rule in rarer YAML, such as an anchor, is not refused, but the
  note counts it and says so. An instruction target whose destination Antigravity never loads, for its
  folder or its extension, is written as named and gets a note.

The extra files are ordinary outputs: the guard protects a file already there, and a source that
shrinks has them retired. See [ADR 0068](../decisions/0068-long-antigravity-instructions-are-split-at-fragments.md).

## Inheritance boundaries

`extends` accepts one parent profile and chains within the same source root. A parent names a
sibling file: empty names, dot names and path separators are rejected. Profile symlinks must
resolve within that directory; internal aliases use canonical identities for cycle detection
and dependency protection. Legacy targets
inherit individual fields, just like harness blocks. A `substitute` map is a field value, so a child
map replaces it; remove one inherited map member through a TOML key path when needed. Removing a
whole target before redeclaring it expresses whole-target replacement.

After profiles are resolved, `[all]` supplies defaults to declared harnesses. Removing a harness's
own field exposes that shared default. Existing `false` slice values disable automatic slices.
There is no kit or project `extends`: verified in `kit_catalog.py:_load_catalog` and
`project.py:load_project_config`, whose accepted key sets reject it. Catalogs reuse selected parts.
`emit.py:render_all` renders global and project scopes separately and rejects output collisions.

A profile extends another and states only what differs, so profiles share content inputs:

```toml
# autonomous.toml
extends = "default"

[claude]
settings = ["claude", "claude-autonomous"]
```

The profile composes the ordinary settings fragment with one autonomous overlay; the shared
content exists once.

## Ownership and lifecycle

Fragments composed into one slice share its ownership of the keys it writes into a shared
document. A fragment dropping a key does not end that claim at once: the record of owned keys
beside the fragment (`<name>.owned`, see [codex.md](../reference/codex.md)) keeps it owned for the sync that
strips it, so the removal reaches the deployed document without touching the harness's own keys.

Skill and module selection changes the generated item set. The override operator does not
introduce orphan removal of its own: `sync` retires what it no longer renders from the written
record ([0022](../decisions/0022-sync-retires-what-it-no-longer-renders.md)).

Bundled-skill commands use the same declared skill winner as rendering. Uninstall removes the
owned copy and its `loadout` override entry together, preserving other overrides and the manifest's
comments and mode. The earlier skill becomes active and sync deploys it. Inherited source lists
are changed in their declaring manifest, so every profile inheriting that list sees the removal.

Source protection includes every inherited machine manifest used to resolve a linked kit.

See [kits](kits.md) and
[ADR 0020](../decisions/0020-composition-uses-explicit-operators.md).
