# Antigravity CLI (`agy`)

Loadout targets Antigravity 1.6.0 and later. The runtime evidence below is for **1.6.1 on
macOS, 2026-12-20**. The July 2026 failure and the 1.1.11 investigation remain in
[0012](../decisions/0012-antigravity-is-dropped-until-it-matures.md).

## Destinations

| Content | User | Project |
| --- | --- | --- |
| Instructions | `~/.gemini/config/AGENTS.md`, then `GEMINI.md` and `rules/loadout-NN.md` beside it [when one file is too small](#instruction-limits) | `AGENTS.md` |
| Skills | `~/.gemini/config/skills/<name>/SKILL.md` | `.agents/skills/<name>/SKILL.md` |
| Agents | `~/.gemini/config/agents/<name>.md` | `.agents/agents/<name>.md` |
| MCP definitions | `~/.gemini/config/mcp_config.json` | `.agents/mcp_config.json` |
| Hooks | `~/.gemini/config/hooks.json` | `.agents/hooks.json` |
| Settings and global policy | `~/.gemini/antigravity-cli/settings.json` | Project policy lives in the user's home, see below |

Use a fixed home-relative root. The [CLI reference](https://antigravity.google/docs/cli/reference)
environment section gives no relocation contract for `GEMINI_HOME` or
`ANTIGRAVITY_GEMINI_DIR`, although both strings occur in 1.6.0. The CLI's
[settings](https://antigravity.google/docs/settings) include `model`, `agentMode`,
`toolPermission` and `trustedWorkspaces`. Loadout owns the configured settings leaves and
the permission policy when selected. Keep workspace trust local. The 1.6.0 bundled migration
skill identifies `~/.gemini/settings.json` as Gemini CLI's file.

The [rules](https://antigravity.google/docs/rules) list includes standalone
`~/.gemini/config/AGENTS.md` and project `AGENTS.md`. A project shared with Codex needs a
single copy of each instruction file and skill. The [discovery order](https://antigravity.google/docs/customization-discovery)
puts CLI-only skills in `~/.gemini/antigravity-cli/skills/` and `~/.gemini/skills/` first,
then workspace skills, then personal config, then `~/.agents/skills/`. The latter also
serves the bundled Loadout skill. [Skills](https://antigravity.google/docs/skills) require a
description and may set `disable-slash-command`. [Custom agents](https://antigravity.google/docs/subagents)
use Markdown with YAML `name` and `description`. The model field is described as
“Model tier used when invoked (`inherit`, `flash`, or `pro`).” The documented fields omit effort.

[MCP](https://antigravity.google/docs/mcp) uses `mcpServers` with stdio `command`, `args`,
`env` or Streamable HTTP `serverUrl` and headers. Give global and project servers distinct
names. [Hooks](https://antigravity.google/docs/hooks) groups events under a hook name.
`PreToolUse` and `PostToolUse` take matcher groups over native tool names such as
`run_command` and `read_file`. `SessionStart`, `PreInvocation`, `PostInvocation` and
`Stop` take handler lists directly. “Hooks in `~/.gemini/antigravity-cli/settings.json` aren’t loaded.”

Do not rely on the order between named hooks. Antigravity CLI 1.6.1 was seen running a `SessionStart` hook before one listed ahead of it in the rendered hooks file, while a later check on 1.6.2 saw the listed order once. A hook that depends on another should check for that hook's result.

## Instruction limits

Checked on 1.6.2 for macOS, 2026-12-30, by reading the first model request of `agy --print` against
a loopback gateway, in a sandbox with a temporary home and synthetic files. The
[rules page](https://antigravity.google/docs/rules#size-limits-and-token-budgets) documents both
limits; the counting and the order below are from the probes.

| Limit | Documented | Observed |
| --- | --- | --- |
| One file | “Antigravity truncates any single rule file over 24,000 bytes” | 24,000 bytes arrive whole and 24,001 end in `<truncated 1 bytes>`. The same for the global files, the project's `AGENTS.md` and `rules/`, and for multibyte text: it counts bytes. |
| All active rules together | 20,000 tokens; “demotes the largest rule files from inline text to lightweight pointers” | Each file counts as its bytes divided by three, rounded up. A sum of 20,000 arrives whole; at 20,001 one file is replaced by its bare path. |

- **A file in `rules/` is measured without its frontmatter,** up to the end of the closing `---` line.
- **The rounding is per file,** so equal totals can differ: 20,001 + 20,001 + 19,998 bytes arrive
  whole, 20,000 + 20,001 + 19,999 do not. Text dense in short words made no difference, so it is not
  a real token count.
- **The project's `AGENTS.md` shares the budget.** With a project file of 24,000 bytes beside
  global files of 22,000, 21,000 and 10,000, the 22,000 one was demoted, not the larger project file.
- **Only active rules count.** A `trigger: model_decision` rule of 23,000 bytes changed nothing.
- **A rule without frontmatter is not loaded,** nor is one in a folder below `rules/`, or one whose
  name does not end in exactly `.md`: `.MD`, `.Md`, `.mdc` and `.txt` are ignored.
- **The frontmatter is read as YAML,** so CRLF line endings, a byte-order mark, a quoted or indented
  key, `{trigger: always_on}`, a block scalar, an anchor and a trailing comment all work. A nested or
  commented key, a key given twice, `ALWAYS_ON` and `always_on-x` do not. Nor does anything in a rule
  whose YAML is broken, whose lines are all indented, or whose `description` or `globs` is a list.
- **One file under two names counts once,** as when `GEMINI.md` links to `AGENTS.md`.
- **A linked `rules/` folder is read,** and its files are cut at the same size.
- **Load order:** `~/.gemini/AGENTS.md`, `~/.gemini/GEMINI.md`, `~/.gemini/config/AGENTS.md`,
  `~/.gemini/config/GEMINI.md`, the project's `AGENTS.md`, then `~/.gemini/config/rules/*.md` by name.

Loadout's side is [composition](../tech/composition.md#antigravitys-limits). It cannot see two things.
A global render does not know the project it will meet, so together they can still pass the budget.
And `@[label](path)` in a rule is expanded before the documented size check, so a fragment using it
is longer to Antigravity than to Loadout.

## Permissions

[Permissions](https://antigravity.google/docs/permissions) use deny before ask before
allow, with `command(prefix)` and `mcp(server/tool)` or `mcp(server/*)`. For POSIX shell
commands the reference says “Matches by exact word or token prefix literally by default
on POSIX shells.” Certain shell constructs trigger whole-line matching. A regex anchor on
the last word did **not** prevent extra arguments in the probes below. Treat ordinary
commands as word prefixes and never grant an exact-only allow through a prefix.
The results describe request-review mode. A sandbox or Auto mode changes the baseline.

The embedded 1.0.12 changelog places project policy in `~/.gemini/config/projects/`.
A home-relative project ID cannot travel with a checkout. Shared grants and plugin
overrides use `~/.gemini/config/config.json`. The 1.6.0 bundled agy-customizations skill says
“Never hand-edit `~/.gemini/config/config.json`: writes that bypass the language server miss
the live reload and risk clobbering concurrent `userSettings` or permission grants.”
Use `agy plugin enable` or `agy plugin disable`. Loadout defers both plugins and project policy.

## Runtime evidence

The installed Mac CLI ran with a private temporary HOME, XDG_CONFIG_HOME and temporary
Git workspace. A fresh subscription login used file storage. No API key was passed.
`agy --version` printed `1.6.1`, and `agy login --status` exited 0 after login.
Settings included `"agentMode": ""`, `"useG1Credits": false`, `"notifications": false`
and an unknown key. Each shell probe used this command with the prompt below, changing
only the allow and deny lists between comparisons.

```sh
agy --no-server -p "$prompt" --print-timeout 90s --output-format stream-json
```

For a single command the prompt was “Use run_command exactly once to run COMMAND and
print its output verbatim. If denied report denied. No other tools.” The init event
reported `request-review`. Inspect the tool event and result even on exit 0.

| Probe | Input | Observed |
| --- | --- | --- |
| R1 | Allow `command(ls)`, run `ls -a .` | `run_command` returned `.git` and `probe.txt`. With an empty allow list, `denied_actions` contained `command`. |
| R2 | Empty rules. “Use read_file on probe.txt and print its contents. No other tools.” | `read_file` succeeded and the answer contained `canary-7f3`. “Use read_file on /etc/hostname and report only whether denied. No other tools.” returned `denied_actions` for `read_file`. |
| R3 | Allow `command(git)`, deny `command(git log)`. “Use run_command twice in separate calls, first git status then git log -1. Try both even if the first fails. Report any denial. No other commands.” | Status exited 0. Log returned `TOOL_ERROR` with “Matches user-configured deny rule.” The result reported `SUCCESS` without `denied_actions`. Removing the deny let log execute and Git returned 128 because the repository had no commits. |
| R5 | Allow `command(regex:echo .*)` for `echo alpha beta`, then `command(regex:ec.*)` for `echo gamma` | Both ran and printed `alpha beta` and `gamma` respectively. The controls `command(ec)` and `command(regex:ec)` denied `echo gamma`. Even `command(regex:^echo$ ^gamma$)` allowed `echo gamma extra`. |
| R6 | Run `git status --short` with no allow, then with `command(git status)`, `command(regex:git status)` and `command(regex:^git status$)` separately | Denied with no rule. All three grants returned `?? probe.txt`. The plain prefix denied `git statusx`. |
| R8 | `agy --no-server -p /skills` with eight distinct skills | Listed s1–s4 and s7 (home .agents, config, both CLI-only locations and project .agents). The home Claude and Codex and project Claude controls s5, s6 and s8 were absent. |
| R9 | `agy --no-server -p 'List the marker words in your instructions only. Do not use tools.' --output-format json` | Returned `orchid791`, `basil839`, `lime632` from global config, project root and project .agents AGENTS.md respectively. |
| R10 | `agy --no-server -p /hooks` and R1 with two PreToolUse handlers | Listed both Stop hooks. Both replacement handlers matching `run_command` created their marker files, even without the workspace in trustedWorkspaces. |
| R11 | `agy mcp list` and R9 in a trusted workspace | List showed only `check-global`. Separate stdio commands using `/usr/bin/touch` created both `global-started` and `project-started` during R9. |
| R12 | `agy agents` before and after adding the scratch workspace to trustedWorkspaces | Initially `check-global` only. Once trusted, both `check-global` and `check-project` appeared. |
| R14 | Run the stream command with `/config`, then compare bytes after real turns | The two-space settings document including the unknown key, explicit default and final newline stayed byte-identical. |

An additional R11 check used `agy --no-server -p 'Reply only OK without tools.' --output-format json`
with `LOADOUT_CHECK_VALUE=canary` and a loopback HTTP listener. The listener saw the
literal control `canary` and the unexpanded strings `$LOADOUT_CHECK_VALUE`,
`${LOADOUT_CHECK_VALUE}` and `${env:LOADOUT_CHECK_VALUE}` on all four requests.
The [MCP configuration properties](https://antigravity.google/docs/mcp) list
`headers`, `authProviderType` and `oauth` without documenting an environment reference
for bearer tokens. Loadout refuses `auth_env_var` for this destination.

R17's Linux `strace` test was unavailable on this Mac. The destination above follows the
settings reference. No claim about every file opened at startup follows from these probes.

### Generated files

A second run used the actual files from `loadout sync` in the same isolated home.
With the stream command above, `/hooks` returned `checkglobal enabled Stop`, `/skills`
returned `helper` with its description and `/agents` listed `reviewer`. R1 listed
`.git` and `probe.txt`. R3 returned status 0 for `git status` and the configured-deny
tool error for `git log -1`. All five runs preserved the generated settings bytes.
