"""JSON-backed configuration and defaults."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
from typing import Any

from .models import AgentConfig

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "agent_light_config.json")
USER_HOME = os.path.expanduser("~")
APPDATA = os.environ.get("APPDATA", "")
LOCALAPPDATA = os.environ.get("LOCALAPPDATA", "")


def _effect(kind: str, color: str, brightness: float, speed: float) -> dict[str, Any]:
    return {
        "kind": kind,
        "color": color,
        "brightness": brightness,
        "speed": speed,
        "official_profile": 1,
        "official_light_id": 0,
    }


DEFAULT_AGENT_EFFECTS = {
    "idle": _effect("breath", "#505a9e", 0.35, 0.20),
    "thinking": _effect("pulse", "#3b82f6", 0.90, 1.10),
    "await": _effect("blink", "#ff7a1a", 1.0, 1.30),
}

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "global_enabled": True,
    "listen_only": False,
    "drive_mode": "all",
    "control_mode": "official",
    "official_exe": "",
    "callback_host": "127.0.0.1",
    "callback_port": 8766,
    "poll_interval": 0.5,
    "agents": {
        "codex": {
            "display_name": "Codex",
            "enabled": True,
            "process_names": ["codex.exe"],
            "log_globs": [os.path.join(USER_HOME, ".codex", "sessions", "**", "*.jsonl")],
            "idle_timeout": 30,
        },
        "claude_code": {
            "display_name": "Claude Code",
            "enabled": False,
            "process_names": ["claude.exe", "node.exe"],
            "log_globs": [os.path.join(USER_HOME, ".claude", "projects", "**", "*.jsonl")],
            "idle_timeout": 30,
        },
        "cursor": {
            "display_name": "Cursor",
            "enabled": False,
            "process_names": ["cursor.exe"],
            "log_globs": [
                os.path.join(APPDATA, "Cursor", "logs", "**", "*.log"),
                os.path.join(LOCALAPPDATA, "Cursor", "logs", "**", "*.log"),
            ],
            "idle_timeout": 30,
        },
        "antigravity": {
            "display_name": "Antigravity",
            "enabled": False,
            "process_names": ["antigravity.exe"],
            "log_globs": [
                os.path.join(APPDATA, "Antigravity", "logs", "**", "*.log"),
                os.path.join(LOCALAPPDATA, "Antigravity", "logs", "**", "*.log"),
            ],
            "idle_timeout": 30,
        },
        "qoderwork": {
            "display_name": "QoderWork",
            "enabled": False,
            "process_names": ["qoder.exe", "qoderwork.exe"],
            "log_globs": [
                os.path.join(APPDATA, "Qoder", "logs", "**", "*.log"),
                os.path.join(APPDATA, "QoderWork", "logs", "**", "*.log"),
                os.path.join(LOCALAPPDATA, "Qoder", "logs", "**", "*.log"),
            ],
            "idle_timeout": 30,
        },
        "trae_code": {
            "display_name": "Trae Code",
            "enabled": False,
            "process_names": ["trae.exe"],
            "log_globs": [
                os.path.join(APPDATA, "Trae", "logs", "**", "*.log"),
                os.path.join(LOCALAPPDATA, "Trae", "logs", "**", "*.log"),
            ],
            "idle_timeout": 30,
        },
        "dsh": {
            "display_name": "DeepSeek Harness",
            "enabled": True,
            "process_names": ["DeepSeek Harness.exe"],
            "log_globs": [
                os.path.join(APPDATA, "@deepseek-ai", "dsh-desktop", "logs", "*.log")
            ],
            "idle_timeout": 45,
        },
    },
}

for _agent in DEFAULT_CONFIG["agents"].values():
    _agent["effects"] = copy.deepcopy(DEFAULT_AGENT_EFFECTS)


def load_config(path: str | None = None) -> dict[str, Any]:
    path = path or CONFIG_PATH
    config = copy.deepcopy(DEFAULT_CONFIG)
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as handle:
            user = json.load(handle)
        for key, value in user.items():
            if key == "agents" and isinstance(value, dict):
                for agent_id, agent_data in value.items():
                    base = config["agents"].get(agent_id, {})
                    merged = copy.deepcopy(base)
                    merged.update(agent_data)
                    effects = copy.deepcopy(base.get("effects") or DEFAULT_AGENT_EFFECTS)
                    effects.update(agent_data.get("effects") or {})
                    merged["effects"] = effects
                    config["agents"][agent_id] = merged
            else:
                config[key] = value
    return config


class ConfigStore:
    def __init__(self, path: str | None = None):
        self.path = path or CONFIG_PATH
        self._lock = threading.Lock()
        self.data = load_config(self.path)
        self.agent_configs = {
            agent_id: AgentConfig.from_dict(agent_id, value)
            for agent_id, value in self.data.get("agents", {}).items()
        }

    def agents(self) -> dict[str, AgentConfig]:
        with self._lock:
            return copy.deepcopy(self.agent_configs)

    def agent(self, agent_id: str) -> AgentConfig:
        with self._lock:
            return copy.deepcopy(self.agent_configs[agent_id])

    def update_agent(self, agent_id: str, agent: AgentConfig) -> None:
        with self._lock:
            self.agent_configs[agent_id] = copy.deepcopy(agent)

    def set_flags(self, global_enabled: bool, listen_only: bool, drive_mode: str) -> None:
        with self._lock:
            self.data["global_enabled"] = bool(global_enabled)
            self.data["listen_only"] = bool(listen_only)
            self.data["drive_mode"] = drive_mode if drive_mode in {"all", "selected"} else "all"

    def get_flag(self, key: str, default=None):
        with self._lock:
            return self.data.get(key, default)

    def set_value(self, key: str, value: Any) -> None:
        with self._lock:
            self.data[key] = value

    def save(self) -> None:
        with self._lock:
            data = copy.deepcopy(self.data)
            data["agents"] = {
                agent_id: agent.to_dict() for agent_id, agent in self.agent_configs.items()
            }
            directory = os.path.dirname(self.path)
            os.makedirs(directory, exist_ok=True)
            fd, temp = tempfile.mkstemp(prefix=".agent-light-", suffix=".json", dir=directory)
            os.close(fd)
            try:
                with open(temp, "w", encoding="utf-8") as handle:
                    json.dump(data, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
                os.replace(temp, self.path)
            finally:
                if os.path.exists(temp):
                    os.remove(temp)

    def restore_defaults(self) -> None:
        with self._lock:
            self.data = copy.deepcopy(DEFAULT_CONFIG)
            self.agent_configs = {
                agent_id: AgentConfig.from_dict(agent_id, value)
                for agent_id, value in self.data["agents"].items()
            }
