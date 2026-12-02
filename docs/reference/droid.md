# Factory Droid

Factory Droid is a supported Loadout harness under the name `droid`. This page records the
portable mappings implemented against Droid 0.218.2 and Factory's configuration
documentation.

## Destinations

The global root is `${FACTORY_HOME_OVERRIDE:-~}/.factory`. `FACTORY_HOME_OVERRIDE` denotes the
home beneath which Droid keeps `.factory`; Loadout appends that directory name. Project files
live under `.factory/`, except that project instructions share the repository-root `AGENTS.md`
with Codex, OpenCode, and Pi.

| slice | global | project |
|---|---|---|
| settings and shell permissions | `.factory/settings.json` | `.factory/settings.json` |
| instructions | `.factory/AGENTS.md` | `AGENTS.md` |
| hooks | `.factory/hooks.json` | `.factory/hooks.json` |
| MCP server definitions | `.factory/mcp.json` | `.factory/mcp.json` |
| plugin declarations | `.factory/settings.json` | `.factory/settings.json` |
| skills | `.factory/skills/` | `.factory/skills/` |
| agents (custom droids) | `.factory/droids/` | `.factory/droids/` |
| module config | authored path beneath `.factory/` | not in the project preset |

Slash commands and output styles are not Loadout slices.

## Shell permissions

Loadout owns three top-level settings keys and preserves every other setting:

| Loadout decision | Droid setting |
|---|---|
| `allow` | `commandAllowlist` |
| `ask` | `commandDenylist` |
| `deny` | `commandBlocklist` |

The three keys are top-level in the file. Reading the 0.218.2 bundle alone suggests otherwise —
its settings class initialises as `settings = {general: {…}}` and reads
`this.settings.general?.commandAllowlist` — but `general` is the in-memory model, not the file:
a live Droid-written `~/.factory/settings.json` (checked 2026-09-14) carries `commandAllowlist`,
`commandBlocklist`, `sessionDefaultSettings`, `hooks` and `completionSound` all flat, and the
binary reads every one of those through `general?.`. Do not "correct" these keys into a `general`
block on the strength of the bundle.

The model pickers save into `sessionDefaultSettings`. In the 1.21.1 binary, read in a container for
brief B-32, `/model` writes `sessionDefaultSettings.model` and `reasoningEffort` through its
`buildPatch`, and the spec-mode picker writes `specModeModel` and `specModeReasoningEffort` beside
them; the autonomy level lives in the same table. These four are Droid's `MODEL_KEYS`, which
`[sync] model_changes` answers (ADR 0060); the autonomy level is not one of them.

