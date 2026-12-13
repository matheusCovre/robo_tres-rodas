import asyncio
import contextlib
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gamepad_control import (
    ABS_RX, ABS_X, ABS_Y, BTN_EAST, BTN_SOUTH, BTN_TL, BTN_WEST,
    BridgeControl, GamepadState, control_robot, inspect_robot, robot_status, run, main,
)


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.state = GamepadState()
        self.control = BridgeControl()

    def arm(self):
        self.state.pressed = {BTN_SOUTH}
        self.assertEqual(self.control.commands(self.state), ["S", "E 1"])
        self.state.pressed.clear()
        self.control.commands(self.state)
        self.state.buttons[BTN_TL] = True

    def test_initial_held_button_does_not_arm(self):
        self.state.event(1, BTN_SOUTH, 1, initial=True)
        self.assertEqual(self.control.commands(self.state), [])
        self.assertFalse(self.control.armed)

    def test_sticks_do_not_move_before_explicit_arm(self):
        self.state.axes[ABS_Y] = -1
        self.state.buttons[BTN_TL] = True
        self.assertEqual(self.control.commands(self.state), [])

    def test_arm_requires_released_l1_and_centered_sticks(self):
        self.state.pressed.add(BTN_SOUTH)
        self.state.buttons[BTN_TL] = True
        self.assertNotIn("E 1", self.control.commands(self.state))
        self.state.buttons[BTN_TL] = False
        self.state.axes[ABS_X] = 1
        self.assertNotIn("E 1", self.control.commands(self.state))

    def test_forward_right_and_rotation_match_wire_coordinates(self):
        self.arm()
        for axis, value, expected in [
            (ABS_Y, -1, "C 0.0000 0.3000 0.0000"),
            (ABS_X, 1, "C 0.3000 0.0000 0.0000"),
            (ABS_RX, -1, "C 0.0000 0.0000 0.3000"),
        ]:
            self.state.axes = {axis: value}
            self.assertEqual(self.control.commands(self.state), [expected])

    def test_diagonal_speed_is_limited_and_deadzone_filters_noise(self):
        self.state.axes = {ABS_X: 1, ABS_Y: -1}
        x, y, _ = self.state.motion(0.3, 0.15)
        self.assertAlmostEqual((x*x + y*y)**0.5, 0.3)
        self.state.axes = {ABS_X: 0.05, ABS_Y: -0.05, ABS_RX: 0.05}
        self.assertEqual(self.state.motion(0.3, 0.15), (0, 0, 0))

    def test_release_l1_sends_immediate_stop(self):
        self.control = BridgeControl(require_l1=True)
        self.arm()
        self.state.axes[ABS_Y] = -1
        self.control.commands(self.state)
        self.state.buttons[BTN_TL] = False
        self.assertEqual(self.control.commands(self.state), ["S"])
        self.assertEqual(self.control.commands(self.state), [])

    def test_default_sends_motion_without_holding_l1(self):
        self.arm()
        self.state.buttons[BTN_TL] = False
        self.state.axes[ABS_Y] = -1
        self.assertEqual(self.control.commands(self.state), ["C 0.0000 0.3000 0.0000"])

    def test_optional_l1_blocks_motion_until_pressed(self):
        self.control = BridgeControl(require_l1=True)
        self.arm()
        self.state.buttons[BTN_TL] = False
        self.state.axes[ABS_Y] = -1
        self.assertEqual(self.control.commands(self.state), [])
        self.state.buttons[BTN_TL] = True
        self.assertEqual(self.control.commands(self.state), ["C 0.0000 0.3000 0.0000"])

    def test_l1_can_be_pressed_on_first_poll_after_arming(self):
        self.control = BridgeControl(require_l1=True)
        self.state.pressed = {BTN_SOUTH}
        self.assertEqual(self.control.commands(self.state), ["S", "E 1"])
        self.state.pressed.clear()
        self.state.buttons[BTN_TL] = True
        self.state.axes[ABS_Y] = -1
        self.assertEqual(self.control.commands(self.state), ["C 0.0000 0.3000 0.0000"])

    def test_centering_sticks_stops_without_disarming(self):
        self.arm()
        self.state.axes[ABS_Y] = -1
        self.control.commands(self.state)
        self.state.axes[ABS_Y] = 0
        self.assertEqual(self.control.commands(self.state), ["S"])
        self.assertTrue(self.control.armed)

    def test_stop_disarms_and_requires_fresh_arm(self):
        for button in (BTN_EAST, BTN_WEST):
            self.setUp()
            self.arm()
            self.state.axes[ABS_Y] = -1
            self.control.commands(self.state)
            self.state.pressed = {button, BTN_SOUTH}
            self.assertEqual(self.control.commands(self.state), ["S", "E 0"])
            self.state.pressed.clear()
            self.assertEqual(self.control.commands(self.state), [])
            self.assertFalse(self.control.armed)

    def test_input_minimum_is_clamped(self):
        self.state.event(2, ABS_X, -32768)
        self.assertEqual(self.state.axes[ABS_X], -1)


class FakeSocket:
    def __init__(self):
        self.sent = []

    async def send(self, message):
        self.sent.append(message)

    async def recv(self):
        return "T 0 0 0 0 0 0"


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_connection_timeout_reports_url_and_network(self):
        args = SimpleNamespace(url="ws://192.168.4.1:81/")
        with patch("websockets.legacy.client.connect", side_effect=TimeoutError()):
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(TimeoutError, "192.168.4.1:81/.*Wi-Fi OmniBot"):
                    await run(args, None)

    def test_status_uses_robot_arm_flag_and_motor_outputs(self):
        self.assertEqual(robot_status("T 46.1 228.6 0.10 -0.20 0.30 1 1 1"),
                         "Robô: ARMADO | motores: 0.10 -0.20 0.30")
        self.assertEqual(robot_status("T 0 0 0 0 0 0"),
                         "Robô: DESARMADO | motores: 0 0 0")
        self.assertIsNone(robot_status("P 0 0 0"))
        self.assertIsNone(robot_status(b"T 0 0 0 0 0 1"))

    async def test_check_only_reads_and_never_sends(self):
        socket = FakeSocket()
        with contextlib.redirect_stdout(io.StringIO()):
            await inspect_robot(socket)
        self.assertEqual(socket.sent, [])

    async def test_usb_disconnect_attempts_stop_and_disarm(self):
        class DisconnectedGamepad:
            def poll(self):
                raise OSError("USB desconectado")

        socket = FakeSocket()
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(OSError, "USB desconectado"):
                await control_robot(socket, DisconnectedGamepad(), BridgeControl())
        self.assertEqual(socket.sent, ["S", "E 0", "S", "E 0"])

    async def test_cancellation_attempts_stop_and_disarm(self):
        class CancelledGamepad:
            def poll(self):
                raise asyncio.CancelledError()

        socket = FakeSocket()
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(asyncio.CancelledError):
                await control_robot(socket, CancelledGamepad(), BridgeControl())
        self.assertEqual(socket.sent[-2:], ["S", "E 0"])


class ErrorDisplayTests(unittest.TestCase):
    def test_empty_exception_still_produces_visible_error(self):
        output = io.StringIO()
        with patch.object(sys, "argv", ["gamepad_control.py", "--check"]):
            with patch("gamepad_control.run", new=AsyncMock(side_effect=OSError())):
                with contextlib.redirect_stderr(output):
                    self.assertEqual(main(), 1)
        self.assertIn("Erro: OSError", output.getvalue())


if __name__ == "__main__":
    unittest.main()
