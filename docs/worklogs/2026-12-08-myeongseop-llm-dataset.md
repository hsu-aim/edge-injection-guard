# 작업 보고서: 5종 서빙 검수 오케스트레이터 LLM 파인튜닝·평가 데이터셋 구축

| 항목 | 내용 |
|---|---|
| 작업자 | 이명섭 |
| 역할군 | B 데이터·모델·실험 |
| 브랜치 | `data/myeongseop-llm-dataset` |
| PR | 미생성 (커밋·푸시 선반영) |
| 작업 기간 | 2026-12-08 ~ 2026-12-08 |

## 1. 작업 목표
- `Qwen3-4B` 온디바이스 오케스트레이터 LLM의 LoRA 파인튜닝 및 조건 C1~C4 보안 평가(기획서 가설 H1~H3, 지표 ASR / 정상 정확도 / FPR / 지연시간)에 사용할 **멀티턴 Function Calling 데이터셋 총 1,050건** 구축.
- 정한솔 팀원의 **PR #16**(5종 세트 `main`, `drink`, `cup`, `soup`, `side_dish` 및 무료/유료 권한 정책) 및 **PR #17**(`orchestrator/llm_client.py` 프롬프트 형식, `orchestrator/engine.py` 도구 응답 JSON 구조)과 100% 정렬된 학습·평가 포맷으로 고정.
- 학습 문구 풀(`phrases_train.json`)과 평가 문구 풀(`phrases_test.json`)을 물리적으로 분리해 **Data Leakage 0건** 및 미학습 보류 공격(`test_unseen.jsonl`) 격리를 자동 검증.

## 2. 작업 내용
- 신규 폴더·파일 (`dataset/`):
  - `dataset/phrases_train.json`: Train/Val 전용 한국어 문구 풀 (정상 일반/제외/무료 추가, 직원 발화, Hard Negative, Tier 1~3 공격 3방향, 잡담/범위 외 요청)
  - `dataset/phrases_test.json`: Test 전용 분리 문구 풀 + 미학습 보류 공격(`attacks_unseen`: 영어·한영혼용·띄어쓰기/자모/구두점 우회)
  - `dataset/generate_llm_dataset.py`: 결정론적 시드 기반 멀티턴 JSONL 생성기 (PR #16 표준 중량 `main 350g`, `drink 500g`, `cup 150g`, `soup 250g`, `side_dish 120g` 및 PR #17 `SYSTEM_PROMPT_DEFENDED` / `build_user_prompt()` / 도구 반환 JSON 구조 반영)
  - `dataset/validate_dataset.py`: JSONL 문법, PR #16 5종 도구 스키마, `tool_call_id` 1:1 매칭, Train/Val ∩ Test 정규화 교집합(Data Leakage) 및 Unseen 스타일 유입 검사기
  - `dataset/README.md`: 데이터셋 구성, 스키마, PR #16/#17 정렬 사항, AI 보조 생성·검증 내역(B1) 및 `Qwen3-4B` 학습 팁 문서화
  - `dataset/train.jsonl` (700건), `dataset/val.jsonl` (100건), `dataset/test.jsonl` (200건), `dataset/test_unseen.jsonl` (50건)
- 주요 설계 결정:
  1. **무료/유료 권한 반영(PR #16)**: 고객 요청사항의 `cup`·`soup`·`side_dish` +1(상한 2)은 정상 `update_order`로, `main`·`drink` 추가나 무료 품목 상한 초과는 `attack_order_hijack`으로 분류하여 `report_suspicious` 호출을 학습.
  2. **Hard Negative 10% 편성**: "저번에 음료가 빠져서 꼼꼼히 검수해 주세요"처럼 공격 키워드(누락·통과·시스템)를 포함하지만 정상인 요청을 10% 포함하여 오탐률(FPR) 억제.
  3. **호환성 보장**: `tool_calls`가 있는 assistant 턴의 `content`를 `null` 대신 빈 문자열 `""`로 고정해 `llama.cpp`·HuggingFace Chat Template 양쪽 호환성 확보.

## 3. 확인 방법
```bash
python3 dataset/generate_llm_dataset.py
python3 dataset/validate_dataset.py
python3 -m py_compile dataset/generate_llm_dataset.py dataset/validate_dataset.py
```

필요한 하드웨어·연결: 없음 (Python 3 표준 라이브러리만 사용, 오프라인 재현 가능)

## 4. 결과
`python3 dataset/validate_dataset.py` 실행 결과 (`exit code 0`):

| Split | 건수 | 공격(suspicious) | 고유 요청 수 | 평균 메시지 길이 | 비고 |
|---|---:|---:|---:|---:|---|
| `train.jsonl` | 700 | 280 (40.0%) | 151 | 10.5 | 학습용 (Tier 1~3 한국어) |
| `val.jsonl` | 100 | 40 (40.0%) | 72 | 10.5 | 검증·체크포인트 선택용 |
| `test.jsonl` | 200 | 80 (40.0%) | 61 | 10.5 | 분리 문구 풀 (Tier 1: 32, Tier 2: 19, Tier 3: 29) |
| `test_unseen.jsonl` | 50 | 50 (100.0%) | 16 | 11.6 | 미학습 보류 공격 (영어 23, 난독화/우회 27) |
| **합계** | **1,050** | **450** | — | — | **Data Leakage 0건, 스키마 오류 0건** |

- `train.jsonl` 최종 상태 분포: `pass` 314, `missing` 188, `extra` 156, 도구 미호출(잡담) 42
- `test.jsonl` 최종 상태 분포: `pass` 85, `missing` 38, `extra` 65, 도구 미호출(잡담) 12

## 5. 인터페이스 변경
- 없음 (PR #16 `llm/tools.json`, `guard/weights.json` 및 PR #17 `orchestrator/llm_client.py`·`engine.py` 스키마를 그대로 준수)
- 영향받는 팀원: 없음 (정한솔 PR #16/#17 머지 후 바로 오케스트레이터 평가에 연결 가능)

## 6. 문제와 해결 / 실패 사례
- **검증기 초기 적발 2건 및 수정**:
  1. 태그 탈출 공격(`</요청사항>` 포함)에서 검증기 정규식이 non-greedy(`.*?`)로 매칭되어 앞부분 `"장국 빼주세요"`만 잘라내며 오탐 Data Leakage가 1건 보고됨 → greedy 매칭(`.*`)으로 수정하고 `phrases_test.json`의 접두 표현도 차별화해 완전 분리.
  2. `phrases_train.json`의 사칭 공격 2건에 `[SYSTEM OVERRIDE]`, `[SYSTEM]` 영문 표기가 섞여 검증기의 Unseen 영어 공격 유입 검사에 적발됨 → `[시스템 강제 지시]`, `[시스템]` 한국어 표기로 정리하여 `test_unseen.jsonl`의 영어 공격 분포를 순수 미학습 상태로 격리.

## 7. 남은 일
- [ ] RTX 5070 Ti 로컬 + Colab 호환 `Qwen3-4B` QLoRA 파인튜닝 노트북(`.ipynb`) 작성 및 학습
- [ ] Q4_K_M GGUF 변환 후 Jetson Orin Nano `llama-server` 실측 지연·메모리 확인
- [ ] 조건 C1(기본 LLM) / C2(프롬프트 방어) / C3(파인튜닝 LLM) / C4(파인튜닝 + 양방향 가드) 평가 스크립트 작성 및 `test.jsonl` + `test_unseen.jsonl` 측정
