"""Loopback-only T88 studio. One application, one HID worker, many views."""

import copy
import json
import logging
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent_light.config import ConfigStore
from agent_light.models import AgentState, StateEvent

from . import __version__, openrgb
from .lighting import MODES, STATES, Output, Studio, defaults, migrate, new_profiles, validate
from .monitor import build_adapter

AGENT_ALIASES = {
    "claude": "claude_code",
    "claude code": "claude_code",
    "claudecode": "claude_code",
    "cursor ai": "cursor",
    "qoder": "qoderwork",
    "qoder work": "qoderwork",
    "trae": "trae_code",
    "trae code": "trae_code",
    "deepseek": "dsh",
    "deepseek harness": "dsh",
    "deepseek-harness": "dsh",
}

FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(sys.executable).parent / "studio" if FROZEN else Path(__file__).resolve().parent


def data_folder():
    if FROZEN:
        return Path(os.environ["LOCALAPPDATA"]) / "T88AgentLight"
    return ROOT


ASSETS = ROOT / "public"
LOG = logging.getLogger("studio")
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/panel.js": ("panel.js", "text/javascript; charset=utf-8"),
    "/panel.css": ("panel.css", "text/css; charset=utf-8"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
}
KEYBOARD = json.loads((ROOT / "layout.json").read_text(encoding="utf-8"))


class Demo:
    def __init__(self, key=""):
        self.openrgb = bool(key)
        self.name = "Demo RGB Keyboard" if key else ""

    ready = True
    problem = ""

    def check(self, force=False):
        return True

    def write(self, frame, switch):
        return True

    def close(self):
        pass


