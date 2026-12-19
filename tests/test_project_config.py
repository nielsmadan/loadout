from __future__ import annotations

from pathlib import Path

import pytest

from loadout.errors import LoadoutError
from loadout.project import KNOWN_HARNESSES, PROJECT_PRESET, ProjectConfig, load_project_config


def write(tmp_path: Path, body: str) -> Path:
    d = tmp_path / "loadout"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "config.toml"
    p.write_text(body, encoding="utf-8")
    return p


def test_parses_the_harness_list(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude", "codex"]\n')
    assert load_project_config(path) == ProjectConfig(harnesses=("claude", "codex"))


def test_known_harnesses_are_the_eight_supported_names() -> None:
    assert (
        frozenset({"antigravity", "claude", "codex", "cursor", "devin", "droid", "opencode", "pi"})
        == KNOWN_HARNESSES
    )


def test_preset_has_an_entry_for_every_known_harness() -> None:
    """A harness with no PROJECT_PRESET entry would make project_slices raise a
    bare KeyError (exit 4) instead of a LoadoutError (exit 3) — milestone 4 adds
    no new exit codes."""
    assert set(PROJECT_PRESET) == KNOWN_HARNESSES


def test_unknown_harness_is_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude", "emacs"]\n')
    with pytest.raises(LoadoutError, match="emacs"):
        load_project_config(path)


def test_empty_harness_list_is_an_error(tmp_path: Path) -> None:
    path = write(tmp_path, "harnesses = []\n")
    with pytest.raises(LoadoutError, match="at least one harness"):
        load_project_config(path)


def test_missing_harnesses_key_is_an_error(tmp_path: Path) -> None:
    path = write(tmp_path, "\n")
    with pytest.raises(LoadoutError, match="harnesses"):
        load_project_config(path)


def test_unrecognised_key_is_an_error_not_ignored(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude"]\noutputs = "custom"\n')
    with pytest.raises(LoadoutError, match="outputs"):
        load_project_config(path)


@pytest.mark.parametrize("key", ("presets = false", 'artifacts = "artifacts.toml"'))
def test_removed_route_keys_are_unrecognised(tmp_path: Path, key: str) -> None:
    path = write(tmp_path, f'harnesses = ["claude"]\n{key}\n')
    with pytest.raises(LoadoutError, match=key.split(" ", 1)[0]):
        load_project_config(path)


def test_duplicate_harness_is_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude", "claude"]\n')
    with pytest.raises(LoadoutError, match="duplicate"):
        load_project_config(path)


def test_validation_error_names_the_config_file(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude", "claude"]\n')
    with pytest.raises(LoadoutError) as caught:
        load_project_config(path)
    assert str(caught.value).startswith(f"{path}: ")


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(LoadoutError, match="not found"):
        load_project_config(tmp_path / "loadout" / "config.toml")


def test_invalid_toml_raises(tmp_path: Path) -> None:
    path = write(tmp_path, "harnesses = [\n")
    with pytest.raises(LoadoutError, match="invalid TOML"):
        load_project_config(path)


def test_kits_are_parsed_in_listed_order(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude"]\nkits = ["web", "railway"]\n')
    assert load_project_config(path).kits == ("web", "railway")


def test_kits_defaults_to_empty(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude"]\n')
    assert load_project_config(path).kits == ()


def test_skill_policies_select_configured_agents(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        'harnesses = ["claude", "droid"]\n\n[skills.review]\nharnesses = ["droid"]\n',
    )

    config = load_project_config(path)

    assert config.skill_policies[0].name == "review"
    assert config.skill_policies[0].harnesses == ("droid",)


def test_skill_policy_rejects_an_unconfigured_harness(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        'harnesses = ["claude"]\n\n[skills.review]\nharnesses = ["droid"]\n',
    )

    with pytest.raises(
        LoadoutError, match=r"skills\.review names harness\(es\) this project lacks: droid"
    ):
        load_project_config(path)


def test_skill_policy_can_preserve_native_bytes(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        'harnesses = ["claude"]\n\n[skills.review]\nharnesses = ["claude"]\nrender = false\n',
    )

    assert load_project_config(path).skill_policies[0].render is False


def test_a_recorded_hash_is_read_back(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        'harnesses = ["claude"]\nkits = ["web"]\n\n[kit.web]\nvendored = "sha256:abc"\n',
    )
    assert load_project_config(path).vendored_hash("web") == "sha256:abc"


def test_no_recorded_hash_reads_back_as_none(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude"]\nkits = ["web"]\n')
    assert load_project_config(path).vendored_hash("web") is None


def test_a_duplicate_kit_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude"]\nkits = ["web", "web"]\n')
    with pytest.raises(LoadoutError, match="duplicate kit"):
        load_project_config(path)


def test_provenance_for_an_unlisted_kit_is_refused(tmp_path: Path) -> None:
    """A [kit.*] block for a name no longer in `kits` is dead state that
    would otherwise silently outlive the thing it describes."""
    path = write(
        tmp_path,
        'harnesses = ["claude"]\nkits = ["web"]\n\n[kit.railway]\nvendored = "sha256:abc"\n',
    )
    with pytest.raises(LoadoutError, match="railway"):
        load_project_config(path)


def test_a_kit_block_may_not_carry_a_path(tmp_path: Path) -> None:
    """Names only: a local path in a committed file is wrong for everyone who is
    not its author."""
    path = write(
        tmp_path,
        'harnesses = ["claude"]\nkits = ["web"]\n\n[kit.web]\npath = "/home/me/ac/kits/web"\n',
    )
    with pytest.raises(LoadoutError, match="path"):
        load_project_config(path)


def test_a_kit_name_must_be_a_non_empty_string(tmp_path: Path) -> None:
    path = write(tmp_path, 'harnesses = ["claude"]\nkits = [""]\n')
    with pytest.raises(LoadoutError, match="non-empty"):
        load_project_config(path)


def test_a_sync_table_is_refused_and_named_for_the_global_source(tmp_path: Path) -> None:
    config = write(tmp_path, 'harnesses = ["claude"]\n\n[sync]\nmodel_changes = "adopt"\n')

    with pytest.raises(
        LoadoutError, match=r"\[sync\] is refused: model_changes is set in the global"
    ):
        load_project_config(config)
