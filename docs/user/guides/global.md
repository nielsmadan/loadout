---
title: Global setup
description: Keep machine-wide harness configuration in a shared source and render it for your chosen harnesses.
---

# Configure your harnesses across projects

Global configuration holds instructions, permissions, skills, and tools you want available
across projects. Project-specific context belongs in [project configuration](projects.md)
or a [kit](kits.md).

## Create a source

Choose a directory for your configuration and create it first, since `init` refuses a
directory that does not exist (`selected directory must exist`):

```sh
mkdir -p ~/agent-config
loadout init global ~/agent-config
```

For a new directory, Loadout creates a nested `loadout/` directory:

```text
~/agent-config/loadout/
├── README.md
├── loadout.toml
├── mcp.toml
└── permissions.toml
```

`mcp.toml` holds a commented example until you define a server; commented out, it changes
nothing. `init` writes `permissions.toml` unless Codex is the only harness and has no
`~/.codex/rules/permissions.rules` yet. A missing `permissions.toml` means the same as an empty
one. `README.md` shows the full layout and how to add hooks, plugins and settings. Anything
`init` adopts from your existing harness configuration lands beside these: instructions, settings,
hooks, plugins and skills, each in its own directory. Codex's own settings in `config.toml`, such
as `model`, `approval_policy` and `[profiles.*]`, become the `defaults` fragment
`defaults/codex.json`; only `[projects.*]` and `trust`, which Codex writes for itself, stay out.

When `~/agent-config` is not already inside a git repository, `init` creates one there. It
commits nothing: its last line is the `git add` and `git commit` command to run once you have
reviewed the source.

`init` then renders, as the first sync: when loadout reproduces your existing files it writes them
and says so, and when it would change one it shows the diff and asks first. There is no need to
run `loadout sync` straight after `init`.

It also writes the machine configuration at `~/.config/loadout/config.toml`, or
`$XDG_CONFIG_HOME/loadout/config.toml` when XDG_CONFIG_HOME is set. That file points at
`~/agent-config/loadout`.

If the directory you pass already contains `loadout.toml`, Loadout adopts it directly.
If both the direct and nested locations contain manifests, it refuses to choose between them.
An existing machine configuration is protected from reinitialisation.

## Choose your harnesses

`init global` names the source `migrated` and gives it no `use` list, so it offers every
category: instructions, skills, agents, kits and the rest. It writes one block per harness,
holding what it adopted. Add to those blocks rather than replacing the file, which would drop
what was adopted. A source that adds shared instructions looks like this:

```toml title="~/agent-config/loadout/loadout.toml"
[[source]]
name = "migrated"
path = "."

[all]
instructions = ["workflow"]

[claude]
[codex]
```

Create `~/agent-config/loadout/instructions/workflow.md`:

```markdown
# How I work

Keep changes focused.
Explain trade-offs when there is more than one reasonable approach.
Verify your work before reporting completion.
```

Edit the source's `permissions.toml`:

```toml title="~/agent-config/loadout/permissions.toml"
[shell]
allow = ["git status", "git diff"]
ask = ["git commit"]
deny = ["git push"]
```

`[all]` supplies defaults to the harnesses you declare. Adding `[opencode]` or `[pi]`
opts that harness in too. It does not enable an undeclared harness. A harness's own list
replaces the `[all]` one, so when `init` wrote an adopted `instructions` list into a block, add the new
fragment to that list as well.

## Sync and check

```sh
loadout sync --global
loadout check --global
```

Loadout writes to each selected harness's global configuration directory. The destinations follow
the harness environment variables listed in the [support reference](../reference/harnesses.md).
`sync --global` then syncs every project on this machine that uses a kit, so a kit you changed
reaches them all; see [change a kit everywhere](kits.md#change-a-kit-everywhere).

If you are adopting an existing setup, first move the configuration you want to retain into the
source. Sync may refuse an output containing changes it cannot recognise. Review its diff and
follow [protected edits](../troubleshooting.md#files-modified-outside-loadout).

## Named targets

Use a named target when a second set of agents on this machine needs different configuration,
in harness homes of its own. Declare it beside the machine configuration:

```toml title="~/.config/loadout/targets.toml"
[targets.work]
source = "~/agent-config/work"

[targets.work.env]
CLAUDE_CONFIG_DIR = "~/agent-homes/work/claude"
CODEX_HOME = "~/agent-homes/work/codex"
```

The source is an ordinary global source with a `loadout.toml` that declares only harnesses the
target gives a home, here `[claude]` and `[codex]`. Preview it, then write it:

```sh
loadout check --target work
loadout sync --target work
```

Both print the target's source, profile and homes first. `check` reports drift against the
source as it is now, so an edit there shows on the next run. Start the harnesses for that set of
agents with the same variables, for example `CODEX_HOME=~/agent-homes/work/codex codex`.

Run `--target` commands from a shell that has the default configuration's harness variables,
not a target's: see [named targets](../reference/configuration.md#named-targets).

`sync --global` and `sync --target work` never write or retire each other's files, whichever
runs last. A target keeps its own record under its name, so you can point its `source` at
another checkout: the next sync retires what the old one wrote and the new one does not. To
move a home, delete the files in the old one after checking them; sync names them and writes
nothing until they are gone.

Targets cover global scope only. They do not sync projects, stealth sources or kits. See
[named targets](../reference/configuration.md#named-targets) for every key and limit.

## Keep the source portable

Version-control the configuration source using your normal git workflow. On another machine,
clone it and point Loadout at the directory containing `loadout.toml`:

```sh
loadout init global ~/agent-config/loadout
loadout sync --global
```

The machine configuration itself is local state. It may select a profile as well as the source:

```toml title="~/.config/loadout/config.toml"
source = "~/agent-config/loadout"
profile = "focused"
```

Create `focused.toml` beside `loadout.toml` before selecting it. See
[profiles](composition.md#profiles).

## Disambiguate a fragment name

If several sources offer the same fragment name, loadout does not pick one: it refuses the
unqualified name and lists the candidates. Qualify it with the source that should win:

```toml
instructions = ["migrated/workflow"]
```

A command for inspecting resolution directly is not available in 1.0.

## Configure through your agent

Loadout ships a version-matched skill:

```sh
loadout integrate skill install
loadout integrate skill status
```

Installation shows the destination and asks for confirmation. Add `--yes` for non-interactive
installation, or `--source NAME` when several sources offer skills. It vendors the skill into
your global source and syncs the selected profile.

Restart a running agent session so it discovers the installed skill. Invoke `loadout` through
that harness's skill syntax and describe the configuration change you want.

The skill's `--personal`, `--project`, and `--global` scope vocabulary belongs to the skill.
The CLI expresses scope as the `init project` / `init global` subcommands; every other command
keeps `--root` or `--global` and does not accept `--personal` or `--project`.
