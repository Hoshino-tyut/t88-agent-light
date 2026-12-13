"""Shared data models for agents and light effects."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class AgentState(str, Enum):
    IDLE = "idle"
    THINKING = "thinking"
    AWAIT = "await"

    @classmethod
    def parse(cls, value: str) -> "AgentState":
        normalized = str(value or "").strip().lower()
        aliases = {
            "idle": cls.IDLE,
            "available": cls.IDLE,
            "ready": cls.IDLE,
            "thinking": cls.THINKING,
            "working": cls.THINKING,
            "running": cls.THINKING,
            "await": cls.AWAIT,
            "waiting": cls.AWAIT,
            "approval": cls.AWAIT,
            "question": cls.AWAIT,
            "input": cls.AWAIT,
        }
        if normalized not in aliases:
            raise ValueError(f"未知状态: {value}")
        return aliases[normalized]


STATE_PRIORITY = {
    AgentState.IDLE: 0,
    AgentState.THINKING: 1,
    AgentState.AWAIT: 2,
}


def _rgb(value: Any, fallback: tuple[int, int, int]) -> list[int]:
    if isinstance(value, str):
        value = value.strip().lstrip("#")
        if len(value) == 6:
            try:
                value = [int(value[i : i + 2], 16) for i in (0, 2, 4)]
            except ValueError:
                value = fallback
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        value = fallback
    return [max(0, min(255, int(channel))) for channel in value]


@dataclass
class EffectConfig:
    kind: str = "solid"
    color: list[int] = field(default_factory=lambda: [80, 90, 158])
    brightness: float = 0.35
    speed: float = 0.4
    official_profile: int = 1
    official_light_id: int = 0

    def normalize(self) -> "EffectConfig":
        allowed = {"solid", "breath", "pulse", "blink", "official"}
        self.kind = self.kind if self.kind in allowed else "solid"
        self.color = _rgb(self.color, (80, 90, 158))
        self.brightness = max(0.0, min(1.0, float(self.brightness)))
        self.speed = max(0.05, min(5.0, float(self.speed)))
        self.official_profile = max(1, int(self.official_profile))
        self.official_light_id = max(0, int(self.official_light_id))
        return self

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "EffectConfig":
        known = {item.name for item in cls.__dataclass_fields__.values()}
        return cls(**{key: value for key, value in data.items() if key in known}).normalize()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.normalize())


@dataclass
class AgentConfig:
    id: str
    display_name: str
    enabled: bool = False
    process_names: list[str] = field(default_factory=list)
    log_globs: list[str] = field(default_factory=list)
    idle_timeout: float = 25.0
    effects: dict[str, EffectConfig] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, agent_id: str, data: dict[str, Any]) -> "AgentConfig":
        state_names = [state.value for state in AgentState]
        effects = {
            state: EffectConfig.from_dict((data.get("effects") or {}).get(state, {}))
            for state in state_names
        }
        return cls(
            id=agent_id,
            display_name=str(data.get("display_name") or agent_id),
            enabled=bool(data.get("enabled", False)),
            process_names=[str(value) for value in data.get("process_names", [])],
            log_globs=[str(value) for value in data.get("log_globs", [])],
            idle_timeout=max(3.0, float(data.get("idle_timeout", 25.0))),
            effects=effects,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "display_name": self.display_name,
            "enabled": self.enabled,
            "process_names": list(self.process_names),
            "log_globs": list(self.log_globs),
            "idle_timeout": self.idle_timeout,
            "effects": {name: effect.to_dict() for name, effect in self.effects.items()},
        }


@dataclass
class StateEvent:
    agent: str
    state: AgentState
    source: str
    detail: str = ""
    timestamp: float = 0.0
    session_id: str = ""
    turn_id: str = ""
    seq: int | None = None
