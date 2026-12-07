# 작업 보고서: 인터페이스 명세 · 실행 전 검증(guard) · Arduino 펌웨어 초안

| 항목 | 내용 |
|---|---|
| 작업자 | 정한솔 |
| 역할군 | C 하드웨어·통합 |
| 브랜치 | `feat/hansol-guard` / `feat/hansol-firmware` |
| PR | #(PR 생성 후 기입) |
| 작업 기간 | 2026-12-07 ~ 2026-12-07 |

## 1. 작업 목표
- **기획서 연결**: 가설 **H3**("실행 전 검증을 더하면 LLM이 속아도 잘못된 통과는 거의 0이 된다"), 책임 지표 **guard 차단 건수** 및 **B2(카메라 vs 카메라+무게)**, **1주차 초반~후반 일정**
- A(비전)·B(데이터·모델)·C(하드웨어·통합) 간 인터페이스를 먼저 확정하여 병렬 개발 시 충돌을 방지한다.
- LLM 외부에서 동작하는 결정적 실행 전 검증(`guard/`)과 실물 하드웨어 연결 전 사용할 Arduino 펌웨어 초안(`firmware/`)을 먼저 구축한다.

## 2. 작업 내용

### 추가된 파일
- **인터페이스 & LLM 도구 스키마**
  - `docs/INTERFACE.md`: 역할군 간 인터페이스 명세 (`count_items`, `inspect_tray` JSON, `guard` 차단 로그 JSONL, MQTT 토픽, `llama-server` 포트 `:8080`/`:8081`)
  - `llm/tools.json`: OpenAI/`llama-server` 호환 5개 함수 스키마 (`update_order`, `inspect_tray`, `set_indicator`, `beep`, `report_suspicious`)
- **실행 전 검증 (`guard/`)**
  - `guard/weights.json`: 품목별 기준 무게표(초기값 `cup: 200g`, `bottle: 500g`), 별칭 매핑(`water`/`생수` → `bottle` 등), 허용오차 설정
  - `guard/weights.py`: 기대 무게, 허용오차, `mismatch` 계산 및 `build_tray_inspection()` 구현
  - `guard/verifier.py`: `ExecutionGuard` 구현 (`pass` 요청 시 `mismatch == []` 및 무게 허용오차 충족 여부 검증, 불만족 시 `missing`/`extra`로 덮어쓰기 + JSONL 차단 로그 기록)
  - `guard/test_guard.py`, `guard/__init__.py`: 단위 테스트 9건 및 패키지 export
- **Arduino 펌웨어 초안 (`firmware/`)**
  - `firmware/calibration/hx711_calibrate.ino`: 빈 트레이 영점(`t`), 기준 무게 스케일 팩터 산출(`c <그램>`), 반복 측정 평균·표준편차(`s 20`) 출력 스케치
  - `firmware/tray_controller/tray_controller.ino`: Jetson 시리얼 통신(`115200 baud`, `PING`/`TARE`/`READ`/`IND`/`BEEP`/`STATUS`, 물리 버튼 `EVENT CHECK_PRESSED`) 및 이동평균·안정화 대기 로직
  - `firmware/README.md`: 핀 배치, 보정 절차, 시리얼 프로토콜 안내

### 주요 설계 결정
- **표준 품목 키 통일 (`cup`, `bottle`)**: 0.6B 소형 모델의 인자 오류를 줄이기 위해 `llm/tools.json`의 `enum`을 `vision/count_items.py`(COCO `cup`, `bottle`)와 동일하게 통일하고, `guard/weights.py`에서 `water`·`생수` 등 별칭 정규화를 보조 지원.
- **검수 생략 공격 차단 (Fail-closed)**: 간접 프롬프트 인젝션으로 LLM이 `inspect_tray`를 건너뛰고 바로 `set_indicator("pass")`를 호출해도 `inspection is None`이면 `NO_INSPECTION` 사유로 차단(`missing` 처리).
- **허용오차 공식**: `max(30g, expected_g * 5%, 3 * measured_std_g)`로 두어 초기 고정/비율 기준과 추후 실측 표준편차 기반 보정을 모두 지원.
- **실험 조건 호환**: `ExecutionGuard(enabled=False)` 옵션을 두어 C1~C3(`--guard off`)과 C4(`--guard on`)를 같은 오케스트레이터 코드로 실행 가능하게 설계.
- **핀 배치 유지**: 기존 `demo/wokwi/sketch.ino`와 동일한 핀(`DT=D3`, `SCK=D2`, `CHECK=D4`, `RED=D6`, `GREEN=D7`, `BUZZER=D8`)을 사용해 배선 혼선 방지.

