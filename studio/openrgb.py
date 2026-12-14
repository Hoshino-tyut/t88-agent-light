"""Small loopback-only OpenRGB SDK client. Negotiate the documented v3 wire layout."""

from __future__ import annotations

import hashlib
import select
import socket
import struct
import time
from collections import Counter
from contextlib import closing
from dataclasses import dataclass

PORT = 6742
VERSION = struct.pack("<I", 3)
HEADER = struct.Struct("<4sIII")
KEYBOARD = 5


class SDKError(OSError):
    pass


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, n):
        start = self.pos
        self.pos += n
        if self.pos > len(self.data):
            raise SDKError("OpenRGB 设备信息不完整")
        return self.data[start : self.pos]

    def integer(self, n=4):
        return int.from_bytes(self.take(n), "little")

    def string(self):
        return self.take(self.integer(2)).rstrip(b"\0").decode("utf8", "replace")


@dataclass
class Keyboard:
    index: int
    key: str
    name: str
    count: int
    colors: bytes
    active: int
    direct: int
    modes: list[bytes]

    @property
    def supported(self):
        return (
            self.direct >= 0
            and self.active < len(self.modes)
            and 0 < self.count <= 4096
            and len(self.colors) == 4 * self.count
        )


def keyboard(index, data):
    r = Reader(data)
    if r.integer() != len(data):
        raise SDKError("OpenRGB 数据长度错误")
    if r.integer() != KEYBOARD:
        return None
    name, vendor, _, _, serial, location = [r.string() for _ in range(6)]
    identity = "\0".join((vendor, name, serial or location)).encode()
    key = hashlib.sha256(identity).hexdigest()[:32]
    num_modes, active = r.integer(2), r.integer()
    modes = []
    direct = -1
    for i in range(num_modes):
        start = r.pos
        label = r.string().strip().casefold()
        values = struct.unpack("<12I", r.take(48))
        r.take(4 * r.integer(2))
        modes.append(data[start : r.pos])
        if label == "direct" or (direct < 0 and values[1] & 32 and values[-1] == 1):
            direct = i
    for _ in range(r.integer(2)):
        r.string()
        r.take(16)
        r.take(r.integer(2))
    count = r.integer(2)
    for _ in range(count):
        r.string()
        r.take(4)
    colors = r.take(4 * r.integer(2))
    return Keyboard(index, key, name[:100], count, colors, active, direct, modes)


class SDK:
    def __init__(self, port=PORT):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=0.8)
        self.deadline = time.monotonic() + 3
        try:
            version = self.ask(40, 0, VERSION)
            if len(version) != 4 or int.from_bytes(version, "little") < 3:
                raise SDKError("需要支持 SDK 协议 3 或更新版本的 OpenRGB")
            self.send(50, 0, b"Agent Light\0")
        except Exception:
            self.close()
            raise

    def close(self):
        self.sock.close()

    def read(self, n):
        data = bytearray()
        while len(data) < n:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise SDKError("OpenRGB 响应超时")
            self.sock.settimeout(min(remaining, 1))
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise SDKError("OpenRGB 连接已断开")
            data.extend(chunk)
        return bytes(data)

    def send(self, op, index, body=b""):
        self.sock.sendall(HEADER.pack(b"ORGB", index, op, len(body)) + body)

    def ask(self, op, index=0, body=b""):
        self.send(op, index, body)
        magic, idx, packet, n = HEADER.unpack(self.read(16))
        if magic != b"ORGB" or idx != index or packet != op or n > 2**21:
            raise SDKError("OpenRGB 设备列表已变化或协议不匹配")
        return self.read(n)

    def keyboards(self):
        raw = self.ask(0)
        count = int.from_bytes(raw, "little")
        if len(raw) != 4 or count > 128:
            raise SDKError("OpenRGB 设备数量异常")
        result = []
        for index in range(count):
            device = keyboard(index, self.ask(1, index, VERSION))
            if device:
                result.append(device)
        return result


