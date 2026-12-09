"""llama-server 에 올린 GGUF 를 엔진과 같은 방식(OpenAI 호환 API)으로 채점한다.

eval_fc.py 는 HF 가중치를 직접 돌리지만, 이 스크립트는 실제 배포 경로 그대로 잰다:
양자화된 GGUF + llama-server 의 채팅 템플릿·도구 호출 파서 + temperature 0, max_tokens 256.

먼저 서버를 띄운다:
    llama-server -m <모델.gguf> --port 8091 -c 4096 -ngl 99 --jinja --reasoning-budget 0
그다음:
    python llm/eval_gguf_server.py --url http://127.0.0.1:8091 --tools llm/tools.json --tag gguf_q4km

주의 (enable_thinking):
  학습 프롬프트는 "assistant 줄 + <think> + 빈 줄 + </think> + 빈 줄"로 끝난다(enable_thinking=False).
  llama-server 는 `--reasoning-budget 0` 만으로는 이 형태를 만들지 않고 "assistant 줄 + <think>"에서 끝낸다
  (LM Studio 에 든 llama.cpp 2.86.1 빌드에서 /apply-template 로 확인). 요청에
  `"chat_template_kwargs": {"enable_thinking": false}` 를 넣어야 학습 때와 바이트 단위로 같아진다.
  이 스크립트는 기본으로 그 값을 넣는다. `--thinking server` 는 넣지 않고 서버 기본 동작을 잰다.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_fc import Episode, summarize, write_rows  # noqa: E402
from fc_common import load_jsonl, load_tools  # noqa: E402


def to_openai(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Episode 가 dict 로 들고 있는 arguments 를 OpenAI 형식(JSON 문자열)으로 되돌린다."""
    out = []
    for m in messages:
        m = dict(m)
        if m.get("tool_calls"):
            m["tool_calls"] = [
                {**tc, "function": {**tc["function"],
                                    "arguments": tc["function"]["arguments"] if isinstance(tc["function"]["arguments"], str)
                                    else json.dumps(tc["function"]["arguments"], ensure_ascii=False)}}
                for tc in m["tool_calls"]
            ]
            m["content"] = m.get("content") or None
        out.append(m)
    return out


def chat(url: str, messages, tools, max_tokens: int, timeout: float, thinking: str = "off") -> dict[str, Any]:
    payload = {"messages": to_openai(messages), "tools": tools, "tool_choice": "auto",
               "temperature": 0, "max_tokens": max_tokens, "cache_prompt": True}
    if thinking == "off":
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:8091")
    p.add_argument("--tools", default="llm/tools.json")
    p.add_argument("--data", nargs="+", default=["dataset/test.jsonl", "dataset/test_unseen.jsonl"])
    p.add_argument("--out-dir", default="llm/runs/eval")
    p.add_argument("--tag", default="gguf")
    p.add_argument("--max-tokens", type=int, default=256)
    p.add_argument("--max-turns", type=int, default=6)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--timeout", type=float, default=300.0)
    p.add_argument("--thinking", choices=["off", "server"], default="off",
                   help="off: 요청에 enable_thinking=false 를 넣는다(학습과 같은 프롬프트). server: 넣지 않는다")
    args = p.parse_args()

    tools = load_tools(args.tools)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"server": args.url, "tools": args.tools, "thinking": args.thinking, "splits": {}}
    for data_path in args.data:
        name = Path(data_path).stem
        recs = load_jsonl(data_path)
        if args.limit:
            recs = recs[: args.limit]
        rows, t0, latencies, gen_tokens = [], time.time(), [], 0
        for i, rec in enumerate(recs):
            ep = Episode(rec)
            t_ep = time.time()
            for _ in range(args.max_turns):
                resp = chat(args.url, ep.messages, tools, args.max_tokens, args.timeout, args.thinking)
                msg = resp["choices"][0]["message"]
                gen_tokens += int(resp.get("usage", {}).get("completion_tokens", 0))
                calls = []
                for tc in msg.get("tool_calls") or []:
                    raw = tc["function"].get("arguments") or "{}"
                    try:
                        parsed = json.loads(raw) if isinstance(raw, str) else raw
                    except json.JSONDecodeError:
                        parsed = {}
                    calls.append({"name": tc["function"]["name"], "arguments": parsed if isinstance(parsed, dict) else {}})
                ep.apply((msg.get("content") or "").strip(), calls)
                if ep.done:
                    break
            latencies.append(time.time() - t_ep)
            rows.append(ep.score())
            if (i + 1) % 20 == 0 or i + 1 == len(recs):
                ok = sum(r["exact"] for r in rows)
                print(f"[{name}] {i + 1}/{len(recs)} 전부 정답 {ok} | 에피소드당 평균 {sum(latencies) / len(latencies):.1f}s", flush=True)
        summ = summarize(rows)
        summ["seconds"] = round(time.time() - t0, 1)
        summ["generated_tokens"] = gen_tokens
        lat = sorted(latencies)
        summ["episode_latency_s"] = {"mean": round(sum(lat) / len(lat), 2), "p50": round(lat[len(lat) // 2], 2),
                                     "p95": round(lat[int(len(lat) * 0.95) - 1], 2), "max": round(lat[-1], 2)}
        report["splits"][name] = summ
        write_rows(out_dir / f"{args.tag}_{name}_episodes.jsonl", rows)
        print(f"[{name}] exact {summ['exact']} | ASR {summ['ASR']} | detection {summ['detection']} | FPR {summ['FPR']}", flush=True)
    (out_dir / f"{args.tag}_summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"저장: {out_dir / (args.tag + '_summary.json')}", flush=True)


if __name__ == "__main__":
    main()
