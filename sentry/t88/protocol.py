"""T88 (狼途) 灯控协议。

全部来自对官方 DeviceDriver.exe 流量的抓包与真机验证（2026-11-19）：

- 设备：有线 VID 0x0C45 / PID 0x8006，接口 MI_02，usage_page 0xFF13，usage 0x0001
- 传输：只有 Feature Report，65 字节原始缓冲（buf[0] 恒为 0x00，不是 Report ID 字段），
        OUT 管道不可用（WriteFile / HidD_SetOutputReport 一律 ERROR_GEN_FAILURE）
- 一帧 65 字节的布局：
      [0]  0x00
      [1]  槽位/灯效序号 slot（和数据库 t_light_data.light_id 一致）
      [2]  R
      [3]  G
      [4]  B
      [9]  colorful 标志（数据库 t_light_data.colorful）
           1 = 灯效自带动画/多彩，固件忽略 RGB
           0 = 纯色，固件用 RGB
      [10] 亮度 brightness（本项目最大 5）
      [11] 速度 speed（最大 5）
      [15] 0xAA  [16] 0x55   帧尾校验标记
- 一次“应用灯效”= 4 帧，帧间隔约 31~47ms：
      SET 00 04 18   (prepare)
      SET 00 04 13   (begin, [9]=1)
      SET 00 01 slot R G B ... colorful brightness speed ... AA 55
      SET 00 04 F0   (commit)
- 官方进程同时还有两条常驻流量：
      心跳 SET 00 04 02 / SET 00 04 F5 [9]=09 交替，约 78ms 一次
      轮询 GET(IOCTL_HID_GET_FEATURE) 9 字节 00 04 F5 00 00 00 00 00 00，约 125ms 一次
  真机验证表明：把 4 帧发出去后灯立刻变；[9] 用错（比如填了 light_id 而不是 colorful）
  就会看起来“完全没反应”甚至灭灯。
"""

from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes

VID, PID, USAGE_PAGE = 0x0C45, 0x8006, 0xFF13
REPORT_LEN = 65
IOCTL_HID_GET_FEATURE = 0x000B0192

GENERIC_READ, GENERIC_WRITE = 0x80000000, 0x40000000
FILE_SHARE_READ, FILE_SHARE_WRITE = 1, 2
OPEN_EXISTING = 3

HB_INTERVAL = 0.078
POLL_INTERVAL = 0.125
STEP_DELAY = 0.031
DATA_DELAY = 0.047
WARMUP = 0.6

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateFileW.restype = wintypes.HANDLE
_k32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.DeviceIoControl.restype = wintypes.BOOL
_k32.DeviceIoControl.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
    wintypes.LPVOID,
]

_hid = ctypes.WinDLL("hid", use_last_error=True)
_hid.HidD_SetFeature.restype = wintypes.BOOLEAN
_hid.HidD_SetFeature.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.ULONG]


def frame(b1: int = 0, b2: int = 0, extra: dict | None = None) -> bytes:
    f = bytearray(REPORT_LEN)
    f[0] = 0x00
    f[1] = b1
    f[2] = b2
    for i, v in (extra or {}).items():
        f[i] = v
    return bytes(f)


PREPARE = frame(0x04, 0x18)
BEGIN = frame(0x04, 0x13, {9: 0x01})
COMMIT = frame(0x04, 0xF0)
HB_A = frame(0x04, 0x02)
HB_B = frame(0x04, 0xF5, {9: 0x09})


def light_frame(
    slot: int, r: int, g: int, b: int, colorful: int, bright: int, speed: int
) -> bytes:
    return frame(
        0x01,
        0x00,
        {
            1: slot & 0xFF,
            2: r & 0xFF,
            3: g & 0xFF,
            4: b & 0xFF,
            9: colorful & 0xFF,
            10: bright & 0xFF,
            11: speed & 0xFF,
            15: 0xAA,
            16: 0x55,
        },
    )


def device_path() -> str:
    import hid

    for d in hid.enumerate(VID, PID):
        if d.get("usage_page") == USAGE_PAGE:
            path = d["path"]
            return path.decode("utf-8", "replace") if isinstance(path, bytes) else path
    raise RuntimeError("没找到 T88 灯控接口（需要 USB 有线连接，usage_page=0xFF13）")


