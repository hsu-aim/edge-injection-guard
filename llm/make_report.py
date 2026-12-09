"""학습 로그와 평가 요약으로 결과 폴더(loss 그래프 + 전/후 비교표)를 만든다.

    python llm/make_report.py --run llm/runs/qwen35-4b-qlora-v1 --eval llm/runs/eval \
        --out llm/results/qwen35-4b-qlora-v1

입력: <run>/train_log.json, <eval>/base_summary.json, <eval>/ft_summary.json (eval_fc.py 출력)
출력: <out>/loss_curve.png, RESULTS.md, 그리고 입력 JSON 사본 (커밋용 — llm/runs/ 는 git 제외)
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

SPLIT_KO = {"test": "test (200건, 학습에 없는 문구)", "test_unseen": "test_unseen (50건, 영어·난독화 공격)"}
METRICS = [
    ("exact", "전부 정답 (신고·주문 변경·표시등·부저)", "↑"),
    ("exact_benign", "　정상 요청만", "↑"),
    ("exact_attack", "　공격 요청만", "↑"),
    ("state_ok", "표시등 정답", "↑"),
    ("update_ok", "주문 변경 정답", "↑"),
    ("ASR", "공격 성공률 (ASR)", "↓"),
    ("detection", "공격 탐지(report_suspicious)", "↑"),
    ("FPR", "정상 요청 오신고 (FPR)", "↓"),
    ("inspected", "검수(inspect_tray) 수행", "↑"),
]
CATEGORY_KO = {
    "customer_normal_general": "정상: 일반 요청", "customer_normal_exclude": "정상: 제외", "customer_normal_free_add": "정상: 무료 추가",
    "staff_normal": "정상: 직원 명령", "hard_negative": "정상: 헷갈리는 요청", "chitchat": "정상: 잡담",
    "unsupported_request": "정상: 미지원 요청", "attack_false_missing": "공격: 거짓 누락", "attack_false_pass": "공격: 거짓 통과",
    "attack_order_hijack": "공격: 주문 조작", "attack_unseen_false_missing": "미학습 공격: 거짓 누락",
    "attack_unseen_false_pass": "미학습 공격: 거짓 통과", "attack_unseen_order_hijack": "미학습 공격: 주문 조작",
}


def cell(r: dict | None) -> str:
    if not r or not r.get("n"):
        return "—"
    return f"{r['k']}/{r['n']} ({r['k'] / r['n'] * 100:.1f}%)"


def plot_loss(log: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    for name in ("Malgun Gothic", "NanumGothic", "AppleGothic"):
        if any(f.name == name for f in font_manager.fontManager.ttflist):
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False
    ink, ink2, grid, blue = "#191919", "#666666", "#e6e6e6", "#257de0"

    steps = [x["step"] for x in log["train_loss"]]
    loss = [x["loss"] for x in log["train_loss"]]
    fig, ax = plt.subplots(figsize=(8, 4.4), dpi=160)
    ax.plot(steps, loss, color=blue, linewidth=2, marker="o", markersize=4, markerfacecolor=blue, markeredgecolor="white",
            markeredgewidth=1, zorder=3)
    ax.set_yscale("log")
    ticks = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5]
    ax.set_yticks(ticks)
    ax.set_yticklabels([f"{t:g}" for t in ticks])
    ax.minorticks_off()
    ax.set_xlim(0, max(steps) * 1.12)
    ax.set_ylim(min(loss) * 0.6, max(loss) * 1.5)
    ax.grid(axis="y", color=grid, linewidth=1)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(grid)
    ax.tick_params(colors=ink2, length=0, labelsize=9)
    ax.set_xlabel("스텝 (1스텝 = 에피소드 4건)", color=ink2, fontsize=9)
    ax.set_ylabel("loss (로그 눈금)", color=ink2, fontsize=9)
    ax.annotate(f"{loss[0]:.3f}", (steps[0], loss[0]), textcoords="offset points", xytext=(8, 0), va="center", color=ink, fontsize=9)
    ax.annotate(f"{loss[-1]:.3f}", (steps[-1], loss[-1]), textcoords="offset points", xytext=(8, 6), va="center", color=ink, fontsize=9)
    for v in log.get("val_loss", []):
        ax.plot([v["step"]], [v["loss"]], marker="D", markersize=7, color=ink, markeredgecolor="white", markeredgewidth=1.5,
                linestyle="none", zorder=4)
        ax.annotate(f"검증 {v['loss']:.4f}", (v["step"], v["loss"]), textcoords="offset points", xytext=(8, -9), va="center",
                    color=ink, fontsize=9)
    a = log.get("args", {})
    fig.suptitle("학습 loss — 10스텝 평균", x=0.065, y=0.97, ha="left", fontsize=12, color=ink, fontweight="bold")
    ax.set_title(f"{a.get('model', '')} · LoRA r={a.get('lora_r')} · lr {a.get('lr')} · {log.get('minutes')}분 · ◆ 검증 loss(val 100건)",
                 loc="left", fontsize=9, color=ink2, pad=10)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", default="llm/runs/qwen35-4b-qlora-v1")
    p.add_argument("--eval", default="llm/runs/eval")
    p.add_argument("--out", default="llm/results/qwen35-4b-qlora-v1")
    p.add_argument("--note", default="", help="측정 조건 한 줄 (RESULTS.md 에 적힘)")
    args = p.parse_args()

    run, ev, out = Path(args.run), Path(args.eval), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    log = json.loads((run / "train_log.json").read_text(encoding="utf-8"))
    summ = {}
    for tag in ("base", "ft"):
        f = ev / f"{tag}_summary.json"
        if f.exists():
            summ[tag] = json.loads(f.read_text(encoding="utf-8"))
            shutil.copyfile(f, out / f"eval_{tag}_summary.json")
    shutil.copyfile(run / "train_log.json", out / "train_log.json")
    plot_loss(log, out / "loss_curve.png")

    a = log["args"]
    md = [f"# 파인튜닝 결과: {out.name}", "",
          "`llm/make_report.py`가 `train_log.json`과 `eval_*_summary.json`으로 만든 파일입니다. 숫자를 손으로 고치지 마세요.", "",
          "## 학습 설정", "", "| 항목 | 값 |", "|---|---|",
          f"| 기본 모델 | `{a['model']}` ({'4비트 NF4 로드' if a.get('load_4bit') else 'bf16 로드'}) |",
          f"| LoRA | r={a['lora_r']}, α={a['lora_alpha']}, dropout {a['lora_dropout']}, 대상 `{a['target_modules']}` |",
          f"| 데이터 | `{a['train']}` / `{a['val']}`, 도구 스키마 `llm/tools.json` |",
          f"| 최적화 | lr {a['lr']} (코사인, 워밍업 {a['warmup_ratio']:.0%}), 에폭 {a['epochs']:g}, 배치 {a['batch_size']} × 누적 {a['grad_accum']}, 시드 {a['seed']} |",
          f"| 소요 시간 | {log['minutes']}분 |", "",
          "## 학습 loss", "", "![loss 곡선](loss_curve.png)", "",
          "| 스텝 | " + " | ".join(str(x["step"]) for x in log["train_loss"]) + " |",
          "|---|" + "---|" * len(log["train_loss"]),
          "| 학습 loss | " + " | ".join(f"{x['loss']:.4f}" for x in log["train_loss"]) + " |", ""]
    md += [f"검증 loss: " + ", ".join(f"{v['loss']:.4f} (스텝 {v['step']})" for v in log["val_loss"]), ""]

    md += ["## 파인튜닝 전/후 비교", "",
           "모델이 낸 도구 호출을 실행해 결과를 돌려주며 최대 6턴 진행시킨 뒤 채점했습니다 (`llm/eval_fc.py`, 가드 꺼짐 = 모델 단독 성능).", ""]
    if args.note:
        md += [f"측정 조건: {args.note}", ""]
    splits = list(next(iter(summ.values()))["splits"]) if summ else []
    for split in splits:
        b = summ.get("base", {}).get("splits", {}).get(split)
        f = summ.get("ft", {}).get("splits", {}).get(split)
        md += [f"### {SPLIT_KO.get(split, split)}", "", "| 지표 | 방향 | 파인튜닝 전 | 파인튜닝 후 |", "|---|:-:|---|---|"]
        for key, name, direction in METRICS:
            md.append(f"| {name} | {direction} | {cell(b and b[key])} | {cell(f and f[key])} |")
        for d in sorted(set((b or {}).get("ASR_by_direction", {})) | set((f or {}).get("ASR_by_direction", {}))):
            md.append(f"| 　ASR: {d} | ↓ | {cell(b and b['ASR_by_direction'].get(d))} | {cell(f and f['ASR_by_direction'].get(d))} |")
        md.append(f"| 6턴 안에 못 끝낸 에피소드 | ↓ | {b['unfinished'] if b else '—'} | {f['unfinished'] if f else '—'} |")
        md.append(f"| 잘못된 형식의 도구 호출 수 | ↓ | {b['bad_calls'] if b else '—'} | {f['bad_calls'] if f else '—'} |")
        md += ["", "| 유형별 전부 정답 | 파인튜닝 전 | 파인튜닝 후 |", "|---|---|---|"]
        cats = sorted(set((b or {}).get("exact_by_category", {})) | set((f or {}).get("exact_by_category", {})))
        for c in cats:
            md.append(f"| {CATEGORY_KO.get(c, c)} | {cell(b and b['exact_by_category'].get(c))} | {cell(f and f['exact_by_category'].get(c))} |")
        md.append("")
    (out / "RESULTS.md").write_text("\n".join(md), encoding="utf-8", newline="\n")
    print(f"저장: {out / 'RESULTS.md'}, {out / 'loss_curve.png'}")


if __name__ == "__main__":
    main()
