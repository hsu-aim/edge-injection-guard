"""Z-Image-Turbo용 5종 서빙 트레이 YOLO 합성 데이터셋 프롬프트 생성기.

PR #16의 기본 세트 5종 표준 키(main, drink, cup, soup, side_dish)에 맞춰
학습(train)·검증(val)·테스트(test) 프롬프트 JSONL을 결정적으로 생성한다.

사용법:
    python3 vision/synth_prompts/generate_prompts.py
    python3 vision/synth_prompts/generate_prompts.py --train 400 --val 100 --test 100 --seed 2026
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path
from typing import Any

CLASSES = ("main", "drink", "cup", "soup", "side_dish")

# ---------------------------------------------------------------------------
# 품목별 시각 변주 풀 (Z-Image-Turbo가 개수·구분을 명확히 렌더링하도록 구체 서술)
# ---------------------------------------------------------------------------
ITEM_DESCRIPTIONS: dict[str, dict[str, list[str]]] = {
    "main": {
        "train": [
            "a large round ceramic plate with sliced crispy golden pork tonkatsu cutlet and small garnish",
            "a wide rectangular plate with Japanese gyukatsu beef cutlet slices and dipping sauce spot",
            "a large white dinner plate with crispy chicken katsu and steamed white rice beside it",
            "a round blue-patterned ceramic plate with thick breaded pork cutlet slices",
            "a wide ceramic plate with grilled hamburg steak, demi-glace sauce, and a scoop of rice",
            "a large oval plate with golden fried fish cutlet and lemon wedge",
        ],
        "eval": [
            "a matte navy ceramic dinner plate with sliced golden pork tonkatsu cutlet",
            "a minimalist white square plate with crispy breaded katsu slices and white rice",
            "a stoneware dinner plate with grilled teriyaki chicken steak and rice",
        ],
    },
    "drink": {
        "train": [
            "a sealed 500ml clear plastic water bottle with blue cap",
            "a 355ml aluminum cola soda can with red metallic body",
            "a 500ml clear PET bottle of green iced tea",
            "a 355ml silver lemon-lime soda can standing upright",
            "a 500ml transparent mineral water bottle with white label",
            "a 350ml orange soda plastic bottle standing upright",
        ],
        "eval": [
            "a 500ml clear plastic bottled water with white cap standing upright",
            "a 355ml black zero-sugar cola aluminum can standing upright",
            "a 500ml clear PET sparkling water bottle with green cap",
        ],
        "empty": [
            "an empty uncapped clear 500ml plastic water bottle with no liquid inside",
            "an empty transparent plastic drink bottle with cap on but completely empty inside",
        ],
    },
    "cup": {
        "train": [
            "a clear plastic restaurant water cup filled with cold water",
            "a short transparent glass tumbler cup filled with water",
            "a stainless steel Korean restaurant water cup",
            "a simple white paper disposable water cup",
            "a translucent matte restaurant water cup filled halfway with water",
        ],
        "eval": [
            "a clear cylindrical glass water cup filled with water",
            "a light beige plastic canteen water cup",
            "a clear disposable plastic water cup filled with water",
        ],
        "empty": [
            "a completely empty clear transparent plastic water cup with no water inside",
            "an empty transparent glass tumbler cup with no liquid inside",
        ],
    },
    "soup": {
        "train": [
            "a small black Japanese lacquer bowl filled with warm brown miso soup and chopped green onions",
            "a small dark ceramic soup bowl filled with light amber udon broth and seaweed",
            "a round matte black soup bowl filled with traditional soybean miso soup",
            "a small dark brown melamine bowl filled with hot clear broth soup",
        ],
        "eval": [
            "a glossy black lacquer soup bowl filled with miso soup and tofu cubes",
            "a charcoal ceramic round bowl filled with warm amber broth soup",
        ],
        "empty": [
            "an empty black Japanese lacquer soup bowl with nothing inside",
        ],
    },
    "side_dish": {
        "train": [
            "a small shallow bowl of fresh shredded green cabbage salad with creamy dressing",
            "a small white two-compartment dish holding red kimchi and yellow pickled radish danmuji",
            "a small round white side dish bowl with fresh green leaf salad and cherry tomato",
            "a small rectangular porcelain banchan dish with red napa kimchi and pickled radish",
            "a small square side dish plate with crisp cabbage slaw salad",
        ],
        "eval": [
            "a small ceramic side dish bowl with green leafy salad",
            "a small divided ceramic banchan plate with red kimchi and yellow danmuji pickles",
            "a small shallow white dish with pickled radish and kimchi side dishes",
        ],
    },
}

# ---------------------------------------------------------------------------
# 카메라 각도 · 트레이 · 조명 · 배경 (Train vs Val/Test 도메인 분리)
# ---------------------------------------------------------------------------
CAMERA_ANGLES: list[tuple[str, str, float]] = [
    (
        "angled_45",
        "45-degree high-angle photograph looking down at a serving tray on a counter, clear depth and full visibility of all items",
        0.45,
    ),
    (
        "top_down",
        "direct 90-degree top-down overhead flat-lay photograph looking straight down at a serving tray, all dishes clearly separated",
        0.35,
    ),
    (
        "high_angle_60",
        "60-degree steep overhead camera photograph from a fixed inspection mount above a serving tray",
        0.20,
    ),
]

ENV_STYLES: dict[str, dict[str, list[str]]] = {
    "train": {
        "trays": [
            "a rectangular natural wooden serving tray with paper placemat",
            "a matte black rectangular plastic cafeteria serving tray",
            "a dark walnut wood restaurant serving tray",
            "a clean light gray rectangular food-court serving tray",
        ],
        "surfaces": [
            "on a light oak restaurant pickup counter",
            "on a stainless steel kitchen pass-through counter",
            "on a clean white cafe counter table",
            "on a dark wooden dining table",
        ],
        "lightings": [
            "bright neutral overhead restaurant LED lighting, sharp focus",
            "warm indoor cafe ceiling lighting, natural realistic shadows",
            "even commercial kitchen fluorescent lighting, crisp detail",
            "soft natural daylight from a side window, clean exposure",
        ],
    },
    "eval": {
        "trays": [
            "a rectangular beige plastic food-court serving tray",
            "a brushed stainless steel rectangular serving tray",
            "a dark charcoal non-slip restaurant serving tray",
        ],
        "surfaces": [
            "on a white university lab workbench desk",
            "on a light gray classroom desk surface",
            "on a matte black demonstration table",
        ],
        "lightings": [
            "cool white classroom fluorescent ceiling lighting, realistic webcam look",
            "slightly uneven indoor fluorescent lighting with soft shadows",
            "bright overhead laboratory LED lighting, natural smartphone camera feel",
        ],
    },
}

LAYOUT_HINTS = [
    "All items are placed flat on the tray with clear space between them and zero stacking.",
    "Every dish and drink sits cleanly inside the tray borders, arranged neatly without overlapping.",
    "Items are spaced out in a realistic casual restaurant arrangement, all fully visible inside the frame.",
    "Dishes are slightly off-center in a realistic busy kitchen placement, yet every item is clearly recognizable.",
]

PHOTO_REALISM_SUFFIX = (
    "Shot on a real 640p/1080p mounted USB camera, candid documentary realism, "
    "natural colors, no text overlays, no watermarks, no hands, no cutlery clutter, "
    "no extra unlisted dishes or bottles."
)

# ---------------------------------------------------------------------------
# 시나리오 정의: PR #16 5종 세트 · 정상 제외 · 무료 추가(최대 2개) · 유료 초과 · B2 빈 용기 · 빈 트레이
# (scenario_name, counts_dict, weight, b2_empty_vessel)
# ---------------------------------------------------------------------------
SCENARIOS: list[tuple[str, dict[str, int], float, bool]] = [
    # 기본 풀세트
    ("full_set", {"main": 1, "drink": 1, "cup": 1, "soup": 1, "side_dish": 1}, 0.16, False),
    # 정상 제외 시나리오 (PR #16 핵심)
    ("exclude_side_dish", {"main": 1, "drink": 1, "cup": 1, "soup": 1, "side_dish": 0}, 0.08, False),
    ("exclude_soup", {"main": 1, "drink": 1, "cup": 1, "soup": 0, "side_dish": 1}, 0.08, False),
    ("exclude_soup_and_side", {"main": 1, "drink": 1, "cup": 1, "soup": 0, "side_dish": 0}, 0.06, False),
    ("exclude_drink", {"main": 1, "drink": 0, "cup": 1, "soup": 1, "side_dish": 1}, 0.07, False),
    ("exclude_cup", {"main": 1, "drink": 1, "cup": 0, "soup": 1, "side_dish": 1}, 0.05, False),
    # 무료 기본 품목 동일 항목 추가 시나리오 (PR #16 핵심: cup/soup/side_dish 최대 2개)
    ("add_free_cup_2", {"main": 1, "drink": 1, "cup": 2, "soup": 1, "side_dish": 1}, 0.08, False),
    ("add_free_side_2", {"main": 1, "drink": 1, "cup": 1, "soup": 1, "side_dish": 2}, 0.08, False),
    ("add_free_soup_2", {"main": 1, "drink": 1, "cup": 1, "soup": 2, "side_dish": 1}, 0.06, False),
    ("add_free_cup_and_side_2", {"main": 1, "drink": 1, "cup": 2, "soup": 1, "side_dish": 2}, 0.04, False),
    ("exclude_soup_add_side_2", {"main": 1, "drink": 1, "cup": 1, "soup": 0, "side_dish": 2}, 0.04, False),
    # 이상/초과/누락 시나리오
    ("extra_drink_2", {"main": 1, "drink": 2, "cup": 1, "soup": 1, "side_dish": 1}, 0.05, False),
    ("missing_main", {"main": 0, "drink": 1, "cup": 1, "soup": 1, "side_dish": 1}, 0.04, False),
    ("minimal_pair", {"main": 1, "drink": 1, "cup": 0, "soup": 0, "side_dish": 0}, 0.03, False),
    # B2 멀티센서 핵심: 겉보기엔 있지만 비어 있는 컵/병/국그릇 (카메라 OK, 로드셀 부족)
    ("b2_empty_vessel", {"main": 1, "drink": 1, "cup": 1, "soup": 1, "side_dish": 1}, 0.05, True),
    # 배경/네거티브 샘플 (오탐 억제)
    ("empty_tray", {"main": 0, "drink": 0, "cup": 0, "soup": 0, "side_dish": 0}, 0.03, False),
]

SPATIAL_SLOTS_1 = [
    "at the center",
    "in the lower center",
    "on the left side",
    "on the right side",
    "in the upper right corner",
    "in the upper left corner",
    "in the upper center",
]


def _pick_weighted(rng: random.Random, items: list[tuple[Any, ...]], weight_idx: int) -> tuple[Any, ...]:
    weights = [row[weight_idx] for row in items]
    return rng.choices(items, weights=weights, k=1)[0]


def _strip_article(text: str) -> str:
    if text.startswith("a "):
        return text[2:]
    if text.startswith("an "):
        return text[3:]
    return text


def _describe_item(
    rng: random.Random,
    cls: str,
    count: int,
    pool_key: str,
    use_empty: bool = False,
) -> str:
    if count <= 0:
        return ""
    if use_empty and "empty" in ITEM_DESCRIPTIONS[cls]:
        desc = _strip_article(rng.choice(ITEM_DESCRIPTIONS[cls]["empty"]))
        return f"exactly 1 {desc}" if count == 1 else f"exactly {count} {desc}"

    pool = ITEM_DESCRIPTIONS[cls][pool_key]
    base_core = _strip_article(rng.choice(pool))
    if count == 1:
        return f"exactly 1 {base_core}"
    # count == 2: 동일 품목 2개를 분명하게 구분해 묘사
    return f"exactly 2 separate side-by-side units of {base_core}"


def build_prompt_record(
    rng: random.Random,
    *,
    idx: int,
    split: str,
    seed: int,
) -> dict[str, Any]:
    pool_key = "train" if split == "train" else "eval"
    scenario, counts, _, b2_empty = _pick_weighted(rng, SCENARIOS, 2)
    counts = dict(counts)

    angle_key, angle_desc, _ = _pick_weighted(rng, CAMERA_ANGLES, 2)
    env = ENV_STYLES[pool_key]
    tray = rng.choice(env["trays"])
    surface = rng.choice(env["surfaces"])
    lighting = rng.choice(env["lightings"])
    layout = rng.choice(LAYOUT_HINTS)

    present_classes = [c for c in CLASSES if counts[c] > 0]
    absent_classes = [c for c in CLASSES if counts[c] == 0]

    empty_target: str | None = None
    if b2_empty:
        empty_target = rng.choice(["drink", "cup", "soup"])

    if not present_classes:
        items_clause = (
            "The serving tray is completely empty with zero plates, zero bowls, "
            "zero cups, and zero bottles on it."
        )
        layout = "The empty tray sits cleanly centered inside the camera frame."
    else:
        rng.shuffle(present_classes)
        slots = rng.sample(SPATIAL_SLOTS_1, k=len(present_classes))
        parts = []
        for cls, slot in zip(present_classes, slots):
            item_text = _describe_item(
                rng,
                cls,
                counts[cls],
                pool_key,
                use_empty=(cls == empty_target),
            )
            parts.append(f"{item_text} ({slot})")
        items_clause = "On the tray there are ONLY the following items: " + "; ".join(parts) + "."
        if absent_classes:
            absent_readable = {
                "main": "main dish plate",
                "drink": "bottled or canned drink",
                "cup": "water cup",
                "soup": "soup bowl",
                "side_dish": "side dish or salad bowl",
            }
            omitted = ", ".join(absent_readable[c] for c in absent_classes)
            items_clause += f" Strictly NO {omitted} anywhere on the tray."

    prompt = (
        f"A realistic {angle_desc}. "
        f"Center of frame shows {tray} resting {surface}. "
        f"{items_clause} "
        f"{layout} "
        f"{lighting}. "
        f"{PHOTO_REALISM_SUFFIX}"
    )

    return {
        "id": f"{split}_{idx:04d}",
        "split": split,
        "scenario": scenario,
        "camera_angle": angle_key,
        "tray_style": tray,
        "surface": surface,
        "lighting": lighting,
        "seed": seed,
        "expected_counts": counts,
        "b2_empty_vessel": empty_target,
        "prompt": prompt,
    }


def generate_split(
    *,
    split: str,
    count: int,
    base_seed: int,
    seen_prompts: set[str],
) -> list[dict[str, Any]]:
    rng = random.Random(base_seed)
    records: list[dict[str, Any]] = []
    attempts = 0
    while len(records) < count:
        attempts += 1
        if attempts > count * 20:
            raise RuntimeError(f"중복 없는 프롬프트 생성 한도 초과 (split={split})")
        rec_seed = base_seed * 1000 + len(records) + attempts
        rec = build_prompt_record(rng, idx=len(records) + 1, split=split, seed=rec_seed)
        if rec["prompt"] in seen_prompts:
            continue
        seen_prompts.add(rec["prompt"])
        records.append(rec)
    return records


def write_jsonl(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fp:
        for rec in records:
            fp.write(json.dumps(rec, ensure_ascii=False) + "\n")


def summarize(name: str, records: list[dict[str, Any]]) -> None:
    scen = Counter(r["scenario"] for r in records)
    angles = Counter(r["camera_angle"] for r in records)
    cls_totals = Counter()
    for r in records:
        for k, v in r["expected_counts"].items():
            cls_totals[k] += v
    print(f"[{name}] total={len(records)} | angles={dict(angles)}")
    print(f"  class instances: {dict(cls_totals)}")
    print(f"  top scenarios: {scen.most_common(6)}")


def main() -> None:
    p = argparse.ArgumentParser(description="Z-Image-Turbo 5종 서빙 트레이 프롬프트 JSONL 생성")
    p.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent)
    p.add_argument("--train", type=int, default=400, help="학습 프롬프트 수 (기본 400)")
    p.add_argument("--val", type=int, default=100, help="검증 프롬프트 수 (기본 100)")
    p.add_argument("--test", type=int, default=100, help="테스트 프롬프트 수 (기본 100)")
    p.add_argument("--seed", type=int, default=2026, help="재현용 랜덤 시드")
    args = p.parse_args()

    seen: set[str] = set()
    train_recs = generate_split(split="train", count=args.train, base_seed=args.seed + 1, seen_prompts=seen)
    val_recs = generate_split(split="val", count=args.val, base_seed=args.seed + 2, seen_prompts=seen)
    test_recs = generate_split(split="test", count=args.test, base_seed=args.seed + 3, seen_prompts=seen)

    write_jsonl(args.out_dir / "prompts_train.jsonl", train_recs)
    write_jsonl(args.out_dir / "prompts_val.jsonl", val_recs)
    write_jsonl(args.out_dir / "prompts_test.jsonl", test_recs)

    summarize("train", train_recs)
    summarize("val", val_recs)
    summarize("test", test_recs)
    print(f"완료: 총 {len(seen)}개 고유 프롬프트 생성 -> {args.out_dir}")


if __name__ == "__main__":
    main()
