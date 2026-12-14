from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
import tomlkit

from loadout import kit_vendor
from loadout.cli import main
from loadout.emit import render_global, render_project
from loadout.errors import LoadoutError
from loadout.kit_catalog import load_catalog
from loadout.kits import kit_divergence, resolve_kit, tree_hash, vendored_path
from loadout.machine import machine_config_path
from loadout.project import load_project_config, project_config_path

pytestmark = pytest.mark.integration


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


@pytest.fixture
def catalog(fake_home: Path) -> Path:
    source = fake_home / "ac"
    catalog = source / "loadout/kits"
    _write(
        source / "loadout.toml",
        '[[source]]\nname = "ac"\npath = "loadout"\nuse = ["kits"]\n[claude]\ninstructions = []\n',
    )
    _write(machine_config_path(), f'source = "{source}"\n')
    _write(
        catalog / "nextjs.toml",
        'skills = ["review-typescript"]\ninstructions = ["typescript", "nextjs"]\nmcp = ["github"]\npermissions = ["node"]\n',
    )
    _write(
        catalog / "react-native.toml",
        'skills = ["review-typescript"]\ninstructions = ["typescript"]\nmcp = ["github"]\n',
    )
    _write(
        catalog / "skills/review-typescript/SKILL.md",
        "---\nname: review-typescript\ndescription: Review types.\n---\nReview TypeScript.\n",
    )
    _write(catalog / "instructions/typescript.md", "Shared TypeScript advice\n")
    _write(catalog / "instructions/nextjs.md", "Next.js advice\n")
    _write(catalog / "mcp/github.toml", '[github]\ntransport = "stdio"\ncommand = "github-mcp"\n')
    _write(catalog / "permissions/node.toml", '[shell]\nallow = ["npm test"]\n')
    return catalog


def _native(root: Path, agents: tuple[str, ...] = ("claude",)) -> None:
    source = root / "loadout"
    source.mkdir(parents=True, exist_ok=True)
    (source / "config.toml").write_text(tomlkit.dumps({"harnesses": list(agents)}))
    (source / "permissions.toml").write_text("")


def _answering(monkeypatch: pytest.MonkeyPatch, answer: object) -> None:
    """A terminal that answers the shared-parts prompt with `answer`."""
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", answer)


def _kit(root: Path, action: str, name: str, *extra: str) -> int:
    if action == "vendored":
        return main(["kit", "add", "--no-sync", name, "--vendored", "--root", str(root)])
    if action == "linked":
        return main(["kit", "add", "--no-sync", name, "--linked", "--root", str(root)])
    return main(["kit", action, "--no-sync", name, "--root", str(root), *extra])


