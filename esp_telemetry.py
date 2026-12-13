"""Telemetria BLE do ESP: MPU e comandos, sem estimar velocidade linear por IMU."""

import csv
from dataclasses import asdict, dataclass
from datetime import datetime
import math
from pathlib import Path
import struct
import time


TELEMETRY_UUID = "c829e4b0-6fba-4a89-8f80-6b5b17915101"
PACKET = struct.Struct("<BBI5h3bB")  # 20 bytes: cabe no payload de MTU 23.
VERSION = 1
ACCEL_SCALE = 9.80665 / 16384  # MPU explicitamente configurado para +/-2 g.


@dataclass(frozen=True)
class Telemetry:
    sequence: int
    esp_time_ms: int
    real_yaw_deg: float
    real_yaw_rate_dps: float
    accel_x_m_s2: float
    accel_y_m_s2: float
    accel_z_m_s2: float
    motor1_command: float
    motor2_command: float
    motor3_command: float
    armed: bool
    gyro_ok: bool
    compass_ok: bool
    heading_hold: bool
    field_oriented: bool
    gyro_still: bool
    yaw_trusted: bool
    gyro_sign_confirmed: bool


def decode_telemetry(data):
    if len(data) != PACKET.size:
        raise ValueError(f"Telemetria deve ter {PACKET.size} bytes, recebeu {len(data)}")
    version, sequence, timestamp, yaw, rate, ax, ay, az, m1, m2, m3, flags = PACKET.unpack(data)
    if version != VERSION:
        raise ValueError(f"Versão de telemetria não suportada: {version}")
    if any(abs(value) > 100 for value in (m1, m2, m3)):
        raise ValueError("Comando de motor fora do intervalo -100..100")
    return Telemetry(sequence, timestamp, yaw / 10, rate / 10,
                     ax * ACCEL_SCALE, ay * ACCEL_SCALE, az * ACCEL_SCALE,
                     m1 / 100, m2 / 100, m3 / 100,
                     *(bool(flags & 1 << bit) for bit in range(8)))


class CsvRecorder:
    def __init__(self, destination="auto"):
        if destination == "auto":
            name = "ensaio_" + datetime.now().strftime("%Y%m%d_%H%M%S_%f") + ".csv"
            self.path = Path(__file__).with_name("dados") / name
        else:
            self.path = Path(destination).expanduser()
        self.file = self.writer = None
        self.samples = 0
        self.previous_sequence = self.previous_timestamp = None
        self.last_flush = 0

    def write(self, sample, simulation=None, sent_report=None, now=None):
        now = time.monotonic() if now is None else now
        lost = 0
        # Não interpreta reboot do ESP como centenas de pacotes perdidos.
        if self.previous_sequence is not None:
            elapsed = (sample.esp_time_ms - self.previous_timestamp) & 0xFFFFFFFF
            difference = (sample.sequence - self.previous_sequence) & 0xFF
            if elapsed < 60000 and difference:
                lost = difference - 1
        self.previous_sequence, self.previous_timestamp = sample.sequence, sample.esp_time_ms
        sim = simulation or {}
        row = {"host_time_s": now, **asdict(sample), "lost_packets": lost,
               "sim_host_time_s": sim.get("sim_host_time_s", ""),
               "sim_time_s": sim.get("sim_time_s", ""),
               "sim_x_m": sim.get("sim_x_m", ""), "sim_y_m": sim.get("sim_y_m", ""),
               "sim_speed_m_s": sim.get("sim_speed_m_s", ""),
               "sim_yaw_deg": sim.get("sim_yaw_deg", ""),
               "sim_yaw_rate_dps": sim.get("sim_yaw_rate_dps", ""),
               "sent_report_hex": sent_report.hex() if sent_report else ""}
        if self.file is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.file = self.path.open("x", newline="", encoding="utf-8")
            self.writer = csv.DictWriter(self.file, fieldnames=list(row))
            self.writer.writeheader()
            print(f"Telemetria real recebida; gravando {self.path}", flush=True)
        self.writer.writerow(row)
        self.samples += 1
        if now - self.last_flush >= 1:
            self.file.flush()
            self.last_flush = now

    def close(self):
        if self.file:
            self.file.close()
            self.file = None
            print(f"Coleta encerrada: {self.samples} amostras em {self.path}", flush=True)


def summarize_csv(path):
    """Resumo de giro medido, sem inferir velocidade real de translação."""
    actual, simulated, errors = [], [], []
    rows = 0
    with Path(path).open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            rows += 1
            if any(row.get(flag) != "True" for flag in ("gyro_ok", "yaw_trusted", "gyro_sign_confirmed")):
                continue
            rate = float(row["real_yaw_rate_dps"])
            actual.append(rate)
            if row.get("sim_yaw_rate_dps"):
                value = float(row["sim_yaw_rate_dps"])
                # Comparação aproximada: relógios/latência Bluetooth não alinhados.
                age = float(row["host_time_s"]) - float(row["sim_host_time_s"])
                if 0 <= age <= 0.25:
                    simulated.append(value)
                    errors.append((value - rate) ** 2)
    return {"samples": rows, "valid_gyro_samples": len(actual),
            "real_yaw_rate_peak_dps": max(map(abs, actual), default=0),
            "sim_yaw_rate_peak_dps": max(map(abs, simulated), default=0),
            "approx_yaw_rate_rmse_dps": math.sqrt(sum(errors) / len(errors)) if errors else None}


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Resume a velocidade angular medida no ESP e simulada.")
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize_csv(args.csv), indent=2, ensure_ascii=False))
