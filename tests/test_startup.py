"""Exercise real shortcut files in a temporary directory, never the login folder."""

import tempfile
import unittest
from pathlib import Path

from studio.startup import Shortcut, launch_target


class Startup(unittest.TestCase):
    def test_quoted_pythonw_and_frozen_targets(self):
        script = Path("C:/A folder/T88/t88_studio.py")
        self.assertEqual(
            launch_target(script, Path("C:/A folder/python.exe"), False),
            (
                Path("C:/A folder/pythonw.exe"),
                '"C:\\A folder\\T88\\t88_studio.py" --background',
            ),
        )
        exe = Path("C:/Apps/T88/T88AgentLight.exe")
        self.assertEqual(launch_target(script, exe, True), (exe, "--background"))

    def test_enable_disable_and_no_overwrite(self):
        import sys

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "AI 哨灯 T88.lnk"
            exe = Path(sys.executable)
            ours = Shortcut(path, exe, "--background", exe.parent)
            self.assertFalse(ours.enabled())
            ours.set_enabled(True)
            self.assertTrue(ours.enabled())
            other = Shortcut(path, exe, "--demo", exe.parent)
            self.assertFalse(other.enabled())
            with self.assertRaises(FileExistsError):
                other.set_enabled(True)
            other.set_enabled(False)
            self.assertTrue(ours.enabled())
            ours.set_enabled(False)
            self.assertFalse(path.exists())
