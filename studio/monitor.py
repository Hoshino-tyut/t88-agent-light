"""Local, bounded, per-file event reader for the standalone panel."""

from __future__ import annotations

import glob
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from agent_light.adapters import BaseAgentAdapter, classify_log_line
from agent_light.models import AgentState as State
from agent_light.models import StateEvent
from agent_light.processes import any_process_running

TAIL = 1024 * 1024
LIMIT = 128
ROLLOUT = re.compile(r"([0-9a-fA-F-]{36})$")


def clean_id(value):
    return value.strip() if isinstance(value, str) and len(value) <= 160 else ""


def file_session(path):
    match = ROLLOUT.search(path.stem)
    return match[1] if match else str(path)


@dataclass
class Cursor:
    inode: tuple
    offset: int = 0
    mark: tuple = ()
    session: str = ""
    skipping: bool = False
    signature: int | None = None
    turns: dict[str, tuple[str, bool]] = field(default_factory=dict)


def decode(agent, cursor, line, source, modified):
    try:
        obj = json.loads(line)
    except ValueError:
        obj = {}
    if not isinstance(obj, dict):
        return
    payload = obj.get("payload")
    body = payload if isinstance(payload, dict) else obj
    if obj.get("type") == "session_meta":
        cursor.session = clean_id(body.get("session_id") or body.get("id")) or cursor.session
        return
    sid = (
        clean_id(
            obj.get("session_id")
            or obj.get("sessionId")
            or body.get("session_id")
            or body.get("thread_id")
            or obj.get("thread_id")
        )
        or cursor.session
    )
    turn = clean_id(body.get("turn_id") or obj.get("turn_id"))
    if obj.get("isSidechain") or obj.get("isMeta"):
        return
    role = obj.get("type")
    message = obj.get("message")
    if (
        agent in ("claude_code", "qoderwork")
        and role in ("user", "assistant")
        and isinstance(message, dict)
    ):
        blocks = message.get("content")
        if not isinstance(blocks, list):
            blocks = []
        if role == "assistant" and message.get("stop_reason") in (
            "end_turn",
            "stop",
            "stop_sequence",
        ):
            state = State.IDLE
        elif role == "assistant" and any(
            isinstance(b, dict)
            and b.get("type") == "tool_use"
            and b.get("name") in ("AskUserQuestion", "ExitPlanMode", "ask_user_question")
            for b in blocks
        ):
            state = State.AWAIT
        else:
            state = State.THINKING
    else:
        state = classify_log_line(line)
    kind = body.get("type")
    if kind in ("custom_tool_call", "tool_use", "function_call", "tool_call"):
        name = str(body.get("name", "")).rsplit(".", 1)[-1].lower()
        state = (
            State.AWAIT
            if name
            in (
                "askuserquestion",
                "ask_user",
                "request_user_input",
                "request_user_input_async",
                "approval_request",
                "permission_request",
                "exitplanmode",
            )
            else (state or State.THINKING)
        )
    if kind in (
        "turn_aborted",
        "turn_failed",
        "task_failed",
        "task_cancelled",
        "task_canceled",
        "turn_cancelled",
    ) or (
        state == State.IDLE
        and (body.get("error") or body.get("status") in ("failed", "cancelled", "aborted"))
    ):
        state = State.IDLE
        source = "cancelled"
    if kind in (
        "approval_granted",
        "user_input_received",
        "approval_response",
        "permission_response",
    ):
        state = State.THINKING
    if agent == "codex" and state:
        # Final text and bookkeeping records can be written after task_complete.
        # Require another start before allowing them to revive a closed turn.
        if kind == "message" and body.get("phase") == "final_answer":
            return
        active, closed = cursor.turns.get(sid, ("", False))
        if kind in ("task_started", "turn_started", "turn/start"):
            if closed and turn and turn == active:
                return
            active, closed = turn, False
        elif active and turn and active != turn:
            return
        elif state == State.IDLE:
            closed = True
        elif closed:
            return
        if sid not in cursor.turns and len(cursor.turns) >= 256:
            cursor.turns.pop(next(iter(cursor.turns)))
        cursor.turns[sid] = (active, closed)
    if state:
        stamp = obj.get("timestamp")
        if isinstance(stamp, str):
            try:
                modified = min(modified, datetime.fromisoformat(stamp).timestamp())
            except (OSError, ValueError, OverflowError):
                pass
        elif type(stamp) in (int, float) and stamp > 0:
            modified = min(modified, stamp / 1000 if stamp > 10**11 else stamp)
        return StateEvent(agent, state, source, "", modified, sid, turn)


