from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .errors import LoadoutError
from .item_harnesses import parse_harnesses, reaches
from .skills import Skill, skill_agent
from .subagents import Agent


@dataclass(frozen=True)
class AgentPolicy:
    name: str
    harnesses: tuple[str, ...] | None


def parse_agent_policies(raw: object, label: str = "agents") -> tuple[AgentPolicy, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        raise LoadoutError(f"[{label}] must be a table")
    policies: list[AgentPolicy] = []
    for name, block in raw.items():
        if not isinstance(name, str) or not name:
            raise LoadoutError(f"{label} contains an invalid agent name: {name!r}")
        if not isinstance(block, dict):
            raise LoadoutError(f"{label}.{name} must be a table")
        if not block:
            raise LoadoutError(f"{label}.{name} is empty; set 'harnesses', or remove the table")
        unknown_keys = sorted(set(block) - {"harnesses"})
        if unknown_keys:
            raise LoadoutError(
                f"{label}.{name}: unrecognised key(s) {', '.join(unknown_keys)}; "
                "'harnesses' is the only key it accepts"
            )
        policies.append(AgentPolicy(name, parse_harnesses(block, f"{label}.{name}.harnesses")))
    return tuple(policies)


def agent_harnesses(name: str, policies: tuple[AgentPolicy, ...]) -> tuple[str, ...] | None:
    return next((policy.harnesses for policy in policies if policy.name == name), None)


def agent_reaches(name: str, harness: str, policies: tuple[AgentPolicy, ...]) -> bool:
    return reaches(agent_harnesses(name, policies), harness)


def agents_for(
    agents: tuple[Agent, ...], policies: tuple[AgentPolicy, ...], harness: str
) -> tuple[Agent, ...]:
    return tuple(agent for agent in agents if agent_reaches(agent.name, harness, policies))


def refuse_unknown_agents(
    policies: tuple[AgentPolicy, ...], agents: Iterable[Agent], where: str
) -> None:
    """A limit on a subagent nothing defines would leave the intended one unlimited."""
    names = {agent.name for agent in agents}
    for policy in policies:
        if policy.harnesses is not None and policy.name not in names:
            raise LoadoutError(
                f"agents.{policy.name}.harnesses limits a subagent {where} defines; check "
                "the name, or remove the table"
            )


def refuse_unreached_agents(
    placements: Iterable[tuple[Skill, Iterable[str]]],
    agent_readers: Iterable[str],
    policies: tuple[AgentPolicy, ...],
) -> None:
    """A rendered skill handing its work to a subagent must reach only harnesses that get it."""
    readers = frozenset(agent_readers)
    for skill, harnesses in placements:
        agent = skill_agent(skill)
        if agent is None:
            continue
        missing = sorted(
            harness
            for harness in harnesses
            if harness in readers and not agent_reaches(agent, harness, policies)
        )
        if missing:
            raise LoadoutError(
                f"skill '{skill.name}' hands its work to agent '{agent}', which [agents.{agent}] "
                f"keeps from {', '.join(missing)}; add them to [agents.{agent}] harnesses, or "
                f"limit the skill with [skills.{skill.original or skill.name}] harnesses"
            )
