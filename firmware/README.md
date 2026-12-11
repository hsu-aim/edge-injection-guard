# Arduino 펌웨어 (`firmware/`)

포장 검수대의 로드셀(HX711), 초록/빨강 LED, 피에조 부저를 제어하고 Jetson 오케스트레이터와 시리얼(`115200 baud`)로 통신합니다.

## 폴더 구성

- `calibration/hx711_calibrate/hx711_calibrate.ino`: 빈 트레이 영점, `SCALE_FACTOR` 산출, 20회 반복 측정 표준편차(`std_g`, `3*std_g`) 확인
- `tray_controller/tray_controller.ino`: Jetson 연동용 본 펌웨어

## 핀 배치 및 최종 회로도

![edge-injection-guard 최종 하드웨어 회로도](../docs/images/circuit_diagram.png)

`demo/wokwi/안내서.md` 배선을 기반으로 I2C 1602 LCD(`HW-61`)를 확장했습니다.

| 부품 | Arduino Uno 핀 |
|---|---|
| HX711 `DT` | `D3` |
| HX711 `SCK` | `D2` |
| CHECK 버튼 (선택) | `D4` (`INPUT_PULLUP`) |
| 빨강 LED | `D6` (220 Ω 직렬 저항) |
| 초록 LED | `D7` (220 Ω 직렬 저항) |
| 피에조 부저 | `D8` |
| I2C 1602 LCD (`HW-61`) | `SDA=A4`, `SCL=A5`, `VCC=5V`, `GND=GND` (`0x27`/`0x3F` 자동 감지) |

필요 라이브러리: Arduino Library Manager에서 `HX711` (Bogdan Necula), `LiquidCrystal I2C` (Frank de Brabander) 설치.

## 1단계: 로드셀 보정 절차

1. `calibration/hx711_calibrate/hx711_calibrate.ino`를 Arduino에 업로드하고 시리얼 모니터(`115200`, Newline)를 엽니다.
2. 빈 트레이를 올리고 `t` 입력 → 영점 설정.
3. 무게를 아는 물건(예: 500 g 생수)을 올리고 `c 500` 입력 → 출력된 `SCALE_FACTOR` 기록.
4. `s 20` 입력 → 20회 반복 측정의 `mean_g`, `std_g`, `3*std_g` 기록.
5. `tray_controller/tray_controller.ino`의 `SCALE_FACTOR`와 `guard/weights.json`의 `item_weights_g`, `measured_std_g`를 업데이트합니다.

## 2단계: 본 펌웨어 시리얼 프로토콜 (`115200 baud`, `\n` 구분)

| Jetson → Arduino | Arduino → Jetson | 설명 |
|---|---|---|
| `PING` | `PONG` | 연결 확인 |
| `TARE` | `OK TARE` / `ERR SCALE_TIMEOUT` | 빈 트레이 영점 재설정 |
| `READ` | `WEIGHT <grams>` / `ERR SCALE_TIMEOUT` / `ERR UNSTABLE` | 이동평균 + 안정화 확인 후 무게(g) 반환 |
| `IND PASS` | `OK IND PASS` | 초록 LED ON, 빨강 LED OFF |
| `IND MISSING` | `OK IND MISSING` | 빨강 LED ON, 초록 LED OFF |
| `IND EXTRA` | `OK IND EXTRA` | 빨강 LED ON, 초록 LED OFF |
| `IND OFF` | `OK IND OFF` | LED 모두 OFF |
| `BEEP OK` | `OK BEEP OK` | 정상 알림음 1회 |
| `BEEP ALERT` | `OK BEEP ALERT` | 경고음 2회 |
| `LCD <L1>\|<L2>` | `OK LCD` | I2C 16×2 LCD에 2줄 영문 출력 (매 출력 전 4-bit 자동 재동기화) |
| `LCD CLEAR` | `OK LCD` | LCD 화면 비우기 |
| `LCD INIT` | `OK LCD` | I2C LCD 강제 재감지 및 4-bit 재초기화 |
| `STATUS` | `STATUS READY=<0\|1> SCALE_FACTOR=<val> LCD=<0\|0x27\|0x3F>` | 센서·LCD 연결 상태 확인 |
| *(버튼 눌림)* | `EVENT CHECK_PRESSED` | 물리 CHECK 버튼 입력 알림 |
