"""Black-box checks for the loopback session API and lighting queue."""

import json
import unittest

from studio.server import Runtime


class Sessions(unittest.TestCase):
    def setUp(self):
        self.rt = Runtime(demo=True)
        self.rt.control(dict(action="change", scope="master", value={"enabled": True}))
        for agent in ["codex", "dsh", "qoderwork"]:
            self.rt.control(
                dict(action="change", agent=agent, scope="agent", value={"enabled": True})
            )

    def send(self, session, state, agent="codex", **more):
        self.rt.callback(dict(agent=agent, session_id=session, state=state, **more))
        self.rt.engine.step()
        return self.rt.view()

    def test_completion_in_a_does_not_stop_b_or_leak_ids(self):
        self.send("private-topic-a", "thinking")
        self.send("private-topic-b", "thinking")
        live = self.send("private-topic-a", "idle")
        self.assertEqual(live["current"], "thinking")
        self.assertEqual(len(live["sessions"]), 1)
        self.assertNotIn("private-topic", json.dumps(live))
        self.assertEqual(self.send("private-topic-b", "idle")["current"], "done")

    def test_delayed_turn_and_out_of_order_delivery(self):
        self.send("a", "thinking", turn_id="old", seq=1)
        self.send("a", "thinking", turn_id="new", seq=2)
        self.send("a", "await", turn_id="new", seq=4)
        self.assertEqual(self.send("a", "thinking", turn_id="new", seq=3)["current"], "await")
        self.assertEqual(self.send("a", "idle", turn_id="old", seq=5)["current"], "await")
        self.send("a", "idle", turn_id="new", seq=6)
        self.assertFalse(self.send("a", "thinking", turn_id="new", seq=4)["sessions"])

    def test_timeout_abort_and_fresh_sibling_never_show_success(self):
        from studio.lighting import Studio
        from studio.server import Demo

        now = 0
        self.rt.engine = Studio(Demo(), self.rt.view()["settings"], clock=lambda: now)
        self.send("a", "thinking")
        now = 800
        self.send("b", "thinking")
        now = 920
        self.rt.expire_sessions()
        self.assertEqual(len(self.rt.view()["sessions"]), 1)
        self.assertEqual(self.send("b", "idle", outcome="cancelled")["current"], "base")
        self.send("c", "await")
        now += 7400
        self.rt.expire_sessions()
        self.rt.engine.step()
        self.assertEqual(self.rt.view()["current"], "base")

    def test_parallel_priority_duplicate_and_disable_cleanup(self):
        self.send("a", "await")
        self.send("c", "thinking", "dsh")
        self.send("b", "thinking")
        panel = self.send("c", "thinking", "dsh")
        self.assertEqual(
            [row["state"] for row in panel["sessions"]], ["await", "thinking", "thinking"]
        )
        self.assertEqual([row["agent"] for row in panel["sessions"]], ["codex", "codex", "dsh"])
        self.assertEqual(self.send("a", "idle")["owner"], "codex")
        self.rt.control(
            dict(action="change", agent="codex", scope="agent", value={"enabled": False})
        )
        current = self.rt.view()
        self.assertEqual(current["queue"], ["dsh"])
        self.assertEqual(len(current["sessions"]), 1)
        self.assertEqual(current["monitors"]["codex"]["enabled"], False)
        self.assertEqual(current["monitors"]["dsh"]["mode"], "demo")

    def test_dismiss_only_one_stuck_session_without_false_completion(self):
        a = self.send("a", "await")["sessions"][0]
        self.send("b", "thinking")
        self.rt.control(dict(action="dismiss", number=a["number"]))
        self.rt.engine.step()
        v = self.rt.view()
        self.assertEqual(v["current"], "thinking")
        self.assertEqual(len(v["sessions"]), 1)
        self.rt.control(dict(action="dismiss", number=v["sessions"][0]["number"]))
        self.rt.engine.step()
        self.assertEqual(self.rt.view()["current"], "base")
        with self.assertRaises(ValueError):
            self.rt.control(dict(action="dismiss", number=a["number"]))
