"""Controle do OmniBot físico pelo teclado e Bluetooth, mantendo o Wi-Fi."""

import argparse
import math
import sys
import time

from gamepad_bluetooth import NAME, REPORT_MAP, encode_report, neutral_report
from gamepad_control import GamepadState


MOVEMENT_KEYS = {"w", "a", "s", "d", "up", "left", "down", "right", "q", "e"}
KEY_RELEASE_DELAY_MS = 45


class KeyboardState:
    def __init__(self, level=1.0):
        self.level = level
        self.keys = set()
        self.focused = False
        self.stop_latched = True
        self.toggle = False

    def reset(self):
        self.stop_latched = True
        self.toggle = False

    def key_down(self, key):
        key = key.lower()
        if key in self.keys:
            return
        if key in MOVEMENT_KEYS and not self.keys.intersection(MOVEMENT_KEYS) and "space" not in self.keys:
            self.stop_latched = False
        if key in {"return", "kp_enter"}:
            self.toggle = not self.keys.intersection(MOVEMENT_KEYS) and "space" not in self.keys
        if key == "space":
            self.stop_latched = True
        self.keys.add(key)

    def key_up(self, key):
        self.keys.discard(key.lower())
        if key.lower() in {"return", "kp_enter"}:
            self.toggle = False

    def lose_focus(self):
        self.focused = False
        self.keys.clear()
        self.reset()

    def report(self):
        if not self.focused or self.stop_latched or "space" in self.keys:
            state = GamepadState()
            state.buttons = {305: True, 315: self.toggle and self.focused}
            return encode_report(state)
        keys = self.keys
        x = int(bool(keys & {"d", "right"})) - int(bool(keys & {"a", "left"}))
        y = int(bool(keys & {"s", "down"})) - int(bool(keys & {"w", "up"}))
        norm = max(1.0, math.hypot(x, y))
        rotation = int("e" in keys) - int("q" in keys)
        state = GamepadState()
        state.axes = {0: x * self.level / norm, 1: y * self.level / norm, 3: rotation * self.level}
        state.buttons[315] = self.toggle
        return encode_report(state)


