# What loadout is for, and the scope model

## The problem

Five AI coding harnesses each want the same information — which commands may run, what the
agent should know about a project — in five different formats, with different matchers
and file layouts. Maintaining that by hand means five copies drifting apart.
Maintaining it with five ad-hoc scripts means the same, plus the scripts drift from each
other too: the system loadout replaced had two independent copies of its render logic, and
they diverged into a real defect.

loadout renders one source into every harness's format, and refuses to commit when a
generated file has drifted from its source.

## Who runs it

Whoever works in a repo that has adopted it. **Adoption is per-repo and all-or-nothing** —
either everyone touching a repo uses loadout, or nobody does. There is no supported
arrangement where one person regenerates while another hand-edits the same repo's
instructions.

That single fact settles most of the design. Because a generated file never has to serve
someone who cannot regenerate it, generated files never need to be committed, and shared
content can travel as *source* rather than as output.

## One source of truth

loadout's source is the only place configuration lives. A harness-local copy is never left beside
it: two places holding the same rule is the drift loadout exists to remove. Files of kinds loadout
does not manage, such as Claude's `keybindings.json`, are not affected.

A change made in a harness's own UI or CLI — a Codex "always allow", `claude mcp add`, an
installer adding a hook — is an edge case: changes are meant to go through the bundled `/loadout`
skill. So loadout flags such a change and delegates it, and builds no reconciling machinery. `sync`
refuses an output edited outside loadout, naming the file and its diff, and `check` reports it as
`hand-edited` or `unknown`. A file loadout did not write in a folder a harness reads whole, such as
a new `~/.codex/rules/default.rules`, is reported as `unmanaged`; `sync` warns about it and carries
on. Each message names `/loadout`. Its procedure ports the change into the right source, deletes an
`unmanaged` file once its content is there, and runs `sync --force` to replace an edited output
only after showing the user the diff and getting their approval. See
[Files modified outside Loadout](user/troubleshooting.md#files-modified-outside-loadout).

`init` follows the same split. A skill whose copies differ between harnesses, or a project
`CLAUDE.md` that disagrees with `AGENTS.md`, is left in place and reported rather than merged; the
skill merges it. Codex's `default.rules` is adopted and then deleted.

Absorbing a change automatically is allowed only where it is trivial and works the same for every
harness. No such case exists today.

## Two scopes

`init` adopts only slices whose destinations Loadout knows. Project commands and other
harness-specific trees are left in place. A project uses `loadout/config.toml`; a global
source uses `<selected-directory>/loadout/loadout.toml`, and machine registration points at that
manifest. Private source stays local and is absent from public clones. See
[migration](reference/migration.md) and the [executed corpus](tests/init-corpus/README.md).

### Global scope — shipped

Machine-wide configuration: the rules and instructions that apply to every project. The source
lives in one repo (`~/ac`); generated files are written straight to each harness's home
directory.

**A machine config says where that source is.** `$XDG_CONFIG_HOME/loadout/config.toml`, or
`~/.config/loadout/config.toml`, names the directory holding the global `loadout.toml` and
optionally the profile this machine runs and the default harnesses for fresh project init.
`loadout sync --global` and `loadout check --global` read it; `loadout init global` writes it
with the resolved harness list. Absent means "no global scope on this machine", which is a
legitimate state, not an error — see
[0010](decisions/0010-a-machine-config-locates-the-global-source.md) and
[0021](decisions/0021-global-init-records-project-harness-defaults.md).

**Only the registered source renders global scope.** Global destinations are anywhere under the
home directory, so registration is the trust decision: a `loadout.toml` in any other folder — a
cloned repository, or one a pull request adds to a project — is refused before anything is read or
written, and the project beside it with it. A missing or unreadable machine config registers
nothing. See [0031](decisions/0031-global-scope-renders-only-from-the-registered-source.md).

Everything the global scope owns lives under one directory it wholly owns, the same shape
project scope already uses:

```text
~/ac/loadout.toml              the manifest — sources, targets, destinations
~/ac/loadout/permissions.toml  global rules
~/ac/loadout/instructions/     instruction fragments
~/ac/loadout/settings/         hand-maintained settings fragments, composed by name
~/ac/loadout/skills/           skill trees, one directory each
```

`sync` writes each document to its **destinations** — the real paths harnesses read, declared
per target in the manifest. There is no staging tree and no symlink layer. Three things follow.
Each destination is rendered on its own, so a target co-owning a live config file carries that
file's own foreign keys forward into it. Because the machine config already names the profile,
only one variant of a profiled document is ever generated, so nothing downstream has to choose
between staged alternatives. And a destination is a *template*, not a fixed path: it may read
`${VAR:-fallback}` so it follows a harness whose config directory has been moved, which makes
the resolved path a third axis of "personal" alongside the source and the profile — see
[0011](decisions/0011-a-destination-follows-a-relocated-harness.md).

**Accepted trade-off:** a fresh clone with loadout not yet installed no longer yields working
config. loadout is installed on every machine and `install.sh` is already a step, so this is
cheap; the alternative was keeping a shadow tree in git to serve a case that does not arise.

Whether global outputs stay committed is deliberately still open. Three of the four reasons
this document once gave for committing them do not survive: two are circular — "the check
treats a missing file as drift" and "a missing file is a dangling symlink" describe
consequences of committing, not arguments for it — and the third names a fallback that exists
only because the files are committed.
[0010](decisions/0010-a-machine-config-locates-the-global-source.md) records the correction.
The one real argument is that permissions are enforcing and the output diff shows blast radius
the source diff hides:
removing one entry from a rule list reads as one line changed in the source, and as 42 deny
rules going from bypassable to enforced in the output. A `loadout diff` reporting that before
writing would serve it better than a shadow tree.

### Project scope

Per-repo configuration, layered on top of global. Two sources per artifact type:

| source | committed? | holds |
|---|---|---|
| project | yes | rules and instructions everyone working on this repo gets |
| personal | **no** | your rules for this repo — machine paths, local tools; a registered stealth source that targets the repo, not a file in it ([0058](decisions/0058-a-stealth-source-reaches-adopted-repositories.md)) |

loadout merges the two, in one pass and with one writer per file, and writes **generated outputs that are always gitignored** — twelve
documents across five harnesses (`claude`, `codex`, `droid`, `opencode`, `pi`), plus three for
`cursor` (`.cursor/cli.json`, `.cursor/hooks.json`, `.cursor/mcp.json`) and three for `devin`
(`.devin/config.json`, `.devin/hooks.v1.json`, `.devin/mcp_config.json`), of which `AGENTS.md` is
one file six of them read, plus a skills directory and an agents directory for each of the seven
(Codex, Cursor, Devin, OpenCode and Pi may share `.agents/skills`, below).
Claude's fourth non-skill file is
`.mcp.json`, the document its `mcp` slice adds at project scope on top of its permission and
instruction outputs — OpenCode's `mcp` key composes into `opencode.json`, an
existing output, so it adds no file of its own; Droid adds `.factory/mcp.json` and Pi
`.pi/mcp.json`; Codex has no project `mcp` destination
(see [reference/servers.md](reference/servers.md)). `.codex/config.toml`, in the system this
replaces, turned out to be a one-byte leftover of the old tooling rather than a real output, so
the port does not reproduce it.

Generated project files are never committed, because the merged output contains personal
content — two people would conflict on every regeneration. Shared content reaches other
people through the committed *source*, which works precisely because adoption is
all-or-nothing.

**loadout merges the tiers itself rather than using each harness's native mechanism.** Three
of the seven do have one — Claude's `CLAUDE.local.md`, Codex's `AGENTS.override.md`, OpenCode's
`instructions` config key — but they are three different shapes, Cursor, Devin, Droid and Pi have no equivalent
represented here, so the merge path
must exist anyway, and the only thing native mechanisms would buy is committed outputs, which
nobody needs given all-or-nothing adoption. Revisit only if that adoption model ever changes.
That model changed for repositories that have not adopted loadout; see [0045](decisions/0045-an-overlay-source-renders-into-repositories-that-have-not-adopted-loadout.md).
In an adopted repository a stealth source is a personal tier of the project's own render; see
[0058](decisions/0058-a-stealth-source-reaches-adopted-repositories.md).

Consequences:

- `loadout init project --harness <name>` (repeatable) adopts the project's existing harness files
  into `loadout/`, writes `config.toml` and `permissions.toml`, and adds every generated output to
  `.gitignore`, untracking the ones it adopted; a harness added later is a `harnesses` edit in
  `loadout/config.toml`, and `sync` extends `.gitignore` the same way, and drops an entry when it
  retires the output the entry names. Sync leaves the index alone, so a newly generated path Git
  still tracks is named with the command that untracks it. A
  committed `.gitignore` rather than `.git/info/exclude`, which is per-clone and silently fails
  to apply on a fresh checkout. A tracked `CLAUDE.md` or `AGENTS.md` is adopted as an
  instruction fragment and generated from then on; copies that disagree across harnesses stay in
  place for `/loadout` to merge. A repo declaring no order generates neither document, which is
  what keeps a permissions-only adopter's hand-written `CLAUDE.md` its own.
- **Per-entry ownership tracking still is not needed, but "loadout is the sole writer of every
  generated file" turned out to be false for four of the outputs.** `opencode.json`,
  `.claude/settings.json`, `.factory/settings.json` and `.devin/config.json` are a harness's own
  multi-purpose config file — the ported system preserved foreign top-level keys in the first two (`$schema` in the
  former; `enabledPlugins`, `sandbox`, `deny` in the latter), Droid's is its settings document
  as well as the home of the permission lists and plugin keys loadout writes, Devin's also holds
  `read_config_from` and plugin governance, and rendering any
  of them from `{}` would silently delete that content. loadout now reads the existing output as
  the renderer's base for those four targets and carries forward any key it does not itself
  generate, an amendment to [0001](decisions/0001-render-never-reads-its-own-output.md) rather
  than ownership tracking: the owned subtree is still regenerated unconditionally on every
  render, so it can never feed back — only foreign keys survive. A project that keeps those keys
  in `loadout/settings/<harness>.json` gets them from that fragment instead of from the file, so
  a fresh clone renders them too. The other fourteen documents are loadout-only and still render
  from a blank document.

**Both scopes now describe a slice the same way.** `SliceOutput` is one type in two tables —
`GLOBAL_PRESET` and `PROJECT_PRESET` — and the tables stay separate because a project path is
relative to the repo while a global one is a machine template resolved through `${VAR:-…}`
([0011](decisions/0011-a-destination-follows-a-relocated-harness.md)). That is the same reason
project scope carries no `[[source]]` list: a path in a committed file is wrong for everyone who
is not its author. So a project entry sets `output` and never `destination`, and a test pins it.

Two consequences worth stating because they look inconsistent side by side:

- **Project instructions are one order for the repo, not one per harness.** Codex, Cursor,
  Devin, Droid, OpenCode and Pi all read a repo-root `AGENTS.md`
  ([reference/config.md](reference/config.md#instructions)),
  so one path would have to hold six orders. With Claude among other harnesses, `CLAUDE.md`
  imports `AGENTS.md` rather than repeating it
  ([0027](decisions/0027-project-claude-md-imports-agents-md.md)).
- **Skills share a source catalog, not necessarily rendered bytes.** `render_skill` takes a
  harness: `::: <harness>` sections are kept or dropped and `:concept[…]` expands per harness.
  Loadout therefore renders each selected harness separately. Codex, Cursor, Devin, OpenCode
  and Pi share `.agents/skills` only when their variants are byte-identical; otherwise their verified
  destinations remain distinct.

  **This is why OpenCode needs `OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1`.** It scans Claude's
  skills directories as well as its own, so writing a per-harness flavour to each makes every
  name exist twice — and OpenCode resolves duplicates by race rather than precedence. Setting
  the variable removes the collision instead of hoping the right copy wins. See
  [reference/opencode.md](reference/opencode.md#required-setup-opencode_disable_claude_code_skills).

  **`check` reports when neither variable is set**, because loadout is then producing output whose
  correctness depends on setup it does not control — which is what the notices surface is for. It
  reads the machine that *renders*, and the machine that runs OpenCode is the same one: generated
  project files are never committed and adoption is all-or-nothing, so everyone working in a repo
  syncs it themselves. CI is the exception, and there it costs one advisory line that cannot move
  an exit code. Writing only `.claude/skills/` instead was considered and rejected: it would hand
  OpenCode content rendered for Claude permanently, which is the failure
  [reference/config.md](reference/config.md#instructions) records from the instructions document,
  and it would make `::: opencode` dead code for the harness it names.

  **Codex reads project `.agents/skills`.** The official skills reference supersedes the earlier
  binary-only negative; the project preset now includes that destination.

**Hooks and plugins at project scope are a `PROJECT_PRESET` entry away, not a project.**
`compose_permission_document` is scope-agnostic — it takes a contributor list and knows nothing
about which scope built it — so a value renderer or a generated adapter works there the moment a
preset entry names one. Droid has those entries: `loadout/hooks.json` renders to
`.factory/hooks.json`, and `loadout/plugins.json` to the plugin keys of `.factory/settings.json`.
Cursor and Devin have a hooks entry too, rendering to `.cursor/hooks.json` and
`.devin/hooks.v1.json`. For the other four they are deliberately not built: nothing asks for them yet, and a slice
nobody uses is one nobody notices breaking.

**Project scope has no profiles**, and that is a decision rather than an omission:
`render_project` takes no profile argument. A profile selects among machine-wide variants of one
person's setup; a repo's configuration is the same for everyone who checks it out, and a stealth
source that targets the repository is what carves a personal exception out of it.

## Who a change is for

Where a change goes depends on three things: what it changes, who it is for, and what the
repository already has.

**Who it is for:**

- **Shared:** committed, so everyone working in the repository gets it.
- **This checkout:** personal, for one clone only. Example: two clones run tests side by side, so
  each names a different simulator.
- **Every checkout:** personal, for all your clones of a project. Example: the instructions and
  skill for testing in a macOS VM, wanted in every clone of five open-source repositories.

**What the repository has:**

- **Hand-written:** the team commits harness files itself, such as `AGENTS.md`, `CLAUDE.md` or
  `.claude/settings.json`.
- **Loadout:** the team committed `loadout/config.toml`, and every generated file is ignored.
- **None:** no AI configuration is committed.

### The mechanism in each cell

Every personal change is a stealth source. What differs is who writes it: in a repository that has
not adopted loadout the stealth source writes its own files, and in a loadout repository the
project's sync renders it as a personal tier
([0058](decisions/0058-a-stealth-source-reaches-adopted-repositories.md)).

| Who it is for | Hand-written | Loadout | None |
| --- | --- | --- | --- |
| Shared | Outside loadout: edit the team's files. `loadout init project` adopts them, which makes it a loadout repository | The committed `loadout/` source | `loadout init project`, which makes it a loadout repository |
| This checkout | A stealth source whose target is this clone | A stealth source whose target is this clone, rendered by the project's sync | A stealth source whose target is this clone |
| Every checkout | A stealth source whose pattern matches every clone, such as `~/wrksp/juggler/*` | As for hand-written, rendered by the project's sync | As for hand-written |

### What each cell can carry

Shared changes are listed for a loadout repository only, since the other two kinds share through
adoption. ✓ means all six harnesses, a list names the only harnesses, ✗ means there is no route,
and – means the case does not arise.

| What | Shared | Checkout, hand-written | Checkout, loadout² | Checkout, none | Every, hand-written | Every, loadout² | Every, none |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Instructions | ✓ | ✓¹ | ✓ | ✓ | ✓¹ | ✓ | ✓ |
| Add a skill | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Replace a team skill | – | ✗³ | ✓ | – | ✗³ | ✓ | – |
| Subagents | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| MCP servers | all but Codex | ✓¹ | ✓ | ✓ | ✓¹ | ✓ | ✓ |
| Permissions | ✓ | ✓¹ | ✓ | ✓ | ✓¹ | ✓ | ✓ |
| Hooks | Cursor, Droid | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| Plugins | Droid | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| Other settings, such as the model | Claude, Droid, OpenCode | Claude, Droid | Claude, Droid | Claude, Droid | Claude, Droid | Claude, Droid | Claude, Droid |
| Module config | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |

1. Except where the team tracks the file that harness reads; see the next table.
2. For the harnesses both the project and the stealth source declare, and only when
   `loadout/config.toml` is at the repository's top. Personal instructions go to the files the
   team does not write, never `AGENTS.md` or `CLAUDE.md`; a Codex server goes to
   `.codex/config.toml`, which project scope does not write, so Codex has a personal server route
   where it has no shared one.
3. The team's skill folder is tracked, and a stealth source never writes a tracked path.

Module config renders at global scope only. A stealth source refuses subagents, hooks, plugins
and module config; see [allowed slices](user/reference/configuration.md#allowed-slices).

### Beside a team's hand-written files

A stealth source writes a personal file next to the team's wherever the harness reads one. ✗
marks where the harness reads only the file the team tracks, so a personal change has nowhere
to go. Each ✗ applies only while the team tracks that file. A loadout repository has none of
these limits: the team's files there are generated and ignored, and the personal tier merges
into them.

| Harness | Instructions | MCP servers | Permissions |
| --- | --- | --- | --- |
| Claude | `CLAUDE.local.md` | `~/.claude.json`, under the project's key | `.claude/settings.local.json` |
| Codex | `developer_instructions` in `.codex/config.toml`⁴ | `.codex/config.toml`⁴ | `.codex/rules/<name>.rules` |
| Cursor | `.cursor/rules/<name>.mdc` | ✗ `.cursor/mcp.json` | ✗ `.cursor/cli.json` |
| Droid | `.factory/AGENTS.md` | ✗ `.factory/mcp.json` | `.factory/settings.local.json` |
| OpenCode | ✗ `opencode.json`⁵ | ✗ `opencode.json`⁵ | ✗ `opencode.json`⁵ |
| Pi | `.pi/APPEND_SYSTEM.md`⁶ | ✗ `.pi/mcp.json` | ✗ `.pi/extensions/pi-permission-system/config.json` |

4. Read only in a trusted project. A project `developer_instructions` replaces the user-level one
   ([codex.md](reference/codex.md)).
5. OpenCode also reads `.opencode/opencode.json` and merges it with the root file
   ([opencode.md](reference/opencode.md)). Whether a personal copy there serves when the team
   tracks the root file has not been tested.
6. Read only in a trusted project, and it displaces the user-level file
   ([pi.md](reference/pi.md)). Pi 1.5.2 reads it only from `.pi/` in the folder Pi starts in, so a
   session started in a subfolder misses it.

### Gaps

- **This checkout and every checkout combine only in a loadout repository, and cannot override
  each other there.** In a loadout repository several stealth sources compose in alphabetical
  order of their names: rules merge strictest-wins and instructions join, but on a server, skill
  or settings key both set, the first name wins and the other is refused. So a per-clone source
  cannot replace a project-wide source's server or setting unless its name sorts first. In the
  other two kinds a second stealth source on the same repository is refused for every whole file
  the first one writes (`claimed`, exit 3), `CLAUDE.local.md` among them.
- **Subagents, hooks, plugins and module config have no personal route** in any repository.
- **Any named item can be limited to some harnesses**, at every scope that has it:
  `harnesses = [...]` on `[skills.<name>]`, `[servers.<name>]`, `[agents.<name>]` (global and
  project; a stealth source renders no subagents) and `[kit.<name>]` (project and stealth). A
  withheld server takes its allow rules with it; deny and ask rules stay. Individual permission
  rules take no `harnesses`. See
  [harness limits](user/reference/configuration.md#harness-limits).
- **Replacing a team skill works only in a loadout repository.** Beside hand-written files the
  team's folder is tracked.
- **Where the team tracks the harness's only project file**, a personal change for that harness
  has nowhere to go: the ✗ cells above. This is a limit of the harness, not of loadout.
- **Codex has no shared project MCP route.** Project scope writes no `.codex/config.toml`; see
  [servers.md](reference/servers.md#codex-project-config-applies-in-a-trusted-project).
- **Every checkout means every path the pattern matches.** A clone outside the pattern gets nothing
  until the pattern is widened.
- **`loadout/settings/local/` is still a second personal mechanism in a loadout repository**
  ([0030](decisions/0030-adoption-rulings-recorded.md)); whether it moves to a stealth source is
  open.

## Still open

- Antigravity, if it matures. `agy` was dropped as a target — its generated permissions file is
  ignored in headless mode, it has no global skills mechanism and no config-directory variable,
  and its plugin enablement was never established. `docs/reference/antigravity.md` keeps the
  findings and [0012](decisions/0012-antigravity-is-dropped-until-it-matures.md) lists what has
  to become true to re-add it.
- Per-project-type kits — **done.** A kit carries four artifact types — permissions,
  instructions, skills, MCP — and each plugged into the same resolution as it shipped, which is
  what "a dimension rather than a milestone" meant. A project lists `kits = ["web"]`, the
  name resolves against a vendored copy and then the global source's sources, and the result
  merges as the lowest tier. `aiconf`, the shell-and-skill mechanism this replaced, was retired
  from `~/ac` on 2026-08-31 (`a4e1228`), closing
  [0007](decisions/0007-loadout-owns-all-agent-configuration.md)'s consequence that it would
  disappear rather than shrink. See
  [reference/kits.md](reference/kits.md) and
  [0014](decisions/0014-a-vendored-template-is-source-not-output.md).
- MCP **server definitions shipped** on 2026-08-24 — `mcp` now renders `<source>/mcp.toml` to
  eight of the ten harness/scope destinations, all but Codex's and Pi's project scope; see
  [reference/servers.md](reference/servers.md).
  **`~/ac` cut over on 2026-08-29** (`48126e0`): the source is `loadout/mcp.toml`, `preserve =
  ["mcp"]` is gone from the manifest, and `mcp/servers.toml` and `mcp/sync.py` are deleted. Not to
  be confused with the
  `mcp-permissions` slice, which renders tool-approval *policy* from `permissions.toml` and is
  complete on the four harnesses that have a destination for it; Droid has none
  ([reference/droid.md](reference/droid.md#shell-permissions)) — the two shared a word before
  the rename and produced one wrong
  gap analysis from it. See [reference/config.md](reference/config.md#mcp--retracted-as-a-gap-and-built).
- Skills **shipped** on 2026-08-15 — `skills/sync.py` is deleted and loadout renders all 50 to
  every harness, so this bullet no longer names it.
- Build-time ceilings (`neverallow`) for the wrapper-command bypass described in
  [0005](decisions/0005-a-deny-cannot-carry-exceptions.md). The unresolved part is that a
  ceiling has to reason about command *shape* — "does this command take another command as
  an argument" — rather than string prefixes.

  A weaker version of the same idea already ran in `~/ac`: `aiperm`'s
  `prevent_global_weakening` refused a project rule that would undo a global deny. That tool
  was retired on 2026-09-01 (`cca42c2`) because the rest of it re-implemented loadout's
  renderers, but the check is worth keeping in mind — it is the tier-crossing half of the same
  problem, and cheaper than shape analysis because it compares two rule sets rather than
  reasoning about what a command does.
