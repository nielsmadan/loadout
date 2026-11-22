# 0059 — A stealth source may limit a linked kit to some harnesses

**Status:** accepted (2026-11-22, brief B-31). Supersedes two clauses of
[0055](0055-a-stealth-source-links-kits-by-name.md): that a stealth `[kit.NAME]` table is refused,
and that every declared harness takes a kit's parts unless the slice is off.

## Context

`harnesses = [...]` now limits every named item: a skill, an MCP server, a subagent and a kit. A
project's `[kit.NAME]` table already held `vendored`, so a limit fit there beside it. 0055 refused
the table in a stealth source because its only key then was `vendored`, a content hash a stealth
folder has no copy to record. That reason does not reach a limit, and without one a stealth source
had no way to keep, say, a mobile kit to Claude while it also declared Pi.

## Decision

- **A stealth `[kit.NAME]` table takes `harnesses` and nothing else**, for a kit listed in `kits`.
  `vendored` stays refused for 0055's reason, with that reason in the message. A table for a kit
  the source does not link is refused, as is a harness the source does not declare.
- **A limited kit contributes only to its harnesses**: its instruction parts, skills, servers and
  permission rules, each worked out per harness from the kits that reach it
  (`StealthManifest.view`). A slice switched off still takes nothing from the kit.
- **Instructions are not refused**, unlike at project scope. A stealth source writes one
  instruction file per harness, so a kit's parts can reach some and not others. Cursor also reads
  Claude's `CLAUDE.local.md`, so a part limited to Claude reaches a declared Cursor; `check` says so
  rather than refusing, since turning off Cursor's third-party imports fixes it.

## Consequences

The same key means the same thing at project and stealth scope. 0055's other clauses stand:
linked only, resolved through the machine's global sources, beneath the stealth source's own
content, and refused when the kit brings hooks or plugins.
