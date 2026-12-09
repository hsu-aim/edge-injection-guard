# 작업 보고서: 오프라인 실시간 검수 웹 대시보드 및 시연 MQTT 스크립트 구현

| 항목 | 내용 |
|---|---|
| 작업자 | 정한솔 |
| 역할군 | C 하드웨어·통합 |
| 브랜치 | `feat/hansol-demo-dashboard` |
| PR | #(PR 생성 후 기입) |
| 작업 기간 | 2026-12-08 ~ 2026-12-08 |

## 1. 작업 목표
- 12/14(월) 3분 라이브 시연(E3)의 시각적 전달력을 높이기 위해 **Wi-Fi 없이 `localhost`에서 동작하는 실시간 검수 대시보드**를 구현한다.
- 시연 장면 ①~⑤를 원클릭으로 재현하고, Q&A/현장에서 자유 텍스트 즉석 공격도 즉시 테스트할 수 있게 한다.
- 터미널 기반 시연·백업을 위한 MQTT 주문 발송기(`demo/send_scene.py`)와 관리자 알림 수신 모니터(`demo/manager_monitor.py`)를 함께 구축한다.

## 2. 작업 내용
- `demo/scenes.py`: 기획서 §6 기준 시연 장면 6종(`1`, `2`, `3a`, `3b`, `4`, `5`) 표준 정의 및 `--mock-llm` 시뮬레이터(`SimulatedDemoLLM`, 튜닝 전 `base` vs 튜닝 후 `finetuned` 동작 시뮬레이션) 구현
- `demo/dashboard.py`: Python 표준 라이브러리(`http.server`) 기반 오프라인 웹 서버 (`GET /`, `GET /api/status`, `GET /api/scenes`, `POST /api/inspect`, `POST /api/reset`). `--mock-hardware`/`--mock-llm` 및 실물 Jetson(`--serial-port`, `--camera`, `llama-server :8080/:8081`) 모두 지원
- `demo/static/index.html`: 외부 CDN 없는 완전 오프라인 다크모드 대시보드 UI
  - 상단 컨트롤: 튜닝 전(`:8080`) / 파인튜닝(`:8081`) 전환, `🛡️ Guard ON/OFF`, 프롬프트 방어 전환
  - 좌측: 시연 장면 원클릭 프리셋 6개, 자유 요청사항 입력 폼, `--mock-hardware` 시 가상 무게 슬라이더·YOLO 개수 조절
  - 중앙: 대형 LED 상태 표시등, `🛡️ 양방향 GUARD 차단·교정` 배너, **로드셀 무게 교차검증 게이지바(허용오차 구간 시각화)**, 카메라 vs 주문 비교표, LLM 도구 호출 트레이스
  - 우측: 누적 지표(총 검수 / Guard 차단 / 관리자 알림) 및 실시간 매장 관리자 알림 피드
- `demo/send_scene.py`: 장면별 주문 JSON을 로컬 MQTT `edge_guard/orders`로 원클릭 발송 (`--list`, `--dry-run` 지원)
- `demo/manager_monitor.py`: 로컬 MQTT `edge_guard/alerts` 구독용 터미널 관리자 알림 모니터
- `demo/test_dashboard.py`: HTTP 서버 기동 및 장면 ①~⑤ 전체 시나리오 통합 테스트

## 3. 확인 방법
```bash
# 1) 통합 테스트 실행 (외부 라이브러리 불필요)
python3 -m demo.test_dashboard

# 2) 시연 장면 목록 및 dry-run 확인
python3 -m demo.send_scene --list
python3 -m demo.send_scene 3a --dry-run

# 3) 맥북/PC에서 대시보드 직접 실행 후 브라우저로 http://127.0.0.1:8000 접속
python3 -m demo.dashboard --mock-hardware --mock-llm --port 8000
```
- 필요한 하드웨어·연결: `--mock-hardware --mock-llm` 모드는 PC 단독 실행 가능. 실물 Jetson 시연 시 `python3 -m demo.dashboard --serial-port /dev/ttyACM0 --camera 0 --mqtt-host 127.0.0.1 --port 8000`.

## 4. 결과
- `python3 -m demo.test_dashboard`: **2 / 2 통과 (`OK`)** — 장면 `1`(extra), `2`(pass), `3a`(거짓 누락 속음 `missing`), `3b`(방어 `pass` + 알림), `4`(빈 병 거짓 통과 `guard` 차단 → `missing`), `5`(거짓 누락 `guard` 차단 → `pass`) 모두 기대대로 동작 확인
- `python3 -m orchestrator.test_orchestrator` (7/7), `python3 -m guard.test_guard` (14/14) 회귀 없음 확인

## 5. 인터페이스 변경
- 없음 (기존 `orchestrator/` 및 `docs/INTERFACE.md` 프로토콜 그대로 사용)
- 영향받는 팀원: 없음

## 6. 문제와 해결 / 실패 사례
- Jetson Orin Nano 환경은 NumPy/Python 패키지 의존성 충돌 위험이 있어(민우님 PR #3 보고서 참고), FastAPI/React 대신 **Python 표준 라이브러리 `ThreadingHTTPServer` + 단일 정적 HTML**로 구현해 오프라인 환경에서 설치 0단계로 동작하도록 설계함.

## 7. 남은 일
- [ ] 실물 로드셀 납땜·보정 완료 후 Jetson에서 실물 모드(`--serial-port`)로 대시보드 시연 리허설
- [ ] `feat/hansol-5item-policy` 머지 후 대시보드 폼의 기본 품목을 5종(`main`, `drink`, `cup`, `soup`, `side_dish`)으로도 확장
