from pathlib import Path

import pytest

from loadout.discovery import discover
from loadout.errors import LoadoutError
from loadout.hooks import foreign_variables
from loadout.migration import plan_migration
from loadout.permissions.renderers import render_antigravity
from loadout.permissions.rules import Rules
from loadout.servers import parse_servers


def test_a_provider_variable_is_portable_between_hooks() -> None:
    hook = {"Stop": [{"hooks": [{"type": "command", "command": 'test -n "$GEMINI_API_KEY"'}]}]}
    assert foreign_variables(hook, "claude") == ()


def test_an_exact_ask_needs_whole_line_coverage_with_default_allow() -> None:
    rules = Rules(default="allow", deny=("env",), ask=("=env PATH=/usr/bin echo hello",))
    with pytest.raises(LoadoutError, match="exact ask"):
        render_antigravity(rules, {})


@pytest.mark.parametrize("field", ['args = "--stdio"', "args = [1]", "env = { RETRIES = 3 }"])
def test_invalid_stdio_fields_fail_before_rendering(tmp_path: Path, field: str) -> None:
    path = tmp_path / "mcp.toml"
    path.write_text(f'[docs]\ntransport = "stdio"\ncommand = "docs"\n{field}\n')
    with pytest.raises(LoadoutError, match=field.split(maxsplit=1)[0]):
        parse_servers(path)


def test_mixed_hooks_keep_an_empty_cursor_file_in_place(tmp_path: Path) -> None:
    cursor = tmp_path / ".cursor/hooks.json"
    native = tmp_path / ".agents/hooks.json"
    cursor.parent.mkdir()
    native.parent.mkdir()
    cursor.write_text('{"version":1,"hooks":{}}')
    native.write_text('{"check":{"Stop":[{"command":"true"}]}}')
    plan = plan_migration(discover(tmp_path, scope="project", harnesses=("cursor", "antigravity")))
    assert plan.complete, plan.issues
    assert {item.path: item.action for item in plan.originals} == {
        native: "generated",
        cursor: "retain",
    }


def test_native_hooks_do_not_hide_a_disagreement_between_common_hooks(tmp_path: Path) -> None:
    for folder, hooks in {
        ".cursor": '{"version":1,"hooks":{}}',
        ".agents": '{"check":{"Stop":[{"command":"true"}]}}',
        ".factory": '{"Stop":[{"hooks":[{"type":"command","command":"echo hello"}]}]}',
    }.items():
        root = tmp_path / folder
        root.mkdir()
        (root / "hooks.json").write_text(hooks)
    inventory = discover(tmp_path, scope="project", harnesses=("cursor", "antigravity", "droid"))
    with pytest.raises(LoadoutError, match="project hooks documents disagree"):
        plan_migration(inventory)
