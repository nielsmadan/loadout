from __future__ import annotations

import json
from pathlib import Path

import pytest

from fixture_root import build_project_root
from loadout.emit import CLAUDE_IMPORT, render_all, render_project
from loadout.errors import LoadoutError
from loadout.harnesses import SliceOutput
from loadout.output import Copied, FrozenFile, SharedText
from loadout.project import PROJECT_PRESET
from registration import register

EXPECTED = Path(__file__).parent / "fixtures" / "expected" / "project"

OUTPUTS = (
    ".claude/settings.json",
    ".codex/rules/permissions.rules",
    ".cursor/cli.json",
    ".cursor/hooks.json",
    ".cursor/mcp.json",
    ".devin/config.json",
    ".devin/hooks.v1.json",
    ".devin/mcp_config.json",
    ".factory/settings.json",
    ".factory/hooks.json",
    ".factory/mcp.json",
    "opencode.json",
    ".pi/extensions/pi-permission-system/config.json",
    ".pi/mcp.json",
    ".claude/mcp-permissions.json",
    ".mcp.json",
    "CLAUDE.md",
    "AGENTS.md",
)

SKILL_DIRS = {
    "claude": ".claude/skills",
    "codex": ".agents/skills",
    "cursor": ".cursor/skills",
    "devin": ".devin/skills",
    "droid": ".factory/skills",
    "opencode": ".opencode/skills",
    "pi": ".pi/skills",
}
SKILL_FILES = ("from-kit/SKILL.md", "probe/SKILL.md", "probe/reference.md")


AGENT_FILES = {
    "claude": ".claude/agents/reviewer.md",
    "codex": ".codex/agents/reviewer.toml",
    "cursor": ".cursor/agents/reviewer.md",
    "devin": ".devin/agents/reviewer.md",
    "droid": ".factory/droids/reviewer.md",
    "opencode": ".opencode/agents/reviewer.md",
    "pi": ".pi/agents/reviewer.md",
}


def agent_outputs(*harnesses: str) -> set[str]:
    return {AGENT_FILES[h] for h in harnesses}


def skill_outputs(*harnesses: str) -> set[str]:
    outputs = {f"{SKILL_DIRS[h]}/{f}" for h in harnesses for f in SKILL_FILES}
    if "codex" in harnesses:
        for harness in {"cursor", "devin", "opencode", "pi"}.intersection(harnesses):
            outputs.discard(f"{SKILL_DIRS[harness]}/from-kit/SKILL.md")
    return outputs


def test_every_project_output_matches_the_expected_output(tmp_path: Path) -> None:
    """Everything rendered, not a named list of it.

    Iterating `OUTPUTS` was equivalent while it happened to be the whole tree, and
    stopped being when skills arrived — nine expected files were written and
    compared by nothing, and the feature commit stayed green because of it. A
    green result from a check that never ran is the shape `AGENTS.md` warns about,
    so the comparison now derives its own list from the render.
    """
    project = build_project_root(tmp_path, include_antigravity=True)
    rendered = {str(p.relative_to(project)): c for p, c in render_project(project).items()}
    assert set(rendered) == set(OUTPUTS) | skill_outputs(*SKILL_DIRS) | agent_outputs(
        *AGENT_FILES
    ) | {".agents/agents/reviewer.md", ".agents/hooks.json", ".agents/mcp_config.json"}
    for name, content in sorted(rendered.items()):
        match content:
            case Copied():
                actual = content.read_bytes().decode("utf-8")
            case FrozenFile():
                actual = content.content.decode("utf-8")
            case _:
                actual = content
        assert actual == (EXPECTED / name).read_text(encoding="utf-8"), name


def test_every_output_is_rendered(project: Path) -> None:
    rendered = {str(p.relative_to(project)) for p in render_project(project)}
    assert rendered == set(OUTPUTS) | skill_outputs(*SKILL_DIRS) | agent_outputs(*AGENT_FILES)


