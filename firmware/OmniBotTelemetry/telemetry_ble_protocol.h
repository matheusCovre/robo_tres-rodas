#pragma once
#include <stdint.h>
#include <math.h>

namespace omnibot_telemetry {
constexpr const char* UUID = "c829e4b0-6fba-4a89-8f80-6b5b17915101";
constexpr unsigned PACKET_SIZE = 20;

struct Sample {
  uint32_t timeMs;
  float yawDeg, yawRateDps;
  int16_t ax, ay, az;  // MPU6050, +/-2 g, 16384 LSB/g; inclui gravidade.
  float motors[3];    // comandos normalizados; não são RPM medidas.
  uint8_t flags;
};

inline int16_t scaled(float value, float scale, float low, float high) {
  if (!isfinite(value)) return 0;
  value = fmaxf(low, fminf(high, value * scale));
  return static_cast<int16_t>(lroundf(value));
}

inline void put16(uint8_t* out, int16_t value) {
  const uint16_t u = static_cast<uint16_t>(value);
  out[0] = u & 0xff; out[1] = u >> 8;
}

inline void encode(uint8_t* out, uint8_t sequence, const Sample& sample) {
  out[0] = 1; out[1] = sequence;
  for (unsigned i = 0; i < 4; ++i) out[2+i] = (sample.timeMs >> (8*i)) & 0xff;
  put16(out+6, scaled(remainderf(sample.yawDeg, 360.0f), 10, -1800, 1800));
  put16(out+8, scaled(sample.yawRateDps, 10, -32768, 32767));
  put16(out+10, sample.ax); put16(out+12, sample.ay); put16(out+14, sample.az);
  for (unsigned i = 0; i < 3; ++i)
    out[16+i] = static_cast<uint8_t>(static_cast<int8_t>(scaled(sample.motors[i], 100, -100, 100)));
  out[19] = sample.flags;
}
}
