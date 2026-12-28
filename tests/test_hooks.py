from __future__ import annotations

from typing import Any

import pytest

from loadout.errors import LoadoutError
from loadout.hooks import (
    CLAUDE_EVENTS,
    CODEX_EVENTS,
    DROID_EVENTS,
    render_claude_hooks,
    render_codex_hooks,
    render_droid_hooks,
    unrecognised_events,
)


def entry(command: str, matcher: str | None = None) -> dict[str, Any]:
    hook = {"type": "command", "command": command, "timeout": 5}
    return {"matcher": matcher, "hooks": [hook]} if matcher else {"hooks": [hook]}


def test_claude_render_is_the_abi_document_itself() -> None:
    """The ABI is Claude's protocol, so its renderer translates nothing."""
    document = {"PreToolUse": [entry("notify.sh", "Bash")]}
    assert render_claude_hooks(document) == document


def test_claude_render_does_not_mutate_its_input() -> None:
    document: dict[str, Any] = {"PreToolUse": [entry("notify.sh")]}
    rendered = render_claude_hooks(document)
    rendered["PreToolUse"].append(entry("other.sh"))
    assert len(document["PreToolUse"]) == 1


def test_codex_wraps_the_document_under_a_hooks_key() -> None:
    """Codex's file is `{"hooks": {...}}`; Claude's is the map itself."""
    document = {"PostToolUse": [entry("notify.sh")]}
    assert render_codex_hooks(document) == document


def test_droid_render_is_the_abi_document_itself() -> None:
    document = {"PostToolUse": [entry("notify.sh")]}
    assert render_droid_hooks(document) == document


def test_droid_accepts_both_native_variable_namespaces() -> None:
    document = {
        "PreToolUse": [
            entry('"$FACTORY_PROJECT_DIR"/guard.sh'),
            entry('"$DROID_PROJECT_DIR"/guard.sh'),
        ]
    }
    assert render_droid_hooks(document) == document


def test_droid_rejects_a_foreign_harness_variable() -> None:
    document = {"PreToolUse": [entry('"$CLAUDE_PROJECT_DIR"/guard.sh')]}
    with pytest.raises(LoadoutError, match="droid does not define"):
        render_droid_hooks(document)


def test_droid_documented_event_set_has_nine_events() -> None:
    """The count restates the constant, so it catches a deletion and nothing else.
    What the set is *for* is the test below it."""
    assert len(DROID_EVENTS) == 9
    assert {"PreToolUse", "SessionStart", "SessionEnd"} <= DROID_EVENTS


def test_an_event_outside_droids_set_is_reported_and_one_inside_it_is_not() -> None:
    """The behaviour the event names exist to drive, which the count above cannot
    reach: renaming an entry keeps `len` at nine and breaks only this."""
    document = {"WorktreeCreate": [entry("a.sh")], "PreCompact": [entry("b.sh")]}
    assert unrecognised_events(document, DROID_EVENTS) == ("WorktreeCreate",)


def test_event_order_is_preserved_for_both() -> None:
    """Key order is load-bearing in generated output (AGENTS.md)."""
    document = {"Stop": [entry("a.sh")], "PreToolUse": [entry("b.sh")]}
    assert list(render_claude_hooks(document)) == ["Stop", "PreToolUse"]
    assert list(render_codex_hooks(document)) == ["Stop", "PreToolUse"]


def test_an_unrecognised_event_is_reported_for_the_harness_that_lacks_it() -> None:
    document = {"WorktreeCreate": [entry("a.sh")], "PreToolUse": [entry("b.sh")]}
    assert unrecognised_events(document, CODEX_EVENTS) == ("WorktreeCreate",)
    assert unrecognised_events(document, CLAUDE_EVENTS) == ()


def test_an_unrecognised_event_is_still_emitted() -> None:
    """Skipping would be wrong: no harness's event list is established as
    complete, so an event missing from ours may still be supported. Emitting a
    key the harness ignores is recoverable; dropping one it honours is not."""
    document = {"WorktreeCreate": [entry("a.sh")]}
    assert "WorktreeCreate" in render_codex_hooks(document)


def test_unrecognised_events_are_reported_in_document_order() -> None:
    document = {"StopFailure": [entry("a.sh")], "PreToolUse": [], "Notification": [entry("c.sh")]}
    assert unrecognised_events(document, CODEX_EVENTS) == ("StopFailure", "Notification")


def test_a_comment_key_survives_and_is_not_reported_as_an_event() -> None:
    """JSON has no comments, so real documents carry them as keys — `_comment`
    and `// PostToolUse hooks` both appear in public configurations. An earlier
    version rejected these as malformed."""
    document = {"_comment": "why these hooks exist", "PreToolUse": [entry("a.sh")]}
    assert render_claude_hooks(document) == document
    assert unrecognised_events(document, CLAUDE_EVENTS) == ()


def test_hook_types_without_a_command_survive() -> None:
    """`http` and `prompt` hooks carry no command at all. The spec called the
    portable unit "a command"; two of 22 public configurations disagree."""
    document = {
        "PreToolUse": [
            {
                "matcher": "Bash",
                "hooks": [
                    {"type": "http", "url": "http://127.0.0.1:8444/gate", "timeout": 5},
                    {"type": "prompt", "prompt": "Evaluate the commit message.", "model": "haiku"},
                ],
            }
        ]
    }
    assert render_claude_hooks(document) == document


def test_codex_events_match_v0_179_0_including_codex_only_events() -> None:
    """Codex 0.179.0 publishes 14 events in `HOOK_EVENT_NAMES`, including two
    Codex-only events (`PreModelRequest`, `PostModelRequest`) not in Claude's list."""
    assert len(CODEX_EVENTS) == 14
    codex_only = CODEX_EVENTS - CLAUDE_EVENTS
    assert codex_only == {"PreModelRequest", "PostModelRequest"}


def test_claude_event_list_carries_the_events_the_binary_documents() -> None:
    """A sample rather than the whole list: enough to catch a truncated table,
    and the additions beyond the eleven that a config file would have shown."""
    for event in (
        "PreToolUse",
        "PermissionRequest",
        "PermissionDenied",
        "Setup",
        "TeammateIdle",
        "Interrupt",
        "PreModelSwitch",
        "PostModelSwitch",
        "PreSkillShellCommand",
    ):
        assert event in CLAUDE_EVENTS
    assert len(CLAUDE_EVENTS) == 35


def test_refreshed_claude_and_codex_events_and_unknown_rendering() -> None:
    document = {
        "Interrupt": [entry("interrupt.sh")],
        "PreModelSwitch": [entry("pre-switch.sh")],
        "PostModelSwitch": [entry("post-switch.sh")],
        "PreSkillShellCommand": [entry("skill-shell.sh")],
        "PreModelRequest": [entry("pre-model.sh")],
        "PostModelRequest": [entry("post-model.sh")],
        "UnknownEvent": [entry("unknown.sh")],
    }
    assert unrecognised_events(document, CLAUDE_EVENTS) == (
        "PreModelRequest",
        "PostModelRequest",
        "UnknownEvent",
    )
    assert unrecognised_events(document, CODEX_EVENTS) == (
        "PreModelSwitch",
        "PostModelSwitch",
        "PreSkillShellCommand",
        "UnknownEvent",
    )
    expected_order = [
        "Interrupt",
        "PreModelSwitch",
        "PostModelSwitch",
        "PreSkillShellCommand",
        "PreModelRequest",
        "PostModelRequest",
        "UnknownEvent",
    ]
    assert list(render_claude_hooks(document)) == expected_order
    assert list(render_codex_hooks(document)) == expected_order
