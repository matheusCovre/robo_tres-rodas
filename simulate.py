"""Simulação MuJoCo com controle pela janela e cinemática do OmniBot."""

import argparse
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import math
from pathlib import Path
from queue import Empty, Queue
import threading
import time

import mujoco
import mujoco.viewer

from omnibot_control import OmniBotControl


MODELS = {"1": "robot.xml", "2": "robot_real.xml"}


class CommandServer:
    def __init__(self, port):
        self.port = port
        self.commands = Queue()
        self.loop = None
        self.clients = set()
        self.ready = threading.Event()
        self.error = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()
        self.ready.wait(timeout=5)
        if self.error:
            raise RuntimeError(f"WebSocket indisponível: {self.error}") from self.error
        if not self.ready.is_set():
            raise RuntimeError("Tempo esgotado ao iniciar WebSocket")

    def _run(self):
        try:
            import websockets

            async def handler(socket, _path):
                self.clients.add(socket)
                try:
                    async for message in socket:
                        if isinstance(message, str):
                            self.commands.put(message)
                finally:
                    self.clients.discard(socket)
                    self.commands.put("S")

            async def serve():
                async with websockets.serve(handler, "127.0.0.1", self.port):
                    self.ready.set()
                    await asyncio.Future()

            self.loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(serve())
        except Exception as exc:
            self.error = exc
            self.ready.set()

    def broadcast(self, message):
        if self.loop and self.clients:
            async def send_all():
                await asyncio.gather(
                    *(client.send(message) for client in tuple(self.clients)),
                    return_exceptions=True,
                )

            asyncio.run_coroutine_threadsafe(send_all(), self.loop)


def start_web_interface(port, websocket_port):
    """Serve apenas a interface local de teste."""
    page = Path(__file__).with_name("interface.html").read_text(encoding="utf-8")
    page = page.replace("__WS_PORT__", str(websocket_port)).encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/", "/index.html"):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, _format, *_args):
            pass

    http = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    return http


def yaw_and_rate(data):
    qw, qx, qy, qz = data.qpos[3:7]
    yaw = math.atan2(2 * (qw * qz + qx * qy), 1 - 2 * (qy * qy + qz * qz))
    return yaw, data.qvel[5]


def telemetry(control, yaw, yaw_rate, client_count):
    """Campos de sendTelemetry() na ordem original; bússola ausente no MJCF."""
    values = [
        f"{math.degrees(yaw - control.yaw_zero):.1f}", "0.0",
        *(f"{value:.2f}" for value in control.wheels),
        str(int(control.armed)), "1", "0", str(int(control.heading_hold)),
        str(int(control.field_oriented)), "0", str(client_count), "0",
        f"{math.degrees(yaw_rate):.2f}", "0.0", "0.0", "0", "1",
        "0", "1", "1", "0.0", "0", "0", "0",
    ]
    return "T " + " ".join(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, help="1=omniwheel, 2=roda real")
    parser.add_argument("--websocket-port", type=int, default=8765, help="porta WebSocket local (padrão: 8765)")
    parser.add_argument("--http-port", type=int, default=8000, help="porta da interface web local (padrão: 8000)")
    parser.add_argument("--web-ui", action="store_true", help="ativa a interface web opcional")
    args = parser.parse_args()
    choice = args.model or input("Modelo [1] omniwheel / [2] roda real: ").strip()
    if choice not in MODELS:
        parser.error("modelo deve ser 1 ou 2")
    model = mujoco.MjModel.from_xml_path(str(Path(__file__).with_name(MODELS[choice])))
    data = mujoco.MjData(model)
    control = OmniBotControl()
    server = CommandServer(args.websocket_port) if args.web_ui else None
    if server:
        server.start()
        try:
            start_web_interface(args.http_port, server.port)
        except OSError as exc:
            raise RuntimeError(f"Não foi possível abrir a interface na porta {args.http_port}: {exc}") from exc
        print(f"WebSocket OmniBot: ws://127.0.0.1:{server.port}/")
        print(f"Interface de teste: http://127.0.0.1:{args.http_port}/")

    key_commands = {
        265: (0.7, 0, 0), 264: (-0.7, 0, 0),
        263: (0, 0.7, 0), 262: (0, -0.7, 0),
        32: (0, 0, 0.5),
    }

    def key_callback(keycode):
        if keycode in key_commands:
            x, y, r = key_commands[keycode]
            control.handle_command(f"C {x} {y} {r}")

    print("MuJoCo: setas movem | Espaço gira | ESC sai")
    print("Cinemática OmniBot aplicada aos três atuadores")
    last_tick = time.monotonic()
    last_telemetry = 0.0
    with mujoco.viewer.launch_passive(model, data, key_callback=key_callback) as viewer:
        while viewer.is_running():
            started = time.monotonic()
            if server:
                try:
                    while True:
                        control.handle_wire_command(server.commands.get_nowait())
                except Empty:
                    pass
            yaw, yaw_rate = yaw_and_rate(data)
            dt = min(started - last_tick, 0.05)
            last_tick = started
            for index, value in enumerate(control.tick(dt, yaw, yaw_rate, started)):
                data.ctrl[index] = value
            mujoco.mj_step(model, data)
            viewer.sync()
            if server and started - last_telemetry >= 0.1:
                server.broadcast(telemetry(control, yaw, yaw_rate, len(server.clients)))
                server.broadcast(f"P {data.qpos[0]:.3f} {data.qpos[1]:.3f} {math.degrees(yaw):.1f}")
                last_telemetry = started
            delay = model.opt.timestep - (time.monotonic() - started)
            if delay > 0:
                time.sleep(delay)


if __name__ == "__main__":
    main()
