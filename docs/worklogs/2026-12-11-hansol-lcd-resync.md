# 2026-12-11 정한솔 — I2C 1602 LCD 깨짐(이상 기호) 자동 복구 펌웨어 수정

## 원인
- I2C 1602 LCD(`HW-61`, PCF8574 + HD44780)는 4-bit 모드로 통신하며, 피에조 부저(`tone`) 스위칭 노이즈·전원 순간 강하·점퍼선 접촉 흔들림으로 I2C 클럭 펄스가 1회만 어긋나도 상위/하위 4-bit 경계(nibble sync)가 깨져 이상한 특수 기호가 표시됨.
- 기존 `tray_controller.ino`는 `setup()`에서만 `lcd->init()`을 1회 호출하고 `BEEP` 직후 재출력이 없어, 한 번 깨지면 Uno를 재부팅하기 전까지 복구되지 않았음.

## 수정 내용 (`firmware/tray_controller/tray_controller.ino`)
- I2C 클럭을 `50 kHz` (`Wire.setClock(50000)`)로 하향하고 `Wire.setWireTimeout(3000, true)`를 재초기화마다 재적용해 점퍼선 노이즈 내성 강화
- `lcdShow()` 호출마다 `lcdResync()` (`lcd->init()` + 50 kHz + `backlight()`)로 HD44780 4-bit 동기 자동 복구
- 마지막 2줄(`lastLcdLine1`, `lastLcdLine2`)을 캐시하고 `beepOk()` / `beepAlert()` 종료 20 ms 후 자동으로 LCD 재출력
- 수동 복구용 `LCD INIT` 시리얼 명령 추가 및 `firmware/README.md` 갱신
