import contextlib
import io
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gamepad_bluetooth import ReportScheduler, encode_report, neutral_report
from gamepad_control import GamepadState
from keyboard_bluetooth import KeyboardSource, KeyboardState
from simulation_mirror import FirmwareReportState, MirrorEngine, MODELS, SimulationMirror


class DecoderTests(unittest.TestCase):
    def setUp(self):
        self.decoder = FirmwareReportState()
        self.keys = KeyboardState(level=0.6)
        self.keys.focused = True

    def test_forward_uses_firmware_deadzones_and_speed_scale(self):
        self.keys.key_down("up")
        x, y, r, *_ = self.decoder.decode(self.keys.report())
        expected = (((0.6 - 0.22) / 0.78 - 0.12) / 0.88) * 0.7
        self.assertAlmostEqual(y, expected, places=5)
        self.assertEqual((x, r), (0, 0))

    def test_right_and_counterclockwise_use_same_wire_reference(self):
        self.keys.key_down("right")
        self.assertGreater(self.decoder.decode(self.keys.report())[0], 0)
        self.keys.key_up("right")
        self.keys.key_down("q")
        self.assertGreater(self.decoder.decode(self.keys.report())[2], 0)

    def test_enter_toggles_once_per_press_and_space_stops(self):
        self.keys.key_down("return")
        self.assertEqual(self.decoder.decode(self.keys.report())[3], 0)
        self.assertEqual(self.decoder.decode(self.keys.report())[3], 0)
        self.keys.key_up("return")
        self.decoder.decode(self.keys.report())
        self.keys.key_down("return")
        self.assertEqual(self.decoder.decode(self.keys.report())[3], 1)
        self.keys.key_up("return")
        self.keys.key_down("w")
        self.keys.key_down("space")
        decoded = self.decoder.decode(self.keys.report())
        self.assertEqual(decoded[:3], (0, 0, 0))
        self.assertEqual(decoded[6], 1)

    def test_idle_noise_is_filtered(self):
        state = GamepadState()
        state.axes = {0: 0.008, 1: 0.008, 3: -0.008}
        self.assertEqual(self.decoder.decode(encode_report(state))[:3], (0, 0, 0))

    def test_speed_scales_are_validated(self):
        with self.assertRaises(ValueError):
            FirmwareReportState(max_speed=2)


