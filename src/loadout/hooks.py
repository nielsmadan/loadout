from __future__ import annotations

import copy
import re
from collections.abc import Mapping
from typing import Any

from .errors import LoadoutError

__all__ = [
    "ADAPTABLE_TYPES",
    "ANTIGRAVITY_EVENTS",
    "CLAUDE_EVENTS",
    "CODEX_EVENTS",
    "CURSOR_EVENTS",
    "DEVIN_EVENTS",
    "DROID_EVENTS",
    "HARNESS_PREFIXES",
    "adaptable_document",
    "cursor_hooks",
    "devin_hooks",
    "foreign_variables",
    "render_antigravity_hooks",
    "render_claude_hooks",
    "render_codex_hooks",
    "render_cursor_hooks",
    "render_devin_hooks",
    "render_droid_hooks",
    "unrecognised_events",
]

# What a generated adapter can carry. An adapter subscribes to a harness event,
# builds the ABI payload, spawns a command and reads its result — so a hook with
# no command to spawn is outside it by construction, not by our ignorance.
#
# `type` is not something we add: it is Claude's own required field, present on
# all 263 hook objects in a 22-repository survey. Reading it beats inferring the
# kind from which other keys happen to be set.
#
# On Codex not defining a project root, stated as narrowly as the evidence
# allows: enumerating `CODEX_*` in the 0.147.0 binary gives 16 names, all
# config-dir, auth or protocol, and no ALL_CAPS token ends `_PROJECT_DIR`.
#
# **Both are lower bounds, not proof.** Each assumes a spelling — the first a
# namespace prefix, the second a suffix — and a search that assumes its answer
# cannot establish absence (AGENTS.md). Codex could name such a thing anything,
# or substitute a token without an environment variable at all. A bare
# `_PROJECT_DIR` string does appear, in `external-agent-migration/src/
# hooks_common.rs`, which is consistent with Codex handling *Claude's* variable
# when importing — close to the opposite of Codex having one.
#
# What actually decides the rejection below is narrower and untested: whether
# `CLAUDE_PROJECT_DIR` is set when Codex runs a hook. Settling that needs a live
# probe, not a grep.
#
# `http` and `prompt` are Claude's types and render to Claude untouched. Whether
# Codex honours them is **unknown** — its binary shares Claude's event names and
# output-schema vocabulary, and every entry in the one `hooks.json` seen is
# `type: "command"`. That is not evidence either way.
ADAPTABLE_TYPES = frozenset({"command"})

# Claude Code 2.1.355 (35 events): event table in
# https://code.claude.com/docs/en/hooks.md (read 2026-12-27), verified against
# the 2.1.355 binary. Historically seeded from 31 events extracted from the
# 2.1.226 binary by matching `Name:{summary:"…"` — see docs/reference/config.md.
CLAUDE_EVENTS = frozenset(
    {
        "ConfigChange",
        "CwdChanged",
        "DirectoryAdded",
        "Elicitation",
        "ElicitationResult",
        "FileChanged",
        "InstructionsLoaded",
        "Interrupt",
        "MessageDisplay",
        "Notification",
        "PermissionDenied",
        "PermissionRequest",
        "PostCompact",
        "PostModelSwitch",
        "PostToolBatch",
        "PostToolUse",
        "PostToolUseFailure",
        "PreCompact",
        "PreModelSwitch",
        "PreSkillShellCommand",
        "PreToolUse",
        "SessionEnd",
        "SessionStart",
        "Setup",
        "Stop",
        "StopFailure",
        "SubagentStart",
        "SubagentStop",
        "TaskCompleted",
        "TaskCreated",
        "TeammateIdle",
        "UserPromptExpansion",
        "UserPromptSubmit",
        "WorktreeCreate",
        "WorktreeRemove",
    }
)

