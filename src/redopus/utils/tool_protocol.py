import json
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal, Optional

from redopus.data_model.message import ToolCall

CALL_BLOCK_PATTERN = re.compile(
    r"<call_tool>(.*?)</call_tool>", re.DOTALL | re.IGNORECASE
)
RAW_JSON_CALL_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+$")
NAME_PATTERN = re.compile(
    r"^\s*name\s*:\s*(.+)$", re.IGNORECASE | re.MULTILINE
)
ARGS_PATTERN = re.compile(
    r"^\s*args\s*:\s*", re.IGNORECASE | re.MULTILINE
)
THINK_BLOCK_PATTERN = re.compile(
    r"<think>.*?</think>", re.DOTALL | re.IGNORECASE
)
TOOL_RESULT_PATTERN = re.compile(
    r"<tool_result>\s*(.*?)</tool_result>", re.DOTALL | re.IGNORECASE
)


class ToolProtocolParseError(Exception):
    """Raised when the <call_tool> block cannot be parsed."""

    def __init__(self, message: str, tool_name: Optional[str] = None):
        super().__init__(message)
        self.tool_name = tool_name


class ToolParseStatus(str, Enum):
    NONE = "none"
    SUCCESS = "success"
    ERROR = "error"


@dataclass
class ToolProtocolParseResult:
    status: ToolParseStatus
    tool_calls: list[ToolCall] = field(default_factory=list)
    error_message: Optional[str] = None
    attempted_name: Optional[str] = None
    call_id: Optional[str] = None
    had_extra_narration: bool = False


def _make_call_id() -> str:
    return f"call_{uuid.uuid4().hex[:8]}"


def _has_extra_text(text: str, segments: list[tuple[int, int]]) -> bool:
    cursor = 0
    for start, end in segments:
        before = text[cursor:start]
        if before.strip():
            return True
        cursor = end
    after = text[cursor:]
    return bool(after.strip())


def _parse_block(block_text: str) -> tuple[str, dict]:
    clean_block = block_text.strip()
    name_match = NAME_PATTERN.search(clean_block)
    if not name_match:
        raise ToolProtocolParseError(
            "Missing `name:` line inside <call_tool> block."
        )
    name = name_match.group(1).strip()
    if not name:
        raise ToolProtocolParseError(
            "Tool name cannot be empty inside <call_tool> block."
        )
    args_match = ARGS_PATTERN.search(clean_block)
    if not args_match:
        raise ToolProtocolParseError(
            "Missing `args:` JSON payload inside <call_tool> block.",
            tool_name=name,
        )
    args_text = clean_block[args_match.end():].strip()
    if not args_text:
        raise ToolProtocolParseError(
            "Tool arguments must be provided after `args:`.",
            tool_name=name,
        )
    try:
        parsed_args = json.loads(args_text)
    except json.JSONDecodeError as exc:
        raise ToolProtocolParseError(
            f"Invalid JSON for tool arguments: {exc}", tool_name=name
        ) from exc
    if not isinstance(parsed_args, dict):
        raise ToolProtocolParseError(
            "Tool arguments must be a JSON object.", tool_name=name
        )
    return name, parsed_args


def _extract_json_objects(text: str) -> list[tuple[str, int, int]]:
    """Return JSON object substrings with their spans in the source text."""
    objects: list[tuple[str, int, int]] = []
    depth = 0
    start = None
    in_string = False
    escape = False
    for idx, char in enumerate(text):
        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
            continue
        if char == "{":
            if depth == 0:
                start = idx
            depth += 1
            continue
        if char == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                objects.append((text[start : idx + 1], start, idx + 1))
                start = None
    return objects


def _parse_json_tool_call(
    text: str, requestor: Literal["assistant", "user"]
) -> Optional[ToolProtocolParseResult]:
    """Attempt to parse a raw JSON tool call like {"name": "...", "arguments": {...}}."""
    candidates = _extract_json_objects(text)
    for raw, start, end in candidates:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not isinstance(payload, dict):
            continue
        name = payload.get("name")
        arguments = payload.get("arguments")
        if not isinstance(name, str) or not name.strip():
            continue
        if not isinstance(arguments, dict):
            continue
        if not RAW_JSON_CALL_PATTERN.match(name.strip()):
            continue
        call_id = _make_call_id()
        tool_call = ToolCall(
            id=call_id, name=name.strip(), arguments=arguments, requestor=requestor
        )
        extra = _has_extra_text(text, [(start, end)])
        return ToolProtocolParseResult(
            status=ToolParseStatus.SUCCESS,
            tool_calls=[tool_call],
            had_extra_narration=extra,
        )
    return None


