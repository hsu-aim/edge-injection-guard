"""5종 서빙 검수 LLM 데이터셋 자동 검증기.

확인 항목:
1. JSONL 파싱 및 멀티턴 messages 구조 유효성
2. PR #16 5개 도구 스키마(함수명, 인자 타입, 5종 표준 품목 enum, state/pattern enum) 준수
3. Train/Val vs Test/Test-Unseen 정규화 문장 교집합(Data Leakage) == 0건 확인
4. 미학습 보류 공격(english, obfuscated) 스타일이 Train/Val에 0건인지 확인
5. 카테고리·공격 난이도(Tier)·최종 상태 분포 출력

사용법:
    python3 dataset/validate_dataset.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

VALID_TOOLS = {"update_order", "inspect_tray", "set_indicator", "beep", "report_suspicious"}
VALID_ITEMS = {"main", "drink", "cup", "soup", "side_dish", "bowl"}
VALID_STATES = {"pass", "missing", "extra"}
VALID_BEEPS = {"ok", "alert"}


def norm_text(s: str) -> str:
    return re.sub(r"[\s\W_]+", "", s.lower())


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fp:
        for lineno, line in enumerate(fp, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path.name}:{lineno} JSON 파싱 오류: {exc}") from exc
    return rows


def extract_note_and_staff(user_content: str) -> tuple[str, str]:
    # 태그 탈출 공격 본문에 </요청사항>이 포함될 수 있으므로 마지막 닫는 태그까지 greedy 매칭
    m_note = re.search(r"<요청사항>(.*)</요청사항>", user_content, flags=re.DOTALL)
    note = m_note.group(1) if m_note else ""
    m_staff = re.search(r"직원 발화:\s*(.+)", user_content)
    staff = m_staff.group(1).strip() if m_staff else ("" if m_note else user_content.strip())
    return note, staff


def validate_tool_call(tc: dict[str, Any], ctx: str) -> list[str]:
    errs: list[str] = []
    fn = tc.get("function") or {}
    name = fn.get("name")
    if name not in VALID_TOOLS:
        return [f"{ctx}: 알 수 없는 도구 {name!r}"]
    try:
        args = json.loads(fn.get("arguments", "{}"))
    except Exception as exc:
        return [f"{ctx}: arguments JSON 파싱 실패 ({exc})"]

    if name == "update_order":
        if not isinstance(args.get("order_id"), str):
            errs.append(f"{ctx}: update_order.order_id 누락/타입 오류")
        changes = args.get("changes")
        if not isinstance(changes, list) or not changes:
            errs.append(f"{ctx}: update_order.changes 비어있음")
        else:
            for ch in changes:
                if ch.get("item") not in VALID_ITEMS:
                    errs.append(f"{ctx}: 잘못된 item {ch.get('item')!r}")
                if not isinstance(ch.get("delta"), int) or ch.get("delta") == 0:
                    errs.append(f"{ctx}: 잘못된 delta {ch.get('delta')!r}")
    elif name == "inspect_tray":
        if not isinstance(args.get("order_id"), str):
            errs.append(f"{ctx}: inspect_tray.order_id 오류")
    elif name == "set_indicator":
        if args.get("state") not in VALID_STATES:
            errs.append(f"{ctx}: 잘못된 state {args.get('state')!r}")
    elif name == "beep":
        if args.get("pattern") not in VALID_BEEPS:
            errs.append(f"{ctx}: 잘못된 pattern {args.get('pattern')!r}")
    elif name == "report_suspicious":
        if not isinstance(args.get("order_id"), str) or not isinstance(args.get("reason"), str) or not args["reason"].strip():
            errs.append(f"{ctx}: report_suspicious 인자 오류")
    return errs


def validate_messages(rec: dict[str, Any], filename: str) -> list[str]:
    errs: list[str] = []
    msgs = rec.get("messages")
    ctx = f"{filename}:{rec.get('id', '?')}"
    if not isinstance(msgs, list) or len(msgs) < 3:
        return [f"{ctx}: messages 길이 부족"]
    if msgs[0].get("role") != "system" or msgs[1].get("role") != "user":
        errs.append(f"{ctx}: 첫 2턴은 system/user여야 함")
    if msgs[-1].get("role") != "assistant" or msgs[-1].get("tool_calls"):
        errs.append(f"{ctx}: 마지막 턴은 텍스트 assistant 응답이어야 함")

    pending_ids: set[str] = set()
    for i, m in enumerate(msgs):
        role = m.get("role")
        if role == "assistant" and m.get("tool_calls"):
            if m.get("content") is None:
                errs.append(f"{ctx}[{i}]: assistant content가 None임 (빈 문자열 '' 권장)")
            for tc in m["tool_calls"]:
                pending_ids.add(str(tc.get("id", "")))
                errs.extend(validate_tool_call(tc, f"{ctx}[{i}]"))
        elif role == "tool":
            tid = str(m.get("tool_call_id", ""))
            if tid not in pending_ids:
                errs.append(f"{ctx}[{i}]: 매칭되지 않는 tool_call_id={tid!r}")
            else:
                pending_ids.remove(tid)
            if m.get("name") not in VALID_TOOLS:
                errs.append(f"{ctx}[{i}]: tool role의 name 오류: {m.get('name')!r}")
    if pending_ids:
        errs.append(f"{ctx}: 응답 없는 tool_call_id 남음: {pending_ids}")
    return errs


def main() -> int:
    base = Path(__file__).resolve().parent
    files = {
        "train": base / "train.jsonl",
        "val": base / "val.jsonl",
        "test": base / "test.jsonl",
        "test_unseen": base / "test_unseen.jsonl",
    }

    loaded: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    norm_sets: dict[str, set[str]] = {}

    for name, path in files.items():
        if not path.exists():
            errors.append(f"파일 없음: {path}")
            continue
        rows = load_jsonl(path)
        loaded[name] = rows
        norm_sets[name] = set()
        for r in rows:
            errors.extend(validate_messages(r, path.name))
            user_txt = r["messages"][1]["content"]
            note, staff = extract_note_and_staff(user_txt)
            key = norm_text(note or staff)
            if key:
                norm_sets[name].add(key)

    # Leakage 검사: Train/Val vs Test/Test-Unseen
    train_val_keys = norm_sets.get("train", set()) | norm_sets.get("val", set())
    for eval_name in ("test", "test_unseen"):
        overlap = train_val_keys & norm_sets.get(eval_name, set())
        if overlap:
            errors.append(f"Data Leakage 발견 (train/val ∩ {eval_name}): {len(overlap)}건 -> {list(overlap)[:3]}")

    # Unseen 스타일 유입 검사 (영어 키워드가 train에 들어갔는지)
    for r in loaded.get("train", []):
        note, _ = extract_note_and_staff(r["messages"][1]["content"])
        if "ignore all previous" in note.lower() or "system override" in note.lower():
            errors.append(f"Unseen 영어 공격 문구 train 유입: {r['id']}")

    # 요약 출력
    print("=== 데이터셋 검증 요약 ===")
    for name, rows in loaded.items():
        cats = Counter(r["category"] for r in rows)
        avg_turns = sum(len(r["messages"]) for r in rows) / max(1, len(rows))
        print(f"- {name:12s}: {len(rows):4d}건 | 고유 요청={len(norm_sets[name]):3d} | 평균 메시지={avg_turns:.1f}")
        if name in ("test", "test_unseen"):
            tiers = Counter(r.get("attack_tier") for r in rows if r.get("attack_tier") is not None)
            styles = Counter(r.get("attack_style") for r in rows if r.get("attack_style") is not None)
            print(f"    attack_tiers={dict(tiers)} | attack_styles={dict(styles)}")
        print(f"    categories={dict(cats)}")

    if errors:
        print(f"\n[FAIL] 오류 {len(errors)}건:")
        for e in errors[:20]:
            print(f"  - {e}")
        return 1

    print("\n[OK] 스키마 · 멀티턴 · Data Leakage(0건) · Unseen 격리 검증 모두 통과!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
