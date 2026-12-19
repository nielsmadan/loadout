from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from loadout.discovery import discover
from loadout.emit import render_all
from loadout.migration import plan_migration
from loadout.project import load_project_config


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def test_project_init_keeps_the_authenticated_server_on_its_original_routes(
    tmp_path: Path,
) -> None:
    claude_server = {
        "type": "http",
        "url": "https://example.test/mcp",
        "headers": {"Authorization": "Bearer ${DOCS_TOKEN}"},
    }
    claude = _write(tmp_path / ".mcp.json", json.dumps({"mcpServers": {"docs": claude_server}}))
    agy = _write(
        tmp_path / ".agents/mcp_config.json",
        '{"mcpServers":{"local":{"command":"local-docs"}}}',
    )
    plan = plan_migration(
        discover(tmp_path, scope="project", harnesses=("claude", "antigravity", "cursor"))
    )

    assert plan.complete, plan.issues
    for write in plan.source_writes:
        _write(write.path, write.content.decode())
    config = load_project_config(tmp_path / "loadout/config.toml")
    assert [(policy.name, policy.harnesses) for policy in config.server_policies] == [
        ("docs", ("claude",))
    ]
    outputs = render_all(tmp_path)
    assert json.loads(str(outputs[claude]))["mcpServers"]["docs"] == claude_server
    assert json.loads(str(outputs[agy]))["mcpServers"] == {
        "local": {"command": "local-docs", "args": []}
    }


@pytest.mark.parametrize("scope", ["project", "global"])
def test_init_retains_native_directory_agents_and_versioned_skills(
    tmp_path: Path, fake_home: Path, scope: str
) -> None:
    native = tmp_path / ".agents" if scope == "project" else fake_home / ".gemini/config"
    agent = _write(native / "agents/probe/agent.md", "Native agent.\n").parent
    script = _write(agent / "scripts/check.sh", "Fixture script.\n")
    (agent / "check.sh").symlink_to(script)
    skill = _write(native / "skills/probe/1.0.0/SKILL.md", "Native skill.\n").parent.parent
    _write(skill / "1.0.0/notes.md", "Fixture notes.\n")

    plan = plan_migration(discover(tmp_path, scope=scope, harnesses=("antigravity",)))

    assert plan.complete, plan.issues
    assert {item.path: item.action for item in plan.originals} == {
        agent: "retain",
        skill: "retain",
    }
    assert f"{agent}: Antigravity directory agent and its dependencies stay in place." in plan.notes
    assert f"{skill}: Antigravity versioned skill and its dependencies stay in place." in plan.notes


def test_global_init_adopts_empty_antigravity_hooks(tmp_path: Path, fake_home: Path) -> None:
    hooks = _write(fake_home / ".gemini/config/hooks.json", "{}\n")

    plan = plan_migration(discover(tmp_path, scope="global", harnesses=("antigravity",)))

    assert plan.complete, plan.issues
    generated = {write.path: write.content for write in plan.generated_writes}
    assert json.loads(generated[hooks]) == {}


def test_global_init_preserves_unrelated_singular_permission_key(
    tmp_path: Path, fake_home: Path
) -> None:
    settings = _write(
        fake_home / ".gemini/antigravity-cli/settings.json",
        '{"permission":null,"permissions":{"deny":["command(git push)"]}}',
    )

    plan = plan_migration(discover(tmp_path, scope="global", harnesses=("antigravity",)))

    assert plan.complete, plan.issues
    source = {write.path.name: write.content for write in plan.source_writes}
    assert json.loads(source["antigravity.json"]) == {"permission": None}
    generated = {write.path: write.content for write in plan.generated_writes}
    assert json.loads(generated[settings])["permissions"]["deny"] == ["command(git push)"]


def test_global_init_limits_token_servers_to_their_original_harness(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        fake_home / ".claude.json",
        '{"mcpServers":{"docs":{"type":"http","url":"https://example.test/mcp",'
        '"headers":{"Authorization":"Bearer ${DOCS_TOKEN}"}}}}',
    )
    _write(
        fake_home / ".gemini/config/mcp_config.json",
        '{"mcpServers":{"local":{"command":"local-docs"}}}',
    )
    plan = plan_migration(discover(tmp_path, scope="global", harnesses=("claude", "antigravity")))
    assert plan.complete, plan.issues
    source = {write.path.name: write.content for write in plan.source_writes}
    assert tomllib.loads(source["loadout.toml"].decode())["servers"]["docs"] == {
        "harnesses": ["claude"]
    }
