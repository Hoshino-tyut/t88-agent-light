"""Review the tracked tree only. Never print matching secrets or log content."""

import re
import subprocess
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
BLOCK = re.compile(
    rb"(?i)(?:[a-z]:[\\/]+(?:users|downloads|projects|codex|dsh-data)[\\/]"
    rb"|/(?:Users|home)/[^/\s]+/|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    rb"|(?:gh[pousr]_|github_pat_|sk-[A-Za-z0-9_-]{2})[A-Za-z0-9_-]{22,}"
    rb"|AKIA[A-Z0-9]{16}|Bearer [A-Za-z0-9_.-]{25,})"
)
BANNED = {
    "node_modules",
    ".venv",
    "__pycache__",
    "settings.json",
    "openrgb.json",
    "demo.json",
    "agent_light_config.json",
    "vendor",
    "captures",
    ".env",
    "config.json",
}
SUFFIXES = {
    ".py",
    ".js",
    ".jsx",
    ".html",
    ".css",
    ".svg",
    ".md",
    ".json",
    ".yml",
    ".cmd",
    ".toml",
    ".txt",
}
META = {".gitignore", ".gitattributes", "LICENSE"}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def main():
    files = git("ls-files", "-s", "-z").split(b"\0")
    problems = []
    count = 0
    for row in files:
        if not row:
            continue
        meta, name = row.split(b"\t", 1)
        mode, oid, stage = meta.split()
        path = PurePosixPath(name.decode("utf8"))
        count += 1
        if (
            mode not in (b"100644", b"100755")
            or stage != b"0"
            or BANNED.intersection(path.parts)
            or (path.suffix not in SUFFIXES and str(path) not in META)
        ):
            problems.append(f"Review file type: {path}")
            continue
        data = git("cat-file", "blob", oid.decode("ascii"))
        if b"\0" in data or len(data) > 1_000_000 or BLOCK.search(data):
            problems.append(f"Review contents: {path}")
    if not count or problems:
        raise SystemExit("\n".join(problems) or "No tracked files")
    print(f"{count} tracked files passed the release checks.")


if __name__ == "__main__":
    main()
