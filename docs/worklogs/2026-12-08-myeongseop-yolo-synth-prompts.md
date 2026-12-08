# 작업 보고서: Z-Image-Turbo 기반 5종 서빙 트레이 YOLO 합성 데이터셋 프롬프트 구축

| 항목 | 내용 |
|---|---|
| 작업자 | 이명섭 |
| 역할군 | B 데이터·모델·실험 (비전 2단계 합성 데이터 지원) |
| 브랜치 | `data/myeongseop-yolo-synth-prompts` |
| PR | #18 (생성 후 확인) |
| 작업 기간 | 2026-12-08 ~ 2026-12-08 |

## 1. 작업 목표
- PR #16에서 확정된 기본 세트 **5종 표준 키(`main`, `drink`, `cup`, `soup`, `side_dish`)**로 YOLO11n 전이학습·검증·테스트를 넉넉하게 수행할 수 있도록 **`Tongyi-MAI/Z-Image-Turbo`**용 합성 이미지 프롬프트 600개를 구축한다.
- PR #3 작업 보고서(4.4절)에서 확인된 상단(Top-down) 각도 인식 저하와 PR #16의 무료 추가(*"물컵 두 개"*, *"반찬 더"*), 정상 제외, B2 빈 용기 시나리오를 합성 단계부터 모두 반영한다.

## 2. 작업 내용
- `vision/synth_prompts/generate_prompts.py`: 5종 표준 키와 16종 서빙 시나리오, 3종 카메라 각도(`angled_45` 45% / `top_down` 35% / `high_angle_60` 20%)를 조합해 중복 없는 프롬프트 JSONL을 생성하는 스크립트 작성.
- `vision/synth_prompts/prompts_train.jsonl` (400건), `prompts_val.jsonl` (100건), `prompts_test.jsonl` (100건):
  - **Train vs Val/Test 도메인 분리**: `train`은 식당·카페 조명/트레이, `val`·`test`는 강의실·랩실 형광등/책상/미학습 트레이 재질을 분리해 실전 시연 환경 일반화를 검증할 수 있게 설계.
  - 각 항목에 `expected_counts` 및 `b2_empty_vessel` 메타데이터를 포함해, 생성 후 자동 라벨링(`YOLO-World` 등) 시 의도한 개수와 불일치하는 이미지를 자동 필터링할 수 있도록 구성.
- `vision/synth_prompts/run_z_image_turbo.py`: RTX 5070 Ti에서 `diffusers.ZImagePipeline`(`Tongyi-MAI/Z-Image-Turbo`, `bfloat16`, `num_inference_steps=9`, `guidance_scale=0.0`, 4:3 비율 `1024x768`)으로 배치 생성 및 `--resume`·`manifest.jsonl` 기록 지원.
- `vision/synth_prompts/data_5class.yaml`: YOLO11n 5종 전이학습 설정 파일 (`0: main`, `1: drink`, `2: cup`, `3: soup`, `4: side_dish`).
- `vision/synth_prompts/README.md`: 설치·배치 생성·Sim-to-Real(합성 + 실물 혼합) 워크플로우 문서화.
- `vision/.gitignore`: 생성 이미지 폴더(`synth_images/`) 무시 규칙 추가.

## 3. 확인 방법
```bash
git fetch origin
git switch data/myeongseop-yolo-synth-prompts

# 1) 프롬프트 재생성 및 통계 검증 (외부 라이브러리 불필요)
python3 vision/synth_prompts/generate_prompts.py

# 2) 파이썬 문법 검사
python3 -m py_compile vision/synth_prompts/generate_prompts.py vision/synth_prompts/run_z_image_turbo.py

# 3) RTX 5070 Ti에서 스모크 테스트 (diffusers 최신 소스 설치 후)
python3 vision/synth_prompts/run_z_image_turbo.py --limit 3
```
필요한 하드웨어·연결: 프롬프트 생성·검증은 PC 단독 실행 가능. 실제 이미지 생성(`run_z_image_turbo.py`)은 CUDA GPU(RTX 5070 Ti 등) 필요.

## 4. 결과
- 총 **600건 고유 프롬프트** 생성 및 중복 0건 검증 완료 (`seed=2026`):

| Split | 총 건수 | `angled_45` / `top_down` / `high_angle_60` | 클래스별 총 인스턴스 (`main` / `drink` / `cup` / `soup` / `side_dish`) |
|---|---:|---|---|
| `train` | 400 | 159 / 140 / 101 | 367 / 386 / 433 / 344 / 392 |
| `val` | 100 | 48 / 35 / 17 | 93 / 98 / 94 / 73 / 91 |
| `test` | 100 | 44 / 40 / 16 | 94 / 95 / 103 / 86 / 102 |

- 모든 파일 문법 검사(`py_compile`) 통과 및 `vision/.gitignore`에 `synth_images/` 반영 완료.

## 5. 인터페이스 변경
- 없음 (PR #16의 5종 표준 키 `main`, `drink`, `cup`, `soup`, `side_dish`를 그대로 준수)
- 영향받는 팀원: 김민우(A: 생성된 이미지 라벨링 및 YOLO11n 전이학습·TensorRT 변환 시 활용)

## 6. 문제와 해결 / 실패 사례
- 단순 프롬프트("tonkatsu tray")로 생성하면 확산 모델이 의도하지 않은 추가 그릇·수저를 임의로 넣어 YOLO 학습 라벨 잡음이 생길 수 있음 → 품목별 명시적 수량(`exactly 1`, `exactly 2 separate side-by-side`), 공간 슬롯 배치, 미포함 품목 명시적 배제(`Strictly NO ...`) 및 `expected_counts` 메타데이터를 포함해 후처리 필터링이 가능하게 설계.

## 7. 남은 일
- [ ] RTX 5070 Ti에서 `run_z_image_turbo.py` 실행해 600장 생성 및 품질 검수
- [ ] `YOLO-World`/Roboflow 자동 라벨링 + `expected_counts` 불일치 이미지 필터링
- [ ] 시연용 실물 소품 사진 50~100장 혼합 후 YOLO11n 전이학습 및 Jetson TensorRT FP32/FP16/INT8 mAP·지연 재측정