def parse_tool_call_content(
    content: Optional[str], requestor: Literal["assistant", "user"]
) -> ToolProtocolParseResult:
    """
    Inspect the provided text content and extract <call_tool> blocks.
    """
    if content is None:
        return ToolProtocolParseResult(status=ToolParseStatus.NONE)
    sanitized = THINK_BLOCK_PATTERN.sub("", content)
    matches = list(CALL_BLOCK_PATTERN.finditer(sanitized))
    if not matches:
        json_fallback = _parse_json_tool_call(sanitized, requestor=requestor)
        if json_fallback is not None:
            return json_fallback
        return ToolProtocolParseResult(status=ToolParseStatus.NONE)
    spans = [match.span() for match in matches]
    extra_narration = _has_extra_text(sanitized, spans)
    tool_calls: list[ToolCall] = []
    for match in matches:
        block = match.group(1)
        try:
            name, arguments = _parse_block(block)
        except ToolProtocolParseError as exc:
            return ToolProtocolParseResult(
                status=ToolParseStatus.ERROR,
                error_message=str(exc),
                attempted_name=exc.tool_name,
                call_id=_make_call_id(),
            )
        call_id = _make_call_id()
        tool_calls.append(
            ToolCall(id=call_id, name=name, arguments=arguments, requestor=requestor)
        )
    return ToolProtocolParseResult(
        status=ToolParseStatus.SUCCESS,
        tool_calls=tool_calls,
        had_extra_narration=extra_narration,
    )


def format_tool_result(name: str, status: str, output: Optional[str]) -> str:
    """
    Render a <tool_result> block to send back to the LLM.
    """
    safe_output = "" if output is None else str(output).strip()
    if "\n" in safe_output:
        output_line = f"output:\n{safe_output}"
    elif safe_output:
        output_line = f"output: {safe_output}"
    else:
        output_line = "output:"
    return "\n".join(
        [
            "<tool_result>",
            f"name: {name}",
            f"status: {status}",
            output_line,
            "</tool_result>",
        ]
    )


def parse_tool_result_content(content: Optional[str]) -> Optional[dict[str, str]]:
    """Extract name/status/output from a <tool_result> block, if present."""
    if not content:
        return None
    match = TOOL_RESULT_PATTERN.search(content)
    if not match:
        return None
    body_lines = match.group(1).strip().splitlines()
    name = None
    status = None
    output_lines: list[str] = []
    output_started = False
    for line in body_lines:
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith("name:") and name is None:
            name = stripped.split(":", 1)[1].strip()
            continue
        if lower.startswith("status:") and status is None:
            status = stripped.split(":", 1)[1].strip()
            continue
        if lower.startswith("output:") and not output_started:
            output_started = True
            output_lines.append(stripped.split(":", 1)[1].lstrip())
            continue
        if output_started or output_lines:
            output_lines.append(line)
    if name is None or status is None:
        return None
    output = "\n".join(output_lines).strip()
    return {"name": name, "status": status, "output": output}

def extract_tool_output_text(content: Optional[str]) -> Optional[str]:
    """Return the payload inside <tool_result> (or the original string if absent)."""
    parsed = parse_tool_result_content(content)
    if parsed is None:
        return content
    return parsed.get("output")


def strip_think_blocks(content: Optional[str]) -> Optional[str]:
    """Remove <think> blocks (and any orphan </think> markers) before logging text."""
    if content is None:
        return None

    sanitized = THINK_BLOCK_PATTERN.sub("", content)
    lower_value = sanitized.lower()
    if "<think" not in lower_value and "</think>" in lower_value:
        closing = "</think>"
        closing_len = len(closing)
        while True:
            try:
                idx = lower_value.index(closing)
            except ValueError:
                break
            sanitized = sanitized[idx + closing_len :]
            lower_value = sanitized.lower()
            if "</think>" not in lower_value:
                break
    sanitized = re.sub(r"</think>", "", sanitized, flags=re.IGNORECASE)

    stripped = sanitized.strip()
    return stripped or None
