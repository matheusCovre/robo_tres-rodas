#pragma once
#include <stdint.h>
#include <Arduino.h>

namespace imu {

void init();
void update();

bool isGyroOk();
int gyroRestartCount();
float yawDeg();
float yawRateDps();
float gyroBiasDps();
float gyroNoiseDps();
bool isStill();
bool isYawTrusted();
void zeroYaw();
void accelerationRaw(int16_t& x, int16_t& y, int16_t& z);
void setMotorsIdle(bool idle);

void updateGyroSign(float commandedRotation);
int gyroSign();
bool isGyroSignConfirmed();

bool isCompassOk();
float compassHeadingDeg();
void beginCompassSampling();
void endCompassSampling();

}