class PhysicsTests(unittest.TestCase):
    def test_force_gain_doubles_torque_without_changing_speed_target_or_packet(self):
        import mujoco
        import numpy as np

        model = mujoco.MjModel.from_xml_path(str(Path(__file__).resolve().parents[1] / "robot_real.xml"))
        engine = MirrorEngine(model)
        before_gain = model.actuator_gainprm.copy()
        before_bias = model.actuator_biasprm.copy()
        packet = [1, 10, 0, 0.7, 0, 1, 1, 0, 0, 0, 1, 0.1, 2]
        unchanged = list(packet)
        engine.step(packet, 10)
        self.assertEqual(packet, unchanged)
        np.testing.assert_allclose(model.actuator_forcerange, [[-0.6, 0.6]] * 3)
        np.testing.assert_allclose(model.actuator_gainprm, before_gain * 2)
        np.testing.assert_allclose(model.actuator_biasprm, before_bias * 2)
        np.testing.assert_allclose(-model.actuator_gainprm[:, 0] / model.actuator_biasprm[:, 2], [30] * 3)
        packet[0], packet[1], packet[-1] = 2, 10.01, 1
        engine.step(packet, 10.01)
        np.testing.assert_allclose(model.actuator_gainprm, before_gain)

    def test_stronger_motors_keep_lateral_translation_stable(self):
        import math
        import mujoco
        import numpy as np

        for sign in (-1, 1):
            model = mujoco.MjModel.from_xml_path(str(Path(__file__).resolve().parents[1] / "robot_real.xml"))
            engine = MirrorEngine(model)
            for _ in range(250):
                mujoco.mj_step(model, engine.data)
            initial = engine.data.qpos[:2].copy()
            angle = 0
            for index in range(1500):
                now = 10 + index * model.opt.timestep
                engine.step([index+1, now, 0.7 * sign, 0, 0, 1, 1, 0, 0, 0, 1, 0.1, 2], now)
                angle += engine.data.qvel[5] * model.opt.timestep
            delta = engine.data.qpos[:2] - initial
            self.assertGreater(-sign * delta[1], 0.8)
            self.assertLess(abs(delta[0]), 0.05)
            self.assertLess(abs(math.degrees(angle)), 12)

    def test_digital_turn_gain_reduces_requested_rotation_only(self):
        import mujoco
        import numpy as np

        path = str(Path(__file__).resolve().parents[1] / "robot_real.xml")
        model = mujoco.MjModel.from_xml_path(path)
        original, reduced = MirrorEngine(model), MirrorEngine(model)
        packet = [1, 10, 0, 0, 0.5, 1, 0, 0, 0, 0, 1, 1]
        for index in range(100):
            now = 10 + index * model.opt.timestep
            packet[:2] = [index + 1, now]
            original.step(packet, now)
            reduced.step(packet[:-1] + [0.1], now)
        np.testing.assert_allclose(reduced.data.ctrl, original.data.ctrl * 0.1, atol=1e-12)
        original, reduced = MirrorEngine(model), MirrorEngine(model)
        packet = [1, 10, 0, 0.5, 0, 1, 0, 0, 0, 0, 1, 1]
        original.step(packet, 10)
        reduced.step(packet[:-1] + [0.1], 10)
        np.testing.assert_allclose(reduced.data.ctrl, original.data.ctrl, atol=1e-12)

    def test_turn_calibration_keeps_heading_correction_at_full_strength(self):
        import math
        import mujoco
        import numpy as np

        model = mujoco.MjModel.from_xml_path(str(Path(__file__).resolve().parents[1] / "robot_real.xml"))
        original, reduced = MirrorEngine(model), MirrorEngine(model)
        for engine in (original, reduced):
            engine.data.qpos[3:7] = [math.cos(0.05), 0, 0, math.sin(0.05)]
        packet = [1, 10, 0, 0.5, 0, 1, 1, 0, 0, 0, 1, 1]
        original.step(packet, 10)
        reduced.step(packet[:-1] + [0.1], 10)
        np.testing.assert_allclose(reduced.data.ctrl, original.data.ctrl, atol=1e-12)

    def test_real_wheel_model_turns_less_with_calibrated_gain(self):
        import mujoco

        path = str(Path(__file__).resolve().parents[1] / "robot_real.xml")
        turns = []
        for gain in (1.0, 0.1):
            model = mujoco.MjModel.from_xml_path(path)
            engine = MirrorEngine(model)
            for _ in range(250):
                mujoco.mj_step(model, engine.data)
            angle = 0.0
            for index in range(500):
                now = 10 + index * model.opt.timestep
                packet = [index + 1, now, 0, 0, 0.5, 1, 0, 0, 0, 0, 1, gain]
                engine.step(packet, now)
                angle += engine.data.qvel[5] * model.opt.timestep
            turns.append(abs(angle))
        self.assertGreater(turns[1], 0)
        self.assertLess(turns[1], turns[0] * 0.3)

    def test_forward_and_stop_reach_both_existing_models(self):
        import mujoco
        import numpy as np

        root = Path(__file__).resolve().parents[1]
        for filename in MODELS.values():
            with self.subTest(model=filename):
                model = mujoco.MjModel.from_xml_path(str(root / filename))
                engine = MirrorEngine(model)
                # sequence, time, right, forward, rotation, armed, hold, field, stop, zero, connected
                packet = [1, 10, 0, 0.3, 0, 1, 0, 0, 0, 0, 1]
                for index in range(100):
                    engine.step(packet, 10 + index * model.opt.timestep)
                self.assertGreater(engine.data.qpos[0], 0.001)
                self.assertTrue(np.isfinite(engine.data.qpos).all())
                self.assertTrue(any(abs(v) > 0 for v in engine.data.ctrl))
                stop = [2, 10.2, 0, 0, 0, 1, 0, 0, 1, 0, 1]
                engine.step(stop, 10.2)
                self.assertTrue(np.all(engine.data.ctrl == 0))
                engine.step(packet, 11)  # Comando velho não reinicia o movimento.
                self.assertTrue(np.all(engine.data.ctrl == 0))

    def test_disarm_and_disconnect_zero_actuators(self):
        import mujoco
        import numpy as np

        model = mujoco.MjModel.from_xml_path(str(Path(__file__).resolve().parents[1] / "robot.xml"))
        engine = MirrorEngine(model)
        moving = [1, 10, 0, 0.4, 0, 1, 0, 0, 0, 0, 1]
        engine.step(moving, 10)
        self.assertTrue(any(abs(v) > 0 for v in engine.data.ctrl))
        engine.step([2, 10.01, 0, 0.4, 0, 0, 0, 0, 0, 0, 1], 10.01)
        self.assertTrue(np.all(engine.data.ctrl == 0))
        engine.step([3, 10.02, 0, 0.4, 0, 1, 0, 0, 0, 0, 1], 10.02)
        engine.step([4, 10.03, 0, 0.4, 0, 1, 0, 0, 0, 0, 0], 10.03)
        self.assertTrue(np.all(engine.data.ctrl == 0))


