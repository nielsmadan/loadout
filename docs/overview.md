# Docs overview

Which doc to open. [AGENTS.md](../AGENTS.md) holds the always-loaded rules; this maps the tree.

| folder or file | what it answers | audience |
|---|---|---|
| [user/](user/index.md) | how to use loadout: guides, the CLI and configuration references. The published site (loadoutai.dev); canonical for commands, flags, `--json` statuses, exit codes and the schema | users |
| [scopes.md](scopes.md) | what loadout is for, the scope model, committed vs personal | builders |
| [tech/](tech/overview.md) | how loadout is built: architecture, sync, init, extraction, kits, and each slice's mechanism | builders |
| [reference/](reference/overview.md) | how the external harnesses behave: matchers, destinations, verified quirks with date and version | builders |
| [decisions/](decisions/) | ADRs; append-only, superseded rather than edited | builders |
| [product/](product/onboarding-walkthroughs.md) | design targets for flows not yet built | builders |
| [tests/](tests/) | occasional manual procedures and their recorded runs: the init corpus, init migration QA, kit catalog regression, release verification | builders |
| [releasing.md](releasing.md) | versioned packages and Homebrew distribution | maintainers |
| [publishing.md](publishing.md) | previewing, building and publishing the site | maintainers |

`overrides/` and `assets/` are the site's theme files, not docs.
