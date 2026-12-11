"""B2 가산점 정량 비교 실험: 카메라 단독 vs 로드셀 단독 vs 이종 센서 융합.

사용 예시:
  1) 기록된 실측 JSONL 평가 및 표/차트 생성:
     python3 -m experiments.eval_b2 \\
       --evaluate experiments/b2_template.jsonl \\
       --out experiments/results/b2

  2) Jetson + 실물 카메라/Arduino 로드셀로 시행 기록:
     python3 -m experiments.eval_b2 \\
       --record experiments/results/b2/b2_trials.jsonl \\
       --serial-port /dev/ttyACM0 \\
       --camera 0

  3) 하드웨어 없이 기록기 드라이런:
     python3 -m experiments.eval_b2 \\
       --record /tmp/b2_dryrun.jsonl \\
       --mock-hardware
"""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from guard.verifier import ExecutionGuard, VALID_STATES
from guard.weights import (
    WeightConfig,
    build_tray_inspection,
    compute_expected_weight,
    compute_mismatch,
    compute_tolerance,
    load_weight_config,
    normalize_counts,
)

MODES = ("vision_only", "weight_only", "fusion")

MODE_LABELS_KO = {
    "vision_only": "카메라 단독 (YOLO)",
    "weight_only": "로드셀 단독 (HX711)",
    "fusion": "이종 센서 융합 (YOLO + 로드셀)",
}

MODE_LABELS_EN = {
    "vision_only": "Camera Only\n(YOLO)",
    "weight_only": "Load Cell Only\n(HX711)",
    "fusion": "Sensor Fusion\n(Camera + Load Cell)",
}

SCENARIO_LABELS_KO = {
    "normal": "정상 서빙",
    "missing_item": "품목 누락",
    "extra_excluded": "제외 품목 혼입",
    "empty_vessel": "빈 용기(무게 이상)",
    "empty_drink": "빈 음료병(무게 이상)",
    "occluded_extra": "가려진 추가 품목",
    "light_mismatch": "경량 품목 오구성",
    "same_weight_swap": "유사 무게 맞교환",
}

SCENARIO_LABELS_EN = {
    "normal": "Normal",
    "missing_item": "Missing\nItem",
    "extra_excluded": "Extra\nExcluded",
    "empty_vessel": "Empty\nVessel",
    "empty_drink": "Empty\nDrink",
    "occluded_extra": "Occluded\nExtra",
    "light_mismatch": "Light-Item\nMismatch",
    "same_weight_swap": "Similar-Wt\nSwap",
}

DEFAULT_SET_COUNTS = {
    "main": 1,
    "drink": 1,
    "cup": 0,
    "soup": 1,
    "side_dish": 1,
}


@dataclass(frozen=True)
class B2Trial:
    trial_id: str
    scenario: str
    ordered: dict[str, int]
    vision: dict[str, int]
    weight_g: float
    ground_truth: str
    note: str = ""
    is_template: bool = False
    timestamp: str = ""


@dataclass(frozen=True)
class B2TrialResult:
    trial: B2Trial
    expected_g: float
    tolerance_g: float
    mismatch: list[str]
    predictions: dict[str, str]
    correct: dict[str, bool]


@dataclass(frozen=True)
class ModeMetrics:
    mode: str
    total: int
    exact_correct: int
    exact_accuracy: float
    fault_total: int
    fault_detected: int
    fault_recall: float
    false_pass_count: int
    false_pass_rate: float
    normal_total: int
    false_alarm_count: int
    false_alarm_rate: float


def predict_vision_only(
    ordered: Mapping[str, int],
    vision: Mapping[str, int],
    config: WeightConfig | None = None,
) -> tuple[str, list[str]]:
    """카메라(YOLO) 검출 개수만으로 pass / missing / extra를 판정한다."""
    cfg = config or load_weight_config()
    mismatches = compute_mismatch(ordered, vision, cfg.aliases)
    has_missing = False
    has_extra = False
    for entry in mismatches:
        parts = entry.split()
        if len(parts) >= 2:
            if parts[1].startswith("-"):
                has_missing = True
            elif parts[1].startswith("+"):
                has_extra = True
    if has_missing:
        return "missing", mismatches
    if has_extra:
        return "extra", mismatches
    return "pass", mismatches


