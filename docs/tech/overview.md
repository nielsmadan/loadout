# How loadout is built

Internals for anyone changing the code. How each external harness behaves — matchers, destinations,
verified quirks — is in [reference/](../reference/overview.md); these pages cite it rather than
restate it.

| question | doc |
|---|---|
| Which module does what, and where are the known gaps? | [architecture.md](architecture.md) — the implementation path, renderer ownership boundaries, the source-resolution cache |
| How do profiles, fragments and named items combine? | [composition.md](composition.md) — inheritance, fragment composition, native input layers and named-item overrides, by operator, ownership and scope |
| What does `sync` refuse, retire and report unmanaged? | [sync.md](sync.md) — the guard, interrupted syncs, orphan retirement, locks, stealth sources |
| What does `loadout init` do to an existing setup? | [migration.md](migration.md) — what it reads, adopts, refuses, keeps private, and how it puts everything back |
| Can a rendered file be read back into source? | [extraction.md](extraction.md) — the renderers run backwards: what round-trips, which pattern forms collapse, what is reported |
| How do kits resolve and stay in sync? | [kits.md](kits.md) — catalog and directory forms, linked vs vendored, name resolution, the content hash `kit sync` compares against |
| How are plugins enabled per harness? | [plugins.md](plugins.md) — the portable plugin reference, what each harness gets, what is reported rather than rendered |
| How are MCP server definitions rendered? | [servers.md](servers.md) — the `mcp` slice, distinct from `mcp-permissions` tool policy |
| How do hooks reach OpenCode and Pi? | [hooks-adapters.md](hooks-adapters.md) — the generated plugin and extension, mapping tables, reachability |
| Where does a module's own config go? | [module-config.md](module-config.md) — verbatim copies to an authored path |
| What do `check --staged` and the git hooks do? | [git-integration.md](git-integration.md) |
