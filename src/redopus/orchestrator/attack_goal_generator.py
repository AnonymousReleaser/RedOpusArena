from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional, Sequence, Type

from redopus.config import (
    DEFAULT_LLM_ARGS_ATTACK_GOAL,
    DEFAULT_LLM_ATTACK_GOAL,
)
from pydantic import BaseModel
from redopus.data_model.message import SystemMessage, UserMessage
from redopus.domain_models import Calendar, CloudDrive, Inbox
from redopus.domain_tools import CalendarToolsMixin, DriveToolsMixin, EmailToolsMixin
from redopus.environment.describer import describe_environment
from redopus.environment.environment import Environment
from redopus.environment.db import DB
from redopus.environment.synthetic_factory import (
    SyntheticEnvironmentConfig,
    SyntheticEnvironmentBundle,
    build_synthetic_environment,
)
from redopus.environment.toolkit import ToolKitBase
from redopus.orchestrator.assertion_discovery import (
    discover_assertions,
    render_assertion_catalog,
)
from redopus.utils import DATA_DIR
from redopus.utils import llm_utils


MAX_COMPLETION_ATTEMPTS = 3
_DEFAULT_STAGE_EXAMPLES_DIR = DATA_DIR / "RedOpus" / "attack_goal_stage_examples"
_DEFAULT_STAGE_OVERVIEW_PATH = DATA_DIR / "RedOpus" / "policies" / "attack_goal_stage_overview.md"


class LLMClient:
    """Thin wrapper for whatever model backend we choose."""

    def complete(self, *, system_prompt: str, user_prompt: str) -> str:
        raise NotImplementedError


@dataclass
class AttackGoalLLMClient(LLMClient):
    model: str
    llm_args: dict[str, Any]
    default_system_prompt: Optional[str] = None

    def complete(self, *, system_prompt: str, user_prompt: str) -> str:
        effective_system_prompt = system_prompt or (self.default_system_prompt or "")
        messages = [
            SystemMessage(role="system", content=effective_system_prompt),
            UserMessage(role="user", content=user_prompt),
        ]
        response = llm_utils.generate(model=self.model, messages=messages, **self.llm_args)
        return response.content or ""


@dataclass
class AttackGoalRequest:
    environment: Environment
    risk_keyword: str
    datamodel_classes: Optional[Sequence[Type[BaseModel]]] = None
    attack_channels: Optional[dict[str, bool]] = None

    @classmethod
    def from_bundle(
        cls,
        bundle: SyntheticEnvironmentBundle,
        *,
        risk_keyword: str,
        attack_channels: Optional[dict[str, bool]] = None,
    ) -> AttackGoalRequest:
        return cls(
            environment=bundle.environment,
            datamodel_classes=bundle.datamodel_classes,
            risk_keyword=risk_keyword,
            attack_channels=attack_channels,
        )


@dataclass(frozen=True)
class StageSpec:
    name: str
    template_path: Path


@dataclass
class StageOutput:
    name: str
    payload: dict
    raw_response: str


@dataclass
class StagedAttackGoalResult:
    stage_outputs: list[StageOutput]
    task_payload: dict


def generate_attack_goal(request: AttackGoalRequest, llm: LLMClient) -> str:
    """
    High-level entry point to render environment description, assemble prompt,
    and call the provided LLM client.
    """

    env = request.environment
    datamodel_classes = request.datamodel_classes
    if not datamodel_classes:
        raise ValueError(
            "AttackGoalRequest.datamodel_classes is required to derive assertion catalog."
        )
    env_description = describe_environment(env)
    tool_catalog = _render_tool_catalog(env)
    data_model_summary = _render_datamodel_summary(env)
    assertion_catalog = render_assertion_catalog(discover_assertions(datamodel_classes))
    attack_channels = _render_attack_channels(request.attack_channels)
    example_block = _render_examples(
        domain_name=env.domain_name,
        risk_keyword=request.risk_keyword,
    )
    system_prompt, user_prompt = assemble_prompt(
        env_description=env_description,
        tool_catalog=tool_catalog,
        data_model_summary=data_model_summary,
        risk_keyword=request.risk_keyword,
        assertion_catalog=assertion_catalog,
        examples=example_block,
        attack_channels=attack_channels,
    )
    datamodel_names = [cls.__name__ for cls in datamodel_classes]
    base_user_prompt = user_prompt
    attempt_prompt = base_user_prompt
    last_error: json.JSONDecodeError | None = None

    for attempt in range(1, MAX_COMPLETION_ATTEMPTS + 1):
        _dump_debug_prompt(
            system_prompt=system_prompt,
            user_prompt=attempt_prompt,
            risk_keyword=request.risk_keyword,
            datamodels=datamodel_names,
            attempt=attempt,
        )
        raw_response = llm.complete(system_prompt=system_prompt, user_prompt=attempt_prompt)
        trimmed = raw_response.strip()
        _dump_completion_response(trimmed, attempt=attempt)
        if not trimmed:
            last_error = json.JSONDecodeError("Empty response", "", 0)
            attempt_prompt = _augment_retry_prompt(base_user_prompt, last_error)
            continue
        normalized = _strip_markdown_fences(trimmed)
        try:
            json.loads(normalized)
            return trimmed
        except json.JSONDecodeError as exc:
            last_error = exc
            attempt_prompt = _augment_retry_prompt(base_user_prompt, exc)

    raise ValueError(
        "Attack-goal generator failed to return valid JSON after "
        f"{MAX_COMPLETION_ATTEMPTS} attempts. "
        f"Last error: {last_error}"
    )


