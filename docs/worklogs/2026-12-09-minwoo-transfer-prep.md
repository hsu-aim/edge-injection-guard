# 작업 보고서: 5종 전이학습 준비 (학습 노트북·평가·Jetson 변환 스크립트)

| 항목 | 내용 |
|---|---|
| 작업자 | 김민우 |
| 역할군 | A 비전·엣지 |
| 브랜치 | `feat/minwoo-transfer` (`feat/minwoo-bowl` 위에서 작업) |
| PR | #21 |
| 작업 기간 | 2026-12-09 ~ |

## 1. 작업 목표
- 이슈 #15의 2단계(우리 소품 5종으로 YOLO 전이학습)를 사진만 준비되면 바로 돌릴 수 있게 만든다
- 실물 그릇 사진에서 사전학습 모델이 흰 밥공기를 `cup`으로 보는 문제가 확인되어(`2026-12-09-minwoo-bowl.md`), 1단계 시연 안정화를 위해서도 전이학습이 필요하다
- Jetson은 학교에서만 연결하므로 방문마다 붙여넣기만 하면 되도록 순서와 스크립트를 미리 만든다
- 연결: E1(정밀도별 지연·정확도), E2(전문가 모델 전이학습, 학습 노트북이 근거)

## 2. 작업 내용
- `vision/count_items.py`: 모델의 클래스 수로 대상 품목을 정한다
  - 80개 이상(COCO 모델, 또는 이름표가 없는 trtexec 엔진) → 기존대로 `{"cup", "bottle", "bowl"}`
  - 80개 미만(우리가 학습한 모델) → 모델에 저장된 이름 전부, 예: `{"main", "drink", "cup", "soup", "side_dish"}`
  - 그래서 2단계로 넘어갈 때 `YOLO_WEIGHTS`만 바꾸면 된다 (`docs/INTERFACE.md` 2단계 설명과 같음)
