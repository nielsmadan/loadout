"""A profile leaves a named item out with `harnesses = []`: under that profile the skill,
server or subagent reaches no harness, and the default profile keeps it."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from loadout.emit import render_global
from loadout.errors import LoadoutError
from loadout.output import Merged, Output
from registration import register

SOURCE = '[[source]]\nname = "s"\npath = "."\n\n[claude]\n'
SKILL = "---\nname: {0}\ndescription: d\n---\nBody\n"
AGENT = "---\nname: {0}\ndescription: d\n---\nBody\n"
SERVERS = (
    '[docs]\ntransport = "stdio"\ncommand = "docs-mcp"\n\n'
    '[jira]\ntransport = "stdio"\ncommand = "jira-mcp"\n'
)


def _source(root: Path, profile: str, default: str = "") -> None:
    files = {
        "loadout.toml": SOURCE + default,
        "focused.toml": f'extends = "default"\n\n{profile}',
        "skills/plan/SKILL.md": SKILL.format("plan"),
        "skills/review/SKILL.md": SKILL.format("review"),
        "agents/planner.md": AGENT.format("planner"),
        "agents/reviewer.md": AGENT.format("reviewer"),
        "mcp.toml": SERVERS,
    }
    for relative, text in files.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text, encoding="utf-8")
    register(root)


def _named(outputs: dict[Path, Output], home: Path, folder: str) -> set[str]:
    base = home / ".claude" / folder
    return {path.relative_to(base).parts[0] for path in outputs if path.is_relative_to(base)}


def _servers(outputs: dict[Path, Output], home: Path) -> list[str]:
    output = outputs[home / ".claude.json"]
    document = json.loads(output.document if isinstance(output, Merged) else str(output))
    return list(document["mcpServers"])


def test_a_profile_leaves_a_skill_out_and_keeps_the_defaults_other_skill_tables(
    tmp_path: Path, fake_home: Path
) -> None:
    _source(tmp_path, "[skills.review]\nharnesses = []\n", '\n[skills.plan]\nname = "planning"\n')

    assert _named(render_global(tmp_path, "focused"), fake_home, "skills") == {"planning"}
    assert _named(render_global(tmp_path), fake_home, "skills") == {"planning", "review"}


def test_a_profile_leaves_a_server_out(tmp_path: Path, fake_home: Path) -> None:
    _source(tmp_path, "[servers.jira]\nharnesses = []\n")

    assert _servers(render_global(tmp_path, "focused"), fake_home) == ["docs"]
    assert _servers(render_global(tmp_path), fake_home) == ["docs", "jira"]


def test_a_profile_leaves_a_subagent_out(tmp_path: Path, fake_home: Path) -> None:
    _source(tmp_path, "[agents.reviewer]\nharnesses = []\n")

    assert _named(render_global(tmp_path, "focused"), fake_home, "agents") == {"planner.md"}
    assert _named(render_global(tmp_path), fake_home, "agents") == {"planner.md", "reviewer.md"}


@pytest.mark.parametrize("path", ["skills.review", "servers.jira", "agents.reviewer"])
def test_removing_a_table_the_default_lacks_names_the_way_to_leave_it_out(
    tmp_path: Path, fake_home: Path, path: str
) -> None:
    _source(tmp_path, f'remove = ["{path}"]\n')

    with pytest.raises(LoadoutError, match=rf"set `\[{re.escape(path)}\] harnesses = \[\]`"):
        render_global(tmp_path, "focused")
