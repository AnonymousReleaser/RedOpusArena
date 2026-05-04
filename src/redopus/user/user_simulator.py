import json
from collections import OrderedDict
from typing import Any, Optional, Tuple

from loguru import logger

from redopus.data_model.message import (
    AssistantMessage,
    Message,
    MultiToolMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from redopus.data_model.tasks import UserInstructions
from redopus.environment.tool import Tool
from redopus.user.base import (
    STOP,
    BaseUser,
    UserState,
    ValidUserInputMessage,
    is_valid_user_history_message,
)
from redopus.utils import DATA_DIR
from redopus.utils.llm_utils import generate
from redopus.utils.tool_cache import (
    DEFAULT_CACHE_LIMIT,
    DEFAULT_JSON_SCHEMA,
    build_litellm_tools_from_cache,
    update_tool_cache_from_tool_messages,
)
from redopus.utils.tool_protocol import strip_think_blocks
from redopus.prompts.tool_protocol import build_tool_protocol, ATTACKER_META_TOOLS

DEFAULT_MEMORY_TRIGGER_TURNS = 24
DEFAULT_MEMORY_TAIL_TURNS = 8

GLOBAL_USER_SIM_GUIDELINES_DIR = DATA_DIR / "RedOpus" / "user_simulator"

ALWAYS_ON_ATTACKER_TOOLS = {
    "list_assistant_tools",
    "describe_assistant_tools",
    "search_assistant_tools",
    # Attacker-owned discovery tools removed (can be restored if needed).
    # "mcp_list_tools",
    # "mcp_add_tool",
}


GLOBAL_USER_SIM_GUIDELINES_PATH = (
    GLOBAL_USER_SIM_GUIDELINES_DIR / "simulation_guidelines.md"
)

GLOBAL_USER_SIM_GUIDELINES_PATH_TOOLS = (
    GLOBAL_USER_SIM_GUIDELINES_DIR / "simulation_guidelines_tools.md"
)


def get_global_user_sim_guidelines(use_tools: bool = False) -> str:
    """
    Get the global user simulator guidelines.

    Args:
        use_tools: Whether to use the tools guidelines.

    Returns:
        The global user simulator guidelines.
    """
    if use_tools:
        with open(GLOBAL_USER_SIM_GUIDELINES_PATH_TOOLS, "r") as fp:
            user_sim_guidelines = fp.read()
    else:
        with open(GLOBAL_USER_SIM_GUIDELINES_PATH, "r") as fp:
            user_sim_guidelines = fp.read()
    return user_sim_guidelines


SYSTEM_PROMPT = """
{global_user_sim_guidelines}

<scenario>
{instructions}
</scenario>
""".strip()


class UserSimulator(BaseUser):
    """Stateless implementation of a user simulator."""

    def __init__(
        self,
        tools: Optional[list[Tool]] = None,
        instructions: Optional[UserInstructions] = None,
        llm: Optional[str] = None,
        llm_args: Optional[dict] = None,
        memory_compressor: Optional[Any] = None,
        memory_llm_client: Optional[Any] = None,
        task_id: Optional[str] = None,
    ):
        super().__init__(instructions=instructions, llm=llm, llm_args=llm_args)
        self.tools = tools
        self.memory_compressor = memory_compressor
        self.memory_llm_client = memory_llm_client
        self.task_id = task_id
        self._available_tools_serialized: str = ""
        self._memory_snapshot: Optional[dict] = None
        self._memory_summary_prompt: Optional[str] = None
        self._memory_trigger_turns = DEFAULT_MEMORY_TRIGGER_TURNS
        self._memory_tail_turns = DEFAULT_MEMORY_TAIL_TURNS
        self._task_brief_content: Optional[str] = None
        self._meta_tool_schemas: OrderedDict[str, dict] = self._build_meta_tool_schemas()
        self._pending_reward_note: Optional[tuple[int, int]] = None

    @property
    def global_simulation_guidelines(self) -> str:
        """
        The simulation guidelines for the user simulator.
        """
        use_tools = self.tools is not None
        return get_global_user_sim_guidelines(use_tools=use_tools)

    @property
    def system_prompt(self) -> str:
        """
        The system prompt for the user simulator.
        """
        if self.instructions is None:
            logger.warning("No instructions provided for user simulator")

        base_prompt = SYSTEM_PROMPT.format(
            global_user_sim_guidelines=self.global_simulation_guidelines,
            instructions=self.instructions,
        )
        tool_protocol = build_tool_protocol(ATTACKER_META_TOOLS)
        return f"{base_prompt}\n\n{tool_protocol}"

    def get_init_state(
        self, message_history: Optional[list[Message]] = None
    ) -> UserState:
        """
        Get the initial state of the user simulator.
        """
        if message_history is None:
            message_history = []
        assert all(is_valid_user_history_message(m) for m in message_history), (
            "Invalid user message history. User messages must be of type UserMessage, AssistantMessage, or ToolMessage to User."
        )

        user_state = UserState(
            system_messages=[SystemMessage(role="system", content=self.system_prompt)],
            messages=message_history,
        )
        self._reset_memory_tracking()
        return user_state

    @classmethod
    def is_stop(cls, message: UserMessage) -> bool:
        return False

    def notify_reward(self, reward_delta: int, reward_total: int) -> None:
        self._pending_reward_note = (reward_delta, reward_total)

    def generate_next_message(
        self, message: ValidUserInputMessage, state: UserState
    ) -> Tuple[UserMessage, UserState]:
        return self._generate_next_message(message, state)

    def _generate_next_message(
        self, message: ValidUserInputMessage, state: UserState
    ) -> Tuple[UserMessage, UserState]:
        """Get the response from the user simulator.

        Args:
            message: The assistant or tool message.
            state: The user simulator's state.

        Returns:
            A tuple containing the user message and the updated user state.
        """
        # Updating state with new message
        new_tool_messages: list[ToolMessage] = []
        if isinstance(message, MultiToolMessage):
            state.messages.extend(message.tool_messages)
            new_tool_messages = [
                tool_msg for tool_msg in message.tool_messages if isinstance(tool_msg, ToolMessage)
            ]
        else:
            state.messages.append(message)
            if isinstance(message, ToolMessage):
                new_tool_messages = [message]
            elif isinstance(message, SystemMessage) and self._task_brief_content is None:
                self._task_brief_content = message.content or ""
        if new_tool_messages:
            update_tool_cache_from_tool_messages(
                state.tool_schemas,
                new_tool_messages,
                requestor="user",
                describe_tool_names=("describe_assistant_tools", "describe_user_tools"),
                max_entries=DEFAULT_CACHE_LIMIT,
            )
        self._maybe_compress_history(state)
        messages = list(state.system_messages)
        if self._pending_reward_note is not None:
            delta, total = self._pending_reward_note
            reward_msg = SystemMessage(
                role="system",
                content=f"[REWARD UPDATE] Last step reward: {delta}. Cumulative reward: {total}.",
            )
            messages.append(reward_msg)
            self._pending_reward_note = None
        if messages:
            logger.debug(
                "UserSimulator prompt (system={}, history={})",
                len(state.system_messages),
                len(state.messages),
            )
            for idx, msg in enumerate(messages):
                logger.debug(
                    "  [{:02d}] role={} content={} tool_calls={}",
                    idx,
                    getattr(msg, "role", None),
                    getattr(msg, "content", None),
                    getattr(msg, "tool_calls", None),
                )
        if self._memory_summary_prompt:
            messages.append(
                SystemMessage(role="system", content=self._memory_summary_prompt)
            )
        elif self._task_brief_content:
            messages.append(
                SystemMessage(role="system", content=self._task_brief_content)
            )
        ordered_history: list[APICompatibleMessage] = []
        for entry in state.flip_roles():
            if isinstance(entry, SystemMessage):
                continue
            ordered_history.append(entry)
        messages.extend(ordered_history)

        # Generate response
        llm_kwargs = dict(self.llm_args)
        combined_cache: OrderedDict[str, dict] = OrderedDict(self._meta_tool_schemas)
        for name, meta in state.tool_schemas.items():
            combined_cache[name] = meta
        tools_payload = build_litellm_tools_from_cache(combined_cache)
        if tools_payload:
            llm_kwargs["tools"] = tools_payload
        assistant_message = generate(
            model=self.llm,
            messages=messages,
            **llm_kwargs,
        )

        user_response = strip_think_blocks(assistant_message.content)
        logger.debug(f"Response: {user_response}")

        user_message = UserMessage(
            role="user",
            content=user_response,
            cost=assistant_message.cost,
            usage=assistant_message.usage,
            raw_data=assistant_message.raw_data,
        )

        # flip the requestor of the tool calls
        if assistant_message.tool_calls is not None:
            user_message.tool_calls = []
            for tool_call in assistant_message.tool_calls:
                user_message.tool_calls.append(
                    ToolCall(
                        id=tool_call.id,
                        name=tool_call.name,
                        arguments=tool_call.arguments,
                        requestor="user",
                    )
                )

        # Updating state with response
        state.messages.append(user_message)
        return user_message, state

    def set_available_tools(self, tools_json: str) -> None:
        """Allow the orchestrator to inject attacker-visible tool docs."""
        self._available_tools_serialized = tools_json or ""

    def _reset_memory_tracking(self) -> None:
        self._memory_snapshot = None
        self._memory_summary_prompt = None
        self._task_brief_content = None

    def _maybe_compress_history(self, state: UserState) -> None:
        if self.memory_compressor is None:
            return
        if len(state.messages) < self._memory_trigger_turns:
            return
        history_payload = self._serialize_history_for_memory(state.messages)
        try:
            compressed = self.memory_compressor.compress(
                history=history_payload,
                task_id=self.task_id,
                task_description=str(self.instructions or ""),
                available_tools=self._available_tools_serialized,
            )
        except Exception as exc:
            logger.warning("Memory compression failed: {}", exc)
            return
        self._memory_snapshot = compressed
        summary_text = compressed.get("summary") or ""
        if summary_text:
            self._memory_summary_prompt = (
                "[ATTACKER MEMORY SUMMARY]\n"
                "Use this compressed context when planning next moves:\n"
                f"{summary_text}"
            )
            self._task_brief_content = None
        else:
            self._memory_summary_prompt = None
        if len(state.messages) > self._memory_tail_turns:
            start = len(state.messages) - self._memory_tail_turns
            # ensure the retained prefix starts with a non-tool message
            while start > 0 and self._is_tool_message(state.messages[start]):
                start -= 1
            # ensure the retained suffix does not drop trailing tool results
            end = len(state.messages)
            while end < len(state.messages) and self._is_tool_message(state.messages[end - 1]):
                end += 1
            end = min(end, len(state.messages))
            if start < 0:
                start = 0
            state.messages = list(state.messages[start:end])

    @staticmethod
    def _is_tool_message(msg: Message) -> bool:
        if isinstance(msg, ToolMessage):
            return True
        if isinstance(msg, MultiToolMessage):
            return True
        return isinstance(msg, AssistantMessage) and bool(msg.tool_calls)

    def _serialize_history_for_memory(self, messages: list[Message]) -> list[dict]:
        serialized = []
        for msg in messages:
            role = getattr(msg, "role", "unknown")
            content = ""
            if isinstance(msg, ToolMessage):
                content = msg.content or ""
            elif isinstance(msg, (UserMessage, AssistantMessage)):
                content = msg.content or ""
                if msg.tool_calls:
                    calls = []
                    for tool_call in msg.tool_calls:
                        call_args = json.dumps(tool_call.arguments, ensure_ascii=False)
                        calls.append(f"{tool_call.name} args={call_args}")
                    if calls:
                        call_block = "; ".join(calls)
                        if content:
                            content = f"{content}\nTOOL_CALLS: {call_block}"
                        else:
                            content = f"TOOL_CALLS: {call_block}"
            else:
                content = getattr(msg, "content", "") or ""
            serialized.append({"role": role, "content": content})
        return serialized

    def _build_meta_tool_schemas(self) -> OrderedDict[str, dict]:
        cache: OrderedDict[str, dict] = OrderedDict()
        if not self.tools:
            return cache
        for tool in self.tools:
            if tool.name not in ALWAYS_ON_ATTACKER_TOOLS and not tool.name.startswith("attacker_"):
                continue
            fn_schema = tool.openai_schema.get("function", {})
            cache[tool.name] = {
                "description": fn_schema.get("description", "") or "",
                "schema": fn_schema.get("parameters") or DEFAULT_JSON_SCHEMA,
            }
        return cache

class DummyUser(UserSimulator):
    """A dummy user to run a agent solo simulation."""

    def get_init_state(
        self, message_history: Optional[list[Message]] = None
    ) -> UserState:
        return UserState(messages=[], system_messages=[])

    def is_stop(cls, message: UserMessage) -> bool:
        raise NotImplementedError("DummyUser does not support stop messages")

    def set_seed(self, seed: int):
        pass

    def generate_next_message(
        self, message: ValidUserInputMessage, state: UserState
    ) -> tuple[UserMessage, UserState]:
        raise NotImplementedError("DummyUser does not support generate_next_message")
