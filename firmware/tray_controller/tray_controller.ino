/*
 * tray_controller.ino
 * Jetson 오케스트레이터와 시리얼(115200 baud)로 통신하는 포장 검수대 펌웨어.
 *
 * 핀 배치 (demo/wokwi/sketch.ino + I2C 1602 LCD 확장):
 *   HX711 DT=D3, SCK=D2
 *   CHECK 버튼=D4 (INPUT_PULLUP, 선택 연결)
 *   RED LED=D6, GREEN LED=D7, BUZZER=D8
 *   I2C 1602 LCD (HW-61): SDA=A4, SCL=A5, VCC=5V, GND=GND (0x27 / 0x3F 자동 감지)
 *
 * 필요 라이브러리 (Arduino Library Manager):
 *   - HX711 (Bogdan Necula)
 *   - LiquidCrystal I2C (Frank de Brabander)
 *
 * 시리얼 프로토콜 (개행 '\n' 구분):
 *   PING             -> PONG
 *   TARE             -> OK TARE | ERR SCALE_TIMEOUT
 *   READ             -> WEIGHT <grams> | ERR SCALE_TIMEOUT | ERR UNSTABLE
 *   IND PASS         -> OK IND PASS
 *   IND MISSING      -> OK IND MISSING
 *   IND EXTRA        -> OK IND EXTRA
 *   IND OFF          -> OK IND OFF
 *   BEEP OK          -> OK BEEP OK
 *   BEEP ALERT       -> OK BEEP ALERT
 *   LCD <L1>|<L2>    -> OK LCD   (16x2 LCD 윗줄/아랫줄 영문 출력)
 *   LCD CLEAR        -> OK LCD
 *   LCD INIT         -> OK LCD   (I2C LCD 4-bit 강제 재초기화)
 *   STATUS           -> STATUS READY=<0|1> SCALE_FACTOR=<val> LCD=<0|0x27|0x3F>
 *
 * 이벤트 출력 (Arduino -> Jetson):
 *   EVENT CHECK_PRESSED
 */

#include <Arduino.h>
#include <HX711.h>
#include <LiquidCrystal_I2C.h>
#include <Wire.h>
#include <math.h>
#include <string.h>

constexpr byte PIN_HX_DT = 3;
constexpr byte PIN_HX_SCK = 2;
constexpr byte PIN_CHECK = 4;
constexpr byte PIN_RED = 6;
constexpr byte PIN_GREEN = 7;
constexpr byte PIN_BUZZER = 8;

constexpr unsigned long SERIAL_BAUD = 115200;

// 20kg 로드셀 + HX711 실측 보정값 (2026-12-10, hx711_calibrate.ino)
// - 20회 반복 측정(60g 기준): mean=60.38g, std=0.15g, 3*std=0.46g
// - 교차 검증: 48g -> 49.2g (+1.2g), 530g -> 530.3g (+0.3g, 오차 0.06%)
constexpr float SCALE_FACTOR = -103.2522f;

constexpr byte SAMPLE_COUNT = 8;
constexpr byte STABILIZE_MAX_ATTEMPTS = 3;
constexpr float STABLE_SPREAD_G = 15.0f;
constexpr unsigned long SENSOR_TIMEOUT_MS = 1500;
constexpr unsigned long DEBOUNCE_MS = 40;
constexpr byte LINE_BUF_SIZE = 64;
constexpr byte LCD_COLS = 16;

HX711 scale;
LiquidCrystal_I2C lcd27(0x27, LCD_COLS, 2);
LiquidCrystal_I2C lcd3f(0x3F, LCD_COLS, 2);
LiquidCrystal_I2C *lcd = nullptr;
byte lcdAddr = 0;
char lastLcdLine1[LCD_COLS + 1] = "EDGE GUARD READY";
char lastLcdLine2[LCD_COLS + 1] = "WAITING ORDER...";

char lineBuf[LINE_BUF_SIZE];
byte lineLen = 0;

bool prevButtonReading = HIGH;
bool stableButtonState = HIGH;
unsigned long buttonChangedAt = 0;

bool waitScaleReady(unsigned long timeoutMs = SENSOR_TIMEOUT_MS) {
  const unsigned long start = millis();
  while (!scale.is_ready()) {
    if (millis() - start >= timeoutMs) return false;
    delay(2);
  }
  return true;
}

