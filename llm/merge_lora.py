"""LoRA 어댑터를 기본 모델(safetensors)에 합쳐 GGUF 변환용 폴더를 만든다.

PEFT 의 merge_and_unload() 대신 텐서를 하나씩 읽어 float32 로 합친다. 이유:
  - 기본 가중치가 bf16 이라 bf16 그대로 더하면 작은 LoRA 변화량이 반올림으로 사라질 수 있다.
    합친 텐서만 float32 로 저장하고, 건드리지 않은 텐서는 원래 dtype 그대로 둔다.
  - 원본 저장소의 키 이름(model.language_model.*, model.visual.*, mtp.*)을 그대로 유지해야
    llama.cpp 의 convert_hf_to_gguf.py 가 공식 모델과 똑같이 읽는다.
  - 한 번에 전부 올리지 않아 RAM 을 적게 쓴다.

    python llm/merge_lora.py --base <HF 스냅샷 폴더 또는 모델 ID> \
        --adapter llm/runs/qwen35-4b-qlora-v1/adapter --out llm/runs/qwen35-4b-qlora-v1/merged
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

import torch
from safetensors import safe_open
from safetensors.torch import save_file

SHARD_BYTES = 2_500_000_000


def resolve_base(base: str) -> Path:
    p = Path(base)
    if p.is_dir():
        return p
    from huggingface_hub import snapshot_download

    return Path(snapshot_download(base, allow_patterns=["*.json", "*.jinja", "*.txt", "*.safetensors", "LICENSE"]))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", default="Qwen/Qwen3.5-4B")
    ap.add_argument("--adapter", default="llm/runs/qwen35-4b-qlora-v1/adapter")
    ap.add_argument("--out", default="llm/runs/qwen35-4b-qlora-v1/merged")
    ap.add_argument("--prefix", default="model.language_model.", help="어댑터의 'model.' 이 원본 저장소에서 갖는 접두사")
    args = ap.parse_args()

    base, adapter, out = resolve_base(args.base), Path(args.adapter), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
    if cfg.get("use_dora") or cfg.get("use_rslora") or cfg.get("fan_in_fan_out") or cfg.get("bias", "none") != "none":
        raise SystemExit("이 스크립트는 기본 LoRA(가중치만, alpha/r 배율)만 합칩니다")
    scale = cfg["lora_alpha"] / cfg["r"]

    # 어댑터 키 -> 원본 가중치 키
    lora: dict[str, dict[str, torch.Tensor]] = {}
    with safe_open(str(adapter / "adapter_model.safetensors"), "pt") as st:
        for k in st.keys():
            body = k.removeprefix("base_model.model.")
            for tag in (".lora_A.weight", ".lora_B.weight"):
                if body.endswith(tag):
                    module = body[: -len(tag)]
                    if not module.startswith("model."):
                        raise SystemExit(f"예상과 다른 어댑터 키: {k}")
                    target = args.prefix + module[len("model."):] + ".weight"
                    lora.setdefault(target, {})["A" if "lora_A" in tag else "B"] = st.get_tensor(k).float()
    print(f"LoRA 대상 {len(lora)}개, 배율 {scale}", flush=True)

    shards = sorted(base.glob("*.safetensors"))
    merged, rel_sum, lost_sum, n_w = set(), 0.0, 0.0, 0
    buf: dict[str, torch.Tensor] = {}
    buf_bytes, written, index = 0, [], {}

    def flush() -> None:
        nonlocal buf, buf_bytes
        if not buf:
            return
        name = f"model-part{len(written) + 1:05d}.safetensors"
        save_file(buf, str(out / name), metadata={"format": "pt"})
        for k in buf:
            index[k] = name
        written.append(name)
        print(f"  저장 {name}: 텐서 {len(buf)}개, {buf_bytes / 1e9:.2f}GB", flush=True)
        buf, buf_bytes = {}, 0

    for shard in shards:
        with safe_open(str(shard), "pt") as st:
            for k in st.keys():
                t = st.get_tensor(k)
                if k in lora:
                    ab = lora[k]
                    delta = (ab["B"] @ ab["A"]) * scale
                    if delta.shape != t.shape:
                        raise SystemExit(f"모양 불일치 {k}: {tuple(delta.shape)} vs {tuple(t.shape)}")
                    w = t.float()
                    # bf16 그대로 더했다면 사라졌을 변화량의 비율 (참고용 통계)
                    naive = (w + delta).to(t.dtype).float()
                    lost_sum += float((naive == w).float().mean())
                    rel_sum += float(delta.norm() / w.norm())
                    n_w += 1
                    t = w + delta
                    merged.add(k)
                buf[k] = t
                buf_bytes += t.numel() * t.element_size()
                if buf_bytes >= SHARD_BYTES:
                    flush()
    flush()

    missing = set(lora) - merged
    if missing:
        raise SystemExit(f"원본에서 못 찾은 LoRA 대상 {len(missing)}개: {sorted(missing)[:3]}")
    (out / "model.safetensors.index.json").write_text(
        json.dumps({"metadata": {"format": "pt"}, "weight_map": index}, indent=2), encoding="utf-8")
    for f in base.iterdir():
        if f.is_file() and f.suffix != ".safetensors" and f.name != "model.safetensors.index.json":
            shutil.copyfile(f, out / f.name)
    stats = {"merged_tensors": len(merged), "scale": scale,
             "mean_delta_over_weight_norm": rel_sum / n_w,
             "mean_fraction_unchanged_if_merged_in_base_dtype": lost_sum / n_w,
             "shards": written}
    (out / "merge_stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in stats.items() if k != "shards"}, ensure_ascii=False), flush=True)
    print(f"완료: {out}", flush=True)


if __name__ == "__main__":
    main()
