"""Exercise panel discovery and lighting output on a local SDK server, with no USB devices."""

import json
import socketserver
import struct
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from studio import openrgb
from studio.lighting import Studio, defaults
from studio.server import Runtime


def string(text):
    raw = text.encode() + b"\x00"
    return struct.pack("<H", len(raw)) + raw


def mode(name, direct):
    return string(name) + struct.pack(
        "<12IH", 1, 32 if direct else 0, 0, 5, 0, 5, 0, 0, 2, 5, 0, int(direct), 0
    )


ORIGINAL = b"\x11\x22\x33\x00\x44\x55\x66\x00"


def device(name, kind=5, serial="private-serial", direct=True):
    details = struct.pack("<I", kind) + b"".join(
        map(string, (name, "Brand", "Board", "1", serial, "usb-private"))
    )
    modes = struct.pack("<Hi", 2 if direct else 1, 0) + mode("Wave", False)
    if direct:
        modes += mode("Direct", True)
    zone = struct.pack("<H", 1) + string("Keys") + struct.pack("<4IH", 1, 2, 2, 2, 0)
    leds = struct.pack("<H", 2) + string("A") + bytes(4) + string("B") + bytes(4)
    body = details + modes + zone + leds + struct.pack("<H", 2) + ORIGINAL
    return struct.pack("<I", 4 + len(body)) + body


class Client(socketserver.StreamRequestHandler):
    def handle(self):
        while header := self.rfile.read(16):
            magic, idx, op, size = struct.unpack("<4sIII", header)
            body = self.rfile.read(size)
            host = self.server
            if magic != b"ORGB":
                return
            if op == 40:
                if body != struct.pack("<I", 3):
                    return
                response = struct.pack("<I", 6)
            elif op == 50:
                continue
            elif op == 0:
                response = struct.pack("<I", len(host.devices))
            elif op == 1 and body == struct.pack("<I", 3):
                response = host.devices[idx]
            else:
                host.writes.append((idx, op, body))
                continue
            self.wfile.write(struct.pack("<4sIII", b"ORGB", idx, op, len(response)) + response)


class OpenRGBTests(unittest.TestCase):
    def setUp(self):
        host = self.host = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Client)
        host.daemon_threads = True
        host.devices = [
            device("Mouse", 6),
            device("Board"),
            device("Unsupported", direct=False),
        ]
        host.writes = []
        self.port = host.server_address[1]
        threading.Thread(target=host.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(host.server_close)
        self.addCleanup(host.shutdown)

    def test_scan_is_read_only_and_filters_non_keyboards(self):
        items = openrgb.discover(self.port)
        self.assertEqual(
            [(d["name"], d["supported"]) for d in items],
            [("Board", True), ("Unsupported", False)],
        )
        self.assertNotIn("private", json.dumps(items))
        self.assertEqual(self.host.writes, [])

    def test_only_selected_keyboard_changes_then_original_pixels_and_mode_return(self):
        key = openrgb.discover(self.port)[0]["id"]
        output = openrgb.OpenRGB(key, self.port)
        self.addCleanup(output.close)
        self.assertTrue(output.check())
        cfg = defaults(False)
        cfg["profiles"]["codex"]["thinking"].update(kind="solid", color="#ff6432", bright=2)
        studio = Studio(output, cfg)
        studio.step()
        self.assertEqual(self.host.writes, [])
        studio.event("codex", "thinking")
        studio.step()
        studio.event("codex", "idle", completed=False)
        studio.step()
        output.close()
        for _ in range(40):
            if len(self.host.writes) >= 4:
                break
            time.sleep(0.01)
        writes = self.host.writes
        self.assertEqual(
            [(d, p) for d, p, _ in writes], [(1, 1101), (1, 1050), (1, 1050), (1, 1101)]
        )
        self.assertEqual(writes[1][2], struct.pack("<IH", 14, 2) + bytes([102, 40, 20, 0]) * 2)
        self.assertEqual(writes[2][2][6:], ORIGINAL)
        self.assertEqual(writes[-1][2][8:], mode("Wave", False))

    def test_panel_keeps_native_presets_and_sessions_when_switching_in_demo(self):
        rt = Runtime(demo=True)
        self.addCleanup(rt.close)
        self.assertEqual(rt.view()["output"]["driver"], "t88")
        rt.control(
            dict(
                action="change",
                scope="thinking",
                agent="codex",
                value={"kind": "builtin", "mode": 11},
            )
        )
        native = rt.view()["settings"]
        rt.callback(dict(agent="codex", session_id="A", state="thinking"))
        scan = rt.control(dict(action="scan"))
        self.assertEqual(scan["output"]["driver"], "t88")
        item = scan["output"]["devices"][0]
        chosen = rt.control(dict(action="output", driver="openrgb", device=item["id"]))
        self.assertEqual(chosen["output"]["driver"], "openrgb")
        self.assertEqual(chosen["settings"]["profiles"]["codex"]["thinking"]["kind"], "breath")
        self.assertEqual(chosen["owner"], "codex")
        with self.assertRaises(ValueError):
            rt.control(
                dict(action="change", scope="done", agent="codex", value={"kind": "builtin"})
            )
        rt.control(dict(action="change", scope="done", agent="codex", value={"kind": "pulse"}))
        again = rt.control(dict(action="output", driver="t88"))
        self.assertEqual(again["settings"], native)
        self.assertEqual(again["owner"], "codex")
        second = rt.control(dict(action="output", driver="openrgb", device=item["id"]))
        self.assertEqual(second["settings"]["profiles"]["codex"]["done"]["kind"], "pulse")

    def test_restart_and_missing_device_never_fall_back_to_another_keyboard(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rt = Runtime(rgb_port=self.port, folder=root)
            rt.control(
                dict(
                    action="change",
                    scope="thinking",
                    agent="codex",
                    value={"kind": "builtin", "mode": 11},
                )
            )
            before = (root / "settings.json").read_bytes()
            key = rt.control(dict(action="scan"))["output"]["devices"][0]["id"]
            rt.control(dict(action="output", driver="openrgb", device=key))
            rt.control(
                dict(action="change", scope="thinking", agent="codex", value={"kind": "pulse"})
            )
            rt.close()
            self.host.devices = [device("Replacement", serial="other")]
            fresh = Runtime(rgb_port=self.port, folder=root)
            self.addCleanup(fresh.close)
            self.assertEqual(fresh.view()["output"]["driver"], "openrgb")
            self.assertEqual(
                fresh.view()["settings"]["profiles"]["codex"]["thinking"]["kind"], "pulse"
            )
            self.assertEqual((root / "settings.json").read_bytes(), before)
            saved = openrgb.OpenRGB(key, self.port)
            self.addCleanup(saved.close)
            self.assertFalse(saved.check())
            self.assertEqual(self.host.writes, [])
            self.host.devices = [device("Board"), device("Board")]
            self.assertFalse(any(item["supported"] for item in openrgb.discover(self.port)))
            self.assertFalse(saved.check(force=True))
            self.assertEqual(self.host.writes, [])