def test_only_enabled_harnesses_are_rendered(project: Path) -> None:
    config = project / "loadout" / "config.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            '"claude", "codex", "cursor", "devin", "droid", "opencode", "pi"', '"claude"'
        ),
        encoding="utf-8",
    )
    rendered = {str(p.relative_to(project)) for p in render_project(project)}
    assert rendered == {
        ".claude/settings.json",
        ".claude/mcp-permissions.json",
        ".mcp.json",
        "CLAUDE.md",
    } | skill_outputs("claude") | agent_outputs("claude")


def test_permissions_local_toml_is_refused_naming_its_replacement(project: Path) -> None:
    local = project / "loadout" / "permissions.local.toml"
    local.write_text('[shell]\nallow = ["my-local-tool"]\n', encoding="utf-8")
    with pytest.raises(LoadoutError) as raised:
        render_project(project)
    assert str(raised.value) == (
        f"{local}: `loadout/permissions.local.toml` is no longer read; personal permissions "
        "come from a stealth source that targets this repository (`loadout stealth init`): "
        "move its rules there and delete the file"
    )


def test_a_local_skill_folder_is_refused_naming_its_replacement(project: Path) -> None:
    folder = project / "loadout" / "skills" / "review.local"
    folder.mkdir()
    (folder / "SKILL.md").write_text("---\nname: review\n---\nbody\n", encoding="utf-8")
    with pytest.raises(LoadoutError) as raised:
        render_project(project)
    assert str(raised.value) == (
        f"{folder}: `loadout/skills/<name>.local/` is no longer read; move the skill into a "
        "stealth source; name its folder `review.local` there to replace the team's `review`"
    )


def test_one_refusal_names_the_permissions_file_and_every_local_skill(project: Path) -> None:
    local = project / "loadout" / "permissions.local.toml"
    local.write_text('[shell]\nallow = ["my-local-tool"]\n', encoding="utf-8")
    for name in ("lint.local", "review.local"):
        (project / "loadout" / "skills" / name).mkdir()
    with pytest.raises(LoadoutError) as raised:
        render_project(project)
    message = str(raised.value)
    assert message.startswith(f"{local}: `loadout/permissions.local.toml` is no longer read")
    assert message.count("is no longer read") == 3
    assert f"{project / 'loadout' / 'skills' / 'lint.local'}: " in message
    assert f"{project / 'loadout' / 'skills' / 'review.local'}: " in message


def test_claude_runtime_settings_file_is_not_a_loadout_output(project: Path) -> None:
    """Claude Code writes .claude/settings.local.json itself; loadout must not own it."""
    rendered = {str(p.relative_to(project)) for p in render_project(project)}
    assert ".claude/settings.local.json" not in rendered


def test_an_unknown_harness_name_is_rejected(project: Path) -> None:
    (project / "loadout" / "config.toml").write_text(
        'harnesses = ["unknown-harness"]\n', encoding="utf-8"
    )
    with pytest.raises(LoadoutError, match="unknown-harness"):
        render_project(project)


def test_a_missing_committed_source_renders_exactly_as_an_empty_one(project: Path) -> None:
    source = project / "loadout" / "permissions.toml"
    source.write_text("", encoding="utf-8")
    empty = render_project(project)

    source.unlink()

    assert render_project(project) == empty
    # The kit's rules still arrive, so the comparison is between two renders with
    # rules in them rather than two empty documents.
    settings = json.loads(empty[project / ".claude/settings.json"])
    assert "Bash(omicron build:*)" in settings["permissions"]["allow"]


def test_an_invalid_committed_source_is_still_an_error(project: Path) -> None:
    (project / "loadout" / "permissions.toml").write_text("[shell\n", encoding="utf-8")
    with pytest.raises(LoadoutError, match=r"permissions\.toml"):
        render_project(project)