The mapping follows Droid's own descriptions of the three lists and is not interchangeable:
`commandDenylist` entries "always require confirmation" and a denied command "can still be run
if you explicitly approve it", which is `ask`; `commandBlocklist` entries "can **never** run",
with "no prompt and no way to approve them", which is `deny`. Source: Factory's
[settings reference](https://docs.factory.ai/cli/configuration/settings), read 2026-09-14.

That page also states the resolution order — "Commands that appear in both the allowlist and
denylist default to the denylist behavior. The blocklist always takes precedence over both." —
so the three lists are most-restrictive-wins and Loadout does not pre-resolve an overlap between
them. It states the catch-all in the same paragraph: "Any command that is in none of the lists
falls back to the autonomy level you selected for the session." `[shell] default` is therefore
reported rather than translated, because there is no key to write it to.

### How an entry matches, and what that costs a glob

Verified against the 0.218.2 bundle (`Qgf`), which compiles each list entry to a RegExp:

    let H = T.map((_) => _.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")),
        A = R.anchored ? "^" : "(^|[\\s;&|(`]+)",
        n = (_) => _.includes("/") ? "([\\s;&|)`/]+|$)" : "([\\s;&|)`]+|$)";

Two consequences, and the whole glob story follows from them.

**Metacharacters are literal.** Every regex metacharacter, `*` included, is escaped before the
pattern is built, so a `*` in an entry matches an asterisk. Droid's own shipped denylist relies
on this: it carries `rm -rf /` and `rm -rf /*` as separate entries, because those are two
different commands a person types, not a command and a pattern for it.

**Matching is by whole-word run, not exact string and not anchored prefix.** The entry is wrapped
in a leading `(^|[\s;&|(` ]+)` and a trailing `([\s;&|)` ]+|$)`, so it matches a token run
anywhere in the command line, bounded by whitespace, a separator, or the end. `ls` matches
`ls -la` and not `lsof` — Droid's own builtin rule for it records exactly that, with
`tests: {match: ["ls", "ls -la"], noMatch: ["lsof", "LS"]}`. `rm -rf` matches `rm -rf /foo`, and
also `x && rm -rf /foo`.

The same wrapping is why Droid has **no exact match**: an entry always matches with arguments
after it. An exact source entry (`=git status`) is therefore omitted from `commandAllowlist` and
`commandDenylist`, and written bare into `commandBlocklist`, where matching more is the safe
direction. `loadout sync` reports each.

So Droid needs **less** than the harnesses whose matcher is a prefix: OpenCode is emitted as both
`pwd` and `pwd *`, while Droid carries the bare entry alone and still catches it after `&&`.

A portable trailing-`*` glob therefore cannot be represented, and the three lists do not fail the
same way when one is dropped:

| list | a dropped glob means | Loadout |
|---|---|---|
| `allow` | a pre-approval is withheld — fails closed | drops it, reports |
| `ask` | the command falls through to the session autonomy level | drops it, reports |
| `deny` | the block ceases to exist, with no fallback | **refuses to render** |

`deny` maps to `commandBlocklist`, the list with "no prompt and no way to approve", so a silently
dropped entry leaves the rendered policy wider than the source asked for. `render_droid` raises
instead, and names the rewrite: drop the trailing `*` and write the bare prefix. `rm -rf` covers
on Droid what `rm -rf *` was meant to, and every other harness already reads a bare entry as
"this command with any arguments".

Droid's command lists carry shell policy only. The `mcp-permissions` slice has no Droid
destination — verified negative against the settings reference (read 2026-09-14), whose only
MCP-approval keys (`mcpPolicy`, `mcpAutonomyOverrides`, `mcpAutonomyUrlOverrides`) are all
marked **Enterprise**. The mechanism therefore exists, but only in the org-managed tier Loadout
does not write, not in the personal `settings.json` this page covers.

`trustedFolders` is different from an authored setting: Droid writes trust timestamps there at
runtime. The global preset preserves that key from the live destination and refuses it in a
settings fragment, so a sync cannot turn machine-local trust history into versioned source.

## Hooks

Hooks use Droid's declarative document without an adapter. A standalone `hooks.json` is keyed
by event name at the top level, with no `hooks` key: Droid reads a `hooks` key only in
`settings.json`. Factory's hooks reference says "Standalone `hooks.json` files are keyed directly
by event name" (fetched 2026-10-31), and `droid exec` 0.251.0 ran a top-level `Stop` hook in
`hooks.json` and not the same hook under `hooks`. Loadout writes the whole file at both scopes, so
an event Droid saves there itself is drift.

Init adopts a `hooks.json` keyed by event. Events under a `hooks` key in it never ran, so init
reports them and does not adopt them. When there is no `hooks.json`, Droid reads the `hooks` key
in `settings.json` instead ("If `hooks.json` is absent, Droid also reads hook declarations from
the `hooks` key in the matching `settings.json`"). Init moves those into the hooks slice, because
the `hooks.json` that slice writes would otherwise switch them off without a word. Beside a
`hooks.json` they never ran, so init reports them and leaves them in the settings fragment.

Droid also still loads the legacy `.factory/hooks/hooks.json`, and moves it to
`.factory/hooks.json` the next time it saves hooks. Global init adopts it as module
configuration, copied as it is; project init keeps it in place and names it in the preview.

The documented event set used for notices is `PreToolUse`, `PostToolUse`, `UserPromptSubmit`, `Notification`,
`Stop`, `SubagentStop`, `PreCompact`, `SessionStart`, and `SessionEnd`.

Commands may use Droid's `FACTORY_` and `DROID_` environment-variable namespaces. A hook
fragment containing another harness's project variable is refused instead of producing a
command that resolves incorrectly.

## MCP servers

`.factory/mcp.json` has the Claude-compatible `{ "mcpServers": ... }` shape;
`render_droid_servers` wraps the same entries `render_claude_servers` builds. Stdio entries carry
`"type": "stdio"`, `command`, `args`, and `env`, and `args` and `env` are always written, empty
when the source sets none. HTTP entries carry `"type": "http"`, `url`, and `headers` when there are any: an
`Authorization: Bearer ${ENV_VAR}` header for the source's `auth_env_var`, then the source's
literal `headers`. Loadout writes the variable reference, never its secret value. Three servers,
rendered:

```json
{
  "mcpServers": {
    "svc": {
      "type": "http",
      "url": "https://svc.example/mcp",
      "headers": {
        "Authorization": "Bearer ${SVC_TOKEN}",
        "X-Team": "core"
      }
    },
    "tools": {
      "type": "stdio",
      "command": "tools-mcp",
      "args": [
        "--stdio"
      ],
      "env": {
        "TOOLS_MODE": "fixture"
      }
    },
    "bare": {
      "type": "stdio",
      "command": "bare-mcp",
      "args": [],
      "env": {}
    }
  }
}
```

## Plugins

Droid addresses plugins as `<name>@<marketplace>`. The portable plugins fragment contributes
both `enabledPlugins` and `extraKnownMarketplaces` to `settings.json`; settings and permission
keys beside them remain intact. A reference with `"enabled": false` renders `false`. Removing a
portable plugin reference removes its entry on the next render.

## Custom droids

A source agent becomes `<name>.md` in Droid's droids folder, written byte for byte in the form
Droid itself writes, so Droid has nothing to change in it. Observed on Droid 1.2.0 by lo-qa,
2026-11-03:

- Creating a droid in `/droids` rewrote every other droid in that folder whose bytes differed
  from Droid's own form. Of 188 droids placed there, the 94 in loadout's earlier form were all
  rewritten and the 94 in its current form were all left byte for byte as they were.
- Editing a droid's model or tools, and deleting a droid, wrote only that droid's file, at personal
  and project scope alike.
- A droid rewritten this way came back with its description unquoted, without the blank line
  after the frontmatter and without its final newline, and `check` then reported it as
  `hand-edited` (QA E-1). That is the reason for the form.

Droid's form, as those files show it:
- The frontmatter holds, in this order and only when set, `name`, `description`, `model`,
  `reasoningEffort`, `tools`, `mcpServers` and `version`.
- Each value is plain unless YAML would read it as something else or misparse it; then it is
  double-quoted, with YAML's escapes.
- Text over several lines is a `|` block.
- `tools` is one comma-separated string, and `mcpServers` a block list.
- The body follows the closing `---` with no blank line and no final newline, trimmed at both ends.

This is js-yaml 4's `dump` with line folding off and double quotes, the library and version Droid
ships. `droid_form.py` ports its choice of style and escapes for these values.

Two fixtures in `tests/fixtures/droid_form/` pin it:
- `golden.json` is js-yaml 4.3.2's own output for 94 cases, made by `capture_golden.mjs`.
- `captured-droid-1.2.0.json` holds the bytes Droid 1.2.0 itself left for those cases, once in
  loadout's current form and once in its earlier form.

The tests check that loadout renders each case to the bytes Droid wrote, that those bytes read
back to the same fields, and that Droid left the current form unchanged.

The earlier form also wrote `name` and `model` unquoted. A `model: 1.5`, which YAML reads as a
number, left Droid with only the droid's name. A `model: custom: model`, which is not valid YAML,
was recovered by Droid with its description and model. Both are quoted now.

To recheck a new Droid version, run the capture set through it, black-box:
1. `python3 tests/fixtures/droid_form/recapture.py write <folder>` writes the 188 droids into an
   empty droids folder that Droid reads, on a machine you can spare.
2. Create one droid in `/droids` in that same location.
3. `python3 tests/fixtures/droid_form/recapture.py compare <folder>` names every file Droid left
   differently from 1.2.0.

A source agent's `droid:` block may set only `tools`, `mcpServers` and `version`. Any other key is
refused, naming the agent and the key, because Droid writes back only the seven keys above.
`createdAt` and `updatedAt` are refused too: Droid reads them but never writes them back.
`reasoningEffort` comes from `effort`. An empty `tools` or `version` is refused, since Droid does
not write an empty value back. A value over several lines is refused if it holds a blank line or a
line of only spaces, or starts with a space: Droid writes such a value as a block loadout cannot
read back. `init`, adopting a droid file, leaves keys outside the seven behind with a note:
`<file>: <key> is ignored by Droid and was not carried`.

Droid 1.1.0 also deletes any `.md` in a droids folder that is not a droid it lists; this was not
re-observed on 1.2.0. Loadout writes nothing else there: one file per source agent, named after
it.

## Mission droids

Droid writes two droids of its own into `${FACTORY_HOME_OVERRIDE:-~}/.factory/droids/`,
`scrutiny-feature-reviewer.md` and `user-testing-flow-validator.md`, and writes them again after
they are deleted (observed on this machine, 2026-10-22). Verified 2026-10-22 in the installed
0.244.0 binary, which hard-codes the pair as
`new Set(["scrutiny-feature-reviewer","user-testing-flow-validator"])` and ships their
"Used only within missions" text.

Neither `check` nor `init` treats them as the user's: they are not reported as `unmanaged` and
not adopted into the source as agents. The exemption is for those two file names directly in
Droid's droids folder; the same name in another harness's agents folder is the user's
(`HARNESS_RUNTIME_ENTRIES` in `runtime_paths.py`). A source agent of either name is refused with
exit 3 by `sync`, `check` and `init` wherever it would render into Droid's droids folder, such as
a Claude agent `init` would adopt for both harnesses; rename the agent.

## Extraction and migration

Shell permissions, hooks, MCP definitions, and plugin declarations all have inverse
extractors. Unsupported shell globs remain reported rather than guessed. Global and project
migration recognize `.factory`, split co-owned `settings.json` into its native categories, and
verify isolated reconstruction before changing originals.

## Stealth destinations

A [stealth source](../user/guides/stealth.md) writes `.factory/AGENTS.md`, `.factory/mcp.json`,
`.factory/settings.local.json` and `.factory/skills/<name>/`.

`.factory/settings.local.json` is shared with whatever else writes it: the stealth source owns the keys
of its `settings` fragment (except the three command lists) and the entries it writes into
`commandAllowlist`, `commandDenylist` and `commandBlocklist`. Probed 2026-10-31 on Droid 0.251.0
(ran it, binary and docs):

- From an untracked project `.factory/settings.local.json`, `model` applies and wins over the
  project `settings.json`; `commandBlocklist` and `commandDenylist` apply and accumulate with
  the user's and the project's.
- **`hooks` there do not fire**, even with no project `settings.json`, while the user's hook
  fired. A settings fragment with `hooks` therefore has no effect from a stealth source.
- Not established: `commandAllowlist`. In `droid exec` it rescued nothing at any level, the
  project `settings.json` control included, so the probe could not tell the files apart.

`.factory/mcp.json` is written whole. How Droid merges a project `mcp.json` with
`~/.factory/mcp.json` is not established: it was not probed (the 2026-10-31 round covered
`settings.json` and `settings.local.json` only), and Droid 1.1.0's bundled code, read with
`strings`, merges `mcpServers` by name across settings layers without showing which layer the
project's file is. Nothing was run, and 1.1.0 ships no docs folder. A stealth source therefore refuses a
server name the user's file already defines.