class KeyboardSource:
    neutral = False
    toggle_label = "Enter"
    instructions = [
        "Clique na janela de controle para usar o teclado.",
        "WASD/setas: mover | Q/E: girar | Enter: arma/desarma | espaço: parar | Esc: sair.",
    ]

    def __init__(self, level):
        import tkinter as tk

        self.tk = tk
        self.root = tk.Tk()
        self.root.title("OmniBot — controle pelo teclado")
        self.root.geometry("620x420")
        self.root.configure(bg="#14212b")
        self.state = KeyboardState(level)
        self.options_serial = 0
        self.options_held = False
        self.shutdown_requested = False
        self.releases = {}
        self.mirror = None
        self.recorder = None
        self.last_sent_report = None
        self.connection = tk.StringVar(value="Aguardando conexão Bluetooth do robô…")
        self.status = tk.StringVar(value="Clique nesta janela. Enter alterna armado/desarmado.")
        self.motion = tk.StringVar(value="PARADO")
        self.telemetry_status = tk.StringVar(value="MPU: aguardando firmware com telemetria Bluetooth")
        for text, size in [("OmniBot · Teclado", 23), ("W A S D  ou  ↑ ↓ ← →  — mover", 17),
                           ("Q / E — girar     Enter — armar/desarmar", 15),
                           ("ESPAÇO — parar     Esc — encerrar", 15)]:
            tk.Label(self.root, text=text, bg="#14212b", fg="#eff7fa", font=("Sans", size)).pack(pady=7)
        self.level_scale = tk.Scale(
            self.root, from_=40, to=100, resolution=5, orient="horizontal",
            label="Intensidade do comando (%)", length=400,
            bg="#14212b", fg="#eff7fa", highlightthickness=0, takefocus=False,
            command=self.set_level)
        self.level_scale.set(round(level * 100))
        self.level_scale.pack(pady=6)
        self.level_scale.bind("<KeyPress>", self.key_press)
        self.level_scale.bind("<KeyRelease>", self.key_release)
        self.level_scale.bind("<ButtonRelease-1>", lambda _: self.root.focus_set())
        for variable, color in [(self.connection, "#6fd9d0"), (self.status, "#cbd8e0"),
                                (self.motion, "#ffcc8a"), (self.telemetry_status, "#b6cfdd")]:
            tk.Label(self.root, textvariable=variable, bg="#14212b", fg=color, wraplength=590).pack(pady=5)
        self.root.bind("<KeyPress>", self.key_press)
        self.root.bind("<KeyRelease>", self.key_release)
        self.root.bind("<FocusIn>", lambda _: setattr(self.state, "focused", True))
        self.root.bind("<FocusOut>", lambda _: self.root.after_idle(self.check_focus))
        self.root.protocol("WM_DELETE_WINDOW", self.request_close)

    def set_level(self, value):
        self.state.level = float(value) / 100

    def show_mirror_controls(self):
        self.root.geometry("620x620")
        self.turn_scale = self.tk.Scale(
            self.root, from_=1, to=100, resolution=1, orient="horizontal",
            label="Giro digital — somente MuJoCo (%)", length=400,
            bg="#14212b", fg="#eff7fa", highlightthickness=0, takefocus=False,
            command=lambda value: self.mirror.set_turn_gain(float(value) / 100))
        self.turn_scale.set(round(self.mirror.turn_gain * 100))
        self.turn_scale.pack(pady=6)
        self.turn_scale.bind("<KeyPress>", self.key_press)
        self.turn_scale.bind("<KeyRelease>", self.key_release)
        self.turn_scale.bind("<ButtonRelease-1>", lambda _: self.root.focus_set())
        self.force_scale = self.tk.Scale(
            self.root, from_=50, to=300, resolution=10, orient="horizontal",
            label="Força digital — somente MuJoCo (% da base)", length=400,
            bg="#14212b", fg="#eff7fa", highlightthickness=0, takefocus=False,
            command=lambda value: self.mirror.set_force_gain(float(value) / 100))
        self.force_scale.set(round(self.mirror.force_gain * 100))
        self.force_scale.pack(pady=6)
        self.force_scale.bind("<KeyPress>", self.key_press)
        self.force_scale.bind("<KeyRelease>", self.key_release)
        self.force_scale.bind("<ButtonRelease-1>", lambda _: self.root.focus_set())

    def check_focus(self):
        if self.root.focus_displayof() is None:
            self.state.lose_focus()
            self.motion.set("PARADO — janela sem foco")

    def key_press(self, event):
        key = event.keysym.lower()
        if key in self.releases:
            self.root.after_cancel(self.releases.pop(key))
        if key == "escape":
            self.request_close()
        else:
            self.state.key_down(key)
        return "break"

    def key_release(self, event):
        key = event.keysym.lower()
        if key not in self.releases:
            # No X11, o KeyPress da repetição pode chegar em outra passagem do
            # loop. after_idle soltava a tecla antes dessa repetição chegar.
            self.releases[key] = self.root.after(KEY_RELEASE_DELAY_MS, lambda: self.release(key))
        return "break"

    def release(self, key):
        self.releases.pop(key, None)
        self.state.key_up(key)

    def reset(self):
        self.state.reset()
        self.options_held = False

    def on_connection(self, connected):
        self.connection.set("Bluetooth conectado" if connected else "Bluetooth desconectado")
        if self.mirror:
            self.mirror.connected(connected)

    def on_feedback(self, message):
        self.status.set(message)

    def on_firmware_feedback(self, kind):
        if self.mirror:
            self.mirror.arm_feedback(kind)

    def on_report_sent(self, report, now):
        self.last_sent_report = report
        if self.mirror:
            self.mirror.publish(report, now)

    def on_telemetry(self, sample, now):
        valid = "OK" if sample.gyro_ok and sample.yaw_trusted and sample.gyro_sign_confirmed else "aguardando validação"
        simulation = self.mirror.snapshot() if self.mirror else {}
        simulated_rate = simulation.get("sim_yaw_rate_dps")
        simulated_text = f" | simulado {simulated_rate:+.1f} °/s" if simulated_rate is not None else ""
        self.telemetry_status.set(f"MPU: real {sample.real_yaw_rate_dps:+.1f} °/s{simulated_text} | {valid}")
        if self.mirror:
            self.mirror.apply_telemetry(sample)
        if self.recorder:
            try:
                self.recorder.write(sample, simulation,
                                    self.last_sent_report, now)
            except OSError as exc:
                print(f"Falha na gravação da telemetria: {exc}", file=sys.stderr)
                self.status.set(f"Falha na coleta: {exc}")
                self.recorder.close()
                self.recorder = None

    def request_close(self):
        self.shutdown_requested = True
        self.state.lose_focus()

    def read(self):
        try:
            self.root.update()
        except self.tk.TclError:
            self.shutdown_requested = True
        if self.mirror and self.mirror.is_closed():
            if not self.shutdown_requested:
                print("MuJoCo fechado; encerrando também o controle do robô.", flush=True)
            self.shutdown_requested = True
        if self.shutdown_requested:
            return neutral_report(stop=True)
        report = self.state.report()
        held = bool(report[14] & 8)
        if held and not self.options_held:
            self.options_serial += 1
        self.options_held = held
        keys = self.state.keys & MOVEMENT_KEYS
        self.motion.set("Teclas: " + " ".join(sorted(keys)) if keys and not self.state.stop_latched else "PARADO")
        return report

    def close(self):
        if self.recorder:
            self.recorder.close()
        if self.mirror:
            self.mirror.close()
        try:
            self.root.destroy()
        except self.tk.TclError:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adapter", default="hci0")
    parser.add_argument("--level", type=float, default=1.0, help="intensidade do analógico virtual, de 0.4 a 1 (padrão: 1)")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--test", "--simulation-only", dest="test", action="store_true", help="simulação local, sem conexão com o robô")
    parser.add_argument("--seconds", type=int, default=0)
    parser.add_argument("--mujoco", action="store_true", help="abre MuJoCo e espelha os comandos publicados por Bluetooth")
    parser.add_argument("--model", choices=["1", "2"], default="2", help="modelo MuJoCo: 1=omniwheel, 2=rodas reais de 60 mm (padrão)")
    parser.add_argument("--sim-speed", type=float, default=0.7, help="escala linear presumida do firmware na simulação (0.1 a 1)")
    parser.add_argument("--sim-rotation-speed", type=float, default=0.5, help="escala de giro presumida do firmware na simulação (0.1 a 1)")
    parser.add_argument("--sim-turn-gain", type=float, default=0.1, help="ganho do giro somente no MuJoCo, de 0.01 a 1 (padrão: 0.1)")
    parser.add_argument("--sim-force-gain", type=float, default=2.0, help="força dos motores somente no MuJoCo, de 0.5 a 3 (padrão: 2)")
    parser.add_argument("--record", metavar="CSV", help="salva telemetria real; use auto para nome automático em dados/")
    args = parser.parse_args()
    if not 0.4 <= args.level <= 1 or args.seconds < 0:
        parser.error("use level entre 0.4 e 1 e seconds >= 0")
    source = None
    try:
        source = KeyboardSource(args.level)
        print(f"Intensidade inicial: {source.state.level:.0%} do analógico virtual (ajustável na janela).", flush=True)
        if args.mujoco:
            from simulation_mirror import SimulationMirror
            source.mirror = SimulationMirror(args.model, args.sim_speed, args.sim_rotation_speed,
                                             args.sim_turn_gain, args.sim_force_gain)
            source.mirror.start()
            source.show_mirror_controls()
            source.status.set("MuJoCo: comandos espelhados; posição física não medida.")
        if args.test:
            source.connection.set("Simulação local — sem conexão com o robô")
            source.telemetry_status.set("MPU: modo de simulação local")
            if source.mirror:
                source.mirror.connected(True)
            deadline = time.monotonic() + args.seconds if args.seconds else float("inf")
            while not source.shutdown_requested and time.monotonic() < deadline:
                report = source.read()
                source.on_report_sent(report, time.monotonic())
                time.sleep(0.02)
            return 0
        if args.record:
            from esp_telemetry import CsvRecorder
            source.recorder = CsvRecorder(args.record)
            print("Coleta habilitada; o CSV será criado ao receber o primeiro pacote real do ESP.", flush=True)
        from bluez_gamepad import BluetoothGamepad
        return BluetoothGamepad(args.adapter, source, NAME, REPORT_MAP, args.seconds, args.debug).run()
    except KeyboardInterrupt:
        print("\nControle encerrado.")
    except Exception as exc:
        print(f"Erro: {str(exc).strip() or type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if source:
            source.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
