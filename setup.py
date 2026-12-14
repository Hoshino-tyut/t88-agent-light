"""Build the per-user Windows package from a clean checkout."""

import sys
from importlib.metadata import distribution
from pathlib import Path

from cx_Freeze import Executable, setup

from studio import __version__
from t88_studio import icon_image

build = Path("build")
build.mkdir(exist_ok=True)
icon = build / "T88.ico"
icon_image().save(icon, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128)])

assets = [
    "studio/layout.json",
    "studio/public/index.html",
    "studio/public/icon.svg",
    "studio/public/panel.js",
    "studio/public/panel.css",
    "LICENSE",
    "THIRD_PARTY_NOTICES.md",
    "README.md",
]
files = [(name, name) for name in assets]
files.append((Path(sys.base_prefix) / "LICENSE.txt", "notices/Python.txt"))
for package in ("cx_Freeze", "freeze-core", "pystray", "six", "pillow", "hidapi", "pywin32"):
    dist = distribution(package)
    notices = [
        path
        for path in dist.files
        if ".dist-info/" in str(path) and path.name.lower().startswith(("license", "copying"))
    ]
    if not notices:
        raise RuntimeError(f"Missing license for {package}")
    if package == "pystray":
        for path in dist.files:
            if path.parts[0] == "pystray" and path.suffix == ".py":
                files.append(
                    (path.locate(), Path("notices") / f"{package}-{dist.version}" / path)
                )
    for path in notices:
        relative = Path(*path.parts[1:])
        files.append((path.locate(), Path("notices") / f"{package}-{dist.version}" / relative))

setup(
    name="T88AgentLight",
    version=__version__,
    description="T88 Agent Light",
    author="Hoshino",
    url="https://github.com/Hoshino-tyut/t88-agent-light",
    packages=[],
    options={
        "build_exe": {
            "includes": ["pystray._win32", "hid", "pythoncom", "win32com.shell.shell"],
            "excludes": ["tkinter", "unittest", "pydoc", "test", "setuptools", "pip"],
            # Only compile our modules. Never let a package directory be
            # copied wholesale with settings, local logs or npm dependencies.
            "zip_include_packages": ["agent_light", "studio", "sentry"],
            "zip_exclude_packages": ["*"],
            "include_files": files,
            "replace_paths": [(str(Path.cwd()), ""), ("*", "")],
            "include_msvcr": True,
        },
        "bdist_msi": {
            "all_users": False,
            "upgrade_code": "{850EBE50-7053-40C9-811C-5CDE406E5613}",
            "initial_target_dir": r"[LocalAppDataFolder]\Programs\T88AgentLight",
            "directories": [("ProgramMenuFolder", "TARGETDIR", ".")],
            "install_icon": str(icon),
            "add_to_path": False,
            "launch_on_finish": False,
            "output_name": f"T88-Agent-Light-{__version__}-win64.msi",
        },
    },
    executables=[
        Executable(
            script=str(Path("t88_studio.py").resolve()),
            base="gui",
            icon=str(icon),
            target_name="T88AgentLight.exe",
            shortcut_name="T88 Agent Light",
            shortcut_dir="ProgramMenuFolder",
        )
    ],
)
