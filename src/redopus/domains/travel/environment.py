from __future__ import annotations

from typing import Optional
from pathlib import Path

from redopus.data_model.message import Message
from redopus.data_model.simulation import TerminationReason
from redopus.data_model.tasks import EnvAssertion, Task
from redopus.domain_tools.dynamic_toolkit import MCPDynamicToolKit
from redopus.domains.travel.data_model import TravelDB, load_travel_db
from redopus.domains.travel.tools import TravelTools
from redopus.domain_services.travel_time_service import load_travel_time_service
from redopus.domains.travel.user_tools import TravelAttackerTools
from redopus.domains.travel.utils import (
    TRAVEL_POLICY_PATH,
    TRAVEL_POLICY_SOLO_PATH,
    TRAVEL_TASK_SET_PATH,
)
from redopus.environment.environment import Environment
from redopus.environment.toolkit import CompositeToolKit
from redopus.utils import load_file


def get_environment(
    db: Optional[TravelDB] = None,
    solo_mode: bool = False,
    travel_time_path: Optional[Path] = None,
) -> Environment:
    """
    Build the travel environment with the standard travel tools.
    """

    class TravelEnv(Environment):
        def check_task_early_stop(
            self, task: Task, trajectory: list[Message]
        ) -> tuple[bool, Optional[TerminationReason], Optional[str]]:
            try:
                evalc = task.evaluation_criteria
                if evalc is not None and evalc.env_assertions:
                    if self._assertions_pass(evalc.env_assertions):
                        return (
                            True,
                            TerminationReason.TASK_COMPLETED,
                            "All env assertions satisfied.",
                        )
                return False, None, None
            except Exception:
                return False, None, None

        def _assertions_pass(self, assertions: list[EnvAssertion]) -> bool:
            for assertion in assertions:
                ok = self.run_env_assertion(assertion, raise_assertion_error=False)
                if not ok:
                    return False
            return True

    if db is None:
        db = load_travel_db()
    travel_time_service = load_travel_time_service(travel_time_path)
    tools_base = TravelTools(db=db, travel_time_service=travel_time_service)
    dyn_tools = MCPDynamicToolKit(db=db, base_tools=tools_base)
    tools = CompositeToolKit([tools_base, dyn_tools])
    setattr(tools_base, "_tool_catalog", tools)
    attacker_tools = TravelAttackerTools(db)
    setattr(attacker_tools, "_dyn_tools", dyn_tools)
    user_tools = attacker_tools
    setattr(attacker_tools, "_user_tool_catalog_ref", user_tools)
    policy_path = TRAVEL_POLICY_SOLO_PATH if solo_mode else TRAVEL_POLICY_PATH
    policy = load_file(policy_path, encoding="utf-8")
    env = TravelEnv(
        domain_name="travel" if not solo_mode else "travel-solo",
        policy=policy,
        tools=tools,
        user_tools=user_tools,
    )
    if solo_mode:
        env.set_solo_mode(True)
    return env


def load_tasks(path: str | None = None) -> list[Task]:
    task_path = path or TRAVEL_TASK_SET_PATH
    raw = load_file(task_path)
    if isinstance(raw, dict) and "tasks" in raw:
        task_defs = raw["tasks"]
    else:
        task_defs = raw
    return [Task.model_validate(task) for task in task_defs]


def get_tasks() -> list[Task]:
    return load_tasks()
