import json
import unittest
from unittest.mock import Mock, patch

from agent_light.adapters import classify_log_line
from agent_light.models import AgentState, StateEvent
from studio.lighting import Output, Studio, defaults, validate
from studio.server import Runtime


class Timeline(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.out = Mock()
        self.out.write.return_value = True
        self.cfg = defaults(import_daily=False)
        self.s = Studio(self.out, self.cfg, clock=lambda: self.now)
        self.step(0)

    def step(self, seconds):
        self.now += seconds
        self.s.step()
        return self.s.info()["current"]

    def test_idle_keepalive_respects_disable_and_does_not_reset_work_animation(self):
        from studio.server import Demo

        for secs in (0, 20):
            now = 0
            output = Demo()
            sent = []
            output.write = lambda frame, switch: sent.append((frame, switch)) or True
            lamp = Studio(output, self.cfg, clock=lambda: now, resync=secs)
            for now in (0, 0.4, 1.5, 3):
                lamp.step()
            writes = len(sent)
            for now in (8, 16, 19.9):
                lamp.step()
            self.assertEqual(len(sent), writes)
            now = 20.1
            lamp.step()
            self.assertEqual(len(sent), writes + int(secs > 0))
            lamp.event("codex", "thinking")
            lamp.step()
            sent.clear()
            for now in (30, 45, 60, 72):
                lamp.step()
            self.assertFalse(any(switch for _, switch in sent))
            lamp.event("codex", "idle", False)
            for now in (80, 80.5, 82):
                lamp.step()
            sent.clear()
            for now in (91, 99):
                lamp.step()
            self.assertFalse(sent)

    def test_complete_restores_even_on_duplicate_idle(self):
        self.s.event("codex", "thinking")
        self.assertEqual(self.step(0.1), "thinking")
        self.s.event("codex", "idle")
        for _ in range(6):
            self.assertEqual(self.step(0.35), "done")
            self.s.event("codex", "idle")
        self.assertEqual(self.step(1), "base")
        self.assertTrue(self.s.info()["synced"])
        self.assertEqual(self.step(32), "base")
        last = self.out.write.call_args.args[0]
        self.assertEqual(last.mode, self.cfg["base"]["mode"])
        self.assertEqual(last.bright, self.cfg["base"]["bright"])
        self.assertTrue(last.colorful)
        self.assertTrue(all(a.args[0].bright > 0 for a in self.out.write.call_args_list))

    def test_priority_and_new_turn_cancel_end(self):
        self.s.event("dsh", "thinking")
        self.s.event("codex", "await")
        self.assertEqual(self.step(0.4), "await")
        self.s.event("codex", "idle")
        self.assertEqual(self.step(0.4), "thinking")
        self.s.event("dsh", "idle")
        self.assertEqual(self.step(0.2), "done")
        self.s.event("codex", "thinking")
        self.assertEqual(self.step(5), "thinking")
        self.assertEqual(self.out.write.call_args.args[0].mode, 1)

    def test_cancel_and_disable_restore(self):
        self.s.event("codex", "thinking")
        self.s.preview("await")
        self.assertEqual(self.step(0.1), "await")
        self.s.configure(dict(self.cfg, enabled=False))
        self.assertEqual(self.step(0.1), "base")
        self.s.event("codex", "idle")
        self.assertEqual(self.step(1), "base")
        self.s.preview("done")
        self.assertEqual(self.step(0.1), "done")
        self.assertEqual(self.step(4), "base")
        self.assertFalse(self.s.info()["settings"]["enabled"])

    def test_finish_retries_failed_device_then_restores(self):
        self.s.event("codex", "thinking")
        self.step(0.2)
        self.s.event("codex", "idle")
        self.out.write.return_value = False
        self.step(4)
        self.assertFalse(self.s.info()["synced"])
        self.out.write.return_value = True
        self.assertEqual(self.step(3), "base")
        self.assertTrue(self.s.info()["synced"])

    def test_close_and_replug(self):
        self.s.event("codex", "await")
        self.step(0.2)
        self.s.shutdown()
        self.assertEqual(self.out.write.call_args.args[0].mode, self.cfg["base"]["mode"])
        self.out.close.assert_called()

    def test_no_blank_or_invalid_preset(self):
        for change in (
            {"mode": 0},
            {"bright": 0},
            {"mode": 30},
            {"bright": -2},
            {"speed": 9},
            {"color": "#000000"},
        ):
            with self.assertRaises(ValueError):
                validate(dict(self.cfg, base=dict(self.cfg["base"], **change)))

    def test_real_log_names_and_hardware_command(self):
        out = Output()
        out.dev = Mock()
        out.dev.apply.return_value = True
        cfg = defaults(False)
        panel = Studio(out, cfg, clock=lambda: self.now)
        for label, target in [
            ("task_started", "thinking"),
            ("exec_approval_request", "await"),
            ("task_complete", "done"),
        ]:
            event = classify_log_line(
                json.dumps({"type": "event_msg", "payload": {"type": label}})
            )
            panel.event("codex", event.value)
            panel.step()
            self.assertEqual(panel.info()["current"], target)
            self.now += 1
        self.now += 3
        for dt in (0, 0.4, 1, 15):
            self.now += dt
            panel.step()
        last = out.dev.apply.call_args_list[-3:]
        for call in last:
            self.assertEqual(call.args, (9, (97, 216, 189), 1, 5, 3))
            self.assertTrue(call.kwargs["mode_switch"])

    def test_old_confirmation_cannot_mark_newer_state_as_written(self):
        self.s.event("codex", "thinking")

        def overlapping(frame, switch):
            self.s.event("codex", "idle")
            return True

        self.out.write.side_effect = overlapping
        self.step(0.3)
        self.assertFalse(self.s.info()["synced"])
        self.out.write.side_effect = None
        self.assertEqual(self.step(0.1), "done")
        self.assertEqual(self.step(3), "base")

    def test_temporary_cycle_hands_back_to_live_state(self):
        self.s.preview("cycle")
        self.assertEqual(self.step(0.2), "thinking")
        self.assertEqual(self.step(3.2), "await")
        self.assertEqual(self.step(2.6), "done")
        self.assertEqual(self.step(3), "base")
        self.s.event("codex", "thinking")
        self.assertEqual(self.step(10), "thinking")
        self.assertIsNone(self.s.info()["preview"])

    def test_device_handoff_and_reconnect(self):
        output = Output()
        with (
            patch("studio.lighting.running_processes", return_value={}) as procs,
            patch("studio.lighting.protocol.device_path", return_value="wired"),
            patch("studio.lighting.protocol.Device") as dev,
        ):
            self.assertTrue(output.check(True))
            procs.return_value = {10: "devicedriver.exe"}
            self.assertFalse(output.check(True))
            dev.return_value.open.return_value.close.assert_called_once()
            self.assertFalse(output.ready)
            procs.return_value = {}
            self.assertTrue(output.check(True))
            self.assertEqual(dev.return_value.open.call_count, 2)

    def test_profile_two_imports_builtin_mode_and_keeps_official_file_readonly(self):
        row = dict(light_id=30, mode=9, brightness=5, speed=3, colorful=True, rgb=[255, 0, 0])
        with (
            patch("studio.lighting.official.read_active_light", return_value=row),
            patch("studio.lighting.official.connect") as write,
        ):
            self.assertEqual(defaults()["base"]["mode"], 9)
            write.assert_not_called()

    def test_codex_quiet_period_is_not_task_completion(self):
        rt = Runtime()
        rt.engine = self.s
        rt.receive(StateEvent("codex", AgentState.THINKING, "log"))
        self.assertEqual(self.step(35), "thinking")
        self.assertGreater(rt.agents["codex"].idle_timeout, 35)
        rt.receive(StateEvent("codex", AgentState.IDLE, "timeout"))
        self.assertEqual(self.step(0.1), "base")
        self.assertNotIn("本轮结束", str(self.s.history))
        rt.receive(StateEvent("codex", AgentState.THINKING, "log"))
        rt.receive(StateEvent("codex", AgentState.IDLE, "log"))
        self.assertEqual(self.step(0.1), "done")


if __name__ == "__main__":
    unittest.main()