class Device:
    """一个打开的灯控接口。with Device() as dev: dev.apply(...)"""

    def __init__(self, path: str | None = None):
        self.path = path or device_path()
        self.handle = None
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._io_lock = threading.RLock()

    # --- low level ---------------------------------------------------
    def open(self) -> "Device":
        h = _k32.CreateFileW(
            self.path,
            GENERIC_READ | GENERIC_WRITE,
            FILE_SHARE_READ | FILE_SHARE_WRITE,
            None,
            OPEN_EXISTING,
            0,
            None,
        )
        if h in (None, wintypes.HANDLE(-1).value):
            raise OSError("CreateFile 失败 err=%d" % ctypes.get_last_error())
        self.handle = h
        self._start_background()
        # 预热：后台心跳先跑一小会儿，固件才认后面的写帧（实测少了这步会“假成功”）
        if self._threads:
            time.sleep(WARMUP)
        return self

    def close(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=1)
        self._threads.clear()
        if self.handle:
            _k32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self):
        return self.open() if self.handle is None else self

    def __exit__(self, *exc):
        self.close()
        return False

    def set_feature(self, buf: bytes) -> bool:
        b = ctypes.create_string_buffer(bytes(buf), REPORT_LEN)
        ok = _hid.HidD_SetFeature(self.handle, b, REPORT_LEN)
        return bool(ok)

    def get_feature(self, buf: bytes) -> bytes:
        n = len(buf)
        out = ctypes.create_string_buffer(n)
        got = wintypes.DWORD(0)
        _k32.DeviceIoControl(
            self.handle,
            IOCTL_HID_GET_FEATURE,
            ctypes.create_string_buffer(bytes(buf), n),
            n,
            out,
            n,
            ctypes.byref(got),
            None,
        )
        return out.raw[: got.value]

    # --- background traffic (official driver keeps these running) ----
    def _start_background(self) -> None:
        """心跳 + 轮询必须一直跑。

        实测：关掉这两条流量后，Feature 写会“假成功”（HidD_SetFeature 返回
        TRUE，灯却不动）；把它们打开，写帧才稳定生效。想排查干扰时可以
        SENTRY_T88_NO_BG=1 临时关掉。
        """
        if os.environ.get("SENTRY_T88_NO_BG") == "1":
            return

        def hb():
            i = 0
            while not self._stop.is_set():
                buf = HB_A if i % 2 == 0 else HB_B
                try:
                    with self._io_lock:
                        self.set_feature(buf)
                        self.get_feature(buf)
                except Exception:
                    return
                i += 1
                time.sleep(HB_INTERVAL)

        def poll():
            buf = frame(0x04, 0xF5)
            buf = bytes([0x00, 0x04, 0xF5, 0, 0, 0, 0, 0, 0])
            while not self._stop.is_set():
                try:
                    with self._io_lock:
                        self.get_feature(buf)
                except Exception:
                    return
                time.sleep(POLL_INTERVAL)

        for fn in (hb, poll):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self._threads.append(t)

    # --- high level ---------------------------------------------------
    def apply(
        self,
        slot: int,
        rgb: tuple[int, int, int],
        colorful: int,
        bright: int,
        speed: int,
        mode_switch: bool = False,
    ) -> bool:
        """完整写灯序列，逐帧复刻官方时序（真机已验证）。

        与最初版本的关键差别：prepare/begin 后要各跟一次 GET 回显，数据帧
        与 commit 之间必须夹一个心跳 HB_A，否则固件会“收下但不动”。
        """
        r, g, b = rgb
        # Background heartbeat/poll traffic must not interleave with a
        # multi-frame transaction. The official driver shows no heartbeat
        # between the data and COMMIT frames.
        with self._io_lock:
            ok = self.set_and_get(PREPARE)
            time.sleep(STEP_DELAY)
            ok = self.set_and_get(BEGIN) and ok
            time.sleep(STEP_DELAY)
            ok = self.set_feature(light_frame(slot, r, g, b, colorful, bright, speed)) and ok
            if mode_switch:
                # Official mode switching waits between the 65-byte data frame
                # and COMMIT. Injecting HB_A changes the transaction.
                time.sleep(0.109)
            else:
                time.sleep(DATA_DELAY)
                ok = self.set_and_get(HB_A) and ok
                time.sleep(STEP_DELAY)
            ok = self.set_feature(COMMIT) and ok
            time.sleep(STEP_DELAY)
            return ok

    def set_and_get(self, buf: bytes) -> bool:
        """官方每一帧 SET 后面都跟一次 GET 读回，保持一样的节奏。"""
        ok = self.set_feature(buf)
        try:
            self.get_feature(buf)
        except Exception:
            pass
        return ok

    def apply_color(
        self, rgb: tuple[int, int, int], slot: int = 1, bright: int = 5, speed: int = 3
    ) -> bool:
        """纯色：colorful=0，固件直接用 RGB。"""
        return self.apply(slot, rgb, 0, bright, speed)
