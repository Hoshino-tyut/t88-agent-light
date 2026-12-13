"""Replay a deterministic multi-session timeline on the simulator only."""

import json
import time
from urllib.request import ProxyHandler, Request, build_opener

BASE = "http://127.0.0.1:8769/api/"
client = build_opener(ProxyHandler({}))


def api(route, message=None):
    req = Request(
        BASE + route,
        json.dumps(message).encode() if message else None,
        {"Content-Type": "application/json"},
    )
    with client.open(req, timeout=3) as response:
        return json.load(response)


def main():
    initial = api("view")
    if not initial.get("demo") or initial["sessions"] or initial["preview"]:
        raise SystemExit("Please start with an idle demo panel.")
    if not initial["settings"]["enabled"] or not all(
        initial["settings"]["profiles"][k]["enabled"] for k in ("codex", "dsh")
    ):
        raise SystemExit("Enable Codex and DeepSeek in the demo panel first.")
    steps = [
        ("codex", "A", "thinking"),
        ("dsh", "B", "thinking"),
        ("codex", "C", "await"),
        ("codex", "C", "idle"),
        ("dsh", "B", "idle"),
        ("codex", "A", "idle"),
    ]
    active = set()
    try:
        for agent, sid, state in steps:
            api("state", dict(agent=agent, session_id=sid, state=state))
            key = (agent, sid)
            if state == "idle":
                active.discard(key)
            else:
                active.add(key)
            print(agent, sid, state, flush=True)
            time.sleep(3)
    finally:
        for agent, sid in active:
            api("state", dict(agent=agent, session_id=sid, state="idle", outcome="cancelled"))


if __name__ == "__main__":
    main()
