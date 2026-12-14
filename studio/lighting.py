"""T88 lighting. Only the worker calls Output, never an agent callback or the UI."""

from __future__ import annotations

import copy
import logging
import math
import os
import re
import threading
import time
from dataclasses import dataclass

from agent_light.config import DEFAULT_CONFIG
from agent_light.processes import running_processes
from sentry.t88 import official, protocol

from .tracking import Tracker

LOG = logging.getLogger("studio")
# IDs below are the built-in effects (verified profile 1 slot range), not database
# primary keys from profile 2. Do not send a raw profile-specific row ID as a color.
MODES = {i: official.LIGHT_LABELS[str(520 + i)] for i in range(1, 20)}
STATES = ("thinking", "await", "done")
PRIORITY = {"idle": 0, "thinking": 1, "await": 2}
NAMES = {"devicedriver.exe", "t88 driver.exe"}
DURATION = 2.7


# Some units report a successful transfer but lose the idle effect.
def resync_seconds():
    try:
        seconds = float(os.environ.get("T88_RESYNC", "20"))
    except ValueError:
        return 20
    if seconds == 0:
        return 0
    return seconds if math.isfinite(seconds) and seconds >= 5 else 20


KINDS = ("solid", "breath", "blink", "pulse", "builtin")
COLORS = {
    "codex": "#4798ff",
    "claude_code": "#b08aff",
    "cursor": "#f583bb",
    "antigravity": "#a0dc47",
    "qoderwork": "#ffd15c",
    "trae_code": "#fb785e",
    "dsh": "#46dded",
}
LEGACY = {"thinking": "#4798ff", "await_color": "#ff912f", "done": "#38db91"}


def new_profiles(enabled, old=None):
    old = old or LEGACY
    result = {}
    for key, flag in enabled.items():
        # Preserve custom colors, including a previously personalized shared setup.
        work = old["thinking"]
        if work.lower() == LEGACY["thinking"]:
            work = COLORS.get(key, work)
        wait = old["await_color"]
        if key == "dsh" and wait.lower() == LEGACY["await_color"]:
            wait = "#ff615e"
        profile = {"enabled": flag}
        for state, kind, color in [
            ("thinking", "breath", work),
            ("await", "blink", wait),
            ("done", "blink", old["done"]),
        ]:
            profile[state] = dict(
                kind=kind, color=color, bright=5, speed=3, mode=7, colorful=True
            )
        result[key] = profile
    return result


def migrate(settings, enabled):
    settings = copy.deepcopy(settings)
    if "profiles" not in settings:
        if set(settings) != {"base", "enabled", *LEGACY}:
            raise ValueError("旧灯效配置不完整")
        settings["profiles"] = new_profiles(enabled, settings)
        for key in LEGACY:
            del settings[key]
    else:
        for key, profile in new_profiles(enabled).items():
            settings["profiles"].setdefault(key, profile)
    return validate(settings)


def default_profiles():
    return new_profiles(
        {k: bool(a.get("enabled")) for k, a in DEFAULT_CONFIG["agents"].items()}
    )


def defaults(import_daily=True):
    base = dict(mode=9, bright=5, speed=3, color="#61d8bd", colorful=True)
    if import_daily:
        try:
            row = official.read_active_light()
            if row and row["mode"] in MODES and row["brightness"] > 0:
                base.update(
                    mode=row["mode"],
                    bright=min(5, row["brightness"]),
                    speed=max(0, min(5, row["speed"])),
                    colorful=bool(row["colorful"]),
                )
                if any(row["rgb"]):
                    base["color"] = "#%02x%02x%02x" % tuple(row["rgb"])
        except Exception:
            LOG.warning("No active preset available, using standalone defaults")
    return dict(enabled=True, base=base, profiles=default_profiles())


def _validate_light(item, agent=False):
    fields = {"mode", "bright", "speed", "color", "colorful"}
    if agent:
        fields.add("kind")
    if not isinstance(item, dict) or set(item) != fields:
        raise ValueError("灯效配置不完整")
    for k, valid in [
        ("mode", MODES),
        ("bright", range(1, 6)),
        ("speed", range(1 if agent else 0, 6)),
    ]:
        if type(item[k]) is not int or item[k] not in valid:
            raise ValueError("请选择有效的灯效、亮度和速度")
    if type(item["colorful"]) is not bool or (agent and item["kind"] not in KINDS):
        raise ValueError("无效的灯效类型")
    color = item["color"]
    if (
        not isinstance(color, str)
        or not re.fullmatch("#[a-fA-F0-9]{6}", color)
        or int(color[1:], 16) == 0
    ):
        raise ValueError("请选择非黑色的灯光")


