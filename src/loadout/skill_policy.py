from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from .errors import LoadoutError
from .item_harnesses import parse_harnesses, reaches
from .skills import Skill, renamed_skill

ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


@dataclass(frozen=True)
class SkillPolicy:
    name: str
    harnesses: tuple[str, ...] | None
    render: bool = True
    alias: str | None = None
    excluded_from: tuple[str, ...] = ()


def parse_alias(block: dict[str, object], label: str) -> str | None:
    if "name" not in block:
        return None
    alias = block["name"]
    if not isinstance(alias, str) or not ALIAS.fullmatch(alias):
        raise LoadoutError(
            f"{label}.name {alias!r} is not a usable name; use letters, digits, '.', '_' and "
            "'-', starting with a letter or digit"
        )
    if alias.endswith(".local"):
        raise LoadoutError(
            f"{label}.name {alias!r} ends in '.local', which marks a replacement, not a name; "
            "pick another name"
        )
    return alias


def refuse_alias_clashes(label: str, aliases: Sequence[tuple[str, str | None]]) -> None:
    names = {name for name, _ in aliases}
    claimed: dict[str, str] = {}
    for name, alias in aliases:
        if alias is None:
            continue
        if alias == name:
            raise LoadoutError(f"{label}.{name}.name repeats its own name; remove it")
        if alias in claimed:
            raise LoadoutError(
                f"{label}.{claimed[alias]}.name and {label}.{name}.name both rename onto "
                f"{alias!r}; pick a different name for one of them"
            )
        if alias in names:
            raise LoadoutError(
                f"{label}.{name}.name renames onto {alias!r}, which [{label}.{alias}] already "
                "names; pick a different name"
            )
        claimed[alias] = name


def aliased_names(
    kind: str, names: Iterable[str], aliases: Sequence[tuple[str, str | None]]
) -> dict[str, str]:
    present = tuple(names)
    renames = {name: alias for name, alias in aliases if alias is not None and name in present}
    for name, alias in renames.items():
        if alias in present:
            raise LoadoutError(
                f"{kind}s.{name}.name renames onto {alias!r}, the name of another {kind}; "
                "pick a different name"
            )
    return renames