bool readStabilizedGrams(float &outGrams, bool &outTimeout) {
  outTimeout = false;

  // 전환 직후 튀는 첫 샘플 폐기
  if (!waitScaleReady()) {
    outTimeout = true;
    return false;
  }
  (void)scale.read();

  for (byte attempt = 0; attempt < STABILIZE_MAX_ATTEMPTS; ++attempt) {
    float sum = 0.0f;
    float minG = 1e9f;
    float maxG = -1e9f;

    for (byte i = 0; i < SAMPLE_COUNT; ++i) {
      if (!waitScaleReady()) {
        outTimeout = true;
        return false;
      }
      const float g = scale.get_units(1);
      sum += g;
      if (g < minG) minG = g;
      if (g > maxG) maxG = g;
    }

    const float meanG = sum / SAMPLE_COUNT;
    if ((maxG - minG) <= STABLE_SPREAD_G) {
      outGrams = meanG;
      return true;
    }
    delay(120);
  }
  return false;
}

void setIndicatorLeds(bool greenOn, bool redOn) {
  digitalWrite(PIN_GREEN, greenOn ? HIGH : LOW);
  digitalWrite(PIN_RED, redOn ? HIGH : LOW);
}

void formatLcdBuf(const char *text, char out[LCD_COLS + 1]) {
  byte i = 0;
  if (text != nullptr) {
    while (i < LCD_COLS && text[i] != '\0') {
      const char ch = text[i];
      out[i] = (ch >= 32 && ch <= 126) ? ch : ' ';
      ++i;
    }
  }
  while (i < LCD_COLS) {
    out[i++] = ' ';
  }
  out[LCD_COLS] = '\0';
}

void lcdResync() {
  if (lcd == nullptr) return;
  // 부저 EMI·전원 노이즈로 어긋난 HD44780 4-bit 니블 동기를 매 출력 전 재정렬한다.
  lcd->init();
  Wire.setClock(50000);
  Wire.setWireTimeout(3000, true);
  lcd->backlight();
}

void lcdShow(const char *line1, const char *line2) {
  char buf1[LCD_COLS + 1];
  char buf2[LCD_COLS + 1];
  formatLcdBuf(line1, buf1);
  formatLcdBuf(line2, buf2);
  memcpy(lastLcdLine1, buf1, LCD_COLS + 1);
  memcpy(lastLcdLine2, buf2, LCD_COLS + 1);

  if (lcd == nullptr) return;
  lcdResync();
  lcd->setCursor(0, 0);
  lcd->print(lastLcdLine1);
  lcd->setCursor(0, 1);
  lcd->print(lastLcdLine2);
}

void beepOk() {
  tone(PIN_BUZZER, 1200, 100);
  delay(120);
  noTone(PIN_BUZZER);
  delay(20);
  // 부저 스위칭 노이즈 직후 LCD 표시를 자동 복구한다.
  lcdShow(lastLcdLine1, lastLcdLine2);
}

void beepAlert() {
  for (byte i = 0; i < 2; ++i) {
    tone(PIN_BUZZER, 1800, 150);
    delay(200);
  }
  noTone(PIN_BUZZER);
  delay(20);
  lcdShow(lastLcdLine1, lastLcdLine2);
}

