from pathlib import Path
import struct
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
import contextlib
import io

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gamepad_bluetooth import REPORT_MAP, ReportSource, ReportScheduler, encode_report, neutral_report, describe_report, feedback_kind
from gamepad_control import GamepadState
from esp_telemetry import PACKET, TELEMETRY_UUID

try:
    import dbus
    from bluez_gamepad import BluetoothGamepad, Characteristic, uuid
except ImportError:
    BluetoothGamepad = None


class ReportTests(unittest.TestCase):
    def test_small_stick_noise_uses_exact_neutral_value(self):
        state = GamepadState()
        state.axes = {0: 0.008, 1: -0.01, 3: 0.02, 4: -0.03}
        self.assertEqual(encode_report(state), neutral_report())

    def test_diagnostics_show_ps4_options_and_circle(self):
        state = GamepadState()
        state.buttons = {305: True, 315: True}
        description = describe_report(encode_report(state))
        self.assertIn("Options=1", description)
        self.assertIn("círculo=1", description)

    def test_feedback_matches_firmware_rumble_patterns(self):
        self.assertEqual(feedback_kind(bytes([3, 0, 0, 60, 60, 12, 0, 0])), "ativação (1 pulso)")
        self.assertEqual(feedback_kind(bytes([3, 0, 0, 60, 60, 7, 8, 1])), "desativação (2 pulsos)")
        self.assertIsNone(feedback_kind(bytes(8)))
        self.assertIsNone(feedback_kind(bytes(7)))

    def test_neutral_matches_firmware_parser_layout(self):
        self.assertEqual(neutral_report().hex(), "ff7fff7fff7fff7f0000000000000000")
        self.assertEqual(neutral_report(stop=True)[13], 2)

    def test_usb_axes_and_triggers_use_parser_offsets(self):
        state = GamepadState()
        state.axes = {0: -1, 1: 1, 3: 1, 4: -1, 2: -1, 5: 1}
        values = struct.unpack("<6H4B", encode_report(state))
        self.assertEqual(values[:6], (0, 65535, 65535, 0, 0, 1023))

    def test_sony_options_share_and_face_buttons(self):
        state = GamepadState()
        for code, offset, expected in [(304, 13, 1), (305, 13, 2),
                                        (308, 13, 8), (307, 13, 16),
                                        (310, 13, 64), (311, 13, 128),
                                        (314, 14, 4), (315, 14, 8)]:
            state.buttons = {code: True}
            report = encode_report(state)
            self.assertEqual(len(report), 16)
            self.assertEqual(report[offset], expected)

    def test_stop_clears_displaced_sticks(self):
        state = GamepadState()
        state.axes = {0: 1, 1: -1, 3: 1, 4: -1}
        state.buttons = {305: True}
        self.assertEqual(encode_report(state)[:8], neutral_report()[:8])
        self.assertEqual(encode_report(state)[13], 2)

    def test_direction_encoding_matches_parser(self):
        state = GamepadState()
        for x, y, direction in [(0, -1, 1), (1, -1, 2), (1, 0, 3),
                                 (0, 1, 5), (-1, 0, 7), (0, 0, 0)]:
            state.axes = {16: x, 17: y}
            self.assertEqual(encode_report(state)[12], direction)

    def test_hid_descriptor_declares_16_input_and_8_output_bytes(self):
        sizes, report_size, count, report_id = {}, 0, 0, 0
        offset = 0
        while offset < len(REPORT_MAP):
            prefix = REPORT_MAP[offset]
            length = (0, 1, 2, 4)[prefix & 3]
            value = int.from_bytes(REPORT_MAP[offset+1:offset+1+length], "little")
            tag = prefix & 0xFC
            if tag == 0x74:
                report_size = value
            elif tag == 0x94:
                count = value
            elif tag == 0x84:
                report_id = value
            elif tag in (0x80, 0x90):
                key = (report_id, tag)
                sizes[key] = sizes.get(key, 0) + report_size * count
            offset += 1 + length
        self.assertEqual(sizes, {(1, 0x80): 128, (3, 0x90): 64})


class SourceTests(unittest.TestCase):
    def setUp(self):
        self.state = GamepadState()

        class Device:
            def poll(inner):
                return self.state

        self.source = ReportSource(Device())

    def test_first_connection_waits_for_center_and_released_buttons(self):
        self.state.axes[0] = 1
        self.state.buttons[315] = True
        self.assertEqual(self.source.read(), neutral_report())
        self.assertFalse(self.source.ready)
        self.state.axes[0] = 0
        self.state.buttons[315] = False
        self.assertEqual(self.source.read(), neutral_report())
        self.assertTrue(self.source.ready)
        self.state.buttons[315] = True
        self.assertEqual(self.source.read()[14], 8)

    def test_reconnect_requires_centering_again(self):
        self.source.read()
        self.state.axes[1] = -1
        self.assertNotEqual(self.source.read(), neutral_report())
        self.source.reset()
        self.assertEqual(self.source.read(), neutral_report())

    def test_neutral_probe_never_sends_buttons_or_motion(self):
        self.source.neutral = True
        self.state.axes[0] = 1
        self.state.buttons[315] = True
        self.assertEqual(self.source.read(), neutral_report())

    def test_options_press_is_counted_once_until_released(self):
        self.source.read()
        self.state.buttons[315] = True
        self.source.read()
        self.source.read()
        self.assertEqual(self.source.options_serial, 1)
        self.state.buttons[315] = False
        self.source.read()
        self.state.buttons[315] = True
        self.source.read()
        self.assertEqual(self.source.options_serial, 2)

    def test_reconnect_does_not_send_initially_held_options(self):
        self.source.read()
        self.state.buttons[315] = True
        self.source.reset()
        self.assertEqual(self.source.read(), neutral_report())
        self.assertEqual(self.source.options_serial, 0)