def validate(settings):
    if not isinstance(settings, dict) or set(settings) != {"enabled", "base", "profiles"}:
        raise ValueError("设置不完整")
    _validate_light(settings["base"])
    profiles = settings["profiles"]
    if type(settings["enabled"]) is not bool or not isinstance(profiles, dict) or not profiles:
        raise ValueError("开关或助手设置无效")
    for key, p in profiles.items():
        if (
            not isinstance(key, str)
            or not isinstance(p, dict)
            or set(p) != {"enabled", *STATES}
            or type(p["enabled"]) is not bool
        ):
            raise ValueError("助手配置不完整")
        for state in STATES:
            _validate_light(p[state], True)
    return copy.deepcopy(settings)


@dataclass(frozen=True)
class Frame:
    mode: int
    rgb: tuple
    colorful: bool
    bright: int
    speed: int


def rgb(hexcode):
    return tuple(bytes.fromhex(hexcode[1:]))


def daily(cfg):
    b = cfg["base"]
    return Frame(b["mode"], rgb(b["color"]), b["colorful"], b["bright"], b["speed"])


def period(effect, state):
    normal = {"breath": 2.25, "pulse": 1.6, "blink": 1.25}.get(effect["kind"], 1)
    if state == "done":
        normal = DURATION / 3
    return normal * (1.6, 1.25, 1, 0.86, 0.75)[effect["speed"] - 1]


def done_duration(profile):
    effect = profile["done"]
    if effect["kind"] in ("solid", "builtin"):
        return DURATION
    return 3 * period(effect, "done")


def compose(cfg, state, age, agent="codex"):
    if state == "base":
        return daily(cfg)
    fx = cfg["profiles"][agent][state]
    top = fx["bright"]
    kind = fx["kind"]
    if kind == "builtin":
        return Frame(fx["mode"], rgb(fx["color"]), fx["colorful"], top, fx["speed"])
    phase = (age / period(fx, state)) % 1
    if kind == "solid":
        level = top
    else:
        if kind == "breath":
            power = (1 + math.cos(2 * math.pi * phase)) / 2
        elif kind == "pulse":
            power = max(0, 1 - phase * 1.55) ** 2
        else:
            power = 1 if phase < 0.5 else 0
        level = round(1 + (top - 1) * power)
        if top == 1:
            # Preserve modulation at the lowest hardware brightness.
            channels = rgb(fx["color"])
            color = tuple(
                max(1, round(c * (0.26 + 0.74 * power))) if c else 0 for c in channels
            )
            return Frame(1, color, False, 1, 3)
    return Frame(1, rgb(fx["color"]), False, level, 3)


class Output:
    """Acquire only the vendor lighting interface. Never spawn the official app."""

    def __init__(self):
        self.dev = None
        self.problem = "正在连接 T88"
        self.check_at = 0
        self.retry_at = 0
        self.ready = False
        self.path = None

    def check(self, force=False):
        now = time.monotonic()
        if not force and now < self.check_at:
            return self.ready
        self.check_at = now + 0.65
        try:
            if NAMES.intersection(running_processes().values()):
                self.close()
                self.problem = "官方驱动运行中，请退出后重连"
                return False
            path = protocol.device_path()
            if path != self.path and self.dev:
                self.close()
            if self.dev is None and (force or now >= self.retry_at):
                self.dev = protocol.Device(path).open()
                self.path = path
                self.ready = True
                self.problem = ""
                LOG.info("T88 HID connected")
        except Exception:
            self.close()
            self.problem = "未连接 T88，请检查 USB 有线连接"
        return self.ready

    def write(self, frame, switch):
        if not self.dev:
            return False
        try:
            ok = self.dev.apply(
                frame.mode,
                frame.rgb,
                int(frame.colorful),
                frame.bright,
                frame.speed,
                mode_switch=switch,
            )
            if ok:
                return True
        except Exception:
            LOG.warning("Device write interrupted")
        self.close()
        self.problem = "灯效未写入，正在重新连接"
        self.retry_at = time.monotonic() + 1
        return False

    def close(self):
        self.ready = False
        if self.dev:
            self.dev.close()
            self.dev = None
        self.path = None