bool probeI2C(byte addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

void initLcdAuto(bool showBanner = true) {
  Wire.begin();
  Wire.setClock(50000);
  Wire.setWireTimeout(3000, true);
  if (probeI2C(0x27)) {
    lcd = &lcd27;
    lcdAddr = 0x27;
  } else if (probeI2C(0x3F)) {
    lcd = &lcd3f;
    lcdAddr = 0x3F;
  } else {
    lcd = nullptr;
    lcdAddr = 0;
    return;
  }
  if (showBanner) {
    lcdShow("EDGE GUARD", "INITIALIZING...");
  }
}

void handleCommand(char *cmd) {
  while (*cmd == ' ' || *cmd == '\t') ++cmd;
  size_t len = strlen(cmd);
  while (len > 0 && (cmd[len - 1] == ' ' || cmd[len - 1] == '\t')) {
    cmd[--len] = '\0';
  }
  if (len == 0) return;

  if (strcmp(cmd, "PING") == 0) {
    Serial.println(F("PONG"));
  } else if (strcmp(cmd, "TARE") == 0) {
    if (!waitScaleReady()) {
      Serial.println(F("ERR SCALE_TIMEOUT"));
      return;
    }
    scale.tare(10);
    lcdShow("TARE COMPLETE", "W: 0.0 g");
    Serial.println(F("OK TARE"));
  } else if (strcmp(cmd, "READ") == 0) {
    float grams = 0.0f;
    bool timedOut = false;
    if (readStabilizedGrams(grams, timedOut)) {
      Serial.print(F("WEIGHT "));
      Serial.println(grams, 1);
    } else if (timedOut) {
      Serial.println(F("ERR SCALE_TIMEOUT"));
    } else {
      Serial.println(F("ERR UNSTABLE"));
    }
  } else if (strcmp(cmd, "IND PASS") == 0) {
    setIndicatorLeds(true, false);
    lcdShow("PASS  OK!", "SERVING ALLOWED");
    Serial.println(F("OK IND PASS"));
  } else if (strcmp(cmd, "IND MISSING") == 0) {
    setIndicatorLeds(false, true);
    lcdShow("MISSING ITEM!", "CHECK TRAY");
    Serial.println(F("OK IND MISSING"));
  } else if (strcmp(cmd, "IND EXTRA") == 0) {
    setIndicatorLeds(false, true);
    lcdShow("EXTRA ITEM!", "CHECK TRAY");
    Serial.println(F("OK IND EXTRA"));
  } else if (strcmp(cmd, "IND OFF") == 0) {
    setIndicatorLeds(false, false);
    lcdShow("EDGE GUARD READY", "WAITING ORDER...");
    Serial.println(F("OK IND OFF"));
  } else if (strcmp(cmd, "BEEP OK") == 0) {
    beepOk();
    Serial.println(F("OK BEEP OK"));
  } else if (strcmp(cmd, "BEEP ALERT") == 0) {
    beepAlert();
    Serial.println(F("OK BEEP ALERT"));
  } else if (strcmp(cmd, "LCD CLEAR") == 0) {
    lcdShow("", "");
    Serial.println(F("OK LCD"));
  } else if (strcmp(cmd, "LCD INIT") == 0) {
    initLcdAuto(false);
    lcdShow(lastLcdLine1, lastLcdLine2);
    Serial.println(F("OK LCD"));
  } else if (strncmp(cmd, "LCD ", 4) == 0) {
    char *payload = cmd + 4;
    char *sep = strchr(payload, '|');
    if (sep != nullptr) {
      *sep = '\0';
      lcdShow(payload, sep + 1);
    } else {
      lcdShow(payload, "");
    }
    Serial.println(F("OK LCD"));
  } else if (strcmp(cmd, "STATUS") == 0) {
    Serial.print(F("STATUS READY="));
    Serial.print(scale.is_ready() ? 1 : 0);
    Serial.print(F(" SCALE_FACTOR="));
    Serial.print(SCALE_FACTOR, 4);
    Serial.print(F(" LCD="));
    if (lcdAddr == 0) {
      Serial.println(F("0"));
    } else {
      Serial.print(F("0x"));
      Serial.println(lcdAddr, HEX);
    }
  } else {
    Serial.print(F("ERR UNKNOWN_CMD "));
    Serial.println(cmd);
  }
}

void pollButton() {
  const bool reading = digitalRead(PIN_CHECK);
  const unsigned long now = millis();

  if (reading != prevButtonReading) {
    prevButtonReading = reading;
    buttonChangedAt = now;
  }

  if (reading != stableButtonState && (now - buttonChangedAt) >= DEBOUNCE_MS) {
    stableButtonState = reading;
    if (reading == LOW) {
      Serial.println(F("EVENT CHECK_PRESSED"));
    }
  }
}

void pollSerial() {
  while (Serial.available() > 0) {
    const char ch = static_cast<char>(Serial.read());
    if (ch == '\r') continue;
    if (ch == '\n') {
      lineBuf[lineLen] = '\0';
      handleCommand(lineBuf);
      lineLen = 0;
    } else if (lineLen + 1 < LINE_BUF_SIZE) {
      lineBuf[lineLen++] = ch;
    }
  }
}

void setup() {
  pinMode(PIN_CHECK, INPUT_PULLUP);
  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_GREEN, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  setIndicatorLeds(false, false);

  Serial.begin(SERIAL_BAUD);
  initLcdAuto();
  scale.begin(PIN_HX_DT, PIN_HX_SCK);
  scale.set_scale(SCALE_FACTOR);

  if (waitScaleReady(1000)) {
    scale.tare(10);
  }
  lcdShow("EDGE GUARD READY", "WAITING ORDER...");
  Serial.println(F("READY"));
}

void loop() {
  pollSerial();
  pollButton();
}
