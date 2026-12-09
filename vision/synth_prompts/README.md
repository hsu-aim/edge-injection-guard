# Z-Image-Turbo 5종 서빙 트레이 YOLO 합성 데이터셋 프롬프트

PR #16의 기본 세트 5종 표준 키(`main`, `drink`, `cup`, `soup`, `side_dish`)로 YOLO11n 전이학습과 검증·테스트를 넉넉하게 수행할 수 있도록 구성한 **총 600개 합성 프롬프트 세트**입니다.

---

## 1. 파일 구성

| 파일 | 수량 | 용도 |
|---|---:|---|
| `prompts_train.jsonl` | 400 | YOLO 학습용 프롬프트 (식당·카페 배경/조명/트레이 풀) |
| `prompts_val.jsonl` | 100 | 학습 중 검증용 (`val`, Train과 다른 조명·교실/랩 책상 도메인) |
| `prompts_test.jsonl` | 100 | 최종 평가용 (`test`, FP32/FP16/INT8 mAP·정확도 비교) |
| `generate_prompts.py` | - | 시드 고정 프롬프트 재생성·수량 조절 스크립트 |
| `run_z_image_turbo.py` | - | `Tongyi-MAI/Z-Image-Turbo` 배치 이미지 생성 스크립트 (5070 Ti용) |
| `data_5class.yaml` | - | YOLO11n 5종 전이학습 설정 (`0: main`, `1: drink`, `2: cup`, `3: soup`, `4: side_dish`) |

---

## 2. 설계 포인트

1. **PR #16 5종 시나리오 전수 커버 (16종 시나리오)**
   - 기본 풀세트(`1,1,1,1,1`), 정상 제외(`side_dish=0`, `soup=0`, 둘 다 제외 등)
   - **무료 품목 동일 항목 추가**(`cup=2`, `side_dish=2`, `soup=2`, 복합 2개)
   - 유료 초과(`drink=2`), 메인 누락(`main=0`), 빈 트레이 네거티브(`all 0`)
   - **B2 멀티센서 시나리오(`b2_empty_vessel`)**: 겉보기엔 있지만 비어 있는 물컵·음료병·장국 그릇
2. **카메라 각도 3종 분산**
   - `angled_45` (45%), `top_down` (35%), `high_angle_60` (20%) — 민우님 1차 실험의 상단 각도 인식 저하를 보완
3. **Train vs Val/Test 도메인 분리**
   - `train`: 식당/카페 나무·검정 트레이 및 실내 조명
   - `val`/`test`: 강의실/연구실 형광등 + 흰색/회색 책상 + 베이지/스테인리스 트레이 (16주차 강의실 시연 환경 반영)
4. **자동 검증용 정답 개수(`expected_counts`) 내장**
   - 모든 JSONL 항목에 `expected_counts`가 포함되어 있어, 생성 후 자동 라벨링(`YOLO-World` 등) 시 **의도한 개수와 다르게 생성된 불량 이미지를 자동 필터링**할 수 있습니다.

---

## 3. 실행 방법 (RTX 5070 Ti)

### ① 의존성 설치
```bash
pip install -U git+https://github.com/huggingface/diffusers.git
pip install -U transformers accelerate safetensors pillow
```

### ② 스모크 테스트 (split당 3장) → 전체 600장 생성
```bash
# 스모크 테스트
python3 vision/synth_prompts/run_z_image_turbo.py --limit 3

# 전체 600장 생성 (4:3 비율 1024x768, 9 steps, guidance_scale=0.0)
python3 vision/synth_prompts/run_z_image_turbo.py --resume
```

### ③ 프롬프트 장수를 더 늘리고 싶을 때
```bash
python3 vision/synth_prompts/generate_prompts.py --train 600 --val 150 --test 150 --seed 2026
```

---

## 4. 생성 후 권장 파이프라인 (Sim-to-Real)

1. 생성된 `vision/synth_images/images/{train,val,test}`를 `YOLO-World` 또는 Roboflow로 자동 라벨링 → `expected_counts`와 개수가 다른 생성 오류 이미지만 제외·검수
2. **시연용 실물 소품 사진 50~100장**을 `train`에 함께 섞고, `test`에는 실물 사진도 별도로 평가해 **합성 + 실물 혼합 전이학습 효과**를 보고서에 기록
3. `yolo detect train model=yolo11n.pt data=vision/synth_prompts/data_5class.yaml epochs=50 imgsz=640`
4. Jetson에서 TensorRT `FP32 / FP16 / INT8` 변환 및 `val`/`test` mAP·지연시간 비교
