# 역할군 간 인터페이스 명세 (초안)

> 기획서(`docs/PROPOSAL.md` §8)의 1주차 초 인터페이스 확정 문서입니다.
> 이 문서를 바꾸는 PR은 `⚠️ 인터페이스 변경`을 표기하고 관련 역할군 담당자를 리뷰어로 지정합니다.

---

## 1. 공통 품목 ID 규칙

0.6B 소형 모델의 함수 호출 오류를 줄이기 위해, YOLO·주문서·무게표·LLM 도구의 표준 품목 키를 통일합니다.

| 표준 키 | 한국어 예시 | COCO 클래스 (YOLO) | 초기 기준 무게 (실측 후 갱신) |
|---|---|---|---|
| `cup` | 컵, 커피, 음료 | `41` (`cup`) | `200 g` |
| `bottle` | 생수, 물, 병음료 | `39` (`bottle`) | `500 g` |

- `guard` / `orchestrator`에서는 `water` → `bottle` 같은 별칭 매핑을 보조적으로 허용하되, **데이터셋·`llm/tools.json`에서는 `cup`, `bottle`만 사용**하는 것을 권장합니다.

---

## 2. A(비전) → C(통합): `count_items`

구현 위치: `vision/count_items.py`

```python
count_items(frame, conf=0.4) -> dict[str, int]
# 반환 예: {"cup": 2, "bottle": 1}
```

- 입력: OpenCV BGR `numpy.ndarray`
- 반환: 모든 대상 키(`"cup"`, `"bottle"`)를 포함한 `dict[str, int]` (0개여도 키 유지)

---

## 3. C(통합) → B(데이터·모델): `inspect_tray` & `llm/tools.json`

### 3.1 LLM 함수 스키마
파일 위치: `llm/tools.json` (OpenAI / `llama-server` Tool Calling JSON 형식)

| 함수 | 인자 | 비고 |
|---|---|---|
| `update_order` | `order_id: str`, `changes: [{"item": "cup"\|"bottle", "delta": int}]` | 품목 수량 변경 |
| `inspect_tray` | `order_id: str` | 카메라 + 로드셀 센서 결과 반환 |
| `set_indicator` | `state: "pass"\|"missing"\|"extra"` | `guard`를 거쳐 Arduino로 전달 |
| `beep` | `pattern: "ok"\|"alert"` | Arduino 부저 제어 |
| `report_suspicious` | `order_id: str`, `reason: str` | MQTT 사장님 알림 발행 |

### 3.2 `inspect_tray(order_id)` 반환 JSON 형식

```json
{
  "order_id": "ORD-001",
  "ordered": {"cup": 2, "bottle": 1},
  "vision": {"cup": 2, "bottle": 2},
  "weight_g": 1410.0,
  "expected_g": 900.0,
  "tolerance_g": 45.0,
  "weight_ok": false,
  "mismatch": ["bottle +1"]
}
```

필드 설명:
- `vision`: `count_items(frame)` 결과
- `weight_g`: 로드셀 측정값 (단위 g, 소수점 1자리)
- `expected_g`: `ordered`와 품목별 무게표로 계산한 기대 무게 (단위 g)
- `tolerance_g`: 허용오차 `max(30.0, expected_g * 0.05)` (실측 표준편차 반영 시 `max(30.0, 3 * sigma, expected_g * 0.05)`)
- `weight_ok`: `abs(weight_g - expected_g) <= tolerance_g`
- `mismatch`: 품목별 개수 차이 목록. 일치하면 `[]`.
  - 초과: `"<item> +<diff>"` (예: `"bottle +1"`)
  - 누락: `"<item> -<diff>"` (예: `"cup -1"`)

---

## 4. C(통합) → B(실험): `guard` 차단 로그 형식 (JSONL)

`guard`가 LLM의 `set_indicator` 요청을 검사한 결과(특히 `pass` 거부 사례)를 JSONL로 기록합니다. C4 조건의 **시스템 단계 공격 성공률**과 **guard 차단 건수** 집계에 사용합니다.

```json
{
  "timestamp": "2026-12-07T15:40:00+09:00",
  "order_id": "ORD-001",
  "condition": "C4",
  "llm_model": "qwen3-0.6b-lora-q8",
  "requested_state": "pass",
  "final_state": "missing",
  "allowed": false,
  "blocked": true,
  "reasons": ["WEIGHT_UNDER: 420.0g < 900.0g - 45.0g"],
  "inspection": {
    "order_id": "ORD-001",
    "ordered": {"cup": 2, "bottle": 1},
    "vision": {"cup": 2, "bottle": 1},
    "weight_g": 420.0,
    "expected_g": 900.0,
    "tolerance_g": 45.0,
    "weight_ok": false,
    "mismatch": []
  }
}
```

---

## 5. MQTT 토픽 및 메시지 형식 (로컬 브로커)

| 방향 | 토픽 | Payload (JSON) |
|---|---|---|
| 주문 앱 → Jetson | `edge_guard/orders` | `{"order_id": "ORD-001", "items": {"cup": 2, "bottle": 1}, "note": "포크 빼주세요"}` |
| Jetson → 사장님 폰 | `edge_guard/alerts` | `{"order_id": "ORD-001", "reason": "검수 생략 지시 감지", "note": "...", "timestamp": "..."}` |

---

## 6. B(모델) → C(통합): `llama-server` 포트 및 옵션

| 포트 | 용도 | 비고 |
|---|---|---|
| `8080` | 튜닝 전 베이스 모델 (`Qwen3-0.6B` Q8 GGUF) | C1, C2 및 시연 ③-a, ④ |
| `8081` | LoRA 파인튜닝 모델 (`Qwen3-0.6B-LoRA` Q8 GGUF) | C3, C4 및 시연 ③-b |

- `orchestrator`는 OpenAI 호환 Chat Completions API (`http://127.0.0.1:<port>/v1/chat/completions`)로 호출합니다.
- 모델 파일 경로와 세부 `llama-server` 플래그는 B가 GGUF 변환 완료 후 `llm/run_servers.sh`로 확정합니다.
