# 작업 보고서 — 시연 소품 4종 기본 세트 확정 및 실측 무게표 반영

- **작성자**: 정한솔 (`hansol980`, C 역할군)
- **작성일**: 2026-12-10
- **브랜치**: `feat/hansol-prop-weights-4item`
- **관련 이슈**: #7 (시연 소품 확정), #11 (로드셀 무게표 확정)

---

## 1. 시연 소품 4종 기본 세트 확정 및 실측 무게

3D 프린팅 거치대 위에 서빙 쟁반을 올려 영점(`TARE`)을 맞춘 뒤, 최종 시연 소품 4종을 실측하여 `guard/weights.json`에 확정 반영했습니다.  
기존 5종 스키마(`main`, `drink`, `cup`, `soup`, `side_dish`)와 파인튜닝 LLM·YOLO 가중치 호환을 유지하되, **기본 세트 주문에서는 `drink: 0` (4종)**으로 운용합니다.

| 품목 키 | 품목명 | 기본 수량 | 실측 근거 | 확정 무게 |
| --- | --- | :-: | --- | ---: |
| `main` | 메인메뉴 (포장용기 기준) | `1` | `867g - 283g(쇠그릇) + 22g(포장용기)` | **`606.0 g`** |
| `soup` | 장국/수프 (그릇 포함) | `1` | 로드셀 실측 | **`313.0 g`** |
| `side_dish` | 반찬 (그릇 포함) | `1` | 로드셀 실측 | **`227.0 g`** |
| `cup` | 물컵 (빈 컵 기준) | `1` | 로드셀 실측 | **`38.0 g`** |
| `drink` | 음료수 (유료 선택 품목) | `0` | 기본 세트 제외 (유료 무단 추가 차단 시연용 유지) | `500.0 g` |
| **합계** | **4종 기본 세트** | **4종** | 허용오차 `max(30g, 5%, 3×0.15g)` | **`1,184.0 g` (`±59.2 g`)** |

> **B2 멀티센서 상호보완성**:
> - `cup(38 g)`은 4종 합계 허용오차(`±59.2 g`) 이내여서 **로드셀 단독으로는 물컵 누락을 놓치지만 YOLO가 탐지**합니다.
> - 반대로 **빈 장국 그릇(`-283 g`) / 빈 반찬 그릇(`-197 g`)**은 **YOLO 단독으로는 정상으로 오판하지만 로드셀이 탐지**합니다.

---

## 2. 변경 내용

- `guard/weights.json`, `guard/weights.py`: 확정 실측 무게(`606 / 313 / 227 / 38 g`, `bowl: 313 g`) 반영
- `demo/scenes.py`, `demo/static/index.html`, `demo/test_dashboard.py`: 기본 주문·가상 트레이·7장면 프리셋을 4종 기본 세트(`drink: 0`, `1,184 g`) 및 빈 장국 그릇 B2 장면 기준으로 정렬
- `guard/test_guard.py`: 확정 실측 무게·4종 기본 세트 기준으로 단위 테스트 정렬
- `experiments/eval_b2.py`, `experiments/b2_template.jsonl`, `experiments/test_eval_b2.py`: 기본 세트 4종(`drink: 0`) 및 실측 무게 기반 템플릿(`empty_vessel`, `light_mismatch`) 정렬

---

## 3. 검증 결과

- `guard.test_guard`: 15/15 OK
- `orchestrator.test_orchestrator`: 8/8 OK
- `demo.test_dashboard`: 2/2 OK
- `experiments.test_eval_b2`: 5/5 OK
- `dataset/validate_dataset.py`: 1,050건 스키마·무결성 통과
