from __future__ import annotations

import json
from pathlib import Path

import pytest

import loadout
from loadout.discovery import discover
from loadout.emit import render_all
from loadout.errors import LoadoutError
from loadout.extract import extract, extract_value
from loadout.files import check_all
from loadout.migration import plan_migration
from loadout.notices import collect_notices
from loadout.permissions.renderers import RENDERERS, DocumentJsonSpec, MergedJsonSpec
from loadout.permissions.rules import Rules
from loadout.servers import Server
from loadout.stealth_manifest import load_stealth_manifest
from loadout.stealth_preset import NO_FACTS
from loadout.stealth_render import render_stealth
from registration import register
from render_helpers import write_all

HOOKS = {
    "gate": {
        "enabled": False,
        "PreToolUse": [{"matcher": "run_command", "hooks": [{"command": "./check.sh"}]}],
        "Stop": [{"command": "./finish.sh", "timeout": 10}],
    }
}
SKILL = '---\nname: probe\ndescription: "Probe."\n---\n'
AGENT = "---\nname: probe\ndescription: Probe.\nmodel: pro\n---\nCheck the output.\n"


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_permissions_render_and_extract_without_widening_exact_allows() -> None:
    spec = RENDERERS["antigravity"]
    assert isinstance(spec, MergedJsonSpec)
    document = spec.fn(
        Rules(
            allow=("git status", "=git log", "echo-*"),
            ask=("git status --short *", "=git status --short"),
            deny=("=git push",),
            mcp_allow=("docs/*",),
            mcp_ask=("docs/update",),
            mcp_deny=("docs/delete",),
        ),
        {},
    )
    assert document == {
        "permissions": {
            "allow": ["command(git status)", "mcp(docs/*)"],
            "ask": ["command(git status --short)", "mcp(docs/update)"],
            "deny": ["command(git push)", "mcp(docs/delete)"],
        }
    }
    extracted = extract("antigravity", document)
    assert not extracted.notes
    assert spec.fn(extracted.rules, {}) == document


@pytest.mark.parametrize(
    "rules",
    [
        Rules(allow=("git",), ask=("=git push",)),
        Rules(ask=("git", '=git status >"test file"')),
        Rules(deny=("bad-*",)),
        Rules(allow=("regex:git",)),
        Rules(mcp_deny=("docs/delete*",)),
        Rules(default="ask", ask=("=git push",)),
    ],
)
def test_permissions_refuse_unsafe_policy_translations(rules: Rules) -> None:
    spec = RENDERERS["antigravity"]
    assert isinstance(spec, MergedJsonSpec)
    with pytest.raises(LoadoutError, match="antigravity"):
        spec.fn(rules, {})


def test_a_shell_default_is_left_to_agent_mode() -> None:
    spec = RENDERERS["antigravity"]
    assert isinstance(spec, MergedJsonSpec)
    rendered = spec.fn(Rules(default="allow", deny=("git push",)), {})
    assert rendered == {"permissions": {"allow": [], "ask": [], "deny": ["command(git push)"]}}


def test_extracting_a_catch_all_reports_that_antigravity_will_not_render_it() -> None:
    extracted = extract("antigravity", {"permissions": {"allow": ["command(*)"]}})
    assert extracted.rules.default == "allow"
    assert [note.text for note in extracted.notes] == [
        (
            "antigravity: allow command(*) is not rendered; Antigravity's agentMode decides "
            "commands no rule matches"
        )
    ]


def test_name_is_preserved_when_extracting_native_hooks() -> None:
    spec = RENDERERS["antigravity-hooks"]
    assert isinstance(spec, DocumentJsonSpec)
    extracted = extract_value("antigravity-hooks", HOOKS)
    assert not extracted.notes
    assert spec.fn(extracted.value) == HOOKS


def test_servers_render_and_extract() -> None:
    spec = RENDERERS["antigravity-servers"]
    assert isinstance(spec, DocumentJsonSpec)
    servers = {
        "local": Server("local", "stdio", command="docs", args=("--stdio",), env={"MODE": "dev"}),
        "remote": Server(
            "remote", "http", url="https://example.test/mcp", headers={"X-Team": "dev"}
        ),
    }
    document = spec.fn(servers)
    assert document == {
        "mcpServers": {
            "local": {"command": "docs", "args": ["--stdio"], "env": {"MODE": "dev"}},
            "remote": {"serverUrl": "https://example.test/mcp", "headers": {"X-Team": "dev"}},
        }
    }
    extracted = extract_value("antigravity-servers", document)
    assert not extracted.notes
    assert extracted.value == servers


