from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

from .errors import LoadoutError
from .item_harnesses import parse_harnesses, reaches
from .permissions.rules import Rules, dedupe, mcp_parts
from .servers import Server
from .skill_policy import aliased_names, parse_alias, refuse_alias_clashes


@dataclass(frozen=True)
class ServerPolicy:
    name: str
    alias: str | None = None
    harnesses: tuple[str, ...] | None = None


def parse_server_policies(raw: object, label: str = "servers") -> tuple[ServerPolicy, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise LoadoutError(f"[{label}] must be a table")
    policies: list[ServerPolicy] = []
    for name, block in raw.items():
        if not isinstance(name, str) or not name:
            raise LoadoutError(f"{label} contains an invalid server name: {name!r}")
        if not isinstance(block, dict):
            raise LoadoutError(f"{label}.{name} must be a table")
        if not block:
            raise LoadoutError(
                f"{label}.{name} is empty; set 'name' or 'harnesses', or remove the table"
            )
        unknown_keys = sorted(set(block) - {"name", "harnesses"})
        if unknown_keys:
            raise LoadoutError(
                f"{label}.{name}: unrecognised key(s) {', '.join(unknown_keys)}; "
                "'name' and 'harnesses' are the keys it accepts"
            )
        if isinstance(block.get("name"), dict):
            raise LoadoutError(
                f"{label}.{name}.name: a server takes one name for every harness; a table "
                "keyed by harness works only for skills"
            )
        policies.append(
            ServerPolicy(
                name,
                parse_alias(block, f"{label}.{name}"),
                parse_harnesses(block, f"{label}.{name}.harnesses"),
            )
        )
    refuse_alias_clashes(label, [(policy.name, policy.alias) for policy in policies])
    return tuple(policies)


def server_renames(
    names: Mapping[str, object], policies: tuple[ServerPolicy, ...]
) -> dict[str, str]:
    return aliased_names("server", names, [(policy.name, policy.alias) for policy in policies])


def aliased_servers(
    servers: Mapping[str, Server], policies: tuple[ServerPolicy, ...]
) -> dict[str, Server]:
    renames = server_renames(servers, policies)
    if not renames:
        return dict(servers)
    return {
        renames.get(name, name): replace(server, name=renames[name]) if name in renames else server
        for name, server in servers.items()
    }


def _renamed(entries: tuple[str, ...], renames: Mapping[str, str]) -> tuple[str, ...]:
    def rename(entry: str) -> str:
        server, tool = mcp_parts(entry)
        return f"{renames[server]}/{tool}" if server in renames else entry

    return tuple(dedupe([rename(entry) for entry in entries]))


def aliased_rules(rules: Rules, renames: Mapping[str, str]) -> Rules:
    if not renames:
        return rules
    return replace(
        rules,
        mcp_allow=_renamed(rules.mcp_allow, renames),
        mcp_deny=_renamed(rules.mcp_deny, renames),
        mcp_ask=_renamed(rules.mcp_ask, renames),
    )


def server_harnesses(name: str, policies: tuple[ServerPolicy, ...]) -> tuple[str, ...] | None:
    """The harnesses a server reaches, by the name it renders under after any alias."""
    for policy in policies:
        if (policy.alias or policy.name) == name:
            return policy.harnesses
    return None


def refuse_unknown_servers(
    policies: tuple[ServerPolicy, ...], defined: Iterable[str], where: str
) -> None:
    """A limit on a server nothing defines would leave the intended server unlimited.
    `defined` holds the names before any alias, which is how a table names its server."""
    names = frozenset(defined)
    for policy in policies:
        if policy.harnesses is not None and policy.name not in names:
            raise LoadoutError(
                f"servers.{policy.name}.harnesses limits a server {where} defines; check the "
                "name, or remove the table"
            )


def servers_for(
    servers: Mapping[str, Server], policies: tuple[ServerPolicy, ...], harness: str
) -> dict[str, Server]:
    return {
        name: server
        for name, server in servers.items()
        if reaches(server_harnesses(name, policies), harness)
    }


def without_allows(rules: Rules, withheld: frozenset[str]) -> Rules:
    """Drop the allow rules naming a withheld server. Deny and ask rules stay: the harness
    may get a server of that name some other way, and losing them would widen its policy."""
    if not withheld:
        return rules
    return replace(
        rules,
        mcp_allow=tuple(entry for entry in rules.mcp_allow if mcp_parts(entry)[0] not in withheld),
    )


@dataclass(frozen=True)
class HarnessView:
    """What one harness gets: its rules, the servers that reach it, and the servers defined
    for other harnesses only."""

    rules: Rules
    servers: Mapping[str, Server]
    withheld: frozenset[str] = frozenset()


def without_server_rules(rules: Rules, withheld: frozenset[str]) -> Rules:
    """Drop every rule naming a withheld server, for a renderer that cannot carry policy
    for a server it does not also define."""
    if not withheld:
        return rules

    def kept(entries: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(entry for entry in entries if mcp_parts(entry)[0] not in withheld)

    return replace(
        rules,
        mcp_allow=kept(rules.mcp_allow),
        mcp_deny=kept(rules.mcp_deny),
        mcp_ask=kept(rules.mcp_ask),
    )


def harness_view(
    rules: Rules,
    servers: Mapping[str, Server],
    policies: tuple[ServerPolicy, ...],
    harness: str,
    defined: Iterable[str] = (),
) -> HarnessView:
    """What one harness gets: the servers that reach it, and the rules without the allows
    naming a server it does not get. `defined` adds servers defined where this harness
    cannot see them, such as in a kit limited to other harnesses."""
    delivered = servers_for(servers, policies, harness)
    withheld = frozenset(servers).union(defined) - frozenset(delivered)
    return HarnessView(without_allows(rules, withheld), delivered, withheld)
