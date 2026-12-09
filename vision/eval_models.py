"""eval_models: 모델 파일(.pt / .engine)별로 시험 사진에서 정확도를 잰다.

두 가지를 잰다.
  1. mAP50, mAP50-95: 박스 위치와 이름이 얼마나 맞는지 (YOLO 표준 지표, 품목별 포함)
  2. 개수 정확도: count_items가 사진마다 낸 개수가 라벨의 개수와 전부 같은 사진의 비율.
     우리 시스템이 실제로 쓰는 값이라 이걸 같이 본다.

정밀도(FP32/FP16/INT8)별로 정확도가 얼마나 떨어지는지 비교할 때 쓴다 (속도는 bench_yolo.py).

실행 예 (저장소 루트):
    python -m vision.eval_models --data datasets/serving5/data.yaml --split test \\
        --models vision/models/v2/best.pt vision/models/v2/fp16/best.engine
"""
import argparse
import csv
import os
from datetime import datetime
from pathlib import Path

import cv2
import yaml
from ultralytics import YOLO

from vision.count_items import DEFAULT_CONF, count_items

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def load_split(data_yaml, split):
    """data.yaml에서 split(train/val/test) 사진 목록과 클래스 이름을 읽는다."""
    data_yaml = Path(data_yaml)
    cfg = yaml.safe_load(data_yaml.read_text(encoding="utf-8"))
    root = Path(cfg.get("path") or data_yaml.parent)
    if not root.is_absolute():
        root = (data_yaml.parent / root).resolve()
    img_dir = root / cfg[split]
    names = cfg["names"]
    names = {int(k): v for k, v in names.items()} if isinstance(names, dict) else dict(enumerate(names))
    images = sorted(p for p in img_dir.iterdir() if p.suffix.lower() in IMAGE_EXTS)
    return images, names


def true_counts(image_path, names):
    """사진의 라벨 파일(.../labels/.../이름.txt)에서 품목별 개수를 센다."""
    parts = list(image_path.parts)
    i = len(parts) - 1 - parts[::-1].index("images")
    parts[i] = "labels"
    label = Path(*parts).with_suffix(".txt")
    counts = {n: 0 for n in names.values()}
    if label.exists():
        for line in label.read_text(encoding="utf-8").splitlines():
            if line.strip():
                counts[names[int(line.split()[0])]] += 1
    return counts


def count_accuracy(model, images, names, conf):
    """개수가 전부 맞은 사진 비율, 품목별 평균 오차, 틀린 사진 목록."""
    exact, abs_err, wrong = 0, {n: 0 for n in names.values()}, []
    for img in images:
        truth = true_counts(img, names)
        pred = count_items(cv2.imread(str(img)), conf=conf, model=model)
        if all(pred.get(n, 0) == truth[n] for n in truth):
            exact += 1
        else:
            wrong.append((img.name, truth, pred))
        for n in truth:
            abs_err[n] += abs(pred.get(n, 0) - truth[n])
    k = max(1, len(images))
    return exact / k, {n: e / k for n, e in abs_err.items()}, wrong


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True, help="데이터셋 data.yaml")
    p.add_argument("--models", nargs="+", required=True)
    p.add_argument("--split", default="test")
    p.add_argument("--conf", type=float, default=DEFAULT_CONF, help="개수 셀 때 확신도 기준")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--device", default=None, help="예: 0 (GPU), cpu")
    p.add_argument("--note", default="")
    p.add_argument("--out", default="vision/bench")
    args = p.parse_args()

    images, names = load_split(args.data, args.split)
    print(f"[시험 사진] {args.split} {len(images)}장, 품목 {list(names.values())}")
    rows = []
    for path in args.models:
        print(f"\n== {path}")
        val_model = YOLO(path, task="detect")
        m = val_model.val(data=args.data, split=args.split, imgsz=args.imgsz, batch=1,
                          device=args.device, plots=False, verbose=False,
                          project=os.path.abspath(os.path.join(args.out, "val_runs")), name="val")
        # 시험 사진에 없는 품목은 YOLO가 전체 평균으로 채워 두므로 빈칸으로 바꾼다
        seen = {int(c) for c in m.box.ap_class_index}
        per_class = {names[int(c)]: (round(float(m.box.maps[int(c)]), 4) if int(c) in seen else "")
                     for c in names}
        pred_model = YOLO(path, task="detect")     # val이 바꿔 둔 설정과 섞이지 않게 따로 연다
        acc, err, wrong = count_accuracy(pred_model, images, names, args.conf)
        print(f"  mAP50 {m.box.map50:.3f}  mAP50-95 {m.box.map:.3f}  개수 정확도 {acc:.1%}")
        print(f"  품목별 mAP50-95 {per_class}")
        print(f"  품목별 평균 개수 오차 {({k: round(v, 3) for k, v in err.items()})}")
        for name, t, pr in wrong[:10]:
            print(f"    틀림 {name}: 정답 {t} / 예측 {pr}")
        rows.append({"model": path, "split": args.split, "images": len(images), "note": args.note,
                     "mAP50": round(float(m.box.map50), 4), "mAP50_95": round(float(m.box.map), 4),
                     "count_exact": round(acc, 4),
                     **{f"mAP50_95_{k}": v for k, v in per_class.items()},
                     **{f"count_err_{k}": round(v, 4) for k, v in err.items()}})

    os.makedirs(args.out, exist_ok=True)
    out = os.path.join(args.out, f"eval_{datetime.now():%Y%m%d_%H%M%S}.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
