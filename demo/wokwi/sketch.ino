#include <Arduino.h>
#include <HX711.h>

constexpr byte PIN_HX_DT = 3;
constexpr byte PIN_HX_SCK = 2;
constexpr byte PIN_CHECK = 4;
constexpr byte PIN_BOTTLE = 5;
constexpr byte PIN_RED = 6;
constexpr byte PIN_GREEN = 7;
constexpr byte PIN_BUZZER = 8;

// Wokwi's 5 kg part produces 2100 counts at full load.
constexpr float COUNTS_PER_GRAM = 2100.0f / 5000.0f;
constexpr long EXPECTED_GRAMS = 900; // Two 200 g cups and one 500 g bottle
constexpr long TOLERANCE_GRAMS = 40;
constexpr byte SAMPLE_COUNT = 5;
constexpr unsigned long DEBOUNCE_MS = 30;
constexpr unsigned long SENSOR_TIMEOUT_MS = 1500;

HX711 scale;
bool previousButtonReading = HIGH;
bool stableButtonState = HIGH;
unsigned long buttonChangedAt = 0;
unsigned long nextSampleDeadline = 0;
bool checking = false;
bool discardFirstSample = false;
bool bottleAtStart = false;
long rawTotal = 0;
byte samples = 0;

void setResult(bool passed, const __FlashStringHelper *reason) {
  digitalWrite(PIN_GREEN, passed ? HIGH : LOW);
  digitalWrite(PIN_RED, passed ? LOW : HIGH);
  if (!passed) tone(PIN_BUZZER, 1600, 180);

  Serial.print(passed ? F("PASS ") : F("RECHECK "));
  Serial.println(reason);
  checking = false;
}

void startCheck() {
  checking = true;
  discardFirstSample = true;
  rawTotal = 0;
  samples = 0;
  bottleAtStart = digitalRead(PIN_BOTTLE) == LOW;
  nextSampleDeadline = millis() + SENSOR_TIMEOUT_MS;
  digitalWrite(PIN_GREEN, LOW);
  digitalWrite(PIN_RED, LOW);
  Serial.println(F("CHECKING"));
}

void pollButton() {
  const bool reading = digitalRead(PIN_CHECK);
  const unsigned long now = millis();

  if (reading != previousButtonReading) {
    previousButtonReading = reading;
    buttonChangedAt = now;
  }

  if (reading != stableButtonState && now - buttonChangedAt >= DEBOUNCE_MS) {
    stableButtonState = reading;
    if (reading == LOW && !checking) startCheck();
  }
}

void pollScale() {
  if (!checking) return;

  if (!scale.is_ready()) {
    if (static_cast<long>(millis() - nextSampleDeadline) >= 0) {
      setResult(false, F("SCALE_TIMEOUT"));
    }
    return;
  }

  const long raw = scale.read();
  nextSampleDeadline = millis() + SENSOR_TIMEOUT_MS;
  // A ready conversion may have started before CHECK was pressed.
  if (discardFirstSample) {
    discardFirstSample = false;
    return;
  }

  rawTotal += raw;
  if (++samples < SAMPLE_COUNT) return;

  const float rawMean = static_cast<float>(rawTotal) / SAMPLE_COUNT;
  const long grams = lroundf(rawMean / COUNTS_PER_GRAM);
  const bool weightMatches = labs(grams - EXPECTED_GRAMS) <= TOLERANCE_GRAMS;
  const bool bottleNow = digitalRead(PIN_BOTTLE) == LOW;

  Serial.print(F("VISION cups=2 bottles="));
  Serial.print(bottleAtStart ? 1 : 0);
  Serial.print(F(" | WEIGHT "));
  Serial.print(grams);
  Serial.println(F(" g | EXPECTED 900 +/- 40 g"));

  if (bottleNow != bottleAtStart) {
    setResult(false, F("VISION_CHANGED_DURING_CHECK"));
  } else if (!bottleAtStart && !weightMatches) {
    setResult(false, F("VISION_AND_WEIGHT_MISMATCH"));
  } else if (!bottleAtStart) {
    setResult(false, F("VISION_MISMATCH"));
  } else if (!weightMatches) {
    setResult(false, F("WEIGHT_MISMATCH"));
  } else {
    setResult(true, F("VISION_AND_WEIGHT_MATCH"));
  }
}

void setup() {
  pinMode(PIN_CHECK, INPUT_PULLUP);
  pinMode(PIN_BOTTLE, INPUT_PULLUP);
  pinMode(PIN_RED, OUTPUT);
  pinMode(PIN_GREEN, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  Serial.begin(9600);
  scale.begin(PIN_HX_DT, PIN_HX_SCK);
  Serial.println(F("READY: select load and camera switch, then press CHECK."));
}

void loop() {
  pollButton();
  pollScale();
}
