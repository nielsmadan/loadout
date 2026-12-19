"""The round trip against the bytes the project actually ships.

tests/fixtures/expected/ is the reviewed output of every renderer over the
fixture source. Extracting from those files and rendering again is the spec's
acceptance criterion — `render(extract(x)) == x` — run over real artifacts
rather than over rules this test made up: a 208-line Claude settings base, a
foreign key preserved from a co-owned file, a server name with a dot, and a
command deliberately listed in two categories.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from loadout.extract import (
    Extraction,
    ValueExtraction,
    extract,
    extract_codex_servers,
    extract_value,
)
from loadout.permissions.renderers import (
    RENDERERS,
    DocumentJsonSpec,
    JsonSpec,
    MergedJsonSpec,
    TextSpec,
    ValueSpec,
    ValuesSpec,
)
from loadout.permissions.rules import Rules
from loadout.project import PROJECT_PRESET
from loadout.servers import render_codex_servers
from test_extract_roundtrip import NOT_INVERTED

EXPECTED = Path(__file__).parent / "fixtures" / "expected"

# The global-scope manifest is tests/fixtures/loadout.toml; each `[permissions.*]`
# block names an output and a renderer, and both profiles emit the same set. Its
# [claude] block writes Claude's settings.json, held under destinations/.
GLOBAL_DESTINATIONS = {"settings.json": "claude"}
GLOBAL_RENDERERS = {
    "antigravity.json": "antigravity",
    "claude.json": "claude",
    "claude-mcp.json": "claude-mcp-permissions",
    "codex.rules": "codex",
    "codex-mcp.toml": "codex-mcp-permissions",
    "cursor.json": "cursor",
    "cursor-servers.json": "cursor-servers",
    "devin.json": "devin",
    "devin-servers.json": "devin-servers",
    "droid.json": "droid",
    "opencode.json": "opencode",
    "pi.json": "pi",
    "pi-servers.json": "pi-servers",
}
# Shipped, and read back by a test of their own below rather than by the loop: a
# merged renderer owns one key of its file, and the Codex two have no registered
# inverse (see NOT_INVERTED).
COVERED_BELOW = {"claude-servers.json", "codex-servers.toml", "codex-config.toml"}


def _artifacts() -> list[tuple[Path, str]]:
    found = [
        (path, GLOBAL_RENDERERS[path.name])
        for profile in ("default", "variant")
        for path in sorted((EXPECTED / profile / "perm").glob("*"))
        if path.name in GLOBAL_RENDERERS
    ]
    found += [
        (EXPECTED / profile / "destinations" / name, renderer)
        for profile in ("default", "variant")
        for name, renderer in GLOBAL_DESTINATIONS.items()
    ]
    found += [
        (EXPECTED / "project" / spec.output, spec.renderer)
        for slices in PROJECT_PRESET.values()
        for spec in slices.values()
        if spec.output is not None
        and spec.renderer is not None
        # Deferred the same way test_extract_roundtrip.py defers them: no
        # inverse exists yet, so there is nothing this round trip could extract.
        and spec.renderer not in NOT_INVERTED
        # A `owned_key` slice writes one key of a file another slice also owns
        # (opencode-servers' `mcp` inside opencode.json), so the whole-file byte
        # comparison this loop drives does not apply — see
        # test_the_shipped_opencode_mcp_key_round_trips below instead.
        and spec.owned_key is None
        # A ValuesSpec contributes several keys to a document another slice
        # also owns, so it gets the same value-level check below.
        and not isinstance(RENDERERS[spec.renderer], ValuesSpec)
        and (EXPECTED / "project" / spec.output).is_file()
    ]
    return found


ARTIFACTS = _artifacts()

IDS = [str(path.relative_to(EXPECTED)) for path, _ in ARTIFACTS]


def _load(path: Path, name: str) -> object:
    if isinstance(RENDERERS[name], TextSpec):
        return path.read_text()
    return json.loads(path.read_text())


def _serialize(name: str, document: object) -> str:
    spec = RENDERERS[name]
    if isinstance(spec, TextSpec):
        assert isinstance(document, str)
        return document
    # `DocumentJsonSpec` (`claude-project-servers`) owns its file outright, the
    # same as a `JsonSpec`, and is serialized the same way `emit.py:
    # compose_permission_document` serializes one: `_serialize_json`'s default
    # `ensure_ascii=False`, since the spec itself carries no such flag.
    ensure_ascii = spec.ensure_ascii if isinstance(spec, JsonSpec) else False
    # A `MergedJsonSpec` rendering from rules (`cursor`) follows the newline convention
    # of the file it merges into, and a staged copy starts from none: no final newline.
    if isinstance(spec, MergedJsonSpec):
        return json.dumps(document, indent=2, ensure_ascii=False)
    assert isinstance(spec, JsonSpec | DocumentJsonSpec)
    return json.dumps(document, indent=2, ensure_ascii=ensure_ascii) + "\n"


# The only shipped artifacts extraction cannot reproduce. Listed rather than
# skipped by a truthiness check, so the set cannot quietly grow.
LOSSY = {"default/perm/codex.rules", "variant/perm/codex.rules"}


def _extraction(name: str, document: object) -> Extraction | ValueExtraction:
    """`DocumentJsonSpec` and `ValueSpec` both invert through `extract_value`,
    since both take the parsed document their key holds — see the comment
    above `VALUE_EXTRACTORS` in extract.py. Every other renderer here is a
    `Rules`-carrying `TextSpec`/`JsonSpec`, inverted through `extract`.
    """
    spec = RENDERERS[name]
    if isinstance(spec, DocumentJsonSpec | ValueSpec):
        return extract_value(name, document)
    return extract(name, document)


def _rerender(path: Path, name: str) -> str:
    spec = RENDERERS[name]
    document = _load(path, name)
    extraction = _extraction(name, document)
    if isinstance(extraction, ValueExtraction):
        assert isinstance(spec, DocumentJsonSpec)
        again = spec.fn(extraction.value)
    else:
        again = (
            spec.fn(extraction.rules)
            if isinstance(spec, TextSpec)
            else spec.fn(extraction.rules, extraction.base)
        )
    return _serialize(name, again)


@pytest.mark.parametrize(
    ("path", "name"),
    [pair for pair, artifact_id in zip(ARTIFACTS, IDS, strict=True) if artifact_id not in LOSSY],
    ids=[artifact_id for artifact_id in IDS if artifact_id not in LOSSY],
)
def test_a_shipped_artifact_extracts_and_renders_back_to_itself(path: Path, name: str) -> None:
    assert _rerender(path, name) == path.read_text()


def test_only_the_listed_artifacts_report_a_loss() -> None:
    reported = {
        artifact_id
        for (path, name), artifact_id in zip(ARTIFACTS, IDS, strict=True)
        if _extraction(name, _load(path, name)).notes
    }
    assert reported == LOSSY


def test_the_shipped_opencode_mcp_key_round_trips() -> None:
    """`opencode-servers` is a `ValueSpec` sharing opencode.json with `opencode`,
    so it does not appear in `ARTIFACTS` — there is no whole file for it to own
    and no byte-identical file to compare against. Its round trip is one key's
    value instead, the same shape `test_extract_servers.py` already covers, and
    this test is the one place it is checked against a shipped artifact rather
    than a rule this test made up.
    """
    spec = RENDERERS["opencode-servers"]
    assert isinstance(spec, ValueSpec)
    document = json.loads((EXPECTED / "project" / "opencode.json").read_text())
    extraction = extract_value("opencode-servers", document)
    assert extraction.notes == ()
    assert spec.fn(extraction.value) == document["mcp"]


def test_the_shipped_droid_plugin_values_round_trip() -> None:
    spec = RENDERERS["droid-plugins"]
    assert isinstance(spec, ValuesSpec)
    document = json.loads((EXPECTED / "project" / ".factory/settings.json").read_text())
    extraction = extract_value("droid-plugins", document)
    assert extraction.notes == ()
    rendered = spec.fn(extraction.value)
    assert {key: document[key] for key in rendered} == rendered


@pytest.mark.parametrize("profile", ["default", "variant"])
def test_the_shipped_codex_rules_reports_the_globs_it_cannot_categorise(profile: str) -> None:
    """render_codex lists globs in a comment block with no decision attached.

    Nothing in the file says whether `gamma-*` was allowed, asked or denied, so
    it is reported rather than guessed at — and everything Codex *can* state
    still renders back exactly.
    """
    path = EXPECTED / profile / "perm" / "codex.rules"
    extraction = extract("codex", path.read_text())
    assert [note.detail for note in extraction.notes] == [
        "codex: skipped glob 'gamma-*' has no category",
        "codex: skipped glob 'delta run --tag=*' has no category",
        "codex: skipped glob 'kappa run *' has no category",
    ]
    assert _rerender(path, "codex") == path.read_text().split("\n# Skipped")[0].rstrip("\n") + "\n"


def test_every_shipped_permission_artifact_is_covered() -> None:
    """A new renderer must not slip past this file by landing an artifact nobody reads."""
    on_disk = {
        path.name
        for profile in ("default", "variant")
        for path in (EXPECTED / profile / "perm").glob("*")
    }
    assert on_disk == set(GLOBAL_RENDERERS) | COVERED_BELOW


@pytest.mark.parametrize("profile", ["default", "variant"])
def test_the_shipped_claude_global_servers_round_trip(profile: str) -> None:
    spec = RENDERERS["claude-servers"]
    assert isinstance(spec, MergedJsonSpec)
    document = json.loads((EXPECTED / profile / "perm" / "claude-servers.json").read_text())
    extraction = extract_value("claude-servers", document)
    assert extraction.notes == ()
    assert spec.fn(Rules(), extraction.value) == document


@pytest.mark.parametrize("profile", ["default", "variant"])
def test_the_shipped_codex_servers_round_trip(profile: str) -> None:
    text = (EXPECTED / profile / "perm" / "codex-servers.toml").read_text()
    extraction = extract_codex_servers(text)
    assert extraction.notes == ()
    assert render_codex_servers(extraction.value) == text


def _merged(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _merged(left[key], right[key])
        if isinstance(left.get(key), dict) and isinstance(right.get(key), dict)
        else right.get(key, left.get(key))
        for key in {**left, **right}
    }


@pytest.mark.parametrize("profile", ["default", "variant"])
def test_the_shipped_codex_config_is_its_definitions_and_its_policy(profile: str) -> None:
    """codex-config has no inverse of its own: it is codex-servers' definitions and
    codex-mcp-permissions' policy in one table, and each of those round-trips."""
    perm = EXPECTED / profile / "perm"
    combined = tomllib.loads((perm / "codex-config.toml").read_text())["mcp_servers"]
    definitions = tomllib.loads((perm / "codex-servers.toml").read_text())["mcp_servers"]
    policy = tomllib.loads((perm / "codex-mcp.toml").read_text())["mcp_servers"]
    assert combined == _merged(definitions, policy)
