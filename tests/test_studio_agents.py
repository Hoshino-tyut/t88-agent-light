"""Agent arbitration, profile isolation and v1 -> v2 migration on a recording output."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from studio.lighting import (
    LEGACY,
    MODES,
    STATES,
    Studio,
    compose,
    daily,
    defaults,
    migrate,
    validate,
)
from studio.server import Runtime


class Agents(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.cfg = defaults(False)
        self.cfg["profiles"]["qoderwork"]["enabled"] = True
        self.out = Mock()
        self.out.write.return_value = True
        self.panel = Studio(self.out, self.cfg, clock=lambda: self.now)
        self.step(0)

    def step(self, dt=0.5):
        self.now += dt
        self.panel.step()
        v = self.panel.info()
        return v["lit_agent"], v["current"]

    def send(self, key, state, **kw):
        self.panel.event(key, state, **kw)
        return self.step()

    def test_tie_last_transition_wins_duplicate_cannot_steal(self):
        self.assertEqual(self.send("codex", "thinking"), ("codex", "thinking"))
        self.assertEqual(self.send("dsh", "thinking"), ("dsh", "thinking"))
        self.assertEqual(self.out.write.call_args.args[0].rgb, (70, 221, 237))
        self.assertEqual(self.send("codex", "thinking"), ("dsh", "thinking"))
        self.assertEqual(self.panel.info()["queue"], ["dsh", "codex"])
        self.assertEqual(self.send("dsh", "idle"), ("codex", "thinking"))
        self.assertEqual(self.out.write.call_args.args[0].rgb, (71, 152, 255))

    def test_three_agents_priority_takeover_and_last_finisher(self):
        self.send("qoderwork", "thinking")
        self.send("codex", "await")
        self.assertEqual(self.send("dsh", "thinking"), ("codex", "await"))
        self.assertEqual(self.panel.info()["queue"], ["codex", "dsh", "qoderwork"])
        self.assertEqual(self.send("dsh", "await"), ("dsh", "await"))
        self.assertEqual(self.send("dsh", "idle"), ("codex", "await"))
        self.assertEqual(self.send("codex", "idle"), ("qoderwork", "thinking"))
        self.assertEqual(self.panel.done_until, 0)
        self.assertEqual(self.send("qoderwork", "idle"), ("qoderwork", "done"))
        self.assertEqual(self.step(4), (None, "base"))
        self.assertEqual(self.out.write.call_args.args[0].mode, 9)

    def test_disabled_profiles_preview_without_enabling_and_follow_live(self):
        self.send("codex", "thinking")
        self.panel.preview("await", "claude_code")
        self.assertEqual(self.step(), ("claude_code", "await"))
        self.send("dsh", "await")
        self.assertEqual(self.panel.info()["owner"], "dsh")
        self.assertEqual(self.step(11), ("dsh", "await"))
        self.assertFalse(self.panel.info()["settings"]["profiles"]["claude_code"]["enabled"])
        self.assertEqual(self.send("claude_code", "await"), ("dsh", "await"))

    def test_disabled_handoff_does_not_emit_done_or_revive_state(self):
        self.send("codex", "thinking")
        self.send("dsh", "await")
        cfg = copy.deepcopy(self.cfg)
        cfg["profiles"]["dsh"]["enabled"] = False
        self.panel.configure(cfg)
        self.assertEqual(self.step(), ("codex", "thinking"))
        cfg["profiles"]["codex"]["enabled"] = False
        self.panel.configure(cfg)
        self.assertEqual(self.step(), (None, "base"))
        self.panel.configure(self.cfg)
        self.assertEqual(self.step(), (None, "base"))

    def test_custom_colors_modes_brightness_and_speed_only_affect_the_selected_agent(self):
        self.send("dsh", "thinking")
        before = self.panel.start
        fx = self.cfg["profiles"]["codex"]["thinking"]
        fx.update(kind="builtin", mode=11, color="#35aa78", bright=4, speed=5, colorful=False)
        self.panel.configure(self.cfg)
        self.assertEqual(self.step(), ("dsh", "thinking"))
        self.assertEqual(self.panel.start, before)
        self.assertEqual(self.send("codex", "thinking"), ("codex", "thinking"))
        f = self.out.write.call_args.args[0]
        self.assertEqual(
            (f.mode, f.rgb, f.bright, f.speed, f.colorful), (11, (53, 170, 120), 4, 5, False)
        )

    def test_done_style_of_last_active_agent_is_used(self):
        self.cfg["profiles"]["dsh"]["done"].update(kind="solid", color="#ef712a", bright=3)
        self.panel.configure(self.cfg)
        self.send("dsh", "await")
        self.assertEqual(self.send("dsh", "idle"), ("dsh", "done"))
        self.assertEqual(self.out.write.call_args.args[0].rgb, (239, 113, 42))
        self.assertEqual(self.send("codex", "thinking"), ("codex", "thinking"))
        self.assertEqual(self.send("codex", "idle"), ("codex", "done"))
        self.assertNotEqual(self.out.write.call_args.args[0].rgb, (239, 113, 42))

    def test_all_daily_modes_available_on_every_agent_state(self):
        base = daily(self.cfg)
        for key, profile in self.cfg["profiles"].items():
            for state in STATES:
                for mode in MODES:
                    with self.subTest(agent=key, state=state, mode=mode):
                        settings = copy.deepcopy(self.cfg)
                        fx = settings["profiles"][key][state]
                        fx.update(
                            kind="builtin", mode=mode, colorful=mode != 1, bright=4, speed=2
                        )
                        frame = compose(validate(settings), state, 0, key)
                        preset = {k: v for k, v in fx.items() if k != "kind"}
                        self.assertEqual(frame, daily(dict(base=preset)))
                        self.assertEqual(daily(settings), base)
                        self.assertEqual(compose(settings, state, 1, key), frame)

    def test_native_effects_handoff_and_return_to_original_daily(self):
        self.cfg["profiles"]["codex"]["thinking"].update(kind="builtin", mode=8)
        self.cfg["profiles"]["dsh"]["await"].update(kind="builtin", mode=9)
        self.cfg["profiles"]["codex"]["done"].update(kind="builtin", mode=4)
        self.cfg["base"]["mode"] = 7
        self.panel.configure(self.cfg)
        for key, state, mode in [
            ("codex", "thinking", 8),
            ("dsh", "await", 9),
            ("dsh", "idle", 8),
            ("codex", "idle", 4),
        ]:
            self.send(key, state)
            self.assertEqual(self.out.write.call_args.args[0].mode, mode)
        self.assertEqual(self.step(3), (None, "base"))
        self.assertEqual(self.out.write.call_args.args[0], daily(self.cfg))

    def test_limits_and_effects(self):
        fx = self.cfg["profiles"]["codex"]["thinking"]
        for k in ["solid", "breath", "pulse", "blink", "builtin"]:
            for bright in (1, 3, 5):
                fx.update(kind=k, bright=bright)
                validate(self.cfg)
                frames = [compose(self.cfg, "thinking", i / 10) for i in range(32)]
                self.assertTrue(all(1 <= f.bright <= bright and any(f.rgb) for f in frames))
                self.assertEqual(len(set(frames)) > 1, k in ("breath", "blink", "pulse"))
        for change in (
            {"bright": 0},
            {"mode": 31},
            {"speed": 6},
            {"kind": "off"},
            {"color": "#000000"},
        ):
            old = fx.copy()
            fx.update(change)
            with self.assertRaises(ValueError):
                validate(self.cfg)
            fx.update(old)

    def test_global_switch_and_master_off_preview(self):
        self.send("dsh", "await")
        self.panel.configure(dict(self.cfg, enabled=False))
        self.assertEqual(self.step(), (None, "base"))
        self.panel.preview("done", "codex")
        self.assertEqual(self.step(), ("codex", "done"))
        self.assertEqual(self.step(12), (None, "base"))
        self.panel.configure(self.cfg)
        self.assertEqual(self.step(), ("dsh", "await"))

    def test_migration_preserves_nondefault_colors_and_enabled_flags(self):
        old = dict(
            LEGACY, enabled=False, base=dict(self.cfg["base"], mode=7), thinking="#e500cc"
        )
        cfg = migrate(old, {"codex": True, "dsh": False})
        self.assertEqual(cfg["base"], old["base"])
        self.assertFalse(cfg["enabled"])
        self.assertFalse(cfg["profiles"]["dsh"]["enabled"])
        self.assertEqual(cfg["profiles"]["codex"]["thinking"]["color"], "#e500cc")
        self.assertEqual(migrate(cfg, {"codex": False, "dsh": True}), cfg)

    def test_runtime_partial_update_roundtrip_and_reject_unknown_agents(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "settings.json").write_text(json.dumps(self.cfg), encoding="utf8")
            with patch("studio.server.ROOT", root):
                rt = Runtime()
                original = rt.view()["settings"]
                rt.control(
                    dict(
                        action="change", agent="dsh", scope="done", value=dict(color="#ded033")
                    )
                )
                rt.control(
                    dict(action="change", agent="codex", scope="thinking", value=dict(speed=5))
                )
                with self.assertRaises(ValueError):
                    rt.control(
                        dict(action="change", agent="fake", scope="done", value=dict(speed=2))
                    )
                fresh = Runtime().view()["settings"]
                self.assertEqual(fresh["profiles"]["dsh"]["done"]["color"], "#ded033")
                self.assertEqual(fresh["profiles"]["codex"]["thinking"]["speed"], 5)
                self.assertEqual(
                    fresh["profiles"]["codex"]["done"], original["profiles"]["codex"]["done"]
                )
                self.assertEqual(fresh["base"], original["base"])

    def test_runtime_adapter_registration(self):
        rt = Runtime()
        rt.started = True
        with (
            patch.object(rt, "_save"),
            patch("studio.server.build_adapter", side_effect=lambda *a: Mock(status={})),
        ):
            rt.control(
                dict(action="change", agent="cursor", scope="agent", value=dict(enabled=True))
            )
            adapter = rt.adapters["cursor"]
            adapter.start.assert_called_once()
            rt.callback(dict(agent="cursor", state="await"))
            self.assertEqual(rt.view()["owner"], "cursor")
            rt.control(
                dict(action="change", agent="cursor", scope="agent", value=dict(enabled=False))
            )
            adapter.stop.assert_called_once()
            self.assertIsNone(rt.view()["owner"])
            with self.assertRaises(ValueError):
                rt.callback(dict(agent="cursor", state="thinking"))
