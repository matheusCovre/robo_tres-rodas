"""Controle USB -> gamepad BLE no notebook -> firmware OmniBot, sem usar Wi-Fi."""

import argparse
import struct
import sys
import time

from gamepad_control import GamepadState, LinuxGamepad


# Layout de 16 bytes interpretado por XboxControllerNotificationParser::update.
# https://github.com/asukiaaa/arduino-XboxControllerNotificationParser
REPORT = struct.Struct("<6H4B")
NAME = "Xbox Notebook"
REPORT_MAP = bytes.fromhex(
    "05 01 09 05 a1 01 85 01 "
    "09 30 09 31 09 33 09 34 15 00 26 ff ff 75 10 95 04 81 02 "
    "09 32 09 35 15 00 26 ff 03 75 10 95 02 81 02 "
    "09 39 15 00 25 08 75 08 95 01 81 02 "
    "05 09 19 01 29 10 15 00 25 01 75 01 95 10 81 02 "
    "19 11 29 18 75 01 95 08 81 02 "
    "85 03 06 00 ff 09 01 15 00 26 ff 00 75 08 95 08 91 02 c0"
)


def neutral_report(stop=False):
    return REPORT.pack(32767, 32767, 32767, 32767, 0, 0, 0, 2 if stop else 0, 0, 0)


def unsigned_axis(value):
    if abs(value) <= 0.05:
        return 32767
    return round((max(-1.0, min(1.0, value)) + 1) * 32767.5)


def encode_report(state):
    axes, buttons = state.axes, state.buttons
    axis_values = [unsigned_axis(axes.get(code, 0)) for code in (0, 1, 3, 4)]
    if buttons.get(305):  # Círculo/B: parada, mesmo com analógicos fora do centro.
        axis_values = [32767] * 4
    triggers = [round((max(-1.0, min(1.0, axes.get(code, -1))) + 1) * 511.5)
                for code in (2, 5)]
    hx, hy = axes.get(16, 0), axes.get(17, 0)
    direction = {
        (0, -1): 1, (1, -1): 2, (1, 0): 3, (1, 1): 4,
        (0, 1): 5, (-1, 1): 6, (-1, 0): 7, (-1, -1): 8,
    }.get(((hx > 0.5) - (hx < -0.5), (hy > 0.5) - (hy < -0.5)), 0)
    main = sum(mask for code, mask in [(304, 1), (305, 2), (308, 8),
                                      (307, 16), (310, 64), (311, 128)] if buttons.get(code))
    center = sum(mask for code, mask in [(314, 4), (315, 8), (316, 16),
                                        (317, 32), (318, 64)] if buttons.get(code))
    return REPORT.pack(*axis_values, *triggers, direction, main, center, 0)


def describe_report(report):
    lx, ly, rx, ry, lt, rt, direction, buttons, center, _ = REPORT.unpack(report)
    return (f"LX={lx} LY={ly} RX={rx} RY={ry} L2={lt} R2={rt} "
            f"Options={int(bool(center & 8))} círculo={int(bool(buttons & 2))} "
            f"direcional={direction}")


def feedback_kind(report):
    if len(report) != 8 or report[0] != 3:
        return None
    return {
        (60, 60, 12, 0, 0): "ativação (1 pulso)",
        (60, 60, 7, 8, 1): "desativação (2 pulsos)",
        (30, 30, 5, 0, 0): "confirmação curta",
        (40, 40, 5, 6, 1): "limite de ajuste",
    }.get(tuple(report[3:]))


class ReportScheduler:
    """Descarta amostras intermediárias; limita mudanças a 10 Hz e repete a 5 Hz."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.last = None
        self.sent_at = float("-inf")

    def should_send(self, report, now):
        elapsed = now - self.sent_at
        changed = report != self.last
        urgent = self.last is None
        if self.last is not None:
            urgent = report[12:] != self.last[12:]
            old_axes = REPORT.unpack(self.last)[:3]
            new_axes = REPORT.unpack(report)[:3]
            urgent = urgent or (any(axis != 32767 for axis in old_axes)
                                and all(axis == 32767 for axis in new_axes))
        if urgent or changed and elapsed >= 0.1 - 1e-9 or elapsed >= 0.2 - 1e-9:
            self.last, self.sent_at = report, now
            return True
        return False


class ReportSource:
    def __init__(self, gamepad=None, neutral=False):
        self.gamepad = gamepad
        self.neutral = neutral
        self.ready = False
        self.options_serial = 0
        self.options_held = False
        self.last_state = GamepadState()

    def reset(self):
        self.ready = False
        self.options_held = False

    def read(self):
        state = self.gamepad.poll() if self.gamepad else GamepadState()
        self.last_state = state
        if self.neutral:
            return neutral_report()
        if not self.ready:
            centered = all(abs(state.axes.get(code, 0)) <= 0.15 for code in (0, 1, 3, 4))
            if centered and not any(state.buttons.values()):
                self.ready = True
                print("Controle pronto. Options alterna armado; círculo para.", flush=True)
            return neutral_report()
        report = encode_report(state)
        held = bool(report[14] & 8)
        if held and not self.options_held:
            self.options_serial += 1
        self.options_held = held
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", default="/dev/input/js0")
    parser.add_argument("--adapter", default="hci0")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="consulta capacidade Bluetooth; não anuncia nem pareia")
    mode.add_argument("--neutral", action="store_true", help="teste de pareamento: envia apenas analógicos neutros e nenhum botão")
    mode.add_argument("--test", action="store_true", help="mostra entradas PS4 e relatório traduzido; não usa Bluetooth")
    parser.add_argument("--debug", action="store_true", help="mostra relatórios enviados e feedback recebido do firmware")
    parser.add_argument("--seconds", type=int, default=0, help="encerra após N segundos; 0 aguarda Ctrl+C")
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("seconds deve ser positivo ou zero")
    gamepad = None
    try:
        if args.check:
            from bluez_gamepad import inspect_adapter
            inspect_adapter(args.adapter)
            return 0
        if not args.neutral:
            gamepad = LinuxGamepad(args.device)
            print("Controle USB:", gamepad.name, flush=True)
            state = gamepad.poll()
            if not {0, 1, 3, 4} <= state.axes.keys() or not {305, 315} <= state.buttons.keys():
                raise OSError("Controle sem os eixos e botões Sony esperados")
        source = ReportSource(gamepad, args.neutral)
        if args.test:
            print("Diagnóstico PS4: nenhum comando é enviado ao robô.", flush=True)
            deadline = time.monotonic() + args.seconds if args.seconds else float("inf")
            previous = None
            while time.monotonic() < deadline:
                report = source.read()
                state = source.last_state
                raw_axes = tuple(round(state.axes.get(code, 0), 2) for code in (0, 1, 3, 4))
                snapshot = (report, source.ready, tuple(sorted(code for code, value in state.buttons.items() if value)), raw_axes)
                if snapshot != previous:
                    print(f"PS4 LX/LY/RX/RY={raw_axes} botões={snapshot[2]} | liberado={source.ready} | {describe_report(report)}", flush=True)
                    previous = snapshot
                time.sleep(0.05)
            return 0
        from bluez_gamepad import BluetoothGamepad
        session = BluetoothGamepad(args.adapter, source, NAME, REPORT_MAP, args.seconds, debug=args.debug)
        return session.run()
    except KeyboardInterrupt:
        print("\nPonte encerrada.")
    except Exception as exc:
        print(f"Erro Bluetooth: {str(exc).strip() or type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        if gamepad:
            gamepad.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
