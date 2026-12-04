# Codex CLI

## Config files

| path | contents |
|---|---|
| `~/.codex/config.toml` | general config, profiles, MCP servers |
| `~/.codex/rules/*.rules` | command execution rules — **a directory, read whole** |

Codex is one of two harnesses that already gives permissions their own file. `loadout`
fully owns `~/.codex/rules/permissions.rules`; nothing hand-maintained lives in it, so it
needs no base document.

`CODEX_HOME` replaces `~/.codex`, taking `rules/` with it. Verified 2026-08-09 against
codex-cli 0.147.0. See
[Relocating the config directory](overview.md#relocating-the-config-directory).

## Resolution

Most-restrictive wins: `forbidden > prompt > allow`. Emission order carries no meaning.

`sandbox_mode = "danger-full-access"` **skips rule enforcement entirely** — no rule in
any `.rules` file is consulted. Anything relying on these rules for safety is void under
that setting.

Codex ships **two mutually exclusive permission schemas** — `default_permissions` /
`[permissions]` versus `sandbox_mode` — documented as non-composing, gated on version
0.138.0. Check which one is in force before debugging a rule that appears to be ignored.

## Pattern shape

The rules file is Starlark-ish, not JSON or TOML:

```
prefix_rule(pattern = ["git", "push"], decision = "forbidden")
```

The entry is split on whitespace into tokens; each token is JSON-quoted. Decisions map
`allow → allow`, `deny → forbidden`, `ask → prompt`.

Codex reads more than that spelling. Its documentation
(<https://developers.openai.com/codex/rules>) spells a rule across lines with comments and
trailing commas, and lists the fields: *"`pattern`**(required)**"*, *"`decision`**(defaults to
`"allow"`)**"*, *"`justification`**(optional)**"* and *"`match` and `not_match`**(defaults to
`[]`)**"*. A pattern element may be *"A union of literals (for example, `["view", "list"]`)"*.
The 0.162.1 binary shows these names exist, not that they are the whole set: `pattern`, `match`,
`not_match` and `justification` sit next to `prefix_rule` in the execpolicy parser's strings, but
that blob is linker-deduplicated rather than a parameter list, and `decision` is absent from it
(see [The catch-all default](overview.md#the-catch-all-default)). The decision words `allow`,
`prompt` and `forbidden` appear together in its strings. Measured with `codex execpolicy check` on
0.162.1: the compact, single-quoted, multi-line and union forms load with the verdicts adoption
reads, a rule with no `decision` is an allow, and a rule with an unknown `when` parameter fails to
parse. When you approve a command in the TUI, Codex appends `prefix_rule(pattern=[...],
decision="allow")`, with no spaces, to `~/.codex/rules/default.rules`.
How adoption reads each form is in
[extraction](../tech/extraction.md#a-hand-written-codex-rules-file).

**No exact match either.** A `prefix_rule` matches its tokens as a prefix of argv, and the
policy language has no other command rule — verified negative: the execpolicy builtins in the
0.159.2 binary are `prefix_rule`, `network_rule` and `host_executable`, located from the
`codex_execpolicy::parser::POLICY_BUILTINS_STATICS` string table. So an exact source entry
(`=git status`) is omitted from `allow` and `ask` and written as its prefix in `deny`, and
`loadout sync` reports each. Both scopes behave the same way.

**No globs or wildcards** — the docs are explicit that patterns are "literal strings or
unions of literals". Entries ending in `*` are skipped and listed in a trailing comment
block; they fall through to Codex's normal approval prompt, which is fail-closed.

## Matching is positional, and that is the wrapper-bypass

Codex prefix-matches token by token from argv position 0. It normalises exactly one
level — its own `/bin/zsh -lc` wrapper — but a nested explicit wrapper is not normalised.
The matcher then sees `["bash","-lc","touch forbidden"]`, which never matches a deny on
`["touch","forbidden"]`.

**Verified 2026-08-01:** `prefix_rule(pattern = ["env"], decision = "allow")` in the live
config made all 42 deny rules bypassable. `env touch forbidden` created the file. Removed
from `[shell] allow` the same day.

`find` (bare, and `-exec`), `git rebase` (`-x`) and `docker exec cc-workbench` remain in
the allowlist in the same class. See [overview](overview.md#the-wrapper-command-bypass).

## What loadout emits

| output | ownership |
|---|---|
| `~/.codex/rules/permissions.rules` | fully owned, text; written only when it holds a rule |
| `~/.codex/config.toml` | **declared keys only** — see below |
| `~/.codex/AGENTS.md`, `~/.codex/hooks.json`, `~/.codex/skills/` | fully owned |
| `~/.codex/agents/` | one TOML file per source agent, its body as `developer_instructions`; `.codex/agents/` in a project |

MCP decisions map `allow → approve`, `ask → prompt`, `deny → deny`.

### config.toml is co-owned

loadout cannot rewrite `config.toml` from a source: it carries `[projects."…"]` tables Codex
writes as projects are opened, a block another tool may manage, comments and a multi-line
`developer_instructions`. None of that could live in the repo, so there is no base document
for it.

Instead loadout **declares the keys it owns**, strips exactly those with line-wise text
surgery — never a parse-and-reserialise, which would discard the comments — and writes current
values back. Everything else is passed through untouched. See
[0017](../decisions/0017-ownership-may-be-declared-instead-of-derived.md).

| slice | owns | source |
|---|---|---|
| `mcp` | `mcp_servers` | `permissions.toml` (approval policy) + `mcp.toml` (definitions) |
| `plugins` | `plugins`, `marketplaces` | the `plugins` slice |
| `defaults` | leaf paths in the fragment, plus `$remove` paths | `loadout/defaults/<name>.json` |

`mcp` renders both halves from **one** renderer. Codex keys a server's definition and its
approval policy off the same `[mcp_servers.<name>]` table, so two slices writing it would
declare that table twice and Codex would refuse to parse its own config.

`defaults` is **opt-in** — it strips every key it manages, so a machine that never asked for it
never has its hand-maintained settings touched. Its key names are the user's, not a set loadout
could enumerate, so ownership there is *derived* and cannot express a removal on its own. It
therefore keeps an owned-key record beside its fragment (`loadout/defaults/<name>.owned`); the
union of that record and the fragment's current keys is what gets stripped, which is what makes
deleting a key remove it from `config.toml` rather than stranding it there forever.

`init` adopts every top-level key of an existing `config.toml` that no other slice owns into
`defaults/codex.json`, apart from `projects` and `trust`, which Codex writes for itself, and
declares `defaults = ["codex"]`. A `[codex] settings` fragment is refused: no Codex renderer
reads one, so it would render nothing.

### Nested defaults

A defaults fragment can contain nested JSON objects:

```json
{"skills": {"max_context_tokens": 10000}}
```

This owns `skills.max_context_tokens`, recorded with that exact path in `codex.owned`, and
renders a `max_context_tokens` assignment under `[skills]`. Other settings in that table,
including `[[skills.config]]` per-skill overrides, remain untouched. Removing the leaf from
the fragment removes its assignment on the next sync; the parent table and foreign fields
remain. An empty object declares no ownership. Arrays, including arrays of tables, own one
whole field; individual array elements cannot be managed independently.

Codex documents this budget as applying to the initial available-skills catalog. Its default
is 2% of the model context window, and explicit overrides are capped at 10,000 tokens.
See the [official configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference).

Ownership records and `$remove` entries use TOML key-path syntax. Dots separate nested keys;
quote a component containing a literal dot. In the JSON fragment itself, use nested objects:
`{"skills.max_context_tokens": 10000}` would instead manage a literal top-level key named
`skills.max_context_tokens`. New records carry `# loadout-owned-format: 2`; unversioned
records are read as literal top-level names and rewritten in the new format on sync. An old
record naming `skills.config` therefore cannot delete foreign `[[skills.config]]` overrides.
Unknown or invalid format markers are refused before destination writes. Fields reserved by
another slice cannot also be managed through defaults.

Surgery scans complete assignments once and recognizes only physical TOML line endings;
Unicode separators inside comments remain comment text. Quoted/dotted keys, multiline strings
and arrays are recognized without reserializing foreign content. File-backed sync and check
preserve foreign CRLF bytes. New array tables use the same spacing as later replacements, so
the first sync is immediately clean under check. If the existing parent is an inline table or scalar, leaf
editing is refused: expand that parent into a regular TOML table before retrying. Managing
a child inside an array-table element is likewise refused. Invalid TOML is rejected before
writing anything.

## Project config.toml applies only in a trusted project

A project `.codex/config.toml` is read by Codex only when the project is trusted, and it is a
subset of the global schema: Codex warns **"Ignored unsupported project-local config keys in
`<path>`. If you want these settings to apply, manually set them in your user-level config.toml."**
for the keys on its project-local denylist. Probed 2026-10-30 on Codex 0.165.0 (`codex exec`
and `codex mcp list` in a scratch `CODEX_HOME`, source read at `rust-v0.165.0`):

- **`mcp_servers` and `developer_instructions` in an untracked `.codex/config.toml` apply**, in a
  trusted project. Neither is on the denylist (`PROJECT_LOCAL_CONFIG_DENYLIST` in
  `codex-rs/config/src/loader/mod.rs`: `openai_base_url`, `chatgpt_base_url`,
  `apps_mcp_product_sku`, `responses_api_metadata`, `model_provider`, `model_providers`, `notify`,
  `profile`, `profiles`, two `experimental_realtime_*` URLs and `otel`). In an untrusted project the
  whole project layer is ignored, with no warning.
- **`mcp_servers` deep-merges per field.** A project server with a new name is added; a project
  server that reuses a user server's name overrides only the fields it sets and inherits the rest
  (`command`, `args`, other `env` keys). Arrays are replaced whole. A project
  `developer_instructions` replaces the user-level one, since it is a scalar.
## Stealth destinations

A [stealth source](../user/guides/stealth.md) writes `.codex/config.toml`, `.codex/rules/<name>.rules`
and `.agents/skills/<name>/` into a repository, none of them tracked.

**`.codex/config.toml`.** Probed 2026-10-30 on Codex 0.165.0 (ran it, with source read at
`rust-v0.165.0`): in a *trusted* project an untracked `.codex/config.toml` applies both
`developer_instructions` and `mcp_servers`. Neither is on the project-local denylist
(`PROJECT_LOCAL_CONFIG_DENYLIST`, listed [above](#project-configtoml-applies-only-in-a-trusted-project)).
A project `developer_instructions` **replaces** the user-level one, so the stealth source's displaces
yours in that repository, and `check` says so when `~/.codex/config.toml` sets one. `mcp_servers`
merges per server and per field, so a stealth source refuses a server name the user's
`~/.codex/config.toml` already defines. In an untrusted project, or one with no trust entry, the
whole project layer is ignored and Codex prints no warning; `check` notes it with the
`[projects."<path>"] trust_level = "trusted"` entry to add, and counts a trusted ancestor.

**`.codex/rules/<name>.rules`.** Probed 2026-10-31 on Codex 0.165.0 (ran it, source read at
`rust-v0.165.0`): in a trusted project Codex reads the project's `.codex/rules/` folder whole,
every regular file ending in `.rules`, sorted by path, tracked or not. An untracked
`<name>.rules` applies beside the team's `team.rules` and the user's `$CODEX_HOME/rules/`. A
parse error in a rules file aborts `codex exec`, so loadout checks a rules document with the
extraction parser before it writes it, and writes the file only when it holds a `prefix_rule(`.
The file is named for the stealth source's registered name, which is why the name is restricted to
`[a-z0-9][a-z0-9-]*`.

**MCP approvals.** An approval for a server the stealth source does not define is not written, with a
note: a `[mcp_servers.<name>]` table in the project would merge into the user's server of that
name.
