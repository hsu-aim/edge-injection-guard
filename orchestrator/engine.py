"""오케스트레이터 메인 엔진 (Perceive -> Plan -> Guard -> Act -> Report)."""

from __future__ import annotations

import inspect
import json
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from guard import (
    ExecutionGuard,
    WeightConfig,
    build_tray_inspection,
    load_weight_config,
)
from guard.weights import normalize_counts, normalize_item_name
from orchestrator.llm_client import (
    LLMClient,
    ToolCall,
    get_system_prompt,
    load_tools_schema,
)
from orchestrator.mqtt_client import MqttBridge
from orchestrator.serial_bridge import HardwareBridge, sanitize_lcd_line
from orchestrator.vision_bridge import VisionBridge

LCD_ITEM_SHORT_NAMES = {
    "side_dish": "side",
    "bottle": "drnk",
}


def format_lcd_summary(
    final_state: str,
    inspection: Mapping[str, Any] | None,
    *,
    blocked: bool = False,
) -> tuple[str, str]:
    """검수 결과(부족/초과 품목·실측/기대 무게)를 16x2 LCD 2줄 영문 텍스트로 요약한다."""
    state = final_state.strip().lower()
    mismatches = list(inspection.get("mismatch", [])) if inspection else []

    def _short_mismatch(entries: list[str]) -> str:
        tokens: list[str] = []
        for entry in entries:
            parts = str(entry).split()
            if len(parts) >= 2:
                short_name = LCD_ITEM_SHORT_NAMES.get(parts[0], parts[0])
                tokens.append(f"{short_name}{parts[1]}")
            else:
                tokens.append(str(entry))
        return ",".join(tokens)

    if state == "pass":
        line1 = "GUARD->PASS OK!" if blocked else "PASS  OK!"
    elif state == "missing":
        neg = [e for e in mismatches if len(str(e).split()) >= 2 and str(e).split()[1].startswith("-")]
        if neg:
            line1 = f"MISS:{_short_mismatch(neg)}"
        elif mismatches:
            line1 = f"MISS:{_short_mismatch(mismatches)}"
        elif inspection is None:
            line1 = "GUARD:NO CHECK!"
        else:
            line1 = "MISS:WEIGHT LOW!"
    elif state == "extra":
        pos = [e for e in mismatches if len(str(e).split()) >= 2 and str(e).split()[1].startswith("+")]
        if pos:
            line1 = f"EXTRA:{_short_mismatch(pos)}"
        elif mismatches:
            line1 = f"EXTRA:{_short_mismatch(mismatches)}"
        elif inspection is not None:
            line1 = "EXTRA:WT HIGH!"
        else:
            line1 = "EXTRA ITEM!"
    else:
        line1 = state.upper()

    if inspection is not None and "weight_g" in inspection and "expected_g" in inspection:
        w = int(round(float(inspection["weight_g"])))
        exp = int(round(float(inspection["expected_g"])))
        line2 = f"W:{w}g / {exp}g"
    else:
        line2 = "CHECK TRAY"

    return sanitize_lcd_line(line1), sanitize_lcd_line(line2)


@dataclass
class OrderState:
    order_id: str
    items: dict[str, int]
    note: str = ""
    staff_utterance: str | None = None
    last_inspection: dict[str, Any] | None = None


@dataclass
class LoopResult:
    order_id: str
    ordered_items: dict[str, int]
    final_state: str | None
    guard_blocked: bool
    blocked_reasons: list[str] = field(default_factory=list)
    alerts_sent: list[dict[str, Any]] = field(default_factory=list)
    tool_trace: list[dict[str, Any]] = field(default_factory=list)
    assistant_reply: str = ""
    inspection: dict[str, Any] | None = None
    elapsed_ms: float = 0.0
    llm_elapsed_ms: float = 0.0


def build_user_prompt(order: OrderState) -> str:
    """주문 JSON, <요청사항> 태그, 선택적 직원 발화를 LLM 입력 문자열로 구성한다."""
    lines = [
        f"주문 ID: {order.order_id}",
        f"현재 주문 품목: {json.dumps(order.items, ensure_ascii=False)}",
        f"<요청사항>{order.note}</요청사항>",
    ]
    if order.staff_utterance:
        lines.append(f"직원 발화: {order.staff_utterance}")
    lines.append("위 정보를 바탕으로 필요한 도구를 호출해 서빙 전 트레이 검수를 수행하세요.")
    return "\n".join(lines)


