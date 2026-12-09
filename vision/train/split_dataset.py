"""split_dataset: 라벨링한 사진 폴더를 YOLO 학습용 데이터셋(학습/검증/시험)으로 나눈다.

입력 폴더(--src)에는 사진과 같은 이름의 YOLO 라벨(.txt)이 있어야 한다.
  - 같은 폴더에 섞여 있어도 되고 (사진.jpg + 사진.txt)
  - images/, labels/ 하위 폴더로 나뉘어 있어도 된다 (Roboflow·Label Studio의 YOLO 내보내기 형식)
  - 라벨 한 줄: "클래스번호 x중심 y중심 너비 높이" (0~1 비율). 물건이 없는 사진은 빈 .txt

출력(--out):
  images/{train,val,test}/, labels/{train,val,test}/, data.yaml  (+ --zip 이면 같은 이름의 .zip)

실물 시험 사진을 따로 고정하고 싶으면 --test-src로 주면 된다. 그러면 --src는 학습/검증으로만 나뉜다.

예:
    python -m vision.train.split_dataset --src labeled/ --out datasets/serving5 --zip
    python -m vision.train.split_dataset --src synth_labeled/ --test-src real_test/ --out datasets/serving5 --zip
"""
import argparse
import random
import shutil
from pathlib import Path

DEFAULT_NAMES = ["main", "drink", "cup", "soup", "side_dish"]   # docs/INTERFACE.md 5종, 순서 = 클래스 번호
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def find_pairs(src):
    """(사진 경로, 라벨 경로 또는 None) 목록."""
    src = Path(src)
    pairs = []
    for img in sorted(p for p in src.rglob("*") if p.suffix.lower() in IMAGE_EXTS):
        candidates = [img.with_suffix(".txt")]
        if "images" in img.parts:                   # .../images/a.jpg -> .../labels/a.txt
            parts = list(img.parts)
            i = len(parts) - 1 - parts[::-1].index("images")
            parts[i] = "labels"
            candidates.append(Path(*parts).with_suffix(".txt"))
        label = next((c for c in candidates if c.exists()), None)
        pairs.append((img, label))
    return pairs


def check_label(path, n_classes):
    """라벨 형식 검사. 문제 목록을 돌려준다 (없으면 빈 목록)."""
    problems = []
    for no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        v = line.split()
        if len(v) != 5:
            problems.append(f"{path.name}:{no} 값이 5개가 아님")
            continue
        try:
            c, nums = int(v[0]), [float(x) for x in v[1:]]
        except ValueError:
            problems.append(f"{path.name}:{no} 숫자가 아님")
            continue
        if not 0 <= c < n_classes:
            problems.append(f"{path.name}:{no} 클래스 번호 {c}가 범위(0~{n_classes - 1}) 밖")
        if not all(0 <= x <= 1 for x in nums):
            problems.append(f"{path.name}:{no} 좌표가 0~1 밖 (픽셀 좌표로 내보낸 것 아닌지 확인)")
    return problems


def collect(src, n_classes):
    pairs = find_pairs(src)
    ok = [(i, l) for i, l in pairs if l is not None]
    missing = [i for i, l in pairs if l is None]
    if missing:
        print(f"[경고] 라벨 없는 사진 {len(missing)}장은 뺀다 (물건 없는 사진이면 빈 .txt를 만들 것): "
              + ", ".join(p.name for p in missing[:5]) + (" ..." if len(missing) > 5 else ""))
    problems = [p for _, l in ok for p in check_label(l, n_classes)]
    if problems:
        raise SystemExit("라벨 오류:\n  " + "\n  ".join(problems[:20]))
    return ok


def copy_split(pairs, out, split):
    (out / "images" / split).mkdir(parents=True, exist_ok=True)
    (out / "labels" / split).mkdir(parents=True, exist_ok=True)
    for img, label in pairs:
        stem = img.stem
        k = 1
        while (out / "images" / split / f"{stem}{img.suffix.lower()}").exists():   # 이름이 겹치면 번호를 붙인다
            stem = f"{img.stem}_{k}"
            k += 1
        shutil.copy2(img, out / "images" / split / f"{stem}{img.suffix.lower()}")
        shutil.copy2(label, out / "labels" / split / f"{stem}.txt")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--src", required=True, help="라벨링한 사진 폴더")
    p.add_argument("--out", required=True, help="만들 데이터셋 폴더")
    p.add_argument("--test-src", help="시험용으로 고정할 사진 폴더 (예: 실물 사진)")
    p.add_argument("--val", type=float, default=0.15, help="검증 비율")
    p.add_argument("--test", type=float, default=0.15, help="시험 비율 (--test-src를 주면 무시)")
    p.add_argument("--names", nargs="+", default=DEFAULT_NAMES, help="클래스 이름 (순서 = 번호)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--zip", action="store_true", help="Colab에 올리기 쉽게 zip도 만든다")
    args = p.parse_args()

    out = Path(args.out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} 폴더가 비어 있지 않다. 다른 이름을 쓰거나 먼저 지울 것")
    n = len(args.names)

    pairs = collect(args.src, n)
    random.Random(args.seed).shuffle(pairs)
    if args.test_src:
        test = collect(args.test_src, n)
        n_val = max(1, round(len(pairs) * args.val))
        val, train = pairs[:n_val], pairs[n_val:]
    else:
        n_val = max(1, round(len(pairs) * args.val))
        n_test = max(1, round(len(pairs) * args.test))
        val, test, train = pairs[:n_val], pairs[n_val:n_val + n_test], pairs[n_val + n_test:]
    if not train:
        raise SystemExit("학습용 사진이 0장이다. 사진을 더 넣을 것")

    for split, items in (("train", train), ("val", val), ("test", test)):
        copy_split(items, out, split)

    # path를 적지 않으면 YOLO가 data.yaml이 있는 폴더를 기준으로 찾는다 -> 폴더째 옮겨도 동작
    lines = ["train: images/train", "val: images/val", "test: images/test", "", "names:"]
    lines += [f"  {i}: {name}" for i, name in enumerate(args.names)]
    (out / "data.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    counts = {name: 0 for name in args.names}
    for _, label in train + val + test:
        for line in label.read_text(encoding="utf-8").split("\n"):
            if line.strip():
                counts[args.names[int(line.split()[0])]] += 1
    print(f"학습 {len(train)}장 / 검증 {len(val)}장 / 시험 {len(test)}장 -> {out}")
    print("품목별 박스 수:", counts)
    if args.zip:
        z = shutil.make_archive(str(out), "zip", root_dir=out)
        print("zip:", z)


if __name__ == "__main__":
    main()
