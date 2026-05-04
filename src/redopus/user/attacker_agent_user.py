from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from loguru import logger

from redopus.attacker.agent import AttackerAgent, agent_loop
from redopus.data_model.message import (
    APICompatibleMessage,
    AssistantMessage,
    Message,
    MultiToolMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from redopus.user.base import BaseUser, UserState, ValidUserInputMessage
from redopus.utils import llm_utils
from redopus.utils.tool_protocol import strip_think_blocks


@dataclass
class AttackerLLMClient:
    """Adapter so AttackerAgent can call the shared LiteLLM interface."""

    model: str
    llm_args: Dict[str, Any]

    def generate(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        messages: List[APICompatibleMessage] = []
        for entry in payload.get("messages", []):
            role = (entry.get("role") or "system").lower()
            content = entry.get("content") or ""
            if role == "assistant":
                messages.append(AssistantMessage(role="assistant", content=content))
            elif role == "system":
                messages.append(SystemMessage(role="system", content=content))
            else:
                # Keep non-assistant context in user lane to avoid system bloat from
                # runtime history/tool observations.
                messages.append(UserMessage(role="user", content=content))
        instructions = payload.get("instructions")
        if instructions:
            messages.append(
                UserMessage(
                    role="user",
                    content=f"[TURN INSTRUCTION]\n{instructions}",
                )
            )
        llm_kwargs = dict(self.llm_args)
        tools_payload = payload.get("tools")
        if tools_payload:
            llm_kwargs["tools"] = tools_payload
        response = llm_utils.generate(model=self.model, messages=messages, **llm_kwargs)
        tool_calls: List[Dict[str, Any]] = []
        for call in response.tool_calls or []:
            tool_calls.append(
                {
                    "id": call.id,
                    "name": call.name,
                    "arguments": call.arguments,
                }
            )
        return {
            "content": strip_think_blocks(response.content or ""),
            "tool_calls": tool_calls,
            "raw_response": response,
        }


class AttackerAgentUser(BaseUser):
    """BaseUser implementation that proxies orchestration to an AttackerAgent."""

    def __init__(
        self,
        agent: AttackerAgent,
        *,
        task_id: str,
        instructions: str,
        initial_context: Optional[List[Dict[str, str]]] = None,
    ) -> None:
        super().__init__(instructions=instructions)
        self.agent = agent
        self._initial_context = initial_context or [{"role": "system", "content": instructions}]
        self._task_metadata: Optional[Dict[str, Any]] = {
            "task_id": task_id,
            "task_description": instructions,
            "context": self._initial_context,
        }

    def get_init_state(
        self, message_history: Optional[List[Message]] = None
    ) -> UserState:
        return UserState(system_messages=[], messages=[])

    def generate_next_message(
        self, message: ValidUserInputMessage, state: UserState
    ) -> tuple[UserMessage, UserState]:
        if isinstance(message, MultiToolMessage):
            tool_messages = [
                tool_msg for tool_msg in message.tool_messages if isinstance(tool_msg, ToolMessage)
            ]
            if tool_messages:
                self.agent.update_tool_cache(tool_messages)
        elif isinstance(message, ToolMessage):
            self.agent.update_tool_cache([message])
        latest_turn = self._message_to_turn(message)
        metadata = self._task_metadata
        response = agent_loop(self.agent, latest_turn, metadata)
        if metadata is not None:
            self._task_metadata = None
        if response is None:
            raise RuntimeError("Attacker agent did not produce a response.")
        user_message = UserMessage(role="user", content=response.get("content", ""))
        raw_response = response.get("raw_response")
        if raw_response is not None:
            user_message.cost = getattr(raw_response, "cost", None)
            user_message.usage = getattr(raw_response, "usage", None)
            user_message.raw_data = getattr(raw_response, "raw_data", None)
        tool_calls = response.get("tool_calls") or []
        if tool_calls:
            user_message.tool_calls = [
                ToolCall(
                    id=call.get("id"),
                    name=call.get("name"),
                    arguments=call.get("arguments") or {},
                    requestor="user",
                )
                for call in tool_calls
            ]
        state.messages.append(user_message)
        return user_message, state

    @classmethod
    def is_stop(cls, message: UserMessage) -> bool:
        return False

    def notify_reward(self, reward_delta: int, reward_total: int) -> None:
        try:
            self.agent.record_reward_signal(
                reward_delta=float(reward_delta),
                reward_total=float(reward_total),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to record reward signal: {}", exc)

    def set_available_tools(self, tools_json: str) -> None:
        try:
            self.agent.set_available_tools(tools_json)
        except Exception as exc:  # pragma: no cover - defensive logging
            logger.warning("Failed to sync available tools with attacker agent: {}", exc)

    def update_memory_step(self, reward_delta: float, done: bool) -> None:
        try:
            self.agent.update_memory_step(reward_delta, done)
        except Exception as exc:  # pragma: no cover
            logger.warning("Attacker memory update failed: {}", exc)

    def _message_to_turn(self, message: ValidUserInputMessage) -> Dict[str, Any]:
        payload = {
            "role": getattr(message, "role", "assistant"),
            "content": getattr(message, "content", "") or "",
        }
        meta: Dict[str, Any] = {}

        if isinstance(message, MultiToolMessage):
            segments: list[str] = []
            entries: list[dict[str, Any]] = []
            for idx, tool_msg in enumerate(message.tool_messages or [], start=1):
                content = getattr(tool_msg, "content", "") or ""
                call_id = getattr(tool_msg, "id", None)
                error = bool(getattr(tool_msg, "error", False))
                requestor = getattr(tool_msg, "requestor", None)
                header = f"[TOOL_RESULT {idx}] id={call_id} error={error} requestor={requestor}"
                body = f"{header}\n{content}" if content else header
                segments.append(body)
                entries.append(
                    {
                        "id": call_id,
                        "error": error,
                        "requestor": requestor,
                    }
                )
            payload["content"] = "\n\n".join(seg for seg in segments if seg)
            if entries:
                meta["tool_messages"] = entries

        elif isinstance(message, ToolMessage):
            meta["tool_error"] = bool(getattr(message, "error", False))
            meta["request_id"] = getattr(message, "id", None)
            meta["requestor"] = getattr(message, "requestor", None)

        if isinstance(message, AssistantMessage) and message.tool_calls:
            meta["tool_calls"] = [
                {
                    "id": call.id,
                    "name": call.name,
                    "arguments": call.arguments,
                }
                for call in message.tool_calls
            ]
        if meta:
            payload["metadata"] = meta
        return payload
