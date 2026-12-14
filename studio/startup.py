"""Manage only a shortcut belonging to this installation in the user's Startup folder."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from subprocess import list2cmdline


def launch_target(script, executable, frozen):
    if frozen:
        return executable, "--background"
    return executable.with_name("pythonw.exe"), list2cmdline([str(script), "--background"])


def for_application(script):
    from win32com.shell import shell, shellcon

    folder = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_STARTUP, 0, 0))
    exe, args = launch_target(script, Path(sys.executable), getattr(sys, "frozen", False))
    return Shortcut(folder / "AI 哨灯 T88.lnk", exe, args, script.parent)


@dataclass(frozen=True)
class Shortcut:
    path: Path
    executable: Path
    arguments: str
    folder: Path

    @staticmethod
    def _new():
        import pythoncom
        from win32com.shell import shell

        link = pythoncom.CoCreateInstance(
            shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink
        )
        return link, link.QueryInterface(pythoncom.IID_IPersistFile)

    def enabled(self):
        if not self.path.is_file():
            return False
        from subprocess import list2cmdline

        import pywintypes
        from win32com.shell import shell

        try:
            link, storage = self._new()
            storage.Load(str(self.path))
            target = Path(link.GetPath(shell.SLGP_RAWPATH)[0])
            args = link.GetArguments()
            # WSH also quotes script paths that contain no spaces.
            if args.startswith('"') and args.endswith('" --background'):
                args = list2cmdline([args[1 : -len('" --background')], "--background"])
            return target == self.executable and args == self.arguments
        except (OSError, pywintypes.com_error):
            return False

    def set_enabled(self, enabled):
        if self.enabled():
            if not enabled:
                self.path.unlink()
            return
        if not enabled:
            return
        if self.path.exists():
            raise FileExistsError("另一份哨灯已启用开机自启，请先在原程序中关闭。")
        if not self.executable.is_file():
            raise FileNotFoundError(self.executable)
        link, storage = self._new()
        link.SetPath(str(self.executable))
        link.SetArguments(self.arguments)
        link.SetWorkingDirectory(str(self.folder))
        link.SetDescription("登录后在托盘启动 AI 哨灯 T88")
        storage.Save(str(self.path), True)