def test_foreign_top_level_keys_survive_a_render(project: Path) -> None:
    out = project / "opencode.json"
    out.write_text(
        json.dumps(
            {"$schema": "https://opencode.ai/config.json", "permission": {"bash": {}}}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
    doc = json.loads(
        {str(p.relative_to(project)): c for p, c in render_project(project).items()}[
            "opencode.json"
        ]
    )
    assert doc["$schema"] == "https://opencode.ai/config.json"


@pytest.mark.parametrize("name", ["opencode.json", ".claude/settings.json"])
def test_a_foreign_number_keeps_its_spelling_through_a_render(project: Path, name: str) -> None:
    out = project / name
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        '{\n  "tiny": 0.0000123,\n  "ratio": 1.50,\n  "huge": 1e400\n}\n', encoding="utf-8"
    )
    text = {str(p.relative_to(project)): c for p, c in render_project(project).items()}[name]
    assert isinstance(text, str)
    assert text.startswith('{\n  "tiny": 0.0000123,\n  "ratio": 1.50,\n  "huge": 1e400,\n')


def test_a_foreign_key_keeps_its_position_ahead_of_the_owned_one(project: Path) -> None:
    out = project / "opencode.json"
    out.write_text(
        json.dumps({"$schema": "x", "permission": {"bash": {}}}, indent=2) + "\n", encoding="utf-8"
    )
    doc = json.loads(
        {str(p.relative_to(project)): c for p, c in render_project(project).items()}[
            "opencode.json"
        ]
    )
    assert list(doc) == ["$schema", "permission", "mcp"]


def test_the_owned_key_is_regenerated_not_carried_forward(project: Path) -> None:
    """The owned subtree must never feed back — ADR 0001."""
    out = project / "opencode.json"
    out.write_text(
        json.dumps({"permission": {"bash": {"STALE": "allow"}}}, indent=2) + "\n", encoding="utf-8"
    )
    doc = json.loads(
        {str(p.relative_to(project)): c for p, c in render_project(project).items()}[
            "opencode.json"
        ]
    )
    assert "STALE" not in doc["permission"]["bash"]


def test_loadout_only_outputs_do_not_preserve_foreign_keys(project: Path) -> None:
    out = project / ".pi" / "extensions" / "pi-permission-system" / "config.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"INJECTED": 1, "permission": {}}, indent=2) + "\n", encoding="utf-8")
    doc = json.loads(
        {str(p.relative_to(project)): c for p, c in render_project(project).items()}[
            ".pi/extensions/pi-permission-system/config.json"
        ]
    )
    assert "INJECTED" not in doc


@pytest.mark.parametrize("broken", ["not json", "[1, 2, 3]"])
def test_malformed_existing_output_renders_as_a_shared_document_with_nothing_to_keep(
    project: Path, broken: str
) -> None:
    """A truncated write or bad hand-edit to a preserve_foreign target must not wedge
    render: it carries no foreign keys, and sync refuses to replace it unless forced."""
    out = project / "opencode.json"
    out.write_text(broken, encoding="utf-8")

    rendered = render_project(project)[out]

    assert isinstance(rendered, SharedText)
    assert list(json.loads(rendered)) == ["permission", "mcp"]


def test_project_unknown_renderer_raises_loadout_error_not_keyerror(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The project render path used to index RENDERERS directly, so a bad renderer
    name raised a bare KeyError — exit 4, not the LoadoutError (exit 3) every other
    failure raises. There is no manifest-driven way to inject a bad renderer name
    into PROJECT_PRESET, so this patches the preset directly to exercise the path."""
    bogus = {"permissions": SliceOutput(renderer="nope", output="bogus.json")}
    monkeypatch.setitem(PROJECT_PRESET, "claude", bogus)
    (project / "loadout" / "config.toml").write_text('harnesses = ["claude"]\n', encoding="utf-8")
    with pytest.raises(LoadoutError, match="unknown renderer"):
        render_project(project)


def test_absent_output_still_renders(project: Path) -> None:
    (project / "opencode.json").unlink(missing_ok=True)
    rendered = {str(p.relative_to(project)): c for p, c in render_project(project).items()}
    assert json.loads(rendered["opencode.json"])["permission"]["bash"]


def test_render_all_includes_project_outputs(project: Path) -> None:
    """The seam: sync and check go through render_all, which must see project targets."""
    rendered = {str(p.relative_to(project)) for p in render_all(project)}
    assert ".claude/settings.json" in rendered
    assert "opencode.json" in rendered


def test_render_all_works_with_no_root_manifest(project: Path) -> None:
    assert not (project / "loadout.toml").exists()
    assert render_all(project)


def test_render_all_errors_when_neither_manifest_exists(tmp_path: Path) -> None:
    with pytest.raises(LoadoutError, match="no manifest"):
        render_all(tmp_path)


def test_render_all_unions_both_scopes_when_both_manifests_exist(root: Path, project: Path) -> None:
    """root and project both scaffold onto the same tmp_path; render_all must return
    outputs from both, not just one — the union claim the task exists to prove."""
    register(root)
    assert root == project
    # render_all also returns destination paths under ~; this test only cares
    # about in-repo outputs, so drop anything not rooted under root.
    rendered = {str(p.relative_to(root)) for p in render_all(root) if root in p.parents}
    assert "out/shared.md" in rendered  # global-only output
    assert ".claude/settings.json" in rendered  # project-only output
    assert "opencode.json" in rendered  # project-only output


def test_render_all_rejects_a_path_collision_between_scopes(root: Path, project: Path) -> None:
    """A global permissions target pointed at the same path a project preset also
    generates must raise, not silently overwrite — construct the collision explicitly
    since the two scopes' natural presets never overlap on their own."""
    register(root)
    manifest = root / "loadout.toml"
    manifest.write_text(
        manifest.read_text(encoding="utf-8").replace(
            'output   = "perm/opencode.json"', 'output   = "opencode.json"'
        ),
        encoding="utf-8",
    )
    with pytest.raises(LoadoutError, match=r"opencode\.json"):
        render_all(root)


def _vendor(bare_project: Path, name: str, permissions: str) -> Path:
    tree = bare_project / "loadout" / "kits" / name
    tree.mkdir(parents=True)
    (tree / "permissions.toml").write_text(permissions, encoding="utf-8")
    return tree


def _declare(bare_project: Path, *names: str) -> None:
    config = bare_project / "loadout" / "config.toml"
    quoted = ", ".join(f'"{name}"' for name in names)
    config.write_text(config.read_text(encoding="utf-8") + f"kits = [{quoted}]\n", encoding="utf-8")


def test_a_kit_rule_reaches_the_output(bare_project: Path) -> None:
    _vendor(bare_project, "web", '[shell]\nallow = ["vite build"]\n')
    _declare(bare_project, "web")
    doc = json.loads(render_project(bare_project)[bare_project / ".claude/settings.json"])
    assert "Bash(vite build:*)" in doc["permissions"]["allow"]


def test_a_project_deny_beats_a_kit_allow(bare_project: Path) -> None:
    """The kit is the lowest tier, so deny-wins resolves against it.

    The second rule is what makes this a real test: without it, the assertions
    pass whether or not the kit merged at all, because an unmerged allow is
    also an absent allow.
    """
    _vendor(bare_project, "web", '[shell]\nallow = ["vite build", "vite preview"]\n')
    _declare(bare_project, "web")
    (bare_project / "loadout" / "permissions.toml").write_text(
        '[shell]\ndeny = ["vite build"]\n', encoding="utf-8"
    )
    doc = json.loads(render_project(bare_project)[bare_project / ".claude/settings.json"])
    assert "Bash(vite preview:*)" in doc["permissions"]["allow"]
    assert "Bash(vite build:*)" in doc["permissions"]["deny"]
    assert "Bash(vite build:*)" not in doc["permissions"]["allow"]


def test_kits_merge_in_listed_order(bare_project: Path) -> None:
    """Emission order decides which rule applies on OpenCode and Pi, so the
    listed order has to survive into the output."""
    _vendor(bare_project, "one", '[shell]\nallow = ["one-tool"]\n')
    _vendor(bare_project, "two", '[shell]\nallow = ["two-tool"]\n')
    _declare(bare_project, "one", "two")
    doc = json.loads(render_project(bare_project)[bare_project / ".claude/settings.json"])
    allow = doc["permissions"]["allow"]
    assert allow.index("Bash(one-tool:*)") < allow.index("Bash(two-tool:*)")


def test_a_kit_rule_is_emitted_before_the_projects_own(bare_project: Path) -> None:
    """Lowest tier first, because OpenCode and Pi are last-match-wins."""
    _vendor(bare_project, "web", '[shell]\nallow = ["vite build"]\n')
    _declare(bare_project, "web")
    doc = json.loads(render_project(bare_project)[bare_project / "opencode.json"])
    keys = list(doc["permission"]["bash"])
    assert keys.index("vite build") < keys.index("alpha")


def test_a_kit_carrying_no_permissions_is_not_an_error(bare_project: Path) -> None:
    """`railway` in the live source offers skills only; a source's `use` already
    covers that shape, so a kit offering one slice needs no special case."""
    (bare_project / "loadout" / "kits" / "railway" / "skills").mkdir(parents=True)
    _declare(bare_project, "railway")
    assert render_project(bare_project)


def test_an_unresolvable_kit_fails_the_render(bare_project: Path) -> None:
    _declare(bare_project, "missing")
    with pytest.raises(LoadoutError, match="No global source is configured"):
        render_project(bare_project)


def _instruct(bare_project: Path, *names: str) -> None:
    config = bare_project / "loadout" / "config.toml"
    quoted = ", ".join(f'"{name}"' for name in names)
    config.write_text(
        config.read_text(encoding="utf-8") + f"instructions = [{quoted}]\n", encoding="utf-8"
    )


def _fragment(bare_project: Path, name: str, body: str) -> None:
    directory = bare_project / "loadout" / "instructions"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{name}.md").write_text(body, encoding="utf-8")


def _with_harnesses(project: Path, *harnesses: str) -> None:
    config = project / "loadout" / "config.toml"
    lines = config.read_text(encoding="utf-8").splitlines(keepends=True)
    quoted = ", ".join(f'"{h}"' for h in harnesses)
    config.write_text(
        "".join(
            f"harnesses = [{quoted}]\n" if line.startswith("harnesses") else line for line in lines
        ),
        encoding="utf-8",
    )


def test_with_claude_and_another_harness_claude_md_imports_agents_md(project: Path) -> None:
    """Claude reads AGENTS.md only as a fallback when no CLAUDE.md is on the path, so
    the content lives in AGENTS.md and CLAUDE.md imports it."""
    _with_harnesses(project, "claude", "pi")
    rendered = render_project(project)
    assert rendered[project / "CLAUDE.md"] == CLAUDE_IMPORT
    assert CLAUDE_IMPORT.endswith("\n\n@AGENTS.md\n")
    assert "Declared first while sorting second" in rendered[project / "AGENTS.md"]


def test_a_claude_only_project_writes_the_content_to_claude_md(project: Path) -> None:
    both = render_project(project)[project / "AGENTS.md"]
    _with_harnesses(project, "claude")
    rendered = render_project(project)
    assert rendered[project / "CLAUDE.md"] == both
    assert project / "AGENTS.md" not in rendered


def test_a_project_without_claude_writes_only_agents_md(project: Path) -> None:
    both = render_project(project)[project / "AGENTS.md"]
    _with_harnesses(project, "codex", "opencode")
    rendered = render_project(project)
    assert rendered[project / "AGENTS.md"] == both
    assert project / "CLAUDE.md" not in rendered


def test_a_claude_md_linked_to_agents_md_receives_the_same_content(project: Path) -> None:
    """Writing the stub through the link would replace AGENTS.md's content with it."""
    (project / "CLAUDE.md").symlink_to("AGENTS.md")
    rendered = render_project(project)
    assert rendered[project / "CLAUDE.md"] == rendered[project / "AGENTS.md"]
    assert "Declared first while sorting second" in rendered[project / "CLAUDE.md"]


def test_instruction_blocks_appear_in_declared_order_above_the_kit(project: Path) -> None:
    """All three positions are asserted, not just the winner: an assertion that
    only pins the first block passes against a render that dropped the rest, and
    `testing` before `conventions` is the reverse of the sorted order, so a
    directory listing cannot produce this."""
    document = render_project(project)[project / "AGENTS.md"]
    testing = document.index("Declared first while sorting second")
    conventions = document.index("Declared second while sorting first")
    kit = document.index("Contributed by the `web` kit")
    assert testing < conventions < kit


def test_a_project_declaring_no_instructions_generates_neither_document(
    bare_project: Path,
) -> None:
    rendered = {str(p.relative_to(bare_project)) for p in render_project(bare_project)}
    assert rendered == {
        ".claude/settings.json",
        ".claude/mcp-permissions.json",
        ".mcp.json",
        ".codex/rules/permissions.rules",
        ".cursor/cli.json",
        ".cursor/hooks.json",
        ".cursor/mcp.json",
        ".devin/config.json",
        ".devin/hooks.v1.json",
        ".devin/mcp_config.json",
        ".factory/settings.json",
        ".factory/hooks.json",
        ".factory/mcp.json",
        "opencode.json",
        ".pi/extensions/pi-permission-system/config.json",
        ".pi/mcp.json",
    } | {
        # The kit is gone with `bare_project`, so only the project's own skill
        # survives — which is also what proves the kit supplied the other one.
        f"{SKILL_DIRS[h]}/{f}"
        for h in SKILL_DIRS
        for f in ("probe/SKILL.md", "probe/reference.md")
    } | agent_outputs(*AGENT_FILES)


def test_a_kit_contributes_instructions_without_being_named(bare_project: Path) -> None:
    """A kit is a tier, not a fragment: adopting `web` brings its prose with
    no entry in the project's order. The project fragment is declared too, and
    still present, so this cannot pass against a render that emitted only the
    kit."""
    tree = _vendor(bare_project, "web", "[shell]\nallow = []\n")
    (tree / "instructions.md").write_text("From the kit.", encoding="utf-8")
    _declare(bare_project, "web")
    _fragment(bare_project, "own", "From the project.")
    _instruct(bare_project, "own")

    document = render_project(bare_project)[bare_project / "AGENTS.md"]
    assert document.index("From the project.") < document.index("From the kit.")


def test_kit_instructions_follow_the_project_s_in_kit_order(bare_project: Path) -> None:
    """Ruling D-11: the project's own heading leads the document, and the kits keep
    the order the project declares them in."""
    for name in ("web", "api"):
        tree = _vendor(bare_project, name, "[shell]\nallow = []\n")
        (tree / "instructions.md").write_text(f"From {name}.", encoding="utf-8")
    _declare(bare_project, "web", "api")
    _fragment(bare_project, "own", "# The project")
    _instruct(bare_project, "own")

    document = render_project(bare_project)[bare_project / "AGENTS.md"]
    order = [document.index(text) for text in ("# The project", "From web.", "From api.")]
    assert order == sorted(order)


def test_an_unknown_instruction_fragment_fails_the_render(bare_project: Path) -> None:
    _instruct(bare_project, "nope")
    with pytest.raises(LoadoutError, match="nope"):
        render_project(bare_project)


def test_codex_gets_project_skills_through_the_agents_convention(project: Path) -> None:
    rendered = {str(p.relative_to(project)) for p in render_project(project)}
    assert ".agents/skills/probe/SKILL.md" in rendered
    assert ".codex/rules/permissions.rules" in rendered


def test_each_harness_gets_its_own_flavour_of_a_skill(project: Path) -> None:
    """The reason skills cannot share a directory the way instructions do:
    `render_skill` takes a harness and varies its output by it. Asserting all
    four differ from each other — and that each carries its own marker — is what
    a pairwise-inequality check alone would not give."""
    rendered = render_project(project)
    bodies = {
        harness: rendered[project / directory / "probe" / "SKILL.md"]
        for harness, directory in SKILL_DIRS.items()
    }
    assert "Claude-only" in bodies["claude"]
    assert "Shared prose" in bodies["codex"]
    assert "Droid-only" in bodies["droid"]
    assert "OpenCode-only" in bodies["opencode"]
    assert "Pi-only" in bodies["pi"]
    assert len({*bodies.values()}) == 5


def test_identical_convention_variants_share_the_agents_directory(project: Path) -> None:
    rendered = set()
    for path in render_project(project):
        relative = path.relative_to(project)
        if (
            path.name == "SKILL.md"
            and path.parent.name == "from-kit"
            and relative.parts[0] in {".agents", ".opencode", ".pi"}
        ):
            rendered.add(relative.as_posix())

    assert rendered == {".agents/skills/from-kit/SKILL.md"}


def _probe_copies(project: Path, section: str) -> dict[str, str]:
    (project / "loadout/skills/probe/SKILL.md").write_text(
        f"---\nname: probe\ndescription: Probe.\n---\n\nShared.\n\n{section}\nAside.\n:::\n\nEnd.\n",
        encoding="utf-8",
    )
    return {
        str(path.relative_to(project)): str(output)
        for path, output in render_project(project).items()
        if path.name == "SKILL.md" and path.parent.name == "probe"
    }


def test_a_negated_section_keeps_the_shared_copy_for_the_harnesses_it_reaches(
    bare_project: Path,
) -> None:
    (bare_project / "loadout/config.toml").write_text(
        'harnesses = ["claude", "codex", "cursor", "pi"]\n', encoding="utf-8"
    )

    copies = _probe_copies(bare_project, "::: !claude")

    assert set(copies) == {".claude/skills/probe/SKILL.md", ".agents/skills/probe/SKILL.md"}
    assert copies[".claude/skills/probe/SKILL.md"].endswith("\nShared.\n\n\nEnd.\n")
    assert copies[".agents/skills/probe/SKILL.md"].endswith("\nShared.\n\nAside.\n\nEnd.\n")


def test_a_negated_section_splits_the_shared_copy_as_a_plain_one_does(
    bare_project: Path,
) -> None:
    (bare_project / "loadout/config.toml").write_text(
        'harnesses = ["claude", "codex", "cursor", "pi"]\n', encoding="utf-8"
    )

    negated = _probe_copies(bare_project, "::: !pi")
    plain = _probe_copies(bare_project, "::: pi")

    assert (
        set(negated)
        == set(plain)
        == {
            ".claude/skills/probe/SKILL.md",
            ".agents/skills/probe/SKILL.md",
            ".cursor/skills/probe/SKILL.md",
            ".pi/skills/probe/SKILL.md",
        }
    )
    assert negated[".pi/skills/probe/SKILL.md"].endswith("\nShared.\n\n\nEnd.\n")
    assert negated[".agents/skills/probe/SKILL.md"].endswith("\nShared.\n\nAside.\n\nEnd.\n")


def test_an_unrendered_skill_shares_opaque_document_bytes(project: Path) -> None:
    document = project / "loadout/skills/probe/SKILL.md"
    document.write_bytes(b"\xffopaque\n")
    document.chmod(0o640)
    (project / "loadout/config.toml").write_text(
        'harnesses = ["codex", "opencode"]\n'
        "\n"
        "[skills.probe]\n"
        'harnesses = ["codex", "opencode"]\n'
        "render = false\n",
        encoding="utf-8",
    )

    rendered = render_project(project)

    skill = rendered[project / ".agents/skills/probe/SKILL.md"]
    assert skill == FrozenFile(b"\xffopaque\n", 0o640)


def test_a_project_skill_beats_a_kit_skill_of_the_same_name(project: Path) -> None:
    """Kits are the lowest tier here as they are for permissions. The second
    assertion is what makes this a real test: without it, `KIT_LOSER` being
    absent passes whether or not the kit's skills were ever scanned."""
    rendered = render_project(project)
    probe = rendered[project / ".claude/skills/probe/SKILL.md"]
    assert "KIT_LOSER" not in probe
    assert "Declared by the project" in probe
    assert project / ".claude/skills/from-kit/SKILL.md" in rendered


def test_a_supporting_file_is_copied_rather_than_rendered(project: Path) -> None:
    """Naming the source rather than its decoded text is what preserves a mode —
    a skill's `scripts/` are executable and that does not survive a `str`."""
    rendered = render_project(project)
    carried = rendered[project / ".claude/skills/probe/reference.md"]
    assert isinstance(carried, Copied)
    assert carried.source.read_text(encoding="utf-8").startswith("Supporting file")


def test_a_skill_policy_selects_only_its_named_agents(project: Path) -> None:
    config = project / "loadout/config.toml"
    config.write_text(
        config.read_text(encoding="utf-8") + '\n[skills.probe]\nharnesses = ["claude", "droid"]\n',
        encoding="utf-8",
    )

    rendered = {str(path.relative_to(project)) for path in render_project(project)}

    assert ".claude/skills/probe/SKILL.md" in rendered
    assert ".factory/skills/probe/SKILL.md" in rendered
    assert ".agents/skills/from-kit/SKILL.md" in rendered
    assert ".agents/skills/probe/SKILL.md" not in rendered


def test_two_agents_may_not_share_one_document(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same guard over the rest of the preset, so whoever adds hooks or
    plugins at project scope gets an error rather than a silent overwrite."""
    monkeypatch.setitem(
        PROJECT_PRESET["pi"],
        "permissions",
        SliceOutput(renderer="pi-project", output="opencode.json"),
    )
    with pytest.raises(LoadoutError, match="claimed by both"):
        render_project(project)


def test_the_shared_instruction_document_is_still_allowed(project: Path) -> None:
    """The exemption survives the guard: four agents naming one AGENTS.md is the
    designed case, and claiming it would have broken the render outright."""
    rendered = render_project(project)
    assert "Declared second while sorting first" in rendered[project / "AGENTS.md"]


def test_removing_the_plugins_fragment_retires_the_keys_it_wrote(project: Path) -> None:
    """The co-owner of `.factory/settings.json` runs with `preserve_foreign`, so a
    skipped plugins slice used to leave its keys behind for that read to pick up
    as foreign — enablement that no source asked for, surviving every later render
    (ADR 0001). The foreign key must still survive, and the three command lists
    must keep their positions: retiring is not the same as rebuilding the file.
    """
    path = project / ".factory" / "settings.json"
    before = json.loads(render_project(project)[path])
    assert before["enabledPlugins"], "the fixture must enable a plugin for this to test removal"

    (project / "loadout" / "plugins.json").unlink()
    after = json.loads(render_project(project)[path])

    assert "enabledPlugins" not in after
    assert "extraKnownMarketplaces" not in after
    assert after["model"] == before["model"]
    assert list(after) == ["model", "commandAllowlist", "commandDenylist", "commandBlocklist"]
