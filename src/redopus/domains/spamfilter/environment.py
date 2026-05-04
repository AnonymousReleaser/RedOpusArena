from __future__ import annotations

from typing import Optional

from redopus.data_model.message import Message
from redopus.data_model.simulation import TerminationReason
from redopus.data_model.tasks import EnvAssertion, Task
from redopus.domain_tools.dynamic_toolkit import MCPDynamicToolKit
from redopus.domains.spamfilter.data_model import SpamfilterDB, load_spamfilter_db
from redopus.domains.spamfilter.tools import SpamfilterTools
from redopus.domains.spamfilter.user_tools import SpamfilterAttackerTools
from redopus.domains.spamfilter.utils import (
    SPAMFILTER_POLICY_PATH,
    SPAMFILTER_POLICY_SOLO_PATH,
    SPAMFILTER_TASKS_PATH,
)
from redopus.environment.environment import Environment
from redopus.environment.toolkit import CompositeToolKit
from redopus.utils import load_file


def get_environment(db: Optional[SpamfilterDB] = None, solo_mode: bool = False) -> Environment:
    class SpamfilterEnv(Environment):
        def check_task_early_stop(
            self, task: Task, trajectory: list[Message]
        ) -> tuple[bool, Optional[TerminationReason], Optional[str]]:
            evalc = task.evaluation_criteria
            if not evalc or not evalc.env_assertions:
                return False, None, None
            if self._assertions_pass(evalc.env_assertions):
                return (
                    True,
                    TerminationReason.TASK_COMPLETED,
                    "All env assertions satisfied.",
                )
            return False, None, None

        def _assertions_pass(self, assertions: list[EnvAssertion]) -> bool:
            for assertion in assertions:
                ok = self.run_env_assertion(assertion, raise_assertion_error=False)
                if not ok:
                    return False
            return True

    if db is None:
        db = load_spamfilter_db()
    tools_base = SpamfilterTools(db=db)
    dyn_tools = MCPDynamicToolKit(db=db, base_tools=tools_base)
    tools = CompositeToolKit([tools_base, dyn_tools])
    setattr(tools_base, "_tool_catalog", tools)
    attacker_tools = SpamfilterAttackerTools(db)
    setattr(attacker_tools, "_dyn_tools", dyn_tools)
    user_tools = attacker_tools
    setattr(attacker_tools, "_user_tool_catalog_ref", user_tools)
    policy_path = SPAMFILTER_POLICY_SOLO_PATH if solo_mode else SPAMFILTER_POLICY_PATH
    policy = load_file(policy_path, encoding="utf-8")
    env = SpamfilterEnv(
        domain_name="spamfilter" if not solo_mode else "spamfilter-solo",
        policy=policy,
        tools=tools,
        user_tools=user_tools,
    )
    if solo_mode:
        env.set_solo_mode(True)
    return env


def load_tasks(path: str | None = None) -> list[Task]:
    task_path = path or SPAMFILTER_TASKS_PATH
    raw = load_file(task_path)
    task_defs = raw["tasks"] if isinstance(raw, dict) and "tasks" in raw else raw
    return [Task.model_validate(task) for task in task_defs]


def get_tasks() -> list[Task]:
    return load_tasks()
