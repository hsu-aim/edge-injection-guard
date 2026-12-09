"""summarize_tegrastats: tegrastats 로그에서 메모리·GPU 사용률·전력을 요약한다 (E1 메모리 근거).

Jetson에서 통합 실행 동안 기록:
    tegrastats --interval 500 --logfile ~/s3030/tegra.log &     # 기록 시작
    (오케스트레이터 실행 ...)
    tegrastats --stop                                           # 기록 끝
요약:
    python -m vision.jetson.summarize_tegrastats ~/s3030/tegra.log
"""
import re
import statistics
import sys

PATTERNS = {
    "ram_mb": re.compile(r"RAM (\d+)/(\d+)MB"),
    "swap_mb": re.compile(r"SWAP (\d+)/(\d+)MB"),
    "gpu_pct": re.compile(r"GR3D_FREQ (\d+)%"),
    "power_mw": re.compile(r"VDD_IN (\d+)mW"),
}


def summarize(path):
    vals = {k: [] for k in PATTERNS}
    total_ram = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            for k, pat in PATTERNS.items():
                m = pat.search(line)
                if m:
                    vals[k].append(int(m.group(1)))
                    if k == "ram_mb":
                        total_ram = int(m.group(2))
    n = len(vals["ram_mb"])
    if n == 0:
        raise SystemExit(f"{path}에서 RAM 줄을 찾지 못했다. tegrastats 로그가 맞는지 확인할 것")
    print(f"표본 {n}개 (0.5초 간격이면 약 {n / 2:.0f}초)")
    labels = {"ram_mb": "RAM 사용 (MB)", "swap_mb": "SWAP 사용 (MB)", "gpu_pct": "GPU 사용률 (%)",
              "power_mw": "보드 전체 전력 (mW)"}
    for k, xs in vals.items():
        if xs:
            print(f"{labels[k]:16s} 최대 {max(xs):6d}  평균 {statistics.mean(xs):8.1f}  최소 {min(xs):6d}")
    if total_ram:
        print(f"RAM 최대 사용률 {max(vals['ram_mb']) / total_ram:.1%} (전체 {total_ram} MB)")


if __name__ == "__main__":
    summarize(sys.argv[1])