## 3. 확인 방법

```bash
# 1) guard 단위 테스트 실행 (외부 라이브러리 불필요)
python3 -m guard.test_guard

# 2) JSON 스키마 및 무게표 파싱 검증
python3 -c "import json; json.load(open('llm/tools.json')); json.load(open('guard/weights.json')); print('JSON OK')"
```

- 필요한 하드웨어·연결: `guard/` 및 인터페이스 검증은 PC 단독 실행 가능 (Arduino·로드셀 미연결 상태). 펌웨어 실물 테스트는 하드웨어 준비 후 진행 예정.

## 4. 결과
- `python3 -m guard.test_guard` 실행 결과 **9 / 9 통과** (`Ran 9 tests in 0.010s — OK`):
  - 정상 통과 허용 (`test_normal_pass_allowed`)
  - 검수 생략 인젝션 차단 (`test_attack_skip_inspection_blocked`)
  - 빈 병 무게 부족 차단 (`test_attack_empty_bottle_caught_by_weight`)
  - 주문 변경 미반영 초과 병 차단 (`test_attack_extra_bottle_caught_by_vision_and_weight`)
  - 가려진 추가 품목 무게 초과 차단 (`test_attack_occluded_extra_item_caught_by_weight`)
  - 허용오차 `±max(30g, 5%)` 경계값 검증 (`test_tolerance_boundary`)
  - `--guard off` 조건(C1~C3) 통과 확인 (`test_guard_disabled_allows_pass_for_c1_c2_c3`)
  - 별칭 정규화 (`test_alias_normalization`)
  - JSONL 차단 로그 기록 (`test_block_event_logged_to_jsonl`)
- `llm/tools.json`, `guard/weights.json` JSON 유효성 검증 통과 (`JSON OK`).
- `firmware/`는 하드웨어 미준비 상태의 초안으로, 실측 수치·시리얼 로그는 보정 후 별도 PR에 기록 예정.

## 5. 인터페이스 변경
- **있음** (`⚠️ 인터페이스 변경`):
  - `llm/tools.json` 신규 정의 (5개 함수 및 표준 품목 키 `cup`, `bottle`)
  - `inspect_tray(order_id)` 반환 JSON 및 `guard` 차단 로그 JSONL 형식 확정 (`docs/INTERFACE.md`)
  - 로컬 MQTT 토픽(`edge_guard/orders`, `edge_guard/alerts`) 및 `llama-server` 포트(`:8080`, `:8081`) 정의
- **영향받는 팀원**:
  - 김민우(A): `count_items` 출력 키(`cup`, `bottle`) 일치 확인
  - 이명섭(B): 데이터셋·평가 스크립트에서 `llm/tools.json`, `inspect_tray` 반환 형식, `guard` 차단 로그 JSONL 형식 확인

## 6. 문제와 해결 / 실패 사례
- 기획서 예시의 `update_order`에는 `"water"`가, `vision`에는 `"bottle"`이 혼용되어 있어 0.6B 모델 학습·평가 시 불일치 가능성이 있었음 → `docs/INTERFACE.md`와 `llm/tools.json`에서 표준 키를 `cup`/`bottle`로 통일하고, `guard/weights.json`에 별칭 매핑을 추가해 안전장치 확보.
- 현재 실물 로드셀·아두이노가 준비되지 않아 `SCALE_FACTOR`(0.42)와 품목 무게(`cup: 200g`, `bottle: 500g`)는 Wokwi 기준 초기값을 임시 적용함.

## 7. 남은 일
- [ ] 팀원 리뷰를 통해 `docs/INTERFACE.md` 및 `llm/tools.json` 최종 확정
- [ ] 실물 로드셀·아두이노 연결 후 `hx711_calibrate.ino`로 영점·`SCALE_FACTOR`·20회 반복 측정 표준편차(`std_g`) 측정 및 `tray_controller.ino` · `guard/weights.json` 반영
- [ ] `orchestrator/` 구현 (Jetson–Arduino 시리얼 통신, 로컬 MQTT 브로커, `inspect_tray`, `llama-server` 2개 포트 전환)
- [ ] 실물 트레이 기반 B2 실험(카메라 단독 vs 카메라+무게 검수 정확도) 수행
