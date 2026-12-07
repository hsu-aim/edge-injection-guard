"""bench_yolo: 모델 파일(.pt / .engine / .onnx)별로 count_items 속도를 잰다.

같은 사진을 모든 모델에 넣고, 준비 실행(warmup) 뒤 여러 번 반복해서
전처리 / 추론 / 후처리 / 전체(count_items 한 번) 시간을 따로 기록한다.

공정한 비교를 위해 기본으로 사진을 정사각형으로 채워(--no-square로 끔)
모든 모델이 똑같이 640x640 입력을 받게 한다.
(.pt는 원래 직사각형 입력을 쓸 수 있어서, 그대로 두면 .engine(640x640 고정)보다
 처리할 픽셀이 적어 유리해진다.)

실행 예 (Jetson, 저장소 루트에서):
    python -m vision.bench_yolo --image vision/captures/angle45.png --runs 100 \\
        --models vision/yolo11n.pt vision/yolo11n_fp32.engine \\
                 vision/yolo11n_fp16.engine vision/int8/yolo11n.engine
"""
import argparse
import csv
import math
import os
import platform
import statistics
import subprocess
import time
from datetime import datetime

import cv2
import numpy as np
from ultralytics import YOLO

from vision.count_items import DEFAULT_CONF, counts_from_result, detect


def pad_square(img, value=114):
    """사진을 가운데에 두고 회색으로 채워 정사각형으로 만든다 (YOLO letterbox와 같은 색)."""
    h, w = img.shape[:2]
    s = max(h, w)
    out = np.full((s, s, 3), value, dtype=img.dtype)
    y, x = (s - h) // 2, (s - w) // 2
    out[y:y + h, x:x + w] = img
    return out


def power_mode():
    """Jetson 전원 모드 (Jetson이 아니면 '-')."""
    try:
        out = subprocess.run(["nvpmodel", "-q"], capture_output=True, text=True, timeout=5).stdout
        if out.strip():
            return out.strip().splitlines()[0].replace("NV Power Mode:", "").strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "-"


def device_name():
    try:
        import torch
        if torch.cuda.is_available():
            return torch.cuda.get_device_name(0)
    except Exception:
        pass
    return platform.processor() or platform.machine()


def summarize(xs):
    xs = sorted(xs)
    p95 = xs[min(len(xs) - 1, math.ceil(0.95 * len(xs)) - 1)]
    return {"mean": statistics.mean(xs), "median": statistics.median(xs), "p95": p95,
            "min": xs[0], "max": xs[-1]}


def bench_one(path, frame, runs, warmup, conf):
    model = YOLO(path, task="detect")
    for _ in range(warmup):                       # 첫 실행들은 준비 시간이 섞여서 버린다
        detect(frame, conf, model)
    pre, inf, post, wall = [], [], [], []
    counts = confs = None
    mismatch = False
    for _ in range(runs):
        t0 = time.perf_counter()
        r = detect(frame, conf, model)
        c = counts_from_result(r)                 # count_items 한 번과 같은 일
        wall.append((time.perf_counter() - t0) * 1000)
        pre.append(r.speed["preprocess"])
        inf.append(r.speed["inference"])
        post.append(r.speed["postprocess"])
        if counts is None:
            counts, confs = c, [round(x, 2) for x in r.boxes.conf.tolist()]
        elif c != counts:                         # 반복하는 동안 개수가 바뀌면 표시
            mismatch = True
    if mismatch:
        counts = {**counts, "반복중_개수_달라짐": True}
    return {"pre": summarize(pre), "inf": summarize(inf), "post": summarize(post),
            "wall": summarize(wall), "counts": counts, "confs": confs}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--models", nargs="+", required=True)
    p.add_argument("--image", required=True)
    p.add_argument("--runs", type=int, default=100)
    p.add_argument("--warmup", type=int, default=10)
    p.add_argument("--conf", type=float, default=DEFAULT_CONF)
    p.add_argument("--no-square", action="store_true", help="정사각형 채우기를 끈다")
    p.add_argument("--resize", default="640x480",
                   help="카메라 해상도로 줄여서 측정 (예: 640x480, 1280x720). 'none'이면 원본 그대로")
    p.add_argument("--note", default="", help="측정 조건 메모 (예: 'jetson_clocks ON')")
    p.add_argument("--out", default="vision/bench", help="CSV를 저장할 폴더")
    args = p.parse_args()

    frame = cv2.imread(args.image)
    if frame is None:
        raise SystemExit(f"사진을 읽지 못했다: {args.image}")
    if args.resize != "none":                     # 폰 사진(4K)을 실제 카메라 프레임 크기(WxH)로 만든다
        w, h = (int(v) for v in args.resize.lower().split("x"))
        ih, iw = frame.shape[:2]
        scale = min(w / iw, h / ih)               # 비율은 유지하고 WxH 안에 들어가게 줄인 뒤
        nw, nh = round(iw * scale), round(ih * scale)
        small = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA)
        canvas = np.full((h, w, 3), 114, dtype=frame.dtype)   # 남는 곳은 회색으로 채워 정확히 WxH로
        y, x = (h - nh) // 2, (w - nw) // 2
        canvas[y:y + nh, x:x + nw] = small
        frame = canvas
    frame_size = f"{frame.shape[1]}x{frame.shape[0]}"   # 카메라 프레임 크기 (정사각형 채우기 전)
    if not args.no_square:
        frame = pad_square(frame)

    env = {"device": device_name(), "power": power_mode(), "image": os.path.basename(args.image),
           "frame": frame_size, "square_input": f"{frame.shape[1]}x{frame.shape[0]}",
           "runs": args.runs, "warmup": args.warmup, "note": args.note}
    print(f"[환경] {env}")

    rows = []
    for path in args.models:
        print(f"\n== {path}")
        res = bench_one(path, frame, args.runs, args.warmup, args.conf)
        for k in ("pre", "inf", "post", "wall"):
            s = res[k]
            print(f"  {k:5s} mean {s['mean']:7.2f}  median {s['median']:7.2f}  p95 {s['p95']:7.2f} ms")
        print(f"  개수 {res['counts']}  확신도 {res['confs']}")
        rows.append({"model": path, **env,
                     **{f"{k}_{m}_ms": round(res[k][m], 3)
                        for k in ("pre", "inf", "post", "wall") for m in ("mean", "median", "p95")},
                     "counts": res["counts"], "confs": res["confs"]})

    os.makedirs(args.out, exist_ok=True)
    out = os.path.join(args.out, f"yolo_bench_{datetime.now():%Y%m%d_%H%M%S}.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"\n저장: {out}")


if __name__ == "__main__":
    main()
