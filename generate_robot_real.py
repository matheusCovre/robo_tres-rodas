"""
Gerador do modelo MJCF - versão RODA REAL (tipo carro, 60mm diâmetro).

A roda gira APENAS no eixo do motor (radial). Não tem roller joint.
O contato é cilíndrico; translação com rodas convencionais exige derrapagem.
O acionamento normalizado aproxima um motor CC com velocidade e torque limitados.
Os parâmetros de atrito e acionamento são hipóteses de simulação, não medições.
"""

import math
import os


def generate_real_wheel_xml():
    chassis_radius = 0.15
    chassis_half_height = 0.015
    wheel_radius = 0.030       # 60mm diâmetro = 30mm raio
    wheel_half_width = 0.012   # largura ~24mm
    num_wheels = 3
    contact_friction = 0.3
    wheel_max_speed = 30.0   # rad/s, aproximadamente 286 RPM: hipótese inicial
    motor_velocity_gain = 0.03  # Nm / (rad/s), amortecimento/back-EMF aproximado
    motor_max_torque = 0.3   # Nm: hipótese inicial para impedir torque ilimitado

    chassis_z = wheel_radius + 0.001

    xml = f"""<mujoco model="robot_3_rodas_reais">
    <compiler angle="degree"/>
    <option timestep="0.002" gravity="0 0 -9.81" impratio="3" integrator="implicitfast"/>

    <asset>
        <material name="mat_chassis_top" rgba="0.22 0.22 0.28 1" specular="0.6" shininess="0.8"/>
        <material name="mat_chassis_ring" rgba="0.35 0.35 0.42 1" specular="0.4" shininess="0.5"/>
        <material name="mat_support" rgba="0.18 0.18 0.22 1" specular="0.3"/>
        <material name="mat_motor_box" rgba="0.42 0.42 0.48 1" specular="0.5" shininess="0.6"/>
        <material name="mat_tire" rgba="0.06 0.06 0.06 1" specular="0.1" shininess="0.2"/>
        <material name="mat_hub" rgba="0.7 0.7 0.72 1" specular="0.8" shininess="1.0"/>
        <material name="mat_hub_center" rgba="0.5 0.5 0.55 1" specular="0.6" shininess="0.8"/>
        <material name="mat_led" emission="1" rgba="0.1 0.9 0.2 1" specular="1" shininess="1"/>
        <material name="mat_front" rgba="1 0.85 0.1 1" specular="0.6" shininess="0.8"/>
        <material name="mat_pcb" rgba="0.05 0.35 0.05 1" specular="0.3" shininess="0.4"/>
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
              friction="{contact_friction} 0.005 0.001" condim="6"/>

        <body name="chassis" pos="0 0 {chassis_z:.4f}">
            <freejoint name="root"/>

            <!-- ====== CHASSI ====== -->
            <geom type="cylinder" size="{chassis_radius} {chassis_half_height}"
                  material="mat_chassis_top" mass="1.2" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="{chassis_radius + 0.005} 0.003" pos="0 0 {chassis_half_height}"
                  material="mat_chassis_ring" mass="0.02" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="{chassis_radius + 0.005} 0.003" pos="0 0 {-chassis_half_height}"
                  material="mat_chassis_ring" mass="0.02" contype="0" conaffinity="0"/>
            <geom type="box" size="0.06 0.04 0.003" pos="0 0 {chassis_half_height + 0.003}"
                  material="mat_pcb" mass="0.05" contype="0" conaffinity="0"/>
            <geom type="box" size="0.012 0.008 0.006" pos="0.02 0.01 {chassis_half_height + 0.012}"
                  material="mat_motor_box" mass="0.005" contype="0" conaffinity="0"/>
            <geom type="box" size="0.008 0.012 0.006" pos="-0.02 -0.005 {chassis_half_height + 0.012}"
                  material="mat_motor_box" mass="0.005" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="0.008 0.004" pos="0 0 {chassis_half_height + 0.010}"
                  material="mat_led" mass="0.001" contype="0" conaffinity="0"/>
            <geom type="box" size="0.035 0.008 0.02" pos="{chassis_radius * 0.82:.4f} 0 0"
                  material="mat_front" mass="0.01" contype="0" conaffinity="0"/>
            <geom type="box" size="0.012 0.012 0.004" pos="{chassis_radius * 0.95:.4f} 0 {chassis_half_height + 0.004}"
                  euler="0 0 45" material="mat_front" mass="0.002" contype="0" conaffinity="0"/>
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
            <!-- ====== MOTOR + SUPORTE {i} (φ={phi_deg:.0f}°) ====== -->
            <geom type="box" size="0.030 0.014 0.014"
                  pos="{sx:.6f} {sy:.6f} 0" euler="0 0 {phi_deg}"
                  material="mat_support" mass="0.02" contype="0" conaffinity="0"/>
            <geom type="box" size="0.015 0.020 0.020"
                  pos="{(chassis_radius - 0.003) * math.cos(phi):.6f} {(chassis_radius - 0.003) * math.sin(phi):.6f} 0"
                  euler="0 0 {phi_deg}" material="mat_motor_box" mass="0.03" contype="0" conaffinity="0"/>
            <geom type="cylinder" size="0.004 0.020"
                  pos="{(chassis_radius + 0.015) * math.cos(phi):.6f} {(chassis_radius + 0.015) * math.sin(phi):.6f} 0"
                  axisangle="{tx:.6f} {ty:.6f} 0 90"
                  material="mat_hub_center" mass="0.005" contype="0" conaffinity="0"/>

            <!-- ====== RODA {i} (Ø60mm) - APENAS 1 EIXO DE ROTAÇÃO ====== -->
            <body name="wheel_{i}" pos="{wx:.6f} {wy:.6f} 0">
                <!-- Único joint: motor no eixo RADIAL -->
                <joint name="motor_joint_{i}" type="hinge"
                       axis="{rx:.6f} {ry:.6f} 0" damping="0.01"/>

                <!-- Pneu de FÍSICA: cilindro alinhado ao eixo radial.
                     O primeiro coeficiente vale nas duas direções de deslizamento. -->
                <geom name="tire_contact_{i}" type="cylinder" size="{wheel_radius} {wheel_half_width}"
                      axisangle="{tx:.6f} {ty:.6f} 0 90"
                      rgba="0 0 0 0" mass="0.12"
                      friction="{contact_friction} 0.005 0.001" condim="4"/>

                <!-- ====== VISUAL: PNEU ====== -->
                <geom type="cylinder" size="{wheel_radius} {wheel_half_width}"
                      axisangle="{tx:.6f} {ty:.6f} 0 90"
                      material="mat_tire" mass="0.001" contype="0" conaffinity="0"/>
                <geom type="cylinder" size="{wheel_radius + 0.001} {wheel_half_width * 0.7}"
                      axisangle="{tx:.6f} {ty:.6f} 0 90"
                      material="mat_tire" mass="0.001" contype="0" conaffinity="0"/>

                <!-- ====== VISUAL: HUB ====== -->
                <geom type="cylinder" size="{wheel_radius * 0.65} 0.002"
                      pos="{rx * (wheel_half_width + 0.002):.6f} {ry * (wheel_half_width + 0.002):.6f} 0"
                      axisangle="{tx:.6f} {ty:.6f} 0 90"
                      material="mat_hub" mass="0.001" contype="0" conaffinity="0"/>
                <geom type="cylinder" size="{wheel_radius * 0.25} 0.003"
                      pos="{rx * (wheel_half_width + 0.003):.6f} {ry * (wheel_half_width + 0.003):.6f} 0"
                      axisangle="{tx:.6f} {ty:.6f} 0 90"
                      material="mat_hub_center" mass="0.001" contype="0" conaffinity="0"/>
                <geom type="cylinder" size="{wheel_radius * 0.5} 0.002"
                      pos="{-rx * (wheel_half_width + 0.002):.6f} {-ry * (wheel_half_width + 0.002):.6f} 0"
                      axisangle="{tx:.6f} {ty:.6f} 0 90"
                      material="mat_hub_center" mass="0.001" contype="0" conaffinity="0"/>"""

        # Raios do hub
        for spoke in range(4):
            spoke_angle = spoke * (math.pi / 2)
            s_cx = rx * (wheel_half_width + 0.002)
            s_cy = ry * (wheel_half_width + 0.002)
            spoke_dir_x = tx * math.cos(spoke_angle)
            spoke_dir_y = ty * math.cos(spoke_angle)
            spoke_dir_z = math.sin(spoke_angle)

            sp_x1 = s_cx + spoke_dir_x * wheel_radius * 0.15
            sp_y1 = s_cy + spoke_dir_y * wheel_radius * 0.15
            sp_z1 = spoke_dir_z * wheel_radius * 0.15
            sp_x2 = s_cx + spoke_dir_x * wheel_radius * 0.55
            sp_y2 = s_cy + spoke_dir_y * wheel_radius * 0.55
            sp_z2 = spoke_dir_z * wheel_radius * 0.55

            xml += f"""
                <geom type="capsule" size="0.002"
                      fromto="{sp_x1:.6f} {sp_y1:.6f} {sp_z1:.6f}
                              {sp_x2:.6f} {sp_y2:.6f} {sp_z2:.6f}"
                      material="mat_hub" mass="0.0005" contype="0" conaffinity="0"/>"""

        xml += """
            </body>
"""

    xml += """
        </body>
    </worldbody>

    <actuator>
"""
    for i in range(num_wheels):
        xml += (f'        <general name="motor_{i}" joint="motor_joint_{i}" gear="1" '
                f'ctrllimited="true" ctrlrange="-1 1" gaintype="fixed" '
                f'gainprm="{motor_velocity_gain * wheel_max_speed:.6f}" biastype="affine" '
                f'biasprm="0 0 {-motor_velocity_gain}" forcelimited="true" '
                f'forcerange="{-motor_max_torque} {motor_max_torque}"/>\n')

    xml += """    </actuator>
</mujoco>
"""
    return xml


if __name__ == "__main__":
    xml_content = generate_real_wheel_xml()
    filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), "robot_real.xml")
    with open(filepath, "w") as f:
        f.write(xml_content)
    print(f"XML (rodas reais 60mm) gerado em {filepath}")
