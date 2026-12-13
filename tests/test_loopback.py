"""HTTP integration on a random loopback port, without a keyboard or agent logs."""

import json
import threading
import unittest
from http.client import HTTPConnection

from studio.server import Runtime, make_server


class Loopback(unittest.TestCase):
    def setUp(self):
        runtime = Runtime(demo=True)
        runtime.control(
            dict(action="change", scope="agent", agent="codex", value={"enabled": True})
        )
        self.server = make_server(runtime, port=0)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, url, data=None, **headers):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=2)
        try:
            conn.request(
                "GET" if data is None else "POST",
                url,
                None if data is None else json.dumps(data),
                {"Content-Type": "application/json", **headers},
            )
            response = conn.getresponse()
            return response.status, response.read().decode()
        finally:
            conn.close()

    def test_legacy_events_do_not_erase_named_sessions(self):
        self.assertEqual(
            self.request(
                "/api/state", dict(agent="codex", state="await", session_id="PRIVATE-ID")
            )[0],
            200,
        )
        for state in ("thinking", "idle"):
            self.assertEqual(self.request("/event", dict(agent="codex", state=state))[0], 200)
        status, body = self.request("/api/view")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["active"], "await")
        self.assertNotIn("PRIVATE-ID", body)

    def test_request_validation(self):
        event = dict(agent="codex", state="thinking")
        self.assertEqual(
            self.request("/api/state", event, Origin="https://example.org")[0], 403
        )
        self.assertEqual(self.request("/api/state", event, Host="example.org")[0], 403)
        self.assertEqual(self.request("/api/control", dict(action="quit"))[0], 403)
        for invalid in (
            dict(seq=True),
            dict(turn_id={}),
            dict(session_id="a" * 161),
            dict(outcome="typo"),
        ):
            self.assertEqual(self.request("/api/state", {**event, **invalid})[0], 400)
        self.assertEqual(self.request("/studio/settings.json")[0], 404)
        self.assertEqual(self.request("/api/state", event)[0], 200)
