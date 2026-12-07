# 작업 보고서: count_items + TensorRT FP32/FP16/INT8 변환·지연시간 측정

| 항목 | 내용 |
|---|---|
| 작업자 | 김민우 |
| 역할군 | A 비전·엣지 |
| 브랜치 | `feat/minwoo-yolo` |
| PR | #2 |
| 작업 기간 | 2026-12-06 ~ 2026-12-07 |

## 1. 작업 목표
- A → C 인터페이스 `count_items(frame) -> {"cup": int, "bottle": int}` 구현
- 전문가 모델(YOLO11n)을 Jetson에서 ONNX → TensorRT로 변환하고 FP32 / FP16 / INT8 정밀도별 지연시간 측정
- 연결: 평가 E1 "전문가 모델에 ONNX·TensorRT·양자화 최적화 적용, 정밀도별 추론 지연시간 제시", 안내서의 "전력 모드·클럭 고정 후 FP32/FP16/INT8별 지연시간 비교"

## 2. 작업 내용
- `vision/count_items.py`: YOLO11n COCO 사전학습 모델(cup=41, bottle=39), 확신도 0.4 미만 제외. 웹캠·사진 파일로 시험하는 CLI 포함
- `vision/bench_yolo.py`: 모델별로 같은 프레임을 넣고 준비 실행 10회 뒤 100회 반복, 전처리/추론/후처리/전체 시간을 CSV로 저장
  - 폰 사진을 **640x480 카메라 프레임**으로 만든 뒤 넣는다 (4K 사진 그대로면 전처리에 축소 비용이 섞임)
  - `rect=False`로 예측해 **모든 모델이 640x640 입력**을 받게 한다. YOLO predict 기본값은 `rect=True`라 `.pt`는 640x480(=480x640 텐서)을 그대로 받아 유리해진다(직접 확인: `rect=True` → (1,3,480,640), `rect=False` → (1,3,640,640))
- 변환
  - FP32 / FP16: PC에서 만든 `yolo11n.onnx`(opset 17, 1x3x640x640)를 Jetson `trtexec`로 변환
  - INT8: Jetson에서 `yolo export ... format=engine int8=True data=coco128.yaml` (coco128 128장으로 보정, 보정 81초 + 엔진 생성 603초)
- `vision/.gitignore`: 모델 파일(`*.pt`, `*.onnx`, `*.engine`), 캡처 사진 제외

## 3. 확인 방법

PC (CPU로 동작 확인)
```bash
pip install ultralytics
python -m vision.count_items --image vision/captures/angle45.png
```

Jetson (JetPack 6.2 / L4T R36.4.4, Python 3.10, TensorRT 10.3) 환경 구성
```bash
python3 -m venv --system-site-packages ~/s3030/venv      # 시스템 TensorRT 사용
echo 'export PYTHONNOUSERSITE=1' >> ~/s3030/venv/bin/activate   # ~/.local 의 다른 torch 차단
echo 'export YOLO_CONFIG_DIR=$HOME/s3030/.ultralytics' >> ~/s3030/venv/bin/activate
source ~/s3030/venv/bin/activate
pip install https://github.com/ultralytics/assets/releases/download/v0.0.0/torch-2.10.0-cp310-cp310-linux_aarch64.whl \
            https://github.com/ultralytics/assets/releases/download/v0.0.0/torchvision-0.25.0-cp310-cp310-linux_aarch64.whl
# torch 2.10은 cuDSS 필요 (sudo, 시스템에 라이브러리 추가)
wget https://developer.download.nvidia.com/compute/cudss/0.7.1/local_installers/cudss-local-tegra-repo-ubuntu2204-0.7.1_0.7.1-1_arm64.deb
sudo dpkg -i cudss-local-tegra-repo-ubuntu2204-0.7.1_0.7.1-1_arm64.deb
sudo cp /var/cudss-local-tegra-repo-ubuntu2204-0.7.1/cudss-*-keyring.gpg /usr/share/keyrings/
sudo apt-get update && sudo apt-get -y install cudss
pip install "ultralytics==8.4.228" onnx==1.23.2 onnxslim==0.1.99 \
            https://github.com/ultralytics/assets/releases/download/v0.0.0/onnxruntime_gpu-1.23.0-cp310-cp310-linux_aarch64.whl
pip install "numpy==1.24.4" "opencv-python==4.10.0.84" "ml-dtypes==0.5.4"   # NumPy 1.x 기준 패키지와 맞춤
python -c "import torch; print(torch.cuda.get_arch_list()); print((torch.ones(3, device='cuda')*2).sum().item())"   # ['sm_87'], 6.0
```