def discover(port=PORT):
    with closing(SDK(port)) as sdk:
        items = sdk.keyboards()
    counts = Counter(d.key for d in items)
    return [
        dict(
            id=d.key,
            name=d.name,
            leds=d.count,
            supported=d.supported and counts[d.key] == 1,
            reason="无法唯一识别"
            if counts[d.key] > 1
            else ""
            if d.supported
            else "缺少可用的逐灯模式",
        )
        for d in items
    ]


class OpenRGB:
    """One selected keyboard. Keep the original state in memory during a takeover."""

    openrgb = True

    def __init__(self, key, port=PORT):
        self.key = key
        self.port = port
        self.sdk = None
        self.ready = False
        self.problem = "正在连接本机 OpenRGB"
        self.name = ""
        self.retry = 0
        self.original = None
        self.device = None
        self.claimed = False

    def select_keyboard(self):
        self.sdk.deadline = time.monotonic() + 3
        matches = [d for d in self.sdk.keyboards() if d.key == self.key]
        if len(matches) != 1 or not matches[0].supported:
            raise SDKError("未找到唯一且支持逐灯控制的目标键盘，请重新检测")
        d = matches[0]
        if self.original and (
            d.count != self.original.count or len(d.modes) != len(self.original.modes)
        ):
            raise SDKError("设备能力已变化，请重新选择键盘")
        self.device = d
        self.name = d.name

    def check(self, force=False):
        if self.sdk:
            if not select.select([self.sdk.sock], [], [], 0)[0]:
                return True
            # Indexes may have changed. Never send to a stale device slot.
            self.drop("OpenRGB 连接或设备列表已变化，正在重新检测")
        if not force and time.monotonic() < self.retry:
            return False
        try:
            self.sdk = SDK(self.port)
            self.select_keyboard()
            self.ready = True
            self.problem = ""
        except OSError as exc:
            self.drop(
                str(exc)
                if isinstance(exc, SDKError)
                else "请在 OpenRGB 启动本机 SDK 服务器（127.0.0.1 · 6742）"
            )
        return self.ready

    def drop(self, problem):
        if self.sdk:
            self.sdk.close()
        self.sdk = None
        self.claimed = False
        self.ready = False
        self.problem = problem
        self.retry = time.monotonic() + 2

    def packet(self, op, payload):
        if select.select([self.sdk.sock], [], [], 0)[0]:
            raise SDKError("OpenRGB 设备列表已变化")
        self.sdk.send(op, self.device.index, struct.pack("<I", 4 + len(payload)) + payload)

    def set_mode(self, device, index):
        self.packet(1101, struct.pack("<I", index) + device.modes[index])

    def set_colors(self, colors):
        self.packet(1050, struct.pack("<H", self.device.count) + colors)

    def restore(self):
        if self.original:
            old = self.original
            if not self.claimed and self.device.active != self.device.direct:
                self.set_mode(self.device, self.device.direct)
            self.set_colors(old.colors)
            if old.active != old.direct:
                self.set_mode(old, old.active)
            self.original = None
            self.claimed = False

    def write(self, frame, switch):
        if not self.ready:
            return False
        try:
            if frame.mode == 0:
                self.restore()
                return True
            if not self.claimed:
                self.select_keyboard()
                if self.original is None:
                    self.original = self.device
                if self.device.active != self.device.direct:
                    self.set_mode(self.device, self.device.direct)
                self.claimed = True
            pixel = (
                bytes(max(1, round(c * frame.bright / 5)) if c else 0 for c in frame.rgb)
                + b"\0"
            )
            self.set_colors(pixel * self.device.count)
            return True
        except OSError:
            self.drop("OpenRGB 灯效发送失败，正在重新连接")
            return False

    def close(self):
        try:
            if self.ready:
                self.restore()
        except OSError:
            pass
        finally:
            self.drop("正在重新连接 OpenRGB")
            self.retry = 0