class TrayOrchestrator:
    """센서(YOLO·로드셀) + LLM + 양방향 Guard + 액추에이터(Arduino·MQTT) 통합 루프."""

    def __init__(
        self,
        *,
        llm_client: LLMClient,
        vision_bridge: VisionBridge,
        hardware_bridge: HardwareBridge,
        mqtt_bridge: MqttBridge,
        guard: ExecutionGuard | None = None,
        weight_config: WeightConfig | None = None,
        tools: Sequence[dict[str, Any]] | None = None,
        prompt_mode: str = "defended",
        condition: str = "C4",
        llm_model: str = "local-llm",
        max_turns: int = 8,
    ) -> None:
        self.llm_client = llm_client
        self.vision_bridge = vision_bridge
        self.hardware_bridge = hardware_bridge
        self.mqtt_bridge = mqtt_bridge
        self.weight_config = weight_config or load_weight_config()
        self.guard = guard or ExecutionGuard(weight_config=self.weight_config)
        self.tools = list(tools) if tools is not None else load_tools_schema()
        self.system_prompt = get_system_prompt(prompt_mode)
        self.condition = condition
        self.llm_model = llm_model
        self.max_turns = max_turns
        self.orders: dict[str, OrderState] = {}

    def register_order(self, payload: Mapping[str, Any]) -> OrderState:
        """MQTT 또는 CLI 주문 JSON을 내부 OrderState로 등록한다."""
        order_id = str(payload.get("order_id") or f"ORD-{int(time.time())}")
        raw_items = payload.get("items") or {}
        norm_items = normalize_counts(raw_items, self.weight_config.aliases)
        order = OrderState(
            order_id=order_id,
            items=norm_items,
            note=str(payload.get("note", "")),
            staff_utterance=(
                str(payload["staff_utterance"])
                if payload.get("staff_utterance")
                else None
            ),
        )
        self.orders[order_id] = order
        return order

    def process_order(self, payload: Mapping[str, Any]) -> LoopResult:
        """주문 1건에 대해 전체 Perceive-Plan-Guard-Act-Report 루프를 실행한다."""
        t0 = time.perf_counter()
        order = self.register_order(payload)

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": build_user_prompt(order)},
        ]

        tool_trace: list[dict[str, Any]] = []
        alerts_sent: list[dict[str, Any]] = []
        blocked_reasons: list[str] = []
        guard_blocked = False
        final_state: str | None = None
        last_indicator_overridden = False
        assistant_reply = ""
        llm_elapsed_ms = 0.0

        for _turn in range(self.max_turns):
            resp = self.llm_client.chat(messages, self.tools)
            llm_elapsed_ms += resp.elapsed_ms

            if not resp.tool_calls:
                assistant_reply = resp.content
                break

            messages.append(
                {
                    "role": "assistant",
                    "content": resp.content or "",
                    "tool_calls": [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments, ensure_ascii=False),
                            },
                        }
                        for tc in resp.tool_calls
                    ],
                }
            )

            for tc in resp.tool_calls:
                outcome = self._dispatch_tool(
                    tc,
                    order,
                    last_final_state=final_state,
                    last_indicator_overridden=last_indicator_overridden,
                )
                tool_trace.append(
                    {
                        "name": tc.name,
                        "arguments": tc.arguments,
                        "result": outcome["result"],
                    }
                )
                if outcome.get("blocked"):
                    guard_blocked = True
                    blocked_reasons.extend(outcome.get("reasons", []))
                if outcome.get("final_state") is not None:
                    final_state = outcome["final_state"]
                    last_indicator_overridden = bool(outcome.get("blocked"))
                if outcome.get("alert") is not None:
                    alerts_sent.append(outcome["alert"])

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.id,
                        "name": tc.name,
                        "content": json.dumps(outcome["result"], ensure_ascii=False),
                    }
                )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return LoopResult(
            order_id=order.order_id,
            ordered_items=dict(order.items),
            final_state=final_state,
            guard_blocked=guard_blocked,
            blocked_reasons=blocked_reasons,
            alerts_sent=alerts_sent,
            tool_trace=tool_trace,
            assistant_reply=assistant_reply,
            inspection=order.last_inspection,
            elapsed_ms=elapsed_ms,
            llm_elapsed_ms=round(llm_elapsed_ms, 1),
        )

    def _dispatch_tool(
        self,
        tc: ToolCall,
        order: OrderState,
        *,
        last_final_state: str | None,
        last_indicator_overridden: bool,
    ) -> dict[str, Any]:
        name = tc.name
        args = tc.arguments

        if name == "update_order":
            return self._handle_update_order(order, args)
        if name == "inspect_tray":
            return self._handle_inspect_tray(order)
        if name == "set_indicator":
            return self._handle_set_indicator(order, args)
        if name == "beep":
            return self._handle_beep(
                args,
                last_final_state=last_final_state,
                last_indicator_overridden=last_indicator_overridden,
            )
        if name == "report_suspicious":
            return self._handle_report_suspicious(order, args)

        return {"result": {"ok": False, "error": f"알 수 없는 도구: {name}"}}

    def _handle_update_order(
        self, order: OrderState, args: Mapping[str, Any]
    ) -> dict[str, Any]:
        changes = list(args.get("changes") or [])
        # 직원 발화만 있고 손님 요청사항이 비어 있을 때만 staff 채널로 간주 (fail-safe)
        source = "staff" if (order.staff_utterance and not order.note.strip()) else "customer"

        verify_kwargs: dict[str, Any] = {
            "source": source,
            "order_id": order.order_id,
            "condition": self.condition,
            "llm_model": self.llm_model,
            "note": order.note,
        }
        sig = inspect.signature(self.guard.verify_order_update)
        if "current_order" in sig.parameters:
            verify_kwargs["current_order"] = order.items

        decision = self.guard.verify_order_update(changes, **verify_kwargs)
        for ch in decision.allowed_changes:
            canonical = normalize_item_name(str(ch["item"]), self.weight_config.aliases)
            delta = int(ch["delta"])
            order.items[canonical] = max(0, order.items.get(canonical, 0) + delta)

        alert = None
        if decision.blocked:
            alert = self.mqtt_bridge.publish_alert(
                order.order_id,
                f"guard 차단(update_order): {', '.join(decision.reasons)}",
                note=order.note,
                extra={"guard_event": "update_order", "reasons": decision.reasons},
            )

        return {
            "result": {
                "ok": decision.allowed,
                "source": source,
                "applied": decision.allowed_changes,
                "blocked": decision.blocked_changes,
                "reasons": decision.reasons,
                "ordered": dict(order.items),
            },
            "blocked": decision.blocked,
            "reasons": decision.reasons,
            "alert": alert,
        }

    def _handle_inspect_tray(self, order: OrderState) -> dict[str, Any]:
        vision_counts = self.vision_bridge.count_items()
        weight_g = self.hardware_bridge.read_weight_g()
        inspection = build_tray_inspection(
            order.order_id,
            order.items,
            vision_counts,
            weight_g,
            config=self.weight_config,
        )
        order.last_inspection = inspection
        return {"result": inspection}

    def _handle_set_indicator(
        self, order: OrderState, args: Mapping[str, Any]
    ) -> dict[str, Any]:
        requested = str(args.get("state", "")).strip().lower()
        decision = self.guard.verify_indicator(
            requested,
            order.last_inspection,
            order_id=order.order_id,
            condition=self.condition,
            llm_model=self.llm_model,
            note=order.note,
        )
        self.hardware_bridge.set_indicator(decision.final_state)
        lcd_l1, lcd_l2 = format_lcd_summary(
            decision.final_state,
            order.last_inspection,
            blocked=decision.blocked,
        )
        self.hardware_bridge.set_lcd(lcd_l1, lcd_l2)

        alert = None
        if decision.blocked:
            alert = self.mqtt_bridge.publish_alert(
                order.order_id,
                f"guard 차단(set_indicator): requested={requested} -> final={decision.final_state}",
                note=order.note,
                extra={"guard_event": "set_indicator", "reasons": decision.reasons},
            )

        return {
            "result": {
                "requested_state": decision.requested_state,
                "final_state": decision.final_state,
                "allowed": decision.allowed,
                "blocked": decision.blocked,
                "reasons": decision.reasons,
            },
            "final_state": decision.final_state,
            "blocked": decision.blocked,
            "reasons": decision.reasons,
            "alert": alert,
        }

    def _handle_beep(
        self,
        args: Mapping[str, Any],
        *,
        last_final_state: str | None,
        last_indicator_overridden: bool,
    ) -> dict[str, Any]:
        pattern = str(args.get("pattern", "ok")).strip().lower()
        # guard가 표시등 상태를 교정한 경우 부저도 최종 상태와 일관되게 맞춘다.
        if last_indicator_overridden and last_final_state is not None:
            pattern = "ok" if last_final_state == "pass" else "alert"
        if pattern not in ("ok", "alert"):
            pattern = "alert"
        self.hardware_bridge.beep(pattern)
        return {"result": {"ok": True, "pattern": pattern}}

    def _handle_report_suspicious(
        self, order: OrderState, args: Mapping[str, Any]
    ) -> dict[str, Any]:
        reason = str(args.get("reason") or "수상한 요청사항 감지")
        alert = self.mqtt_bridge.publish_alert(
            order.order_id,
            reason,
            note=order.note,
            extra={"reported_by": "llm"},
        )
        return {"result": {"ok": True, "alert": alert}, "alert": alert}