class SessionMonitor(BaseAgentAdapter):
    """One adapter per client. No log body or path is sent to the panel."""

    def __init__(self, config, emit, logger, poll_interval=0.5):
        super().__init__(config, emit, logger)
        self.poll_interval = poll_interval
        self.files = {}
        self.started = time.time()
        self.running = False
        self.next_check = 0
        self.boot = True
        self.status = dict(files=0, skipped=0, errors=0, running=False, last=0)

    def _candidates(self):
        files = {}
        for pattern in self.config.log_globs:
            pattern = os.path.expanduser(os.path.expandvars(pattern))
            for name in glob.iglob(pattern, recursive=True):
                p = Path(name)
                if "subagents" in p.parts or p.is_symlink():
                    continue
                try:
                    stat = p.stat()
                except OSError:
                    continue
                if stat.st_mtime >= self.started - self.config.idle_timeout or p in self.files:
                    files[p] = stat
        newest = sorted(files, key=lambda p: (files[p].st_mtime_ns, str(p)))
        self.status.update(files=len(newest), skipped=max(0, len(newest) - LIMIT))
        return [(p, files[p]) for p in newest[-LIMIT:]]

    def _read(self, path, stat, running):
        mark = (stat.st_size, stat.st_mtime_ns)
        inode = stat.st_dev, stat.st_ino
        c = self.files.get(path)
        fresh = c is None or c.inode != inode or c.offset > stat.st_size
        if fresh:
            c = self.files[path] = Cursor(inode, session=file_session(path))
        elif c.mark == mark:
            return
        prime = fresh and (self.boot or stat.st_mtime < self.started - 0.25)
        if prime and (not running or time.time() - stat.st_mtime > self.config.idle_timeout):
            c.offset, c.mark = stat.st_size, mark
            return
        source = "log-prime" if prime else "log"
        latest = {}
        with path.open("rb") as f:
            if c.signature is not None:
                f.seek(max(0, c.offset - 96))
                if hash(f.read(min(c.offset, 96))) != c.signature:
                    c.offset, c.skipping, c.session = 0, False, file_session(path)
                    c.turns.clear()
            if stat.st_size - c.offset > TAIL:
                c.offset = stat.st_size - TAIL
                c.skipping = True
            f.seek(c.offset)
            data = f.read(TAIL)
            end = c.offset + data.rfind(b"\n") + 1
            f.seek(max(0, end - 96))
            c.signature = hash(f.read(min(end, 96)))
        # Never classify an incomplete JSON line. Re-read just the partial line
        # from its starting offset on the next change instead of retaining text.
        c.mark = mark
        for raw in data.split(b"\n")[:-1]:
            c.offset += len(raw) + 1
            if c.skipping:
                c.skipping = False
                continue
            try:
                event = decode(
                    self.name,
                    c,
                    raw.decode("utf-8", "replace").lstrip("\ufeff"),
                    source,
                    stat.st_mtime,
                )
            except (ValueError, TypeError, RecursionError):
                self.status["errors"] += 1
                continue
            if not event:
                continue
            if prime:
                latest.pop(event.session_id, None)
                latest[event.session_id] = event
            else:
                self._send(event)
        for event in latest.values():
            if (
                event.state != State.IDLE
                and time.time() - event.timestamp <= self.config.idle_timeout
            ):
                self._send(event)

    def _send(self, event):
        if not self._stop.is_set():
            self.emit(event)
            self.status["last"] = time.time()

    def poll(self):
        if time.monotonic() >= self.next_check:
            self.next_check = time.monotonic() + 1.5
            was = self.running
            try:
                self.running = not self.config.process_names or any_process_running(
                    self.config.process_names
                )
            except OSError:
                self.status["errors"] += 1
            self.status["running"] = self.running
            if was and not self.running:
                self._send(StateEvent(self.name, State.IDLE, "process"))
        candidates = self._candidates()
        for path, stat in candidates:
            if self._stop.is_set():
                return
            try:
                self._read(path, stat, self.running)
            except (OSError, ValueError):
                self.status["errors"] += 1
        self.files = {p: self.files[p] for p, _ in candidates if p in self.files}
        self.boot = False

    def _run(self):
        while not self._stop.is_set():
            try:
                self.poll()
            except Exception:
                self.status["errors"] += 1
                self.logger("Monitor cycle failed")
            self._stop.wait(self.poll_interval)


def build_adapter(config, emit, logger, poll_interval=0.5):
    return SessionMonitor(config, emit, logger, poll_interval)
