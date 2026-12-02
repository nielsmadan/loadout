from __future__ import annotations

import datetime
from pathlib import Path

import pytest

from loadout.model_changes import (
    KeyChange,
    ModelChange,
    ModelFile,
    adoptions,
    covered_by,
    pending_note,
    restored_line,
    whole_file_changes,
    without_model_keys,
)
from loadout.output import sha256
from loadout.written import canonical, text_entry

DROID = ("sessionDefaultSettings.model", "sessionDefaultSettings.reasoningEffort")


def test_a_key_below_a_model_key_is_covered_by_it() -> None:
    assert covered_by(("selectedModel",), "selectedModel.modelId")
    assert covered_by(("agent.model",), "agent.model")
    assert not covered_by(("agent.model",), "agent.subagent_model")


def test_a_table_left_empty_goes_with_its_model_keys() -> None:
    document = {"theme": "dark", "sessionDefaultSettings": {"model": "opus"}}

    assert without_model_keys(document, DROID) == {"theme": "dark"}


def test_a_table_keeping_another_key_stays() -> None:
    document = {"sessionDefaultSettings": {"model": "opus", "autonomyLevel": "low"}}

    assert without_model_keys(document, DROID) == {
        "sessionDefaultSettings": {"autonomyLevel": "low"}
    }


def test_only_the_model_keys_differing_is_a_model_change() -> None:
    rendered = '{"model": "opus", "theme": "dark"}'

    changes = whole_file_changes(
        '{"model": "sonnet", "theme": "dark"}', rendered, (), ("model",), "json"
    )

    assert changes == (KeyChange("model", (True, "sonnet"), (True, "opus")),)
    assert (
        whole_file_changes(
            '{"model": "sonnet", "theme": "light"}', rendered, (), ("model",), "json"
        )
        is None
    )


def test_a_variant_the_guard_accepts_matches_once_the_model_keys_are_set_aside() -> None:
    committed = '{"model": "opus", "theme": "dark"}'

    changes = whole_file_changes(
        '{"model": "sonnet", "theme": "dark"}',
        '{"model": "opus", "theme": "light"}',
        (committed,),
        ("model",),
        "json",
    )

    assert changes == (KeyChange("model", (True, "sonnet"), (True, "opus")),)


def _change(
    key: str, value: object, path: str = "/home/.claude/settings.json", *, contested: bool = False
) -> ModelChange:
    item = KeyChange(key, (True, value), (True, "opus"), contested)
    return ModelChange(Path(path), (item,))


def _adopt(
    change: ModelChange, fragments: dict[Path, dict[str, object]], **file: object
) -> tuple[list[object], list[str]]:
    model = ModelFile((change.changes[0].key,), tuple(fragments), "settings", **file)
    found, refusals = adoptions([change], {change.path: model}, fragments)
    return [adoption.document for adoption in found], [refusal.reason for refusal in refusals]


def test_adopt_writes_to_the_fragment_setting_the_key_else_the_last(tmp_path: Path) -> None:
    base, own = tmp_path / "base.json", tmp_path / "own.json"
    change = ModelChange(
        Path("/home/.claude/settings.json"),
        (
            KeyChange("model", (True, "sonnet"), (True, "opus")),
            KeyChange("modelSettings", (True, {"opus": "max"}), (False, None)),
        ),
    )
    files = {change.path: ModelFile(("model", "modelSettings"), (base, own), "settings")}
    contents = {base: {"model": "opus"}, own: {"theme": "dark"}}

    found, refusals = adoptions([change], files, contents)

    assert refusals == []
    assert {adoption.fragment: adoption.document for adoption in found} == {
        base: {"model": "sonnet"},
        own: {"theme": "dark", "modelSettings": {"opus": "max"}},
    }


SECRET = "sk-ant-api03-" + "a" * 40


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("model", SECRET),
        ("apiKey", "plain"),
        ("modelSettings", {"opus": {"apiKey": "plain"}}),
        ("modelSettings", {"headers": {"X-Org-Id": "a8f3kq93jf02kd93kf0"}}),
    ],
    ids=["shape", "key", "nested-key", "header"],
)
def test_adopt_refuses_a_value_that_looks_like_a_secret(
    tmp_path: Path, key: str, value: object
) -> None:
    documents, reasons = _adopt(_change(key, value), {tmp_path / "own.json": {}})

    assert documents == []
    assert reasons == ["its value looks like a secret, which sync does not write into the source"]