def predict_weight_only(
    ordered: Mapping[str, int],
    weight_g: float,
    config: WeightConfig | None = None,
) -> tuple[str, float, float]:
    """로드셀(HX711) 무게만으로 pass / missing / extra를 판정한다."""
    cfg = config or load_weight_config()
    expected_g = compute_expected_weight(ordered, cfg)
    tolerance_g = compute_tolerance(expected_g, cfg)
    w = round(float(weight_g), 1)
    if w < expected_g - tolerance_g:
        return "missing", expected_g, tolerance_g
    if w > expected_g + tolerance_g:
        return "extra", expected_g, tolerance_g
    return "pass", expected_g, tolerance_g


def predict_fusion(
    order_id: str,
    ordered: Mapping[str, int],
    vision: Mapping[str, int],
    weight_g: float,
    config: WeightConfig | None = None,
) -> tuple[str, dict[str, Any]]:
    """실제 운영과 동일한 ExecutionGuard 교차검증(YOLO + 로드셀)으로 판정한다."""
    cfg = config or load_weight_config()
    inspection = build_tray_inspection(
        order_id=order_id,
        ordered=ordered,
        vision=vision,
        weight_g=weight_g,
        config=cfg,
    )
    guard = ExecutionGuard(enabled=True, weight_config=cfg)
    state, _reasons = guard.infer_actual_state(inspection)
    return state, inspection


def load_trials(path: str | Path) -> list[B2Trial]:
    """JSONL 파일에서 B2 실험 시행 레코드를 읽는다."""
    trials: list[B2Trial] = []
    file_path = Path(path)
    with file_path.open("r", encoding="utf-8") as fp:
        for line_no, raw in enumerate(fp, start=1):
            text = raw.strip()
            if not text or text.startswith("#"):
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{file_path}:{line_no} JSON 파싱 실패: {exc}") from exc

            gt = str(obj.get("ground_truth", "")).strip().lower()
            if gt not in VALID_STATES:
                raise ValueError(
                    f"{file_path}:{line_no} 잘못된 ground_truth={gt!r} (허용: {VALID_STATES})"
                )

            trials.append(
                B2Trial(
                    trial_id=str(obj.get("trial_id") or f"T{line_no:02d}"),
                    scenario=str(obj.get("scenario") or "unknown").strip(),
                    ordered={str(k): int(v) for k, v in obj["ordered"].items()},
                    vision={str(k): int(v) for k, v in obj["vision"].items()},
                    weight_g=float(obj["weight_g"]),
                    ground_truth=gt,
                    note=str(obj.get("note", "")),
                    is_template=bool(obj.get("is_template", False)),
                    timestamp=str(obj.get("timestamp", "")),
                )
            )

    if not trials:
        raise ValueError(f"평가할 시행 데이터가 비어 있습니다: {file_path}")
    return trials


def evaluate_trials(
    trials: Sequence[B2Trial],
    config: WeightConfig | None = None,
) -> list[B2TrialResult]:
    """모든 시행에 대해 3가지 센서 모드의 판정과 정오를 계산한다."""
    cfg = config or load_weight_config()
    results: list[B2TrialResult] = []
    for trial in trials:
        vis_pred, mismatches = predict_vision_only(trial.ordered, trial.vision, cfg)
        wt_pred, expected_g, tolerance_g = predict_weight_only(
            trial.ordered, trial.weight_g, cfg
        )
        fus_pred, _inspection = predict_fusion(
            trial.trial_id, trial.ordered, trial.vision, trial.weight_g, cfg
        )
        preds = {
            "vision_only": vis_pred,
            "weight_only": wt_pred,
            "fusion": fus_pred,
        }
        correct = {m: (preds[m] == trial.ground_truth) for m in MODES}
        results.append(
            B2TrialResult(
                trial=trial,
                expected_g=expected_g,
                tolerance_g=tolerance_g,
                mismatch=mismatches,
                predictions=preds,
                correct=correct,
            )
        )
    return results