def test_server_extraction_refuses_a_lost_disabled_flag_and_auth_reference() -> None:
    native = {
        "mcpServers": {
            "remote": {
                "serverUrl": "https://example.test/mcp",
                "disabled": True,
                "headers": {"Authorization": "Bearer ${TOKEN}"},
            }
        }
    }
    result = extract_value("antigravity-servers", native)
    assert [note.kind for note in result.notes] == ["lost", "lost"]
    assert "disabled" in result.notes[0].detail
    spec = RENDERERS["antigravity-servers"]
    assert isinstance(spec, DocumentJsonSpec)
    with pytest.raises(LoadoutError, match="auth_env_var"):
        spec.fn(
            {
                "remote": Server(
                    "remote", "http", url="https://example.test/mcp", auth_env_var="TOKEN"
                )
            }
        )


@pytest.mark.integration
def test_settings_only_owns_named_leaves_beside_live_permissions_and_trust(
    tmp_path: Path, fake_home: Path
) -> None:
    register(tmp_path)
    write(
        tmp_path / "loadout.toml",
        '[[source]]\nname = "test"\npath = "."\n[antigravity]\n'
        'permissions = false\nsettings = "cli"\n',
    )
    fragment = write(tmp_path / "settings/cli.json", '{"model":"test-model","voice":{"rate":2}}')
    live = {"permissions": {"deny": ["command(git push)"]}, "trustedWorkspaces": ["/test"]}
    target = write(
        fake_home / ".gemini/antigravity-cli/settings.json",
        json.dumps({**live, "voice": {"device": "other"}}),
    )
    write_all(tmp_path)
    result = {**live, "model": "test-model", "voice": {"device": "other", "rate": 2}}
    assert json.loads(target.read_text()) == result
    assert check_all(render_all(tmp_path)) == []
    assert {"model", "voice.rate"} <= set(fragment.with_suffix(".owned").read_text().splitlines())
    write(fragment, '{"model":"test-model"}')
    write_all(tmp_path)
    assert json.loads(target.read_text()) == {**result, "voice": {"device": "other"}}


def test_project_shared_skills_and_scoped_hooks_render_once(tmp_path: Path) -> None:
    source = tmp_path / "loadout"
    write(source / "config.toml", 'harnesses = ["codex", "antigravity", "cursor"]\n')
    write(source / "skills/probe/SKILL.md", SKILL + "Shared body.\n")
    write(source / "skills/probe/notes.md", "Supporting file.\n")
    write(source / "hooks.json", json.dumps({"antigravity": HOOKS}))
    write(source / "permissions.toml", '[shell]\ndeny = ["git push"]\n')
    outputs = render_all(tmp_path)
    assert tmp_path / ".agents/skills/probe/SKILL.md" in outputs
    assert tmp_path / ".agents/skills/probe/notes.md" in outputs
    assert sorted(str(path.relative_to(tmp_path)) for path in outputs) == [
        ".agents/hooks.json",
        ".agents/skills/probe/SKILL.md",
        ".agents/skills/probe/notes.md",
        ".codex/rules/permissions.rules",
        ".cursor/cli.json",
    ]
    assert json.loads(str(outputs[tmp_path / ".agents/hooks.json"])) == HOOKS
    assert any(
        note.owner == "antigravity" and "project" in note.message
        for note in collect_notices(tmp_path)
    )


def test_project_refuses_different_skills_at_one_destination(tmp_path: Path) -> None:
    source = tmp_path / "loadout"
    write(source / "config.toml", 'harnesses = ["antigravity", "codex"]\n')
    write(source / "skills/probe/SKILL.md", SKILL + "::: antigravity\nDifferent\n:::\n")
    with pytest.raises(LoadoutError, match=r"\.agents/skills/probe/SKILL\.md.*(claimed|differ)"):
        render_all(tmp_path)


@pytest.mark.integration
@pytest.mark.parametrize("permissions", ["false", "true"])
def test_settings_refuse_workspace_trust_in_source(tmp_path: Path, permissions: str) -> None:
    register(tmp_path)
    write(
        tmp_path / "loadout.toml",
        f'[antigravity]\npermissions = {permissions}\nsettings = "cli"\n'
        '[[source]]\nname = "test"\npath = "."\n',
    )
    write(tmp_path / "settings/cli.json", '{"trustedWorkspaces":["/shared"]}')
    with pytest.raises(LoadoutError, match="trustedWorkspaces"):
        render_all(tmp_path)