- `vision/train/split_dataset.py`: 라벨링한 사진 폴더 → 학습/검증/시험 분할 + `data.yaml` + Colab용 zip. 라벨 형식 검사(값 개수, 클래스 범위, 0~1 좌표), 실물 시험 사진 고정(`--test-src`) 지원. 클래스 순서는 PR #18의 `data_5class.yaml`과 같은 `main, drink, cup, soup, side_dish`
- `vision/train/train_yolo_colab.ipynb`: Colab(T4)에서 위에서부터 실행만 하면 학습 → 시험 채점 → 미리보기 → ONNX까지 진행. 결과는 Google Drive에 저장
- `vision/eval_models.py`: 모델 파일(.pt/.engine)별로 시험 사진의 mAP50, mAP50-95(품목별)와 **개수 정확도**(count_items 결과가 라벨과 전부 같은 사진 비율)를 CSV로 저장. 시험 사진에 없는 품목의 mAP는 YOLO가 평균값으로 채워 두므로 빈칸으로 바꿨다
- `vision/jetson/export_engines.sh`: best.pt → FP32/FP16/INT8 엔진. 이름표가 엔진에 저장되도록 셋 다 `yolo export`로 만들고, INT8은 우리 데이터의 검증 사진으로 보정
- `vision/jetson/summarize_tegrastats.py`: tegrastats 로그에서 RAM·SWAP·GPU 사용률·전력 최대/평균 요약 (이슈 #14 메모리 근거)
- `vision/jetson/README.md`: 방문 1(카메라 45°), 방문 2(전이학습 모델 변환·측정), 방문 3(통합 측정) 명령 순서. 창 구분(🟦 PC / 🟩 Jetson) 표시
- `vision/.gitignore`: `datasets/`, `models/`, `bench/val_runs/`, `*.zip`, `*.cache` 추가

## 3. 확인 방법

PC (CPU), 아무 라벨 폴더로 전체 흐름 시험
```bash
python -m vision.train.split_dataset --src <사진+라벨 폴더> --out <출력 폴더> --zip
python -m vision.eval_models --data <출력 폴더>/data.yaml --split test --models <학습한 best.pt>
YOLO_WEIGHTS=<학습한 best.pt> python -m vision.count_items --image <사진>
```

Colab: `vision/train/train_yolo_colab.ipynb`를 열고 설정 칸의 `DATA_ZIP` 경로만 맞춘 뒤 위에서부터 실행

## 4. 결과
- 실물 사진 9장에 임시 라벨(박스 위치는 사전학습 YOLO 결과, 이름은 사진을 보고 지정)을 붙여 PC CPU에서 전체 흐름을 시험했다. 노트북 셀을 그대로 실행(Colab 전용 셀 제외), `epochs=3`, `imgsz=320`
  - 분할: 학습 7 / 검증 1 / 시험 1 → 학습 → `eval_models` CSV → 미리보기 → ONNX 모두 오류 없이 끝남
  - 학습한 모델로 `count_items` 반환이 `{'main', 'drink', 'cup', 'soup', 'side_dish'}` 5개 키로 나옴
  - 3회만 학습한 흐름 시험이라 정확도 숫자는 의미 없음
- 기존 COCO 모델 결과 변화 없음: 기존 사진 4장 + 실물 사진 9장 결과가 이전 커밋과 같음
- `summarize_tegrastats.py`는 Orin 형식의 예시 줄로만 시험했다. 실제 로그 형식은 방문 3에서 확인

## 5. 인터페이스 변경
- `count_items` 반환 키가 모델에 따라 정해진다. COCO 모델에서는 기존과 같고(`cup`, `bottle`, `bowl`), 전이학습 모델에서는 5종 표준 키. `docs/INTERFACE.md`에 적힌 1·2단계 키와 같아서 문서 변경은 없다
- 영향받는 팀원: 정한솔(C). `guard`·`orchestrator`는 두 경우의 키를 모두 이미 처리함

## 6. 문제와 해결 / 실패 사례
| 문제 | 원인 | 해결 |
|---|---|---|
| 시험 사진에 없는 품목도 mAP가 찍힘 | YOLO가 해당 품목 칸을 전체 평균으로 채움 | 시험 사진에 등장한 품목만 값을 쓰고 나머지는 빈칸 |
| 평가할 때마다 저장소 루트에 빈 `runs/` 폴더가 생김 | YOLO val의 기본 저장 위치 | 결과 폴더(`--out`) 아래 `val_runs/`에 저장하도록 지정 |
| trtexec로 만든 엔진은 품목 이름을 모름 | 엔진 파일에 이름표가 없으면 YOLO가 `class0`~`class998`을 붙임 | 전이학습 모델 엔진은 `yolo export`로 만들어 이름표를 저장. 이름표 없는 기존 COCO 엔진은 클래스 수(80개 이상)로 구분해 계속 동작 |
| PR #18의 `data_5class.yaml`(`path: vision/synth_images`)을 `eval_models`에 넣으면 개수 정확도 단계에서 `FileNotFoundError` (팀 리뷰에서 지적) | 상대 `path`를 YOLO는 실행 위치 기준으로, `eval_models`는 yaml 폴더 기준으로 해석해 서로 다른 폴더를 봄 | 경로 해석을 YOLO의 `check_det_dataset`에 맡겨 mAP와 개수 정확도가 같은 폴더를 보게 함. `split_dataset` yaml(path 없음)과 `data_5class.yaml` 형식 둘 다 확인 |

## 7. 남은 일
- [ ] 시연 소품 5종 확정 (이슈 #7)
- [ ] 소품 사진 촬영(45° 위주) + 라벨링, 합성 사진(PR #18)과 합쳐 `split_dataset.py`로 데이터셋 zip 만들기
- [ ] Colab 학습 → 실물 시험 사진으로 mAP·개수 정확도 확인
- [ ] Jetson 방문 2: 엔진 변환과 정밀도별 정확도·지연 측정 (`vision/jetson/README.md`)
