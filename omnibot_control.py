"""Adaptador do protocolo e da cinemática do OmniBot para MuJoCo.

Referência: https://github.com/marcoszacchi/OmniBot (config.h,
kinematics.cpp, net.cpp e OmniBot.ino). Os ângulos do firmware são
150/270/30 graus; o MJCF existente põe as rodas em 0/120/240 graus.
O adaptador de comandos compensa a orientação e o sentido dos atuadores.
"""

import math
import time

WHEEL_ANGLES = (150.0, 270.0, 30.0)
COMMAND_TIMEOUT = 0.4
INPUT_SLEW_PER_S = 5.0
HEADING_MAX_CORRECTION = 0.5


def clamp(value):
    return max(-1.0, min(1.0, value)) if math.isfinite(value) else 0.0


def wheel_commands(x, y, rotation):
    """Equivalente a kinematics::wheelCommands do firmware."""
    wheels = [
        -math.sin(math.radians(angle)) * x
        + math.cos(math.radians(angle)) * y + rotation
        for angle in WHEEL_ANGLES
    ]
    peak = max(1.0, *(abs(wheel) for wheel in wheels))
    return [wheel / peak for wheel in wheels]


class OmniBotControl:
    def __init__(self):
        self.command = (0.0, 0.0, 0.0)
        self.received_at = 0.0
        self.armed = True
        self.heading_hold = False
        self.field_oriented = False
        self.yaw_zero = 0.0
        self.heading_target = 0.0
        self.ramped = [0.0, 0.0, 0.0]
        self.motor_test = None
        self.motor_test_at = 0.0
        self.wheels = [0.0, 0.0, 0.0]

    def handle_command(self, line, now=None):
        """Aceita C/S/E/H/F/Z/T/R no referencial do MJCF (+x frente)."""
        now = time.monotonic() if now is None else now
        parts = line.strip().split()
        if not parts:
            return
        kind = parts[0]
        try:
            if kind == "C" and len(parts) == 4:
                self.command = tuple(clamp(float(item)) for item in parts[1:])
                self.received_at = now
            elif kind == "S":
                self.stop()
            elif kind == "E" and len(parts) == 2:
                self.armed = float(parts[1]) > 0.5
                if not self.armed:
                    self.stop()
            elif kind == "H" and len(parts) == 2:
                self.heading_hold = float(parts[1]) > 0.5
            elif kind == "F" and len(parts) == 2:
                self.field_oriented = float(parts[1]) > 0.5
            elif kind == "Z":
                self.yaw_zero = None  # atualizado no próximo tick com o yaw real
            elif kind in ("T", "R") and len(parts) == 3:
                motor = int(parts[1]) - 1
                if motor in range(3):
                    value = clamp(float(parts[2]))
                    self.motor_test = (motor, value) if value else None
                    self.motor_test_at = now
        except ValueError:
            return

    def handle_wire_command(self, line, now=None):
        """Adapta o protocolo: OmniBot +y frente/+x direita; MJCF +x frente/+y esquerda."""
        parts = line.strip().split()
        if len(parts) == 4 and parts[0] == "C":
            try:
                right, forward, rotation = map(float, parts[1:])
            except ValueError:
                return
            self.handle_command(f"C {forward} {-right} {rotation}", now)
        else:
            self.handle_command(line, now)

    def stop(self):
        self.command = (0.0, 0.0, 0.0)
        self.received_at = 0.0
        self.motor_test = None
        self.ramped = [0.0, 0.0, 0.0]
        self.wheels = [0.0, 0.0, 0.0]

    def tick(self, dt, yaw=0.0, yaw_rate=0.0, now=None):
        now = time.monotonic() if now is None else now
        if self.yaw_zero is None:
            self.yaw_zero = yaw
            self.heading_target = 0.0
        relative_yaw = yaw - self.yaw_zero
        fresh = self.received_at and now - self.received_at < COMMAND_TIMEOUT
        target = self.command if self.armed and fresh else (0.0, 0.0, 0.0)
        for index, goal in enumerate(target):
            difference = goal - self.ramped[index]
            step = INPUT_SLEW_PER_S * dt
            self.ramped[index] += max(-step, min(step, difference))
        x, y, rotation = self.ramped
        if self.field_oriented:
            c, s = math.cos(relative_yaw), math.sin(relative_yaw)
            x, y = c * x + s * y, -s * x + c * y
        if self.heading_hold and abs(rotation) < 0.01 and math.hypot(x, y) > 0.01:
            error = math.degrees(math.remainder(self.heading_target - relative_yaw, 2 * math.pi))
            if abs(error) <= 30 and abs(error) > 1.5:
                correction = 0.02 * error - 0.0015 * math.degrees(yaw_rate)
                rotation = max(-HEADING_MAX_CORRECTION, min(HEADING_MAX_CORRECTION, correction))
            elif abs(error) > 30:
                self.heading_target = relative_yaw
        else:
            self.heading_target = relative_yaw

        # MJCF: +x frente/+y esquerda; firmware: +x direita/+y frente.
        # As posições 0/120/240 do MJCF correspondem aos índices 1/2/0
        # da matriz do firmware. O eixo radial positivo inverte o giro.
        firmware_wheels = wheel_commands(-y, x, -rotation)
        self.wheels = [firmware_wheels[index] for index in (1, 2, 0)]
        if self.motor_test and now - self.motor_test_at < COMMAND_TIMEOUT and self.armed:
            motor, value = self.motor_test
            self.wheels = [value if i == motor else 0.0 for i in range(3)]
        if not self.armed:
            self.wheels = [0.0, 0.0, 0.0]
        return self.wheels
