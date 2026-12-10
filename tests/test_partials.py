from __future__ import annotations

import json
from pathlib import Path

import pytest

from loadout.cli import main
from loadout.emit import render_global
from loadout.files import write_outputs
from registration import register

pytestmark = pytest.mark.integration

INCLUDE = '--8<-- "review-grading.md"'
HARNESSES = ("claude", "codex", "cursor", "devin", "droid", "opencode", "pi")
GLOBAL_SKILLS = (
    ".claude/skills",
    ".codex/skills",
    ".cursor/skills",
    ".config/devin/skills",
    ".factory/skills",
    ".config/opencode/skills",
    ".pi/agent/skills",
)


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _global(root: Path, *harnesses: str, policies: str = "") -> Path:
    tables = "".join(f"\n[{name}]\n" for name in harnesses)
    _write(
        root / "loadout.toml",
        '[[source]]\nname = "a"\npath = "."\nuse = ["skills", "agents"]\n' + tables + policies,
    )
    return register(root)


def _skill(root: Path, name: str, body: str) -> Path:
    return _write(
        root / "skills" / name / "SKILL.md",
        f"---\nname: {name}\ndescription: Review code.\n---\n\n{body}",
    )


def _project(root: Path, options: str = "") -> Path:
    _write(root / "loadout/config.toml", 'harnesses = ["claude"]\n' + options)
    return root / "loadout"


