from __future__ import annotations

from pathlib import Path

import pytest

from loadout.errors import LoadoutError
from loadout.extract import extract
from loadout.permissions.merge import merge_rules
from loadout.permissions.renderers import render_devin, render_devin_project
from loadout.permissions.rules import Rules, parse_rules


def _parsed(tmp_path: Path, source: str) -> Rules:
    path = tmp_path / "permissions.toml"
    path.write_text(source, encoding="utf-8")
    return parse_rules(path)


def test_devin_extra_reads_allow_ask_and_deny(tmp_path: Path) -> None:
    rules = _parsed(
        tmp_path,
        '[devin.extra]\nallow = ["Fetch(domain:*)"]\nask = ["Write(/etc/**)"]\n'
        'deny = ["Read(~/.ssh/**)"]\n',
    )

    assert rules.devin_extra_allow == ("Fetch(domain:*)",)
    assert rules.devin_extra_ask == ("Write(/etc/**)",)
    assert rules.devin_extra_deny == ("Read(~/.ssh/**)",)


def test_devin_extra_refuses_an_unknown_key(tmp_path: Path) -> None:
    with pytest.raises(LoadoutError, match=r"\[devin.extra\] has unknown key\(s\) allw"):
        _parsed(tmp_path, '[devin.extra]\nallw = ["Fetch(domain:*)"]\n')


@pytest.mark.parametrize("value", ['[""]', "[1]", '"Fetch(domain:*)"'])
def test_devin_extra_refuses_anything_but_non_empty_strings(tmp_path: Path, value: str) -> None:
    with pytest.raises(LoadoutError, match=r"\[devin\.extra\] allow must be a list of non-empty"):
        _parsed(tmp_path, f"[devin.extra]\nallow = {value}\n")


def test_devin_extras_follow_the_portable_rules_and_precede_the_catch_all() -> None:
    rules = Rules(
        allow=("git status",),
        mcp_allow=("docs/search",),
        devin_extra_allow=("Fetch(domain:*)",),
        devin_extra_ask=("Write(/etc/**)",),
        devin_extra_deny=("Read(~/.ssh/**)",),
        deny=("rm",),
        default="ask",
    )

    for document in (render_devin(rules, {}), render_devin_project(rules, {})):
        assert document["permissions"] == {
            "allow": ["Exec(git status)", "mcp__docs__search", "Fetch(domain:*)"],
            "ask": ["Write(/etc/**)", "Exec(*)"],
            "deny": ["Exec(rm)", "Read(~/.ssh/**)"],
        }


def test_devin_extras_union_across_tiers_and_the_strictest_list_wins() -> None:
    committed = Rules(devin_extra_allow=("Fetch(domain:*)", "Fetch(domain:a.example)"))
    personal = Rules(
        devin_extra_ask=("Fetch(domain:a.example)",), devin_extra_deny=("Fetch(domain:*)",)
    )

    merged = merge_rules(committed, personal)

    assert committed.devin_extra_allow == ("Fetch(domain:*)", "Fetch(domain:a.example)")
    assert merged.devin_extra_allow == ()
    assert merged.devin_extra_ask == ("Fetch(domain:a.example)",)
    assert merged.devin_extra_deny == ("Fetch(domain:*)",)


def test_devin_extras_from_two_tiers_keep_tier_order() -> None:
    merged = merge_rules(
        Rules(devin_extra_allow=("Fetch(domain:b.example)",)),
        Rules(devin_extra_allow=("Fetch(domain:a.example)",)),
    )

    assert merged.devin_extra_allow == ("Fetch(domain:b.example)", "Fetch(domain:a.example)")


@pytest.mark.parametrize("name", ["devin", "devin-project"])
def test_a_devin_rule_with_no_portable_form_is_adopted_into_devin_extra(name: str) -> None:
    document = {
        "permissions": {
            "allow": ["Exec(git status)", "Fetch(domain:example.com)"],
            "ask": ["Exec(git *)"],
            "deny": ["Read(~/.ssh/**)"],
        }
    }

    extraction = extract(name, document)

    assert extraction.rules.allow == ("git status",)
    assert extraction.rules.devin_extra_allow == ("Fetch(domain:example.com)",)
    assert extraction.rules.devin_extra_ask == ("Exec(git *)",)
    assert extraction.rules.devin_extra_deny == ("Read(~/.ssh/**)",)
    assert extraction.notes == ()
    rendered = (render_devin if name == "devin" else render_devin_project)(
        extraction.rules, extraction.base
    )
    assert rendered["permissions"] == document["permissions"]


def test_a_devin_rule_that_is_not_a_string_is_still_reported() -> None:
    extraction = extract("devin", {"permissions": {"deny": [7]}})

    assert extraction.rules.devin_extra_deny == ()
    assert [note.kind for note in extraction.notes] == ["lost"]
