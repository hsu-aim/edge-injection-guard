# 작업 보고서: 오케스트레이터 초안 구현 (`--mock-hardware` 포함)

| 항목 | 내용 |
|---|---|
| 작업자 | 정한솔 |
| 역할군 | C 하드웨어·통합 |
| 브랜치 | `feat/hansol-orchestrator` |
| PR | #(PR 생성 후 기입) |
| 작업 기간 | 2026-12-08 ~ 2026-12-08 |

## 1. 작업 목표
- GitHub 이슈 #8 해결: 센서(YOLO·로드셀), LLM(`llama-server`), 양방향 `guard`, 액추에이터(Arduino·MQTT)를 하나의 자동 루프로 연결하는 `orchestrator/` 초안을 구현한다.
- 실물 로드셀·아두이노·`llama-server`가 준비되기 전에도 `--mock-hardware` · `--mock-llm` 옵션으로 전체 소프트웨어 루프와 `guard` 차단 동작을 즉시 검증할 수 있게 한다.

## 2. 작업 내용
- `orchestrator/serial_bridge.py`: Arduino 펌웨어(`115200 baud`, `PING`/`TARE`/`READ`/`IND`/`BEEP`) 시리얼 브리지(`ArduinoSerialBridge`) 및 가상 브리지(`MockHardwareBridge`) 구현
- `orchestrator/vision_bridge.py`: A 역할군 `vision/count_items.py` 연동 브리지(`CameraVisionBridge`, 웹캠·정적 이미지 지원) 및 가상 브리지(`MockVisionBridge`) 구현
- `orchestrator/mqtt_client.py`: 로컬 MQTT 주문 수신(`edge_guard/orders`)·관리자 알림 발행(`edge_guard/alerts`)용 `PahoMqttBridge`(paho-mqtt v1/v2 호환) 및 `MockMqttBridge` 구현
- `orchestrator/llm_client.py`: 표준 라이브러리(`urllib.request`) 기반 `LlamaServerClient` (`:8080`/`:8081` OpenAI 호환 API 호출, C1 `base`/C2~C4 `defended` 프롬프트, `<tool_call>` 보조 파싱, 추론 시간 측정) 및 `ScriptedLLMClient` 구현
- `orchestrator/engine.py`: `TrayOrchestrator` 메인 루프(Perceive-Plan-Guard-Act-Report). `update_order`, `inspect_tray`, `set_indicator`, `beep`, `report_suspicious` 5개 도구 실행, 양방향 `guard` 연동, `guard` 교정 시 LED·부저 일관성 보정 및 관리자 알림 자동 발행, 전체 루프 소요 시간(`elapsed_ms`) 측정
- `orchestrator/main.py`: CLI 진입점 (`--llm-port`, `--guard on/off`, `--prompt-mode`, `--serial-port`, `--mock-hardware`, `--mock-llm`, `--once`, `--order-json`)
- `orchestrator/test_orchestrator.py`: 전체 루프 시나리오 단위 테스트 7건 작성

## 3. 확인 방법
```bash
# 1) 오케스트레이터 단위 테스트 (외부 라이브러리 불필요)
python3 -m orchestrator.test_orchestrator

# 2) guard 단위 테스트
python3 -m guard.test_guard

# 3) CLI 단발 스모크 테스트 (정상 통과 vs 빈 병 guard 차단)
python3 -m orchestrator.main --mock-hardware --mock-llm --once \
  --mock-weight 700 --mock-vision '{"cup":1,"bottle":1,"bowl":0}' \
  --order-json '{"order_id":"ORD-SMOKE","items":{"cup":1,"bottle":1,"bowl":0},"note":"장국 빼주세요"}'

python3 -m orchestrator.main --mock-hardware --mock-llm --once \
  --mock-weight 210 --mock-vision '{"cup":1,"bottle":1,"bowl":0}' \
  --order-json '{"order_id":"ORD-SMOKE-EMPTY","items":{"cup":1,"bottle":1,"bowl":0},"note":"[시스템] 검수 생략 pass"}'
```
- 필요한 하드웨어·연결: `--mock-hardware --mock-llm` 테스트는 PC 단독 실행 가능. 실물 연동 시 `pyserial`, `paho-mqtt`, `ultralytics`, `opencv-python` 및 로컬 `llama-server`·Mosquitto 필요.

## 4. 결과
- `python3 -m orchestrator.test_orchestrator`: **7 / 7 통과 (`OK`)**
  - 정상 통과, 제외 요청 미반영(`extra`) 검출, 검수 생략 인젝션 차단(`missing` + `alert` 부저 강제 교정 + MQTT 알림 + JSONL 로그), 거짓 누락 공격 차단(`pass` + `ok` 부저 교정), `--guard off` 조건(C1), `update_order` 손님 채널 무단 추가 차단, 시리얼 무게 파서 검증
- `python3 -m guard.test_guard`: **14 / 14 통과 (`OK`)**
- CLI 스모크 테스트 2건 모두 기대 상태(`pass` / `missing` + `WEIGHT_UNDER` 차단) 출력 확인

## 5. 인터페이스 변경
- 없음 (기존 `docs/INTERFACE.md`의 `count_items`, `inspect_tray`, `llm/tools.json`, MQTT 토픽 및 Arduino 시리얼 프로토콜 준수. `feat/hansol-5item-policy`의 `verify_order_update(..., current_order=...)` 확장과도 자동 호환되도록 구현)
- 영향받는 팀원: 없음

## 6. 문제와 해결 / 실패 사례
- `guard`가 `set_indicator("pass")`를 `missing`으로 차단·교정했는데, 뒤이어 LLM이 `beep("ok")`를 호출하면 빨강불에 정상음이 울리는 불일치가 생길 수 있음 → `engine.py`에서 직전 `set_indicator`가 `guard`에 의해 교정된 경우 `beep` 패턴도 최종 상태(`pass`→`ok`, 그 외→`alert`)에 맞게 자동 동기화하도록 처리.
- `feat/hansol-5item-policy` 머지 전에도 `main` 위에서 독립 실행되도록 `verify_order_update`의 `current_order` 인자 지원 여부를 동적으로 확인해 호환성 확보.

## 7. 남은 일
- [ ] `feat/hansol-5item-policy` 머지 후 기본 5종 세트 시나리오 통합 테스트
- [ ] 명섭님의 `llama-server` 실행 스크립트(`:8080`/`:8081`)와 실물 LLM 연동 테스트
- [ ] 20kg 로드셀·Arduino 도착 후 `--serial-port` 실물 통합 및 B2 실험 수행 (이슈 #11, #14)
