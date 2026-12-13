"""Ponte Linux: controle USB -> notebook -> WebSocket do OmniBot físico."""

import argparse
import asyncio
import errno
import fcntl
import math
import os
from pathlib import Path
import struct
import sys
import time


DEFAULT_URL = "ws://192.168.4.1:81/"
# Códigos Linux, consultados pelo mapa do dispositivo, não pela ordem dos eixos.
ABS_X, ABS_Y, ABS_RX = 0, 1, 3
BTN_SOUTH, BTN_EAST, BTN_WEST, BTN_TL = 304, 305, 308, 310
EVENT = struct.Struct("IhBB")


def stick(x, y, deadzone):
    length = math.hypot(x, y)
    if length <= deadzone:
        return 0.0, 0.0
    scale = (min(length, 1.0) - deadzone) / ((1 - deadzone) * length)
    return x * scale, y * scale


class GamepadState:
    def __init__(self):
        self.axes = {}
        self.buttons = {}
        self.pressed = set()

    def event(self, kind, code, value, initial=False):
        if kind == 2:
            self.axes[code] = max(-1.0, value / 32767.0)
        elif kind == 1:
            if value and not self.buttons.get(code) and not initial:
                self.pressed.add(code)
            self.buttons[code] = bool(value)

    def motion(self, speed, deadzone):
        x, y = stick(self.axes.get(ABS_X, 0), -self.axes.get(ABS_Y, 0), deadzone)
        rotation, _ = stick(-self.axes.get(ABS_RX, 0), 0, deadzone)
        return x * speed, y * speed, rotation * speed


class LinuxGamepad:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self.state = GamepadState()
        try:
            name = bytearray(128)
            fcntl.ioctl(self.fd, 0x80806A13, name)
            self.name = name.split(b"\0")[0].decode(errors="replace")
            self.axis_map = bytearray(64)
            fcntl.ioctl(self.fd, 0x80406A32, self.axis_map)
            button_bytes = bytearray(1024)
            fcntl.ioctl(self.fd, 0x84006A34, button_bytes)
            self.button_map = struct.unpack("512H", button_bytes)
        except BaseException:
            os.close(self.fd)
            raise

    def poll(self):
        self.state.pressed.clear()
        for _ in range(256):
            try:
                raw = os.read(self.fd, EVENT.size)
            except BlockingIOError:
                return self.state
            if len(raw) != EVENT.size:
                raise OSError(errno.ENODEV, "Controle USB desconectado")
            _, value, kind, number = EVENT.unpack(raw)
            initial, kind = bool(kind & 0x80), kind & 0x7F
            if kind == 2:
                self.state.event(kind, self.axis_map[number], value, initial)
            elif kind == 1:
                self.state.event(kind, self.button_map[number], value, initial)
        raise OSError("Fila de eventos do controle excedeu o limite; ponte interrompida")

    def close(self):
        os.close(self.fd)


class BridgeControl:
    """Libera movimento após armar; L1 pode ser exigido por opção."""

    def __init__(self, speed=0.3, deadzone=0.15, require_l1=False):
        self.speed = speed
        self.deadzone = deadzone
        self.require_l1 = require_l1
        self.armed = False
        self.release_required = True
        self.moving = False

    def commands(self, state):
        held = state.buttons.get(BTN_TL, False)
        motion = state.motion(self.speed, self.deadzone)
        if BTN_EAST in state.pressed or BTN_WEST in state.pressed:
            self.armed = False
            self.release_required = True
            self.moving = False
            return ["S", "E 0"]
        if BTN_SOUTH in state.pressed and not held and not any(motion):
            self.armed = True
            # O botão já está solto neste instante; a próxima pressão vale.
            self.release_required = False
            return ["S", "E 1"]
        if not held:
            self.release_required = False
        allowed = self.armed and (not self.require_l1 or held and not self.release_required)
        if allowed and any(motion):
            self.moving = True
            return ["C " + " ".join(f"{value:.4f}" for value in motion)]
        if self.moving:
            self.moving = False
            return ["S"]
        return []


def robot_status(message):
    if not isinstance(message, str):
        return None
    fields = message.split()
    if len(fields) < 7 or fields[0] != "T" or fields[6] not in ("0", "1"):
        return None
    return "Robô: " + ("ARMADO" if fields[6] == "1" else "DESARMADO") + " | motores: " + " ".join(fields[3:6])


