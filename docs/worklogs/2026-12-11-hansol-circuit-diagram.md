# 2026-12-11 정한솔 — 최종 하드웨어 회로도 이미지 추가

## 작업 내용
- `firmware/tray_controller/tray_controller.ino` 최종 핀 배치 기준으로 고해상도 회로·배선도 이미지(`docs/images/circuit_diagram.png`, 2880×1960 PNG) 생성
  - 20kg 로드셀 4선(`빨→E+`, `검→E-`, `흰→A-`, `초→A+`) ↔ HX711(`DT→D3`, `SCK→D2`, `VCC→5V`, `GND→GND`)
  - I2C 1602 LCD `HW-61`(`SDA→A4`, `SCL→A5`, `VCC→5V`, `GND→GND`, `0x27`/`0x3F` 자동 감지)
  - 빨강 LED(`D6` + 220Ω), 초록 LED(`D7` + 220Ω), 피에조 부저(`D8`), 선택 CHECK 버튼(`D4`), Jetson Orin Nano USB 시리얼(`115200 baud`)
  - 실측 보정값(`SCALE_FACTOR = -103.2522`, `σ = 0.15g`) 및 하단 핀 배치 요약표 포함
- `README.md`, `firmware/README.md`, `docs/FINAL_REPORT.md`에 최종 회로도 이미지 삽입

## 검증
- PNG 시각 검수 완료 (라벨·배선 겹침 없음, 펌웨어 핀 번호 일치 확인)
