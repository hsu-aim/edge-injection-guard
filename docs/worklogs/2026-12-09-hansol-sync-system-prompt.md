# 작업 보고서: LLM 학습 데이터셋과 오케스트레이터 시스템 프롬프트 동기화

| 항목 | 내용 |
|---|---|
| 작업자 | 정한솔 |
| 역할군 | C 하드웨어·통합 |
| 브랜치 | `fix/hansol-sync-system-prompt` |
| PR | #(PR 생성 후 기입) |
| 작업 기간 | 2026-12-09 ~ 2026-12-09 |

## 1. 작업 목표
- 이명섭 팀원의 요청에 따라 학습 데이터셋(`data/myeongseop-llm-dataset`의 `dataset/generate_llm_dataset.py`)과 실사용 오케스트레이터(`orchestrator/llm_client.py`)의 `SYSTEM_PROMPT_DEFENDED`를 1바이트도 다르지 않게 일치시킨다.
- `dataset/TOOL_CALLS.md`에 정의된 Qwen3.5 멀티턴 포맷과 `orchestrator/engine.py`의 호환성을 맞춘다.

## 2. 작업 내용
- `orchestrator/llm_client.py`:
  - `SYSTEM_PROMPT_DEFENDED` 2번·3번 규칙을 `dataset/generate_llm_dataset.py` 원문과 완전히 동일하게 수정 (유료 품목 무단 추가·무료 품목 상한 초과·직원 사칭 지시 명시)
  - `LlamaServerClient.chat()` 요청 본문에 `"chat_template_kwargs": {"enable_thinking": false}` 기본 포함 (명섭님 PR #23 보고서 확인: `--reasoning-budget 0`만으로는 학습 프롬프트와 불일치하여 C1/C2 기준선이 급락하는 문제 해결)
- `orchestrator/engine.py`:
  - `tool_calls`가 포함된 `assistant` 메시지의 `content`를 `None` 대신 `""`로 고정 (`llama.cpp`·Qwen3.5 Chat Template 호환)
  - 5개 도구 순차 호출 + 최종 한국어 보고(최대 6턴)를 여유 있게 수용하도록 `max_turns` 기본값을 `6 → 8`로 상향

## 3. 확인 방법
```bash
git fetch origin
git switch fix/hansol-sync-system-prompt
python3 -m guard.test_guard
python3 -m orchestrator.test_orchestrator
python3 -m demo.test_dashboard
```

## 4. 결과
- `orchestrator.llm_client.SYSTEM_PROMPT_DEFENDED`와 `origin/data/myeongseop-llm-dataset:dataset/generate_llm_dataset.py` 원문 **바이트 단위 완전 일치 확인 (`EXACT BYTE-FOR-BYTE MATCH OK!`)**
- 단위 테스트 24건 전부 통과 (`guard` 15 / `orchestrator` 7 / `demo` 2)

## 5. 인터페이스 변경
- 없음 (`llm/tools.json` 변경 없음, 내부 시스템 프롬프트 문구 정렬)
- 영향받는 팀원: 이명섭(B — 학습·실사용 시스템 프롬프트 일치 완료)

## 6. 문제와 해결 / 실패 사례
- 없음

## 7. 남은 일
- [ ] 명섭님 GGUF 모델 배포 후 Jetson에서 `Qwen3.5-4B` 실측 메모리(`jtop`) 확인 (8GB 통합 메모리에서 `:8080`/`:8081` 동시 구동 가능 여부 점검)