def test_every_global_harness_gets_the_same_bytes_as_the_written_out_skills(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _global(tmp_path / "source", *HARNESSES)
    names = ("review", "review-tests", "review-repo")
    block = "## Review grading\n\nGrade the demonstrated consequence.\n\n"
    partial = _write(source / "partials/review-grading.md", block)
    _write(source / "partials/unused/SKILL.md", "Unused partial folder.\n")
    templates = {name: f"# {name}\n\n{INCLUDE}\n\nRead the whole result.\n" for name in names}
    templates["review-repo"] = templates["review-repo"].replace(
        INCLUDE, f"{INCLUDE}\n\nReach is part of a repo review."
    )
    support = _write(source / "skills/review/notes.md", INCLUDE + "\n")
    for name, template in templates.items():
        _skill(source, name, template.replace(INCLUDE, block.removesuffix("\n")))
    expected_paths = {
        fake_home / folder / name / "SKILL.md" for folder in GLOBAL_SKILLS for name in names
    }
    assert main(["sync", "--global"]) == 0
    full = {path: path.read_bytes() for path in expected_paths}

    for name, template in templates.items():
        _skill(source, name, template)
    assert main(["sync", "--global"]) == 0

    assert {path: path.read_bytes() for path in expected_paths} == full
    for folder in GLOBAL_SKILLS:
        installed = fake_home / folder
        assert sorted(path.name for path in installed.iterdir()) == sorted(names)
        assert (installed / "review/notes.md").read_bytes() == support.read_bytes()

    capsys.readouterr()
    assert main(["check", "--global", "--json"]) == 0
    clean = json.loads(capsys.readouterr().out)
    assert (clean["status"], clean["drift"]) == ("clean", [])
    partial.write_text("Updated grading.\n", encoding="utf-8")
    assert main(["check", "--global", "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "drift"
    assert {Path(item["path"]) for item in result["drift"]} == expected_paths
    assert main(["sync", "--global"]) == 0
    assert all(b"Updated grading.\n" in path.read_bytes() for path in expected_paths)


def test_partial_markup_stays_inside_its_surrounding_harness_section(
    tmp_path: Path, fake_home: Path
) -> None:
    source = _global(tmp_path / "source", "claude", "codex")
    example = '~~~~markdown\n~~~\n--8<-- "example-only.md"\n~~~~'
    inline_span = "```inline code```"
    _write(
        source / "partials/review-grading.md",
        "Shared grading.\n::: claude\nClaude details.\n:::\n::: codex\nCodex details.\n:::\n"
        + example
        + "\n",
    )
    _skill(source, "review", f"{inline_span}\n::: claude\n{INCLUDE}\n:::\n{example}\nEnd.\n")

    assert main(["sync", "--global"]) == 0

    claude = (fake_home / ".claude/skills/review/SKILL.md").read_text(encoding="utf-8")
    codex = (fake_home / ".codex/skills/review/SKILL.md").read_text(encoding="utf-8")
    assert claude.split(" -->\n", 1)[1] == (
        f"\n{inline_span}\nShared grading.\nClaude details.\n{example}\n{example}\nEnd.\n"
    )
    assert codex.split(" -->\n", 1)[1] == f"\n{inline_span}\n{example}\nEnd.\n"


def test_a_negated_section_inside_a_partial_goes_to_every_other_harness(
    tmp_path: Path, fake_home: Path
) -> None:
    source = _global(tmp_path / "source", "claude", "codex")
    _write(source / "partials/review-grading.md", "Shared.\n::: !claude\nNot Claude.\n:::\n")
    _skill(source, "review", f"{INCLUDE}\nEnd.\n")

    assert main(["sync", "--global"]) == 0

    claude = (fake_home / ".claude/skills/review/SKILL.md").read_text(encoding="utf-8")
    codex = (fake_home / ".codex/skills/review/SKILL.md").read_text(encoding="utf-8")
    assert claude.split(" -->\n", 1)[1] == "\nShared.\nEnd.\n"
    assert codex.split(" -->\n", 1)[1] == "\nShared.\nNot Claude.\nEnd.\n"


def test_a_global_skill_and_agent_share_catalog_partials_and_prefer_local_ones(
    tmp_path: Path, fake_home: Path
) -> None:
    source = _global(tmp_path / "source", "claude")
    _write(source / "partials/review-grading.md", "Local grading.\n")
    _write(source / "kits/partials/review-grading.md", "Catalog grading.\n")
    _write(source / "kits/partials/scope.md", "Catalog scope.\n")
    body = INCLUDE + '\n--8<-- "scope.md"\n'
    _skill(source, "review", body)
    agent = _write(source / "agents/reviewer.md", "---\ndescription: Reviewer\n---\n" + body)

    assert main(["sync", "--global"]) == 0

    skill = fake_home / ".claude/skills/review/SKILL.md"
    target_agent = fake_home / ".claude/agents/reviewer.md"
    assert skill.read_text(encoding="utf-8").endswith("Local grading.\nCatalog scope.\n")
    assert target_agent.read_text(encoding="utf-8").endswith("Local grading.\nCatalog scope.\n")
    (source / "partials/review-grading.md").unlink()
    assert main(["sync", "--global"]) == 0
    assert skill.read_text(encoding="utf-8").endswith("Catalog grading.\nCatalog scope.\n")
    assert target_agent.read_text(encoding="utf-8").endswith("Catalog grading.\nCatalog scope.\n")
    assert agent.read_text(encoding="utf-8").endswith(body)


def test_project_and_directory_kit_resolve_their_own_partials(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    global_source = _global(tmp_path / "global", "claude")
    _write(global_source / "partials/review-grading.md", "Global grading.\n")
    project = tmp_path / "project"
    source = _project(project, 'kits = ["web"]\n')
    project_partial = _write(source / "partials/review-grading.md", "Project grading.\n")
    _write(source / "kits/partials/review-grading.md", "Catalog grading.\n")
    kit = source / "kits/web"
    kit_partial = _write(kit / "partials/review-grading.md", "Kit grading.\n")
    own = _skill(source, "review", INCLUDE + "\n")
    kit_skill = _skill(kit, "web-review", INCLUDE + "\n")
    _write(source / "agents/reviewer.md", "---\ndescription: Reviewer\n---\n" + INCLUDE + "\n")

    assert main(["sync", "--root", str(project)]) == 0

    destination = project / ".claude"
    skill = destination / "skills/review/SKILL.md"
    before = skill.read_bytes()
    assert before.endswith(b"Project grading.\n")
    assert (destination / "agents/reviewer.md").read_bytes().endswith(b"Project grading.\n")
    assert (destination / "skills/web-review/SKILL.md").read_bytes().endswith(b"Kit grading.\n")

    project_partial.unlink()
    assert main(["sync", "--root", str(project)]) == 3
    assert f"{own}:6: missing partial" in capsys.readouterr().err
    assert skill.read_bytes() == before
    _write(project_partial, "Project grading.\n")
    kit_partial.unlink()
    assert main(["sync", "--root", str(project)]) == 3
    assert f"{kit_skill}:6: missing partial" in capsys.readouterr().err
    assert (destination / "skills/web-review/SKILL.md").read_bytes().endswith(b"Kit grading.\n")


@pytest.mark.parametrize(
    ("directive", "partial", "error"),
    [
        ("    " + INCLUDE, "", "invalid include"),
        (INCLUDE + " ", "", "invalid include"),
        ("--8<--", "", "invalid include"),
        ('--8< "review-grading.md"', "", "invalid include"),
        ("--8<-- 'review-grading.md'", "", "invalid include"),
        ('--8<-- "../review-grading.md"', "", "invalid include"),
        ('--8<-- "review..grading.md"', "", "invalid include"),
        ('--8<-- "sub/review-grading.md"', "", "invalid include"),
        ('--8<-- "sub\\review-grading.md"', "", "invalid include"),
        (INCLUDE, None, "missing partial"),
        (INCLUDE, '--8<-- "next.md"\n', "inside a partial"),
        (INCLUDE, "~~~markdown\nUnterminated example.\n", "code fence"),
        (INCLUDE, "::: claude\nUnterminated section.\n", "never closed"),
        (INCLUDE, "::: claudee\nUnknown harness.\n:::\n", "review-grading.md:1: unknown harness"),
        (
            INCLUDE,
            "x\n::: !claudee\nUnknown harness.\n:::\n",
            "review-grading.md:2: unknown harness",
        ),
        (INCLUDE, "::: claude !codex\nMixed.\n:::\n", "review-grading.md:1: a ::: marker mixes"),
        (INCLUDE, ":::\n", "never opened"),
    ],
)
def test_refused_include_names_the_skill_and_line_without_replacing_output(
    fake_home: Path,
    capsys: pytest.CaptureFixture[str],
    directive: str,
    partial: str | None,
    error: str,
) -> None:
    source = _global(fake_home / "source", "claude")
    _skill(source, "review", "Original review.\n")
    assert main(["sync", "--global"]) == 0
    output = fake_home / ".claude/skills/review/SKILL.md"
    before = output.read_bytes()
    if partial is not None:
        _write(source / "partials/review-grading.md", partial)
    document = _skill(source, "review", directive + "\n")

    assert main(["sync", "--global"]) == 3

    stderr = capsys.readouterr().err
    assert f"{document}:6:" in stderr
    assert error in stderr
    assert output.read_bytes() == before


def test_render_false_preserves_fenced_examples_and_refuses_an_include(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _global(tmp_path / "source", "claude", policies="\n[skills.review]\nrender = false\n")
    document = _skill(source, "review", f"~~~md\n{INCLUDE}\n~~~\n")
    before = document.read_bytes().replace(b"\n", b"\r\n")
    document.write_bytes(before)
    assert main(["sync", "--global"]) == 0
    output = fake_home / ".claude/skills/review/SKILL.md"
    assert output.read_bytes() == before
    _write(source / "partials/review-grading.md", "Grading.\n")
    _skill(source, "review", INCLUDE + "\n")

    assert main(["sync", "--global"]) == 3

    assert f"{document}:6: includes require render = true" in capsys.readouterr().err
    assert output.read_bytes() == before


def test_render_false_writes_the_bytes_that_passed_validation(
    tmp_path: Path, fake_home: Path
) -> None:
    source = _global(tmp_path / "source", "claude", policies="\n[skills.review]\nrender = false\n")
    document = _skill(source, "review", "Original review.\n")
    document.chmod(0o751)
    before = document.read_bytes()
    outputs = render_global(source)

    document.write_text(INCLUDE + "\n", encoding="utf-8")
    write_outputs(outputs)

    installed = fake_home / ".claude/skills/review/SKILL.md"
    assert installed.read_bytes() == before
    assert installed.stat().st_mode & 0o777 == 0o751


def test_partial_lookup_uses_the_exact_filename(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _global(tmp_path / "source", "claude")
    document = _skill(source, "review", INCLUDE + "\n")
    _write(source / "partials/Review-Grading.md", "Different spelling.\n")

    assert main(["sync", "--global"]) == 3
    assert f"{document}:6: missing partial 'review-grading.md'" in capsys.readouterr().err


def test_a_symlinked_partial_is_refused_before_using_the_catalog_fallback(
    tmp_path: Path, fake_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _global(tmp_path / "source", "claude")
    body = _skill(source, "review", INCLUDE + "\n")
    (source / "partials").mkdir()
    link = source / "partials/review-grading.md"
    link.symlink_to(_write(tmp_path / "outside.md", "Outside text.\n"))
    _write(source / "kits/partials/review-grading.md", "Catalog grading.\n")

    assert main(["sync", "--global"]) == 3

    assert f"{body}:6: path is a symlink: {link}" in capsys.readouterr().err
    assert not (fake_home / ".claude/skills/review/SKILL.md").exists()


@pytest.mark.parametrize("linked_skill", [False, True])
def test_project_containment_reports_the_include_that_names_an_escaping_link(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], linked_skill: bool
) -> None:
    project = tmp_path / "project"
    source = _project(project)
    document = _skill(source, "review", INCLUDE + "\n")
    if linked_skill:
        real = source / "content/review"
        real.parent.mkdir()
        document.parent.rename(real)
        document.parent.symlink_to(real, target_is_directory=True)
    (source / "partials").mkdir()
    link = source / "partials/review-grading.md"
    link.symlink_to(_write(tmp_path / "outside.md", "Outside text.\n"))

    assert main(["sync", "--root", str(project)]) == 3

    stderr = capsys.readouterr().err
    assert "refusing to read through a link out of loadout/" in stderr
    assert f"{document}:6" in stderr
    assert "as a regular file" in stderr
    assert not (project / ".claude/skills/review/SKILL.md").exists()