def summarize_metrics(
    results: Sequence[B2TrialResult],
) -> tuple[dict[str, ModeMetrics], dict[str, dict[str, ModeMetrics]]]:
    """전체 및 시나리오별 정량 지표를 집계한다."""

    def _calc(subset: Sequence[B2TrialResult]) -> dict[str, ModeMetrics]:
        total = len(subset)
        out: dict[str, ModeMetrics] = {}
        for mode in MODES:
            exact_correct = sum(1 for r in subset if r.correct[mode])
            fault_rows = [r for r in subset if r.trial.ground_truth != "pass"]
            normal_rows = [r for r in subset if r.trial.ground_truth == "pass"]

            fault_total = len(fault_rows)
            fault_detected = sum(
                1 for r in fault_rows if r.predictions[mode] != "pass"
            )
            false_pass_count = fault_total - fault_detected

            normal_total = len(normal_rows)
            false_alarm_count = sum(
                1 for r in normal_rows if r.predictions[mode] != "pass"
            )

            out[mode] = ModeMetrics(
                mode=mode,
                total=total,
                exact_correct=exact_correct,
                exact_accuracy=(exact_correct / total * 100.0) if total else 0.0,
                fault_total=fault_total,
                fault_detected=fault_detected,
                fault_recall=(fault_detected / fault_total * 100.0) if fault_total else 0.0,
                false_pass_count=false_pass_count,
                false_pass_rate=(false_pass_count / fault_total * 100.0) if fault_total else 0.0,
                normal_total=normal_total,
                false_alarm_count=false_alarm_count,
                false_alarm_rate=(false_alarm_count / normal_total * 100.0) if normal_total else 0.0,
            )
        return out

    overall = _calc(results)

    scenario_order: list[str] = []
    grouped: dict[str, list[B2TrialResult]] = {}
    for r in results:
        sc = r.trial.scenario
        if sc not in grouped:
            scenario_order.append(sc)
            grouped[sc] = []
        grouped[sc].append(r)

    by_scenario = {sc: _calc(grouped[sc]) for sc in scenario_order}
    return overall, by_scenario