# codex-cli 0.179.0 (14 events): complete `HOOK_EVENT_NAMES: [&str; 14]` in
# `codex-rs/hooks/src/lib.rs` at tag `rust-v0.179.0` (read 2026-12-27). Complete
# for that version only; `PreModelRequest` and `PostModelRequest` are Codex's
# own and not in `CLAUDE_EVENTS`.
CODEX_EVENTS = frozenset(
    {
        "Interrupt",
        "PermissionRequest",
        "PostCompact",
        "PostModelRequest",
        "PostToolUse",
        "PreCompact",
        "PreModelRequest",
        "PreToolUse",
        "SessionEnd",
        "SessionStart",
        "Stop",
        "SubagentStart",
        "SubagentStop",
        "UserPromptSubmit",
    }
)

DROID_EVENTS = frozenset(
    {
        "PreToolUse",
        "PostToolUse",
        "UserPromptSubmit",
        "Notification",
        "Stop",
        "SubagentStop",
        "PreCompact",
        "SessionStart",
        "SessionEnd",
    }
)


def _looks_like_an_event(key: str) -> bool:
    """Whether a key is an event name rather than a comment.

    JSON has no comments, so hook documents carry them as keys — `_comment`,
    `_comment2`, `// PostToolUse hooks` all appear in public configurations.
    They hold a string where an event holds a list.
    """
    return key[:1].isupper()


def unrecognised_events(document: Mapping[str, Any], known: frozenset[str]) -> tuple[str, ...]:
    """Event-shaped keys this harness is not known to support, in document order.

    Deliberately *not* used to filter. Each harness's event list here is a
    versioned snapshot — newer harness versions may add events before loadout
    refreshes its list — so an event missing from `known` may still be
    honoured. Emitting a key the harness ignores is recoverable; dropping one
    it honours is a hook the user believes is wired and is not.

    A deliberate departure from `render_codex`'s skip-globs behaviour, where the
    limitation is documented upstream rather than inferred from a search of our
    own.

    Four names in a 22-configuration survey are not in Claude's list —
    `PostTurn`, `PreTurn`, `PreLLM`, `PreCommit` — but all four come from **one
    file**, and that file references `.opencode` 97 times against `.claude` 11,
    with hook commands pointing into `.opencode/hooks/`. So the likely reading is
    another tool's vocabulary in a Claude-shaped file, not users inventing Claude
    events. One file is not evidence about people; it is evidence about a file.

    The report still earns its place — an event Claude does not know silently
    never fires — but on the argument that unrecognised is worth saying, not on a
    frequency claim this survey cannot support.
    """
    return tuple(key for key in document if _looks_like_an_event(key) and key not in known)


def render_claude_hooks(document: Mapping[str, Any]) -> dict[str, Any]:
    """Claude's `hooks` value. The ABI is Claude's protocol, so this translates
    nothing — it copies.

    The caller writes the result into `settings.json`, which it shares with
    settings, permissions and plugins; hooks owns only the `hooks` key.

    **Nothing is validated.** An earlier version rejected non-PascalCase keys and
    non-list values as malformed; a survey of 22 public configurations falsified
    both in the first sample — comment keys are routine, and hook objects carry
    `statusMessage`, `async`, `blocking`, `if`, `name`, `shell`, and types
    `http` and `prompt` that have no `command` at all. We do not have the schema,
    so the harness decides.

    The one exception is `foreign_variables`, which raises: a Codex-only variable
    in a document bound for Claude cannot work, and fails dangerously.
    """
    _reject_foreign_variables(document, "claude")
    return copy.deepcopy(dict(document))


def render_codex_hooks(document: Mapping[str, Any]) -> dict[str, Any]:
    """The value of Codex's `hooks` key, which is the whole of `hooks.json`.

    Codex implements Claude's hook protocol — same event names, same entry
    shape, same `hookSpecificOutput` vocabulary, same exit-code-2 blocking — so
    this differs from Claude's only in which harness's variables it rejects.

    Both produce a *value*, not a document. Claude's lands beside `permissions`
    and the settings residual; Codex's is the only key in its file. That the two
    files look different is the `owned_key` mechanism, not these renderers.
    """
    _reject_foreign_variables(document, "codex")
    return copy.deepcopy(dict(document))


