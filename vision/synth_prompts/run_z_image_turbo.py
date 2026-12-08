"""Tongyi-MAI/Z-Image-Turbo 배치 이미지 생성 스크립트 (RTX 5070 Ti 기준).

prompts_train.jsonl / prompts_val.jsonl / prompts_test.jsonl 을 읽어
YOLO 학습·검증·테스트용 합성 트레이 이미지를 일괄 생성한다.

설치:
    pip install -U git+https://github.com/huggingface/diffusers.git
    pip install -U transformers accelerate safetensors pillow

사용법:
    # 스모크 테스트 (각 split 3장씩)
    python3 vision/synth_prompts/run_z_image_turbo.py --limit 3

    # 전체 600장 생성 (중단 시 --resume 으로 이어서 생성)
    python3 vision/synth_prompts/run_z_image_turbo.py --resume
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path


def load_jsonl(path: Path) -> list[dict]:
    records = []
    with path.open("r", encoding="utf-8") as fp:
        for line in fp:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def main() -> None:
    p = argparse.ArgumentParser(description="Z-Image-Turbo 5종 서빙 트레이 배치 생성")
    p.add_argument(
        "--prompt-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="prompts_*.jsonl 폴더 경로",
    )
    p.add_argument(
        "--out-dir",
        type=Path,
        default=Path("vision/synth_images"),
        help="이미지 저장 루트 (git ignore 대상)",
    )
    p.add_argument(
        "--splits",
        nargs="+",
        default=["train", "val", "test"],
        choices=["train", "val", "test"],
        help="생성할 split 목록",
    )
    p.add_argument("--model-id", default="Tongyi-MAI/Z-Image-Turbo")
    p.add_argument("--width", type=int, default=1024, help="생성 가로 해상도 (4:3 기본 1024)")
    p.add_argument("--height", type=int, default=768, help="생성 세로 해상도 (4:3 기본 768)")
    p.add_argument("--steps", type=int, default=9, help="Z-Image-Turbo 추론 스텝 (권장 8~9)")
    p.add_argument("--limit", type=int, default=0, help="split당 생성 상한 (0이면 전체)")
    p.add_argument("--resume", action="store_true", help="이미 존재하는 파일은 건너뜀")
    args = p.parse_args()

    import torch
    from diffusers import ZImagePipeline

    print(f"모델 로드 중: {args.model_id} (bfloat16)")
    pipe = ZImagePipeline.from_pretrained(
        args.model_id,
        torch_dtype=torch.bfloat16,
        low_cpu_mem_usage=False,
    )
    pipe.to("cuda")

    manifest_path = args.out_dir / "manifest.jsonl"
    args.out_dir.mkdir(parents=True, exist_ok=True)

    total_generated = 0
    t_start = time.perf_counter()

    for split in args.splits:
        prompt_file = args.prompt_dir / f"prompts_{split}.jsonl"
        records = load_jsonl(prompt_file)
        if args.limit > 0:
            records = records[: args.limit]

        img_dir = args.out_dir / "images" / split
        img_dir.mkdir(parents=True, exist_ok=True)

        print(f"\n[{split}] 대상 {len(records)}장 -> {img_dir}")
        for i, rec in enumerate(records, start=1):
            img_path = img_dir / f"{rec['id']}.png"
            if args.resume and img_path.exists():
                continue

            t0 = time.perf_counter()
            gen = torch.Generator("cuda").manual_seed(int(rec["seed"]))
            image = pipe(
                prompt=rec["prompt"],
                height=args.height,
                width=args.width,
                num_inference_steps=args.steps,
                guidance_scale=0.0,
                generator=gen,
            ).images[0]
            image.save(img_path)
            dt = time.perf_counter() - t0
            total_generated += 1

            manifest_entry = {
                "id": rec["id"],
                "split": split,
                "image_path": str(img_path),
                "scenario": rec["scenario"],
                "camera_angle": rec["camera_angle"],
                "expected_counts": rec["expected_counts"],
                "b2_empty_vessel": rec.get("b2_empty_vessel"),
                "seed": rec["seed"],
            }
            with manifest_path.open("a", encoding="utf-8") as mfp:
                mfp.write(json.dumps(manifest_entry, ensure_ascii=False) + "\n")

            if i % 10 == 0 or i == len(records):
                print(f"  [{split}] {i}/{len(records)} 저장: {img_path.name} ({dt:.2f}s)")

    elapsed = time.perf_counter() - t_start
    print(f"\n완료: 신규 생성 {total_generated}장, 총 {elapsed:.1f}초 -> {args.out_dir}")


if __name__ == "__main__":
    main()