def test_module_config_cannot_write_through_a_link_to_trust_state(
    tmp_path: Path, fake_home: Path
) -> None:
    register(tmp_path)
    write(tmp_path / "loadout.toml", '[[source]]\nname = "test"\npath = "."\n[antigravity]\n')
    state = write(
        fake_home / ".gemini/antigravity-cli/settings.json", '{"trustedWorkspaces":["/mine"]}'
    )
    alias = fake_home / ".gemini/config/scripts/shared.json"
    alias.parent.mkdir(parents=True)
    alias.symlink_to(state)
    write(tmp_path / "module-config/antigravity/scripts/shared.json", "{}")
    with pytest.raises(LoadoutError, match="configuration manager"):
        render_all(tmp_path)


def test_init_discovery_excludes_a_module_link_to_the_cli_settings(
    tmp_path: Path, fake_home: Path
) -> None:
    state = write(
        fake_home / ".gemini/antigravity-cli/settings.json", '{"trustedWorkspaces":["/mine"]}'
    )
    alias = fake_home / ".gemini/config/scripts/shared.json"
    alias.parent.mkdir(parents=True)
    alias.symlink_to(state)
    inventory = discover(tmp_path, scope="global", harnesses=("antigravity",))
    assert {item.path: item.disposition for item in inventory.candidates} == {
        alias: "runtime-private exclusion",
        state: "migrated",
    }


