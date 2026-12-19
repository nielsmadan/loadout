---
title: Home
description: Switch agents without rebuilding your configuration. Loadout shares instructions, permissions, and tools through reusable project kits and composable sources.
hide:
  - toc
---

<div class="loadout-hero">
  <img class="loadout-logo-dark" src="assets/logo.svg" alt="Loadout backpack" width="140" height="140">
  <img class="loadout-logo-light" src="assets/logo-light.svg" alt="Loadout backpack" width="140" height="140">
  <h1>Switch agents.<br>Keep your setup.</h1>
  <p>One source for your harness configuration, rendered for Antigravity, Claude Code, Codex, Cursor CLI, Devin CLI, Factory Droid, OpenCode, and Pi.</p>
</div>

<div class="loadout-actions" markdown>
[Get started](getting-started.md){ .md-button .md-button--primary }
[Explore kits](guides/kits.md){ .md-button }
</div>

<div class="loadout-benefits" markdown>
<div class="loadout-benefit" markdown>

## Configure once. Use across harnesses.

Keep shared instructions and rules together. Loadout writes each harness's native configuration, so adding another harness doesn't mean rebuilding your setup.

[Set up two harnesses →](getting-started.md)

</div>
<div class="loadout-benefit" markdown>

## Give each project the context it needs.

Keep project-specific context out of your global instructions and token budget. Reuse kits for instructions, skills, and tools, and update projects from a shared source.

[Reuse a project kit →](guides/kits.md)

</div>
<div class="loadout-benefit" markdown>

## Compose it your way.

Combine organisation, team, and personal sources. Keep global defaults and project configuration separate. Use profiles and ordered fragments to assemble the setup you need.

[Compose your configuration →](guides/composition.md)

</div>
</div>

## A shared source, native configuration

A project names its harnesses and the instruction fragments they should read:

```toml title="loadout/config.toml"
harnesses = ["claude", "codex"]
instructions = ["project", "testing"]
```

Write the instructions in `loadout/instructions/project.md` and `testing.md`, then run:

```sh
loadout sync
```

Loadout composes `AGENTS.md`, writes a `CLAUDE.md` that imports it with `@AGENTS.md`, and
renders the project's permission rules into each harness's format. Edit the source once, sync it,
and use either harness.

[Follow the complete walkthrough](getting-started.md).

## Start with the setup you need

- **For your own harnesses:** [global setup](guides/global.md) applies configuration across projects.
- **For a shared repository:** [project setup](guides/projects.md) keeps shared sources in git
  and your personal permission rules local.
- **For several similar projects:** [kits](guides/kits.md) let you maintain a common
  configuration without filling every session with unrelated instructions.

Loadout renders configuration. Your harnesses still decide how to load and enforce it, and some
features have different support across harnesses. The [support reference](reference/harnesses.md)
explains those differences.
