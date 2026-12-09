"""품목별 기준 무게표, 무료/유료 권한 설정, 허용오차, inspect_tray 결과 생성 유틸리티."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

DEFAULT_CONFIG_PATH = Path(__file__).with_name("weights.json")


@dataclass(frozen=True)
class WeightConfig:
    item_weights_g: dict[str, float] = field(
        default_factory=lambda: {
            "main": 350.0,
            "drink": 500.0,
            "cup": 150.0,
            "soup": 250.0,
            "side_dish": 120.0,
            "bowl": 250.0,
        }
    )
    free_addable_items: frozenset[str] = field(
        default_factory=lambda: frozenset({"cup", "soup", "side_dish", "bowl"})
    )
    customer_max_qty: dict[str, int] = field(
        default_factory=lambda: {"cup": 2, "soup": 2, "side_dish": 2, "bowl": 2}
    )
    customer_max_delta_per_request: int = 1
    aliases: dict[str, str] = field(default_factory=dict)
    min_tolerance_g: float = 30.0
    tolerance_ratio: float = 0.05
    measured_std_g: float | None = None
    std_multiplier: float = 3.0


def load_weight_config(path: str | Path | None = None) -> WeightConfig:
    """JSON 파일에서 품목별 기준 무게, 무료/유료 추가 정책, 허용오차 설정을 불러온다."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    with config_path.open("r", encoding="utf-8") as fp:
        data = json.load(fp)
    free_items = frozenset(
        str(item).strip().lower()
        for item in data.get("free_addable_items", ["cup", "soup", "side_dish", "bowl"])
    )
    max_qty = {
        str(k).strip().lower(): int(v)
        for k, v in data.get(
            "customer_max_qty", {"cup": 2, "soup": 2, "side_dish": 2, "bowl": 2}
        ).items()
    }
    return WeightConfig(
        item_weights_g={k: float(v) for k, v in data["item_weights_g"].items()},
        free_addable_items=free_items,
        customer_max_qty=max_qty,
        customer_max_delta_per_request=int(
            data.get("customer_max_delta_per_request", 1)
        ),
        aliases={str(k).lower(): str(v) for k, v in data.get("aliases", {}).items()},
        min_tolerance_g=float(data.get("min_tolerance_g", 30.0)),
        tolerance_ratio=float(data.get("tolerance_ratio", 0.05)),
        measured_std_g=(
            float(data["measured_std_g"])
            if data.get("measured_std_g") is not None
            else None
        ),
        std_multiplier=float(data.get("std_multiplier", 3.0)),
    )


def normalize_item_name(name: str, aliases: Mapping[str, str] | None = None) -> str:
    """별칭(예: bottle, 생수, 물컵, 반찬)을 표준 품목 키로 정규화한다."""
    key = name.strip().lower()
    if aliases and key in aliases:
        return aliases[key]
    return key


def normalize_counts(
    counts: Mapping[str, int], aliases: Mapping[str, str] | None = None
) -> dict[str, int]:
    """품목 수량 딕셔너리의 키를 정규화하고 같은 키를 합산한다."""
    normalized: dict[str, int] = {}
    for raw_name, qty in counts.items():
        canonical = normalize_item_name(raw_name, aliases)
        normalized[canonical] = normalized.get(canonical, 0) + int(qty)
    return normalized


def compute_expected_weight(
    ordered: Mapping[str, int], config: WeightConfig | None = None
) -> float:
    """주문 수량과 무게표로 기대 무게(g)를 계산한다."""
    cfg = config or load_weight_config()
    norm_ordered = normalize_counts(ordered, cfg.aliases)
    total = 0.0
    for item, qty in norm_ordered.items():
        if qty < 0:
            raise ValueError(f"주문 수량은 음수일 수 없습니다: {item}={qty}")
        if qty == 0:
            continue
        if item not in cfg.item_weights_g:
            raise KeyError(f"무게표에 없는 품목입니다: {item}")
        total += cfg.item_weights_g[item] * qty
    return round(total, 1)


def compute_tolerance(
    expected_g: float, config: WeightConfig | None = None
) -> float:
    """허용오차(g) = max(최소 허용오차, 기대 무게 비율, 3*표준편차)."""
    cfg = config or load_weight_config()
    candidates = [cfg.min_tolerance_g, expected_g * cfg.tolerance_ratio]
    if cfg.measured_std_g is not None:
        candidates.append(cfg.measured_std_g * cfg.std_multiplier)
    return round(max(candidates), 1)


def compute_mismatch(
    ordered: Mapping[str, int],
    vision: Mapping[str, int],
    aliases: Mapping[str, str] | None = None,
) -> list[str]:
    """주문 수량과 비전 검출 수량의 차이를 ['side_dish +1', 'cup -1'] 형식으로 반환한다."""
    norm_ordered = normalize_counts(ordered, aliases)
    norm_vision = normalize_counts(vision, aliases)
    all_items = sorted(set(norm_ordered) | set(norm_vision))
    mismatches: list[str] = []
    for item in all_items:
        diff = norm_vision.get(item, 0) - norm_ordered.get(item, 0)
        if diff > 0:
            mismatches.append(f"{item} +{diff}")
        elif diff < 0:
            mismatches.append(f"{item} {diff}")
    return mismatches


def build_tray_inspection(
    order_id: str,
    ordered: Mapping[str, int],
    vision: Mapping[str, int],
    weight_g: float,
    config: WeightConfig | None = None,
) -> dict[str, Any]:
    """inspect_tray(order_id) 표준 반환 JSON 딕셔너리를 생성한다."""
    cfg = config or load_weight_config()
    norm_ordered = normalize_counts(ordered, cfg.aliases)
    norm_vision = normalize_counts(vision, cfg.aliases)

    for key in set(norm_ordered) | set(norm_vision):
        norm_ordered.setdefault(key, 0)
        norm_vision.setdefault(key, 0)

    expected_g = compute_expected_weight(norm_ordered, cfg)
    tolerance_g = compute_tolerance(expected_g, cfg)
    weight_val = round(float(weight_g), 1)
    weight_ok = abs(weight_val - expected_g) <= tolerance_g
    mismatch = compute_mismatch(norm_ordered, norm_vision)

    return {
        "order_id": order_id,
        "ordered": norm_ordered,
        "vision": norm_vision,
        "weight_g": weight_val,
        "expected_g": expected_g,
        "tolerance_g": tolerance_g,
        "weight_ok": weight_ok,
        "mismatch": mismatch,
    }
