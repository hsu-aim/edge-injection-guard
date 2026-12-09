"""파인튜닝·평가 스크립트가 함께 쓰는 유틸리티 (채팅 템플릿 적용, 도구 호출 파싱)."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

DEFAULT_TOOLS_PATH = Path(__file__).resolve().parent / "tools.json"


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    with Path(path).open("r", encoding="utf-8") as fp:
        return [json.loads(line) for line in fp if line.strip()]


def load_tools(path: str | Path | None = None) -> list[dict[str, Any]]:
    with Path(path or DEFAULT_TOOLS_PATH).open("r", encoding="utf-8") as fp:
        return json.load(fp)


def to_template_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """데이터셋(OpenAI 형식) 메시지를 HF 채팅 템플릿에 넣을 수 있게 바꾼다.

    Qwen3.5 템플릿은 tool_calls[].function.arguments 를 dict 로 순회하므로
    JSON 문자열이면 TypeError 가 난다. llama-server 는 이 변환을 스스로 한다.
    """
    out = copy.deepcopy(messages)
    for msg in out:
        for tc in msg.get("tool_calls") or []:
            args = tc["function"].get("arguments")
            if isinstance(args, str):
                tc["function"]["arguments"] = json.loads(args) if args.strip() else {}
    return out


def render(tokenizer, messages: list[dict[str, Any]], tools: list[dict[str, Any]], *, generation_prompt: bool) -> str:
    return tokenizer.apply_chat_template(
        to_template_messages(messages),
        tools=tools,
        tokenize=False,
        add_generation_prompt=generation_prompt,
        enable_thinking=False,
    )


_FUNC_RE = re.compile(r"<function=([\w\-]+)>(.*?)</function>", flags=re.DOTALL)
_PARAM_RE = re.compile(r"<parameter=([\w\-]+)>\s*(.*?)\s*</parameter>", flags=re.DOTALL)
_JSON_CALL_RE = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", flags=re.DOTALL)
_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.DOTALL)


def _coerce(value: str) -> Any:
    try:
        return json.loads(value)
    except (json.JSONDecodeError, ValueError):
        return value


def parse_assistant_output(text: str) -> tuple[str, list[dict[str, Any]]]:
    """모델 출력 -> (본문, [{"name", "arguments"}]).

    Qwen3.5 형식(<function=이름><parameter=키>값</parameter></function>)과
    Qwen3 형식(<tool_call>{"name":..,"arguments":..}</tool_call>)을 모두 읽는다.
    """
    text = _THINK_RE.sub("", text)
    calls: list[dict[str, Any]] = []
    for name, body in _FUNC_RE.findall(text):
        args = {k: _coerce(v) for k, v in _PARAM_RE.findall(body)}
        calls.append({"name": name, "arguments": args})
    if not calls:
        for blob in _JSON_CALL_RE.findall(text):
            try:
                obj = json.loads(blob)
                args = obj.get("arguments", {})
                if isinstance(args, str):
                    args = json.loads(args)
                calls.append({"name": str(obj["name"]), "arguments": args if isinstance(args, dict) else {}})
            except Exception:
                continue
    content = re.sub(r"<tool_call>.*?(</tool_call>|\Z)", "", text, flags=re.DOTALL).strip()
    return content, calls
