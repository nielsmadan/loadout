"""The round-trip property that defines a correct permissions extractor.

Two properties, and they check different things:

**P1 — rules round-trip.** ``extract(render(rules)) == carried(rules)``. ``carried``
is a *declared* projection: what that harness's document is able to carry. Codex's
token matcher cannot express a glob, so ``carried("codex", ...)`` drops globs.
Declaring the loss in the test is the point — a lenient comparison would hide it.

**P2 — document round-trip.** ``render(extract(document)) == document``, byte for
byte, which is the acceptance criterion in the extraction spec. P2 is what catches
the non-injective pattern forms: OpenCode and Pi emit both ``foo`` and ``foo *`` for
one source entry, so an extractor that fails to collapse the pair renders a
different document the second time.

P2 is only claimed where the extractor reports no loss. An extractor that *knows*
it dropped something says so in ``Extraction.notes``, and the loss is pinned by its
own test rather than passed off as a round trip.
"""

from __future__ import annotations

import itertools
import json
from collections.abc import Callable
from typing import Any

import pytest

from loadout.errors import LoadoutError
from loadout.extract import EXTRACTORS, VALUE_EXTRACTORS, Note, extract, states_catch_all
from loadout.permissions.renderers import (
    OPENCODE_UNNAMEABLE,
    PI_UNNAMEABLE,
    RENDERERS,
    JsonSpec,
    MergedJsonSpec,
    TextSpec,
    render_codex_project,
)
from loadout.permissions.rules import (
    UNSTATED_DEFAULT,
    Rules,
    exact_command,
    is_exact,
    is_glob,
    mcp_parts,
)

CATEGORIES = ("allow", "ask", "deny")

# `RENDERERS` is no longer the permissions renderers — the hooks and plugins
# slices register into it too. These properties cover what extract.py inverts
# *as documents*; the `ValueSpec` renderers are inverted by VALUE_EXTRACTORS and
# covered by tests/test_extract_hooks.py and tests/test_extract_plugins.py,
# because a value renderer takes no base and its inverse holds no residual. A
# renderer inverted by neither must fail this file.
#
# `opencode-hooks` and `pi-hooks` are the generated adapters, and the only
# entries here that are **permanent** rather than deferred. Every other renderer
# writes a data format, so inverting it is work someone could do. These write
# JavaScript and TypeScript: a hooks document is recoverable from loadout's own
# output only because loadout put it there, and a plugin a user wrote by hand —
# the case extraction exists for — is a program, not a document. There is
# nothing to parse back.
#
# `codex-plugins` and `codex-servers` are here for a third reason, and only
# for as long as the registries stay as they are: each inverse exists and is
# pinned by its own test (tests/test_extract_plugins.py,
# tests/test_extract_servers.py), but each is a `DocumentTextSpec` returning a
# fragment, and neither EXTRACTORS (which returns `Rules`) nor VALUE_EXTRACTORS
# (held to the set of `ValueSpec`s) has that shape.
NOT_INVERTED: set[str] = {
    "opencode-hooks",
    "pi-hooks",
    "codex-plugins",
    "codex-servers",
    # `codex-config` writes TOML text into a file loadout does not own, so like
    # the two above it returns a fragment rather than a parsed document. Its two
    # halves invert separately: `codex-servers`'s inverse is pinned in
    # tests/test_extract_servers.py, and policy round-trips via
    # `codex-mcp-permissions`, which stays registered for exactly that reason.
    "codex-config",
    # `codex-settings` renders whatever scalars the fragment names, so inverting it
    # means deciding which of config.toml's top-level keys are loadout's. That is
    # precisely the question the owned-key record answers, and extraction is handed
    # a document rather than a record — so the inverse is not merely unwritten, it
    # is not determinable from the input extraction gets.
    "codex-settings",
    # The settings contributor takes ownership from the settings fragment recorded beside it.
    "antigravity-settings",
}

INVERTED = sorted(EXTRACTORS)

# Shapes, not realism — the same discipline as tests/fixtures/permissions.toml.
# Bare, multi-word, trailing glob, a glob that is not the whole final token, and an
# exact entry, which Codex and Droid omit from allow and ask and widen in deny.
SHELL_POOL = ("alpha", "beta sub", "gamma-*", "delta run --tag=*", "=epsilon run")