async def inspect_robot(socket):
    """Confirma telemetria sem transmitir comandos ao robô."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        message = await asyncio.wait_for(socket.recv(), max(0.01, deadline - time.monotonic()))
        if isinstance(message, str) and message.startswith("T "):
            print("Telemetria recebida:", message)
            return
    raise TimeoutError("O endpoint não enviou telemetria OmniBot em 5 segundos")


async def control_robot(socket, gamepad, control):
    # O operador arma explicitamente pelo controle após a conexão.
    await socket.send("S")
    await socket.send("E 0")
    print("Conectado; motores desarmados.", flush=True)
    print("X/cruz arma (analógicos centrados, L1 solto).", flush=True)
    if control.require_l1:
        print("Segure L1 para mover; soltar L1 para imediatamente.", flush=True)
    else:
        print("Após armar, mova pelos analógicos; L1 não é necessário.", flush=True)
    print("Analógico esquerdo: translação. Direito: giro. Círculo/quadrado: para e desarma.")
    print("Ctrl+C encerra. Não abra outra página de controle durante o uso.", flush=True)
    last_report = 0.0
    last_status = None
    last_status_at = 0.0
    try:
        while True:
            state = gamepad.poll()
            for command in control.commands(state):
                await asyncio.wait_for(socket.send(command), 0.2)
                now = time.monotonic()
                if not command.startswith("C ") or now - last_report >= 0.5:
                    print(command, flush=True)
                    last_report = now
            if BTN_SOUTH in state.pressed and not control.armed:
                print("Armar recusado: solte L1 e centralize os analógicos.", flush=True)
            # Consome a telemetria e detecta desconexão sem bloquear a leitura USB.
            try:
                message = await asyncio.wait_for(socket.recv(), 0.02)
                status = robot_status(message)
                now = time.monotonic()
                if status and (status != last_status and now - last_status_at >= 0.5):
                    print(status, flush=True)
                    last_status, last_status_at = status, now
            except asyncio.TimeoutError:
                pass
            await asyncio.sleep(0.03)
    finally:
        try:
            await asyncio.wait_for(socket.send("S"), 0.3)
            await asyncio.wait_for(socket.send("E 0"), 0.3)
        except Exception:
            pass  # Sem rede, o timeout de comandos do firmware interrompe o movimento.


async def run(args, gamepad):
    from websockets.legacy.client import connect
    from websockets.exceptions import WebSocketException

    print(f"Conectando ao robô em {args.url}...", flush=True)
    try:
        async with connect(args.url, open_timeout=5, close_timeout=1, ping_interval=10) as socket:
            if args.check:
                await inspect_robot(socket)
            else:
                await control_robot(socket, gamepad, BridgeControl(args.speed, args.deadzone, args.require_l1))
    except TimeoutError as exc:
        raise TimeoutError(
            f"Tempo esgotado na comunicação com {args.url}. "
            "No endereço padrão, o notebook precisa estar na rede Wi-Fi OmniBot "
            "e o robô no modo Wi-Fi. Se o endereço foi alterado, confira --url."
        ) from exc
    except WebSocketException as exc:
        detail = str(exc).strip() or type(exc).__name__
        raise ConnectionError(f"Falha no WebSocket {args.url}: {detail}") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="/dev/input/js0", help="controle USB no Linux")
    parser.add_argument("--url", default=DEFAULT_URL, help="WebSocket do robô físico")
    parser.add_argument("--speed", type=float, default=0.3, help="limite dos comandos, de 0 a 1 (padrão: 0.3)")
    parser.add_argument("--deadzone", type=float, default=0.15, help="zona morta, de 0 a menos de 1")
    parser.add_argument("--require-l1", action="store_true", help="exige segurar L1 para mover após armar")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--list", action="store_true", help="lista controles, sem conexão ao robô")
    mode.add_argument("--test", action="store_true", help="mostra entradas USB, sem conexão ao robô")
    mode.add_argument("--check", action="store_true", help="lê telemetria do robô, sem enviar comandos")
    args = parser.parse_args()
    if not 0 < args.speed <= 1 or not 0 <= args.deadzone < 1:
        parser.error("use 0 < speed <= 1 e 0 <= deadzone < 1")
    gamepad = None
    try:
        if args.list:
            paths = sorted(Path("/dev/input").glob("js*"))
            if not paths:
                raise OSError("Nenhum controle encontrado em /dev/input/js*")
            for path in paths:
                device = LinuxGamepad(path)
                try:
                    print(f"{path}: {device.name}")
                finally:
                    device.close()
        else:
            if not args.check:
                gamepad = LinuxGamepad(args.device)
                print("Controle:", gamepad.name, flush=True)
                gamepad.poll()
                required_axes = {ABS_X, ABS_Y, ABS_RX}
                required_buttons = {BTN_SOUTH, BTN_EAST, BTN_WEST, BTN_TL}
                if not required_axes <= gamepad.state.axes.keys() or not required_buttons <= gamepad.state.buttons.keys():
                    raise OSError("Controle sem os eixos/botões esperados; confira o mapeamento")
            if args.test:
                while True:
                    state = gamepad.poll()
                    print(f"C {state.motion(args.speed, args.deadzone)} botões={[code for code, value in state.buttons.items() if value]}", flush=True)
                    time.sleep(0.2)
            else:
                asyncio.run(run(args, gamepad))
    except KeyboardInterrupt:
        print("\nPonte encerrada.")
    except (OSError, TimeoutError, ImportError) as exc:
        detail = str(exc).strip() or type(exc).__name__
        print(f"Erro: {detail}", file=sys.stderr)
        return 1
    finally:
        if gamepad:
            gamepad.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
