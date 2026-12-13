"""MuJoCo acompanha comandos BLE publicados; não mede a trajetória física."""

import math
import multiprocessing as mp
from pathlib import Path
import threading
import time

from gamepad_bluetooth import REPORT
from omnibot_control import COMMAND_TIMEOUT, OmniBotControl, clamp


MODELS = {"1": "robot.xml", "2": "robot_real.xml"}
# Estado compartilhado contém apenas o comando mais recente, sem fila de movimentos.
FIELDS = 13
SEQUENCE, RECEIVED, RIGHT, FORWARD, ROTATION, ARMED, HOLD, FIELD, STOP, ZERO, CONNECTED, TURN_GAIN, FORCE_GAIN = range(FIELDS)


def axis_deadzone(value, zone):
    magnitude = abs(value)
    if magnitude < zone:
        return 0.0
    return math.copysign(min((magnitude - zone) / (1 - zone), 1.0), value)


class FirmwareReportState:
    """Conversão do relatório conforme xbox.cpp do firmware de referência.

    Velocidades salvas e estado inicial de armado não são transmitidos por HID;
    os padrões abaixo são hipóteses ajustáveis, não leituras do robô.
    """

    def __init__(self, max_speed=0.7, rotation_speed=0.5):
        if not 0.1 <= max_speed <= 1 or not 0.1 <= rotation_speed <= 1:
            raise ValueError("As escalas de velocidade devem ficar entre 0.1 e 1")
        self.max_speed = max_speed
        self.rotation_speed = rotation_speed
        self.armed = True  # setup() do firmware de referência.
        self.hold = True
        self.field = False
        self.previous_main = self.previous_center = self.previous_direction = 0
        self.zero_count = 0

    def decode(self, report):
        lx, ly, rx, _ry, lt, rt, direction, main, center, _share = REPORT.unpack(report)
        x = clamp((lx - 32767.5) / 32767.5)
        y = -clamp((ly - 32767.5) / 32767.5)
        rotation_axis = clamp((rx - 32767.5) / 32767.5)
        magnitude = math.hypot(x, y)
        if magnitude < 0.22:
            x = y = 0.0
        else:
            scale = min((magnitude - 0.22) / 0.78, 1.0) / magnitude
            x, y = x * scale, y * scale
        x, y = axis_deadzone(x, 0.12), axis_deadzone(y, 0.12)
        rotation_axis = axis_deadzone(rotation_axis, 0.22)
        brake = 1 - 0.8 * min(lt / 1023, 1.0)
        accelerator = min(rt / 1023, 1.0)
        move_scale = (self.max_speed + accelerator * (1 - self.max_speed)) * brake
        rotation_scale = (self.rotation_speed + accelerator * (1 - self.rotation_speed)) * brake
        x, y, rotation = clamp(x * move_scale), clamp(y * move_scale), clamp(-rotation_axis * rotation_scale)
        if main & 2:
            x = y = rotation = 0.0
        if center & 8 and not self.previous_center & 8:
            self.armed = not self.armed
        if main & 16 and not self.previous_main & 16:
            self.hold = not self.hold
        if main & 8 and not self.previous_main & 8:
            self.field = not self.field
        if center & 4 and not self.previous_center & 4:
            self.zero_count += 1
        self.previous_main, self.previous_center = main, center
        # Ajustes por direcional afetam o próximo relatório, como no firmware.
        for values, delta, attribute in [
            ({1, 2, 8}, 0.1, "max_speed"), ({4, 5, 6}, -0.1, "max_speed"),
            ({2, 3, 4}, 0.1, "rotation_speed"), ({6, 7, 8}, -0.1, "rotation_speed"),
        ]:
            if direction in values and self.previous_direction not in values:
                setattr(self, attribute, max(0.1, min(1.0, getattr(self, attribute) + delta)))
        self.previous_direction = direction
        return x, y, rotation, float(self.armed), float(self.hold), float(self.field), float(bool(main & 2)), self.zero_count