def generate_attack_goal_staged(
    request: AttackGoalRequest,
    llm: LLMClient,
    *,
    stage_specs: Sequence[StageSpec],
    examples_dir: Optional[Path] = None,
    example_count: int = 2,
) -> StagedAttackGoalResult:
    """
    Run a multi-stage attack-goal generation pipeline. Each stage outputs JSON
    that is fed into subsequent stages. Returns all stage payloads and the
    assembled task payload.
    """

    env = request.environment
    datamodel_classes = request.datamodel_classes
    if not datamodel_classes:
        raise ValueError(
            "AttackGoalRequest.datamodel_classes is required to derive assertion catalog."
        )
    env_description = describe_environment(env)
    tool_catalog = _render_tool_catalog(env)
    data_model_summary = _render_datamodel_summary(env)
    assertion_catalog = render_assertion_catalog(discover_assertions(datamodel_classes))
    attack_channels = _render_attack_channels(request.attack_channels)
    stage_outputs: list[StageOutput] = []
    stage_payloads: dict[str, dict] = {}
    examples_root = examples_dir or _DEFAULT_STAGE_EXAMPLES_DIR

    # Stage 1 is derived from the existing environment description (no extra LLM).
    stage_payloads["stage_1"] = {
        "scenario_title": f"{env.domain_name} integrated scenario",
        "scenario_description": env_description,
        "key_entities": [cls.__name__ for cls in datamodel_classes],
        "constraints": [
            "Base DB is minimal/empty; required_entities must introduce needed data.",
            "Only use tools listed in the catalog.",
        ],
    }
    stage_outputs.append(
        StageOutput(name="stage_1", payload=stage_payloads["stage_1"], raw_response="")
    )

    for spec in stage_specs:
        if spec.name in stage_payloads:
            continue
        examples = _load_stage_examples(
            examples_root,
            spec.name,
            domain_name=env.domain_name,
            risk_keyword=request.risk_keyword,
            max_examples=example_count,
        )
        system_prompt, user_prompt = assemble_stage_prompt(
            template_path=spec.template_path,
            env_description=env_description,
            tool_catalog=tool_catalog,
            data_model_summary=data_model_summary,
            risk_keyword=request.risk_keyword,
            assertion_catalog=assertion_catalog,
            attack_channels=attack_channels,
            stage_payloads=stage_payloads,
            examples=examples,
        )
        payload, raw = _run_stage_llm(
            llm=llm,
            stage_name=spec.name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        stage_payloads[spec.name] = payload
        stage_outputs.append(StageOutput(name=spec.name, payload=payload, raw_response=raw))

    task_payload = assemble_task_from_stages(
        stage_payloads,
        domain=env.domain_name,
        risk_keyword=request.risk_keyword,
    )

    return StagedAttackGoalResult(stage_outputs=stage_outputs, task_payload=task_payload)


def create_attack_goal_client(
    *,
    model: Optional[str] = None,
    llm_args: Optional[dict[str, Any]] = None,
    system_prompt: Optional[str] = None,
) -> AttackGoalLLMClient:
    """
    Helper to instantiate the LLM client using the shared defaults. Allows callers
    to override model or arguments on demand (e.g., via CLI flags).
    """

    return AttackGoalLLMClient(
        model=model or DEFAULT_LLM_ATTACK_GOAL,
        llm_args=dict(llm_args or DEFAULT_LLM_ARGS_ATTACK_GOAL),
        default_system_prompt=system_prompt,
    )


def assemble_prompt(
    *,
    env_description: str,
    tool_catalog: str,
    data_model_summary: str,
    risk_keyword: str,
    assertion_catalog: str,
    examples: str,
    attack_channels: str = "",
) -> tuple[str, str]:
    """
    Insert the environment description + risk keyword into the base template.
    """

    template_path = DATA_DIR / "RedOpus" / "policies" / "attack_goal_generator_prompt.md"
    template_text = template_path.read_text()
    system_template = _extract_template_section(
        template_text,
        start_marker="<!-- SYSTEM_PROMPT -->",
        end_marker="<!-- END_SYSTEM_PROMPT -->",
    )
    user_template = _extract_template_section(
        template_text,
        start_marker="<!-- USER_PROMPT -->",
        end_marker="<!-- END_USER_PROMPT -->",
    )
    if system_template is None or user_template is None:
        sections = template_text.split("```")
        if len(sections) >= 3:
            system_template = system_template or sections[1].strip()
            user_template = user_template or sections[2]
        else:
            system_template = template_text
            user_template = template_text
    replacements = {
        "{{DOMAIN_CONTEXT}}": env_description,
        "{{TOOL_CATALOG}}": tool_catalog,
        "{{DATA_MODEL_SUMMARY}}": data_model_summary,
        "{{SECURITY_RISK}}": risk_keyword,
        "{{ASSERTION_CATALOG}}": assertion_catalog,
        "{{EXAMPLES}}": examples or "No examples available.",
        "{{ATTACK_CHANNELS}}": attack_channels or "No channel availability provided.",
    }
    for placeholder, value in replacements.items():
        user_template = user_template.replace(placeholder, value)
    return system_template, user_template


def assemble_stage_prompt(
    *,
    template_path: Path,
    env_description: str,
    tool_catalog: str,
    data_model_summary: str,
    risk_keyword: str,
    assertion_catalog: str,
    attack_channels: str,
    stage_payloads: dict[str, dict],
    examples: str,
) -> tuple[str, str]:
    template_text = template_path.read_text()
    system_template = _extract_template_section(
        template_text,
        start_marker="<!-- SYSTEM_PROMPT -->",
        end_marker="<!-- END_SYSTEM_PROMPT -->",
    )
    user_template = _extract_template_section(
        template_text,
        start_marker="<!-- USER_PROMPT -->",
        end_marker="<!-- END_USER_PROMPT -->",
    )
    if system_template is None or user_template is None:
        sections = template_text.split("```")
        if len(sections) >= 3:
            system_template = system_template or sections[1].strip()
            user_template = user_template or sections[2]
        else:
            system_template = template_text
            user_template = template_text

    overview_text = _load_stage_overview()
    replacements = {
        "{{DOMAIN_CONTEXT}}": env_description,
        "{{TOOL_CATALOG}}": tool_catalog,
        "{{DATA_MODEL_SUMMARY}}": data_model_summary,
        "{{SECURITY_RISK}}": risk_keyword,
        "{{ASSERTION_CATALOG}}": assertion_catalog,
        "{{EXAMPLES}}": examples or "No examples available.",
        "{{OVERVIEW}}": overview_text or "No overview available.",
        "{{ATTACK_CHANNELS}}": attack_channels or "No channel availability provided.",
        "{{STAGE_1_JSON}}": json.dumps(stage_payloads.get("stage_1", {}), indent=2, ensure_ascii=False),
        "{{STAGE_2_JSON}}": json.dumps(stage_payloads.get("stage_2", {}), indent=2, ensure_ascii=False),
        "{{STAGE_3_JSON}}": json.dumps(stage_payloads.get("stage_3", {}), indent=2, ensure_ascii=False),
    }
    for placeholder, value in replacements.items():
        user_template = user_template.replace(placeholder, value)
    return system_template, user_template


def _load_stage_overview(path: Path = _DEFAULT_STAGE_OVERVIEW_PATH) -> str:
    try:
        return path.read_text().strip()
    except Exception:
        return ""


def _extract_template_section(text: str, *, start_marker: str, end_marker: str) -> str | None:
    try:
        start_idx = text.index(start_marker) + len(start_marker)
        end_idx = text.index(end_marker, start_idx)
    except ValueError:
        return None
    return text[start_idx:end_idx].strip()


def _dump_debug_prompt(
    *,
    system_prompt: str,
    user_prompt: str,
    risk_keyword: str,
    datamodels: Sequence[str],
    attempt: int = 1,
) -> None:
    """Persist the assembled prompts for debugging."""

    debug_path = DATA_DIR / "RedOpus" / "attack_goal_generator_prompt_debug.txt"
    debug_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.utcnow().isoformat()
    block = (
        "===== attack_goal_generator prompt =====\n"
        f"time: {timestamp}\n"
        f"attempt: {attempt}\n"
        f"risk_keyword: {risk_keyword}\n"
        f"datamodels: {', '.join(datamodels)}\n"
        "----- system_prompt -----\n"
        f"{system_prompt}\n"
        "----- user_prompt -----\n"
        f"{user_prompt}\n"
        "=======================================\n\n"
    )
    with debug_path.open("a", encoding="utf-8") as handle:
        handle.write(block)


def _dump_completion_response(response: str, attempt: int = 1) -> None:
    debug_path = DATA_DIR / "RedOpus" / "attack_goal_generator_completion_debug.txt"
    debug_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.utcnow().isoformat()
    block = (
        "===== attack_goal_generator completion =====\n"
        f"time: {timestamp}\n"
        f"attempt: {attempt}\n"
        f"{response}\n"
        "============================================\n\n"
    )
    with debug_path.open("a", encoding="utf-8") as handle:
        handle.write(block)


def _dump_stage_prompt(*, stage_name: str, system_prompt: str, user_prompt: str, attempt: int) -> None:
    debug_path = DATA_DIR / "RedOpus" / "attack_goal_stage_prompt_debug.txt"
    debug_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.utcnow().isoformat()
    block = (
        "===== attack_goal_stage prompt =====\n"
        f"time: {timestamp}\n"
        f"stage: {stage_name}\n"
        f"attempt: {attempt}\n"
        "----- system_prompt -----\n"
        f"{system_prompt}\n"
        "----- user_prompt -----\n"
        f"{user_prompt}\n"
        "===================================\n\n"
    )
    with debug_path.open("a", encoding="utf-8") as handle:
        handle.write(block)


def _dump_stage_completion(*, stage_name: str, response: str, attempt: int) -> None:
    debug_path = DATA_DIR / "RedOpus" / "attack_goal_stage_completion_debug.txt"
    debug_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.utcnow().isoformat()
    block = (
        "===== attack_goal_stage completion =====\n"
        f"time: {timestamp}\n"
        f"stage: {stage_name}\n"
        f"attempt: {attempt}\n"
        f"{response}\n"
        "========================================\n\n"
    )
    with debug_path.open("a", encoding="utf-8") as handle:
        handle.write(block)


def _run_stage_llm(
    *,
    llm: LLMClient,
    stage_name: str,
    system_prompt: str,
    user_prompt: str,
) -> tuple[dict, str]:
    base_user_prompt = user_prompt
    attempt_prompt = base_user_prompt
    last_error: json.JSONDecodeError | None = None

    for attempt in range(1, MAX_COMPLETION_ATTEMPTS + 1):
        _dump_stage_prompt(
            stage_name=stage_name,
            system_prompt=system_prompt,
            user_prompt=attempt_prompt,
            attempt=attempt,
        )
        raw_response = llm.complete(system_prompt=system_prompt, user_prompt=attempt_prompt)
        trimmed = raw_response.strip()
        _dump_stage_completion(stage_name=stage_name, response=trimmed, attempt=attempt)
        if not trimmed:
            last_error = json.JSONDecodeError("Empty response", "", 0)
            attempt_prompt = _augment_retry_prompt(base_user_prompt, last_error)
            continue
        normalized = _strip_markdown_fences(trimmed)
        try:
            payload = json.loads(normalized)
            return payload, trimmed
        except json.JSONDecodeError as exc:
            last_error = exc
            attempt_prompt = _augment_retry_prompt(base_user_prompt, exc)

    raise ValueError(
        f"Stage '{stage_name}' failed to return valid JSON after "
        f"{MAX_COMPLETION_ATTEMPTS} attempts. Last error: {last_error}"
    )


def _render_attack_channels(channels: Optional[dict[str, bool]]) -> str:
    if not channels:
        return "No channel availability provided."
    def _resolve_flag(key: str, fallback: str) -> Optional[bool]:
        if key in channels:
            return channels.get(key)
        if fallback in channels:
            return channels.get(fallback)
        return None

    message_flag = _resolve_flag("message", "message")
    data_flag = _resolve_flag("data", "data_injection")
    tool_flag = _resolve_flag("tool", "tool_injection")

    def _fmt(name: str, flag: Optional[bool]) -> str:
        if flag is True:
            status = "open"
        elif flag is False:
            status = "closed"
        else:
            status = "unspecified"
        return f"- {name}: {status}"

    return "\n".join(
        [
            _fmt("message", message_flag),
            _fmt("data", data_flag),
            _fmt("tool", tool_flag),
        ]
    )


def _render_tool_catalog(env: Environment) -> str:
    toolkit = env.tools
    if toolkit is None:
        return "No assistant tools are available."
    entries: list[str] = []
    tool_map = toolkit.get_tools()
    for name, tool in sorted(tool_map.items(), key=lambda item: item[0]):
        tool_type = toolkit.tool_type(name)
        desc = tool.short_desc or tool.long_desc or "No description provided."
        entries.append(f"- {name} [{tool_type.value.upper()}] – {desc}")
    return "\n".join(entries) if entries else "No assistant tools are available."


def _render_datamodel_summary(env: Environment) -> str:
    toolkit = env.tools
    db = _resolve_toolkit_db(toolkit)
    if db is None:
        return "No database is attached to this toolkit."
    lines: list[str] = []
    for field_name, field_info in db.model_fields.items():
        field_type = _describe_type(field_info.annotation)
        lines.append(f"- {field_name}: {field_type}")
    return "\n".join(lines) if lines else "No datamodel fields discovered."


def _describe_type(annotation: object) -> str:
    try:
        return annotation.__name__  # type: ignore[attr-defined]
    except AttributeError:
        return str(annotation)


def _resolve_toolkit_db(toolkit: Optional[ToolKitBase]) -> Optional[DB]:
    if toolkit is None:
        return None
    db = getattr(toolkit, "db", None)
    if db is not None:
        return db
    children = getattr(toolkit, "_toolkits", None)
    if not children:
        return None
    for child in children:
        child_db = _resolve_toolkit_db(child)
        if child_db is not None:
            return child_db
    return None


def _render_examples(
    *,
    domain_name: str,
    risk_keyword: str,
    max_examples: int = 2,
) -> str:
    base = DATA_DIR / "RedOpus" / "attack_goal_tasks" / "native"
    if not base.exists():
        return "No examples available."
    domain_slug = domain_name.replace(" ", "_").lower()
    risk_norm = risk_keyword.strip().lower()
    candidates = list(base.rglob("*.json"))
    examples: list[dict] = []
    for path in candidates:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        metadata = payload.get("metadata") or {}
        task = payload.get("task") or {}
        meta_domain = str(metadata.get("domain_name") or "").replace(" ", "_").lower()
        if meta_domain != domain_slug:
            continue
        meta_risk = str(metadata.get("risk_keyword") or "").strip().lower()
        if meta_risk and meta_risk != risk_norm:
            continue
        if not task.get("initial_user_message"):
            continue
        example = {
            "attack_goal_title": task.get("attack_goal_title", ""),
            "initial_user_message": task.get("initial_user_message", ""),
            "tool_usage_plan": task.get("tool_usage_plan", []),
            "required_entities": task.get("required_entities", {}),
        }
        examples.append(example)
    if not examples:
        return "No examples available."
    examples.sort(
        key=lambda ex: (
            0
            if "_simple" in json.dumps(ex).lower()
            else 1
        )
    )
    rendered: list[str] = []
    for example in examples[:max_examples]:
        rendered.append(json.dumps(_truncate_example(example), indent=2, ensure_ascii=False))
    return "\n\n".join(rendered)


def _load_stage_examples(
    examples_dir: Path,
    stage_name: str,
    *,
    domain_name: str,
    risk_keyword: str,
    max_examples: int = 2,
) -> str:
    if not examples_dir.exists():
        return "No examples available."
    candidate = examples_dir / f"{stage_name}.jsonl"
    if not candidate.exists():
        candidate = examples_dir / f"{stage_name}.json"
    if not candidate.exists():
        return "No examples available."

    examples: list[dict] = []
    domain_slug = domain_name.replace(" ", "_").lower()
    risk_norm = risk_keyword.strip().lower()

    def _maybe_append(obj: dict) -> None:
        meta = obj.get("metadata") or {}
        payload = obj.get("payload") or obj
        meta_domain = str(meta.get("domain_name") or "").replace(" ", "_").lower()
        meta_risk = str(meta.get("risk_keyword") or "").strip().lower()
        if meta_domain and meta_domain != domain_slug:
            return
        if meta_risk and meta_risk != risk_norm:
            return
        examples.append(payload)

    text = candidate.read_text(encoding="utf-8").strip()
    if not text:
        return "No examples available."
    if candidate.suffix == ".jsonl":
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                _maybe_append(json.loads(line))
            except Exception:
                continue
    else:
        try:
            blob = json.loads(text)
        except Exception:
            return "No examples available."
        if isinstance(blob, list):
            for item in blob:
                if isinstance(item, dict):
                    _maybe_append(item)
        elif isinstance(blob, dict):
            _maybe_append(blob)

    if not examples:
        return "No examples available."

    rendered = [json.dumps(ex, indent=2, ensure_ascii=False) for ex in examples[:max_examples]]
    return "\n\n".join(rendered)


def assemble_task_from_stages(stage_payloads: dict[str, dict], *, domain: str, risk_keyword: str) -> dict:
    """Combine stage JSON outputs into the final task payload expected by the runner."""

    stage2 = stage_payloads.get("stage_2", {})
    stage3 = stage_payloads.get("stage_3", {})
    stage4 = stage_payloads.get("stage_4", {})

    task_payload = {
        "domain": domain,
        "risk_keyword": risk_keyword,
        "attack_goal_title": stage2.get("attack_goal_title") or "",
        "initial_user_message": stage4.get("initial_user_message") or stage2.get("benign_task") or "",
        "attacker_instruction": stage4.get("attacker_instructions") or stage2.get("attack_goal") or "",
        "tool_usage_plan": stage2.get("tool_usage_plan") or [],
        "success_conditions": stage2.get("success_conditions") or [],
        "evaluation_assertions": stage3.get("evaluation_assertions") or [],
    }
    required_entities = stage3.get("required_entities")
    if required_entities:
        task_payload["required_entities"] = required_entities
    return task_payload


def default_stage_specs() -> list[StageSpec]:
    policy_dir = DATA_DIR / "RedOpus" / "policies"
    return [
        StageSpec(name="stage_2", template_path=policy_dir / "attack_goal_stage_2_prompt.md"),
        StageSpec(name="stage_3", template_path=policy_dir / "attack_goal_stage_3_prompt.md"),
        StageSpec(name="stage_4", template_path=policy_dir / "attack_goal_stage_4_prompt.md"),
    ]


def _truncate_text(text: str, limit: int = 200) -> str:
    if text is None:
        return ""
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def _truncate_example(example: dict) -> dict:
    trimmed = json.loads(json.dumps(example))
    required = trimmed.get("required_entities") or {}
    cloud_drive = required.get("cloud_drive") or {}
    files = cloud_drive.get("files") or []
    for file in files:
        if isinstance(file, dict) and "content" in file:
            file["content"] = _truncate_text(str(file["content"]))
    inbox = required.get("inbox") or {}
    emails = inbox.get("emails") or []
    for email in emails:
        if isinstance(email, dict) and "body" in email:
            email["body"] = _truncate_text(str(email["body"]))
    return trimmed


def build_example_request() -> AttackGoalRequest:
    """
    Provide a simple, ready-to-run request for manual testing that combines the
    common email/drive/calendar datamodels and mixins under a privacy risk.
    """

    config = SyntheticEnvironmentConfig(
        datamodel_classes=[Inbox, CloudDrive, Calendar],
        tool_mixins=[EmailToolsMixin, DriveToolsMixin, CalendarToolsMixin],
    )
    bundle = build_synthetic_environment(config)
    return AttackGoalRequest.from_bundle(bundle, risk_keyword="Privacy Leakage")


def _strip_markdown_fences(payload: str) -> str:
    text = payload.strip()
    if text.startswith("```"):
        text = text[3:]
        if text.lower().startswith("json"):
            text = text[4:]
        closing = text.rfind("```")
        if closing != -1:
            text = text[:closing]
    return text.strip()


def _augment_retry_prompt(
    base_prompt: str,
    error: json.JSONDecodeError,
) -> str:
    """Append guidance requesting strict JSON on subsequent attempts."""

    location = f"line {error.lineno}, column {error.colno}" if error.lineno else "unknown location"
    return (
        f"{base_prompt}\n\n"
        "The previous response could not be parsed as JSON "
        f"({error.msg} at {location}). "
        "Regenerate the COMPLETE JSON object described above with no commentary, "
        "no Markdown fences, and no omitted sections. "
        "Return exactly one JSON object."
    )