class Studio:
    def __init__(self, output, settings, clock=time.monotonic, resync=None):
        self.out = output
        self.cfg = validate(settings)
        self.clock = clock
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.agents = {k: "idle" for k in self.cfg["profiles"]}
        self.tracker = Tracker()
        self.lit_agent = None
        self.finisher = None
        self.active = "idle"
        self.owner = None
        self.done_until = 0
        self.trial = None
        self.start = 0
        self.current = None
        self.last = None
        self.sent_state = None
        self.synced = False
        self.repeat = 0
        self.retry = 0
        self.resync_seconds = resync_seconds() if resync is None else resync
        self.resync_at = 0
        self.revision = 0
        self.force = False
        self.history = []
        self.has_written = False
        self.closed = False

    def _note(self, text):
        self.history.insert(0, dict(time=time.strftime("%H:%M:%S"), text=text))
        del self.history[10:]
        LOG.info(text)

    def _refresh(self):
        self.revision += 1
        self.wake.set()

    def _ranked(self):
        return list(dict.fromkeys(key[0] for key, entry in self.tracker.ranked()))

    def _select(self):
        self.agents = dict.fromkeys(self.agents, "idle")
        for (agent, _), item in reversed(self.tracker.ranked()):
            self.agents[agent] = item.state
        ranked = self._ranked()
        self.owner = ranked[0] if ranked else None
        self.active = self.agents.get(self.owner, "idle")

    def event(
        self, agent, state, completed=True, session="", source="callback", turn="", seq=None
    ):
        if state not in PRIORITY:
            return
        with self.lock:
            if agent not in self.agents or not self.cfg["profiles"][agent]["enabled"]:
                return
            before = (self.owner, self.active)
            previous = self.tracker.live.get((agent, session))
            if not self.tracker.update(agent, session, state, self.clock(), source, turn, seq):
                return
            self._select()
            self.done_until = 0
            self.finisher = None
            if self.owner is None and completed and self.cfg["enabled"]:
                self.finisher = agent
                self.done_until = self.clock() + done_duration(self.cfg["profiles"][agent])
            idle_label = (
                "本轮结束"
                if completed
                else {
                    "timeout": "会话超时",
                    "process": "客户端退出",
                    "cancelled": "已取消或失败",
                }.get(source, "停止活动")
            )
            number = (previous or self.tracker.live[(agent, session)]).number
            self._note(
                agent
                + " · #"
                + str(number)
                + " · "
                + {"idle": idle_label, "thinking": "工作中", "await": "等待确认"}[state]
            )
            if before != (self.owner, self.active) and not self.trial and self.cfg["enabled"]:
                self.synced = False
                self._refresh()

    def dismiss(self, number):
        with self.lock:
            for (agent, sid), entry in self.tracker.live.items():
                if type(number) is int and entry.number == number:
                    self.event(agent, "idle", False, sid, "dismiss")
                    return
            raise ValueError("该会话已经结束")

    def expire_sessions(self, limits, stopped=None):
        with self.lock:
            now = self.clock()
            for (key, sid), item in list(self.tracker.live.items()):
                limit = max(7200, limits[key]) if item.state == "await" else limits[key]
                if stopped == key and item.source.startswith("log"):
                    self.event(key, "idle", False, sid, "process")
                elif now - item.seen >= limit:
                    self.event(key, "idle", False, sid, "timeout")

    def configure(self, settings):
        cfg = validate(settings)
        with self.lock:
            prev = self.cfg
            if cfg["profiles"].keys() != prev["profiles"].keys():
                raise ValueError("助手列表不匹配")
            before = self._target(self.clock())
            old_effect = self._effect(before)
            self.cfg = cfg
            for key, p in cfg["profiles"].items():
                if not p["enabled"]:
                    self.tracker.clear(key)
            self._select()
            if prev["enabled"] != cfg["enabled"]:
                self.trial = None
                self.done_until = 0
            if self.finisher and not cfg["profiles"][self.finisher]["enabled"]:
                self.done_until = 0
            if self.trial:
                key = self.trial[2]
                if prev["profiles"][key]["enabled"] and not cfg["profiles"][key]["enabled"]:
                    self.trial = None
            after = self._target(self.clock())
            if before != after or old_effect != self._effect(after):
                self.force = True
                self.synced = False
                self._refresh()

    def _effect(self, target):
        state, key = target
        return self.cfg["base"] if state == "base" else self.cfg["profiles"][key][state]

    def preview(self, kind, agent=None):
        if kind not in ("base", "thinking", "await", "done", "cycle", "cancel"):
            raise ValueError("无效的试灯项目")
        with self.lock:
            key = agent or self.owner or next(iter(self.cfg["profiles"]))
            if key not in self.cfg["profiles"]:
                raise ValueError("无效的助手")
            self.trial = None if kind == "cancel" else (kind, self.clock(), key)
            self.force = True
            self.synced = False
            self._refresh()

    def _trial_duration(self):
        if not self.trial:
            return 0
        kind, _, key = self.trial
        duration = done_duration(self.cfg["profiles"][key])
        return {"cycle": 15.5 + duration, "done": duration + 8}.get(kind, 10)

    def _target(self, now):
        if self.trial:
            kind, started, key = self.trial
            age = now - started
            if age < self._trial_duration():
                duration = done_duration(self.cfg["profiles"][key])
                if kind == "cycle":
                    kind = (
                        "thinking"
                        if age < 3
                        else "await"
                        if age < 5.5
                        else "done"
                        if age < 5.5 + duration
                        else "base"
                    )
                elif kind == "done" and age >= duration:
                    kind = "base"
                return kind, key if kind != "base" else None
            self.trial = None
        if not self.cfg["enabled"]:
            return "base", None
        if self.owner:
            return self.active, self.owner
        if self.finisher and now < self.done_until:
            return "done", self.finisher
        return "base", None

    def disconnected(self):
        with self.lock:
            self.synced = False
            self.last = None
            self.sent_state = None
            self.force = True

    def external(self):
        return getattr(self.out, "openrgb", False) is True

    def step(self):
        with self.lock:
            if self.closed:
                return
            now = self.clock()
            target, key = self._target(now)
            # Resend only the daily preset. Resetting an active animation can
            # create a visible flash and should not be used as a heartbeat.
            reassert = bool(
                self.resync_seconds
                and target == "base"
                and not self.external()
                and self.synced
                and self.has_written
                and now >= self.resync_at
            )
            changed = self.current != target or self.lit_agent != key or self.force
            if changed:
                self.force = False
                self.start = now
                self.current = target
                self.lit_agent = key
                self.synced = False
                self.repeat = 0
                self.retry = 0
            restore = self.external() and target == "base"
            frame = (
                Frame(0, (), False, 0, 0)
                if restore
                else compose(self.cfg, target, now - self.start, key)
            )
            fixed = not self.external() and (
                target == "base"
                or self.cfg["profiles"][key][target]["kind"]
                in (
                    "solid",
                    "builtin",
                )
            )
            if not changed and now < self.retry:
                return
            if (
                frame == self.last
                and self.sent_state == target
                and not self.repeat
                and not changed
                and not reassert
            ):
                self.synced = True
                return
            switch = (
                changed
                or reassert
                or self.last is None
                or self.last.mode != frame.mode
                or fixed
            )
            rev = self.revision
        # A HID transaction may block for ~200 ms. Do not hold the event lock.
        ok = self.out.write(frame, switch)
        with self.lock:
            self.has_written = True
            if rev != self.revision:
                self.disconnected()
                return
            self.synced = bool(ok)
            if not ok:
                self.disconnected()
                self.retry = self.clock() + 0.6
                return
            self.last = frame
            self.sent_state = target
            if target == "base" and (changed or reassert):
                self.resync_at = self.clock() + self.resync_seconds
            if changed:
                label = {
                    "base": "OpenRGB · 已交还灯光"
                    if restore
                    else "日常 · " + MODES[frame.mode],
                    "thinking": "工作中",
                    "await": "等待确认",
                    "done": "完成提示",
                }[target]
                self._note("已发送 · " + (key + " · " if key else "") + label)
            # Reinforce steady effects only, with interruptible retries.
            if fixed:
                self.repeat = 2 if changed else max(0, self.repeat - 1)
                self.retry = self.clock() + (0.12 if self.repeat == 2 else 0.6)
            else:
                self.retry = 0

    def info(self):
        with self.lock:
            now = self.clock()
            trial = self.trial
            duration = self._trial_duration()
            return dict(
                current=self.current or "base",
                active=self.active,
                owner=self.owner,
                lit_agent=self.lit_agent,
                queue=self._ranked(),
                trial_agent=trial[2] if trial else None,
                synced=self.synced,
                preview=trial[0] if trial else None,
                remaining=max(0, math.ceil(duration + trial[1] - now)) if trial else 0,
                settings=copy.deepcopy(self.cfg),
                history=self.history[:6],
                sessions=self.tracker.rows(now),
                agents=self.agents.copy(),
            )

    def shutdown(self):
        with self.lock:
            self.closed = True
        self.release()

    def handoff(self, output, settings):
        # Called by the same worker that sends frames. Keep live sessions.
        self.release()
        with self.lock:
            self.out = output
            self.has_written = False
            self.trial = None
            self.done_until = 0
            self.current = self.lit_agent = None
            self.configure(settings)
            self.disconnected()
            self._refresh()

    def release(self):
        base = daily(self.cfg)
        try:
            if self.has_written and self.out.ready and not self.external():
                ok = False
                for _ in range(3):
                    ok = self.out.write(base, True) or ok
                if ok:
                    time.sleep(0.25)
                LOG.info("Shutdown restore mode=%d sent=%s", base.mode, ok)
        finally:
            self.out.close()
