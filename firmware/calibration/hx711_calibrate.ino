/*
 * hx711_calibrate.ino
 * 로드셀(HX711) 영점 보정, 스케일 팩터 산출, 반복 측정 표준편차 확인용 스케치.
 *
 * 시리얼 모니터 설정: 115200 baud, Newline
 * 명령어:
 *   t            : 빈 트레이 영점(tare) 맞추기
 *   c <그램>     : 기준 무게 물건을 올린 뒤 스케일 팩터 계산 (예: c 500)
 *   r            : 현재 무게 1회 읽기
 *   s [횟수]     : 반복 측정 후 평균·표준편차·3*sigma 출력 (기본 20회, 예: s 20)
 */

#include <Arduino.h>
#include <HX711.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

constexpr byte PIN_HX_DT = 3;
constexpr byte PIN_HX_SCK = 2;
constexpr unsigned long SERIAL_BAUD = 115200;
constexpr byte LINE_BUF_SIZE = 48;

HX711 scale;
float scaleFactor = 1.0f;
bool calibrated = false;
char lineBuf[LINE_BUF_SIZE];
byte lineLen = 0;

void printHelp() {
  Serial.println(F("=== HX711 Calibration Tool ==="));
  Serial.println(F("1) 빈 트레이를 올리고 't' 입력 (영점)"));
  Serial.println(F("2) 기준 물건(예: 500g 생수)을 올리고 'c 500' 입력"));
  Serial.println(F("3) 's 20' 입력 -> 평균/표준편차 확인 후 guard/weights.json에 반영"));
  Serial.println(F("   단일 측정: 'r'"));
}

bool waitReady(unsigned long timeoutMs = 2000) {
  const unsigned long start = millis();
  while (!scale.is_ready()) {
    if (millis() - start >= timeoutMs) {
      Serial.println(F("ERR: HX711 응답 없음 (배선 확인: DT=D3, SCK=D2)"));
      return false;
    }
    delay(5);
  }
  return true;
}

void cmdTare() {
  if (!waitReady()) return;
  scale.set_scale();
  scale.tare(15);
  Serial.print(F("OK TARE offset="));
  Serial.println(scale.get_offset());
}

void cmdCalibrate(float knownGrams) {
  if (knownGrams <= 0.0f) {
    Serial.println(F("ERR: 기준 무게는 0보다 커야 합니다. 예: c 500"));
    return;
  }
  if (!waitReady()) return;
  const double rawNet = scale.get_value(15);
  scaleFactor = static_cast<float>(rawNet / knownGrams);
  if (fabsf(scaleFactor) < 1e-4f) {
    Serial.println(F("ERR: raw 변화량이 너무 작습니다. 로드셀 연결을 확인하세요."));
    return;
  }
  scale.set_scale(scaleFactor);
  calibrated = true;

  Serial.print(F("OK CALIBRATED SCALE_FACTOR="));
  Serial.println(scaleFactor, 4);
  Serial.println(F("-> 이 값을 firmware/tray_controller/tray_controller.ino의 SCALE_FACTOR에 넣으세요."));
}

void cmdReadOnce() {
  if (!waitReady()) return;
  if (!calibrated) {
    Serial.print(F("RAW_NET="));
    Serial.println(scale.get_value(5), 1);
    return;
  }
  Serial.print(F("WEIGHT="));
  Serial.print(scale.get_units(5), 1);
  Serial.println(F(" g"));
}

void cmdRepeatStats(int count) {
  if (!calibrated) {
    Serial.println(F("ERR: 먼저 't'와 'c <그램>'으로 보정하세요."));
    return;
  }
  if (count < 2) count = 2;
  if (count > 50) count = 50;

  float values[50];
  float sum = 0.0f;
  float minVal = 1e9f;
  float maxVal = -1e9f;

  Serial.print(F("Sampling "));
  Serial.print(count);
  Serial.println(F(" times..."));

  for (int i = 0; i < count; ++i) {
    if (!waitReady()) return;
    const float g = scale.get_units(5);
    values[i] = g;
    sum += g;
    if (g < minVal) minVal = g;
    if (g > maxVal) maxVal = g;

    Serial.print(F("  #"));
    Serial.print(i + 1);
    Serial.print(F(": "));
    Serial.print(g, 1);
    Serial.println(F(" g"));
    delay(80);
  }

  const float mean = sum / count;
  float varSum = 0.0f;
  for (int i = 0; i < count; ++i) {
    const float diff = values[i] - mean;
    varSum += diff * diff;
  }
  const float stdDev = sqrtf(varSum / (count - 1));

  Serial.println(F("--- Summary ---"));
  Serial.print(F("mean_g="));
  Serial.println(mean, 2);
  Serial.print(F("min_g="));
  Serial.print(minVal, 2);
  Serial.print(F("  max_g="));
  Serial.println(maxVal, 2);
  Serial.print(F("std_g="));
  Serial.print(stdDev, 2);
  Serial.print(F("  3*std_g="));
  Serial.println(3.0f * stdDev, 2);
}

void handleLine(char *cmd) {
  while (*cmd == ' ' || *cmd == '\t') ++cmd;
  if (*cmd == '\0') return;

  if (cmd[0] == 't' || cmd[0] == 'T') {
    cmdTare();
  } else if (cmd[0] == 'c' || cmd[0] == 'C') {
    const float grams = static_cast<float>(atof(cmd + 1));
    cmdCalibrate(grams);
  } else if (cmd[0] == 'r' || cmd[0] == 'R') {
    cmdReadOnce();
  } else if (cmd[0] == 's' || cmd[0] == 'S') {
    int count = atoi(cmd + 1);
    if (count <= 0) count = 20;
    cmdRepeatStats(count);
  } else {
    printHelp();
  }
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  scale.begin(PIN_HX_DT, PIN_HX_SCK);
  delay(200);
  printHelp();
}

void loop() {
  while (Serial.available() > 0) {
    const char ch = static_cast<char>(Serial.read());
    if (ch == '\r') continue;
    if (ch == '\n') {
      lineBuf[lineLen] = '\0';
      handleLine(lineBuf);
      lineLen = 0;
    } else if (lineLen + 1 < LINE_BUF_SIZE) {
      lineBuf[lineLen++] = ch;
    }
  }
}