@pytest.mark.parametrize(
    ("change", "fragment", "file", "reason"),
    [
        (
            _change("model", datetime.date(2026, 1, 1)),
            {},
            {},
            "its value has no JSON form",
        ),
        (
            _change("model", "sonnet", contested=True),
            {"model": "haiku"},
            {},
            "the source changed it too since the last sync",
        ),
        (
            _change("sessionDefaultSettings.model", "sonnet"),
            {"sessionDefaultSettings": "low"},
            {},
            "holds something other than a table on its path",
        ),
        (
            _change("model", "sonnet"),
            {},
            {"foreign": True},
            "is in another source, which sync does not write into",
        ),
    ],
    ids=["no-json-form", "contested", "scalar-parent", "other-source"],
)
def test_adopt_refuses_what_it_cannot_write_into_the_source(
    tmp_path: Path,
    change: ModelChange,
    fragment: dict[str, object],
    file: dict[str, object],
    reason: str,
) -> None:
    path = tmp_path / "own.json"
    extra = {"foreign": frozenset({path})} if file else {}

    documents, reasons = _adopt(change, {path: fragment}, **extra)

    assert documents == []
    assert reasons == [reason]


def test_adopt_refuses_a_key_a_later_fragment_overrides(tmp_path: Path) -> None:
    base, override = tmp_path / "base.json", tmp_path / "droid.json"
    change = _change("sessionDefaultSettings.model", "sonnet")

    documents, reasons = _adopt(
        change,
        {
            base: {"sessionDefaultSettings": {"model": "opus"}},
            override: {"sessionDefaultSettings": None},
        },
    )

    assert documents == []
    assert reasons == [
        "another fragment decides it after the one adopt writes, so the harness would not get it"
    ]


def test_two_files_adopting_different_values_into_one_key_are_refused(tmp_path: Path) -> None:
    own = tmp_path / "own.json"
    first = _change("model", "sonnet")
    second = _change("model", "haiku", "/home/.claude-work/settings.json")
    files = {change.path: ModelFile(("model",), (own,), "settings") for change in (first, second)}

    found, refusals = adoptions([first, second], files, {own: {}})

    assert found == []
    assert [(refusal.path, refusal.reason) for refusal in refusals] == [
        (second.path, "another file adopts a different value for it")
    ]


def test_a_secret_or_nested_value_is_never_shown() -> None:
    secret = KeyChange("model", (True, SECRET), (True, "opus"))
    nested = KeyChange("modelSettings", (True, {"opus": "max"}), (True, {"opus": "high"}))

    assert restored_line("settings.json", secret) == (
        "restored model in settings.json (was another value)"
    )
    assert restored_line("settings.json", nested) == (
        "restored modelSettings in settings.json (was another value)"
    )


def test_a_scalar_on_another_key_s_path_leaves_the_model_hash_in_place() -> None:
    entry = text_entry(
        Path("settings.json"), '{"model": "opus", "agent": "reviewer"}', ("model", "agent.model")
    )

    assert dict(entry.model_sha256) == {"model": sha256(canonical("opus").encode())}


def test_a_shown_value_never_carries_terminal_control_characters() -> None:
    item = KeyChange("model", (True, "x\x1b[2J\rwrote ~/.ssh/config"), (True, "opus"))

    assert restored_line("~/.claude/settings.json", item) == (
        'restored model in ~/.claude/settings.json (was "x\\u001b[2J\\rwrote ~/.ssh/config")'
    )


def test_the_check_note_says_what_adopt_does_with_several_keys() -> None:
    change = ModelChange(
        Path("pi.json"),
        (
            KeyChange("defaultModel", (True, "sonnet"), (True, "opus")),
            KeyChange("defaultThinkingLevel", (True, "high"), (False, None)),
        ),
    )

    assert pending_note("pi.json", change, adopting=True) == (
        "pi.json: defaultModel, defaultThinkingLevel were changed outside loadout; the next "
        "`loadout sync` adopts them into the source"
    )
    assert pending_note("pi.json", change, adopting=False).endswith("restores them")
