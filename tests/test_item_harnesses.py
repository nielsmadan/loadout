"""`harnesses = [...]` on a named item: a server, skill, subagent or kit reaches only the
harnesses it lists, and the MCP rules naming a server go where the server goes."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from loadout.emit import render_global, render_project, render_project_detailed
from loadout.errors import LoadoutError
from loadout.kits import unrecord_hash, unrecorded_config
from loadout.manifest import load_manifest
from loadout.notices import collect_notices, project_notices
from loadout.output import Merged, Output
from loadout.project import load_project_config
from loadout.stealth_check import _renderer_notes, _stealth_notes
from loadout.stealth_documents import OwnedJson
from loadout.stealth_manifest import load_stealth_manifest
from loadout.stealth_preset import TargetFacts
from loadout.stealth_registry import RegisteredStealth
from loadout.stealth_render import render_stealth
from registration import register
from test_personal_tier import _personal, _project, _register, _stealth
from test_stealth_kits import kit_source

BELLHOP = '[bellhop]\ntransport = "stdio"\ncommand = "bellhop-relay"\n'
DOCS = '[docs]\ntransport = "stdio"\ncommand = "docs-mcp"\n'


def _write(root: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(text, encoding="utf-8")


def _json(outputs: dict[Path, Output], path: Path) -> dict[str, object]:
    output = outputs[path]
    assert isinstance(output, str)
    loaded: dict[str, object] = json.loads(output)
    return loaded


def test_a_limited_servers_team_rule_reaches_only_its_harnesses(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\n\n[servers.bellhop]\nharnesses = ["claude"]\n'
            ),
            "loadout/mcp.toml": BELLHOP + DOCS,
            "loadout/permissions.toml": '[mcp]\nallow = ["bellhop/ping", "docs/read"]\n',
        },
    )

    outputs = render_project(tmp_path)

    claude = _json(outputs, tmp_path / ".claude/settings.json")["permissions"]
    assert isinstance(claude, dict)
    assert claude["allow"] == ["mcp__bellhop__ping", "mcp__docs__read"]
    assert list(_json(outputs, tmp_path / ".mcp.json")["mcpServers"]) == ["bellhop", "docs"]
    opencode = _json(outputs, tmp_path / "opencode.json")
    permission = opencode["permission"]
    assert isinstance(permission, dict) and isinstance(opencode["mcp"], dict)
    assert [key for key in permission if key != "bash"] == ["docs_read"]
    assert list(opencode["mcp"]) == ["docs"]


JINA = '[jina]\ntransport = "http"\nurl = "https://mcp.jina.ai/v1"\n'
GLOBAL = (
    '[[source]]\nname = "s"\npath = "."\n\n'
    "[claude]\n\n[codex]\n\n[cursor]\n\n[droid]\n\n[opencode]\n\n"
    '[servers.bellhop]\nharnesses = ["claude"]\n'
)


def _document(output: Output) -> str:
    return output.document if isinstance(output, Merged) else str(output)


def _global_servers(outputs: dict[Path, Output], home: Path) -> dict[str, list[str]]:
    def names(relative: str, read: str) -> list[str]:
        text = _document(outputs[home / relative])
        if read == "toml":
            return list(tomllib.loads(text)["mcp_servers"])
        document = json.loads(text)
        return list(document["mcp" if read == "mcp" else "mcpServers"])

    return {
        "claude": names(".claude.json", "json"),
        "codex": names(".codex/config.toml", "toml"),
        "cursor": names(".cursor/mcp.json", "json"),
        "droid": names(".factory/mcp.json", "json"),
        "opencode": names(".config/opencode/opencode.json", "mcp"),
    }


def test_the_relay_reaches_only_claude_and_the_other_servers_reach_every_harness(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": GLOBAL,
            "mcp.toml": BELLHOP + DOCS + JINA,
            "permissions.toml": '[mcp]\nallow = ["bellhop/ping", "docs/read"]\n',
        },
    )
    register(tmp_path)

    outputs = render_global(tmp_path)

    assert _global_servers(outputs, fake_home) == {
        "claude": ["bellhop", "docs", "jina"],
        "codex": ["docs", "jina"],
        "cursor": ["docs", "jina"],
        "droid": ["docs", "jina"],
        "opencode": ["docs", "jina"],
    }
    claude = json.loads(_document(outputs[fake_home / ".claude/settings.json"]))
    assert claude["permissions"]["allow"] == ["mcp__bellhop__ping", "mcp__docs__read"]
    cursor = json.loads(_document(outputs[fake_home / ".cursor/cli-config.json"]))
    assert cursor["permissions"]["allow"] == ["Mcp(docs:read)"]


def test_a_global_server_limit_needs_an_active_mcp_slice(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": GLOBAL.replace('["claude"]', '["claude", "pi"]'),
            "mcp.toml": BELLHOP,
        },
    )
    with pytest.raises(
        LoadoutError, match=r"servers\.bellhop names harness\(es\) without an active mcp slice: pi"
    ):
        load_manifest(tmp_path / "loadout.toml")


def test_a_stealth_sources_limited_server_and_its_rule_skip_the_other_harnesses(
    tmp_path: Path,
) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[claude]\n\n[pi]\n\n[servers.bellhop]\nharnesses = ["claude"]\n',
        {
            "mcp.toml": BELLHOP + DOCS,
            "permissions.toml": '[mcp]\nallow = ["bellhop/ping", "docs/read"]\n',
        },
    )

    render = render_stealth(
        load_stealth_manifest(folder),
        "mine",
        tmp_path / "app",
        TargetFacts(agents_md=False, claude_md_on_path=False),
    )

    assert list(render.claude_servers) == ["bellhop", "docs"]
    pi = json.loads(str(render.files[tmp_path / "app/.pi/mcp.json"]))
    assert list(pi["mcpServers"]) == ["docs"]
    rules = json.loads(
        str(render.files[tmp_path / "app/.pi/extensions/pi-permission-system/config.json"])
    )
    assert [key for key in rules["permission"] if key.startswith("mcp__")] == ["mcp__docs__read"]


def test_a_personal_rule_naming_a_team_server_kept_from_a_harness_is_dropped_there(
    fake_home: Path,
) -> None:
    root = _project(
        fake_home / "work/app",
        '"claude", "pi"',
        {
            "mcp.toml": BELLHOP + DOCS,
            "config.toml": 'harnesses = ["claude", "pi"]\n\n[servers.bellhop]\nharnesses = ["claude"]\n',
        },
    )
    folder = _stealth(
        fake_home,
        "mine",
        root,
        "[claude]\n\n[pi]\n",
        {"permissions.toml": '[mcp]\nallow = ["bellhop/ping", "docs/read"]\n'},
    )
    _register(RegisteredStealth("mine", folder))

    outputs = render_project_detailed(root, _personal(root)).outputs

    claude = json.loads(_document(outputs[root / ".claude/settings.json"]))["permissions"]
    assert claude["allow"] == ["mcp__bellhop__ping", "mcp__docs__read"]
    pi = json.loads(_document(outputs[root / ".pi/extensions/pi-permission-system/config.json"]))
    assert [key for key in pi["permission"] if key.startswith("mcp__")] == ["mcp__docs__read"]


REVIEWER = "---\nname: reviewer\ndescription: Reviews.\n---\nReview.\n"
PLANNER = "---\nname: planner\ndescription: Plans.\n---\nPlan.\n"
DELEGATING = "---\nname: audit\ndescription: Audits.\nagent: reviewer\n---\nAudit.\n"


@pytest.mark.parametrize(
    ("relative", "text"),
    [
        ("loadout.toml", '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n'),
        ("loadout/config.toml", 'harnesses = ["claude"]\n\n'),
    ],
)
def test_the_old_skill_key_is_refused_naming_the_new_one(
    tmp_path: Path, relative: str, text: str
) -> None:
    _write(tmp_path, {relative: text + '[skills.review]\nagents = ["claude"]\n'})
    load = load_manifest if relative == "loadout.toml" else load_project_config
    with pytest.raises(LoadoutError, match=r"skills\.review: `agents` is now `harnesses`"):
        load(tmp_path / relative)


def test_a_limited_skill_reaches_only_its_harnesses(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "droid"]\n\n[skills.review]\nharnesses = ["droid"]\n'
            ),
            "loadout/skills/review/SKILL.md": "---\nname: review\ndescription: d\n---\nBody\n",
            "loadout/skills/other/SKILL.md": "---\nname: other\ndescription: d\n---\nBody\n",
        },
    )

    rendered = {str(path.relative_to(tmp_path)) for path in render_project(tmp_path)}

    assert {name for name in rendered if name.endswith("SKILL.md")} == {
        ".claude/skills/other/SKILL.md",
        ".factory/skills/other/SKILL.md",
        ".factory/skills/review/SKILL.md",
    }


def test_a_limited_subagent_renders_for_its_harnesses_only(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "codex"]\n\n[agents.reviewer]\nharnesses = ["claude"]\n'
            ),
            "loadout/agents/reviewer.md": REVIEWER,
            "loadout/agents/planner.md": PLANNER,
        },
    )

    rendered = {str(path.relative_to(tmp_path)) for path in render_project(tmp_path)}

    assert {name for name in rendered if "/agents/" in name} == {
        ".claude/agents/planner.md",
        ".claude/agents/reviewer.md",
        ".codex/agents/planner.toml",
    }


def test_a_global_subagent_limit_renders_for_its_harnesses_only(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n[pi]\n\n'
                '[agents.reviewer]\nharnesses = ["pi"]\n'
            ),
            "agents/reviewer.md": REVIEWER,
            "agents/planner.md": PLANNER,
        },
    )
    register(tmp_path)

    rendered = {
        str(path.relative_to(fake_home))
        for path in render_global(tmp_path)
        if "agents" in path.parts
    }

    assert rendered == {
        ".claude/agents/planner.md",
        ".pi/agent/agents/planner.md",
        ".pi/agent/agents/reviewer.md",
    }


def test_a_global_subagent_limit_needs_an_active_agents_slice(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\nagents = false\n\n'
                '[agents.reviewer]\nharnesses = ["claude"]\n'
            )
        },
    )
    with pytest.raises(
        LoadoutError, match=r"agents\.reviewer names harness\(es\) without an active agents slice"
    ):
        load_manifest(tmp_path / "loadout.toml")


def test_a_stealth_source_refuses_a_subagent_table(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[claude]\n\n[agents.reviewer]\nharnesses = ["claude"]\n',
    )
    with pytest.raises(LoadoutError, match=r"\[agents\.\*\] is refused"):
        load_stealth_manifest(folder)


def test_a_skill_handing_work_to_a_subagent_kept_from_one_of_its_harnesses_is_refused(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "codex"]\n\n[agents.reviewer]\nharnesses = ["claude"]\n'
            ),
            "loadout/agents/reviewer.md": REVIEWER,
            "loadout/skills/audit/SKILL.md": DELEGATING,
        },
    )
    with pytest.raises(LoadoutError, match="keeps from codex"):
        render_project(tmp_path)


KIT = {
    "loadout/kits/design/mcp.toml": '[figma]\ntransport = "stdio"\ncommand = "figma-mcp"\n',
    "loadout/kits/design/permissions.toml": '[mcp]\nallow = ["figma/*"]\n',
    "loadout/kits/design/skills/sketch/SKILL.md": "---\nname: sketch\ndescription: d\n---\nB\n",
    "loadout/mcp.toml": DOCS,
    "loadout/permissions.toml": '[mcp]\nask = ["figma/export", "docs/read"]\n',
}


def test_a_limited_kits_skill_server_and_rules_reach_only_its_harnesses(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\nkits = ["design"]\n\n'
                '[kit.design]\nharnesses = ["claude"]\n'
            ),
            **KIT,
        },
    )

    outputs = render_project(tmp_path)

    claude = _json(outputs, tmp_path / ".claude/settings.json")["permissions"]
    assert isinstance(claude, dict)
    assert (claude["allow"], claude["ask"]) == (
        ["mcp__figma__*"],
        ["mcp__figma__export", "mcp__docs__read"],
    )
    assert list(_json(outputs, tmp_path / ".mcp.json")["mcpServers"]) == ["figma", "docs"]
    opencode = _json(outputs, tmp_path / "opencode.json")
    permission = opencode["permission"]
    assert isinstance(permission, dict) and isinstance(opencode["mcp"], dict)
    # The kit's allow goes with its server; the project's ask for it stays, in case
    # OpenCode gets a figma server some other way.
    assert {key: value for key, value in permission.items() if key != "bash"} == {
        "figma_export": "ask",
        "docs_read": "ask",
    }
    assert list(opencode["mcp"]) == ["docs"]
    skills = {str(p.relative_to(tmp_path)) for p in outputs if p.name == "SKILL.md"}
    assert skills == {".claude/skills/sketch/SKILL.md"}


def test_a_projects_own_skill_replaces_a_limited_kits_and_reaches_every_harness(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\nkits = ["design"]\n\n'
                '[kit.design]\nharnesses = ["claude"]\n'
            ),
            **KIT,
            "loadout/skills/sketch/SKILL.md": "---\nname: sketch\ndescription: d\n---\nOwn\n",
        },
    )

    outputs = render_project(tmp_path)

    skills = {p.relative_to(tmp_path): outputs[p] for p in outputs if p.name == "SKILL.md"}
    assert set(skills) == {
        Path(".claude/skills/sketch/SKILL.md"),
        Path(".opencode/skills/sketch/SKILL.md"),
    }
    assert all("Own" in str(content) for content in skills.values())
    assert list(_json(outputs, tmp_path / ".mcp.json")["mcpServers"]) == ["figma", "docs"]


def test_a_limited_kit_with_instructions_is_refused_naming_the_document(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "codex"]\nkits = ["design"]\n\n'
                '[kit.design]\nharnesses = ["codex"]\n'
            ),
            "loadout/kits/design/instructions.md": "Design rules.\n",
        },
    )
    with pytest.raises(
        LoadoutError,
        match=r"leaves out claude, but the kit's instructions go into AGENTS\.md, which Claude",
    ):
        render_project(tmp_path)


def test_a_limited_kits_hooks_reach_only_its_harnesses(tmp_path: Path) -> None:
    hook = {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "k.sh"}]}]}
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["cursor", "droid"]\nkits = ["guard"]\n\n'
                '[kit.guard]\nharnesses = ["droid"]\n'
            ),
            "loadout/kits/guard/hooks.json": json.dumps(hook),
        },
    )

    rendered = {str(p.relative_to(tmp_path)) for p in render_project(tmp_path)}

    assert {".factory/hooks.json"} <= rendered
    assert ".cursor/hooks.json" not in rendered


def test_a_kit_table_limiting_an_unlisted_kit_is_refused(tmp_path: Path) -> None:
    _write(tmp_path, {"loadout/config.toml": 'harnesses = ["claude"]\n\n[kit.x]\nharnesses = []\n'})
    with pytest.raises(LoadoutError, match=r"\[kit\.x\] is for a kit this project does not list"):
        load_project_config(tmp_path / "loadout/config.toml")


def test_switching_a_kit_to_linked_keeps_its_harness_limit(tmp_path: Path) -> None:
    config = (
        'harnesses = ["claude", "codex"]\nkits = ["design"]\n\n'
        '[kit.design]\nvendored = "abc"\nharnesses = ["claude"]\n'
    )
    _write(tmp_path, {"loadout/config.toml": config})

    unrecord_hash(tmp_path, "design")

    parsed = load_project_config(tmp_path / "loadout/config.toml")
    assert (parsed.vendored, parsed.kit_harnesses) == ((), (("design", ("claude",)),))


def test_switching_an_unlimited_kit_to_linked_drops_its_table(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": 'harnesses = ["claude"]\nkits = ["d"]\n\n[kit.d]\nvendored = "a"\n'
        },
    )

    unrecord_hash(tmp_path, "d")

    assert "[kit" not in (tmp_path / "loadout/config.toml").read_text()


def _stealth_with_kit(
    home: Path, target: Path, kit_table: str, files: dict[str, str] | None = None
) -> Path:
    folder = _stealth(home, "mine", target, "[claude]\n\n[pi]\n\n" + kit_table, files)
    manifest = folder / "loadout.toml"
    text = manifest.read_text(encoding="utf-8")
    assert text.startswith("[stealth]\n")
    manifest.write_text(
        text.replace("[stealth]\n", '[stealth]\nkits = ["mobile-app"]\n', 1), encoding="utf-8"
    )
    return folder


def test_a_stealth_sources_limited_kit_reaches_only_its_harnesses(
    fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kit_source(fake_home, monkeypatch)
    target = tmp_path / "app"
    folder = _stealth_with_kit(
        fake_home,
        target,
        '[kit.mobile-app]\nharnesses = ["claude"]\n',
        {"permissions.toml": '[mcp]\nallow = ["device/read", "own/read"]\n'},
    )

    render = render_stealth(
        load_stealth_manifest(folder),
        "mine",
        target,
        TargetFacts(agents_md=False, claude_md_on_path=False),
    )
    files = {str(path.relative_to(target)): output for path, output in render.files.items()}

    assert "Kit mobile rules." in str(files["CLAUDE.local.md"])
    assert list(render.claude_servers) == ["device", "docs"]
    assert ".claude/skills/kit-only/SKILL.md" in files
    assert sorted(name for name in files if name.startswith(".pi/")) == [
        ".pi/extensions/pi-permission-system/config.json"
    ]
    pi = json.loads(str(files[".pi/extensions/pi-permission-system/config.json"]))
    assert [key for key in pi["permission"] if key.startswith("mcp__")] == ["mcp__own__read"]
    owned = files[".claude/settings.local.json"]
    assert isinstance(owned, OwnedJson)
    assert dict(owned.rules)[("permissions", "allow")] == (
        "Bash(agent-device:*)",
        "Bash(agent-device-info:*)",
        "mcp__device__read",
        "mcp__own__read",
    )


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('[kit.mobile-app]\nvendored = "abc"\n', r"\[kit\.mobile-app\] vendored is refused"),
        ('[kit.other]\nharnesses = ["claude"]\n', r"\[kit\.other\] limits a kit this stealth"),
        ('[kit.mobile-app]\nharnesses = ["codex"]\n', r"\[kit\.mobile-app\] names harness\(es\)"),
    ],
)
def test_a_stealth_kit_table_takes_only_harnesses_for_a_linked_kit(
    fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, table: str, message: str
) -> None:
    kit_source(fake_home, monkeypatch)
    folder = _stealth_with_kit(fake_home, tmp_path / "app", table)
    with pytest.raises(LoadoutError, match=message):
        load_stealth_manifest(folder)


def test_a_limited_server_keeps_its_deny_and_loses_its_allow_elsewhere(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\n\n[servers.bellhop]\nharnesses = ["claude"]\n'
            ),
            "loadout/mcp.toml": BELLHOP,
            "loadout/permissions.toml": (
                '[mcp]\nallow = ["bellhop/ping"]\ndeny = ["bellhop/delete"]\n'
            ),
        },
    )

    outputs = render_project(tmp_path)

    permission = _json(outputs, tmp_path / "opencode.json")["permission"]
    assert isinstance(permission, dict)
    assert {key: value for key, value in permission.items() if key != "bash"} == {
        "bellhop_delete": "deny"
    }
    claude = _json(outputs, tmp_path / ".claude/settings.json")["permissions"]
    assert isinstance(claude, dict)
    assert (claude["allow"], claude["deny"]) == (["mcp__bellhop__ping"], ["mcp__bellhop__delete"])


def test_a_server_limit_follows_the_name_it_renders_under(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\n\n'
                '[servers.bellhop]\nname = "relay"\nharnesses = ["claude"]\n'
            ),
            "loadout/mcp.toml": BELLHOP + DOCS,
            "loadout/permissions.toml": '[mcp]\nallow = ["relay/ping", "docs/read"]\n',
        },
    )

    outputs = render_project(tmp_path)

    assert list(_json(outputs, tmp_path / ".mcp.json")["mcpServers"]) == ["relay", "docs"]
    opencode = _json(outputs, tmp_path / "opencode.json")
    assert isinstance(opencode["mcp"], dict) and isinstance(opencode["permission"], dict)
    assert list(opencode["mcp"]) == ["docs"]
    assert [key for key in opencode["permission"] if key != "bash"] == ["docs_read"]


def test_a_personal_source_for_claude_leaves_the_team_rules_of_pi_alone(fake_home: Path) -> None:
    root = _project(
        fake_home / "work/app",
        '"claude", "pi"',
        {"permissions.toml": '[mcp]\nallow = ["foo/read"]\n'},
    )
    folder = _stealth(
        fake_home,
        "mine",
        root,
        "[claude]\n",
        {
            "mcp.toml": '[foo]\ntransport = "stdio"\ncommand = "foo-mcp"\n',
            "permissions.toml": '[mcp]\nallow = ["foo/write"]\n',
        },
    )
    _register(RegisteredStealth("mine", folder))

    outputs = render_project_detailed(root, _personal(root)).outputs

    claude = json.loads(_document(outputs[root / ".claude/settings.json"]))["permissions"]
    assert claude["allow"] == ["mcp__foo__read", "mcp__foo__write"]
    pi = json.loads(_document(outputs[root / ".pi/extensions/pi-permission-system/config.json"]))
    assert [key for key in pi["permission"] if key.startswith("mcp__")] == ["mcp__foo__read"]


def test_a_personal_sources_own_server_limit_keeps_the_server_and_not_its_deny_from_pi(
    fake_home: Path,
) -> None:
    root = _project(fake_home / "work/app", '"claude", "pi"')
    folder = _stealth(
        fake_home,
        "mine",
        root,
        '[claude]\n\n[pi]\n\n[servers.docs]\nharnesses = ["claude"]\n',
        {
            "mcp.toml": DOCS + BELLHOP,
            "permissions.toml": '[mcp]\nallow = ["docs/write"]\ndeny = ["docs/read"]\n',
        },
    )
    _register(RegisteredStealth("mine", folder))

    outputs = render_project_detailed(root, _personal(root)).outputs

    assert list(json.loads(str(outputs[root / ".pi/mcp.json"]))["mcpServers"]) == ["bellhop"]
    pi = json.loads(_document(outputs[root / ".pi/extensions/pi-permission-system/config.json"]))
    assert {k: v for k, v in pi["permission"].items() if k.startswith("mcp__")} == {
        "mcp__docs__read": "deny"
    }


def test_a_kit_limited_to_every_harness_brings_its_instructions(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "codex"]\nkits = ["design"]\n\n'
                '[kit.design]\nharnesses = ["claude", "codex"]\n'
            ),
            "loadout/kits/design/instructions.md": "Design rules.\n",
        },
    )

    outputs = render_project(tmp_path)

    assert "Design rules." in str(outputs[tmp_path / "AGENTS.md"])


def test_a_kit_limited_to_no_harness_brings_no_instructions(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["codex"]\nkits = ["base", "design"]\n\n[kit.design]\nharnesses = []\n'
            ),
            "loadout/kits/base/instructions.md": "Base rules.\n",
            "loadout/kits/design/instructions.md": "Design rules.\n",
        },
    )

    document = str(render_project(tmp_path)[tmp_path / "AGENTS.md"])

    assert "Base rules." in document
    assert "Design rules." not in document


def test_a_limited_kits_instructions_without_claude_name_agents_md(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["codex", "opencode"]\nkits = ["design"]\n\n'
                '[kit.design]\nharnesses = ["codex"]\n'
            ),
            "loadout/kits/design/instructions.md": "Design rules.\n",
        },
    )
    with pytest.raises(LoadoutError, match=r"go into AGENTS\.md, and codex, opencode all read it"):
        render_project(tmp_path)


def test_limiting_the_skill_like_its_subagent_renders_it(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "codex"]\n\n[agents.reviewer]\nharnesses = ["claude"]\n'
                '\n[skills.audit]\nharnesses = ["claude"]\n'
            ),
            "loadout/agents/reviewer.md": REVIEWER,
            "loadout/skills/audit/SKILL.md": DELEGATING,
        },
    )

    rendered = {str(path.relative_to(tmp_path)) for path in render_project(tmp_path)}

    assert {name for name in rendered if "audit" in name or "reviewer" in name} == {
        ".claude/agents/reviewer.md",
        ".claude/skills/audit/SKILL.md",
    }


def test_the_subagent_refusal_names_an_aliased_skill_by_its_table(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "codex"]\n\n[agents.reviewer]\nharnesses = ["claude"]\n'
                '\n[skills.audit]\nname = "check"\n'
            ),
            "loadout/agents/reviewer.md": REVIEWER,
            "loadout/skills/audit/SKILL.md": DELEGATING,
        },
    )
    with pytest.raises(
        LoadoutError,
        match=r"add them to \[agents\.reviewer\] harnesses, or limit the skill with "
        r"\[skills\.audit\] harnesses",
    ):
        render_project(tmp_path)


def test_a_global_skill_handing_work_to_a_kept_subagent_is_refused(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n[pi]\n\n'
                '[agents.reviewer]\nharnesses = ["claude"]\n'
            ),
            "agents/reviewer.md": REVIEWER,
            "skills/audit/SKILL.md": DELEGATING,
        },
    )
    register(tmp_path)
    with pytest.raises(LoadoutError, match="keeps from pi"):
        render_global(tmp_path)


@pytest.mark.parametrize(
    ("block", "message"),
    [
        ('agents = ["claude"]\n', r"skills\.review: `agents` is now `harnesses`; rename the key"),
        (
            'agents = ["claude"]\nharnesses = ["claude"]\n',
            r"skills\.review: `agents` is now `harnesses`; remove `agents`",
        ),
    ],
)
def test_a_stealth_source_refuses_the_old_skill_key(
    tmp_path: Path, block: str, message: str
) -> None:
    folder = _stealth(tmp_path, "mine", tmp_path / "app", "[claude]\n\n[skills.review]\n" + block)
    with pytest.raises(LoadoutError, match=message):
        load_stealth_manifest(folder)


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ('[servers.x]\nharnesses = ["pi"]\n', r"servers\.x names harness\(es\) this project"),
        ('[agents.x]\nharnesses = ["pi"]\n', r"agents\.x names harness\(es\) this project"),
        ('[kit.k]\nharnesses = ["pi"]\n', r"\[kit\.k\] names harness\(es\) this project"),
        ("[agents.x]\n", r"agents\.x is empty; set 'harnesses'"),
        ('[agents.x]\nmodel = "m"\n', r"agents\.x: unrecognised key\(s\) model"),
        ("[kit.k]\n", r"\[kit\.k\] is empty; set 'vendored' or 'harnesses'"),
        (
            '[kit.k]\npath = "p"\n',
            r"\[kit\.k\] has unrecognised key\(s\) path; 'vendored' and 'harnesses' are",
        ),
        ('[kit.k]\nharnesses = "claude"\n', r"\[kit\.k\] harnesses must be a list"),
    ],
)
def test_a_project_refuses_an_item_table_it_cannot_honour(
    tmp_path: Path, table: str, message: str
) -> None:
    path = tmp_path / "loadout/config.toml"
    _write(tmp_path, {"loadout/config.toml": f'harnesses = ["claude"]\nkits = ["k"]\n\n{table}'})
    with pytest.raises(LoadoutError, match=message) as raised:
        load_project_config(path)
    assert str(raised.value).count(str(path)) == 1


def test_a_project_limit_on_a_server_nothing_defines_is_refused(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude"]\n\n[servers.belhop]\nharnesses = ["claude"]\n'
            ),
            "loadout/mcp.toml": BELLHOP,
        },
    )
    with pytest.raises(LoadoutError, match=r"servers\.belhop\.harnesses limits a server"):
        render_project(tmp_path)


def test_a_global_limit_on_a_server_nothing_defines_is_refused(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        tmp_path,
        {"loadout.toml": GLOBAL.replace("servers.bellhop", "servers.belhop"), "mcp.toml": BELLHOP},
    )
    register(tmp_path)
    with pytest.raises(LoadoutError, match=r"servers\.belhop\.harnesses limits a server no"):
        render_global(tmp_path)


def test_a_project_limit_on_a_subagent_nothing_defines_is_refused(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude"]\n\n[agents.reviwer]\nharnesses = ["claude"]\n'
            ),
            "loadout/agents/reviewer.md": REVIEWER,
        },
    )
    with pytest.raises(LoadoutError, match=r"agents\.reviwer\.harnesses limits a subagent"):
        render_project(tmp_path)


def test_a_limited_kits_skill_hiding_an_earlier_kits_copy_is_refused(tmp_path: Path) -> None:
    sketch = "---\nname: sketch\ndescription: d\n---\nB\n"
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\nkits = ["base", "design"]\n\n'
                '[kit.design]\nharnesses = ["claude"]\n'
            ),
            "loadout/kits/base/skills/sketch/SKILL.md": sketch,
            "loadout/kits/design/skills/sketch/SKILL.md": sketch,
        },
    )
    with pytest.raises(
        LoadoutError,
        match=r"\[kit\.base\] and \[kit\.design\] both ship the skill sketch; .* keep it from opencode",
    ):
        render_project(tmp_path)


@pytest.mark.parametrize(
    ("limit", "enabled"),
    [
        ('["claude"]', ["lint@official"]),
        ('["claude", "droid"]', ["lint@official", "review@official"]),
    ],
)
def test_a_limited_kits_plugins_reach_only_its_harnesses(
    tmp_path: Path, limit: str, enabled: list[str]
) -> None:
    def plugins(name: str) -> str:
        return json.dumps(
            {
                "marketplaces": {"official": {"source": {"source": "github", "repo": "o/m"}}},
                "plugins": {name: {"marketplace": "official"}},
            }
        )

    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "droid"]\nkits = ["base", "extra"]\n\n'
                f"[kit.extra]\nharnesses = {limit}\n"
            ),
            "loadout/kits/base/plugins.json": plugins("lint"),
            "loadout/kits/extra/plugins.json": plugins("review"),
        },
    )

    settings = _json(render_project(tmp_path), tmp_path / ".factory/settings.json")

    assert settings["enabledPlugins"] == dict.fromkeys(enabled, True)


def test_a_hand_written_target_gets_its_renderers_harness_view(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n'
                '[permissions.extra]\noutput = "out/servers.toml"\nrender = "codex-servers"\n\n'
                '[servers.bellhop]\nharnesses = ["claude"]\n'
            ),
            "mcp.toml": BELLHOP + DOCS,
        },
    )
    register(tmp_path)

    outputs = render_global(tmp_path)

    assert list(tomllib.loads(str(outputs[tmp_path / "out/servers.toml"]))["mcp_servers"]) == [
        "docs"
    ]


def test_a_global_profile_merges_subagent_tables_by_name(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n[pi]\n\n'
                '[agents.reviewer]\nharnesses = ["claude"]\n'
            ),
            "work.toml": 'extends = "loadout"\n\n[agents.planner]\nharnesses = ["pi"]\n',
        },
    )

    policies = load_manifest(tmp_path / "work.toml").agent_policies

    assert [(policy.name, policy.harnesses) for policy in policies] == [
        ("reviewer", ("claude",)),
        ("planner", ("pi",)),
    ]


def test_switching_an_inline_kit_table_to_linked_refuses_before_any_change(
    tmp_path: Path,
) -> None:
    config = (
        'harnesses = ["claude", "codex"]\nkits = ["design"]\n\n'
        '[kit]\ndesign = { vendored = "abc", harnesses = ["claude"] }\n'
    )
    _write(tmp_path, {"loadout/config.toml": config})

    with pytest.raises(LoadoutError, match="inline"):
        unrecorded_config(tmp_path, "design")
    assert (tmp_path / "loadout/config.toml").read_text() == config


def _notices(root: Path) -> list[str]:
    return [notice.render() for notice in project_notices(root, {})]


@pytest.mark.parametrize(
    ("limit", "noted"), [('["claude"]', True), ('["claude", "cursor"]', False)]
)
def test_a_limit_cursor_reads_around_through_claude_is_noted(
    tmp_path: Path, limit: str, noted: bool
) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                f'harnesses = ["claude", "cursor"]\n\n[agents.reviewer]\nharnesses = {limit}\n'
            ),
            "loadout/agents/reviewer.md": REVIEWER,
        },
    )

    note = (
        "cursor.agents: the subagent reviewer reaches Claude and not Cursor, but Cursor reads "
        "Claude's subagents while its third-party imports are on, as they are by default, so "
        "it gets it anyway; see docs/reference/cursor.md#third-party-imports"
    )
    assert (note in _notices(tmp_path)) is noted


def test_a_server_limit_devin_reads_around_through_claude_is_noted(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "devin"]\n\n[servers.bellhop]\nharnesses = ["claude"]\n'
            ),
            "loadout/mcp.toml": BELLHOP,
        },
    )

    assert any(
        line.startswith("devin.mcp: the MCP server bellhop reaches Claude and not Devin")
        for line in _notices(tmp_path)
    )


def test_a_codex_skill_other_harnesses_read_is_noted(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["codex", "opencode"]\n\n[skills.review]\nharnesses = ["codex"]\n'
            ),
            "loadout/skills/review/SKILL.md": "---\nname: review\ndescription: d\n---\nBody\n",
        },
    )

    assert (
        "codex.skills: the skill review is written to .agents/skills for Codex, and OpenCode "
        "reads that folder too, although the skill's harnesses leave it out; list it in "
        "[skills.review] harnesses, or leave Codex out"
    ) in _notices(tmp_path)


@pytest.mark.parametrize(("limit", "races"), [("", True), ('harnesses = ["claude"]\n', False)])
def test_the_skill_race_notice_follows_a_kit_limit(tmp_path: Path, limit: str, races: bool) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\nkits = ["design"]\n\n'
                + (f"[kit.design]\n{limit}" if limit else "")
            ),
            "loadout/kits/design/skills/sketch/SKILL.md": (
                "---\nname: sketch\ndescription: d\n---\nB\n"
            ),
        },
    )

    found = any("picks between the two copies" in line for line in _notices(tmp_path))

    assert found is races


def test_a_stealth_limit_on_a_server_nothing_defines_is_refused(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[claude]\n\n[servers.belhop]\nharnesses = ["claude"]\n',
        {"mcp.toml": BELLHOP},
    )
    with pytest.raises(LoadoutError, match=r"servers\.belhop\.harnesses limits a server"):
        _ = load_stealth_manifest(folder).servers


def test_codex_gets_no_policy_for_a_server_it_does_not_get(tmp_path: Path, fake_home: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n[codex]\n\n'
                '[servers.bellhop]\nharnesses = ["claude"]\n'
            ),
            "mcp.toml": BELLHOP + DOCS,
            "permissions.toml": '[mcp]\nask = ["bellhop/send", "docs/read"]\n',
        },
    )
    register(tmp_path)

    outputs = render_global(tmp_path)

    codex = tomllib.loads(_document(outputs[fake_home / ".codex/config.toml"]))["mcp_servers"]
    assert list(codex) == ["docs"]
    assert codex["docs"]["tools"]["read"]["approval_mode"] == "prompt"
    claude = json.loads(_document(outputs[fake_home / ".claude/settings.json"]))["permissions"]
    assert claude["ask"] == ["mcp__bellhop__send", "mcp__docs__read"]
    assert (
        "codex.mcp: deny and ask rules for the MCP server bellhop are not written for Codex, "
        "which does not get the server and keeps a server's approval rules in its definition"
    ) in [notice.render() for notice in collect_notices(tmp_path, environ={})]


def test_claude_keeps_no_allow_for_a_personal_server_refused_for_clashing(
    fake_home: Path,
) -> None:
    root = _project(
        fake_home / "work/app",
        '"claude", "codex"',
        {
            "mcp.toml": '[foo]\ntransport = "stdio"\ncommand = "team-foo"\n' + DOCS,
            "permissions.toml": '[mcp]\nallow = ["docs/read"]\n',
            "config.toml": 'harnesses = ["claude", "codex"]\n\n[servers.foo]\nharnesses = ["codex"]\n',
        },
    )
    folder = _stealth(
        fake_home,
        "mine",
        root,
        "[claude]\n",
        {
            "mcp.toml": '[foo]\ntransport = "stdio"\ncommand = "my-foo"\n',
            "permissions.toml": '[mcp]\nallow = ["foo/write"]\n',
        },
    )
    _register(RegisteredStealth("mine", folder))

    render = render_project_detailed(root, _personal(root))

    claude = json.loads(_document(render.outputs[root / ".claude/settings.json"]))
    assert claude["permissions"]["allow"] == ["mcp__docs__read"]
    assert any("foo" in refusal for refusal in render.report.refusals)


def test_a_later_kit_limited_to_every_harness_takes_the_skill_from_an_earlier_one(
    tmp_path: Path,
) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\nkits = ["base", "design"]\n\n'
                '[kit.design]\nharnesses = ["claude", "opencode"]\n'
            ),
            "loadout/kits/base/skills/sketch/SKILL.md": "---\nname: sketch\ndescription: d\n---\nB\n",
            "loadout/kits/design/skills/sketch/SKILL.md": (
                "---\nname: sketch\ndescription: d\n---\nDesign\n"
            ),
        },
    )

    outputs = render_project(tmp_path)

    skills = {p.relative_to(tmp_path): str(outputs[p]) for p in outputs if p.name == "SKILL.md"}
    assert set(skills) == {
        Path(".claude/skills/sketch/SKILL.md"),
        Path(".opencode/skills/sketch/SKILL.md"),
    }
    assert all("Design" in text for text in skills.values())


def test_a_limit_table_whose_alias_lands_on_another_server_is_refused(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude"]\n\n[servers.belhop]\nname = "docs"\n'
                'harnesses = ["claude"]\n'
            ),
            "loadout/mcp.toml": BELLHOP + DOCS,
        },
    )
    with pytest.raises(LoadoutError, match=r"servers\.belhop\.harnesses limits a server"):
        render_project(tmp_path)


def test_a_limit_on_a_skill_nothing_defines_is_refused(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude"]\n\n[skills.sketc]\nharnesses = ["claude"]\n'
            ),
            "loadout/skills/sketch/SKILL.md": "---\nname: sketch\ndescription: d\n---\nB\n",
        },
    )
    with pytest.raises(LoadoutError, match=r"skills\.sketc\.harnesses limits a skill"):
        render_project(tmp_path)


def test_a_global_limit_on_a_subagent_nothing_defines_is_refused(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n[pi]\n\n'
                '[agents.reviwer]\nharnesses = ["claude"]\n'
            ),
            "agents/reviewer.md": REVIEWER,
        },
    )
    register(tmp_path)
    with pytest.raises(LoadoutError, match=r"agents\.reviwer\.harnesses limits a subagent"):
        render_global(tmp_path)


def test_a_project_without_devin_never_reads_its_devin_settings(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": 'harnesses = ["claude"]\n',
            "loadout/settings/devin.json": "{ not json",
        },
    )

    assert project_notices(tmp_path, {}) == ()


def test_a_server_limit_on_a_kits_server_is_honoured(tmp_path: Path) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "opencode"]\nkits = ["design"]\n\n'
                '[servers.figma]\nharnesses = ["claude"]\n'
            ),
            "loadout/kits/design/mcp.toml": KIT["loadout/kits/design/mcp.toml"],
            "loadout/mcp.toml": DOCS,
        },
    )

    outputs = render_project(tmp_path)

    assert list(_json(outputs, tmp_path / ".mcp.json")["mcpServers"]) == ["figma", "docs"]
    opencode = _json(outputs, tmp_path / "opencode.json")
    assert isinstance(opencode["mcp"], dict)
    assert list(opencode["mcp"]) == ["docs"]


def test_a_hand_written_server_target_counts_as_an_mcp_slice(
    tmp_path: Path, fake_home: Path
) -> None:
    _write(
        tmp_path,
        {
            "loadout.toml": (
                '[[source]]\nname = "s"\npath = "."\n\n[claude]\n\n'
                '[permissions.extra]\noutput = "out/servers.toml"\nrender = "codex-servers"\n\n'
                '[servers.bellhop]\nharnesses = ["claude", "codex"]\n'
            ),
            "mcp.toml": BELLHOP + DOCS,
        },
    )
    register(tmp_path)

    outputs = render_global(tmp_path)

    assert list(tomllib.loads(str(outputs[tmp_path / "out/servers.toml"]))["mcp_servers"]) == [
        "bellhop",
        "docs",
    ]


def test_a_stealth_kit_table_error_names_the_manifest_once(
    fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kit_source(fake_home, monkeypatch)
    folder = _stealth_with_kit(fake_home, tmp_path / "app", '[kit.mobile-app]\nharnesses = "x"\n')
    with pytest.raises(
        LoadoutError, match=r"\[kit\.mobile-app\] harnesses must be a list"
    ) as raised:
        load_stealth_manifest(folder)
    assert str(raised.value).count(str(folder / "loadout.toml")) == 1


def test_a_stealth_check_notes_a_limit_cursor_reads_around(
    fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    kit_source(fake_home, monkeypatch)
    folder = _stealth(
        fake_home,
        "mine",
        tmp_path / "app",
        "[claude]\n\n[cursor]\n\n" + '[kit.mobile-app]\nharnesses = ["claude"]\n',
    )
    manifest = folder / "loadout.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        text.replace("[stealth]\n", '[stealth]\nkits = ["mobile-app"]\n', 1), encoding="utf-8"
    )

    notes = _renderer_notes(load_stealth_manifest(folder), {})

    assert any(
        note.startswith("cursor.instructions: [kit.mobile-app]'s instructions reaches Claude")
        for note in notes
    )


@pytest.mark.parametrize(
    ("limit", "noted"), [("", True), ('[kit.mobile-app]\nharnesses = ["claude"]\n', False)]
)
def test_a_stealth_checks_renderer_notes_follow_a_kit_limit(
    fake_home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: str, noted: bool
) -> None:
    kit_source(fake_home, monkeypatch)
    rules = fake_home / "ac" / "loadout" / "kits" / "permissions" / "mobile.toml"
    rules.write_text('[shell]\nallow = ["git *"]\n', encoding="utf-8")
    folder = _stealth(fake_home, "mine", tmp_path / "app", "[claude]\n\n[droid]\n\n" + limit)
    manifest = folder / "loadout.toml"
    text = manifest.read_text(encoding="utf-8")
    manifest.write_text(
        text.replace("[stealth]\n", '[stealth]\nkits = ["mobile-app"]\n', 1), encoding="utf-8"
    )

    notes = _renderer_notes(load_stealth_manifest(folder), {})

    assert any(n.startswith("droid.") and "glob 'git *'" in n for n in notes) is noted


def test_a_stealth_check_reports_a_refusal_instead_of_failing(tmp_path: Path) -> None:
    folder = _stealth(
        tmp_path,
        "mine",
        tmp_path / "app",
        '[claude]\n\n[servers.belhop]\nharnesses = ["claude"]\n',
        {"mcp.toml": BELLHOP},
    )

    notes, errors = _stealth_notes(load_stealth_manifest(folder), (), (), {})

    assert notes == ()
    assert len(errors) == 1 and "servers.belhop.harnesses limits a server" in errors[0]


@pytest.mark.parametrize(
    ("environ", "readers"),
    [({}, "Cursor, OpenCode read"), ({"OPENCODE_DISABLE_EXTERNAL_SKILLS": "1"}, "Cursor reads")],
)
def test_the_shared_folder_note_follows_opencodes_external_skills_flag(
    tmp_path: Path, environ: dict[str, str], readers: str
) -> None:
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["codex", "cursor", "opencode"]\n\n'
                '[skills.review]\nharnesses = ["codex"]\n'
            ),
            "loadout/skills/review/SKILL.md": "---\nname: review\ndescription: d\n---\nBody\n",
        },
    )

    lines = [notice.render() for notice in project_notices(tmp_path, environ)]

    assert any(f"for Codex, and {readers} that folder too" in line for line in lines)


@pytest.mark.parametrize(("own", "noted"), [(False, True), (True, False)])
def test_the_cursor_note_follows_the_skill_that_renders(
    tmp_path: Path, own: bool, noted: bool
) -> None:
    sketch = "---\nname: sketch\ndescription: d\n---\nB\n"
    _write(
        tmp_path,
        {
            "loadout/config.toml": (
                'harnesses = ["claude", "cursor"]\nkits = ["design"]\n\n'
                '[kit.design]\nharnesses = ["claude"]\n'
            ),
            "loadout/kits/design/skills/sketch/SKILL.md": sketch,
            **({"loadout/skills/sketch/SKILL.md": sketch} if own else {}),
        },
    )

    found = any(
        line.startswith("cursor.skills: the skill sketch reaches Claude and not Cursor")
        for line in _notices(tmp_path)
    )

    assert found is noted


def test_a_personal_source_whose_rules_all_drop_out_contributes_nothing(fake_home: Path) -> None:
    root = _project(fake_home / "work/app", '"pi"')
    folder = _stealth(
        fake_home,
        "mine",
        root,
        '[claude]\n\n[pi]\n\n[servers.docs]\nharnesses = ["claude"]\n',
        {"mcp.toml": DOCS, "permissions.toml": '[mcp]\nallow = ["docs/write"]\n'},
    )
    _register(RegisteredStealth("mine", folder))

    render = render_project_detailed(root, _personal(root))

    assert render.report.contributors == ()
    assert render.outputs == render.team
