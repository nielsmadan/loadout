from __future__ import annotations

from pathlib import Path

import pytest

from loadout import personal, personal_plan
from loadout.emit import RenderContext, render_project_detailed
from loadout.files import check_all
from loadout.stealth_manifest import load_stealth_manifest
from loadout.stealth_registry import RegisteredStealth
from loadout.stealth_sync import _collisions
from loadout.stealth_targets import Target
from loadout.written import PersonalRecord, text_entry
from test_stealth_render import make_stealth


def test_adopted_antigravity_holds_both_instruction_fragments_if_a_source_disappears(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = fake_home.resolve() / "app"
    config = root / "loadout/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text('harnesses = ["antigravity"]\n', encoding="utf-8")
    sources = tuple(
        RegisteredStealth(
            name,
            make_stealth(
                fake_home / name,
                f'[antigravity]\ninstructions = ["{name}"]\n',
                {f"instructions/{name}.md": f"{name} rules.\n"},
            ),
        )
        for name in ("alpha", "beta")
    )
    monkeypatch.setattr(personal, "load_registry", lambda _: sources)
    monkeypatch.setattr(personal, "_probe", lambda root, _: Target(root, root / ".git", 0))
    monkeypatch.setattr(personal_plan, "tracked_units", lambda *_: frozenset())
    monkeypatch.setattr(personal_plan, "reincluded", lambda *_: {})
    initial = render_project_detailed(root, RenderContext(personal=personal.personal_tier(root)))
    instructions = root / ".agents/AGENTS.md"
    both = initial.outputs[instructions]
    assert isinstance(both, str)
    assert "alpha rules." in both
    assert "beta rules." in both
    instructions.parent.mkdir()
    instructions.write_text(both, encoding="utf-8")
    written = {instructions: text_entry(instructions, both)}
    record = PersonalRecord(
        {instructions: "alpha"},
        frozenset(),
        ("/.agents/AGENTS.md",),
        root / ".git",
        contributors=initial.report.contributors,
    )
    (sources[0].folder / "loadout.toml").unlink()

    context = RenderContext(personal=personal.personal_tier(root))
    remaining = render_project_detailed(root, context)
    assert remaining.report.held == ("alpha",)
    assert remaining.report.contributors == ("beta",)
    assert [drift.path for drift in check_all(remaining.outputs)] == [instructions]
    view = personal_plan.personal_view(
        root, remaining.outputs, remaining, written, record, context=context
    )

    assert view.held == {instructions}
    assert view.lines == ("/.agents/AGENTS.md",)
    assert view.refusals == (
        (
            "refused: stealth alpha: .agents/AGENTS.md is left as it is while the source is held, "
            "so none of its rules are dropped"
        ),
    )
    assert check_all(view.outputs) == []


def test_antigravity_user_mcp_is_skipped_when_servers_only_reach_codex(
    fake_home: Path, tmp_path: Path
) -> None:
    source = make_stealth(
        tmp_path / "source",
        '[antigravity]\n[codex]\n[servers.docs]\nharnesses = ["codex"]\n',
        {"mcp.toml": '[docs]\ntransport = "stdio"\ncommand = "test-docs"\n'},
    )
    agy = fake_home / ".gemini/config/mcp_config.json"
    agy.parent.mkdir(parents=True)
    agy.write_text("{", encoding="utf-8")
    codex = fake_home / ".codex/config.toml"
    codex.parent.mkdir()
    codex.write_text('[mcp_servers.docs]\ncommand = "other-docs"\n', encoding="utf-8")

    assert _collisions(load_stealth_manifest(source)) == (
        (
            f"{codex} already defines the MCP server docs, which the stealth source also defines; "
            "rename one of them"
        ),
    )


def test_antigravity_user_mcp_is_checked_when_a_server_reaches_it(
    fake_home: Path, tmp_path: Path
) -> None:
    source = make_stealth(
        tmp_path / "source",
        "[antigravity]\n",
        {"mcp.toml": '[docs]\ntransport = "stdio"\ncommand = "test-docs"\n'},
    )
    agy = fake_home / ".gemini/config/mcp_config.json"
    agy.parent.mkdir(parents=True)
    agy.write_text('{"mcpServers":{"docs":{"command":"other-docs"}}}', encoding="utf-8")

    assert _collisions(load_stealth_manifest(source)) == (
        (
            f"{agy} already defines the MCP server docs, which the stealth source also defines; "
            "rename one of them"
        ),
    )