변환과 측정 (저장소 루트, `yolo11n.pt`/`yolo11n.onnx`는 `vision/`에 둔다)
```bash
cd vision
/usr/src/tensorrt/bin/trtexec --onnx=yolo11n.onnx --saveEngine=yolo11n_fp32.engine
/usr/src/tensorrt/bin/trtexec --onnx=yolo11n.onnx --fp16 --saveEngine=yolo11n_fp16.engine
mkdir -p int8 && cp yolo11n.pt int8/      # 중간 ONNX가 원래 ONNX를 덮어쓰지 않게 폴더를 나눈다
yolo export model=int8/yolo11n.pt format=engine int8=True data=coco128.yaml imgsz=640 batch=1 device=0
cd ..
sudo jetson_clocks --store ~/s3030/clocks_before.conf && sudo jetson_clocks
python -m vision.bench_yolo --image vision/captures/angle45.png --runs 100 --warmup 10 --note "15W + jetson_clocks ON" \
    --models vision/yolo11n.pt vision/yolo11n_fp32.engine vision/yolo11n_fp16.engine vision/int8/yolo11n.engine
sudo jetson_clocks --restore ~/s3030/clocks_before.conf
```

필요한 하드웨어: Jetson Orin Nano Super (카메라 없이 사진 파일로 측정 가능)

## 4. 결과

### 4.1 정밀도별 지연시간 (최종, `vision/bench/2026-12-07_bench_yolo_try3_final.txt`)
조건: Jetson Orin Nano Super, 전력 모드 15W, `jetson_clocks` 고정, 640x480 프레임 → 640x640 입력, 준비 10회 후 100회 평균

| 모델 | 전처리 | **추론** | 후처리 | **전체** | 추론 배수 | 전체 배수 | 처리량 | 개수 / 확신도 |
|---|---|---|---|---|---|---|---|---|
| PyTorch (.pt, GPU) | 1.46 | **26.06** | 3.14 | **31.67** | 1.00 | 1.00 | 32 fps | 컵 1 / 0.90 |
| TensorRT FP32 | 1.30 | **10.45** | 2.89 | **15.47** | 2.49 | 2.05 | 65 fps | 컵 1 / 0.90 |
| TensorRT FP16 | 1.29 | **5.73** | 2.86 | **10.70** | 4.55 | 2.96 | 93 fps | 컵 1 / 0.90 |
| TensorRT INT8 | 1.29 | **4.64** | 2.86 | **9.61** | 5.62 | 3.30 | 104 fps | 컵 1 / 0.89 |

(단위 ms. 100회 중 상위 5% 값(p95)은 평균보다 최대 0.8 ms 큼)

- TensorRT 변환만으로 추론 2.5배, FP16에서 4.6배, INT8에서 5.6배 빨라졌다.
- FP16 → INT8은 추론 1.23배로 이득이 작다. INT8에서는 추론(4.6 ms)보다 전처리+후처리(4.2 ms)가 비슷한 비중이 되어, 이후 최적화 대상은 전·후처리다.

### 4.2 trtexec 연속 처리 (같은 클럭 조건, 엔진만 측정)
| 엔진 | Latency 평균 | GPU Compute 평균 |
|---|---|---|
| FP32 | 12.33 ms | 11.54 ms |
| FP16 | 7.21 ms | 6.52 ms |

trtexec는 3초 동안 쉬지 않고 실행하고, bench_yolo는 한 장씩 처리한다. trtexec 값이 더 큰 원인은 연속 부하에서 15W 전력 한도에 걸리는 것으로 추정한다 (미확인).