@unittest.skipIf(BluetoothGamepad is None, "BlueZ Python não disponível")
class CleanupTests(unittest.TestCase):
    def test_custom_channel_preserves_uuid_and_dispatches_measured_data(self):
        self.assertEqual(uuid(TELEMETRY_UUID), TELEMETRY_UUID)
        session = BluetoothGamepad.__new__(BluetoothGamepad)
        session.source = SimpleNamespace(on_telemetry=Mock())
        data = PACKET.pack(1, 10, 5000, 100, 300, 0, 0, 16384, 10, 20, 30, 255)
        session.on_telemetry(data)
        sample, timestamp = session.source.on_telemetry.call_args.args
        self.assertEqual(sample.real_yaw_rate_dps, 30)
        self.assertTrue(sample.armed)
        self.assertGreater(timestamp, 0)
        with contextlib.redirect_stdout(io.StringIO()):
            session.on_telemetry(bytes(5))
        self.assertEqual(session.source.on_telemetry.call_count, 1)

    def test_output_characteristic_dispatches_firmware_feedback(self):
        output = SimpleNamespace(flags=["write"], properties={}, on_write=Mock())
        value = bytes([3, 0, 0, 60, 60, 7, 8, 1])
        Characteristic.WriteValue(output, value, {})
        output.on_write.assert_called_once_with(value)

    def test_options_reply_is_labeled_without_automatic_rearm(self):
        session = BluetoothGamepad.__new__(BluetoothGamepad)
        session.source = SimpleNamespace(toggle_label="Options")
        session.pending_options_at = 100
        session.debug = False
        output = io.StringIO()
        with patch("bluez_gamepad.time.monotonic", return_value=100.1):
            with contextlib.redirect_stdout(output):
                session.on_output(bytes([3, 0, 0, 60, 60, 7, 8, 1]))
        self.assertIn("após Options: desativação", output.getvalue())
        self.assertIsNone(session.pending_options_at)

    def session(self):
        session = BluetoothGamepad.__new__(BluetoothGamepad)
        session.registered = ["advertisement", "application", "agent"]
        session.peers = {"/org/bluez/hci0/dev_TEST"}
        session.advertisement = SimpleNamespace(path="/advertisement")
        session.agent_path = "/agent"
        session.advertising, session.gatt, session.agents = Mock(), Mock(), Mock()
        session.props, session.bus = Mock(), Mock()
        session.previous_pairable = False
        session.exit_code = 0
        return session

    def test_cleanup_disconnects_ble_link_before_removing_gatt(self):
        session = self.session()
        order = []
        session.advertising.UnregisterAdvertisement.side_effect = lambda *_: order.append("advertisement")
        device = Mock()
        device.Disconnect.side_effect = lambda: order.append("disconnect")
        session.gatt.UnregisterApplication.side_effect = lambda *_: order.append("gatt")
        with patch("bluez_gamepad.dbus.Interface", return_value=device):
            session.cleanup()
        self.assertEqual(order, ["advertisement", "disconnect", "gatt"])
        session.props.Set.assert_called_once_with("org.bluez.Adapter1", "Pairable", False)

    def test_cleanup_retries_temporary_bluez_busy(self):
        session = self.session()
        session.props.Set.side_effect = [dbus.DBusException("busy", name="org.bluez.Error.Busy"), None]
        with patch("bluez_gamepad.dbus.Interface", return_value=Mock()):
            with patch("bluez_gamepad.time.sleep"):
                session.cleanup()
        self.assertEqual(session.props.Set.call_count, 2)
        self.assertEqual(session.exit_code, 0)


class SchedulerTests(unittest.TestCase):
    def moving(self, value):
        state = GamepadState()
        state.axes[1] = value
        return encode_report(state)

    def test_unchanged_state_is_repeated_at_five_hz(self):
        scheduler = ReportScheduler()
        count = sum(scheduler.should_send(neutral_report(), i * 0.02) for i in range(51))
        self.assertEqual(count, 6)

    def test_frequent_axis_changes_are_limited_to_ten_hz(self):
        scheduler = ReportScheduler()
        count = sum(scheduler.should_send(self.moving(0.2 + i * 0.01), i * 0.02) for i in range(51))
        self.assertEqual(count, 11)

    def test_intermediate_samples_are_replaced_by_latest_state(self):
        scheduler = ReportScheduler()
        self.assertTrue(scheduler.should_send(neutral_report(), 0))
        self.assertFalse(scheduler.should_send(self.moving(0.5), 0.02))
        latest = self.moving(-0.5)
        self.assertTrue(scheduler.should_send(latest, 0.1))
        self.assertEqual(scheduler.last, latest)

    def test_centering_is_sent_without_waiting_for_rate_limit(self):
        scheduler = ReportScheduler()
        scheduler.should_send(self.moving(1), 1)
        self.assertTrue(scheduler.should_send(neutral_report(), 1.001))

    def test_arm_and_stop_buttons_are_sent_without_waiting(self):
        scheduler = ReportScheduler()
        scheduler.should_send(neutral_report(), 0)
        state = GamepadState()
        state.buttons[315] = True
        self.assertTrue(scheduler.should_send(encode_report(state), 0.001))
        state.buttons = {305: True}
        self.assertTrue(scheduler.should_send(encode_report(state), 0.002))


if __name__ == "__main__":
    unittest.main()