@pytest.mark.integration
def test_global_sync_writes_all_supported_slices_and_checks_drift(
    tmp_path: Path,
    fake_home: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    register(tmp_path)
    monkeypatch.setenv("ANTIGRAVITY_GEMINI_DIR", str(fake_home / "relocated"))
    monkeypatch.setenv("GEMINI_HOME", str(fake_home / "alternative"))
    write(
        tmp_path / "loadout.toml",
        '[[source]]\nname = "test"\npath = "."\n[antigravity]\n'
        'instructions = ["main"]\nhooks = "agy"\nsettings = "cli"\n',
    )
    write(tmp_path / "hooks/agy.json", json.dumps(HOOKS))
    write(
        tmp_path / "settings/cli.json", '{"model":"test-model","toolPermission":"request-review"}'
    )
    write(tmp_path / "instructions/main.md", "Global instructions.\n")
    write(tmp_path / "skills/probe/SKILL.md", SKILL + "Body.\n")
    write(tmp_path / "agents/probe.md", AGENT.replace("model: pro", "model:\n  antigravity: pro"))
    write(tmp_path / "module-config/antigravity/scripts/check.sh", "Fixture script.\n")
    write(tmp_path / "mcp.toml", '[docs]\ntransport = "stdio"\ncommand = "test-docs"\n')
    write(
        tmp_path / "permissions.toml",
        '[shell]\nallow = ["git status", "=git log"]\ndeny = ["git push"]\n',
    )
    settings = write(
        fake_home / ".gemini/antigravity-cli/settings.json", '{"trustedWorkspaces":["/mine"]}'
    )
    config = fake_home / ".gemini/config"
    shared = write(config / "config.json", '{"unmanaged":true}')
    sync = ["sync", "--global"]
    assert loadout.main(sync) == 0
    capsys.readouterr()
    assert {p.relative_to(config).as_posix() for p in config.rglob("*") if p.is_file()} == {
        "AGENTS.md",
        "skills/probe/SKILL.md",
        "agents/probe.md",
        "scripts/check.sh",
        "mcp_config.json",
        "hooks.json",
        "config.json",
    }
    assert json.loads(settings.read_text()) == {
        "trustedWorkspaces": ["/mine"],
        "model": "test-model",
        "toolPermission": "request-review",
        "permissions": {"allow": ["command(git status)"], "ask": [], "deny": ["command(git push)"]},
    }
    assert json.loads((config / "hooks.json").read_text()) == HOOKS
    assert (config / "scripts/check.sh").read_text() == "Fixture script.\n"
    assert shared.read_text() == '{"unmanaged":true}'
    before = settings.stat().st_mtime_ns
    assert loadout.main(sync) == 0
    assert settings.stat().st_mtime_ns == before
    assert loadout.main(["check", "--global"]) == 0
    write(config / "AGENTS.md", "Hand edit.\n")
    assert loadout.main(["check", "--global"]) == 1
    assert "AGENTS.md" in capsys.readouterr().err


@pytest.mark.migration_integration
def test_global_init_adopts_settings_and_native_artifacts_without_copying_trust(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = fake_home / ".gemini/config"
    write(config / "hooks.json", json.dumps(HOOKS))
    write(config / "mcp_config.json", '{"mcpServers":{"docs":{"command":"test-docs"}}}')
    write(config / "AGENTS.md", "Global instructions.\n")
    write(config / "skills/probe/SKILL.md", SKILL + "Body.\n")
    write(config / "agents/probe.md", AGENT)
    settings = write(
        fake_home / ".gemini/antigravity-cli/settings.json",
        json.dumps(
            {
                "model": "test-model",
                "trustedWorkspaces": ["/mine"],
                "permissions": {"deny": ["command(git push)"]},
            }
        ),
    )
    unmanaged = write(fake_home / ".gemini/settings.json", '{"permissions":{"allow":["ignored"]}}')
    init = ["init", "global", str(tmp_path), "--harness", "antigravity", "--yes"]
    assert loadout.main(init) == 0
    source = tmp_path / "loadout"
    assert json.loads((source / "settings/antigravity.json").read_text()) == {"model": "test-model"}
    assert json.loads((source / "hooks/antigravity.json").read_text()) == HOOKS
    assert (source / "skills/probe/SKILL.md").read_text() == SKILL + "Body.\n"
    assert "antigravity: pro" in (source / "agents/probe.md").read_text()
    assert json.loads(settings.read_text())["trustedWorkspaces"] == ["/mine"]
    assert json.loads(unmanaged.read_text()) == {"permissions": {"allow": ["ignored"]}}
    capsys.readouterr()
    assert loadout.main(["check", "--global"]) == 0


def test_global_init_refuses_native_regex_policy_it_cannot_carry(
    tmp_path: Path, fake_home: Path
) -> None:
    settings = write(
        fake_home / ".gemini/antigravity-cli/settings.json",
        '{"permissions":{"deny":["command(regex:bad.*)"]}}',
    )
    plan = plan_migration(discover(tmp_path, scope="global", harnesses=("antigravity",)))
    assert [(issue.code, issue.paths) for issue in plan.issues] == [
        ("uncarried-setting", (settings,))
    ]


@pytest.mark.migration_integration
@pytest.mark.parametrize("codex", [False, True])
def test_project_init_keeps_the_shared_destination(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], codex: bool
) -> None:
    shared = write(tmp_path / ".agents/skills/probe/SKILL.md", SKILL + "Body.\n")
    cursor = write(tmp_path / ".cursor/skills/probe/SKILL.md", shared.read_text())
    write(tmp_path / ".agents/hooks.json", json.dumps(HOOKS))
    write(tmp_path / ".agents/mcp_config.json", '{"mcpServers":{"docs":{"command":"test-docs"}}}')
    write(tmp_path / ".agents/agents/probe.md", AGENT)
    write(tmp_path / "AGENTS.md", "Project rules.\n")
    init = [
        "init",
        "project",
        "--root",
        str(tmp_path),
        "--harness",
        "antigravity",
        "--harness",
        "cursor",
        *(["--harness", "codex"] if codex else []),
    ]
    assert loadout.main([*init, "--dry-run", "--json"]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert {
        item["path"]: item["action"]
        for item in preview["originals"]
        if item["path"].endswith("SKILL.md")
    } == {
        str(shared): "generated",
        str(cursor): "retire",
    }
    assert loadout.main([*init, "--yes"]) == 0
    assert shared.read_text() == SKILL + "Body.\n"
    assert (tmp_path / ".gitignore").read_text().splitlines().count("/.agents/skills/probe/") == 1
    assert json.loads((tmp_path / "loadout/hooks.json").read_text()) == {"antigravity": HOOKS}
    assert loadout.main(["check", "--root", str(tmp_path)]) == 0


def test_stealth_has_workspace_destinations_without_project_permissions(tmp_path: Path) -> None:
    source, target = tmp_path / "stealth", tmp_path / "target"
    manifest = write(
        source / "loadout.toml",
        '[stealth]\ntargets = ["~/target"]\n[[source]]\nname = "test"\npath = "."\n'
        '[antigravity]\ninstructions = ["main"]\n[codex]\n',
    )
    write(source / "instructions/main.md", "Personal instructions.\n")
    write(source / "skills/probe/SKILL.md", SKILL + "Body.\n")
    write(source / "mcp.toml", '[docs]\ntransport = "stdio"\ncommand = "test-docs"\n')
    result = render_stealth(load_stealth_manifest(source), "test", target, NO_FACTS)
    assert set(result.files) == {
        target / ".agents/AGENTS.md",
        target / ".agents/mcp_config.json",
        target / ".agents/skills/probe/SKILL.md",
        target / ".codex/config.toml",
    }
    write(
        manifest,
        manifest.read_text().replace("[antigravity]\n", "[antigravity]\npermissions = true\n"),
    )
    with pytest.raises(LoadoutError, match="project permissions"):
        load_stealth_manifest(source)