### 4.3 측정 조건에 따른 차이 (같은 모델, 추론 평균)
| 측정 | 조건 | FP32 | FP16 | INT8 |
|---|---|---|---|---|
| 1차 | 클럭 고정 안 함, 4K 사진 | 20.00 | 10.97 | 8.73 |
| 3차 | `jetson_clocks` 고정, 640x480 | 10.45 | 5.73 | 4.64 |

클럭을 고정하지 않으면 추론 시간이 약 2배로 잡혔다. 측정 조건을 반드시 함께 적어야 하는 이유다.

### 4.4 촬영 각도 (PR #2 댓글)
| 각도 | 결과 |
|---|---|
| 정면 / 약 45° | 컵 1개, 확신도 0.92 / 0.90 |
| 바로 위 | 0개 (bowl 0.38, cup 0.27로 오인) |

## 5. 인터페이스 변경
- 없음. `count_items(frame) -> {"cup": int, "bottle": int}`는 기획서 그대로
- 추가된 선택 인자: `count_items(frame, conf=0.4, model=None)`, `detect(frame, conf, model, **kwargs)` (기존 호출 방식은 그대로 동작)

## 6. 문제와 해결
| 문제 | 원인 | 해결 |
|---|---|---|
| Jetson에서 `CUDA error: no kernel image is available` | 계정에 깔린 torch 2.14.1+cu126은 서버 GPU(sm_80/90)용이라 Orin(sm_87) 실행 코드가 없음. `torch.cuda.is_available()`은 True라 처음에 놓침 | 공용 torch는 그대로 두고 개인 venv에 Jetson용 torch 2.10(sm_87) 설치, 실제 GPU 연산으로 확인 |
| `libcudss.so.0` 없음 | Jetson용 torch 2.10이 cuDSS를 요구 | NVIDIA cuDSS 0.7.1 Tegra 패키지 설치 (추가만, 기존 패키지 변경 0) |
| INT8 export 실패: `No module named 'onnx'` | 자동 설치 목록의 `onnxruntime-gpu`가 PyPI에 aarch64용이 없어 전체 설치 실패 | onnx, onnxslim, Jetson용 onnxruntime-gpu 휠을 직접 설치 |
| `A module compiled using NumPy 1.x cannot be run in NumPy 2.2.6` | Jetson용 onnxruntime-gpu와 시스템 matplotlib이 NumPy 1.x 기준 | NumPy 1.24.4로 맞추고, NumPy 2 이상만 받는 OpenCV 5.1 → 4.10.0.84, ml-dtypes 0.7 → 0.5.4로 조정. `pip check`로 우리 쪽 충돌 0건 확인 |
| 측정값이 조건마다 크게 다름 | 클럭 미고정, 4K 사진 축소 비용, 미리 정사각형으로 채우면 letterbox 생략 | `jetson_clocks` 고정 + 640x480 프레임 + `rect=False`로 측정 방식 정리 (1·2차 결과는 참고용으로 `vision/bench/`에 보관) |
| 위에서 찍으면 컵 인식 실패 | COCO 학습 사진 속 컵은 대부분 옆에서 찍힘 | 우리 컵·병을 위에서 찍은 데이터셋으로 전이학습 예정 (남은 일 참고) |

## 7. 남은 일
- [ ] 위에서 찍은 컵·병 데이터셋(100~200장) 구축·라벨링 → YOLO 전이학습 → 위 각도 인식 해결
- [ ] 위 데이터셋의 테스트셋으로 PyTorch / FP32 / FP16 / INT8 정확도(mAP) 비교. INT8은 그 데이터로 다시 보정
- [ ] PyTorch(.pt)만 클럭 고정 효과가 작았던 이유 확인 (27.5 → 26.1 ms, 엔진은 약 절반으로 감소)
- [ ] LLM과 함께 돌릴 때 메모리(jtop), 주문 수신 → LED 전체 루프 시간 측정 (통합 후)
- [ ] USB 카메라로 실시간 `count_items` 확인