def test_a_declined_kit_sync_does_not_sync_and_an_accepted_one_does(
    bare_project: Path,
    catalog: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    (catalog / "instructions/typescript.md").write_text("Updated shared advice\n")
    sync = ["kit", "sync", "nextjs", "--root", str(bare_project)]
    drift = ".claude/settings.json was modified outside loadout"
    capsys.readouterr()

    _answering(monkeypatch, lambda _: "no")
    assert main(sync) == 0
    declined = capsys.readouterr()
    assert declined.out.endswith("declined; no changes made\n")
    assert drift not in declined.err

    _answering(monkeypatch, lambda _: "yes")
    assert main(sync) == 1
    assert drift in capsys.readouterr().err


def test_two_kits_share_one_vendored_part_and_render_once(
    bare_project: Path, catalog: Path
) -> None:
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits"
    assert list(local.rglob("SKILL.md")) == [local / "skills/review-typescript/SKILL.md"]
    machine_config_path().unlink()
    output = render_project(bare_project)
    instructions = output[bare_project / "AGENTS.md"]
    assert isinstance(instructions, str)
    assert instructions.count("Shared TypeScript advice") == 1
    assert "Next.js advice" in instructions
    assert (
        json.loads(output[bare_project / ".mcp.json"])["mcpServers"]["github"]["command"]
        == "github-mcp"
    )
    assert kit_divergence(bare_project) == []


def test_shared_update_prompts_for_all_affected_kits(
    bare_project: Path,
    catalog: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    path = catalog / "instructions/typescript.md"
    path.write_text("Updated shared advice\n")
    before = project_config_path(bare_project).read_bytes()
    _answering(monkeypatch, lambda _: "no")
    assert _kit(bare_project, "sync", "nextjs") == 0
    assert project_config_path(bare_project).read_bytes() == before
    out = capsys.readouterr().out
    assert "Affected kits: nextjs, react-native" in out
    assert "declined; no changes made" in out
    _answering(monkeypatch, lambda _: "yes")
    assert _kit(bare_project, "sync", "nextjs") == 0
    assert (
        bare_project / "loadout/kits/instructions/typescript.md"
    ).read_text() == "Updated shared advice\n"
    assert kit_divergence(bare_project) == []
    config = load_project_config(project_config_path(bare_project))
    assert config.vendored_hash("react-native") == tree_hash(
        vendored_path(bare_project, "react-native")
    )


def test_shared_update_refuses_local_edits_in_other_affected_kit(
    bare_project: Path, catalog: Path
) -> None:
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits"
    (local / "react-native.toml").write_text('instructions = ["typescript"]\n')
    (catalog / "instructions/typescript.md").write_text("upstream\n")
    assert _kit(bare_project, "sync", "nextjs") == 3
    assert (local / "instructions/typescript.md").read_text() == "Shared TypeScript advice\n"


def test_sync_of_a_shared_partial_updates_both_vendored_hashes(
    bare_project: Path,
    catalog: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    names = ("app-review", "web-review")
    relative = Path("partials/review-grading.md")
    upstream = _write(catalog / relative, "Original review grading\n")
    _write(catalog / "partials/unused.md", "Unused text\n")
    for name in names:
        _write(catalog / f"{name}.toml", f'skills = ["{name}"]\n')
        _write(catalog / f"skills/{name}/SKILL.md", f'## {name}\n--8<-- "{relative.name}"\n')
        assert _kit(bare_project, "vendored", name) == 0

    local = bare_project / "loadout/kits" / relative
    assert local.read_bytes() == upstream.read_bytes()
    config_path = project_config_path(bare_project)
    before = load_project_config(config_path)
    upstream.write_text("Revised review grading\n")
    capsys.readouterr()
    _answering(monkeypatch, lambda _: "yes")

    assert _kit(bare_project, "sync", "web-review") == 0

    out = capsys.readouterr().out
    assert "Affected kits: app-review, web-review" in out
    assert f"write loadout/kits/{relative}" in out
    assert local.read_bytes() == upstream.read_bytes()
    after = load_project_config(config_path)
    for name in names:
        assert after.vendored_hash(name) != before.vendored_hash(name)
        assert after.vendored_hash(name) == tree_hash(vendored_path(bare_project, name))
        assert after.vendored_hash(name) == tree_hash(catalog / f"{name}.toml")
    assert sorted(p.name for p in local.parent.iterdir()) == [relative.name]


def test_linking_catalog_kits_leaves_a_partial_until_the_last_user_is_linked(
    bare_project: Path, catalog: Path
) -> None:
    relative = Path("partials/review-grading.md")
    _write(catalog / relative, "Review grading.\n")
    for name in ("app-review", "web-review"):
        _write(catalog / f"{name}.toml", f'skills = ["{name}"]\n')
        _write(catalog / f"skills/{name}/SKILL.md", f'--8<-- "{relative.name}"\n')
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits" / relative

    assert _kit(bare_project, "linked", "web-review") == 0

    assert local.read_text() == "Review grading.\n"
    assert (
        "Review grading.\n"
        in render_project(bare_project)[bare_project / ".claude/skills/app-review/SKILL.md"]
    )
    assert _kit(bare_project, "linked", "app-review") == 0
    assert not local.exists()


def test_linking_preserves_a_partial_owned_by_a_resolvable_manifest_spelling(
    bare_project: Path, catalog: Path
) -> None:
    _write(catalog / "skills/review-typescript/SKILL.md", '--8<-- "grading.md"\n')
    _write(catalog / "partials/grading.md", "Grading.\n")
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits"
    manifest = local / "react-native.toml"
    intermediate = manifest.with_suffix(".bak")
    alias = manifest.with_suffix(".TOML")
    manifest.rename(intermediate)
    intermediate.rename(alias)
    if not manifest.is_file():
        alias.rename(manifest)

    assert _kit(bare_project, "linked", "nextjs") == 0

    assert (local / "partials/grading.md").read_text() == "Grading.\n"
    assert load_catalog(manifest).paths("partials") == (local / "partials/grading.md",)


@pytest.mark.parametrize("survives", [False, True])
def test_sync_retires_a_partial_after_its_last_consumer(
    bare_project: Path, catalog: Path, survives: bool
) -> None:
    skill = _write(catalog / "skills/review-typescript/SKILL.md", '--8<-- "old.md"\n')
    _write(catalog / "partials/old.md", "Old grading.\n")
    if survives:
        _write(catalog / "react-native.toml", 'skills = ["review-typescript", "sibling"]\n')
        _write(catalog / "skills/sibling/SKILL.md", '--8<-- "old.md"\n')
    names = ("nextjs", "react-native")
    for name in names:
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits/partials"
    assert (local / "old.md").read_text() == "Old grading.\n"

    skill.write_text('--8<-- "new.md"\n')
    _write(catalog / "partials/new.md", "New grading.\n")
    assert _kit(bare_project, "sync", "nextjs", "--yes") == 0

    expected = {"new.md": "New grading.\n"}
    if survives:
        expected["old.md"] = "Old grading.\n"
        sibling = render_project(bare_project)[bare_project / ".claude/skills/sibling/SKILL.md"]
        assert isinstance(sibling, str)
        assert sibling.endswith("Old grading.\n")
    assert {path.name: path.read_text() for path in local.iterdir()} == expected
    config = load_project_config(project_config_path(bare_project))
    for name in names:
        assert config.vendored_hash(name) == tree_hash(vendored_path(bare_project, name))


def test_linking_refuses_if_sibling_partial_ownership_is_unknown(
    bare_project: Path, catalog: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _write(catalog / "skills/review-typescript/SKILL.md", '--8<-- "shared.md"\n')
    _write(catalog / "partials/shared.md", "Shared grading.\n")
    _write(catalog / "partials/extra.md", "Extra grading.\n")
    _write(catalog / "skills/extra/SKILL.md", '--8<-- "extra.md"\n')
    _write(catalog / "react-native.toml", 'skills = ["review-typescript", "extra"]\n')
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits/partials"
    (local / "extra.md").write_text("::: claude\nUnclosed.\n")
    before = _loadout_tree(bare_project)

    assert _kit(bare_project, "linked", "nextjs") == 3

    assert "cannot determine which kit parts are shared" in capsys.readouterr().err
    assert _loadout_tree(bare_project) == before
    (local / "extra.md").write_text("Extra grading.\n")
    assert _kit(bare_project, "linked", "nextjs") == 0
    assert (local / "shared.md").read_text() == "Shared grading.\n"


def test_linking_leaves_an_unused_draft_outside_the_vendored_closure(
    bare_project: Path, catalog: Path
) -> None:
    assert _kit(bare_project, "vendored", "nextjs") == 0
    draft = _write(bare_project / "loadout/kits/partials/grading.md", "Draft grading.\n")
    _write(catalog / "skills/review-typescript/SKILL.md", '--8<-- "grading.md"\n')
    _write(catalog / "partials/grading.md", "Upstream grading.\n")

    assert _kit(bare_project, "linked", "nextjs") == 0

    assert draft.read_text() == "Draft grading.\n"
    assert resolve_kit("nextjs", bare_project).path == catalog / "nextjs.toml"


def test_sync_refuses_to_remove_a_partial_claimed_during_confirmation(
    bare_project: Path,
    catalog: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _write(catalog / "skills/review-typescript/SKILL.md", '--8<-- "old.md"\n')
    _write(catalog / "partials/old.md", "Old grading.\n")
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits"
    source.write_text('--8<-- "new.md"\n')
    _write(catalog / "partials/new.md", "New grading.\n")
    before = project_config_path(bare_project).read_bytes()

    def adopt_partial(_: object) -> str:
        _write(local / "new-consumer.toml", 'skills = ["new-consumer"]\n')
        _write(local / "skills/new-consumer/SKILL.md", '--8<-- "old.md"\n')
        return "yes"

    _answering(monkeypatch, adopt_partial)
    assert _kit(bare_project, "sync", "nextjs") == 3

    assert "new-consumer.toml" in capsys.readouterr().err
    assert project_config_path(bare_project).read_bytes() == before
    assert {path.name: path.read_text() for path in (local / "partials").iterdir()} == {
        "old.md": "Old grading.\n"
    }


@pytest.mark.parametrize("existing_copy", [False, True])
@pytest.mark.parametrize("layout", ["catalog", "directory"])
def test_linking_checks_the_upstream_partial_before_changing_the_project(
    bare_project: Path,
    catalog: Path,
    capsys: pytest.CaptureFixture[str],
    existing_copy: bool,
    layout: str,
) -> None:
    name = "nextjs" if layout == "catalog" else "legacy"
    source = catalog if layout == "catalog" else catalog / name
    document = _write(source / "skills/review-typescript/SKILL.md", '--8<-- "grading.md"\n')
    partial = _write(source / "partials/grading.md", "Grading.\n")
    if existing_copy:
        assert _kit(bare_project, "vendored", name) == 0
    partial.unlink()
    before = _loadout_tree(bare_project)

    assert _kit(bare_project, "linked", name) == 3

    assert f"{document}:1: missing partial" in capsys.readouterr().err
    assert _loadout_tree(bare_project) == before


def test_a_shared_partials_directory_is_reserved_but_its_namesake_manifest_can_vendor(
    bare_project: Path, catalog: Path
) -> None:
    _write(catalog / "skills/review-typescript/SKILL.md", '--8<-- "grading.md"\n')
    _write(catalog / "partials/grading.md", "Grading.\n")
    assert _kit(bare_project, "vendored", "nextjs") == 0
    before = _loadout_tree(bare_project)

    assert _kit(bare_project, "vendored", "PARTIALS") == 3
    assert _kit(bare_project, "linked", "partials") == 3

    assert _loadout_tree(bare_project) == before
    _write(catalog / "partials.toml", 'skills = ["review-typescript"]\n')
    assert _kit(bare_project, "vendored", "partials") == 0
    assert vendored_path(bare_project, "partials").name == "partials.toml"
    assert _kit(bare_project, "linked", "partials") == 0
    assert _loadout_tree(bare_project)["kits/partials/grading.md"] == b"Grading.\n"


def test_a_qualified_kit_cannot_adopt_a_shared_partial(
    bare_project: Path, catalog: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = catalog.parent.parent / "loadout.toml"
    manifest.write_text(manifest.read_text().replace('name = "ac"', 'name = "partials"'))
    _write(catalog / "grading.md.toml", "")
    _write(catalog / "skills/review-typescript/SKILL.md", '--8<-- "grading.md"\n')
    _write(catalog / "partials/grading.md", "# Grading\n")
    assert _kit(bare_project, "vendored", "nextjs") == 0
    before = _loadout_tree(bare_project)

    assert _kit(bare_project, "vendored", "partials/grading.md") == 3

    assert (
        "the catalog part folders (instructions, mcp, partials, permissions, skills) are reserved"
        in (capsys.readouterr().err)
    )
    assert _loadout_tree(bare_project) == before


@pytest.mark.parametrize("folder_link", [False, True])
def test_vendoring_a_directory_kit_refuses_to_copy_a_symlinked_partial(
    bare_project: Path, catalog: Path, capsys: pytest.CaptureFixture[str], folder_link: bool
) -> None:
    directory = catalog / "legacy"
    document = _write(directory / "skills/review/SKILL.md", '--8<-- "grading.md"\n')
    folder = directory / "partials"
    outside = _write(catalog.parent / "outside/grading.md", "Outside the kit.\n")
    if folder_link:
        link = folder
        link.symlink_to(outside.parent, target_is_directory=True)
    else:
        folder.mkdir()
        link = folder / "grading.md"
        link.symlink_to(outside)
    before = _loadout_tree(bare_project)

    assert _kit(bare_project, "vendored", "legacy") == 3

    assert f"{document}:1: path is a symlink: {link}" in capsys.readouterr().err
    assert _loadout_tree(bare_project) == before


@pytest.mark.parametrize("reference", ("../skills/global", "/tmp/skill", "nested/skill", ".."))
def test_references_cannot_escape_catalog(catalog: Path, reference: str) -> None:
    path = _write(catalog / "invalid.toml", f"skills = [{json.dumps(reference)}]\n")
    with pytest.raises(LoadoutError, match="catalog names"):
        load_catalog(path)


def test_qualified_catalog_name_vendors_valid_toml(bare_project: Path, catalog: Path) -> None:
    assert _kit(bare_project, "vendored", "ac/nextjs") == 0
    config = load_project_config(project_config_path(bare_project))
    assert config.kits == ("ac/nextjs",)
    assert (
        resolve_kit("ac/nextjs", bare_project).path == bare_project / "loadout/kits/ac/nextjs.toml"
    )


def test_commented_kit_list_remains_valid(bare_project: Path, catalog: Path) -> None:
    path = project_config_path(bare_project)
    path.write_text(path.read_text() + '"kits" = [] # keep this list\n')
    assert _kit(bare_project, "linked", "nextjs") == 0
    assert load_project_config(path).kits == ("nextjs",)
    assert "# keep this list" in path.read_text()


def test_catalog_parts_do_not_activate_global_outputs(catalog: Path) -> None:
    root = catalog.parent.parent
    _write(
        root / "loadout.toml",
        '[[source]]\nname = "ac"\npath = "loadout"\n[claude]\ninstructions = []\n',
    )
    _write(catalog.parent / "permissions.toml", "")
    _write(catalog.parent / "skills/active/SKILL.md", "---\nname: active\n---\nActive skill\n")
    parked = catalog.parents[2] / "parked-catalog"
    catalog.rename(parked)
    before = render_global(root)
    assert "Active skill" in before[catalog.parents[2] / ".claude/skills/active/SKILL.md"]
    parked.rename(catalog)
    assert render_global(root) == before
    _write(catalog / "skills/review-typescript/SKILL.md", "Changed referenced skill")
    _write(catalog / "instructions/typescript.md", "Changed referenced instructions")
    _write(catalog / "mcp/github.toml", '[github]\ntransport="stdio"\ncommand="changed"\n')
    _write(catalog / "permissions/node.toml", '[shell]\ndeny=["npm test"]\n')
    _write(catalog / "skills/unused/SKILL.md", "unused skill")
    _write(catalog / "mcp/unused.toml", "not even valid TOML")
    assert render_global(root) == before
    assert load_catalog(catalog / "nextjs.toml").skills()[0].name == "review-typescript"


def test_adding_second_kit_refuses_different_shared_bytes(
    bare_project: Path, catalog: Path
) -> None:
    assert _kit(bare_project, "vendored", "nextjs") == 0
    before = project_config_path(bare_project).read_bytes()
    (catalog / "instructions/typescript.md").write_text("new upstream")
    assert _kit(bare_project, "vendored", "react-native") == 3
    assert project_config_path(bare_project).read_bytes() == before


def test_shared_skill_sync_removes_retired_support_file(
    bare_project: Path, catalog: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    support = _write(catalog / "skills/review-typescript/scripts/check", "old script")
    support.chmod(0o755)
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits/skills/review-typescript/scripts/check"
    assert local.stat().st_mode & 0o777 == 0o755
    support.unlink()
    _answering(monkeypatch, lambda _: "yes")
    assert _kit(bare_project, "sync", "nextjs") == 0
    assert not local.exists()
    assert kit_divergence(bare_project) == []
    assert tree_hash(vendored_path(bare_project, "nextjs")) == tree_hash(catalog / "nextjs.toml")


def test_removing_reference_keeps_part_needed_by_other_kit(
    bare_project: Path, catalog: Path
) -> None:
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    (catalog / "nextjs.toml").write_text('instructions = ["nextjs"]\n')
    assert _kit(bare_project, "sync", "nextjs") == 0
    assert (
        bare_project / "loadout/kits/instructions/typescript.md"
    ).read_text() == "Shared TypeScript advice\n"
    assert kit_divergence(bare_project) == []


def test_new_local_skill_file_during_confirmation_refuses_update(
    bare_project: Path, catalog: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    (catalog / "instructions/typescript.md").write_text("new upstream")
    before = project_config_path(bare_project).read_bytes()

    def answer(_: str) -> str:
        _write(bare_project / "loadout/kits/skills/review-typescript/new.txt", "user edit")
        return "yes"

    _answering(monkeypatch, answer)
    assert _kit(bare_project, "sync", "nextjs") == 3
    assert project_config_path(bare_project).read_bytes() == before


def test_catalog_rejects_symlink_to_active_skill(catalog: Path) -> None:
    active = _write(catalog.parent / "skills/active/SKILL.md", "active")
    (catalog / "skills/link").symlink_to(active.parent)
    _write(catalog / "unsafe.toml", 'skills = ["link"]\n')
    with pytest.raises(LoadoutError, match="symlink"):
        load_catalog(catalog / "unsafe.toml")


def test_manifest_and_directory_same_name_are_ambiguous(tmp_path: Path, catalog: Path) -> None:
    (catalog / "nextjs").mkdir()
    with pytest.raises(LoadoutError, match="ambiguous"):
        resolve_kit("nextjs", tmp_path)


def test_unlisted_catalog_sync_cannot_bypass_provenance(bare_project: Path, catalog: Path) -> None:
    local = bare_project / "loadout/kits/nextjs.toml"
    _write(local, 'instructions = ["mine"]\n')
    own = _write(local.parent / "instructions/mine.md", "keep my local advice")
    before = project_config_path(bare_project).read_bytes()
    assert _kit(bare_project, "sync", "nextjs") == 3
    assert own.read_text() == "keep my local advice"
    assert project_config_path(bare_project).read_bytes() == before


def test_shared_update_rolls_back_a_write_failure(
    bare_project: Path, catalog: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    retired = _write(catalog / "skills/review-typescript/retired.sh", "retired script")
    retired.chmod(0o750)
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    local = bare_project / "loadout/kits"

    def snapshot() -> dict[Path, tuple[bytes, int]]:
        return {
            p.relative_to(local): (p.read_bytes(), p.stat().st_mode & 0o7777)
            for p in local.rglob("*")
            if p.is_file()
        }

    before = snapshot()
    original_config = project_config_path(bare_project).read_bytes()
    (catalog / "instructions/typescript.md").write_text("changed")
    retired.unlink()
    added = _write(catalog / "skills/review-typescript/added.sh", "new script")
    added.chmod(0o755)
    _answering(monkeypatch, lambda _: "yes")
    install = kit_vendor.atomic_install

    def fail(path: Path, content: kit_vendor.FrozenFile) -> None:
        if path == project_config_path(bare_project) and content.content != original_config:
            raise OSError("injected write failure")
        install(path, content)

    monkeypatch.setattr(kit_vendor, "atomic_install", fail)
    assert _kit(bare_project, "sync", "nextjs") == 3
    assert snapshot() == before
    assert project_config_path(bare_project).read_bytes() == original_config


def _part_source(root: Path, category: str) -> Path:
    return root / "loadout" / ("mcp.toml" if category == "mcp" else f"{category}.toml")


def test_shared_update_without_a_terminal_needs_yes(
    bare_project: Path, catalog: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review 2.9: no terminal means no answer, so it is refused, not read as "no"."""
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    (catalog / "instructions/typescript.md").write_text("Updated shared advice\n")
    before = project_config_path(bare_project).read_bytes()

    assert _kit(bare_project, "sync", "nextjs") == 2

    assert "--yes" in capsys.readouterr().err
    assert project_config_path(bare_project).read_bytes() == before
    assert _kit(bare_project, "sync", "nextjs", "--yes") == 0
    assert (
        bare_project / "loadout/kits/instructions/typescript.md"
    ).read_text() == "Updated shared advice\n"


def test_a_catalog_under_a_linked_folder_above_it_still_loads(
    tmp_path: Path, catalog: Path
) -> None:
    """Review 3, batch 4.1: the check ran to `/`, so a catalog reached through a link
    above it, such as a home under a linked prefix, was refused."""
    alias = tmp_path / "alias"
    alias.symlink_to(catalog.parent.parent, target_is_directory=True)
    folder = alias / "loadout/kits"

    loaded = load_catalog(folder / "nextjs.toml")

    assert folder / "skills/review-typescript/SKILL.md" in loaded.files()


def test_a_link_inside_a_catalog_is_still_refused(tmp_path: Path, catalog: Path) -> None:
    (tmp_path / "elsewhere.md").write_text("x\n")
    (catalog / "skills/review-typescript/notes.md").symlink_to(tmp_path / "elsewhere.md")

    with pytest.raises(LoadoutError, match=r"path is a symlink: .*review-typescript/notes\.md"):
        load_catalog(catalog / "nextjs.toml")


def test_linking_an_edited_vendored_catalog_is_refused_and_keeps_the_edits(
    bare_project: Path, catalog: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _kit(bare_project, "vendored", "nextjs") == 0
    local = bare_project / "loadout/kits/nextjs.toml"
    local.write_text('instructions = ["typescript"]\n')
    capsys.readouterr()

    assert _kit(bare_project, "linked", "nextjs") == 3

    assert capsys.readouterr().err == (
        "loadout: nextjs: vendored copy is modified or has no recorded provenance; switch to "
        "linked refused. Keep it vendored, or delete loadout/kits/nextjs.toml, "
        "loadout/kits/instructions/nextjs.md, loadout/kits/instructions/typescript.md, "
        "loadout/kits/mcp/github.toml, loadout/kits/permissions/node.toml, "
        "loadout/kits/skills/review-typescript and run `loadout kit add nextjs --linked` to "
        "discard the edits\n"
    )
    assert local.read_text() == 'instructions = ["typescript"]\n'
    assert resolve_kit("nextjs", bare_project).kind == "vendored"


def test_linking_an_unedited_vendored_catalog_removes_the_manifest(
    bare_project: Path, catalog: Path
) -> None:
    assert _kit(bare_project, "vendored", "nextjs") == 0

    assert _kit(bare_project, "linked", "nextjs") == 0

    assert resolve_kit("nextjs", bare_project).path == catalog / "nextjs.toml"
    assert load_project_config(project_config_path(bare_project)).kits == ("nextjs",)


def _loadout_tree(root: Path) -> dict[str, bytes]:
    folder = root / "loadout"
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file()
    }


def _follow_refusal(root: Path, refusal: str) -> int:
    match = re.search(r"or delete (.+) and run `loadout (kit add \S+ --linked)`", refusal)
    assert match is not None, refusal
    for shown in match[1].split(", "):
        path = root / shown
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
    return main([*match[2].split(), "--no-sync", "--root", str(root)])


def _clean_switch(root: Path) -> dict[str, bytes]:
    assert _kit(root, "vendored", "nextjs") == 0
    assert _kit(root, "linked", "nextjs") == 0
    return _loadout_tree(root)


def test_linking_a_vendored_catalog_returns_the_project_to_its_linked_state(
    bare_project: Path, catalog: Path
) -> None:
    assert _kit(bare_project, "linked", "nextjs") == 0
    linked = _loadout_tree(bare_project)

    assert _clean_switch(bare_project) == linked
    assert _clean_switch(bare_project) == linked
    assert linked["config.toml"].endswith(b'kits = ["nextjs"]\n')


@pytest.mark.parametrize(
    ("edited", "text"),
    [
        ("nextjs.toml", 'instructions = ["typescript"]\n'),
        ("instructions/nextjs.md", "Local Next.js advice\n"),
    ],
)
def test_following_the_link_refusal_reaches_the_clean_switch_state(
    bare_project: Path, catalog: Path, edited: str, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    clean = _clean_switch(bare_project)
    assert _kit(bare_project, "vendored", "nextjs") == 0
    (bare_project / "loadout/kits" / edited).write_text(text)
    capsys.readouterr()
    assert _kit(bare_project, "linked", "nextjs") == 3
    refusal = capsys.readouterr().err

    assert _follow_refusal(bare_project, refusal) == 0

    assert _loadout_tree(bare_project) == clean
    assert resolve_kit("nextjs", bare_project).path == catalog / "nextjs.toml"


def test_the_link_refusal_names_an_edited_part(
    bare_project: Path, catalog: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _kit(bare_project, "vendored", "nextjs") == 0
    assert _kit(bare_project, "vendored", "react-native") == 0
    (bare_project / "loadout/kits/instructions/nextjs.md").write_text("Local Next.js advice\n")
    capsys.readouterr()

    assert _kit(bare_project, "linked", "nextjs") == 3

    assert capsys.readouterr().err == (
        "loadout: nextjs: vendored copy is modified or has no recorded provenance; switch to "
        "linked refused. Keep it vendored, or delete loadout/kits/nextjs.toml, "
        "loadout/kits/instructions/nextjs.md, loadout/kits/permissions/node.toml and run "
        "`loadout kit add nextjs --linked` to discard the edits\n"
    )
    assert (bare_project / "loadout/kits/instructions/nextjs.md").read_text() == (
        "Local Next.js advice\n"
    )


@pytest.mark.parametrize("extra", [[], ["--yes"]])
def test_linking_a_vendored_catalog_removes_the_parts_only_it_uses(
    bare_project: Path, catalog: Path, extra: list[str]
) -> None:
    for name in ("nextjs", "react-native"):
        assert _kit(bare_project, "vendored", name) == 0
    shared = {
        path: content
        for path, content in _loadout_tree(bare_project).items()
        if path.startswith("kits/")
        and path
        not in {
            "kits/nextjs.toml",
            "kits/instructions/nextjs.md",
            "kits/permissions/node.toml",
        }
    }

    assert (
        main(["kit", "add", "--no-sync", "nextjs", "--linked", "--root", str(bare_project), *extra])
        == 0
    )

    after = _loadout_tree(bare_project)
    assert {path: content for path, content in after.items() if path.startswith("kits/")} == shared
    assert sorted(shared) == [
        "kits/instructions/typescript.md",
        "kits/mcp/github.toml",
        "kits/react-native.toml",
        "kits/skills/review-typescript/SKILL.md",
    ]
    config = load_project_config(project_config_path(bare_project))
    assert config.vendored_hash("react-native") == tree_hash(
        vendored_path(bare_project, "react-native")
    )
    assert resolve_kit("react-native", bare_project).kind == "vendored"


def test_vendoring_again_after_linking_takes_a_part_the_source_changed(
    bare_project: Path, catalog: Path
) -> None:
    _clean_switch(bare_project)
    (catalog / "instructions/typescript.md").write_text("Updated shared advice\n")

    assert _kit(bare_project, "vendored", "nextjs") == 0

    assert (
        bare_project / "loadout/kits/instructions/typescript.md"
    ).read_text() == "Updated shared advice\n"