def render_droid_hooks(document: Mapping[str, Any]) -> dict[str, Any]:
    """The whole of Droid's standalone hooks.json, which is keyed by event name.

    Droid reads a `hooks` key only in settings.json; in hooks.json it runs nothing
    under one (Factory's hooks reference, and droid exec 0.251.0)."""
    _reject_foreign_variables(document, "droid")
    return copy.deepcopy(dict(document))


# Cursor's own translation of a Claude hooks document, ported from the function
# its 2026.11.05 bundle applies to `.claude/settings.json` (docs/reference/cursor.md
# #hooks). Rendering what Cursor would make of Claude's file, byte for byte, is
# also what lets Cursor drop the Claude copy as a duplicate: it compares commands.
# PostToolUseFailure is the one addition: Cursor has the event but its import
# leaves Claude's out, so there is no imported copy to collide with.
CURSOR_EVENT_NAMES: dict[str, str | None] = {
    "PreToolUse": "preToolUse",
    "PermissionRequest": None,
    "PostToolUse": "postToolUse",
    "PostToolUseFailure": "postToolUseFailure",
    "UserPromptSubmit": "beforeSubmitPrompt",
    "Stop": "stop",
    "SubagentStop": "subagentStop",
    "SessionStart": "sessionStart",
    "SessionEnd": "sessionEnd",
    "PreCompact": "preCompact",
    "Notification": None,
}
CURSOR_EVENTS = frozenset(event for event, name in CURSOR_EVENT_NAMES.items() if name)
CURSOR_TOOL_EVENTS = frozenset({"PreToolUse", "PostToolUse", "PostToolUseFailure"})
CURSOR_TOOL_NAMES: dict[str, str | None] = {
    "Bash": "Shell",
    "Read": "Read",
    "Write": "Write",
    "Edit": "Write",
    "Glob": None,
    "Grep": "Grep",
    "WebFetch": "WebFetch",
    "WebSearch": "WebSearch",
    "Task": "Task",
}


def _cursor_matcher(matcher: object) -> str | None:
    """A tool matcher in Cursor's names, `*` for every tool, or None for no tool."""
    if not isinstance(matcher, str) or not matcher or matcher == "*":
        return "*"
    names: list[str] = []
    for part in matcher.split("|"):
        tool = part.strip()
        if tool.startswith("mcp__") and len(pieces := tool.split("__")) >= 3:  # noqa: PLR2004
            names.append(f"MCP:{'__'.join(pieces[2:])}")
            continue
        if tool not in CURSOR_TOOL_NAMES:
            names.append(tool)
        elif (mapped := CURSOR_TOOL_NAMES[tool]) is not None and mapped not in names:
            names.append(mapped)
    return "|".join(names) if names else None


def _cursor_hook(hook: Mapping[str, Any], matcher: str | None) -> dict[str, Any] | None:
    options: dict[str, Any] = {"loop_limit": None, "failClosed": False}
    if matcher and matcher != "*":
        options["matcher"] = matcher
    if "timeout" in hook:
        options["timeout"] = hook["timeout"]
    if hook.get("type") == "prompt":
        return (
            {"type": "prompt", "prompt": hook["prompt"], **options} if hook.get("prompt") else None
        )
    return (
        {"type": "command", "command": hook["command"], **options} if hook.get("command") else None
    )


