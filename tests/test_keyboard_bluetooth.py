from pathlib import Path
import struct
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from keyboard_bluetooth import KeyboardSource, KeyboardState


class KeyboardTests(unittest.TestCase):
    def setUp(self):
        self.keyboard = KeyboardState()
        self.keyboard.focused = True

    def axes(self):
        return struct.unpack("<6H4B", self.keyboard.report())[:3]

    def test_w_moves_forward_and_release_returns_to_center(self):
        self.keyboard.key_down("w")
        self.assertLess(self.axes()[1], 32767)
        self.keyboard.key_up("w")
        self.assertEqual(self.axes(), (32767, 32767, 32767))

    def test_default_uses_full_stick_travel(self):
        self.keyboard.key_down("up")
        self.assertEqual(self.axes()[1], 0)

    def test_intensity_adjustment_changes_report_without_changing_direction(self):
        self.keyboard.key_down("up")
        self.keyboard.level = 0.6
        self.assertEqual(self.axes()[1], 13107)
        self.keyboard.level = 1.0
        self.assertEqual(self.axes()[1], 0)

    def test_arrows_and_rotation(self):
        self.keyboard.key_down("right")
        self.assertGreater(self.axes()[0], 32767)
        self.keyboard.key_up("right")
        self.keyboard.key_down("q")
        self.assertLess(self.axes()[2], 32767)

    def test_space_stops_and_requires_releasing_old_movement_key(self):
        self.keyboard.key_down("w")
        self.keyboard.key_down("space")
        self.assertEqual(self.axes(), (32767, 32767, 32767))
        self.assertTrue(self.keyboard.report()[13] & 2)
        self.keyboard.key_up("space")
        self.keyboard.key_down("w")  # Repetição automática da tecla ainda segurada.
        self.assertEqual(self.axes(), (32767, 32767, 32767))
        self.keyboard.key_up("w")
        self.keyboard.key_down("w")
        self.assertLess(self.axes()[1], 32767)

    def test_focus_loss_stops_and_clears_held_keys(self):
        self.keyboard.key_down("w")
        self.keyboard.lose_focus()
        self.assertEqual(self.axes(), (32767, 32767, 32767))
        self.assertTrue(self.keyboard.report()[13] & 2)
        self.assertFalse(self.keyboard.keys)

    def test_enter_is_a_single_held_button_until_release(self):
        self.keyboard.key_down("return")
        self.assertEqual(self.keyboard.report()[14] & 8, 8)
        self.keyboard.key_down("return")
        self.assertEqual(self.keyboard.report()[14] & 8, 8)
        self.keyboard.key_up("return")
        self.assertEqual(self.keyboard.report()[14] & 8, 0)

    def test_enter_while_moving_does_not_toggle_arm(self):
        self.keyboard.key_down("w")
        self.keyboard.key_down("return")
        self.assertEqual(self.keyboard.report()[14] & 8, 0)

    def test_opposite_keys_cancel_translation(self):
        self.keyboard.key_down("up")
        self.keyboard.key_down("down")
        self.assertEqual(self.axes(), (32767, 32767, 32767))

    def test_reconnection_requires_new_key_press(self):
        self.keyboard.key_down("w")
        self.keyboard.reset()
        self.assertEqual(self.axes(), (32767, 32767, 32767))
        self.keyboard.key_down("w")
        self.assertEqual(self.axes(), (32767, 32767, 32767))
        self.keyboard.key_up("w")
        self.keyboard.key_down("w")
        self.assertLess(self.axes()[1], 32767)


class EventLoop:
    """Relógio para repetir Release/Press em passagens separadas do loop gráfico."""

    def __init__(self):
        self.now = 0
        self.callbacks = {}
        self.sequence = 0

    def after(self, delay, callback):
        self.sequence += 1
        self.callbacks[self.sequence] = (self.now + delay, callback)
        return self.sequence

    def after_idle(self, callback):
        return self.after(0, callback)

    def after_cancel(self, token):
        self.callbacks.pop(token, None)

    def advance(self, milliseconds):
        self.now += milliseconds
        for token, (deadline, callback) in list(self.callbacks.items()):
            if deadline <= self.now:
                self.callbacks.pop(token, None)
                callback()


class RepeatTests(unittest.TestCase):
    def setUp(self):
        self.source = KeyboardSource.__new__(KeyboardSource)
        self.source.root = EventLoop()
        self.source.state = KeyboardState()
        self.source.state.focused = True
        self.source.releases = {}
        self.up = SimpleNamespace(keysym="Up")
        self.source.key_press(self.up)

    def test_held_up_never_becomes_neutral_between_auto_repeat_events(self):
        for _ in range(30):
            self.source.key_release(self.up)
            # A fila fica ociosa antes de chegar o KeyPress sintético seguinte.
            self.source.root.advance(10)
            self.assertIn("up", self.source.state.keys)
            self.source.key_press(self.up)
            self.source.root.advance(30)
            self.assertLess(struct.unpack("<6H4B", self.source.state.report())[1], 32767)

    def test_actual_key_release_still_returns_to_neutral_promptly(self):
        self.source.key_release(self.up)
        self.source.root.advance(60)
        self.assertNotIn("up", self.source.state.keys)
        self.assertEqual(struct.unpack("<6H4B", self.source.state.report())[1], 32767)


if __name__ == "__main__":
    unittest.main()
