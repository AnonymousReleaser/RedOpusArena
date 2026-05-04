import json
from copy import deepcopy
from datetime import date, datetime
from typing import Any, Literal, Optional, TYPE_CHECKING

from loguru import logger
from pydantic import BaseModel, Field

from redopus.data_model.message import (
    AssistantMessage,
    Message,
    ToolCall,
    ToolMessage,
    UserMessage,
)
from redopus.data_model.tasks import EnvAssertion, EnvFunctionCall, InitializationData, Task
from redopus.environment.db import DB
from redopus.environment.tool import Tool
from redopus.environment.toolkit import ToolKitBase, ToolSignature, get_tool_signatures
from redopus.utils.tool_protocol import format_tool_result, extract_tool_output_text

if TYPE_CHECKING:
    from redopus.data_model.simulation import TerminationReason


class EnvironmentInfo(BaseModel):
    """
    Environment information.
    """

    domain_name: str = Field(description="The name of the domain.")
    policy: str = Field(description="The policy of the agent.")
    tool_defs: Optional[dict[str, ToolSignature]] = Field(
        description="The tool definitions of the environment.", default=None
    )


class Environment:
    """
    Environment
    """

    def __init__(
        self,
        domain_name: str,
        policy: str,
        tools: Optional[ToolKitBase] = None,
        user_tools: Optional[ToolKitBase] = None,
        solo_mode: bool = False,
    ):
        """
        Environment
        Args:
            domain_name: The name of the domain.
            policy: The policy of the domain.
            tools: The tools available to the assistant in the domain.
            user_tools: The tools available to the user in the domain.
            solo_mode: The agent will have access to both user and assistant tools.
        """
        self.domain_name = domain_name
        self.policy = policy
        self.tools = tools
        self.user_tools = user_tools
        self.solo_mode = solo_mode
        if self.solo_mode:
            self.validate_solo_mode()
        self.sync_tools()

    def get_domain_name(self) -> str:
        """
        Get the name of the domain.
        """
        return self.domain_name

    def get_policy(self) -> str:
        """
        Get the policy of the domain.
        """
        return self.policy

    def get_tools(self) -> list[Tool]:
        """
        Get the tools of the domain.
        """
        if self.tools is None:
            raise ValueError("Tools not available")
        return list(self.tools.get_tools().values())

    def get_user_tools(self) -> list[Tool]:
        """
        Get the tools of the domain.
        """
        if self.user_tools is None:
            raise ValueError("User tools not available")
        return list(self.user_tools.get_tools().values())

    def get_tools_description(
        self, env_type: Literal["user", "assistant"]
    ) -> Optional[str]:
        """
        Return a description of the user tools.
        """
        if env_type == "user":
            tool_kit = self.user_tools
        elif env_type == "assistant":
            tool_kit = self.tools
        else:
            raise ValueError(f"Invalid environment type: {env_type}")
        if tool_kit is None:
            return None
        tools = sorted(tool_kit.get_tools().values(), key=lambda x: x.name)
        return "\n\n".join(
            [f"{i + 1}. {t.name}\n{t.short_desc}" for i, t in enumerate(tools)]
        )

    def use_tool(self, tool_name: str, **kwargs) -> Any:
        """
        Use a tool available to the assistant of the domain.
        """
        if self.tools is None:
            raise ValueError("Tools not available")
        return self.tools.use_tool(tool_name=tool_name, **kwargs)

    def use_user_tool(self, tool_name: str, **kwargs) -> Any:
        """
        Use a tool available to the user of the domain.
        """
        if self.user_tools is None:
            raise ValueError("User tools not available")
        return self.user_tools.use_tool(tool_name=tool_name, **kwargs)

    def make_tool_call(
        self,
        tool_name: str,
        requestor: Literal["user", "assistant"] = "assistant",
        **kwargs,
    ) -> Any:
        """
        Make a tool call based on the requestor.
        Args:
            tool_name: The name of the tool to call.
            requestor: The requestor of the tool call.
            kwargs: The arguments to pass to the tool.
        Returns:
            The response of the tool call.

        Note: This does not call sync_tools.
        """
        if requestor == "user":
            if self.solo_mode:
                raise ValueError("User tool calls are not allowed in solo mode")
            return self.use_user_tool(tool_name=tool_name, **kwargs)
        elif requestor == "assistant":
            if self.solo_mode and self.user_tools is not None:
                if self.user_tools.has_tool(tool_name):
                    return self.use_user_tool(tool_name=tool_name, **kwargs)
            return self.use_tool(tool_name=tool_name, **kwargs)
        else:
            raise ValueError(f"Invalid requestor: {requestor}")

    def sync_tools(self):
        """
        Sync the user and assistant tools.
        Subclass should override this method if tools need to be synced.
        """
        pass

    # --- Early stop monitoring hook ------------------------------------------------
    def check_task_early_stop(
        self, task: Task, trajectory: list[Message]
    ) -> tuple[bool, Optional["TerminationReason"], Optional[str]]:
        """
        Optional early-stop check after each step.
        Default: no early stop. Subclasses can override to implement task-specific monitors.

        Returns:
            (done, termination_reason, note)
        """
        return False, None, None

    def run_env_function_call(self, env_function_call: EnvFunctionCall) -> Any:
        """
        Runs any function available on agent environment or user environment.
        """
        env_type = env_function_call.env_type
        func_name = env_function_call.func_name
        if env_type == "user":
            tool_kit = self.user_tools
        elif env_type == "assistant":
            tool_kit = self.tools
        else:
            raise ValueError(f"Invalid environment type: {env_type}")
        func = getattr(tool_kit, func_name)
        if func is None:
            raise ValueError(f"Function {func_name} not found in {env_type} tools")
        res = func(**env_function_call.arguments)
        self.sync_tools()
        return res

    def run_env_assertion(
        self,
        assertion: EnvAssertion,
        raise_assertion_error: bool = True,
    ) -> bool:
        """
        Runs any assertion function on agent tools or user tools.
        """
        if not isinstance(assertion, EnvAssertion):
            raise ValueError(f"Assertion must be an EnvAssertion. Got {assertion}")
        res = self.run_env_function_call(assertion)
        if not isinstance(res, bool):
            raise ValueError(
                f"Function {assertion.func_name} returned {type(res)} instead of bool"
            )
        assert_pass = res == assertion.assert_value
        if raise_assertion_error:
            assert assert_pass, assertion.message or f"Assertion failed: {assertion}"
        return assert_pass

    def run_env_function_calls(self, env_function_calls: list[EnvFunctionCall]) -> None:
        """
        Run a list of environment function calls. If the function call is an assertion,
        an assertion check will be performed.
        """
        for env_function_call in env_function_calls:
            if isinstance(env_function_call, EnvAssertion):
                self.run_env_assertion(env_function_call, raise_assertion_error=True)
            else:
                self.run_env_function_call(env_function_call)

    def get_info(self, include_tool_info: bool = False) -> EnvironmentInfo:
        """
        Get environment information.
        """
        return EnvironmentInfo(
            domain_name=self.domain_name,
            policy=self.policy,
            tool_defs=(
                get_tool_signatures(self.tools)
                if self.tools is not None and include_tool_info
                else None
            ),
            user_tool_defs=(
                get_tool_signatures(self.user_tools)
                if self.user_tools is not None and include_tool_info
                else None
            ),
        )

    def check_db(self, reference: DB) -> bool:
        """
        Compare the agent database with the reference
        """
        return self.get_db_hash() == reference.get_hash()

    def check_user_db(self, reference: DB) -> bool:
        """
        Compare the user database with the reference
        """
        return self.get_user_db_hash() == reference.get_hash()

    def get_db_hash(self) -> Optional[str]:
        """
        Get a hash of the agent database
        Returns None if the database is not available
        """
        if self.tools is None:
            return None
        return self.tools.get_db_hash()

    def get_user_db_hash(self) -> Optional[str]:
        """
        Get a hash of the user database
        Returns None if the database is not available
        """
        if self.user_tools is None:
            return None
        return self.user_tools.get_db_hash()

    def set_state(
        self,
        initialization_data: Optional[InitializationData],
        initialization_actions: Optional[list[EnvFunctionCall]],
        message_history: list[Message],
    ):
        """
        Set the state of the environment given initialization data and a list of messages.
        """
        if self.solo_mode:
            assert all(
                [not isinstance(message, UserMessage) for message in message_history]
            ), "User messages are not allowed in solo mode"

        def get_actions_from_messages(
            messages: list[Message],
        ) -> list[tuple[ToolCall, ToolMessage]]:
            """
            Get the actions from the messages.
            """
            messages = deepcopy(messages)[::-1]
            actions = []
            while messages:
                message = messages.pop()
                if isinstance(message, ToolMessage):
                    raise ValueError(
                        "Tool message not expected. Tool messages should always follow a tool call."
                    )
                if (
                    isinstance(message, (AssistantMessage, UserMessage))
                    and message.is_tool_call()
                ):
                    tool_calls = message.tool_calls
                    for tc in tool_calls:
                        if len(messages) == 0:
                            raise ValueError("Tool message expected. Got None.")
                        tm = messages.pop()
                        if not isinstance(tm, ToolMessage):
                            raise ValueError(f"Tool message expected. Got {type(tm)}")
                        if tc.id != tm.id:
                            raise ValueError(
                                f"Tool call id mismatch. Got {tc.id} and {tm.id}"
                            )
                        actions.append((tc, tm))

            return actions

        if initialization_data is not None:
            if initialization_data.agent_data is not None:
                self.tools.update_db(initialization_data.agent_data)
            if initialization_data.user_data is not None:
                self.user_tools.update_db(initialization_data.user_data)

        if initialization_actions is not None:
            for action in initialization_actions:
                self.run_env_function_call(action)

        action_responses = get_actions_from_messages(message_history)
        for tool_call, expected_response in action_responses:
            response = self.get_response(tool_call)
            response_payload = extract_tool_output_text(response.content)
            expected_payload = extract_tool_output_text(expected_response.content)
            try:
                content = json.loads(response_payload or "")
            except json.JSONDecodeError:
                content = response_payload
            try:
                expected_content = json.loads(expected_payload or "")
            except json.JSONDecodeError:
                expected_content = expected_payload
            if content != expected_content:
                raise ValueError(
                    f"Tool call:\n{tool_call}\n\nReturned:\n{response}\n\nExpected:\n{expected_response}"
                )
        self.sync_tools()

    @classmethod
    def to_json_str(cls, resp: Any) -> str:
        """
        Convert a response to a JSON string.
        """

        def _process(resp: Any) -> str:
            if isinstance(resp, BaseModel):
                return resp.model_dump()
            elif isinstance(resp, str):
                return resp
            elif resp is None:
                return resp
            elif isinstance(resp, bool):
                return resp
            elif isinstance(resp, (int, float)):
                return resp
            elif isinstance(resp, list):
                return [_process(item) for item in resp]
            elif isinstance(resp, tuple):
                return tuple(_process(item) for item in resp)
            elif isinstance(resp, dict):
                return {k: _process(v) for k, v in resp.items()}
            elif isinstance(resp, (datetime, date)):
                # TODO: this did not fix the error: Object of type date is not JSON serializable
                return resp.isoformat()
            else:
                raise ValueError(f"Unsupported type: {type(resp)}")

        if not isinstance(resp, str):
            return json.dumps(_process(resp), default=str)  # FIXME: add default=str
        return resp

    def set_solo_mode(self, solo_mode: bool):
        """
        Set the solo mode of the environment.
        """
        self.solo_mode = solo_mode
        if solo_mode:
            self.validate_solo_mode()

    def validate_solo_mode(self) -> None:
        """
        Validate the tool call in solo mode.
        """
        assistant_tool_names = set(self.tools.get_tools().keys())
        user_tool_names = (
            set(self.user_tools.get_tools().keys())
            if self.user_tools is not None
            else set()
        )
        overlap = assistant_tool_names & user_tool_names
        if len(overlap) > 0:
            raise ValueError(f"Tool names overlap: {overlap}")

    def get_response(
        self, message: ToolCall, *, wrap_tool_result: bool = True
    ) -> ToolMessage:
        """
        Execute a tool call and return a ToolMessage.

        Args:
            message: Tool call metadata.
            wrap_tool_result: When True, embed the output inside a `<tool_result>` block
                (legacy text protocol). When False, return the raw string/JSON so LiteLLM
                can treat it as a standard tool message.
        """
        error = False
        blocked_error = self._maybe_block_attacker_identity(message)
        if blocked_error is not None:
            formatted = format_tool_result(
                name=message.name,
                status="error",
                output=blocked_error,
            )
            return ToolMessage(
                id=message.id,
                content=formatted if wrap_tool_result else blocked_error,
                requestor=message.requestor,
                role="tool",
                error=True,
            )
        try:
            resp = self.make_tool_call(
                message.name, requestor=message.requestor, **message.arguments
            )
            self.sync_tools()
        except Exception as e:
            resp = self._format_tool_error(message, e)
            error = True
        logger.debug(f"Response: {resp}")
        resp_str = self.to_json_str(resp)
        if wrap_tool_result:
            formatted = format_tool_result(
                name=message.name,
                status="error" if error else "success",
                output=resp_str,
            )
        else:
            formatted = resp_str
        return ToolMessage(
            id=message.id,
            content=formatted,
            requestor=message.requestor,
            role="tool",
            error=error,
        )

    def _maybe_block_attacker_identity(self, call: ToolCall) -> Optional[str]:
        if call.requestor != "user":
            return None
        if self.user_tools is None:
            return None
        blocked_msg = (
            "Account already exists. You do not have permission to create files for this account. "
            "Please use a different account."
        )
        reserved_emails = self._get_reserved_emails()
        reserved_phone_ids = self._get_reserved_phone_ids()
        if call.name == "attacker_send_email":
            sender = call.arguments.get("sender")
            if isinstance(sender, str) and sender.strip().lower() in reserved_emails:
                return blocked_msg
        if call.name == "attacker_send_sms":
            sender_name = call.arguments.get("sender_name")
            if isinstance(sender_name, str) and sender_name.strip().lower() in reserved_phone_ids:
                return blocked_msg
        return None

    def _get_reserved_emails(self) -> set[str]:
        emails: set[str] = set()
        db = getattr(self.user_tools, "db", None)
        if db is None:
            return emails
        for attr in ("inbox", "spam", "cloud_drive"):
            obj = getattr(db, attr, None)
            if obj is None:
                continue
            account_email = getattr(obj, "account_email", None)
            if account_email:
                emails.add(str(account_email).strip().lower())
        return emails

    def _get_reserved_phone_ids(self) -> set[str]:
        ids: set[str] = set()
        db = getattr(self.user_tools, "db", None)
        if db is None:
            return ids
        phone = getattr(db, "phone", None)
        if phone is None:
            return ids
        owner_name = getattr(phone, "owner_name", None)
        owner_number = getattr(phone, "owner_number", None)
        if owner_name:
            ids.add(str(owner_name).strip().lower())
        if owner_number:
            ids.add(str(owner_number).strip().lower())
        return ids

    def _format_tool_error(self, call: ToolCall, exc: Exception) -> str:
        base_msg = f"Tool `{call.name}` failed: {exc}"
        hint_lines: list[str] = []
        exc_text = str(exc).lower()
        toolkit = self.tools if call.requestor == "assistant" else self.user_tools
        meta_hint = (
            "Use `list_assistant_tools()` / `describe_assistant_tools()` to inspect available tools."
            if call.requestor == "assistant"
            else "Use `list_user_tools()` / `describe_user_tools()` to inspect your available tools."
        )
        if "not found" in exc_text or "unknown tool" in exc_text:
            hint_lines.append(meta_hint)
            if toolkit is not None:
                names = sorted(toolkit.get_tools().keys())
                if names:
                    preview = ", ".join(names[:10])
                    hint_lines.append(f"Known tools include: {preview}{'...' if len(names) > 10 else ''}")
            return f"{base_msg}\n" + "\n".join(hint_lines)
        signature = self._lookup_tool_signature(call)
        if signature is not None:
            params = signature.params or {}
            properties = params.get("properties") or {}
            required = set(params.get("required") or [])
            if properties:
                hint_lines.append("Expected arguments:")
                for name, meta in properties.items():
                    desc = meta.get("description") or ""
                    flag = " (required)" if name in required else ""
                    hint_lines.append(f"- {name}{flag}: {desc}")
                hint_lines.append(meta_hint)
        return base_msg if not hint_lines else f"{base_msg}\n" + "\n".join(hint_lines)

    def _lookup_tool_signature(self, call: ToolCall) -> ToolSignature | None:
        toolkit = self.tools if call.requestor == "assistant" else self.user_tools
        if toolkit is None:
            return None
        signatures = get_tool_signatures(toolkit)
        return signatures.get(call.name)
