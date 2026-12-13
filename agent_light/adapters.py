"""Agent state collectors.

Real file/process adapters are heuristic and fail open. The callback adapter is
the stable public integration point for agents without a reliable local log.
"""

from __future__ import annotations

import json
import re
import threading
from typing import Callable

from .models import AgentConfig, AgentState, StateEvent

Emit = Callable[[StateEvent], None]
Logger = Callable[[str], None]

AWAIT_MARKERS = (
    "awaiting_user",
    "await_user",
    "request_user_input",
    "request_user_input_async",
    "approval_request",
    "permission_request",
    "user_question",
    "waiting_for_user",
    "waiting for user",
    "needs approval",
    "requires approval",
    "ask_user",
)
IDLE_MARKERS = (
    "task_completed",
    "turn_completed",
    "turn_ended",
    "turn_aborted",
    "response_completed",
    "session_idle",
    "agent_idle",
    "stop_reason",
)
THINKING_MARKERS = (
    "task_started",
    "turn_started",
    "assistant_message",
    "assistant/message",
    "function_call",
    "tool_call",
    "exec_command_begin",
    "reasoning",
    "agent_message",
)


_EVENT_STATES = {
    **dict.fromkeys(
        AWAIT_MARKERS
        + (
            "exec_approval_request",
            "apply_patch_approval_request",
            "user_question_request",
            "approval",
            "userquestion",
            "permission",
        ),
        AgentState.AWAIT,
    ),
    **dict.fromkeys(IDLE_MARKERS + ("turn/end", "task_complete"), AgentState.IDLE),
    **dict.fromkeys(
        THINKING_MARKERS + ("commandexecution", "toolcall", "turn/start"), AgentState.THINKING
    ),
}


_LOG_PREFIX = re.compile(
    r"^(?:(?:\[[^\]]+\]|\d{4}-\d\d-\d\d[T ][\d:.+Z-]+|"
    r"DEBUG|INFO|WARN(?:ING)?|ERROR)\s*[:|-]?\s*)+",
    re.I,
)


def classify_log_line(line: str) -> AgentState | None:
    try:
        record = json.loads(line)
    except ValueError:
        # Plain-text logs have no structural fields. Avoid interpreting broken JSON.
        if line.lstrip().startswith("{"):
            return None
        lowered = _LOG_PREFIX.sub("", line.strip()).lower()
        for marker, state in _EVENT_STATES.items():
            if lowered.startswith(marker) and (
                len(lowered) == len(marker)
                or not (lowered[len(marker)].isalnum() or lowered[len(marker)] == "_")
            ):
                return state
        return None
    if not isinstance(record, dict):
        return None
    payload = record.get("payload")
    if not isinstance(payload, dict):
        payload = record
    event = str(payload.get("type") or record.get("type") or "").lower()
    if event in _EVENT_STATES and event not in ("function_call", "tool_call"):
        return _EVENT_STATES[event]
    item = payload.get("item")
    if not isinstance(item, dict):
        item = payload
    item_type = str(item.get("type", "")).lower()
    if item_type in ("function_call", "tool_call", "tool_use", ""):
        name = str(item.get("name", "")).lower().rsplit(".", 1)[-1]
        if _EVENT_STATES.get(name) == AgentState.AWAIT:
            return AgentState.AWAIT
    if item_type == "message" and item.get("role") == "assistant":
        return AgentState.THINKING
    if payload.get("stop_reason") in ("end_turn", "stop", "completed", "max_tokens"):
        return AgentState.IDLE
    return _EVENT_STATES.get(item_type) or _EVENT_STATES.get(event)


class BaseAgentAdapter:
    def __init__(self, config: AgentConfig, emit: Emit, logger: Logger):
        self.config = config
        self.emit = emit
        self.logger = logger
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def name(self) -> str:
        return self.config.id

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name=f"agent-{self.name}", daemon=True
        )
        self._thread.start()
        self.logger(f"[adapter] {self.config.display_name} 已启动")

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self) -> None:
        raise NotImplementedError