class MirrorEngine:
    """Aplica os comandos à física existente; utilizável sem janela nos testes."""

    def __init__(self, model):
        import mujoco

        self.model = model
        self.data = mujoco.MjData(model)
        self.control = OmniBotControl()
        self.control.armed = False
        self.sequence = -1
        self.zero_count = 0
        self.base_gain = model.actuator_gainprm.copy()
        self.base_bias = model.actuator_biasprm.copy()
        self.base_force_range = model.actuator_forcerange.copy()
        self.force_gain = 1.0

    def step(self, packet, now):
        import mujoco

        gain = packet[TURN_GAIN] if len(packet) > TURN_GAIN else 1.0
        strength = packet[FORCE_GAIN] if len(packet) > FORCE_GAIN else 1.0
        if strength != self.force_gain:
            if not 0.5 <= strength <= 3:
                raise ValueError("Ganho de força digital deve ficar entre 0.5 e 3")
            self.model.actuator_gainprm[:] = self.base_gain * strength
            self.model.actuator_biasprm[:] = self.base_bias * strength
            self.model.actuator_forcerange[:] = self.base_force_range * strength
            self.force_gain = strength
        if not packet[CONNECTED] or now - packet[RECEIVED] >= COMMAND_TIMEOUT:
            self.control.stop()
        elif packet[SEQUENCE] != self.sequence:
            self.control.handle_command(f"E {int(packet[ARMED])}", now)
            self.control.heading_hold = bool(packet[HOLD])
            self.control.field_oriented = bool(packet[FIELD])
            if packet[ZERO] != self.zero_count:
                self.control.handle_command("Z", now)
                self.zero_count = packet[ZERO]
            if packet[STOP]:
                self.control.stop()
            else:
                self.control.handle_wire_command(
                    f"C {packet[RIGHT]} {packet[FORWARD]} {packet[ROTATION] * gain}", packet[RECEIVED])
            self.sequence = packet[SEQUENCE]
        qw, qx, qy, qz = self.data.qpos[3:7]
        yaw = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy*qy + qz*qz))
        # Calibra o giro solicitado, preservando a força do controle de rumo.
        self.data.ctrl[:] = self.control.tick(self.model.opt.timestep, yaw, self.data.qvel[5], now)
        mujoco.mj_step(self.model, self.data)


def _run_simulation(model_path, shared, observed, ready, closed, stop, errors):
    existing_threads = None
    try:
        import mujoco
        import mujoco.viewer

        model = mujoco.MjModel.from_xml_path(model_path)
        engine = MirrorEngine(model)
        existing_threads = set(threading.enumerate())
        with mujoco.viewer.launch_passive(model, engine.data, show_left_ui=False, show_right_ui=False) as viewer:
            with viewer.lock():
                viewer.cam.type = mujoco.mjtCamera.mjCAMERA_TRACKING
                viewer.cam.trackbodyid = model.body("chassis").id
                viewer.cam.distance = 1.2
                viewer.cam.elevation = -30
            viewer.set_texts((None, mujoco.mjtGridPos.mjGRID_TOPLEFT,
                             "COMANDOS ESPELHADOS", "Teclado na janela OmniBot\nPosicao simulada, sem odometria real"))
            ready.set()
            last_sync = 0.0
            previous_yaw = previous_sim_time = None
            while viewer.is_running() and not stop.is_set():
                started = time.monotonic()
                with shared.get_lock():
                    packet = list(shared[:])
                engine.step(packet, started)
                if started - last_sync >= 1 / 50:
                    qw, qx, qy, qz = engine.data.qpos[3:7]
                    yaw = math.atan2(2 * (qw*qz + qx*qy), 1 - 2 * (qy*qy + qz*qz))
                    rate = 0.0
                    if previous_sim_time is not None and engine.data.time > previous_sim_time:
                        rate = math.degrees(math.remainder(yaw - previous_yaw, 2 * math.pi) /
                                            (engine.data.time - previous_sim_time))
                    with observed.get_lock():
                        observed[:] = [started, engine.data.time, engine.data.qpos[0], engine.data.qpos[1],
                                       math.hypot(*engine.data.qvel[:2]), math.degrees(yaw), rate]
                    previous_yaw, previous_sim_time = yaw, engine.data.time
                    viewer.sync()
                    last_sync = started
                delay = model.opt.timestep - (time.monotonic() - started)
                if delay > 0:
                    time.sleep(delay)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        errors.send(str(exc).strip() or type(exc).__name__)
    finally:
        # Handle.close() só solicita saída. Aguarda render_loop()/destroy()
        # antes de o atexit do GLFW destruir os contextos gráficos do processo.
        if existing_threads is not None:
            for thread in set(threading.enumerate()) - existing_threads:
                thread.join(timeout=5)
        closed.set()
        ready.set()
        errors.close()


