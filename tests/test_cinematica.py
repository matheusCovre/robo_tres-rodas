import math
from pathlib import Path
import sys
import unittest

import mujoco
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from generate_robot_real import generate_real_wheel_xml
from keyboard_bluetooth import KeyboardState
from omnibot_control import OmniBotControl
from simulation_mirror import FirmwareReportState, MirrorEngine

ROOT = Path(__file__).resolve().parents[1]


class KinematicsTests(unittest.TestCase):
    def test_commands_match_traction_directions_of_actual_mjcf_axes(self):
        model = mujoco.MjModel.from_xml_path(str(ROOT / "robot_real.xml"))
        positions, directions = [], []
        for index in range(3):
            joint = model.joint(f"motor_joint_{index}")
            positions.append(model.body_pos[joint.bodyid[0]])
            directions.append(-np.cross([0, 0, 1], joint.axis))
        for command, wanted_force, wanted_turn in [
            ("C 0 1 0", [1.5, 0, 0], 0),
            ("C -1 0 0", [0, 1.5, 0], 0),
            ("C 1 0 0", [0, -1.5, 0], 0),
            ("C 0 0 1", [0, 0, 0], 0.45),
        ]:
            with self.subTest(command=command):
                control = OmniBotControl()
                control.handle_wire_command(command, now=10)
                wheels = control.tick(0.2, now=10.1)
                forces = np.asarray(directions) * np.asarray(wheels)[:, None]
                np.testing.assert_allclose(forces.sum(axis=0), wanted_force, atol=2e-6)
                torque = np.cross(positions, forces).sum(axis=0)[2]
                self.assertAlmostEqual(torque, wanted_turn, places=5)

    def test_heading_limit_matches_firmware_half_scale(self):
        control = OmniBotControl()
        control.heading_hold = True
        control.heading_target = math.radians(25)
        control.handle_wire_command("C 0 0.1 0", now=10)
        wheels = control.tick(0.2, yaw_rate=math.radians(-100), now=10.1)
        self.assertAlmostEqual(sum(wheels) / 3, -0.5)


class RealWheelTests(unittest.TestCase):
    def test_generated_xml_matches_checked_in_model(self):
        self.assertEqual((ROOT / "robot_real.xml").read_text(), generate_real_wheel_xml())

    def test_contacts_are_cylindrical_and_aligned_with_motor_axes(self):
        model = mujoco.MjModel.from_xml_path(str(ROOT / "robot_real.xml"))
        data = mujoco.MjData(model)
        mujoco.mj_forward(model, data)
        for index in range(3):
            geom = model.geom(f"tire_contact_{index}")
            joint = model.joint(f"motor_joint_{index}")
            self.assertEqual(geom.type[0], mujoco.mjtGeom.mjGEOM_CYLINDER)
            cylinder_axis = data.geom_xmat[geom.id].reshape(3, 3)[:, 2]
            self.assertAlmostEqual(abs(np.dot(cylinder_axis, data.xaxis[joint.id])), 1)

    def test_stopped_motor_brakes_instead_of_unlimited_free_spin(self):
        model = mujoco.MjModel.from_xml_path(str(ROOT / "robot_real.xml"))
        data = mujoco.MjData(model)
        data.qvel[model.joint("motor_joint_0").dofadr[0]] = 10
        mujoco.mj_forward(model, data)
        self.assertLess(data.actuator_force[0], 0)
        self.assertLessEqual(abs(data.actuator_force[0]), 0.3 + 1e-9)

    def test_left_and_right_translate_without_turning_in_place(self):
        for key, sign in [("left", 1), ("right", -1)]:
            with self.subTest(key=key):
                model = mujoco.MjModel.from_xml_path(str(ROOT / "robot_real.xml"))
                engine = MirrorEngine(model)
                for _ in range(250):
                    mujoco.mj_step(model, engine.data)
                initial = engine.data.qpos[:2].copy()
                keys = KeyboardState()
                keys.focused = True
                keys.key_down(key)
                decoded = FirmwareReportState().decode(keys.report())
                angle = 0.0
                for index in range(1500):
                    now = 10 + index * model.opt.timestep
                    engine.step([index+1, now, *decoded, 1, 0.1], now)
                    angle += engine.data.qvel[5] * model.opt.timestep
                delta = engine.data.qpos[:2] - initial
                self.assertGreater(sign * delta[1], 0.4)
                self.assertLess(abs(delta[0]), 0.05)
                self.assertLess(abs(math.degrees(angle)), 12)
                self.assertTrue(np.isfinite(engine.data.qpos).all())


if __name__ == "__main__":
    unittest.main()
