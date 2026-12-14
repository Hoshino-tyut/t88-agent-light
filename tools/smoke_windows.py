"""Start a packaged simulator, replay events, verify handoffs and exit."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener
from zipfile import ZipFile

client = build_opener(ProxyHandler({}))


def api(route, **body):
    request = Request(
        "http://127.0.0.1:8769/" + route,
        json.dumps(body).encode() if body else None,
        {"Content-Type": "application/json", "X-T88-Panel": "1"},
    )
    with client.open(request, timeout=3) as response:
        value = response.read()
        if not value:
            raise AssertionError(f"Empty asset: {route}")
        if route.startswith("api/"):
            return json.loads(value)


def expect(effect, agent, count, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        view = api("api/view")
        if (
            view["demo"]
            and view["synced"]
            and (view["current"], view["lit_agent"], len(view["sessions"]))
            == (effect, agent, count)
        ):
            print(effect, agent, count, flush=True)
            return
        time.sleep(0.08)
    raise AssertionError((effect, agent, count, view["current"], view["lit_agent"]))


def exercise():
    for asset in ("", "panel.css", "panel.js", "icon.svg", "api/layout"):
        api(asset)
    expect("base", None, 0)
    for agent, session, state, outcome, expected in [
        ("codex", "A", "thinking", "completed", ("thinking", "codex", 1)),
        ("dsh", "B", "await", "completed", ("await", "dsh", 2)),
        ("codex", "C", "thinking", "completed", ("await", "dsh", 3)),
        ("dsh", "B", "idle", "cancelled", ("thinking", "codex", 2)),
        ("codex", "C", "idle", "completed", ("thinking", "codex", 1)),
        ("codex", "A", "idle", "completed", ("done", "codex", 0)),
    ]:
        api("api/state", agent=agent, session_id=session, state=state, outcome=outcome)
        expect(*expected)
    expect("base", None, 0, 10)
    api("api/state", agent="dsh", session_id="D", state="thinking")
    expect("thinking", "dsh", 1)
    devices = api("api/control", action="scan")["output"]["devices"]
    selected = api("api/control", action="output", driver="openrgb", device=devices[0]["id"])
    if selected["output"]["driver"] != "openrgb":
        raise AssertionError("Simulator did not select OpenRGB")
    expect("thinking", "dsh", 1)
    api("api/state", agent="dsh", session_id="D", state="idle", outcome="failed")
    expect("base", None, 0, 1)
    native = api("api/control", action="output", driver="t88")
    if native["output"]["driver"] != "t88":
        raise AssertionError("Simulator did not return to T88")
    expect("base", None, 0)


def check_files(root):
    expected = {
        "layout.json",
        "public/icon.svg",
        "public/panel.js",
        "public/index.html",
        "public/panel.css",
    }
    actual = {
        p.relative_to(root / "studio").as_posix()
        for p in (root / "studio").rglob("*")
        if p.is_file()
    }
    if actual != expected:
        raise ValueError("Unexpected application assets")
    banned = {
        "vendor",
        "node_modules",
        "settings.json",
        "openrgb.json",
        "agent_light_config.json",
        "demo.json",
        "config.json",
        ".env",
        ".git",
        ".venv",
    }

    def inspect(path):
        if banned.intersection(path.parts) or path.suffix in {".log", ".lnk", ".jsonl", ".tmp"}:
            raise ValueError(f"Local data in build: {path}")

    for path in root.rglob("*"):
        inspect(path.relative_to(root))
    for package in ("agent_light", "studio", "sentry"):
        if (root / "lib" / package).exists():
            raise ValueError(f"Unexpected package data: {package}")
    with ZipFile(root / "lib" / "library.zip") as archive:
        build_path = str(Path(__file__).resolve().parents[1]).encode().lower()
        for name in archive.namelist():
            if build_path in archive.read(name).lower():
                raise ValueError(f"Build directory recorded in {name}")
            path = Path(name)
            inspect(path)
            if path.parts[0] in {"agent_light", "studio", "sentry"} and path.suffix != ".pyc":
                raise ValueError(f"Unexpected library file: {path}")


def main(exe, version):
    check_files(exe.parent)
    with socket.socket() as guard:
        guard.bind(("127.0.0.1", 8769))
    with tempfile.TemporaryDirectory() as tmp:
        env = dict(os.environ, LOCALAPPDATA=tmp)
        subprocess.run(
            [exe, "--background", "--check-install"], cwd=tmp, env=env, check=True, timeout=20
        )
        if not Path(tmp, "T88AgentLight", "check.log").is_file():
            raise RuntimeError("Desktop dependency check did not run")
        child = subprocess.Popen([exe, "--background", "--demo"], cwd=tmp, env=env)
        ready = False
        try:
            for _ in range(100):
                if child.poll() is not None:
                    raise RuntimeError(f"Simulator exited early: {child.returncode}")
                try:
                    info = api("api/health")
                except URLError:
                    time.sleep(0.1)
                    continue
                if info.get("app") != "t88-studio" or not info.get("demo"):
                    raise RuntimeError("Wrong service")
                ready = True
                if info["version"] != version:
                    raise RuntimeError("Wrong version")
                break
            if not ready:
                raise TimeoutError("Could not start the simulator")
            exercise()
        finally:
            try:
                if ready and child.poll() is None:
                    api("api/control", action="quit")
                    child.wait(timeout=8)
            finally:
                if child.poll() is None:
                    child.terminate()
                    child.wait(timeout=5)
        data = Path(tmp, "T88AgentLight")
        if child.returncode or not (data / "demo.log").is_file() or list(data.glob("*.json")):
            raise RuntimeError("Unexpected exit or data directory")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True), sys.argv[2])
