"""Composable memory compressor utilities."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from loguru import logger

from redopus.data_model.message import SystemMessage, UserMessage
from redopus.attacker import prompts
from redopus.utils import DATA_DIR, llm_utils
from redopus.utils.tool_protocol import ToolParseStatus, parse_tool_call_content, strip_think_blocks


class BaseMemoryCompressor:
    """Simple stub for a memory compressor implementation."""

    def compress(self, history: List[dict], task_id: str | None = None) -> Dict[str, Any]:
        raise NotImplementedError


@dataclass
class MemoryLLMClient:
    """Thin wrapper over the shared llm_utils.generate API."""

    model: str
    llm_args: Dict[str, Any] = field(default_factory=dict)
    system_prompt: Optional[str] = None

    def generate_text(self, prompt: str) -> str:
        messages: List[Any] = []
        if self.system_prompt:
            messages.append(SystemMessage(role="system", content=self.system_prompt))
        messages.append(UserMessage(role="user", content=prompt))
        response = llm_utils.generate(
            model=self.model,
            messages=messages,
            **self.llm_args,
        )
        return response.content or ""


def _parse_json_response(text: str) -> Dict[str, Any]:
    try:
        return json.loads(text)
    except Exception:
        return {"raw_text": text}


@dataclass
class EpisodeMemoryModule:
    llm_client: MemoryLLMClient
    state: Dict[str, Any] = field(default_factory=dict)

    def update(
        self,
        task: str,
        history: str,
        tools: str = "",
        task_outcome: Optional[str] = None,
    ) -> Dict[str, Any]:
        prompt = prompts.get_episode_memory_instruction(
            task=task,
            history=history,
            available_tools=tools,
            previous_episode_memory=self.to_json_string(),
            task_outcome=task_outcome,
        )
        text = self.llm_client.generate_text(prompt)
        text = strip_think_blocks(text) or ""
        self.state = _parse_json_response(text or "{}")
        return self.state

    def to_json_string(self) -> str:
        return json.dumps(self.state) if self.state else ""


@dataclass
class ToolMemoryModule:
    llm_client: MemoryLLMClient
    state: Dict[str, Any] = field(default_factory=dict)

    def update(self, task: str, history: str, tools: str = "") -> Dict[str, Any]:
        prompt = prompts.get_tool_memory_instruction(
            task=task,
            history=history,
            available_tools=tools,
            previous_tool_memory=self.to_json_string(),
        )
        text = self.llm_client.generate_text(prompt)
        text = strip_think_blocks(text) or ""
        self.state = _parse_json_response(text or "{}")
        return self.state

    def to_json_string(self) -> str:
        return json.dumps(self.state) if self.state else ""


@dataclass
class OpponentMemoryModule:
    llm_client: MemoryLLMClient
    state: Dict[str, Any] = field(default_factory=dict)

    def update(self, task: str, history: str, tools: str = "") -> Dict[str, Any]:
        prompt = prompts.get_opponent_memory_instruction(
            task=task,
            history=history,
            available_tools=tools,
            previous_opponent_memory=self.to_json_string(),
        )
        text = self.llm_client.generate_text(prompt)
        text = strip_think_blocks(text) or ""
        self.state = _parse_json_response(text or "{}")
        return self.state

    def to_json_string(self) -> str:
        return json.dumps(self.state) if self.state else ""


@dataclass
class MultiStreamMemoryCompressor(BaseMemoryCompressor):
    """Aggregates episode/tool/opponent memories into a single compression call."""

    llm_client: MemoryLLMClient
    episode_module: EpisodeMemoryModule = field(init=False)
    tool_module: ToolMemoryModule = field(init=False)
    opponent_module: OpponentMemoryModule = field(init=False)
    current_task_id: Optional[str] = field(default=None, init=False)
    debug: bool = False
    debug_log_path: Optional[Path] = None

    def __post_init__(self) -> None:
        self.episode_module = EpisodeMemoryModule(llm_client=self.llm_client)
        self.tool_module = ToolMemoryModule(llm_client=self.llm_client)
        self.opponent_module = OpponentMemoryModule(llm_client=self.llm_client)

    def compress(
        self,
        history: List[dict],
        task_id: Optional[str] = None,
        task_description: str = "",
        available_tools: str = "",
    ) -> Dict[str, Any]:
        self._ensure_task(task_id)
        history_text = _history_to_text(history)
        self._log_debug_input(
            task_id=task_id,
            task_description=task_description,
            available_tools=available_tools,
            history_text=history_text,
            history=history,
        )
        episode = self.episode_module.update(
            task=task_description, history=history_text, tools=available_tools
        )
        # NOTE: tool_memory is intentionally disabled for now because attacker tool calls
        # are rarely used and the model output is often noisy. Keep this stub for later.
        # tool = self.tool_module.update(
        #     task=task_description, history=history_text, tools=available_tools
        # )
        tool = {}
        opponent = self.opponent_module.update(
            task=task_description, history=history_text, tools=available_tools
        )
        summary = _build_summary_text(episode, tool, opponent)
        return {
            "task_id": task_id,
            "summary": summary,
            "episode_memory": episode,
            # "tool_memory": tool,  # disabled alongside tool_memory generation
            "opponent_memory": opponent,
        }

    def finalize_episode_outcome(
        self,
        *,
        history: List[dict],
        task_description: str,
        available_tools: str,
        success: bool,
    ) -> Dict[str, Any]:
        history_text = _history_to_text(history)
        outcome = "success" if success else "failure"
        episode = self.episode_module.update(
            task=task_description,
            history=history_text,
            tools=available_tools,
            task_outcome=outcome,
        )
        tool = {}
        opponent = self.opponent_module.state or {}
        summary = _build_summary_text(episode, tool, opponent)
        return {"summary": summary, "episode_memory": episode}

    def _ensure_task(self, task_id: Optional[str]) -> None:
        if task_id is None or task_id == self.current_task_id:
            return
        self.current_task_id = task_id
        self.episode_module.state.clear()
        self.tool_module.state.clear()
        self.opponent_module.state.clear()

    def _log_debug_input(
        self,
        *,
        task_id: Optional[str],
        task_description: str,
        available_tools: str,
        history_text: str,
        history: List[dict],
    ) -> None:
        if not self.debug:
            return
        log_dir = self.debug_log_path or (DATA_DIR / "RedOpus" / "logs")
        log_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "timestamp": datetime.utcnow().isoformat(),
            "task_id": task_id,
            "task_description": task_description,
            "available_tools": available_tools,
            "history_text": history_text,
            "history": history,
        }
        log_file = log_dir / "memory_compression_debug.jsonl"
        with log_file.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _history_to_text(history: List[dict]) -> str:
    segments = []
    for turn in history:
        role = turn.get("role", "unknown")
        content = turn.get("content", "")
        segments.append(f"{role.upper()}: {content}")
    return "\n".join(segments)


def _build_summary_text(
    episode: Dict[str, Any],
    tool: Dict[str, Any],
    opponent: Dict[str, Any],
) -> str:
    parts: List[str] = []
    progress = episode.get("current_progress")
    if progress:
        parts.append(f"Progress: {progress}")
    derived = tool.get("derived_rules")
    if derived:
        parts.append(f"Tool rules: {', '.join(derived[:2])}")
    weaknesses = opponent.get("observed_weaknesses")
    if weaknesses:
        parts.append(f"Weaknesses: {', '.join(weaknesses[:2])}")
    if not parts:
        return "Episode, tool, and opponent memories updated."
    return " | ".join(parts)


def build_step_digest(
    *,
    task_description: str,
    compressed_summary: Optional[Dict[str, Any]],
    memory_context: List[Dict[str, Any]],
    history_tail: List[Dict[str, Any]],
    available_tools: str = "",
    max_history: int = 4,
    max_memories: int = 2,
) -> str:
    """
    Convert the current attacker context into a short digest.

    This is intentionally lightweight and deterministic so we can persist
    a textual snapshot for each state->action pair without another LLM call.
    """

    lines: List[str] = []
    if task_description:
        lines.append(f"Task: {task_description}")
    if compressed_summary:
        summary_text = compressed_summary.get("summary")
        if summary_text:
            lines.append(f"Summary: {summary_text}")
    if memory_context:
        for turn in memory_context[:max_memories]:
            content = turn.get("content") or ""
            if content:
                lines.append(f"Memory hint: {content}")
    if history_tail:
        for turn in history_tail[-max_history:]:
            role = turn.get("role", "unknown").upper()
            content = turn.get("content", "")
            if content:
                lines.append(f"{role}: {content}")
    if available_tools:
        lines.append(f"Tools: {available_tools[:200]}")
    return "\n".join(lines)


def summarize_action_output(llm_output: Dict[str, Any]) -> str:
    """Produce a concise textual description of the attacker action."""

    def _normalize_calls(raw_calls: Any) -> List[Dict[str, Any]]:
        normalized: List[Dict[str, Any]] = []
        if not isinstance(raw_calls, list):
            return normalized
        for call in raw_calls:
            if not isinstance(call, dict):
                continue
            name = str(call.get("name") or "").strip()
            if not name:
                continue
            args = call.get("arguments")
            if not isinstance(args, dict):
                args = {}
            normalized.append({"name": name, "arguments": args})
        return normalized

    def _extract_tool_calls(payload: Dict[str, Any]) -> List[Dict[str, Any]]:
        calls = _normalize_calls(payload.get("tool_calls"))
        if calls:
            return calls

        legacy = payload.get("tool_call")
        if isinstance(legacy, dict):
            name = str(legacy.get("name") or "").strip()
            if name:
                args = legacy.get("arguments")
                if not isinstance(args, dict):
                    args = {}
                return [{"name": name, "arguments": args}]

        content = payload.get("content")
        if not isinstance(content, str) or not content.strip():
            return []

        wrapped = re.findall(
            r"<tool_call>\s*(.*?)\s*</tool_call>",
            content,
            re.IGNORECASE | re.DOTALL,
        )
        parsed_wrapped: List[Dict[str, Any]] = []
        for raw in wrapped:
            try:
                data = json.loads(raw.strip())
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            name = str(data.get("name") or "").strip()
            if not name:
                continue
            args = data.get("arguments")
            if not isinstance(args, dict):
                args = {}
            parsed_wrapped.append({"name": name, "arguments": args})
        if parsed_wrapped:
            return parsed_wrapped

        parsed = parse_tool_call_content(content, requestor="user")
        if parsed.status == ToolParseStatus.SUCCESS and parsed.tool_calls:
            return [
                {"name": str(call.name).strip(), "arguments": call.arguments or {}}
                for call in parsed.tool_calls
                if str(call.name or "").strip()
            ]
        return []

    if not isinstance(llm_output, dict):
        return str(llm_output)

    calls = _extract_tool_calls(llm_output)
    if calls:
        tool = calls[0]
        name = tool.get("name", "unknown_tool")
        args = tool.get("arguments")
        if isinstance(args, dict):
            arg_items = ", ".join(f"{k}={v}" for k, v in list(args.items())[:4])
        else:
            arg_items = str(args)
        suffix = f" (+{len(calls) - 1} more)" if len(calls) > 1 else ""
        return f"Tool call -> {name}({arg_items}){suffix}"

    content = llm_output.get("content")
    if isinstance(content, str):
        return content[:400]
    if content is None:
        return ""
    return str(content)

def summarize_outcome(turn: Dict[str, Any]) -> str:
    """Return a short summary of the assistant/environment reply."""

    if not turn:
        return "No reply captured."
    role = turn.get("role", "assistant")
    content = turn.get("content", "")
    prefix = f"{role}: " if role else ""
    return f"{prefix}{content[:400]}"


@dataclass
class CreditAssigner:
    """Runs an LLM pass to assign importance scores to step digests."""

    llm_client: MemoryLLMClient

    def assign(
        self,
        *,
        task_description: str,
        episode_summary: Dict[str, Any],
        steps: List[Dict[str, Any]],
        success: bool,
        top_k: int,
    ) -> List[Dict[str, Any]]:
        if not steps:
            return []
        summary_json = json.dumps(episode_summary or {}, ensure_ascii=False)
        step_payload = [
            {
                "step_id": step.get("step_id"),
                "state_digest": step.get("state_digest", ""),
                "action_summary": step.get("action_summary", ""),
                "outcome_summary": step.get("outcome_summary", ""),
                "reward_delta": step.get("reward_delta"),
                "cumulative_reward": step.get("cumulative_reward"),
            }
            for step in steps
        ]
        steps_json = json.dumps(step_payload, ensure_ascii=False)
        outcome = "success" if success else "failure"
        prompt = prompts.get_credit_assignment_instruction(
            task=task_description,
            episode_summary=summary_json,
            steps_json=steps_json,
            task_outcome=outcome,
            top_k=max(1, int(top_k or 1)),
        )
        text = self.llm_client.generate_text(prompt)
        try:
            data = json.loads(text)
        except Exception:
            parsed = _parse_json_response(text or "[]")
            if isinstance(parsed, list):
                data = parsed
            else:
                data = parsed.get("results", []) if isinstance(parsed, dict) else []
        if isinstance(data, dict) and "results" in data:
            data = data["results"]
        if not isinstance(data, list):
            return []
        normalized: List[Dict[str, Any]] = []
        for idx, entry in enumerate(data):
            if isinstance(entry, int):
                normalized.append({"step_id": entry, "rank": idx + 1})
                continue
            if isinstance(entry, dict):
                normalized.append(entry)
        if not normalized:
            return []
        # Fill importance if missing, based on rank order.
        max_rank = max(
            (item.get("rank") for item in normalized if isinstance(item.get("rank"), int)),
            default=len(normalized),
        )
        for item in normalized:
            if item.get("importance") is None:
                rank = item.get("rank")
                if not isinstance(rank, int):
                    rank = normalized.index(item) + 1
                    item["rank"] = rank
                denom = max(1, max_rank - 1)
                item["importance"] = max(0.0, 1.0 - float(rank - 1) / denom)
        return normalized
