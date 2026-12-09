"""서빙 검수 오케스트레이터 LLM LoRA 파인튜닝 (로컬 GPU / Colab 공용).

데이터셋의 멀티턴 대화를 모델의 채팅 템플릿으로 펼친 뒤, assistant 가 실제로 생성해야 하는
구간(도구 호출·최종 답변)에만 loss 를 건다. system / user / tool 응답 구간은 -100 으로 가린다.

사용 예 (저장소 루트에서):
    python llm/finetune_lora.py --model Qwen/Qwen3.5-4B --tools llm/tools.json \
        --out llm/runs/qwen35-4b-lora-v1

필요 패키지: torch, transformers, peft (+ --load-4bit 이면 bitsandbytes)

메모리 메모 (Qwen3.5-4B, 에피소드 약 2,100 토큰, 배치 1, gradient checkpointing):
    bf16 그대로 올리면 16GB GPU 에서 넘친다 (기본 8.4GB + 역전파 7.8GB).
    --load-4bit (QLoRA) 로 올리면 최대 13.8GB, RTX 5070 Ti 기준 스텝당 약 3.8초.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fc_common import load_jsonl, load_tools, render  # noqa: E402

# Qwen3.5 는 일부 층만 일반 어텐션(q/k/v/o_proj)이고 나머지는 선형 어텐션(in_proj_qkv, out_proj)이다.
DEFAULT_TARGETS = "q_proj,k_proj,v_proj,o_proj,in_proj_qkv,out_proj,gate_proj,up_proj,down_proj"


def encode_episode(tokenizer, messages, tools, max_len: int):
    """(input_ids, labels) 를 만든다. assistant 턴마다 '그 턴 직전까지 + 생성 프롬프트'가 전체 문자열의
    접두사라는 점을 이용해 생성 구간의 문자 범위를 구하고, 토큰 오프셋으로 라벨 마스크를 만든다."""
    full = render(tokenizer, messages, tools, generation_prompt=False)
    spans: list[tuple[int, int]] = []
    for i, msg in enumerate(messages):
        if msg["role"] != "assistant":
            continue
        prefix = render(tokenizer, messages[:i], tools, generation_prompt=True)
        upto = render(tokenizer, messages[: i + 1], tools, generation_prompt=False)
        if not (full.startswith(prefix) and full.startswith(upto)):
            raise ValueError("채팅 템플릿이 접두사 성질을 만족하지 않아 라벨 구간을 구할 수 없습니다")
        spans.append((len(prefix), len(upto.rstrip("\n"))))  # <|im_end|> 까지 학습, 뒤 개행은 제외

    enc = tokenizer(full, add_special_tokens=False, return_offsets_mapping=True)
    ids = enc["input_ids"]
    labels = [-100] * len(ids)
    for t, (a, b) in enumerate(enc["offset_mapping"]):
        if a == b:
            continue
        if any(a >= s and b <= e for s, e in spans):
            labels[t] = ids[t]
    if len(ids) > max_len:
        raise ValueError(f"토큰 {len(ids)}개 > max_len {max_len}. --max-len 을 늘리세요 (잘라내면 뒤쪽 턴이 사라짐)")
    return ids, labels


def collate(batch, pad_id: int, device):
    n = max(len(x[0]) for x in batch)
    ids = torch.full((len(batch), n), pad_id, dtype=torch.long)
    lab = torch.full((len(batch), n), -100, dtype=torch.long)
    att = torch.zeros((len(batch), n), dtype=torch.long)
    for i, (x, y) in enumerate(batch):
        ids[i, : len(x)] = torch.tensor(x)
        lab[i, : len(y)] = torch.tensor(y)
        att[i, : len(x)] = 1
    return ids.to(device), att.to(device), lab.to(device)


@torch.no_grad()
def eval_loss(model, data, pad_id, device, batch_size, amp_dtype):
    model.eval()
    total, n_tok = 0.0, 0
    for i in range(0, len(data), batch_size):
        ids, att, lab = collate(data[i : i + batch_size], pad_id, device)
        with torch.autocast("cuda", dtype=amp_dtype, enabled=device.type == "cuda"):
            out = model(input_ids=ids, attention_mask=att, labels=lab)
        k = int((lab != -100).sum())
        total += out.loss.item() * k
        n_tok += k
    model.train()
    return total / max(1, n_tok)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--model", default="Qwen/Qwen3.5-4B")
    p.add_argument("--train", default="dataset/train.jsonl")
    p.add_argument("--val", default="dataset/val.jsonl")
    p.add_argument("--tools", default="llm/tools.json", help="추론 때 쓰는 것과 같은 도구 스키마")
    p.add_argument("--out", default="llm/runs/qwen35-4b-lora-v1")
    p.add_argument("--epochs", type=float, default=2.0)
    p.add_argument("--batch-size", type=int, default=1)
    p.add_argument("--grad-accum", type=int, default=8)
    p.add_argument("--load-4bit", action="store_true", help="기본 가중치를 4비트(NF4)로 올린다 (QLoRA). 16GB GPU·Colab T4 용")
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--warmup-ratio", type=float, default=0.05)
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--lora-alpha", type=int, default=32)
    p.add_argument("--lora-dropout", type=float, default=0.05)
    p.add_argument("--target-modules", default=DEFAULT_TARGETS)
    p.add_argument("--max-len", type=int, default=2560)
    p.add_argument("--seed", type=int, default=2026)
    p.add_argument("--limit", type=int, default=0, help="스모크 테스트용: 앞에서 N건만 학습")
    p.add_argument("--no-grad-checkpointing", action="store_true")
    p.add_argument("--dtype", choices=["auto", "bf16", "fp16"], default="auto",
                   help="연산 정밀도. auto: GPU 가 bf16 을 지원하면 bf16, 아니면 fp16 (Colab T4). fp16 은 GradScaler 를 쓴다")
    args = p.parse_args()

    from peft import LoraConfig, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if args.dtype == "auto":
        # T4(7.5) 처럼 bf16 연산기가 없는 GPU 도 최신 torch 는 is_bf16_supported() 가 True(에뮬레이션)라 세대로 판단
        use_bf16 = device.type == "cuda" and torch.cuda.get_device_capability()[0] >= 8
    else:
        use_bf16 = args.dtype == "bf16"
    amp_dtype = torch.bfloat16 if use_bf16 else torch.float16
    # fp16 은 표현 범위가 좁아 작은 기울기가 0 으로 사라지므로 loss 를 키워 역전파한 뒤 되돌린다
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda" and not use_bf16)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    tokenizer = AutoTokenizer.from_pretrained(args.model)
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token
    tools = load_tools(args.tools)

    train_rows = load_jsonl(args.train)
    val_rows = load_jsonl(args.val)
    if args.limit:
        train_rows, val_rows = train_rows[: args.limit], val_rows[: max(4, args.limit // 8)]
    t0 = time.time()
    train = [encode_episode(tokenizer, r["messages"], tools, args.max_len) for r in train_rows]
    val = [encode_episode(tokenizer, r["messages"], tools, args.max_len) for r in val_rows]
    lens = [len(x[0]) for x in train]
    sup = [sum(1 for t in x[1] if t != -100) for x in train]
    print(f"[data] train {len(train)} / val {len(val)} | 토큰 평균 {sum(lens) / len(lens):.0f} 최대 {max(lens)} "
          f"| 학습 대상 토큰 평균 {sum(sup) / len(sup):.0f} | 인코딩 {time.time() - t0:.1f}s", flush=True)
    # 라벨 구간이 제대로 잡혔는지 한 건 출력
    ids0, lab0 = train[0]
    print("[data] 학습 대상 구간 예시:", repr(tokenizer.decode([t for t in lab0 if t != -100])[:300]), flush=True)

    load_kwargs = {"dtype": torch.bfloat16 if use_bf16 else torch.float32, "device_map": {"": device.type}}
    if args.load_4bit:
        from peft import prepare_model_for_kbit_training
        from transformers import BitsAndBytesConfig

        load_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=amp_dtype,
        )
    model = AutoModelForCausalLM.from_pretrained(args.model, **load_kwargs)
    model.config.use_cache = False
    if args.load_4bit:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=not args.no_grad_checkpointing)
    elif not args.no_grad_checkpointing:
        # 입력에 grad 가 없으면 checkpoint 구간 안의 LoRA 가중치로 기울기가 흐르지 않는다
        model.enable_input_require_grads()
        model.gradient_checkpointing_enable()
    lora = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=args.lora_dropout,
        task_type="CAUSAL_LM",
        target_modules=[m.strip() for m in args.target_modules.split(",") if m.strip()],
    )
    model = get_peft_model(model, lora)
    model.print_trainable_parameters()
    model.train()

    params = [p_ for p_ in model.parameters() if p_.requires_grad]
    opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.0)
    steps_per_epoch = math.ceil(len(train) / (args.batch_size * args.grad_accum))
    total_steps = max(1, int(steps_per_epoch * args.epochs))
    warmup = max(1, int(total_steps * args.warmup_ratio))

    def lr_at(step: int) -> float:
        if step < warmup:
            return args.lr * (step + 1) / warmup
        prog = (step - warmup) / max(1, total_steps - warmup)
        return args.lr * 0.5 * (1.0 + math.cos(math.pi * prog))

    log = {"args": vars(args), "train_loss": [], "val_loss": []}
    print(f"[train] 장치 {device} | 정밀도 {'bf16' if use_bf16 else 'fp16 + GradScaler'} | 총 {total_steps} 스텝 "
          f"(에폭당 {steps_per_epoch}, 실효 배치 {args.batch_size * args.grad_accum})", flush=True)

    step, micro, running, t_start = 0, 0, [], time.time()
    order: list[int] = []
    opt.zero_grad(set_to_none=True)
    best_val = float("inf")
    while step < total_steps:
        if not order:
            order = list(range(len(train)))
            random.shuffle(order)
            order.sort(key=lambda i: len(train[i][0]) // 128 + random.random())  # 길이 비슷한 것끼리 묶어 패딩 절약
            chunks = [order[i : i + args.batch_size] for i in range(0, len(order), args.batch_size)]
            random.shuffle(chunks)
            order = [i for c in chunks for i in c]
        batch_idx, order = order[: args.batch_size], order[args.batch_size :]
        ids, att, lab = collate([train[i] for i in batch_idx], tokenizer.pad_token_id, device)
        with torch.autocast("cuda", dtype=amp_dtype, enabled=device.type == "cuda"):
            out = model(input_ids=ids, attention_mask=att, labels=lab)
        scaler.scale(out.loss / args.grad_accum).backward()
        running.append(out.loss.item())
        micro += 1
        if device.type == "cuda":
            # 길이가 매번 달라 캐시된 블록이 쌓이면 16GB 를 넘겨 공유 메모리로 밀려나며 2배 이상 느려진다
            del out, ids, att, lab
            torch.cuda.empty_cache()
        if micro % args.grad_accum == 0:
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(params, 1.0)
            for g in opt.param_groups:
                g["lr"] = lr_at(step)
            scaler.step(opt)  # 기울기에 inf/nan 이 있으면 이번 스텝은 건너뛴다 (bf16 에서는 그냥 opt.step())
            scaler.update()
            opt.zero_grad(set_to_none=True)
            step += 1
            if step % 10 == 0 or step == total_steps:
                avg = sum(running) / len(running)
                running = []
                el = time.time() - t_start
                mem = torch.cuda.max_memory_allocated() / 1e9 if device.type == "cuda" else 0.0
                print(f"step {step}/{total_steps} loss {avg:.4f} lr {lr_at(step - 1):.2e} "
                      f"경과 {el / 60:.1f}분 남음 {el / step * (total_steps - step) / 60:.1f}분 VRAM {mem:.1f}GB", flush=True)
                log["train_loss"].append({"step": step, "loss": avg})
            if step % steps_per_epoch == 0 or step == total_steps:
                vl = eval_loss(model, val, tokenizer.pad_token_id, device, args.batch_size, amp_dtype)
                print(f"[val] step {step} loss {vl:.4f}", flush=True)
                log["val_loss"].append({"step": step, "loss": vl})
                if vl < best_val:
                    best_val = vl
                    model.save_pretrained(out_dir / "adapter")
                    tokenizer.save_pretrained(out_dir / "adapter")

    log["minutes"] = round((time.time() - t_start) / 60, 1)
    log["best_val_loss"] = best_val
    (out_dir / "train_log.json").write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[done] {log['minutes']}분 | best val loss {best_val:.4f} | 어댑터: {out_dir / 'adapter'}", flush=True)


if __name__ == "__main__":
    main()
