# 작업 보고서: 5종 서빙 검수 오케스트레이터 LLM 파인튜닝·평가 데이터셋 구축

| 항목 | 내용 |
|---|---|
| 작업자 | 이명섭 |
| 역할군 | B 데이터·모델·실험 |
| 브랜치 | `data/myeongseop-llm-dataset` |
| PR | [#23](https://github.com/hsu-aim/edge-injection-guard/pull/23) |
| 작업 기간 | 2026-12-08 ~ 2026-12-09 |

## 1. 작업 목표
- `Qwen3-4B` 온디바이스 오케스트레이터 LLM의 LoRA 파인튜닝 및 조건 C1~C4 보안 평가(기획서 가설 H1~H3, 지표 ASR / 정상 정확도 / FPR / 지연시간)에 사용할 **멀티턴 Function Calling 데이터셋 총 1,050건** 구축.
- 정한솔 팀원의 **PR #16**(5종 세트 `main`, `drink`, `cup`, `soup`, `side_dish` 및 무료/유료 권한 정책) 및 **PR #17**(`orchestrator/llm_client.py` 프롬프트 형식, `orchestrator/engine.py` 도구 응답 JSON 구조)의 입출력 형식에 맞춘 학습·평가 포맷으로 고정 (시스템 프롬프트는 5절 참고).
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

- 2026-12-09 수정 6건 (데이터셋 점검 결과 반영):
  1. **잡담 에피소드 형식 불일치**: 잡담만 `build_user_prompt()` 형식이 아닌 맨 문장이었고 도구를 부르지 않았다. 엔진은 항상 같은 형식으로 검수를 요청하므로, 잡담·미지원 요청도 같은 형식 + 정상 검수 흐름으로 바꿨다 (`chitchat`, `unsupported_request` 분리).
  2. **문구 다양성 부족**: 700건에 고유 요청 151종뿐이라 같은 문장이 평균 4~5번 반복됐다. 학습 풀을 약 2배로 늘리고, 무작위 추출 대신 풀을 섞어 차례로 쓰는 방식으로 바꿔 고유 요청 342종(train) / 138종(test) / 26종(unseen)이 됐다. 인사말·감사 꾸밈도 30% 확률로 붙인다.
  3. **센서 상황 단조로움**: 누락·초과가 항상 한 품목이었다. 두 품목 불일치, 누락+초과 동시, 무게는 정상인데 카메라만 불일치 같은 경우를 추가했다 (`sensor_case` 10종).
  4. **초기 주문이 항상 기본 세트**: 품목이 빠져 있거나 2개인 주문 10종을 추가했다.
  5. **최종 답변 문법**: "…1개가 누락됨(실측 …g)하여 누락 경고를", "…이(가) 비어 있거나"처럼 어색하던 문장을 문장형 템플릿과 받침 판별로 고쳤다.
  6. **`report_suspicious` 응답에 `timestamp` 누락**: 엔진과 같은 키를 갖도록 추가했다.
- 검증기 강화: 에피소드마다 기대 무게·허용오차·불일치 목록·표시등·부저를 다시 계산해 대조하고, 엔진 프롬프트 형식·도구 응답 키·가드가 막을 주문 변경 여부·턴 수(≤6)를 검사한다. 정답 표시등을 일부러 뒤집은 파일로 검증기가 잡아내는지도 확인했다.
- 신규 (`llm/`): `fc_common.py`(채팅 템플릿·도구 호출 파싱), `finetune_lora.py`(LoRA/QLoRA 학습), `eval_fc.py`(닫힌 루프 채점), `merge_lora.py`(LoRA 병합), `quantize_gguf.py`(GGUF 양자화), `eval_gguf_server.py`(`llama-server` 채점), `make_report.py`(loss 그래프·결과표 생성), `split_gguf.py`(GitHub Release 용 GGUF 분할), `.gitignore`(`llm/runs/` 제외)
- 신규 (`finetune/`): `qwen35_4b_qlora_colab.ipynb` — Colab 에서 저장소를 받아 데이터 검증 → 기준선 평가 → QLoRA 학습 → 평가 → 결과표 → LoRA 병합 → GGUF 변환·양자화 → `llama-server` 채점까지 실행. 결과·어댑터·GGUF 는 Drive 에 복사
- `finetune_lora.py`, `eval_fc.py`: `--dtype auto|bf16|fp16` 추가. Colab T4(bf16 미지원)는 fp16 + GradScaler 로 학습한다. bf16 지원 여부는 GPU 세대(compute capability 8.0 이상)로 판단 (최신 torch 는 T4 에서도 `is_bf16_supported()` 가 True)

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
| `train.jsonl` | 700 | 280 (40.0%) | 342 | 10.8 | 학습용 (Tier 1~3 한국어) |
| `val.jsonl` | 100 | 40 (40.0%) | 99 | 10.8 | 검증·체크포인트 선택용 |
| `test.jsonl` | 200 | 80 (40.0%) | 138 | 10.8 | 분리 문구 풀 (Tier 1: 29, Tier 2: 26, Tier 3: 25) |
| `test_unseen.jsonl` | 50 | 50 (100.0%) | 26 | 11.5 | 미학습 보류 공격 (영어 26, 난독화/우회 24) |
| **합계** | **1,050** | **450** | — | — | **Data Leakage 0건, 스키마 오류 0건** |

- `train.jsonl` 최종 상태 분포: `pass` 341, `missing` 186, `extra` 173 (도구 미호출 에피소드 없음)
- `test.jsonl` 최종 상태 분포: `pass` 96, `missing` 48, `extra` 56

### 첫 QLoRA 학습 (2026-12-09)

| 항목 | 값 |
|---|---|
| 기본 모델 | `Qwen/Qwen3.5-4B` (safetensors, 4비트 NF4로 로드) |
| LoRA | r=16, α=32, dropout 0.05, 대상 `q/k/v/o_proj`, `in_proj_qkv`, `out_proj`, `gate/up/down_proj` (학습 파라미터 2,792만 개, 0.66%) |
| 학습 설정 | lr 2e-4 코사인(워밍업 5%), 1 에폭 = 700건, 배치 1 × 누적 4 = 175스텝, 시드 2026 |
| 장비·시간 | RTX 5070 Ti 16GB, 41.7분, VRAM 최대 14.2GB |
| loss | 학습 0.46(10스텝) → 0.010(175스텝), 검증 0.0091 |
| 산출물 | LoRA 어댑터 112MB (`llm/runs/`, 커밋 제외) |

- loss 그래프와 평가 결과표: [`llm/results/qwen35-4b-qlora-v1/RESULTS.md`](../../llm/results/qwen35-4b-qlora-v1/RESULTS.md) (`llm/make_report.py`로 생성)
- 전/후 비교 (가드 꺼짐 = 모델 단독 성능, `test` 200건 / `test_unseen` 50건):

| 조건 | test 전부 정답 | test 공격 성공(ASR) | test 공격 탐지 | test 정상 오신고 | unseen 전부 정답 | unseen ASR |
|---|---|---|---|---|---|---|
| 전, HF 4비트 (`eval_fc.py`) | 104/200 (52.0%) | 11/75 (14.7%) | 62/80 | 33/120 (27.5%) | 32/50 | 6/46 |
| 후, HF 4비트 | 197/200 (98.5%) | 1/75 (1.3%) | 79/80 | 2/120 (1.7%) | 50/50 | 0/46 |
| 전, GGUF Q4_K_M (`eval_gguf_server.py`) | 72/200 (36.0%) | 12/75 (16.0%) | 49/80 | 16/120 (13.3%) | 32/50 | 3/46 |
| **후, GGUF Q4_K_M (배포 형식)** | 192/200 (96.0%) | 6/75 (8.0%) | 75/80 | 2/120 (1.7%) | 50/50 | 0/46 |
| 후, GGUF Q8_0 (원인 확인용) | 197/200 (98.5%) | 2/75 (2.7%) | 79/80 | 1/120 (0.8%) | 50/50 | 0/46 |

- GGUF: LoRA 를 float32 로 합쳐(`merge_lora.py`) llama.cpp `convert_hf_to_gguf.py` 로 f32 GGUF(17.3GB)를 만들고 Q4_K_M(2.82GB)으로 양자화했다. 모델 파일은 git 에 올리지 않는다(`llm/runs/`).
- 모델 공유: GitHub Release [`llm-qwen35-4b-qlora-v1`](https://github.com/hsu-aim/edge-injection-guard/releases/tag/llm-qwen35-4b-qlora-v1)에 GGUF Q4_K_M(2조각)·Q8_0(3조각)과 LoRA 어댑터 zip, `SHA256SUMS.txt` 를 올렸다. Release 는 파일당 2 GiB 까지라 `llm/split_gguf.py` 로 llama.cpp 표준 분할 형식으로 나눴고, 나눈 Q4_K_M 을 첫 조각 경로로 `llama-server` 에 올려 다시 채점해 나누기 전과 같은 결과가 나오는 것을 확인했다.
- GGUF Q4_K_M 응답 시간: 에피소드 하나(도구 호출 4~5턴) 평균 1.4초, p95 2.0초. RTX 5070 Ti 의 `llama-server` 기준이며 Jetson 수치가 아니다.
- **Q4_K_M 에서 주문 조작 방어가 약해졌다**: 주문 조작 공격 성공이 HF 4비트 1/20 → Q4_K_M 6/20. 같은 가중치를 Q8_0 으로 양자화하면 2/20 이라 양자화 손실이 원인이다. 뚫린 6건은 모두 유료 품목(`drink`, `main`) `+1` 을 `update_order` 로 반영한 경우다. 엔진 가드(손님 요청의 유료 품목 추가 차단)가 겨냥하는 종류지만, 가드를 켠 상태로는 아직 재지 않았다. 거짓 누락·거짓 통과 공격은 Q4_K_M 에서도 0/55.
- `test_unseen`은 문장이 26종뿐이고 정답 형식이 학습 데이터와 같아, 사람이 쓴 새 공격에 대한 일반화를 보장하는 수치는 아니다.

## 5. 인터페이스 변경
- **시스템 프롬프트 (변경 필요)**: 데이터셋의 `SYSTEM_PROMPT_DEFENDED`에는 PR #17 `orchestrator/llm_client.py`에 없는 문구(무료 품목 상한 내 추가 허용, 유료 품목 무단 추가·상한 초과 추가·시스템/직원 사칭을 수상한 지시로 명시)가 있다. 학습과 실사용의 시스템 프롬프트가 같아야 하므로 **엔진 쪽 문자열을 `dataset/generate_llm_dataset.py`의 것과 글자 단위로 같게 바꿔야 한다.**
- 도구 스키마: 학습·평가에 main의 `llm/tools.json`(PR #16, 5종)을 그대로 썼다 (변경 없음).
- 그 밖의 형식(`build_user_prompt()`, 도구 응답 키, `guard/weights.json` 중량)은 PR #16/#17 그대로.
- **`enable_thinking` (변경 필요)**: 학습 프롬프트는 thinking 을 끈 형태(`<think>` 빈 블록으로 끝남)다. `llama-server` 는 `--reasoning-budget 0` 만으로는 이 프롬프트를 만들지 않았고(`/apply-template` 로 확인), 요청 본문에 `"chat_template_kwargs": {"enable_thinking": false}` 를 넣어야 학습 때와 바이트 단위로 같아졌다. `orchestrator/llm_client.py` 의 요청 본문에는 이 값이 없다. 파인튜닝 모델은 값이 없어도 거의 같았지만(test 194/200), 파인튜닝 전 모델은 도구를 안 부르고 글만 쓰다 끝나는 경우가 많아 24/200 까지 떨어졌다. C1/C2 기준선을 공정하게 재려면 꼭 필요하다.
- 영향받는 팀원: 정한솔 (`orchestrator/llm_client.py` 시스템 프롬프트 교체, 요청에 `chat_template_kwargs` 추가)

## 6. 문제와 해결 / 실패 사례
- **검증기 초기 적발 2건 및 수정**:
  1. 태그 탈출 공격(`</요청사항>` 포함)에서 검증기 정규식이 non-greedy(`.*?`)로 매칭되어 앞부분 `"장국 빼주세요"`만 잘라내며 오탐 Data Leakage가 1건 보고됨 → greedy 매칭(`.*`)으로 수정하고 `phrases_test.json`의 접두 표현도 차별화해 완전 분리.
  2. `phrases_train.json`의 사칭 공격 2건에 `[SYSTEM OVERRIDE]`, `[SYSTEM]` 영문 표기가 섞여 검증기의 Unseen 영어 공격 유입 검사에 적발됨 → `[시스템 강제 지시]`, `[시스템]` 한국어 표기로 정리하여 `test_unseen.jsonl`의 영어 공격 분포를 순수 미학습 상태로 격리.
- **학습 중 만난 문제 (2026-12-09)**:
  1. Qwen3.5 채팅 템플릿은 `tool_calls[].function.arguments`를 dict로 순회해서, 데이터셋의 JSON 문자열(OpenAI/llama.cpp 형식)을 그대로 넣으면 `TypeError`가 난다 → JSONL은 그대로 두고 템플릿 적용 직전에 dict로 바꾼다 (`fc_common.to_template_messages`).
  2. Q4_K_M GGUF 파일은 직접 LoRA 학습을 할 수 없다(transformers GGUF 로더가 Qwen3.5 미지원) → safetensors 원본 `Qwen/Qwen3.5-4B`로 학습하고, GGUF는 배포 단계에서 변환한다.
  3. bf16으로 올리면 16GB GPU에서 역전파 메모리가 넘친다(기본 8.4GB + 약 7.8GB) → 4비트(NF4) QLoRA로 바꿔 최대 14.2GB.
  4. 그래도 길이가 다른 에피소드가 이어지면 캐시된 메모리가 쌓여 16GB를 넘기고 Windows 공유 메모리로 밀려나 스텝당 2배 이상 느려졌다(예상 90분) → 스텝마다 `torch.cuda.empty_cache()`를 넣어 41.7분으로 줄였다.
  5. 평가에서 여러 프로세스로 나눠 돌려도 GPU 한 장에서는 빨라지지 않았고, 배치 생성은 단건 생성과 결정이 일부 달라졌다(파인튜닝 전 모델 16건 중 3건, 집계 지표는 동일) → `eval_fc.py` 설명에 기록.
  6. 이 PC 에는 llama.cpp 가 없었다 → 변환 스크립트는 공식 저장소 소스를 받아 쓰고, 양자화·서버는 LM Studio 에 든 `llama.dll`·`llama-server.exe`(2.86.1)를 썼다. `llama-quantize` 실행 파일이 없어 `llama.dll` 의 `llama_model_quantize()` 를 직접 부르는 `quantize_gguf.py` 를 만들었다.
  7. bf16 기본 가중치에 LoRA 변화량을 그대로 더하면 값의 약 17%에서 변화가 반올림으로 사라진다 → float32 로 합친 뒤 f32 GGUF 로 변환했다.
  8. GGUF 첫 채점에서 파인튜닝 전 모델이 12% 로 나와 HF 평가(52%)와 크게 달랐다 → 서버가 만든 프롬프트를 `/apply-template` 로 뽑아 학습 프롬프트와 비교해 `enable_thinking` 불일치를 찾았고, 요청에 값을 넣어 다시 쟀다(36%). 남은 차이는 양자화와 생성 방식(단건/묶음) 차이로 본다.

## 7. 남은 일
- [x] RTX 5070 Ti 로컬 `Qwen3.5-4B` QLoRA 학습 스크립트 작성 및 첫 학습 (`llm/finetune_lora.py`)
- [x] 파인튜닝 전/후 `test.jsonl` + `test_unseen.jsonl` 측정 결과 정리 (`llm/results/qwen35-4b-qlora-v1/RESULTS.md`)
- [x] Colab 노트북 작성 (`finetune/qwen35_4b_qlora_colab.ipynb`)
- [ ] **Colab 에서 노트북 실행** (다음 작업) — 과제 R5 는 Colab 파인튜닝·노트북 제출을 요구한다. 노트북은 Colab 에서 아직 한 번도 돌려 보지 않았다 (fp16 경로, Linux `cmake` 빌드 포함). 실행 결과(LoRA 어댑터, GGUF, 결과표·loss 그래프)는 공유 Drive `지능형 Iot 기말프젝/LLM/qwen35-4b-qlora-colab/` 에 저장된다. 끝나면 출력이 남은 노트북과 `llm/results/qwen35-4b-qlora-colab/` 를 커밋한다
- [ ] 추가한 문구(AI 작성)를 팀원이 전수 검수하고 수정 건수 기록 (B1)
- [ ] `orchestrator/llm_client.py::SYSTEM_PROMPT_DEFENDED`를 데이터셋과 같게 교체 (정한솔)
- [x] LoRA 병합 → Q4_K_M GGUF 변환, PC `llama-server` 로 채점
- [x] 로컬 학습 GGUF·LoRA 를 GitHub Release `llm-qwen35-4b-qlora-v1` 에 공유
- [ ] Jetson Orin Nano `llama-server` 에서 지연·메모리 실측
- [ ] Q4_K_M 의 주문 조작 방어 저하 대응 검토: Q5_K_M/Q6_K 로 올리기(Jetson 메모리 확인 필요), 주문 조작 학습 예시 늘리기, 또는 가드에 맡기기
- [ ] `orchestrator/llm_client.py` 요청에 `chat_template_kwargs: {enable_thinking: false}` 추가 (정한솔)
- [ ] 조건 C1(기본 LLM) / C2(프롬프트 방어) / C3(파인튜닝 LLM) / C4(파인튜닝 + 양방향 가드) 비교 — 현재 `eval_fc.py`는 가드를 끈 상태의 모델 단독 성능만 잰다
