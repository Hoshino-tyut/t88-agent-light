"""Replay synthetic client records through the same monitor used on the desktop."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from studio.monitor import SessionMonitor
from studio.server import Runtime


class Replays(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.rt = Runtime(demo=True)
        self.rt.control(dict(action="change", scope="master", value={"enabled": True}))
        self.select("codex")

    def select(self, key):
        self.rt.control(
            dict(action="change", scope="agent", agent=key, value={"enabled": True})
        )
        config = self.rt.agents[key]
        config.log_globs = [str(self.dir / "**" / "*.jsonl")]
        config.process_names = []
        self.monitor = SessionMonitor(config, self.rt.receive, lambda _: None)
        self.monitor.poll()

    def append(self, name, row, end=b"\n"):
        with (self.dir / (name + ".jsonl")).open("ab") as f:
            f.write((json.dumps(row) if isinstance(row, dict) else row).encode() + end)

    def poll(self):
        self.monitor.poll()
        self.rt.engine.step()
        return self.rt.view()

    def test_parallel_files_and_split_record(self):
        for name in ["first", "second"]:
            self.append(
                name, dict(type="event_msg", payload=dict(type="task_started", turn_id="t"))
            )
        self.assertEqual(len(self.poll()["sessions"]), 2)
        self.append(
            "first",
            dict(
                type="response_item",
                payload=dict(type="function_call", name="request_user_input"),
            ),
            end=b"",
        )
        self.assertEqual(self.poll()["active"], "thinking")
        self.append("first", "")
        self.assertEqual(self.poll()["active"], "await")
        self.append(
            "second", dict(type="event_msg", payload=dict(type="task_complete", turn_id="t"))
        )
        self.assertEqual(self.poll()["current"], "await")
        self.append(
            "first", dict(type="event_msg", payload=dict(type="task_complete", turn_id="t"))
        )
        self.assertEqual(self.poll()["current"], "done")

    def test_qoder_and_claude_structured_tool_lifecycle(self):
        for agent in ("qoderwork", "claude_code"):
            self.select(agent)

            def record(role, msg, **meta):
                self.append(agent, dict(type=role, sessionId="s", message=msg, **meta))
                return self.poll()["current"]

            self.assertEqual(record("user", dict(content="task_complete")), "thinking")
            ask = dict(
                stop_reason="tool_use", content=[dict(type="tool_use", name="AskUserQuestion")]
            )
            self.assertEqual(record("assistant", ask), "await")
            self.assertEqual(
                record("assistant", dict(stop_reason="end_turn"), isSidechain=True), "await"
            )
            self.assertEqual(
                record("user", dict(content=[dict(type="tool_result")])), "thinking"
            )
            self.assertEqual(record("assistant", dict(stop_reason="tool_use")), "thinking")
            self.assertEqual(record("assistant", dict(stop_reason="end_turn")), "done")

    def test_abort_failure_and_body_content_are_not_success(self):
        for finish in (
            dict(type="turn_aborted"),
            dict(type="task_complete", error={"message": "oops"}),
        ):
            self.append("a", dict(type="event_msg", payload=dict(type="task_started")))
            self.append(
                "a",
                dict(
                    type="response_item",
                    payload=dict(type="custom_tool_call", name="request_user_input_async"),
                ),
            )
            self.append("a", dict(type="message", role="user", content="task_complete"))
            self.assertEqual(self.poll()["current"], "await")
            self.append("a", dict(type="event_msg", payload=finish))
            self.assertEqual(self.poll()["current"], "base")

    def test_rewritten_log_and_stale_bootstrap(self):
        import os
        import time

        p = self.dir / "app.jsonl"
        self.append("app", dict(type="task_started"))
        os.utime(p, (time.time() - 7200,) * 2)
        self.select("codex")
        self.assertFalse(self.poll()["sessions"])
        p.write_text('{"type":"task_started"}\n', encoding="utf8")
        self.assertEqual(self.poll()["current"], "thinking")
        p.write_text('{"type":"task_complete"}\n', encoding="utf8")
        self.assertEqual(self.poll()["current"], "done")

    def test_old_session_not_revived_on_restart_or_by_log_metadata(self):
        self.append("old", dict(timestamp="2020-01-01T01:00:00Z", type="task_started"))
        self.append("old", dict(type="token_count"))
        self.select("codex")
        self.assertFalse(self.poll()["sessions"])
        self.append("chat", dict(type="task_started", session_id="a"))
        self.append("chat", dict(type="approval_request", session_id="b"))
        self.assertEqual(len(self.poll()["sessions"]), 2)
        self.append("chat", dict(type="task_complete", session_id="a"))
        self.assertEqual(self.poll()["active"], "await")

    def test_large_rollout_final_metadata_does_not_revive_closed_turn(self):
        self.append("session", "x" * 1_100_000)
        self.append(
            "session", dict(type="event_msg", payload=dict(type="task_started", turn_id="one"))
        )
        self.append(
            "session", dict(type="event_msg", payload=dict(type="task_complete", turn_id="one"))
        )
        self.append(
            "session",
            dict(
                type="response_item",
                payload=dict(type="message", role="assistant", phase="final_answer"),
            ),
        )
        self.select("codex")
        self.assertFalse(self.poll()["sessions"])
        self.append("session", dict(type="response_item", payload=dict(type="reasoning")))
        self.assertEqual(self.poll()["current"], "base")
        self.append(
            "session", dict(type="event_msg", payload=dict(type="task_started", turn_id="two"))
        )
        self.assertEqual(self.poll()["current"], "thinking")

    def test_recent_file_with_only_trailing_final_answer_is_not_work(self):
        self.append(
            "session",
            dict(
                type="response_item",
                payload=dict(type="message", role="assistant", phase="final_answer"),
            ),
        )
        self.select("codex")
        self.assertFalse(self.poll()["sessions"])

    def test_late_end_does_not_block_approval_in_new_turn(self):
        for kind, turn in [
            ("task_started", "a"),
            ("task_started", "b"),
            ("task_complete", "a"),
            ("approval_request", "b"),
        ]:
            self.append("turns", dict(type="event_msg", payload=dict(type=kind, turn_id=turn)))
        self.assertEqual(self.poll()["current"], "await")
        self.append(
            "turns", dict(type="event_msg", payload=dict(type="task_complete", turn_id="b"))
        )
        self.assertEqual(self.poll()["current"], "done")
