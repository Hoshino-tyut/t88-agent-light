"""Windows desktop entry point for the standalone AI beacon."""

import argparse
import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from agent_light.processes import PANEL_MUTEX
from studio import __version__
from studio.server import Runtime, data_folder, make_server
from studio.startup import for_application

ROOT = (
    Path(sys.executable).parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parent
)
if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(ROOT / "studio" / "vendor"))


def open_ui(url):
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        edge = (
            Path(os.environ.get(env, "")) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        )
        if edge.exists():
            subprocess.Popen(
                [str(edge), "--app=" + url, "--window-size=1120,820"], cwd=str(ROOT)
            )
            return
    webbrowser.open(url)


def mutex():
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [w.LPVOID, w.BOOL, w.LPCWSTR]
    kernel.CreateMutexW.restype = w.HANDLE
    handle = kernel.CreateMutexW(None, False, PANEL_MUTEX)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle, ctypes.get_last_error() != 183


def icon_image(size=128):
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (128, 128))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle((2, 2, 126, 126), radius=31, fill="#151c22")
    for x, y in ((29, 52), (52, 27), (75, 44), (98, 58)):
        d.rounded_rectangle((x - 7, y, x + 7, 128 - y), radius=7, fill="#a5f4cc")
    return image.resize((size, size))


def tray_main(rt, url, server):
    import pystray
    import pythoncom

    startup = for_application(ROOT / "t88_studio.py")

    def is_enabled(item):
        pythoncom.CoInitialize()
        try:
            return startup.enabled()
        finally:
            pythoncom.CoUninitialize()

    def toggle_startup(icon, item):
        pythoncom.CoInitialize()
        try:
            startup.set_enabled(not startup.enabled())
            icon.update_menu()
        except Exception as exc:
            ctypes.windll.user32.MessageBoxW(None, str(exc), "AI 哨灯 · 开机自启", 0x10)
        finally:
            pythoncom.CoUninitialize()

    def switch():
        enabled = not rt.engine.info()["settings"]["enabled"]
        rt.control(dict(action="change", scope="master", value=dict(enabled=enabled)))

    def finish(icon, item):
        rt.stop.set()
        icon.stop()

    m = pystray.MenuItem
    tray = pystray.Icon(
        "T88Studio",
        icon_image(),
        f"AI 哨灯 · Agent Light v{__version__}",
        pystray.Menu(
            m("打开灯控面板", lambda: open_ui(url), default=True),
            m("AI 哨灯", switch, checked=lambda item: rt.engine.info()["settings"]["enabled"]),
            m("登录后自动启动", toggle_startup, checked=is_enabled),
            m("试灯一轮", lambda: rt.engine.preview("cycle")),
            pystray.Menu.SEPARATOR,
            m("恢复日常灯效并退出", finish),
        ),
    )
    tray.run()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--check-install", action="store_true")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args()
    os.chdir(ROOT)
    data_folder().mkdir(parents=True, exist_ok=True)
    log_name = "check.log" if args.check_install else "demo.log" if args.demo else "studio.log"
    logging.basicConfig(
        handlers=[
            RotatingFileHandler(
                data_folder() / log_name, maxBytes=256000, backupCount=2, encoding="utf8"
            )
        ],
        level=logging.INFO,
        format="%(asctime)s %(message)s",
    )
    if args.check_install:
        # Validate lazy Windows imports without starting the worker, opening a
        # device or touching the user's Startup folder.
        import hid
        import pystray

        from studio.startup import Shortcut

        if not callable(hid.enumerate) or not pystray.Icon.HAS_MENU:
            raise RuntimeError("Desktop libraries unavailable")
        Shortcut._new()
        icon_image()
        logging.info("Windows dependencies loaded, v%s", __version__)
        return
    url = "http://127.0.0.1:%d/" % (8769 if args.demo else 8766)
    if not args.demo:
        handle, acquired = mutex()
        if not acquired:
            opener = build_opener(ProxyHandler({}))
            for _ in range(6):
                try:
                    with opener.open(url + "api/health", timeout=0.5) as res:
                        if json.load(res).get("app") == "t88-studio":
                            if not args.background:
                                open_ui(url)
                            return
                except (OSError, ValueError):
                    pass
                time.sleep(0.15)
            raise RuntimeError("已有 AI 哨灯在运行，请先从托盘退出。")
    rt = Runtime(args.demo)
    server = make_server(rt)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        rt.start()
        if not args.background:
            open_ui(url)
        if args.demo:
            rt.stop.wait()
        else:
            tray_main(rt, url, server)
    finally:
        server.shutdown()
        server.server_close()
        rt.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.exception("Studio stopped")
        if "--background" not in sys.argv:
            ctypes.windll.user32.MessageBoxW(None, str(exc), "AI 哨灯 · T88", 0x10)
        raise