class SimulationMirror:
    def __init__(self, model="2", max_speed=0.7, rotation_speed=0.5, turn_gain=0.1, force_gain=2.0):
        if model not in MODELS:
            raise ValueError("Modelo deve ser 1 ou 2")
        self.decoder = FirmwareReportState(max_speed, rotation_speed)
        context = mp.get_context("spawn")
        self.shared = context.Array("d", [0.0] * FIELDS)
        self.observed = context.Array("d", [0.0] * 7)
        self.set_turn_gain(turn_gain)
        self.set_force_gain(force_gain)
        self.ready = context.Event()
        self.closed = context.Event()
        self.stop = context.Event()
        self.errors, error_sender = context.Pipe(duplex=False)
        self.process = context.Process(
            target=_run_simulation,
            args=(str(Path(__file__).with_name(MODELS[model])), self.shared, self.observed, self.ready,
                  self.closed, self.stop, error_sender),
            name="omnibot-mujoco", daemon=True)

    def start(self):
        self.process.start()
        if not self.ready.wait(15):
            self.close()
            raise TimeoutError("MuJoCo não abriu em 15 segundos")
        if self.closed.is_set():
            message = self.errors.recv() if self.errors.poll(0.2) else "Visualizador encerrado durante a abertura"
            self.close()
            raise RuntimeError(f"Não foi possível abrir MuJoCo: {message}")
        print("MuJoCo aberto: acompanhamento de comandos; posição física não medida.", flush=True)

    def connected(self, connected):
        with self.shared.get_lock():
            self.shared[CONNECTED] = float(connected)
            self.shared[RECEIVED] = time.monotonic()
            self.shared[SEQUENCE] += 1
            self.shared[RIGHT:ROTATION+1] = [0.0] * 3
            self.shared[STOP] = 1.0

    def set_turn_gain(self, gain):
        if not 0.01 <= gain <= 1:
            raise ValueError("O ganho de giro digital deve ficar entre 0.01 e 1")
        self.turn_gain = gain
        with self.shared.get_lock():
            self.shared[TURN_GAIN] = gain
            self.shared[SEQUENCE] += 1

    def set_force_gain(self, gain):
        if not 0.5 <= gain <= 3:
            raise ValueError("Ganho de força digital deve ficar entre 0.5 e 3")
        self.force_gain = gain
        with self.shared.get_lock():
            self.shared[FORCE_GAIN] = gain
            self.shared[SEQUENCE] += 1

    def publish(self, report, now):
        values = self.decoder.decode(report)
        with self.shared.get_lock():
            self.shared[SEQUENCE] += 1
            self.shared[RECEIVED] = now
            self.shared[RIGHT:CONNECTED] = values

    def arm_feedback(self, kind):
        if kind not in {"ativação (1 pulso)", "desativação (2 pulsos)"}:
            return
        self.decoder.armed = kind == "ativação (1 pulso)"
        with self.shared.get_lock():
            self.shared[ARMED] = float(self.decoder.armed)
            self.shared[SEQUENCE] += 1

    def is_closed(self):
        return self.closed.is_set() or (self.process.pid is not None and not self.process.is_alive())

    def snapshot(self):
        with self.observed.get_lock():
            values = list(self.observed[:])
        if not values[0]:
            return {}
        return dict(zip(("sim_host_time_s", "sim_time_s", "sim_x_m", "sim_y_m", "sim_speed_m_s",
                         "sim_yaw_deg", "sim_yaw_rate_dps"), values))

    def apply_telemetry(self, sample):
        self.decoder.armed = sample.armed
        self.decoder.hold = sample.heading_hold
        self.decoder.field = sample.field_oriented
        with self.shared.get_lock():
            self.shared[ARMED] = float(sample.armed)
            self.shared[HOLD] = float(sample.heading_hold)
            self.shared[FIELD] = float(sample.field_oriented)
            self.shared[SEQUENCE] += 1

    def close(self):
        self.stop.set()
        if self.process.pid is not None:
            self.process.join(timeout=8)
            if self.process.is_alive():
                self.process.terminate()
                self.process.join(timeout=2)
        self.errors.close()
