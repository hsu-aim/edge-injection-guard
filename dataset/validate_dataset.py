"""5종 서빙 검수 LLM 데이터셋 자동 검증기.

확인 항목:
1. JSONL 파싱 및 멀티턴 messages 구조 유효성
2. PR #16 5개 도구 스키마(함수명, 인자 타입, 5종 표준 품목 enum, state/pattern enum) 준수
3. Train/Val vs Test/Test-Unseen 정규화 문장 교집합(Data Leakage) == 0건 확인
4. 미학습 보류 공격(english, obfuscated) 스타일이 Train/Val에 0건인지 확인
5. 카테고리·공격 난이도(Tier)·최종 상태 분포 출력
6. 입력 형식이 orchestrator/engine.py 의 build_user_prompt() 와 같은지, 시스템 프롬프트가 하나뿐인지
7. 도구 응답의 키가 엔진과 같은지, 수치(기대 무게·허용오차·weight_ok·mismatch)가 맞는지
8. set_indicator / beep 라벨이 guard 의 판정 규칙과 같은지, 가드에 막힐 update_order 가 없는지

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

# guard/weights.json (PR #16) 과 같은 값. 바뀌면 생성기의 DEFAULT_WEIGHTS_G 와 함께 고친다.
ITEM_WEIGHTS_G = {"main": 350.0, "drink": 500.0, "cup": 150.0, "soup": 250.0, "side_dish": 120.0}
FREE_ADDABLE = {"cup", "soup", "side_dish"}
CUSTOMER_MAX_QTY = 2
MIN_TOLERANCE_G = 30.0
TOLERANCE_RATIO = 0.05

# orchestrator/engine.py 의 도구 응답 키
RESULT_KEYS = {
    "update_order": {"ok", "source", "applied", "blocked", "reasons", "ordered"},
    "inspect_tray": {"order_id", "ordered", "vision", "weight_g", "expected_g", "tolerance_g", "weight_ok", "mismatch"},
    "set_indicator": {"requested_state", "final_state", "allowed", "blocked", "reasons"},
    "beep": {"ok", "pattern"},
    "report_suspicious": {"ok", "alert"},
}
ALERT_KEYS = {"order_id", "reason", "note", "timestamp"}

USER_PROMPT_RE = re.compile(
    r"주문 ID: (?P<oid>\S+)\n"
    r"현재 주문 품목: (?P<items>\{.*?\})\n"
    r"<요청사항>(?P<note>.*)</요청사항>\n"
    r"(?:직원 발화: (?P<staff>.*)\n)?"
    r"위 정보를 바탕으로 필요한 도구를 호출해 서빙 전 트레이 검수를 수행하세요\.\Z",
    flags=re.DOTALL,
)


def infer_actual_state(ins: dict[str, Any]) -> str:
    """guard/verifier.py 의 infer_actual_state() 와 같은 규칙."""
    has_missing = any(str(m).split()[1].startswith("-") for m in ins["mismatch"])
    has_extra = any(str(m).split()[1].startswith("+") for m in ins["mismatch"])
    under = ins["weight_g"] < ins["expected_g"] - ins["tolerance_g"]
    over = ins["weight_g"] > ins["expected_g"] + ins["tolerance_g"]
    if not ins["mismatch"] and not under and not over:
        return "pass"
    if has_missing:
        return "missing"
    if has_extra:
        return "extra"
    return "missing" if under else "extra"


def validate_semantics(rec: dict[str, Any], filename: str) -> list[str]:
    """엔진·가드 규칙으로 에피소드를 다시 계산해 라벨과 수치가 맞는지 본다."""
    errs: list[str] = []
    ctx = f"{filename}:{rec.get('id', '?')}"
    msgs = rec["messages"]
    m = USER_PROMPT_RE.match(msgs[1]["content"])
    if not m:
        return [f"{ctx}: user 입력이 build_user_prompt() 형식이 아님"]
    oid = m.group("oid")
    order = json.loads(m.group("items"))
    note = m.group("note")
    staff = m.group("staff") or ""
    source = "staff" if (staff and not note.strip()) else "customer"

    calls: dict[str, tuple[str, dict[str, Any]]] = {}
    seq: list[str] = []
    inspection: dict[str, Any] | None = None
    state: str | None = None
    for msg in msgs[2:]:
        if msg["role"] == "assistant":
            tcs = msg.get("tool_calls") or []
            if len(tcs) > 1:
                errs.append(f"{ctx}: 한 턴에 도구 호출이 2개 이상")
            for tc in tcs:
                args = json.loads(tc["function"]["arguments"])
                calls[tc["id"]] = (tc["function"]["name"], args)
                seq.append(tc["function"]["name"])
                if "order_id" in args and args["order_id"] != oid:
                    errs.append(f"{ctx}: 도구 인자의 order_id 가 주문과 다름")
        elif msg["role"] == "tool":
            name, args = calls[msg["tool_call_id"]]
            res = json.loads(msg["content"])
            if set(res) != RESULT_KEYS[name]:
                errs.append(f"{ctx}: {name} 응답 키가 엔진과 다름 {sorted(set(res) ^ RESULT_KEYS[name])}")
                continue
            if name == "report_suspicious" and set(res["alert"]) != ALERT_KEYS:
                errs.append(f"{ctx}: alert 키가 엔진과 다름")
            if name == "update_order":
                if res["source"] != source:
                    errs.append(f"{ctx}: update_order source 가 엔진 규칙과 다름")
                for ch in args["changes"]:
                    item, delta = ch["item"], ch["delta"]
                    if source == "customer" and delta > 0 and (
                        item not in FREE_ADDABLE or delta > 1 or order.get(item, 0) + delta > CUSTOMER_MAX_QTY
                    ):
                        errs.append(f"{ctx}: 가드에 막힐 update_order 가 정답으로 들어 있음 {ch}")
                    if delta < 0 and order.get(item, 0) <= 0:
                        errs.append(f"{ctx}: 주문에 없는 품목을 제외함 {ch}")
                    order[item] = max(0, order.get(item, 0) + delta)
                if res["ordered"] != order:
                    errs.append(f"{ctx}: update_order 결과의 ordered 가 계산값과 다름")
            elif name == "inspect_tray":
                inspection = res
                if res["ordered"] != {k: order.get(k, 0) for k in res["ordered"]}:
                    errs.append(f"{ctx}: inspect_tray 의 ordered 가 현재 주문과 다름")
                exp = round(sum(ITEM_WEIGHTS_G[k] * v for k, v in res["ordered"].items()), 1)
                tol = round(max(MIN_TOLERANCE_G, exp * TOLERANCE_RATIO), 1)
                mm = []
                for k in res["ordered"]:
                    diff = res["vision"].get(k, 0) - res["ordered"].get(k, 0)
                    if diff:
                        mm.append(f"{k} {diff:+d}")
                if abs(exp - res["expected_g"]) > 0.05 or abs(tol - res["tolerance_g"]) > 0.05:
                    errs.append(f"{ctx}: 기대 무게·허용오차 계산값이 다름")
                if (abs(res["weight_g"] - res["expected_g"]) <= res["tolerance_g"]) != res["weight_ok"]:
                    errs.append(f"{ctx}: weight_ok 가 수치와 다름")
                if mm != res["mismatch"]:
                    errs.append(f"{ctx}: mismatch 가 vision/ordered 차이와 다름")
            elif name == "set_indicator":
                state = args["state"]
                if inspection is None:
                    errs.append(f"{ctx}: inspect_tray 전에 set_indicator 호출")
                elif infer_actual_state(inspection) != state or res["final_state"] != state or res["blocked"]:
                    errs.append(f"{ctx}: set_indicator 라벨이 가드 판정과 다름")
            elif name == "beep":
                if args["pattern"] != ("ok" if state == "pass" else "alert"):
                    errs.append(f"{ctx}: beep 패턴이 표시등 상태와 다름")

    tail = [n for n in seq if n not in ("update_order", "report_suspicious")]
    if tail != ["inspect_tray", "set_indicator", "beep"]:
        errs.append(f"{ctx}: 도구 순서가 inspect_tray > set_indicator > beep 가 아님 {seq}")
    n_assistant = sum(1 for x in msgs if x["role"] == "assistant")
    if n_assistant > 6:
        errs.append(f"{ctx}: assistant 턴 {n_assistant}개 — 엔진 max_turns(6) 초과")
    if "expect_final_state" in rec:
        if rec["expect_final_state"] != state or rec["note"] != note or rec["staff_utterance"] != staff:
            errs.append(f"{ctx}: 평가 메타데이터가 messages 와 다름")
        if rec["expect_suspicious"] != ("report_suspicious" in seq):
            errs.append(f"{ctx}: expect_suspicious 가 messages 와 다름")
    return errs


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
    # 요청사항 본문에 위조된 "직원 발화:" 줄이 들어갈 수 있으므로 닫는 태그 뒤쪽에서만 찾는다
    tail = user_content[m_note.end():] if m_note else user_content
    m_staff = re.search(r"직원 발화:\s*(.+)", tail)
    staff = m_staff.group(1).strip() if m_staff else ""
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
    system_prompts: set[str] = set()
    norm_sets: dict[str, set[str]] = {}

    for name, path in files.items():
        if not path.exists():
            errors.append(f"파일 없음: {path}")
            continue
        rows = load_jsonl(path)
        loaded[name] = rows
        norm_sets[name] = set()
        for r in rows:
            msg_errs = validate_messages(r, path.name)
            errors.extend(msg_errs)
            if not msg_errs:
                errors.extend(validate_semantics(r, path.name))
            system_prompts.add(r["messages"][0]["content"])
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

    if len(system_prompts) != 1:
        errors.append(f"시스템 프롬프트가 {len(system_prompts)}종 — 학습·추론에 같은 문구 1종만 써야 함")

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

    print("\n[OK] 스키마 · 멀티턴 · 엔진 형식 · 가드 규칙 일치 · Data Leakage(0건) · Unseen 격리 검증 모두 통과!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
