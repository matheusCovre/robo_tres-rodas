"""Validação automatizada do gêmeo digital do robô de três rodas (sem janela)."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import unittest

import mujoco

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from omnibot_control import OmniBotControl  # noqa: E402


def verify_models(render: bool = False) -> None:
    for xml_name in ("robot.xml", "robot_real.xml"):
        xml_path = ROOT / xml_name
        model = mujoco.MjModel.from_xml_path(str(xml_path))
        data = mujoco.MjData(model)
        control = OmniBotControl()
        control.handle_command("C 0.5 0.0 0.2", now=0.0)
        for step in range(25):
            now = step * model.opt.timestep
            wheels = control.tick(model.opt.timestep, now=now)
            data.ctrl[:3] = [w * 30.0 for w in wheels]
            mujoco.mj_step(model, data)
        if render:
            renderer = mujoco.Renderer(model, height=120, width=160)
            renderer.update_scene(data)
            pixels = renderer.render()
            assert pixels.shape == (120, 160, 3), f"Render inválido em {xml_name}: {pixels.shape}"
            renderer.close()
        print(f"[OK] {xml_name}: qpos[:2]={data.qpos[:2].round(4).tolist()}")


def run_tests() -> None:
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        sys.exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke test do gêmeo digital OmniBot")
    parser.add_argument("--render", action="store_true", help="Valida renderização offscreen (OSMesa)")
    args = parser.parse_args()
    verify_models(render=args.render)
    run_tests()
    print("Todas as validações do gêmeo digital passaram.")


if __name__ == "__main__":
    main()