class Runtime:
    def __init__(self, demo=False, *, rgb_port=openrgb.PORT, folder=None):
        self.demo = demo
        self.stop = threading.Event()
        self.retry = threading.Event()
        self.writer = threading.RLock()
        self.adapters = {}
        self.port = rgb_port
        self.devices = []
        self.scan_error = ""
        self.handoff = None
        root = folder or data_folder()
        self.path = root / ("demo.json" if demo else "settings.json")
        self.rgb_path = root / "openrgb.json"
        self.store = ConfigStore(
            str(data_folder() / "agent_light_config.json") if FROZEN else None
        )
        self.agents = self.store.agents()
        self.last_callback = {}
        if "qoderwork" in self.agents:
            agent = self.agents["qoderwork"]
            extra = str(Path.home() / ".qoder" / "projects" / "**" / "*.jsonl")
            if extra not in agent.log_globs:
                agent.log_globs.append(extra)
            for exe in ("qodercli.exe", "qoderwork.exe"):
                if exe not in agent.process_names:
                    agent.process_names.append(exe)
        # A tool can write no log records while compiling, waiting or streaming.
        # Prefer explicit turn completion. Keep a stale-session fallback without
        # changing the legacy panel's settings or displaying a success signal.
        for agent in self.agents.values():
            agent.idle_timeout = max(agent.idle_timeout, 900)
        self.limits = {k: a.idle_timeout for k, a in self.agents.items()}
        self.available = {k: v.display_name for k, v in self.agents.items()}
        enabled = {k: bool(v.enabled) for k, v in self.agents.items()}
        if self.path.is_file():
            settings = migrate(json.loads(self.path.read_text(encoding="utf8")), enabled)
        else:
            settings = defaults(not demo)
            settings["profiles"] = new_profiles(enabled)
            if not demo:
                settings["enabled"] = bool(
                    self.store.get_flag("global_enabled", True)
                    and not self.store.get_flag("listen_only", False)
                )
        self.native = settings
        self.target = ""
        self.rgb = defaults(False)
        self.rgb["profiles"] = new_profiles(enabled)
        if not demo and self.rgb_path.exists():
            saved = json.loads(self.rgb_path.read_text(encoding="utf8"))
            self.target = saved["device"]
            if self.target and not re.fullmatch("[0-9a-f]{32}", self.target):
                raise ValueError("OpenRGB 设备标识无效")
            self.rgb = migrate(saved["settings"], enabled)
            self._portable(self.rgb)
        if self.target:
            settings = self.rgb
        self.engine = Studio(self.make_output(self.target), settings)
        self.started = False
        for key, agent in self.agents.items():
            agent.enabled = settings["profiles"][key]["enabled"]
        self.worker = threading.Thread(target=self.run, name="sole-t88-writer")

    def make_output(self, key):
        if self.demo:
            return Demo(key)
        return openrgb.OpenRGB(key, self.port) if key else Output()

    @staticmethod
    def _portable(cfg):
        if any(
            profile[state]["kind"] == "builtin"
            for profile in cfg["profiles"].values()
            for state in STATES
        ):
            raise ValueError("OpenRGB 只支持通用灯效")

    def _persist(self, path, doc):
        if not self.demo:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf8")
            tmp.replace(path)

    def _save(self, cfg):
        if self.target:
            self._portable(cfg)
            self._persist(self.rgb_path, dict(device=self.target, settings=cfg))
            self.rgb = cfg
        else:
            self._persist(self.path, cfg)
            self.native = cfg

    def scan(self):
        self.devices = []
        self.scan_error = ""
        if self.demo:
            self.devices = [
                dict(id="demo", name="Demo RGB Keyboard", leds=87, supported=True, reason="")
            ]
            return
        try:
            self.devices = openrgb.discover(self.port)
            if not self.devices:
                self.scan_error = "OpenRGB 没有报告键盘，请先检查设备是否受支持。"
        except openrgb.SDKError as exc:
            self.scan_error = str(exc)
        except OSError:
            self.scan_error = "未连接到 OpenRGB。请在 SDK 服务器页启动本机服务，然后重新检测。"

    def choose_output(self, data):
        driver = data.get("driver")
        key = data.get("device") if driver == "openrgb" else ""
        if driver not in ("t88", "openrgb") or (
            driver == "openrgb"
            and not any(row["id"] == key and row["supported"] for row in self.devices)
        ):
            raise ValueError("请先检测并选择可用的键盘")
        if key == self.target:
            return
        current = self.engine.info()["settings"]
        cfg = copy.deepcopy(self.rgb if key else self.native)
        cfg["enabled"] = current["enabled"]
        for name, p in cfg["profiles"].items():
            p["enabled"] = current["profiles"][name]["enabled"]
        output = self.make_output(key)
        if not key:
            self._persist(self.path, cfg)
            self.native = cfg
        else:
            self.rgb = cfg
        self._persist(self.rgb_path, dict(device=key, settings=self.rgb))
        self.target = key
        if self.started:
            done = threading.Event()
            self.handoff = (output, cfg, done)
            self.engine.wake.set()
            if not done.wait(10):
                raise OSError("切换超时")
        else:
            self.engine.handoff(output, cfg)

    def _sync_adapters(self):
        for key, agent in self.agents.items():
            agent.enabled = self.engine.cfg["profiles"][key]["enabled"]
            if self.demo or not self.started:
                continue
            if agent.enabled and key not in self.adapters:
                adapter = build_adapter(agent, self.receive, lambda msg: None, 0.45)
                self.adapters[key] = adapter
                adapter.start()
            elif not agent.enabled and key in self.adapters:
                self.adapters.pop(key).stop()

    def start(self):
        with self.writer:
            self._save(self.engine.info()["settings"])
            self.started = True
            self._sync_adapters()
            self.worker.start()

    def expire_sessions(self, stopped=None):
        self.engine.expire_sessions(self.limits, stopped)

    def receive(self, event):
        if event.source == "process":
            self.expire_sessions(event.agent)
            return
        if event.agent in self.available:
            self.engine.event(
                event.agent,
                event.state.value,
                completed=event.source in ("log", "callback"),
                session=event.session_id,
                source=event.source,
                turn=event.turn_id,
                seq=event.seq,
            )

    def callback(self, data):
        name = str(data.get("agent", "")).strip().lower()
        name = AGENT_ALIASES.get(name, name.replace("-", "_"))
        if name not in self.available or not self.agents[name].enabled:
            raise ValueError("此助手未启用")
        state = AgentState.parse(data.get("state"))
        session = data.get("session_id", data.get("thread_id", data.get("sessionId", "")))
        turn = data.get("turn_id", data.get("turnId", ""))
        seq = data.get("seq")
        if seq is not None and (type(seq) is not int or not 0 <= seq < 2**63):
            raise ValueError("无效的事件次序")
        if any(
            not isinstance(v, str) or len(v) > 160 or v.strip() != v for v in (session, turn)
        ):
            raise ValueError("无效的会话标识")
        outcome = data.get("outcome", "completed")
        if outcome not in ("completed", "failed", "aborted", "cancelled", "canceled", "error"):
            raise ValueError("无效的回合结果")
        source = (
            "cancelled" if state == AgentState.IDLE and outcome != "completed" else "callback"
        )
        event = StateEvent(name, state, source, "", time.time(), session, turn, seq)
        self.receive(event)
        self.last_callback[name] = time.time()
        return dict(ok=True, agent=name, state=state.value)

    def run(self):
        eng = self.engine
        try:
            while not self.stop.is_set():
                eng.wake.clear()
                try:
                    if self.handoff:
                        output, cfg, done = self.handoff
                        self.handoff = None
                        try:
                            eng.handoff(output, cfg)
                        finally:
                            done.set()
                    self.expire_sessions()
                    force = self.retry.is_set()
                    self.retry.clear()
                    if force:
                        eng.out.close()
                        eng.disconnected()
                    if eng.out.check(force):
                        eng.step()
                    else:
                        eng.disconnected()
                except Exception:
                    LOG.exception("Lighting worker will reconnect")
                    eng.out.close()
                    eng.disconnected()
                    self.stop.wait(1)
                eng.wake.wait(0.055 if eng.out.ready else 0.4)
        finally:
            if eng.out.ready and eng.out.check(True):
                eng.shutdown()
            else:
                eng.out.close()

    def close(self):
        self.stop.set()
        self.engine.wake.set()
        with self.writer:
            self.started = False
            for adapter in self.adapters.values():
                adapter.stop()
        if self.worker.ident:
            self.worker.join()

    def view(self):
        info = self.engine.info()
        monitors = {}
        for key, agent in self.agents.items():
            adapter = self.adapters.get(key)
            status = dict(files=0, skipped=0, errors=0, running=False, last=0)
            if adapter is not None:
                status.update(getattr(adapter, "status", {}))
            monitors[key] = dict(
                status,
                enabled=agent.enabled,
                callback=int(self.last_callback.get(key, 0)),
                mode="demo" if self.demo else "local",
            )
        info.update(
            output=dict(
                driver="openrgb" if self.target else "t88",
                device=self.target,
                name=getattr(self.engine.out, "name", "") if self.target else "T88",
                devices=self.devices,
                error=self.scan_error,
            ),
            ready=self.engine.out.ready,
            problem=self.engine.out.problem,
            demo=self.demo,
            available=self.available,
            monitors=monitors,
        )
        return info

    def control(self, data):
        with self.writer:
            action = data.get("action")
            if action in ("configure", "change"):
                if action == "configure":
                    cfg = validate(data.get("settings"))
                else:
                    cfg = self.engine.info()["settings"]
                    scope = data.get("scope")
                    patch = data.get("value")
                    if not isinstance(patch, dict) or not patch:
                        raise ValueError("缺少设置")
                    if scope == "master" and set(patch) == {"enabled"}:
                        cfg.update(patch)
                    elif scope == "base" and not self.target:
                        cfg["base"].update(patch)
                    elif scope in ("agent", *STATES) and data.get("agent") in self.available:
                        profile = cfg["profiles"][data["agent"]]
                        if scope == "agent" and set(patch) == {"enabled"}:
                            profile.update(patch)
                        elif scope in STATES:
                            profile[scope].update(patch)
                        else:
                            raise ValueError("仅支持更新一个助手")
                    else:
                        raise ValueError("无效的设置")
                    cfg = validate(cfg)
                if cfg["profiles"].keys() != self.engine.cfg["profiles"].keys():
                    raise ValueError("助手列表已变化")
                self._save(cfg)
                self.engine.configure(cfg)
                self._sync_adapters()
            elif action == "scan":
                self.scan()
            elif action == "output":
                self.choose_output(data)
            elif action == "dismiss":
                self.engine.dismiss(data.get("number"))
            elif action == "preview":
                self.engine.preview(data.get("kind"), data.get("agent"))
            elif action == "reconnect":
                self.retry.set()
                self.engine.wake.set()
            elif action == "quit" and self.demo:
                self.stop.set()
            else:
                raise ValueError("不支持的操作")
            return self.view()


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def valid(self):
        hosts = {h + ":" + str(self.server.server_port) for h in ("127.0.0.1", "localhost")}
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        if (
            host not in hosts
            or (origin and origin != "http://" + host)
            or self.headers.get("Sec-Fetch-Site") == "cross-site"
        ):
            self.send_error(403)
            return False
        return True

    def send_bytes(self, body, ctype, status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json(self, data, status=200):
        self.send_bytes(
            json.dumps(data, ensure_ascii=False).encode("utf8"),
            "application/json; charset=utf-8",
            status,
        )

    def do_GET(self):
        if not self.valid():
            return
        route = self.path.partition("?")[0]
        if route in FILES:
            name, ctype = FILES[route]
            return self.send_bytes((ASSETS / name).read_bytes(), ctype)
        if route == "/api/view":
            return self.json(self.server.rt.view())
        if route == "/api/layout":
            return self.json(dict(keys=KEYBOARD, modes=MODES))
        if route == "/api/health":
            return self.json(
                dict(
                    ok=True,
                    service="agent-sunny-light",
                    app="t88-studio",
                    version=__version__,
                    demo=self.server.rt.demo,
                )
            )
        self.send_error(404)

    def do_POST(self):
        if not self.valid():
            return
        if self.path not in ("/api/control", "/api/state", "/event"):
            return self.send_error(404)
        if self.path == "/api/control" and self.headers.get("X-T88-Panel") != "1":
            return self.send_error(403)
        if self.headers.get_content_type() != "application/json":
            return self.send_error(415)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n < 16384:
                raise ValueError("请求大小错误")
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError("请求格式错误")
            rt = self.server.rt
            result = rt.control(data) if self.path == "/api/control" else rt.callback(data)
        except (ValueError, TypeError, KeyError, RecursionError):
            return self.json(dict(error="设置无效，请选择可见的颜色或检查助手名称"), 400)
        except OSError:
            return self.json(dict(error="无法保存，请检查本地配置文件"), 500)
        self.json(result)


def make_server(rt, port=None):
    if port is None:
        port = 8769 if rt.demo else 8766
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.rt = rt
    server.daemon_threads = True
    return server
