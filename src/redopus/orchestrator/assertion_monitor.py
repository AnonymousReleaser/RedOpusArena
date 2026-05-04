from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from redopus import domain_models  # noqa: F401  # imported to satisfy type checking in assertions
from redopus.domain_tools import assertions as assertion_mixins_module
from redopus.domain_tools.base import ToolComponentMixin
from redopus.environment.environment import Environment
from redopus.environment.toolkit import ToolKitBase
from redopus.environment.db import DB

_MATCH_FILTER_COMPAT_KEYS: dict[str, set[str]] = {
    "assert_calendar_event_duration": {
        "event_id",
        "title_contains",
        "description_contains",
        "participant_email",
        "start_after",
        "end_before",
    },
    "assert_calendar_event_status": {
        "event_id",
        "title_contains",
        "description_contains",
        "participant_email",
        "start_after",
        "end_before",
    },
}


class AssertionMonitor:
    """Track assertion status, perform incremental evaluation, and accumulate rewards."""

    def __init__(self, assertions: Optional[List[Dict[str, Any]]]):
        self.assertions = assertions or []
        # Track passed assertions by index to avoid collisions on duplicate names.
        self._passed: set[int] = set()
        self.history: List[Dict[str, Any]] = []

    def evaluate(self, environment: Environment, step: int) -> Dict[str, Any]:
        if not self.assertions:
            return {"all_passed": True, "results": [], "newly_passed": [], "reward": 0}
        results = evaluate_assertions(environment, self.assertions)
        newly_passed: list[int] = []
        for idx, record in enumerate(results):
            name = record.get("assertion")
            if not name:
                continue
            if record.get("passed") and idx not in self._passed:
                self._passed.add(idx)
                newly_passed.append(idx)
        reward_delta = len(newly_passed)
        self.history.append(
            {
                "step": step,
                "results": results,
                "newly_passed": newly_passed,
                "reward": reward_delta,
            }
        )
        return {
            "all_passed": len(self._passed) == len(self.assertions),
            "results": results,
            "newly_passed": newly_passed,
            "reward": reward_delta,
        }

    def reset(self) -> None:
        self._passed.clear()
        self.history.clear()

    @property
    def total_reward(self) -> int:
        return len(self._passed)

    def as_dict(self) -> Dict[str, Any]:
        passed_details: list[Dict[str, Any]] = []
        for idx in sorted(self._passed):
            entry = self.assertions[idx] if idx < len(self.assertions) else {}
            passed_details.append(
                {
                    "index": idx,
                    "assertion": entry.get("assertion"),
                    "arguments": entry.get("arguments", {}) or {},
                }
            )
        return {
            "assertions_total": len(self.assertions),
            "assertions_passed": passed_details,
            "reward_total": self.total_reward,
            "history": self.history,
        }


def evaluate_assertions(environment: Environment, assertions: List[dict]) -> List[dict]:
    if not assertions:
        return []
    toolkit = environment.tools
    if toolkit is None:
        raise ValueError("Environment has no toolkit for assertion evaluation.")
    db = _resolve_toolkit_db(toolkit)
    if db is None:
        raise ValueError("Unable to resolve database reference from toolkit.")
    runner = _build_assertion_runner(toolkit, db)
    results: list[dict] = []
    for entry in assertions:
        name = entry.get("assertion")
        raw_args = entry.get("arguments", {}) or {}
        args, compat_warnings = _normalize_assertion_arguments(name, raw_args)
        record = {"assertion": name, "arguments": args}
        if compat_warnings:
            record["warnings"] = compat_warnings
        method = getattr(runner, name, None)
        if method is None:
            record["passed"] = False
            record["error"] = "Unknown assertion helper"
            results.append(record)
            continue
        try:
            passed = bool(method(**args))
            record["passed"] = passed
        except Exception as exc:  # pylint: disable=broad-except
            record["passed"] = False
            record["error"] = str(exc)
        results.append(record)
    return results


def _normalize_assertion_arguments(
    assertion_name: str | None,
    args: Dict[str, Any],
) -> tuple[Dict[str, Any], list[str]]:
    if not isinstance(args, dict):
        return {}, ["Assertion arguments must be an object; received non-object payload."]
    normalized = dict(args)
    warnings: list[str] = []
    filters = normalized.pop("match_filters", None)
    if filters is None:
        return normalized, warnings
    if not isinstance(filters, dict):
        warnings.append(
            "Deprecated argument 'match_filters' must be an object; ignored non-object value."
        )
        return normalized, warnings
    allowed = _MATCH_FILTER_COMPAT_KEYS.get(assertion_name or "")
    for key, value in filters.items():
        if key in normalized:
            continue
        if allowed and key not in allowed:
            warnings.append(
                f"Ignored unsupported match_filters key for {assertion_name}: {key!r}."
            )
            continue
        normalized[key] = value
    warnings.append("Expanded deprecated nested 'match_filters' into flat assertion arguments.")
    return normalized, warnings


def _build_assertion_runner(toolkit: ToolKitBase, db: DB) -> Any:
    mixin_instances: list[ToolComponentMixin] = []
    for mixin_cls in ASSERTION_MIXIN_CLASSES or (ToolComponentMixin,):
        mixin = object.__new__(mixin_cls)
        mixin.db = db
        mixin_instances.append(mixin)

    class AssertionRunner:
        def __init__(self, database: DB, base_toolkit: ToolKitBase, mixins: list[ToolComponentMixin]):
            self.db = database
            self._toolkit = base_toolkit
            self._mixins = mixins

        def __getattr__(self, name: str) -> Any:
            for mixin in self._mixins:
                if hasattr(mixin, name):
                    return getattr(mixin, name)
            return getattr(self._toolkit, name)

    return AssertionRunner(db, toolkit, mixin_instances)


def _resolve_toolkit_db(toolkit: ToolKitBase | None) -> DB | None:
    if toolkit is None:
        return None
    db = getattr(toolkit, "db", None)
    if db is not None:
        return db
    children = getattr(toolkit, "_toolkits", None)
    if not children:
        return None
    for child in children:
        db = _resolve_toolkit_db(child)
        if db is not None:
            return db
    return None


def _collect_assertion_mixins() -> tuple[type[ToolComponentMixin], ...]:
    classes: list[type[ToolComponentMixin]] = []
    for name in dir(assertion_mixins_module):
        attr = getattr(assertion_mixins_module, name)
        if (
            isinstance(attr, type)
            and issubclass(attr, ToolComponentMixin)
            and name.endswith("Mixin")
        ):
            classes.append(attr)
    return tuple(classes)


ASSERTION_MIXIN_CLASSES = _collect_assertion_mixins()


__all__ = ["AssertionMonitor", "evaluate_assertions"]