try:
    from bluez_gamepad import BluetoothGamepad
except ImportError:
    BluetoothGamepad = None


@unittest.skipIf(BluetoothGamepad is None, "BlueZ Python não disponível")
class PublicationTests(unittest.TestCase):
    def test_native_viewer_failure_stops_bluetooth_even_without_closed_event(self):
        failed_process = SimpleNamespace(pid=123, is_alive=lambda: False)
        state = SimpleNamespace(closed=SimpleNamespace(is_set=lambda: False), process=failed_process)
        source = KeyboardSource.__new__(KeyboardSource)
        source.root = SimpleNamespace(update=lambda: None)
        source.tk = SimpleNamespace(TclError=RuntimeError)
        source.shutdown_requested = False
        source.mirror = SimpleNamespace(is_closed=lambda: SimulationMirror.is_closed(state), publish=Mock())
        bridge = BluetoothGamepad.__new__(BluetoothGamepad)
        bridge.source = source
        bridge.closing = False
        bridge.input = SimpleNamespace(publish=Mock())
        bridge.loop = SimpleNamespace(quit=Mock())
        with contextlib.redirect_stdout(io.StringIO()), patch("bluez_gamepad.GLib.timeout_add"):
            self.assertFalse(bridge.tick())
        bridge.input.publish.assert_called_once_with(neutral_report(stop=True))
        self.assertTrue(source.shutdown_requested)

    def test_mirror_receives_only_reports_published_by_bluetooth(self):
        report = neutral_report()
        order = []
        source = SimpleNamespace(read=lambda: report, options_serial=0,
                                 on_report_sent=lambda value, timestamp: order.append(("mirror", value, timestamp)))
        bridge = BluetoothGamepad.__new__(BluetoothGamepad)
        bridge.source = source
        bridge.closing = False
        bridge.scheduler = ReportScheduler()
        bridge.input = SimpleNamespace(properties={"Notifying": False},
                                       publish=lambda value: order.append(("bluetooth", value)))
        bridge.options_serial = bridge.sent_reports = 0
        bridge.debug = False
        with patch("bluez_gamepad.time.monotonic", return_value=10):
            bridge.tick()
            self.assertEqual(order, [])
            bridge.input.properties["Notifying"] = True
            bridge.tick()
            bridge.tick()  # Mesma amostra no mesmo instante não duplica publicações.
        self.assertEqual(order, [("bluetooth", report), ("mirror", report, 10)])

    def test_close_sends_stop_to_bluetooth_and_mirror(self):
        bridge = BluetoothGamepad.__new__(BluetoothGamepad)
        bridge.closing = False
        bridge.source = SimpleNamespace(neutral=False, on_report_sent=Mock())
        bridge.input = SimpleNamespace(publish=Mock())
        bridge.loop = SimpleNamespace(quit=Mock())
        with patch("bluez_gamepad.GLib.timeout_add"), patch("bluez_gamepad.time.monotonic", return_value=10):
            bridge.shutdown()
        bridge.input.publish.assert_called_once_with(neutral_report(stop=True))
        bridge.source.on_report_sent.assert_called_once_with(neutral_report(stop=True), 10)


if __name__ == "__main__":
    unittest.main()
