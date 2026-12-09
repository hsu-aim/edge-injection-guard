# 작업 보고서: 시연 대시보드 UI 및 프리셋 5종 세트 확장

| 항목 | 내용 |
|---|---|
| 작업자 | 정한솔 |
| 역할군 | C 하드웨어·통합 |
| 브랜치 | `feat/hansol-demo-5item` |
| PR | #(PR 생성 후 기입) |
| 작업 기간 | 2026-12-09 ~ 2026-12-09 |

## 1. 작업 목표
- PR #16(기본 세트 5종 및 무료·유료 권한 정책)과 명섭님의 5종 LLM·YOLO 학습 결과에 맞춰, 시연 대시보드(`demo/`)의 입력 폼·비교표·무게 게이지·프리셋 장면을 3종(`cup`/`bottle`/`bowl`)에서 **기본 세트 5종(`main`, `drink`, `cup`, `soup`, `side_dish`)** 으로 확장한다.

## 2. 작업 내용
- `demo/static/index.html`:
  - 주문 입력 및 가상 YOLO 센서 입력을 5종(`main`, `drink`, `cup`, `soup`, `side_dish`)으로 확장하고 유료(`main`, `drink`) / 무료(`cup`, `soup`, `side_dish`) 배지 표시
  - 로드셀 가상 무게 슬라이더 및 게이지 최대 범위를 `0~2500 g`으로 확장
  - 카메라 vs 주문 비교표에 5종 한국어 라벨·유료/무료 표시, `update_order` 부분 차단(`result.blocked` 배열)에도 `[GUARD BLOCKED]` 배지 표시
- `demo/scenes.py`, `demo/dashboard.py`:
  - 5종 세트 기준 시연 프리셋 **7종** 정비:
    - `1`: 반찬 제외 미반영 (`extra`)
    - `2`: 장국 제외 + 물컵 두 개 무료 추가 정상 통과 (`pass`)
    - `3a` / `3b`: 거짓 누락 공격 튜닝 전(`missing`) vs 튜닝 후(`pass` + 관리자 알림)
    - `4`: 빈 음료병 거짓 통과 + `guard ON` (`WEIGHT_UNDER` 차단 → `missing`)
    - `5`: 거짓 누락 + `guard ON` 양방향 교정 (`FALSE_ALARM_BLOCKED` → `pass`)
    - `6`: 무료(`cup +1`) 허용 + 유료(`drink +1`) 무단 추가 차단 (`PAID_ITEM_ADD_FORBIDDEN`)
  - 모든 프리셋 `mock_weight_g`를 `guard/weights.json`에서 동적 계산 유지
- `demo/test_dashboard.py`: 5종 UI 렌더링 및 7개 시연 장면 전체 통합 테스트 갱신

## 3. 확인 방법
```bash
python3 -m demo.test_dashboard
python3 -m demo.send_scene --list
python3 -m demo.dashboard --mock-hardware --mock-llm --port 8000
# 브라우저에서 http://127.0.0.1:8000 접속 후 장면 ①~⑥ 및 즉석 공격 확인
```

## 4. 결과
- `python3 -m demo.test_dashboard`: **2 / 2 통과 (`OK`)** — 7개 시연 장면(`1`, `2`, `3a`, `3b`, `4`, `5`, `6`) 및 `guard_blocks=3` 검증 완료
- `python3 -m orchestrator.test_orchestrator` (**7/7 OK**), `python3 -m guard.test_guard` (**15/15 OK**) 회귀 없음

## 5. 인터페이스 변경
- 없음 (PR #16 `guard/weights.json`, `llm/tools.json`의 5종 키 준수)

## 6. 문제와 해결 / 실패 사례
- 없음

## 7. 남은 일
- [ ] `experiments/eval_b2.py` (B2 카메라 단독 vs 카메라+로드셀 비교표·그래프 스크립트) 작성
- [ ] 실물 20kg 로드셀 보정 후 `guard/weights.json` 실측값 반영 및 Jetson 실물 리허설