def parse_skill_policies(raw: object, label: str = "skills") -> tuple[SkillPolicy, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise LoadoutError(f"[{label}] must be a table")
    policies: list[SkillPolicy] = []
    for name, block in raw.items():
        if (
            not isinstance(name, str)
            or not name
            or name in {".", ".."}
            or "/" in name
            or "\\" in name
        ):
            raise LoadoutError(f"{label} contains an invalid skill name: {name!r}")
        if not isinstance(block, dict):
            raise LoadoutError(f"{label}.{name} must be a table")
        if not block:
            raise LoadoutError(
                f"{label}.{name} is empty; set 'harnesses', 'render' or 'name', or remove the table"
            )
        if "agents" in block:
            raise LoadoutError(
                f"{label}.{name}: `agents` is now `harnesses`; "
                + ("remove `agents`" if "harnesses" in block else "rename the key")
            )
        unknown_keys = sorted(set(block) - {"harnesses", "render", "name"})
        if unknown_keys:
            raise LoadoutError(
                f"{label}.{name}: unrecognised key(s) {', '.join(unknown_keys)}; "
                f"'harnesses', 'render' and 'name' are the keys it accepts"
            )
        policies.append(
            SkillPolicy(
                name,
                parse_harnesses(block, f"{label}.{name}.harnesses"),
                _render(block, f"{label}.{name}"),
                parse_alias(block, f"{label}.{name}"),
            )
        )
    refuse_alias_clashes(label, [(policy.name, policy.alias) for policy in policies])
    return tuple(policies)


def _render(block: dict[str, object], label: str) -> bool:
    render = block.get("render", True)
    if not isinstance(render, bool):
        raise LoadoutError(f"{label}.render must be a boolean")
    return render


def selected_skill_harnesses(
    name: str, available: tuple[str, ...], policies: tuple[SkillPolicy, ...]
) -> tuple[str, ...]:
    policy = next((policy for policy in policies if policy.name == name), None)
    if policy is None:
        return available
    return tuple(
        harness
        for harness in available
        if reaches(policy.harnesses, harness) and harness not in policy.excluded_from
    )


def with_exclusions(
    policies: tuple[SkillPolicy, ...], exclusions: Mapping[str, tuple[str, ...]]
) -> tuple[SkillPolicy, ...]:
    """Fold each harness's `exclude-skills` into the skill policies, so every reader of a
    policy filters by both."""
    excluding = {
        name: tuple(harness for harness, names in exclusions.items() if name in names)
        for name in dict.fromkeys(name for names in exclusions.values() for name in names)
    }
    known = {policy.name for policy in policies}
    return (
        *(
            replace(policy, excluded_from=excluding[policy.name])
            if policy.name in excluding
            else policy
            for policy in policies
        ),
        *(
            SkillPolicy(name, None, excluded_from=harnesses)
            for name, harnesses in excluding.items()
            if name not in known
        ),
    )


def refuse_unknown_skill_names(
    policies: tuple[SkillPolicy, ...], defined: Iterable[str], where: str
) -> None:
    """Refuse a policy that names a skill nothing defines. Exclusions go first: folding
    them in gives an unknown name a policy of its own."""
    names = tuple(defined)
    _refuse_unknown_exclusions(policies, names, where)
    refuse_unknown_skills(policies, names, where)


def _refuse_unknown_exclusions(
    policies: tuple[SkillPolicy, ...], defined: tuple[str, ...], where: str
) -> None:
    unknown = [policy for policy in policies if policy.excluded_from and policy.name not in defined]
    if unknown:
        listed = ", ".join(
            f"{policy.name} ({', '.join(policy.excluded_from)})" for policy in unknown
        )
        known = ", ".join(sorted(defined)) or "none"
        raise LoadoutError(
            f"exclude-skills names a skill {where} defines: {listed}; check the name, or "
            f"remove it from exclude-skills (known: {known})"
        )


def reaching_skill_harnesses(
    name: str,
    available: tuple[str, ...],
    policies: tuple[SkillPolicy, ...],
    kit_limits: Mapping[str, tuple[str, ...]],
) -> tuple[str, ...]:
    """The harnesses a skill renders for: its policy's selection, narrowed by the limit of
    the kit supplying it."""
    return tuple(
        harness
        for harness in selected_skill_harnesses(name, available, policies)
        if reaches(kit_limits.get(name), harness)
    )


def refuse_unknown_skills(
    policies: tuple[SkillPolicy, ...], defined: Iterable[str], where: str
) -> None:
    """A limit on a skill nothing defines would leave the intended skill unlimited."""
    names = frozenset(defined)
    for policy in policies:
        if policy.harnesses is not None and policy.name not in names:
            raise LoadoutError(
                f"skills.{policy.name}.harnesses limits a skill {where} defines; check the "
                "name, or remove the table"
            )


def render_skill_for(name: str, policies: tuple[SkillPolicy, ...]) -> bool:
    for policy in policies:
        if policy.name == name:
            return policy.render
    return True


def skill_aliases(names: Iterable[str], policies: tuple[SkillPolicy, ...]) -> dict[str, str]:
    return aliased_names("skill", names, [(policy.name, policy.alias) for policy in policies])


def skill_aliases_in(
    declared: Path, trees: tuple[Skill, ...], policies: tuple[SkillPolicy, ...]
) -> dict[str, str]:
    try:
        return skill_aliases((skill.name for skill in trees), policies)
    except LoadoutError as error:
        raise LoadoutError(f"{declared}: {error}") from error


def aliased_skill(skill: Skill, aliases: Mapping[str, str]) -> Skill:
    return renamed_skill(skill, aliases[skill.name]) if skill.name in aliases else skill
