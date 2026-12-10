# 작업 보고서 — 20kg 로드셀(HX711) 실측 보정 및 전체 아두이노 회로 검증

- **작성자**: 정한솔 (`hansol980`, C 역할군)
- **작성일**: 2026-12-10
- **브랜치**: `feat/hansol-loadcell-calibration`
- **관련 이슈**: #11 (Phase 1 — 로드셀 보정·무게표 확정 및 펌웨어 실물 검증)

---

## 1. 작업 내용

실물 20kg 막대형 로드셀 + HX711 + 3D 프린팅 상/하부 거치대 + 빨강/초록 LED(`D6`/`D7`, 220 Ω) + 피에조 부저(`D8`) 전체 회로를 Arduino Uno에 배선하고, `hx711_calibrate.ino`로 영점·스케일 팩터·반복 정밀도를 실측해 본 펌웨어와 가드 설정에 반영했습니다.

### 변경 파일
| 파일 | 변경 내용 |
| --- | --- |
| `firmware/tray_controller/tray_controller.ino` | 실측 보정값 `SCALE_FACTOR = -103.2522f` 반영 + I2C 1602 LCD(`0x27`/`0x3F` 자동 감지, `LCD <L1>\|<L2>`) 지원 추가 |
| `orchestrator/serial_bridge.py` | `HardwareBridge.set_lcd()` 및 `sanitize_lcd_line()` 추가 (LCD 미지원 펌웨어 하위 호환) |
| `orchestrator/engine.py` | `format_lcd_summary()` 추가 및 `set_indicator` 직후 부족/초과 품목·실측/기대 무게 LCD 자동 출력 |
| `orchestrator/test_orchestrator.py` | LCD 포맷·연동 단위 테스트 추가 (8/8 통과) |
| `guard/weights.json` | 20회 반복 측정 표준편차 `measured_std_g = 0.15` 반영 |
| `firmware/calibration/hx711_calibrate/hx711_calibrate.ino` | Arduino IDE 스케치 규칙에 맞게 폴더명 일치 이동 |
| `firmware/README.md` | 이동된 캘리브레이션 경로 및 I2C 1602 LCD 배선·프로토콜 문서화 |

---

## 2. 실측 보정 및 검증 결과

### ① HX711 스케일 보정 및 20회 반복 측정 (`s 20`, 60 g 기준)
- **`SCALE_FACTOR`**: `-103.2522`
- **`mean_g`**: `60.38 g`
- **`min_g` / `max_g`**: `60.13 g` / `60.73 g`
- **`std_g`**: **`0.15 g`** (`3*std_g = 0.46 g`)

### ② 미지 무게 교차 검증 (`r`)
| 물체 | 실제 무게 | 로드셀 실측 | 오차 |
| --- | ---: | ---: | ---: |
| 지갑 | 48.0 g | 49.2 g | +1.2 g |
| 커피컵 | 530.0 g | 530.3 g | **+0.3 g (0.06%)** |

### ③ 본 펌웨어(`tray_controller.ino`) 실물 동작 검증 (Arduino Uno, `/dev/cu.usbmodem141011`)
- `PING` → `PONG` 확인
- `TARE` → `OK TARE`, 빈 트레이 `READ` → `0.0 g` 안정화 확인
- `IND PASS` (초록 LED 점등), `IND MISSING` (빨강 LED 점등), `IND OFF` (소등) 확인
- `BEEP OK` (알림음 1회), `BEEP ALERT` (경고음 2회) 확인

### ④ 소프트웨어 회귀 테스트 (30/30 통과)
- `guard.test_guard`: 15/15 OK
- `orchestrator.test_orchestrator`: 8/8 OK (LCD 출력 포맷·연동 검증 포함)
- `demo.test_dashboard`: 2/2 OK
- `experiments.test_eval_b2`: 5/5 OK

---

## 3. 남은 작업 (후속 PR 예정)
- [ ] 시연용 쟁반 위 기본 4종 소품(`main`, `cup`, `soup`, `side_dish`) 실측 무게 측정 후 `guard/weights.json` `item_weights_g` 확정
- [ ] 대시보드 기본 세트 프리셋 4종(`drink: 0`) 기준 업데이트
- [ ] Jetson 연결 후 `orchestrator` / `demo.dashboard` 실물 시리얼 연동 및 B2 실험 실측
