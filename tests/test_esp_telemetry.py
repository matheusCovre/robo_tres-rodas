import contextlib
import csv
from dataclasses import replace
import io
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from esp_telemetry import CsvRecorder, PACKET, decode_telemetry, summarize_csv


def sample():
    return decode_telemetry(PACKET.pack(1, 254, 123456, 100, -456, 16384, -8192, 0, 25, -50, 100, 255))


class PacketTests(unittest.TestCase):
    def test_firmware_keeps_upstream_motor_code_and_pin_configuration(self):
        directory = Path(__file__).resolve().parents[1] / "firmware/OmniBotTelemetry"
        manifest = json.loads((directory / "upstream.json").read_text())
        for name in ("config.h", "motors.cpp", "motors.h", "kinematics.cpp"):
            content = (directory / name).read_bytes()
            blob = b"blob " + str(len(content)).encode() + b"\0" + content
            self.assertEqual(hashlib.sha1(blob).hexdigest(), manifest["upstream_blobs"][name])

    def test_twenty_byte_packet_and_units(self):
        value = sample()
        self.assertEqual(PACKET.size, 20)
        self.assertEqual(value.real_yaw_deg, 10)
        self.assertEqual(value.real_yaw_rate_dps, -45.6)
        self.assertAlmostEqual(value.accel_x_m_s2, 9.80665)
        self.assertEqual(value.motor2_command, -0.5)
        self.assertTrue(value.armed and value.gyro_ok and value.yaw_trusted)

    def test_rejects_wrong_length_version_and_motor_range(self):
        with self.assertRaises(ValueError):
            decode_telemetry(bytes(19))
        with self.assertRaises(ValueError):
            decode_telemetry(PACKET.pack(2, 0, 0, *([0] * 9)))
        with self.assertRaises(ValueError):
            decode_telemetry(PACKET.pack(1, 0, 0, 0, 0, 0, 0, 0, 101, 0, 0, 0))

    @unittest.skipUnless(shutil.which("g++"), "Compilador C++ não disponível")
    def test_actual_firmware_encoder_matches_python_decoder(self):
        header = Path(__file__).resolve().parents[1] / "firmware/OmniBotTelemetry/telemetry_ble_protocol.h"
        program = f'''#include <cstdio>
#include "{header}"
int main() {{
  omnibot_telemetry::Sample s{{}};
  s.timeMs=123456; s.yawDeg=370; s.yawRateDps=-45.6f;
  s.ax=16384; s.ay=-8192; s.az=0;
  s.motors[0]=0.25f; s.motors[1]=-0.5f; s.motors[2]=1.0f; s.flags=255;
  uint8_t out[20]; omnibot_telemetry::encode(out,254,s);
  return std::fwrite(out,1,20,stdout)==20 ? 0 : 1;
}}'''
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "encoder"
            subprocess.run(["g++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-x", "c++", "-", "-o", str(executable)],
                           input=program, text=True, check=True, capture_output=True)
            encoded = subprocess.check_output([str(executable)])
        self.assertEqual(decode_telemetry(encoded), sample())


class RecordingTests(unittest.TestCase):
    def test_summary_does_not_fit_gyro_with_unconfirmed_sign(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.csv"
            recorder = CsvRecorder(path)
            with contextlib.redirect_stdout(io.StringIO()):
                recorder.write(replace(sample(), gyro_sign_confirmed=False), now=10)
                recorder.close()
            self.assertEqual(summarize_csv(path)["valid_gyro_samples"], 0)

    def test_recording_is_lazy_and_contains_measured_and_simulated_fields(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.csv"
            recorder = CsvRecorder(path)
            self.assertFalse(path.exists())
            simulation = {"sim_host_time_s": 99.99, "sim_yaw_rate_dps": -40, "sim_speed_m_s": 0.2}
            with contextlib.redirect_stdout(io.StringIO()):
                recorder.write(sample(), simulation, b"abc", now=100)
                recorder.close()
            with path.open() as file:
                rows = list(csv.DictReader(file))
            self.assertEqual(rows[0]["real_yaw_rate_dps"], "-45.6")
            self.assertEqual(rows[0]["sim_speed_m_s"], "0.2")
            self.assertNotIn("real_speed_m_s", rows[0])
            self.assertEqual(rows[0]["sent_report_hex"], "616263")
            summary = summarize_csv(path)
            self.assertEqual(summary["samples"], 1)
            self.assertAlmostEqual(summary["approx_yaw_rate_rmse_dps"], 5.6)

    def test_packet_loss_handles_sequence_wrap_and_reboot(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.csv"
            recorder = CsvRecorder(path)
            with contextlib.redirect_stdout(io.StringIO()):
                recorder.write(replace(sample(), sequence=255, esp_time_ms=1000), now=10)
                recorder.write(replace(sample(), sequence=1, esp_time_ms=1200), now=10.2)
                recorder.write(replace(sample(), sequence=0, esp_time_ms=100), now=11)
                recorder.close()
            with path.open() as file:
                lost = [int(row["lost_packets"]) for row in csv.DictReader(file)]
            self.assertEqual(lost, [0, 1, 0])


if __name__ == "__main__":
    unittest.main()