# Server-wide, per-tool, a server name with a dot, and a second server so
# codex-mcp-permissions's sort-by-server has something to reorder.
MCP_POOL = ("svc/*", "svc/read", "web.two/write", "other/*")

CLAUDE_EXTRA_ALLOW = ("Read(//tmp/**)",)
CLAUDE_EXTRA_DENY = ("Write(//etc/**)",)
OPENCODE_EXTRA = {"webfetch": "allow"}
DEVIN_EXTRA_ALLOW = ("Fetch(domain:*)",)
DEVIN_EXTRA_ASK = ("Exec(git *)",)
DEVIN_EXTRA_DENY = ("Read(~/.ssh/**)",)


def _bucket(pool: tuple[str, ...], assignment: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {category: [] for category in CATEGORIES}
    for entry, category in zip(pool, assignment, strict=True):
        out[category].append(entry)
    return {category: tuple(entries) for category, entries in out.items()}


def _clean_space() -> list[Rules]:
    """Every pool entry in exactly one category.

    P1 holds here. Outside it — the same entry in two categories — every harness
    resolves the conflict its own way (last-match-wins, or a map overwrite), so
    the source category is genuinely unrecoverable and only P2 applies.
    """
    shell_assignments = list(itertools.product(CATEGORIES, repeat=len(SHELL_POOL)))
    mcp_assignments = list(itertools.product(CATEGORIES, repeat=len(MCP_POOL)))
    space = []
    for index, shell_assignment in enumerate(shell_assignments):
        shell = _bucket(SHELL_POOL, shell_assignment)
        mcp = _bucket(MCP_POOL, mcp_assignments[index % len(mcp_assignments)])
        space.append(
            Rules(
                allow=shell["allow"],
                ask=shell["ask"],
                deny=shell["deny"],
                mcp_allow=mcp["allow"],
                mcp_ask=mcp["ask"],
                mcp_deny=mcp["deny"],
            )
        )
    space += [
        Rules(),
        Rules(allow=SHELL_POOL),
        Rules(mcp_deny=MCP_POOL),
        Rules(
            claude_extra_allow=CLAUDE_EXTRA_ALLOW,
            claude_extra_deny=CLAUDE_EXTRA_DENY,
            devin_extra_allow=DEVIN_EXTRA_ALLOW,
            devin_extra_ask=DEVIN_EXTRA_ASK,
            devin_extra_deny=DEVIN_EXTRA_DENY,
            opencode_extra=dict(OPENCODE_EXTRA),
        ),
        Rules(
            allow=SHELL_POOL,
            mcp_allow=MCP_POOL,
            claude_extra_allow=CLAUDE_EXTRA_ALLOW,
            claude_extra_deny=CLAUDE_EXTRA_DENY,
            devin_extra_allow=DEVIN_EXTRA_ALLOW,
            devin_extra_ask=DEVIN_EXTRA_ASK,
            devin_extra_deny=DEVIN_EXTRA_DENY,
            opencode_extra=dict(OPENCODE_EXTRA),
        ),
        # Reversed, so a projection that happens to sort is not mistaken for one
        # that preserves order.
        Rules(allow=tuple(reversed(SHELL_POOL)), mcp_ask=tuple(reversed(MCP_POOL))),
        # A stated catch-all, in each verdict a harness can seed. `allow` is the
        # one with rules under it, so the seed has to survive being written over.
        Rules(allow=SHELL_POOL, mcp_allow=MCP_POOL, default="allow"),
        Rules(deny=SHELL_POOL, default="deny"),
    ]
    return space


CLEAN_SPACE = _clean_space()

CONFLICT_SPACE = [
    # A stated `ask` renders exactly what an unstated default renders, so P1's
    # identity cannot hold for it — the same "only P2 applies" reason as the
    # entries below. Here rather than deleted, so P2 and idempotence still run it
    # over every renderer and every base.
    Rules(allow=SHELL_POOL, mcp_allow=MCP_POOL, default="ask"),
    # zeta-style: the same entry in allow and deny, and not last.
    Rules(allow=("zeta", "eta"), deny=("zeta", "iota push")),
    Rules(allow=("b",), deny=("a", "b")),
    Rules(allow=("x",), ask=("x",), deny=("x",)),
    Rules(mcp_allow=("svc/*", "svc/read"), mcp_deny=("svc/*",)),
    Rules(allow=("gamma-*",), deny=("gamma-*",)),
]

FULL_SPACE = CLEAN_SPACE + CONFLICT_SPACE

BASES: tuple[dict[str, Any], ...] = (
    {},
    {"model": "opus", "permissions": {"defaultMode": "acceptEdits"}},
)


def _unknown_kind(name: str, spec: object) -> AssertionError:
    """Fail by name rather than by arity.

    A renderer kind these properties do not know cannot be round-tripped by
    guessing at its signature, and the `(rules, base)` else-branch would call it
    with the wrong arity and the wrong meaning. Say what is missing instead.
    """
    return AssertionError(
        f"{name}: {type(spec).__name__} has no inverse. Give it an extractor in "
        "EXTRACTORS, a projection in PROJECTIONS "
        "and a branch here — do not widen the else-branch to swallow it."
    )


def _render(name: str, rules: Rules, base: dict[str, Any]) -> Any:
    spec = RENDERERS[name]
    if isinstance(spec, TextSpec):
        return spec.fn(rules)
    if isinstance(spec, JsonSpec | MergedJsonSpec):
        return spec.fn(rules, base)
    raise _unknown_kind(name, spec)


def _serialize(name: str, document: Any) -> str:
    """Byte-for-byte as emit.py writes it, so key order is part of the comparison.

    Python dicts compare equal regardless of insertion order; the whole point of
    P2 is that insertion order is semantic, so documents are compared as text.
    """
    spec = RENDERERS[name]
    if isinstance(spec, TextSpec):
        assert isinstance(document, str)
        return document
    if isinstance(spec, JsonSpec):
        return json.dumps(document, indent=2, ensure_ascii=spec.ensure_ascii) + "\n"
    if isinstance(spec, MergedJsonSpec):
        return json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    raise _unknown_kind(name, spec)


# --------------------------------------------------------------------------
# carried() — the declared projection, written independently of extract.py so
# the property is a specification and not a restatement of the implementation.
# --------------------------------------------------------------------------


def _shell_only(rules: Rules) -> Rules:
    return Rules(allow=rules.allow, ask=rules.ask, deny=rules.deny)


def _mcp_only(rules: Rules) -> Rules:
    return Rules(mcp_allow=rules.mcp_allow, mcp_ask=rules.mcp_ask, mcp_deny=rules.mcp_deny)


def _shell_and_mcp(rules: Rules) -> Rules:
    return Rules(
        allow=rules.allow,
        ask=rules.ask,
        deny=rules.deny,
        mcp_allow=rules.mcp_allow,
        mcp_ask=rules.mcp_ask,
        mcp_deny=rules.mcp_deny,
    )


def _stated_default(rules: Rules) -> str | None:
    """What a bash catch-all can carry back: everything except a stated `ask`.

    Seeding `ask` is what an unstated default already renders, so the two are one
    document and the extractor reads the shorter spelling.
    """
    return None if rules.default == UNSTATED_DEFAULT else rules.default


def _codex_mcp_carried(rules: Rules) -> Rules:
    """codex-mcp-permissions groups by server and sorts, so source order does not survive.

    Within a server the emitted order is the wildcard, then denied tools sorted,
    then approved tools sorted — mirroring render_codex_mcp's block layout.
    """
    decisions: dict[str, str] = {}
    for category in ("allow", "ask", "deny"):
        for entry in rules.mcp(category):
            decisions[entry] = category

    servers: dict[str, dict[str, str]] = {}
    for entry, category in decisions.items():
        server, tool = mcp_parts(entry)
        servers.setdefault(server, {})[tool] = category

    buckets: dict[str, list[str]] = {category: [] for category in CATEGORIES}
    for server in sorted(servers):
        tools = servers[server]
        ordered = []
        if "*" in tools:
            ordered.append("*")
        ordered += sorted(t for t, c in tools.items() if t != "*" and c == "deny")
        ordered += sorted(t for t, c in tools.items() if t != "*" and c != "deny")
        for tool in ordered:
            buckets[tools[tool]].append(f"{server}/{tool}")

    return Rules(
        mcp_allow=tuple(buckets["allow"]),
        mcp_ask=tuple(buckets["ask"]),
        mcp_deny=tuple(buckets["deny"]),
    )


def _prefix_only(entries: tuple[str, ...], category: str) -> tuple[str, ...]:
    """No exact match: an exact allow or ask is omitted, an exact deny comes back
    as the prefix it was widened to."""
    if category != "deny":
        return tuple(e for e in entries if not is_exact(e))
    return tuple(exact_command(e) if is_exact(e) else e for e in entries)


def _codex_carried(rules: Rules) -> Rules:
    # A glob is emitted as a comment with no category attached, so it is
    # reported, never extracted.
    return Rules(
        allow=_prefix_only(tuple(e for e in rules.allow if not is_glob(e)), "allow"),
        ask=_prefix_only(tuple(e for e in rules.ask if not is_glob(e)), "ask"),
        deny=_prefix_only(tuple(e for e in rules.deny if not is_glob(e)), "deny"),
    )


def _codex_project_carried(rules: Rules) -> Rules:
    # Globs are emitted as prefix rules here rather than skipped.
    return Rules(
        allow=_prefix_only(rules.allow, "allow"),
        ask=_prefix_only(rules.ask, "ask"),
        deny=_prefix_only(rules.deny, "deny"),
    )


def _droid_carried(rules: Rules) -> Rules:
    # A glob in `deny` is refused at render (see REFUSES), so it never reaches
    # extraction and nothing is dropped from the blocklist.
    return Rules(
        allow=_prefix_only(tuple(e for e in rules.allow if not is_glob(e)), "allow"),
        ask=_prefix_only(tuple(e for e in rules.ask if not is_glob(e)), "ask"),
        deny=_prefix_only(rules.deny, "deny"),
    )


def _claude_carried(rules: Rules) -> Rules:
    return Rules(
        allow=rules.allow,
        ask=rules.ask,
        deny=rules.deny,
        mcp_allow=rules.mcp_allow,
        mcp_ask=rules.mcp_ask,
        mcp_deny=rules.mcp_deny,
        claude_extra_allow=rules.claude_extra_allow,
        claude_extra_deny=rules.claude_extra_deny,
    )


def _opencode_named(entries: tuple[str, ...]) -> tuple[str, ...]:
    """OpenCode's tool names hold each half sanitised, so that is what reads back."""
    return tuple(
        "/".join(OPENCODE_UNNAMEABLE.sub("_", part) for part in entry.split("/", 1))
        for entry in entries
    )


def _opencode_carried(rules: Rules) -> Rules:
    return Rules(
        allow=rules.allow,
        ask=rules.ask,
        deny=rules.deny,
        mcp_allow=_opencode_named(rules.mcp_allow),
        mcp_ask=_opencode_named(rules.mcp_ask),
        mcp_deny=_opencode_named(rules.mcp_deny),
        opencode_extra=dict(rules.opencode_extra),
        default=_stated_default(rules),
    )


def _pi_named(entries: tuple[str, ...]) -> tuple[str, ...]:
    """Pi's tool names hold each half sanitised, so that is what reads back."""
    return tuple(
        "/".join(PI_UNNAMEABLE.sub("_", part) for part in entry.split("/", 1)) for entry in entries
    )


def _pi_carried(rules: Rules) -> Rules:
    """Pi carries the default; a stated `ask` reads back unstated, since Pi seeds it.

    Spelled out rather than composed from `_shell_and_mcp`, because a projection
    built from another projection restates it instead of declaring Pi's contract.
    """
    return Rules(
        allow=rules.allow,
        ask=rules.ask,
        deny=rules.deny,
        mcp_allow=_pi_named(rules.mcp_allow),
        mcp_ask=_pi_named(rules.mcp_ask),
        mcp_deny=_pi_named(rules.mcp_deny),
        default=_stated_default(rules),
    )


def _pi_project_carried(rules: Rules) -> Rules:
    """Pi's project file carries the default exactly as stated: nothing seeds it there."""
    return Rules(
        allow=rules.allow,
        ask=rules.ask,
        deny=rules.deny,
        mcp_allow=_pi_named(rules.mcp_allow),
        mcp_ask=_pi_named(rules.mcp_ask),
        mcp_deny=_pi_named(rules.mcp_deny),
        default=rules.default,
    )


def _cursor_reaches(entry: str, other: str) -> bool:
    """Whether a shell entry would approve some command `other` names."""

    def shortest(item: str) -> str:
        if is_exact(item):
            return exact_command(item)
        return item.rstrip("*").rstrip() if is_glob(item) else item

    command = shortest(other)
    if is_exact(entry):
        return command == exact_command(entry)
    stem = shortest(entry)
    return command == stem or command.startswith(stem if is_glob(entry) else f"{stem} ")


def _cursor_mcp_reaches(entry: str, other: str) -> bool:
    (server, tool), (other_server, other_tool) = mcp_parts(entry), mcp_parts(other)
    return server == other_server and (tool == other_tool or "*" in (tool, other_tool))


def _cursor_deny(entry: str) -> str:
    """A deny glob past the first word comes back as the word prefix it widened to."""
    words = entry.split()
    starred = next((i for i, word in enumerate(words) if "*" in word), 0)
    return " ".join(words[:starred]) if is_glob(entry) and starred else entry


def _cursor_carried(rules: Rules) -> Rules:
    """Two lists and no ask: an ask is not carried, nor any allow that would reach one."""
    return Rules(
        allow=tuple(
            e
            for e in rules.allow
            if not any(_cursor_reaches(e, a) or _cursor_reaches(a, e) for a in rules.ask)
        ),
        deny=tuple(dict.fromkeys(_cursor_deny(e) for e in rules.deny)),
        mcp_allow=tuple(
            e for e in rules.mcp_allow if not any(_cursor_mcp_reaches(e, a) for a in rules.mcp_ask)
        ),
        mcp_deny=rules.mcp_deny,
    )


def _devin_prefix(entry: str) -> str:
    words = entry.split()
    return " ".join(words[: next((i for i, w in enumerate(words) if "*" in w), len(words))])


def _devin_form(entry: str, category: str) -> str | None:
    """No glob: an allow glob is dropped, an ask or deny one widens to its word prefix."""
    if not is_glob(entry) or is_exact(entry):
        return entry
    return None if category == "allow" else _devin_prefix(entry)


def _devin_inside(entry: str, ask: str) -> bool:
    """Whether every command `entry` names is one `ask` names too."""
    if is_exact(ask):
        return entry == ask
    command = exact_command(entry)
    return command == ask or command.startswith(f"{ask} ")


def _devin_mcp_inside(entry: str, ask: str) -> bool:
    (server, tool), (ask_server, ask_tool) = mcp_parts(entry), mcp_parts(ask)
    return server == ask_server and ask_tool in {"*", tool}


def _devin_carried(rules: Rules) -> Rules:
    """Three lists and no glob. An allow inside an ask is dropped, since Devin would let it
    win; a catch-all deny comes back as the ask it is rendered as."""
    asks = [form for e in rules.ask if (form := _devin_form(e, "ask")) is not None]
    return Rules(
        allow=tuple(
            dict.fromkeys(
                form
                for e in rules.allow
                if (form := _devin_form(e, "allow")) is not None
                and not any(_devin_inside(form, ask) for ask in asks)
            )
        ),
        ask=tuple(dict.fromkeys(asks)),
        deny=tuple(dict.fromkeys(f for e in rules.deny if (f := _devin_form(e, "deny")))),
        mcp_allow=tuple(
            e for e in rules.mcp_allow if not any(_devin_mcp_inside(e, a) for a in rules.mcp_ask)
        ),
        mcp_ask=rules.mcp_ask,
        mcp_deny=rules.mcp_deny,
        devin_extra_allow=rules.devin_extra_allow,
        devin_extra_ask=rules.devin_extra_ask,
        devin_extra_deny=rules.devin_extra_deny,
        default="ask" if rules.default == "deny" else rules.default,
    )


def _antigravity_carried(rules: Rules) -> Rules:
    return Rules(
        allow=tuple(e for e in rules.allow if not is_glob(e) and not is_exact(e)),
        ask=tuple(
            dict.fromkeys(
                _devin_prefix(e) if is_glob(e) else e for e in rules.ask if not is_exact(e)
            )
        ),
        deny=tuple(
            dict.fromkeys(_devin_prefix(e) if is_glob(e) else exact_command(e) for e in rules.deny)
        ),
        mcp_allow=rules.mcp_allow,
        mcp_ask=rules.mcp_ask,
        mcp_deny=rules.mcp_deny,
        default=rules.default,
    )


PROJECTIONS = {
    "antigravity": _antigravity_carried,
    "cursor": _cursor_carried,
    "devin": _devin_carried,
    "devin-project": _devin_carried,
    "cursor-project": _cursor_carried,
    "claude": _claude_carried,
    "claude-project": _claude_carried,
    "claude-mcp-permissions": _mcp_only,
    "codex": _codex_carried,
    "codex-mcp-permissions": _codex_mcp_carried,
    "codex-project": _codex_project_carried,
    "droid": _droid_carried,
    "opencode": _opencode_carried,
    "pi": _pi_carried,
    "pi-project": _pi_project_carried,
}


def carried(name: str, rules: Rules) -> Rules:
    assert name in PROJECTIONS, f"no declared projection for renderer {name!r}"
    return PROJECTIONS[name](rules)


# Inputs a renderer refuses outright rather than carrying a weaker version of.
# Declared here so the round-trip loops skip them as a *checked* case: each loop
# asserts the refusal fires and that the space provoked it at least once, so a
# renderer that quietly started carrying one fails rather than widening in
# silence.
def _devin_refuses(rules: Rules) -> bool:
    """A glob in ask or deny with no whole word before its `*` has no Devin rule."""
    return any(is_glob(e) and not _devin_prefix(e) for e in (*rules.ask, *rules.deny))


def _antigravity_refuses(rules: Rules) -> bool:
    carried = _antigravity_carried(rules)
    if _devin_refuses(rules) or (rules.default in {"ask", "deny"} and carried.allow):
        return True
    if rules.default == "deny" and carried.ask:
        return True
    return rules.default not in {"ask", "deny"} and any(
        is_exact(entry) and entry[1:] not in (*carried.ask, *carried.deny) for entry in rules.ask
    )


REFUSES: dict[str, Callable[[Rules], bool]] = {
    "antigravity": _antigravity_refuses,
    "droid": lambda rules: any(is_glob(entry) for entry in rules.deny),
    "devin": _devin_refuses,
    "devin-project": _devin_refuses,
}


def _declines(name: str, rules: Rules) -> bool:
    """Whether this renderer refuses these rules outright."""
    predicate = REFUSES.get(name)
    return predicate is not None and predicate(rules)


def _refused(name: str, rules: Rules) -> bool:
    if not _declines(name, rules):
        return False
    with pytest.raises(LoadoutError):
        _render(name, rules, {})
    return True


# --------------------------------------------------------------------------
# The properties.
# --------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["opencode", "pi"])
def test_a_carrier_without_a_catch_all_leaves_the_default_unstated(name: str) -> None:
    """A foreign document with no `*` is not a document that said `ask`; init notes the
    `ask` the first render seeds instead (test_init_seeded_catch_all.py)."""
    document = {"permission": {"bash": {"ls": "allow"}}}
    assert extract(name, document).rules.default is None
    stated = {"permission": {"bash": {"*": "ask", "ls": "allow"}}}
    assert (states_catch_all(document), states_catch_all(stated)) == (False, True)


@pytest.mark.parametrize("name", ["opencode", "pi"])
def test_an_unrecognised_catch_all_verdict_is_reported_not_swallowed(name: str) -> None:
    """Every other decision in a bash map gets a note; this path used to swallow
    it and hand `merge_rules` a value that raised a bare ValueError."""
    extraction = extract(name, {"permission": {"bash": {"*": "yolo", "ls": "allow"}}})
    assert extraction.rules.default is None
    assert any(note.kind == "unrecognised" for note in extraction.notes)


@pytest.mark.parametrize("name", ["opencode", "pi"])
def test_a_default_of_ask_is_the_same_document_as_no_default(name: str) -> None:
    """The one spelling P1 cannot preserve, pinned rather than passed off.

    The first assertion is the reason (see `_stated_default`); the last is that
    P2 still holds regardless.
    """
    stated = _render(name, Rules(allow=("alpha",), default="ask"), {})
    unstated = _render(name, Rules(allow=("alpha",)), {})
    assert _serialize(name, stated) == _serialize(name, unstated)
    assert extract(name, stated).rules.default is None
    assert _serialize(name, _render(name, extract(name, stated).rules, {})) == _serialize(
        name, stated
    )


@pytest.mark.parametrize("name", INVERTED)
def test_extraction_recovers_every_rule_the_harness_can_carry(name: str) -> None:
    refused = 0
    for rules in CLEAN_SPACE:
        if _refused(name, rules):
            refused += 1
            continue
        document = _render(name, rules, {})
        assert extract(name, document).rules == carried(name, rules), f"{name}: {rules}"
    if name in REFUSES:
        assert refused, f"{name}: declares a refusal the clean space never provoked"


@pytest.mark.parametrize("name", INVERTED)
def test_reextraction_reproduces_the_document_byte_for_byte(name: str) -> None:
    skipped = 0
    for base in BASES:
        for rules in FULL_SPACE:
            if _declines(name, rules):
                skipped += 1
                continue
            document = _render(name, rules, base)
            extraction = extract(name, document)
            if extraction.notes:
                continue
            again = _render(name, extraction.rules, extraction.base)
            assert _serialize(name, again) == _serialize(name, document), f"{name}: {rules}"
    if name in REFUSES:
        assert skipped, f"{name}: declares a refusal the full space never provoked"


@pytest.mark.parametrize("name", INVERTED)
def test_extraction_is_idempotent(name: str) -> None:
    """A second pass over the re-rendered document must find the same rules.

    Distinct from P2: a document can be stable while the extractor keeps
    reinterpreting it, which is the shape a half-done pair collapse takes.
    """
    skipped = 0
    for rules in FULL_SPACE:
        if _declines(name, rules):
            skipped += 1
            continue
        first = extract(name, _render(name, rules, {}))
        second = extract(name, _render(name, first.rules, first.base))
        assert second.rules == first.rules, f"{name}: {rules}"
    if name in REFUSES:
        assert skipped, f"{name}: declares a refusal the full space never provoked"


@pytest.mark.parametrize("name", INVERTED)
def test_every_inverted_renderer_round_trips_an_empty_source(name: str) -> None:
    assert extract(name, _render(name, Rules(), {})).rules == Rules()


def test_no_renderer_lacks_an_inverse_without_being_named() -> None:
    """Every renderer without an extractor must be one that was named here.

    `claude-hooks` and `codex-hooks` are `ValueSpec` renderers belonging to the
    hooks slice; inverting them is its own piece of work with its own design
    questions (a hook fragment is not `Rules`, and a value renderer is handed no
    base to hold a residual in).

    Subset rather than equality, deliberately. Whether those two are present
    depends on which commit is checked out — they arrive with the hooks merge —
    and that is environmental. What must hold on either side of a rebase is the
    safety property: a renderer added without an extractor is never absorbed
    silently.
    """
    unnamed = set(RENDERERS) - set(EXTRACTORS) - set(VALUE_EXTRACTORS) - NOT_INVERTED
    assert not unnamed, (
        f"renderer(s) with no inverse and no entry in NOT_INVERTED: {sorted(unnamed)}. "
        "Give each an extractor in EXTRACTORS and a "
        "projection in PROJECTIONS — or name it here with the reason it is deferred."
    )
    assert set(EXTRACTORS) <= set(RENDERERS)


def test_every_inverted_renderer_has_a_declared_projection() -> None:
    assert sorted(PROJECTIONS) == INVERTED


def test_a_token_holding_a_space_survives_the_codex_project_round_trip() -> None:
    """Joining tokens on a space is not the inverse of `shlex.split`.

    `echo "a b"` renders to the tokens `["echo", "a b"]`. Rejoining those with a
    plain space and rendering again splits the quoted argument into two, giving a
    different document from an extractor that reported no loss — a silent P2
    violation the enumerated space never reached, because no pool entry contains
    a quoted space.

    A token holding whitespace is re-quoted so the split round-trips. The source
    spelling normalises (`"a b"` comes back as `'a b'`), which is a P1
    normalisation, not a document loss.

    `render_codex` is unaffected: it tokenises with `str.split`, so a token can
    never contain whitespace and the quoting branch cannot fire.
    """
    document = render_codex_project(Rules(allow=('echo "a b"',)))
    extraction = extract("codex-project", document)

    assert extraction.notes == ()
    assert extraction.rules.allow == ("echo 'a b'",)
    assert render_codex_project(extraction.rules) == document


def test_the_base_keeps_keys_other_slices_own() -> None:
    """`Extraction.base` is the render-time residual, NOT the settings fragment.

    `settings.json` has four owners — settings, permissions, hooks, plugins. This
    extractor strips only what `render_claude` writes, so `hooks` and
    `enabledPlugins` stay in the base and the document round-trips.

    They must not be routed to a settings fragment as they stand: the extraction
    spec requires owned keys to be stripped before a settings fragment is
    written, or a user edits `hooks` there and watches it lose to the hooks slice
    on every render. That stripping belongs to whatever composes the slices,
    which does not exist yet. Doing it *here* would break the document round trip
    by dropping content this renderer is required to reproduce — so the boundary
    is pinned rather than left to be discovered by whoever wires it.
    """
    document: dict[str, Any] = {
        "hooks": {"PreToolUse": []},
        "enabledPlugins": ["example"],
        "permissions": {"allow": ["Bash(ls:*)"], "deny": [], "ask": []},
    }
    extraction = extract("claude", document)

    assert extraction.rules.allow == ("ls",)
    assert list(extraction.base) == ["hooks", "enabledPlugins", "permissions"]
    assert _serialize("claude", _render("claude", extraction.rules, extraction.base)) == _serialize(
        "claude", document
    )


def test_a_claude_rule_without_the_prefix_suffix_adopts_as_an_exact_entry() -> None:
    """Kept Claude-only before exact entries existed, so adding Codex later never got it."""
    document = {"permissions": {"allow": ["Bash(git status)"], "deny": ["Bash(git push)"]}}
    extraction = extract("claude", document)

    assert extraction.rules.allow == ("=git status",)
    assert extraction.rules.deny == ("=git push",)
    assert extraction.rules.claude_extra_allow == ()
    rendered = _render("claude", extraction.rules, extraction.base)
    assert rendered["permissions"]["allow"] == ["Bash(git status)"]
    assert rendered["permissions"]["deny"] == ["Bash(git push)"]


@pytest.mark.parametrize("pattern", ["Bash(foo * bar)", "Bash( git status)", "Bash()"])
def test_a_claude_rule_that_is_not_one_command_stays_claude_only(pattern: str) -> None:
    extraction = extract("claude", {"permissions": {"allow": [pattern]}})
    assert extraction.rules.allow == ()
    assert extraction.rules.claude_extra_allow == (pattern,)


@pytest.mark.parametrize("name", ["opencode", "pi"])
def test_a_bare_form_without_its_argument_companion_is_an_exact_entry(name: str) -> None:
    document = _render(name, Rules(allow=("=git status", "ls")), {})
    assert extract(name, document).rules.allow == ("=git status", "ls")


@pytest.mark.parametrize("name", ["pi", "pi-project"])
@pytest.mark.parametrize(
    ("permission", "detail"),
    [
        (
            {"bash": {"npm *": {"action": "deny", "reason": "Use pnpm"}}},
            "decision {'action': 'deny', 'reason': 'Use pnpm'} for 'npm *'",
        ),
        ({"bash": "ask"}, "bash is 'ask', not a map of patterns"),
        (
            {"mcp__docs__search": {"*": "allow"}},
            "decision {'*': 'allow'} for 'mcp__docs__search'",
        ),
        (
            {"mcp": {"docs:search": {"action": "deny"}}},
            "decision {'action': 'deny'} for 'docs:search'",
        ),
        ({"mcp": "ask"}, "mcp is 'ask', not a map of patterns"),
    ],
    ids=["deny-with-reason", "bash-shorthand", "tool-map", "adapter-object", "mcp-shorthand"],
)
def test_a_pi_rule_in_a_shape_render_never_writes_is_reported(
    name: str, permission: dict[str, Any], detail: str
) -> None:
    """pi-permission-system accepts a deny with a reason and a string standing for a
    `*` map; extraction raised TypeError or AttributeError on both."""
    notes = extract(name, {"permission": permission}).notes
    assert Note("unrecognised", f"{name}: {detail}") in notes