def cursor_hooks(document: Mapping[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Cursor's hooks.json for a Claude hooks document, and what it leaves out."""
    hooks: dict[str, list[dict[str, Any]]] = {}
    skipped: list[str] = []
    for event, entries in document.items():
        name = CURSOR_EVENT_NAMES.get(event)
        if name is None:
            if _looks_like_an_event(event):
                skipped.append(f"{event}: no Cursor event")
            continue
        converted: list[dict[str, Any]] = []
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, Mapping) or not isinstance(entry.get("hooks"), list):
                continue
            matcher = _cursor_matcher(entry.get("matcher")) if event in CURSOR_TOOL_EVENTS else "*"
            if matcher is None:
                skipped.append(f"{event}: matcher {entry.get('matcher')!r} names no Cursor tool")
                continue
            for hook in entry["hooks"]:
                rendered = _cursor_hook(hook, matcher) if isinstance(hook, Mapping) else None
                if rendered is None:
                    kind = hook.get("type") if isinstance(hook, Mapping) else None
                    skipped.append(f"{event}: {kind}")
                else:
                    converted.append(rendered)
        if converted:
            hooks[name] = [*hooks.get(name, []), *converted]
    return {"version": 1, "hooks": hooks}, tuple(skipped)


def render_cursor_hooks(document: Mapping[str, Any]) -> dict[str, Any]:
    """The whole of Cursor's hooks.json, translated as Cursor translates Claude's."""
    _reject_foreign_variables(document, "cursor")
    return cursor_hooks(document)[0]


# Devin 3000.14.30821 takes Claude's hooks shape and event names, but its matcher is a
# regex over its own tool names, found anywhere in the name unless anchored. The events
# below loaded in that binary; Notification and SubagentStop are accepted and never
# loaded, and PostToolUseFailure and SubagentStart are skipped with a warning
# (docs/reference/devin.md#hooks).
DEVIN_EVENTS = frozenset(
    {
        "PreToolUse",
        "PostToolUse",
        "PermissionRequest",
        "UserPromptSubmit",
        "Stop",
        "PreCompact",
        "PostCompact",
        "PostCompaction",
        "ContextInput",
        "SessionStart",
        "SessionEnd",
    }
)
DEVIN_TOOL_EVENTS = frozenset({"PreToolUse", "PostToolUse", "PermissionRequest"})
DEVIN_HOOK_TYPES = frozenset({"command", "prompt"})
DEVIN_TOOL_NAMES: dict[str, tuple[str, ...]] = {
    "Bash": ("exec",),
    "Read": ("read",),
    "Write": ("write",),
    "Edit": ("edit", "apply_patch"),
    "MultiEdit": ("edit", "apply_patch"),
    "NotebookEdit": ("notebook_edit",),
    "Glob": ("glob",),
    "Grep": ("grep",),
    "WebFetch": ("webfetch",),
    "WebSearch": ("web_search",),
    "Task": ("run_subagent",),
    "Agent": ("run_subagent",),
    "Skill": ("skill",),
    "TodoWrite": ("todo_write",),
    "ExitPlanMode": ("exit_plan_mode",),
    "AskUserQuestion": ("ask_user_question",),
}


def _devin_matcher(matcher: str) -> str:
    """A Claude tool matcher as an anchored regex over Devin's tool names."""
    if matcher in {"", "*"}:
        return ""
    names: list[str] = []
    for part in matcher.split("|"):
        tool = part.strip()
        for name in DEVIN_TOOL_NAMES.get(tool, (tool,)):
            if name not in names:
                names.append(name)
    return f"^{names[0]}$" if len(names) == 1 else f"^({'|'.join(names)})$"


def devin_hooks(document: Mapping[str, Any]) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Devin's hooks object for a Claude hooks document, and what it leaves out."""
    hooks: dict[str, Any] = {}
    skipped: list[str] = []
    for event, entries in document.items():
        if not isinstance(entries, list):
            hooks[event] = copy.deepcopy(entries)
            continue
        converted: list[Any] = []
        for entry in entries:
            if not isinstance(entry, Mapping) or not isinstance(entry.get("hooks"), list):
                converted.append(copy.deepcopy(entry))
                continue
            kept = [
                copy.deepcopy(dict(hook))
                for hook in entry["hooks"]
                if isinstance(hook, Mapping) and hook.get("type") in DEVIN_HOOK_TYPES
            ]
            skipped += [
                f"{event}: {hook.get('type') if isinstance(hook, Mapping) else None}"
                for hook in entry["hooks"]
                if not (isinstance(hook, Mapping) and hook.get("type") in DEVIN_HOOK_TYPES)
            ]
            if not kept:
                continue
            rendered = {**copy.deepcopy(dict(entry)), "hooks": kept}
            matcher = entry.get("matcher")
            if isinstance(matcher, str) and event in DEVIN_TOOL_EVENTS:
                rendered["matcher"] = _devin_matcher(matcher)
            elif "matcher" in entry:
                if matcher not in {"", "*", None}:
                    skipped.append(f"{event}: matcher {matcher!r}, which Devin has none of here")
                del rendered["matcher"]
            converted.append(rendered)
        if converted:
            hooks[event] = converted
    return hooks, tuple(skipped)


def render_devin_hooks(document: Mapping[str, Any]) -> dict[str, Any]:
    """Devin's hooks object: the value of `hooks` in config.json, and the whole of
    `.devin/hooks.v1.json`."""
    _reject_foreign_variables(document, "devin")
    return devin_hooks(document)[0]


ANTIGRAVITY_TOOL_EVENTS = frozenset({"PreToolUse", "PostToolUse"})
ANTIGRAVITY_EVENTS = ANTIGRAVITY_TOOL_EVENTS | {
    "SessionStart",
    "PreInvocation",
    "PostInvocation",
    "Stop",
}


def _antigravity_handlers(event: str, entries: Any, label: str) -> list[Any]:
    if not isinstance(entries, list):
        raise LoadoutError(f"{label} must be a list")
    if event not in ANTIGRAVITY_TOOL_EVENTS:
        return entries
    handlers: list[Any] = []
    for group in entries:
        if not isinstance(group, Mapping) or not isinstance(group.get("hooks"), list):
            raise LoadoutError(f"{label} needs groups with a hooks list")
        if not isinstance(group.get("matcher", ""), str):
            raise LoadoutError(f"{label} matcher must be a string")
        handlers.extend(group["hooks"])
    return handlers


def render_antigravity_hooks(document: Mapping[str, Any]) -> dict[str, Any]:
    commands: dict[str, Any] = {}
    for name, named in document.items():
        label = f"antigravity: hook {name!r}"
        if not isinstance(named, Mapping) or not name:
            raise LoadoutError(f"{label} must be a named object of events")
        if not isinstance(named.get("enabled", True), bool):
            raise LoadoutError(f"{label} enabled must be a boolean")
        for event, entries in named.items():
            if event not in ANTIGRAVITY_EVENTS:
                continue
            handlers = _antigravity_handlers(event, entries, f"{label} {event}")
            for handler in handlers:
                if (
                    not isinstance(handler, Mapping)
                    or not isinstance(handler.get("command"), str)
                    or not handler["command"].strip()
                    or handler.get("type", "command") != "command"
                ):
                    raise LoadoutError(f"{label} {event} needs command handlers")
            commands[f"{name}.{event}"] = [{"hooks": handlers}]
    _reject_foreign_variables(commands, "antigravity")
    return copy.deepcopy(dict(document))


def adaptable_document(
    document: Mapping[str, Any], adaptable: frozenset[str] = ADAPTABLE_TYPES
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Split a document into the part a generated adapter can carry, plus a report.

    Returns `(document, skipped)`, where `skipped` names each dropped hook as
    `"<event>: <type>"`.

    **This filters, where `unrecognised_events` deliberately does not**, and the
    difference is the evidence behind each. An event missing from our list may
    still be supported — that list is a versioned snapshot, so dropping risks
    silently unwiring a hook the user believes works. A `prompt` hook reaching an
    adapter that spawns commands has nothing to spawn: the limitation is
    structural, so emitting it would produce an adapter that cannot run. Skip the
    proven case, report the inferred one.

    Claude and Codex never come through here. They are rendered declaratively and
    take the document whole, `http` and `prompt` included.

    Entries and events left empty by filtering are dropped, so a target that can
    adapt nothing renders nothing rather than an envelope of empty lists.
    """
    kept: dict[str, Any] = {}
    skipped: list[str] = []
    for event, entries in document.items():
        if not isinstance(entries, list):
            kept[event] = copy.deepcopy(entries)
            continue
        kept_entries: list[Any] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                kept_entries.append(copy.deepcopy(entry))
                continue
            hooks = entry.get("hooks")
            if not isinstance(hooks, list):
                kept_entries.append(copy.deepcopy(dict(entry)))
                continue
            kept_hooks = []
            for hook in hooks:
                kind = hook.get("type") if isinstance(hook, Mapping) else None
                if kind in adaptable:
                    kept_hooks.append(copy.deepcopy(hook))
                else:
                    skipped.append(f"{event}: {kind}")
            if kept_hooks:
                kept_entries.append({**copy.deepcopy(dict(entry)), "hooks": kept_hooks})
        if kept_entries:
            kept[event] = kept_entries
    return kept, tuple(skipped)


# Each harness's own environment-variable namespace. A hook may use its own
# harness's variables freely; using another's is what breaks.
#
# Claude defines `CLAUDE_PROJECT_DIR` (18 references in 2.1.226) and
# `CLAUDE_PLUGIN_ROOT` (35) — 202 of 263 commands in a 22-repository survey use
# the former. **Codex defines no project or plugin root at all**: its binary has
# 16 `CODEX_*` variables, all of them config-dir, auth or protocol. So this is
# not a translation loadout declines to do; there is nothing to translate into.
HARNESS_PREFIXES = {
    "antigravity": "ANTIGRAVITY_",
    "claude": "CLAUDE_",
    "codex": "CODEX_",
    "cursor": "CURSOR_",
    "devin": "DEVIN_",
    "droid": ("FACTORY_", "DROID_"),
}
# Variables a harness defines inside another's namespace. Cursor sets
# CLAUDE_PROJECT_DIR as an alias of CURSOR_PROJECT_DIR (its hooks page).
BORROWED_VARIABLES = {"cursor": frozenset({"CLAUDE_PROJECT_DIR"})}

_VARIABLE = re.compile(r"\$\{?([A-Z][A-Z0-9_]*)\}?")


def foreign_variables(document: Mapping[str, Any], harness: str) -> tuple[str, ...]:
    """Variables from another harness's namespace, as `"<event>: $NAME"`.

    A hook using its *own* harness's variables is correct and common, so this is
    scoped to the target rather than banning the namespaces outright.
    """
    own = HARNESS_PREFIXES.get(harness)
    own_prefixes = (own,) if isinstance(own, str) else own or ()
    foreign: set[str] = set()
    for candidate in HARNESS_PREFIXES.values():
        prefixes = (candidate,) if isinstance(candidate, str) else candidate
        if not any(prefix in own_prefixes for prefix in prefixes):
            foreign.update(prefixes)
    borrowed = BORROWED_VARIABLES.get(harness, frozenset())
    found: list[str] = []
    for event, entries in document.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            hooks = entry.get("hooks")
            for hook in hooks if isinstance(hooks, list) else []:
                if not isinstance(hook, Mapping):
                    continue
                for value in hook.values():
                    if not isinstance(value, str):
                        continue
                    for name in _VARIABLE.findall(value):
                        if name not in borrowed and any(name.startswith(p) for p in foreign):
                            found.append(f"{event}: ${name}")
    return tuple(found)


def _reject_foreign_variables(document: Mapping[str, Any], harness: str) -> None:
    """Raise if a hook references a variable this harness does not define.

    An error rather than a warning, because the failure is silent and dangerous
    rather than loud and safe. `$CLAUDE_PROJECT_DIR` is unset under Codex, so
    `"$CLAUDE_PROJECT_DIR"/guard.sh` runs as `/guard.sh`, which does not exist,
    which exits **2** — the code both harnesses read as *block*. A `PreToolUse`
    guard that failed to resolve therefore denies every call it matches instead
    of doing nothing. Rendering that is worse than refusing to.

    Contrast `render_codex`'s skipped globs, which fail *safe*: the command falls
    through to a prompt. Same posture, opposite direction, because the
    consequences differ.

    The fix is either a portable command — a relative path or inline shell, as
    49 of 259 surveyed hooks use — or scoping the fragment to the harness whose
    variable it needs.
    """
    offenders = foreign_variables(document, harness)
    if not offenders:
        return
    listed = ", ".join(dict.fromkeys(offenders))
    raise LoadoutError(
        f"hooks: {harness} does not define {listed}. Unset variables expand to "
        f"nothing, so the command runs against a path that does not exist and "
        f"exits 2 — which {harness} reads as 'block', denying every matching "
        f"tool call. Use a relative path or inline shell, or scope this fragment "
        f"to the harness that defines the variable."
    )
