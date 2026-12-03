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
