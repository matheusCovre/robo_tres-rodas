"""
Gerador do modelo MJCF - versão OMNIWHEEL (roletes visuais).

Estrutura de cada roda:
  wheel_motor_i (visual + motor joint)
    └── wheel_slip_i (esfera de física + roller joint)

O visual só gira pelo motor. A esfera de física pode derrapar sem afetar o visual.
"""

import math
import os


def generate_omni_xml():
    chassis_radius = 0.15
    chassis_half_height = 0.015
    wheel_radius = 0.04
    num_wheels = 3
    num_visual_rollers = 10
    roller_vis_radius = 0.007
    roller_vis_half_len = 0.014

    chassis_z = wheel_radius + 0.001

    xml = f"""<mujoco model="omni_robot_3_wheels">
    <compiler angle="degree"/>
    <option timestep="0.002" gravity="0 0 -9.81" impratio="5"/>

    <asset>
        <material name="mat_chassis_top" rgba="0.22 0.22 0.28 1" specular="0.6" shininess="0.8"/>
        <material name="mat_chassis_ring" rgba="0.35 0.35 0.42 1" specular="0.4" shininess="0.5"/>
        <material name="mat_support" rgba="0.18 0.18 0.22 1" specular="0.3"/>
        <material name="mat_motor" rgba="0.45 0.45 0.5 1" specular="0.5" shininess="0.6"/>
        <material name="mat_wheel_hub" rgba="0.12 0.5 0.12 1" specular="0.5" shininess="0.7"/>
        <material name="mat_roller" rgba="0.08 0.08 0.08 1" specular="0.2" shininess="0.3"/>
        <material name="mat_led" emission="1" rgba="0.1 0.9 0.2 1" specular="1" shininess="1"/>
        <material name="mat_front" rgba="1 0.85 0.1 1" specular="0.6" shininess="0.8"/>
        <texture type="skybox" builtin="gradient" rgb1="0.3 0.5 0.7" rgb2="0 0 0" width="512" height="512"/>
        <texture name="texplane" type="2d" builtin="checker" rgb1=".25 .28 .35" rgb2=".15 .18 .22"
                 width="512" height="512"/>
        <material name="matplane" reflectance="0.3" texture="texplane" texrepeat="1 1" texuniform="true"/>
    </asset>

    <default>
        <geom condim="6" solimp="0.95 0.99 0.001" solref="0.005 1"/>
    </default>

    <worldbody>
        <light pos="0 0 3" dir="0 0 -1" diffuse="1 1 1"/>
        <light pos="2 2 2" dir="-1 -1 -1" diffuse="0.4 0.4 0.4"/>
        <geom name="floor" type="plane" size="5 5 0.05" material="matplane"
              friction="1.0 0.005 0.001" condim="6"/>

        <body name="chassis" pos="0 0 {chassis_z:.4f}">
            <freejoint name="root"/>
            <geom type="cylinder" size="{chassis_radius} {chassis_half_height}"
                  material="mat_chassis_top" mass="1.2" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="{chassis_radius + 0.005} 0.003" pos="0 0 {chassis_half_height}"
                  material="mat_chassis_ring" mass="0.05" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="{chassis_radius + 0.005} 0.003" pos="0 0 {-chassis_half_height}"
                  material="mat_chassis_ring" mass="0.05" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="0.04 0.025" pos="0 0 {chassis_half_height + 0.025}"
                  material="mat_motor" mass="0.1" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="0.015 0.005" pos="0 0 {chassis_half_height + 0.055}"
                  material="mat_led" mass="0.01" contype="0" conaffinity="0"/>
            <geom type="box" size="0.035 0.008 0.02" pos="{chassis_radius * 0.82:.4f} 0 0"
                  material="mat_front" mass="0.01" contype="0" conaffinity="0"/>
            <geom type="box" size="0.015 0.015 0.004" pos="{chassis_radius * 0.95:.4f} 0 {chassis_half_height + 0.004}"
                  euler="0 0 45" material="mat_front" mass="0.005" contype="0" conaffinity="0"/>
"""

    for i in range(num_wheels):
        phi_deg = i * 120.0
        phi = math.radians(phi_deg)

        wx = chassis_radius * math.cos(phi)
        wy = chassis_radius * math.sin(phi)
        rx = math.cos(phi)
        ry = math.sin(phi)
        tx = -math.sin(phi)
        ty = math.cos(phi)

        sx = (chassis_radius - 0.025) * math.cos(phi)
        sy = (chassis_radius - 0.025) * math.sin(phi)

        xml += f"""
            <!-- Suporte motor {i} -->
            <geom type="box" size="0.035 0.012 0.012"
                  pos="{sx:.6f} {sy:.6f} 0" euler="0 0 {phi_deg}"
                  material="mat_support" mass="0.02" contype="0" conaffinity="0"/>
            <geom type="box" size="0.018 0.022 0.018"
                  pos="{(chassis_radius - 0.005) * math.cos(phi):.6f} {(chassis_radius - 0.005) * math.sin(phi):.6f} 0"
                  euler="0 0 {phi_deg}" material="mat_motor" mass="0.02" contype="0" conaffinity="0"/>

            <!-- RODA {i} (φ={phi_deg:.0f}°) - corpo VISUAL (só motor joint) -->
            <body name="wheel_{i}" pos="{wx:.6f} {wy:.6f} 0">
                <joint name="motor_joint_{i}" type="hinge"
                       axis="{rx:.6f} {ry:.6f} 0" damping="0.01"/>

                <!-- Visuais da omniwheel -->
                <geom type="cylinder" size="{wheel_radius * 0.55} 0.004"
                      pos="{tx * 0.008:.6f} {ty * 0.008:.6f} 0"
                      euler="0 {90 - phi_deg:.1f} 0"
                      material="mat_wheel_hub" mass="0.001" contype="0" conaffinity="0"/>
                <geom type="cylinder" size="{wheel_radius * 0.55} 0.004"
                      pos="{-tx * 0.008:.6f} {-ty * 0.008:.6f} 0"
                      euler="0 {90 - phi_deg:.1f} 0"
                      material="mat_wheel_hub" mass="0.001" contype="0" conaffinity="0"/>
                <geom type="cylinder" size="0.005 {roller_vis_half_len + 0.004}"
                      pos="0 0 0" euler="0 {90 - phi_deg:.1f} 0"
                      material="mat_motor" mass="0.001" contype="0" conaffinity="0"/>
"""

        for j in range(num_visual_rollers):
            theta = j * (2 * math.pi / num_visual_rollers)
            r_offset = wheel_radius - roller_vis_radius
            rr = r_offset * math.cos(theta)
            rz = r_offset * math.sin(theta)
            roller_x = rx * rr
            roller_y = ry * rr
            roller_z = rz

            xml += f"""
                <geom type="capsule" size="{roller_vis_radius}"
                      fromto="{roller_x - tx * roller_vis_half_len:.6f} {roller_y - ty * roller_vis_half_len:.6f} {roller_z:.6f}
                              {roller_x + tx * roller_vis_half_len:.6f} {roller_y + ty * roller_vis_half_len:.6f} {roller_z:.6f}"
                      material="mat_roller" mass="0.001" contype="0" conaffinity="0"/>"""

        xml += f"""

                <!-- Corpo FÍSICO (esfera + roller joint, filho do visual) -->
                <body name="wheel_slip_{i}" pos="0 0 0">
                    <joint name="roller_joint_{i}" type="hinge"
                           axis="{tx:.6f} {ty:.6f} 0"
                           damping="0.001" frictionloss="0.001"/>
                    <geom type="sphere" size="{wheel_radius}"
                          rgba="0.12 0.5 0.12 0.1" mass="0.15"
                          friction="1.2 0.005 0.001" condim="6"/>
                </body>
            </body>
"""

    xml += """
        </body>
    </worldbody>

    <actuator>
"""
    for i in range(num_wheels):
        xml += f'        <motor name="motor_{i}" joint="motor_joint_{i}" gear="3" ctrllimited="true" ctrlrange="-1 1"/>\n'

    xml += """    </actuator>
</mujoco>
"""
    return xml


if __name__ == "__main__":
    xml_content = generate_omni_xml()
    filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "robot.xml")
    with open(filepath, "w") as f:
        f.write(xml_content)
    print(f"XML (omniwheel) gerado em {filepath}")
