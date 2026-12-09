#!/usr/bin/env bash
# 전이학습한 best.pt를 TensorRT FP32 / FP16 / INT8 엔진으로 바꾼다 (Jetson에서, 저장소 루트에서 실행).
#
# 사용: bash vision/jetson/export_engines.sh <best.pt> <data.yaml> [출력 폴더]
#   예: bash vision/jetson/export_engines.sh vision/models/best.pt vision/datasets/serving5/data.yaml vision/models/v2
#
# - 세 엔진 모두 yolo export로 만든다. 그래야 엔진 안에 품목 이름표(main, drink ...)가 같이 저장되어
#   count_items가 이름으로 셀 수 있다 (trtexec로 만든 엔진은 이름표가 없다).
# - INT8은 data.yaml의 검증(val) 사진으로 보정한다 = 우리 소품 사진 기준으로 보정.
# - export는 .pt 옆에 중간 ONNX를 만들므로 정밀도마다 폴더를 나눈다 (서로 덮어쓰지 않게).
# - 시간: FP32·FP16 각 수 분, INT8 약 10~15분 (지난번 COCO 모델 기준 보정 81초 + 엔진 생성 603초)
set -euo pipefail

PT=${1:?best.pt 경로를 줄 것}
DATA=${2:?data.yaml 경로를 줄 것}
OUT=${3:-vision/models/v2}

[ -f "$PT" ] || { echo "없음: $PT"; exit 1; }
[ -f "$DATA" ] || { echo "없음: $DATA"; exit 1; }

for p in fp32 fp16 int8; do
  mkdir -p "$OUT/$p"
  cp "$PT" "$OUT/$p/best.pt"
done

echo "== FP32";  yolo export model="$OUT/fp32/best.pt" format=engine imgsz=640 batch=1 device=0
echo "== FP16";  yolo export model="$OUT/fp16/best.pt" format=engine imgsz=640 batch=1 device=0 half=True
echo "== INT8";  yolo export model="$OUT/int8/best.pt" format=engine imgsz=640 batch=1 device=0 int8=True data="$DATA"

ls -la "$OUT"/*/best.engine
