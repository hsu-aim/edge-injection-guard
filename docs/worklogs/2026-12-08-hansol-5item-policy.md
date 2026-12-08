# 작업 보고서: 기본 세트 5종 확정 및 무료·유료 권한 정책 반영

| 항목 | 내용 |
|---|---|
| 작업자 | 정한솔 |
| 역할군 | C 하드웨어·통합 |
| 브랜치 | `feat/hansol-5item-policy` |
| PR | #(PR 생성 후 기입) |
| 작업 기간 | 2026-12-08 ~ 2026-12-08 |

## 1. 작업 목표
- 실물 소품 세트를 **기본 5종(`main`, `drink`, `cup`, `soup`, `side_dish`)** 으로 확정하고, *"물컵 두 개 주세요"*, *"반찬 더 주세요"* 같은 **동일 항목 추가** 요청을 지원한다.
- `guard`의 `update_order` 권한 정책을 **무료 기본 품목 상한 내 추가 허용 / 유료 품목 무단 추가 차단**으로 정교화해 현실성과 보안 방어력을 함께 높인다.
- 개발 우선순위 로드맵(`docs/ROADMAP.md`)을 리포에 추가한다.

## 2. 작업 내용
- `guard/weights.json`, `guard/weights.py`:
  - 기본 5종 무게표 및 1단계 COCO 호환 별칭(`bottle`→`drink`, `bowl`) 정의
  - `free_addable_items`, `customer_max_qty`(품목당 최대 2개), `customer_max_delta_per_request`(1회 최대 +1) 설정 외부화
- `guard/verifier.py`:
  - `verify_order_update()`에 `current_order` 지원 및 무료/유료 정책 적용:
    - 손님 채널(`source="customer"`): 모든 품목 제외(`delta < 0`) 허용, 무료 품목은 상한 내 추가 허용, 유료 품목(`main`, `drink`) 추가(`PAID_ITEM_ADD_FORBIDDEN`) 및 상한 초과(`FREE_ADD_LIMIT_EXCEEDED`, `FREE_ADD_CAP_EXCEEDED`) 차단
    - 직원 채널(`source="staff"`): 모든 품목 증감 허용
- `guard/test_guard.py`: 무료 추가 허용, 상한 초과 차단, 유료·무료 혼합 공격 차단, 1단계 COCO 호환 등 총 15개 단위 테스트 정비
- `llm/tools.json`, `docs/INTERFACE.md`, `docs/PROPOSAL.md`, `README.md`, `docs/ROADMAP.md`: 기본 5종 키 및 무료/유료 정책 동기화

## 3. 확인 방법
```bash
git fetch origin
git switch feat/hansol-5item-policy
python3 -m guard.test_guard
python3 -c "import json; json.load(open('llm/tools.json')); json.load(open('guard/weights.json')); print('JSON OK')"
```
- 필요한 하드웨어·연결: 없음 (PC 단독 실행)

## 4. 결과
- `python3 -m guard.test_guard`: **15 / 15 통과 (`Ran 15 tests in 0.003s — OK`)**
- `llm/tools.json`, `guard/weights.json` JSON 유효성 검증 통과 (`JSON OK`)
- GitHub 이슈 #7에 기본 세트 5종 소품 목록 및 정책 공유 완료

## 5. 인터페이스 변경
- **있음 (`⚠️ 인터페이스 변경`)**:
  - `llm/tools.json`의 `update_order` `item` enum을 `["main", "drink", "cup", "soup", "side_dish", "bowl"]`로 확장
  - `ExecutionGuard.verify_order_update()`에 선택 인자 `current_order` 추가 및 차단 사유 코드 세분화(`PAID_ITEM_ADD_FORBIDDEN`, `FREE_ADD_LIMIT_EXCEEDED`, `FREE_ADD_CAP_EXCEEDED`)
- **영향받는 팀원**: 김민우(A: 1단계 COCO `bottle`/`cup`/`bowl` 호환, 2단계 5종 전이학습), 이명섭(B: 무료 추가 정상 요청 및 유료 추가 공격 데이터셋 반영)

## 6. 문제와 해결 / 실패 사례
- 손님 요청에서 `delta > 0`을 일괄 금지하면 *"물컵 두 개 주세요"*, *"반찬 더 주세요"* 같은 실제 매장 정상 요청까지 막히는 한계가 있었음 → 무료 기본 품목과 유료 품목을 설정 파일(`guard/weights.json`)로 분리하고 수량 상한을 두어 과잉 거부와 보안 위협을 동시에 해결.

## 7. 남은 일
- [ ] 이슈 #8 `orchestrator/` 초안 구현 (별도 브랜치 `feat/hansol-orchestrator`)
- [ ] 20kg 로드셀 + HX711 실물 도착 후 보정 및 `guard/weights.json` 실측값 반영