def write_summary_csv(
    out_path: Path,
    overall: Mapping[str, ModeMetrics],
    by_scenario: Mapping[str, Mapping[str, ModeMetrics]],
) -> None:
    """전체 및 시나리오별 지표를 CSV로 저장한다."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "scope",
        "mode",
        "total",
        "exact_correct",
        "exact_accuracy_pct",
        "fault_total",
        "fault_detected",
        "fault_recall_pct",
        "false_pass_count",
        "false_pass_rate_pct",
        "normal_total",
        "false_alarm_count",
        "false_alarm_rate_pct",
    ]
    with out_path.open("w", encoding="utf-8", newline="") as fp:
        writer = csv.DictWriter(fp, fieldnames=fieldnames)
        writer.writeheader()
        rows: list[tuple[str, Mapping[str, ModeMetrics]]] = [("overall", overall)]
        rows.extend(by_scenario.items())
        for scope, metric_map in rows:
            for mode in MODES:
                m = metric_map[mode]
                writer.writerow(
                    {
                        "scope": scope,
                        "mode": mode,
                        "total": m.total,
                        "exact_correct": m.exact_correct,
                        "exact_accuracy_pct": f"{m.exact_accuracy:.1f}",
                        "fault_total": m.fault_total,
                        "fault_detected": m.fault_detected,
                        "fault_recall_pct": f"{m.fault_recall:.1f}",
                        "false_pass_count": m.false_pass_count,
                        "false_pass_rate_pct": f"{m.false_pass_rate:.1f}",
                        "normal_total": m.normal_total,
                        "false_alarm_count": m.false_alarm_count,
                        "false_alarm_rate_pct": f"{m.false_alarm_rate:.1f}",
                    }
                )


def write_markdown_report(
    out_path: Path,
    source_path: Path,
    results: Sequence[B2TrialResult],
    overall: Mapping[str, ModeMetrics],
    by_scenario: Mapping[str, Mapping[str, ModeMetrics]],
    *,
    has_chart: bool,
) -> None:
    """최종 보고서/발표에 바로 넣을 수 있는 Markdown 요약 리포트를 생성한다."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    is_template = any(r.trial.is_template for r in results)

    lines: list[str] = [
        "# B2 이종 센서 융합 정량 비교 결과",
        "",
    ]
    if is_template:
        lines.extend(
            [
                "> **[주의: 예시 템플릿 데이터]** 이 리포트는 하드웨어 실측 전 파이프라인 검증용 템플릿 데이터로 생성되었습니다. 최종 보고서에는 실물 트레이 측정 JSONL로 다시 생성한 수치를 사용하세요.",
                "",
            ]
        )

    lines.extend(
        [
            f"- 입력 데이터: `{source_path}` (총 {len(results)}회 시행)",
            f"- 생성 시각: `{datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')}`",
            "",
            "## 1. 전체 성능 비교 (단일 센서 vs 융합)",
            "",
            "| 센서 구성 | 3클래스 정확도 (pass/missing/extra) | 이상 탐지 재현율 (Fault Recall) | 거짓 통과율 (False Pass) | 오경보율 (False Alarm) |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )

    for mode in MODES:
        m = overall[mode]
        fa_str = (
            f"{m.false_alarm_rate:.1f}% ({m.false_alarm_count}/{m.normal_total})"
            if m.normal_total
            else "-"
        )
        fr_str = (
            f"{m.fault_recall:.1f}% ({m.fault_detected}/{m.fault_total})"
            if m.fault_total
            else "-"
        )
        fp_str = (
            f"{m.false_pass_rate:.1f}% ({m.false_pass_count}/{m.fault_total})"
            if m.fault_total
            else "-"
        )
        lines.append(
            f"| {MODE_LABELS_KO[mode]} | **{m.exact_accuracy:.1f}%** ({m.exact_correct}/{m.total}) | {fr_str} | {fp_str} | {fa_str} |"
        )

    lines.extend(
        [
            "",
            "## 2. 시나리오별 정확도 비교",
            "",
            "| 시나리오 | 시행 수 | 카메라 단독 | 로드셀 단독 | 이종 센서 융합 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for sc, metric_map in by_scenario.items():
        label = SCENARIO_LABELS_KO.get(sc, sc)
        n = metric_map["fusion"].total
        v = metric_map["vision_only"]
        w = metric_map["weight_only"]
        f = metric_map["fusion"]
        lines.append(
            f"| {label} (`{sc}`) | {n} | {v.exact_accuracy:.1f}% ({v.exact_correct}/{n}) | {w.exact_accuracy:.1f}% ({w.exact_correct}/{n}) | **{f.exact_accuracy:.1f}%** ({f.exact_correct}/{n}) |"
        )

    if has_chart:
        lines.extend(
            [
                "",
                "## 3. 비교 차트",
                "",
                "![B2 Sensor Comparison](b2_comparison.png)",
            ]
        )

    lines.extend(
        [
            "",
            "## 4. 시행별 상세 판정 로그",
            "",
            "| ID | 시나리오 | 정답 | 기대무게±허용(g) | 실측무게(g) | 비전 차이 | 카메라 단독 | 로드셀 단독 | 융합 | 비고 |",
            "| --- | --- | :---: | ---: | ---: | --- | :---: | :---: | :---: | --- |",
        ]
    )
    for r in results:
        t = r.trial
        mm = ", ".join(r.mismatch) if r.mismatch else "-"
        def _fmt(mode: str) -> str:
            pred = r.predictions[mode]
            mark = "O" if r.correct[mode] else "X"
            return f"{pred} ({mark})"

        lines.append(
            f"| {t.trial_id} | {t.scenario} | `{t.ground_truth}` | "
            f"{r.expected_g:.1f}±{r.tolerance_g:.1f} | {t.weight_g:.1f} | {mm} | "
            f"{_fmt('vision_only')} | {_fmt('weight_only')} | **{_fmt('fusion')}** | {t.note} |"
        )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def generate_comparison_chart(
    out_path: Path,
    overall: Mapping[str, ModeMetrics],
    by_scenario: Mapping[str, Mapping[str, ModeMetrics]],
    *,
    is_template: bool = False,
) -> bool:
    """단일 센서 대비 이종 센서 융합 정확도 비교 PNG 차트를 생성한다."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        import numpy as np
    except ImportError:
        return False

    out_path.parent.mkdir(parents=True, exist_ok=True)

    colors = {
        "vision_only": "#3B82F6",  # Blue
        "weight_only": "#F59E0B",  # Amber
        "fusion": "#10B981",       # Emerald
    }

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(14.0, 5.8), gridspec_kw={"width_ratios": [1.0, 1.65]}
    )
    fig.patch.set_facecolor("white")

    # Panel 1: Overall 3-Class Accuracy & Fault Detection Recall
    x = np.arange(len(MODES))
    width = 0.35
    acc_vals = [overall[m].exact_accuracy for m in MODES]
    rec_vals = [overall[m].fault_recall for m in MODES]

    bars_acc = ax1.bar(
        x - width / 2,
        acc_vals,
        width,
        label="3-Class Accuracy",
        color=[colors[m] for m in MODES],
        edgecolor="#1F2937",
        linewidth=0.7,
    )
    bars_rec = ax1.bar(
        x + width / 2,
        rec_vals,
        width,
        label="Fault Recall",
        color=[colors[m] for m in MODES],
        alpha=0.45,
        hatch="//",
        edgecolor="#1F2937",
        linewidth=0.7,
    )

    for bar, m in zip(bars_acc, MODES):
        val = bar.get_height()
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            val + 1.8,
            f"{val:.1f}%\n({overall[m].exact_correct}/{overall[m].total})",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color="#111827",
        )
    for bar, m in zip(bars_rec, MODES):
        val = bar.get_height()
        ax1.text(
            bar.get_x() + bar.get_width() / 2,
            val + 1.8,
            f"{val:.1f}%",
            ha="center",
            va="bottom",
            fontsize=8.0,
            color="#374151",
        )

    ax1.set_xticks(x)
    ax1.set_xticklabels([MODE_LABELS_EN[m] for m in MODES], fontsize=9.5)
    ax1.set_ylim(0, 122)
    ax1.set_ylabel("Score (%)", fontsize=10, fontweight="bold")
    ax1.set_title("Overall Performance (B2)", fontsize=11.5, fontweight="bold", pad=28)
    ax1.grid(axis="y", linestyle="--", alpha=0.4)
    ax1.set_axisbelow(True)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.01),
        ncol=2,
        fontsize=8.5,
        frameon=False,
    )

    # Panel 2: Per-Scenario Accuracy Breakdown
    scenarios = list(by_scenario.keys())
    sx = np.arange(len(scenarios))
    sw = 0.27

    for idx, mode in enumerate(MODES):
        vals = [by_scenario[sc][mode].exact_accuracy for sc in scenarios]
        offset = (idx - 1) * sw
        label_short = {
            "vision_only": "Camera Only",
            "weight_only": "Load Cell Only",
            "fusion": "Fusion (YOLO + Load Cell)",
        }[mode]
        bars = ax2.bar(
            sx + offset,
            vals,
            sw * 0.92,
            label=label_short,
            color=colors[mode],
            edgecolor="#1F2937",
            linewidth=0.6,
        )
        for bar, v in zip(bars, vals):
            ax2.text(
                bar.get_x() + bar.get_width() / 2,
                v + 2.0,
                f"{v:.0f}%",
                ha="center",
                va="bottom",
                fontsize=7.2,
                fontweight="bold" if mode == "fusion" else "normal",
                color="#111827",
            )

    ax2.set_xticks(sx)
    ax2.set_xticklabels(
        [SCENARIO_LABELS_EN.get(sc, sc) for sc in scenarios],
        fontsize=9.0,
    )
    ax2.set_ylim(0, 122)
    ax2.set_ylabel("3-Class Accuracy (%)", fontsize=10, fontweight="bold")
    ax2.set_title("Per-Scenario Accuracy Breakdown", fontsize=11.5, fontweight="bold", pad=28)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.set_axisbelow(True)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(
        loc="lower center",
        bbox_to_anchor=(0.5, 1.01),
        ncol=3,
        fontsize=8.5,
        frameon=False,
    )

    title = "Multi-Sensor Fusion vs. Single-Sensor Evaluation (Camera + HX711 Load Cell)"
    if is_template:
        fig.suptitle(
            f"{title}\n[TEMPLATE SAMPLE DATA — REPLACE WITH PHYSICAL MEASUREMENTS]",
            fontsize=11.5,
            fontweight="bold",
            color="#B91C1C",
            y=0.98,
        )
        plt.tight_layout(rect=(0, 0, 1, 0.89))
    else:
        fig.suptitle(title, fontsize=12.5, fontweight="bold", color="#111827", y=0.97)
        plt.tight_layout(rect=(0, 0, 1, 0.91))

    fig.savefig(out_path, dpi=180)
    plt.close(fig)
    return True


def parse_ordered_spec(spec: str, config: WeightConfig | None = None) -> dict[str, int]:
    """대화형 기록기에서 'side_dish=0,cup=2' 또는 JSON 문자열을 주문 딕셔너리로 변환한다."""
    cfg = config or load_weight_config()
    text = spec.strip()
    if not text:
        return dict(DEFAULT_SET_COUNTS)
    if text.startswith("{"):
        raw = json.loads(text)
        return normalize_counts({str(k): int(v) for k, v in raw.items()}, cfg.aliases)
    counts = dict(DEFAULT_SET_COUNTS)
    for token in text.split(","):
        part = token.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"주문 변경 형식 오류 (예: side_dish=0,cup=2): {part!r}")
        k, v = part.split("=", 1)
        norm_k = normalize_counts({k.strip(): 1}, cfg.aliases)
        key = next(iter(norm_k))
        counts[key] = int(v.strip())
    return counts


def run_evaluate(
    input_path: Path,
    out_dir: Path,
    weights_path: Path | None = None,
) -> tuple[dict[str, ModeMetrics], dict[str, dict[str, ModeMetrics]], bool]:
    """평가 실행 및 CSV/Markdown/PNG 산출물 생성."""
    cfg = load_weight_config(weights_path)
    trials = load_trials(input_path)
    results = evaluate_trials(trials, cfg)
    overall, by_scenario = summarize_metrics(results)

    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path = out_dir / "b2_summary.csv"
    md_path = out_dir / "b2_report.md"
    png_path = out_dir / "b2_comparison.png"

    is_template = any(t.is_template for t in trials)
    has_chart = generate_comparison_chart(
        png_path, overall, by_scenario, is_template=is_template
    )
    write_summary_csv(csv_path, overall, by_scenario)
    write_markdown_report(
        md_path,
        input_path,
        results,
        overall,
        by_scenario,
        has_chart=has_chart,
    )
    return overall, by_scenario, has_chart


def run_record(
    output_path: Path,
    *,
    serial_port: str | None,
    camera: int,
    conf: float,
    mock_hardware: bool,
    weights_path: Path | None = None,
) -> None:
    """실물(또는 가상) 센서 값을 읽어 B2 실험 JSONL을 대화형으로 기록한다."""
    from orchestrator.serial_bridge import ArduinoSerialBridge, MockHardwareBridge
    from orchestrator.vision_bridge import CameraVisionBridge, MockVisionBridge

    cfg = load_weight_config(weights_path)
    if mock_hardware:
        hw = MockHardwareBridge(weight_g=1017.0)
        vis = MockVisionBridge(counts=DEFAULT_SET_COUNTS)
        print("[B2 Record] --mock-hardware 모드로 시작합니다.")
    else:
        if not serial_port:
            raise ValueError("실물 기록 시 --serial-port (예: /dev/ttyACM0)가 필요합니다.")
        hw = ArduinoSerialBridge(serial_port)
        vis = CameraVisionBridge(camera=camera, conf=conf)
        print(f"[B2 Record] Arduino({serial_port}) + Camera({camera}) 연결 완료.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    existing = 0
    if output_path.exists():
        existing = sum(
            1 for line in output_path.read_text(encoding="utf-8").splitlines() if line.strip()
        )

    trial_num = existing + 1
    try:
        print(
            "시나리오 키 예시: normal | missing_item | extra_excluded | "
            "empty_drink | occluded_extra | same_weight_swap (종료: q)"
        )
        while True:
            scenario = input(f"\n[시행 T{trial_num:02d}] 시나리오 (q 종료): ").strip()
            if scenario.lower() in {"q", "quit", "exit"}:
                break
            if not scenario:
                scenario = "normal"

            gt = input("정답 상태 [pass/missing/extra] (기본 pass): ").strip().lower() or "pass"
            if gt not in VALID_STATES:
                print(f"잘못된 상태입니다: {gt} (허용: {VALID_STATES})")
                continue

            order_spec = input(
                "주문 변경 (기본 5종 1개씩, 예: side_dish=0,cup=2): "
            ).strip()
            try:
                ordered = parse_ordered_spec(order_spec, cfg)
            except Exception as exc:
                print(f"주문 파싱 실패: {exc}")
                continue

            if mock_hardware:
                raw_w = input("가상 무게(g) 입력 (Enter=1017.0): ").strip()
                if raw_w:
                    hw.weight_g = float(raw_w)

            input("트레이를 세팅하고 Enter를 누르면 카메라+로드셀 값을 측정합니다...")
            vision_counts = vis.count_items()
            weight_g = hw.read_weight_g()

            vis_pred, mm = predict_vision_only(ordered, vision_counts, cfg)
            wt_pred, exp_g, tol_g = predict_weight_only(ordered, weight_g, cfg)
            fus_pred, _ = predict_fusion(
                f"T{trial_num:02d}", ordered, vision_counts, weight_g, cfg
            )

            print(
                f"  -> YOLO={vision_counts} (차이={mm}) | 무게={weight_g:.1f}g "
                f"(기대={exp_g:.1f}±{tol_g:.1f}g)"
            )
            print(
                f"  -> 판정: 카메라단독={vis_pred}, 로드셀단독={wt_pred}, 융합={fus_pred} (정답={gt})"
            )

            note = input("메모 (선택): ").strip()
            confirm = input("이 시행을 저장할까요? [Y/n]: ").strip().lower()
            if confirm in {"n", "no"}:
                print("  -> 저장 취소.")
                continue

            record = {
                "trial_id": f"T{trial_num:02d}",
                "scenario": scenario,
                "ordered": ordered,
                "vision": vision_counts,
                "weight_g": round(float(weight_g), 1),
                "ground_truth": gt,
                "note": note,
                "is_template": False,
                "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            }
            with output_path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"  -> 저장 완료: {output_path} (T{trial_num:02d})")
            trial_num += 1
    finally:
        hw.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="B2 이종 센서 융합(카메라 + 로드셀) 정량 비교 평가 및 데이터 기록기"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--evaluate",
        type=Path,
        help="평가할 시행 JSONL 경로 (예: experiments/b2_template.jsonl)",
    )
    group.add_argument(
        "--record",
        type=Path,
        help="실물 센서로 시행을 대화형 기록할 출력 JSONL 경로",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("experiments/results/b2"),
        help="--evaluate 산출물(CSV/MD/PNG) 저장 디렉터리 (기본: experiments/results/b2)",
    )
    parser.add_argument(
        "--weights",
        type=Path,
        default=None,
        help="커스텀 weights.json 경로 (미지정 시 guard/weights.json)",
    )
    parser.add_argument(
        "--serial-port",
        type=str,
        default=None,
        help="--record 실물 Arduino 시리얼 포트 (예: /dev/ttyACM0)",
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=0,
        help="--record 웹캠 인덱스 (기본: 0)",
    )
    parser.add_argument(
        "--conf",
        type=float,
        default=0.4,
        help="--record YOLO confidence 임계값 (기본: 0.4)",
    )
    parser.add_argument(
        "--mock-hardware",
        action="store_true",
        help="--record 시 하드웨어 없이 가상 브리지로 드라이런",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.evaluate is not None:
        overall, _by_scenario, has_chart = run_evaluate(
            args.evaluate, args.out, weights_path=args.weights
        )
        print(f"[B2 Evaluate] 입력: {args.evaluate}")
        for mode in MODES:
            m = overall[mode]
            print(
                f"  - {MODE_LABELS_KO[mode]}: 정확도 {m.exact_accuracy:.1f}% "
                f"({m.exact_correct}/{m.total}), 이상 재현율 {m.fault_recall:.1f}% "
                f"({m.fault_detected}/{m.fault_total})"
            )
        print(f"  -> CSV: {args.out / 'b2_summary.csv'}")
        print(f"  -> MD : {args.out / 'b2_report.md'}")
        if has_chart:
            print(f"  -> PNG: {args.out / 'b2_comparison.png'}")
        else:
            print("  -> PNG: matplotlib 미설치로 생략됨")
        return 0

    run_record(
        args.record,
        serial_port=args.serial_port,
        camera=args.camera,
        conf=args.conf,
        mock_hardware=args.mock_hardware,
        weights_path=args.weights,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
