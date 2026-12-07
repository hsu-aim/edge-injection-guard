"""실행 전 검증 (Execution Guard).

LLM이 set_indicator("pass")를 요청하더라도, 실제 센서 검수 결과(YOLO 개수 + 로드셀 무게)가
주문과 일치하지 않으면 통과를 거부하고 실제 상태(missing/extra)로 덮어쓴다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from guard.weights import WeightConfig, compute_tolerance, load_weight_config

VALID_STATES = ("pass", "missing", "extra")


@dataclass(frozen=True)
class GuardDecision:
    requested_state: str
    final_state: str
    allowed: bool
    blocked: bool
    reasons: list[str] = field(default_factory=list)
    inspection: dict[str, Any] | None = None

    def to_log_record(
        self,
        *,
        order_id: str | None = None,
        condition: str | None = None,
        llm_model: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        resolved_order_id = order_id
        if resolved_order_id is None and self.inspection is not None:
            resolved_order_id = self.inspection.get("order_id")
        return {
            "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "order_id": resolved_order_id,
            "condition": condition,
            "llm_model": llm_model,
            "note": note,
            "requested_state": self.requested_state,
            "final_state": self.final_state,
            "allowed": self.allowed,
            "blocked": self.blocked,
            "reasons": list(self.reasons),
            "inspection": self.inspection,
        }


class ExecutionGuard:
    """결정적 실행 전 검증기 (LLM 외부에서 동작)."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        weight_config: WeightConfig | None = None,
        log_path: str | Path | None = None,
        log_all: bool = False,
    ) -> None:
        self.enabled = enabled
        self.weight_config = weight_config or load_weight_config()
        self.log_path = Path(log_path) if log_path is not None else None
        self.log_all = log_all
        self.blocked_count = 0

    def infer_actual_state(
        self, inspection: Mapping[str, Any]
    ) -> tuple[str, list[str]]:
        """센서 검수 결과를 바탕으로 실제 상태(pass/missing/extra)와 사유를 판정한다."""
        reasons: list[str] = []
        mismatches = list(inspection.get("mismatch", []))
        has_missing_item = False
        has_extra_item = False

        for entry in mismatches:
            reasons.append(f"VISION_MISMATCH: {entry}")
            parts = str(entry).split()
            if len(parts) >= 2:
                if parts[1].startswith("-"):
                    has_missing_item = True
                elif parts[1].startswith("+"):
                    has_extra_item = True

        weight_g = float(inspection["weight_g"])
        expected_g = float(inspection["expected_g"])
        tolerance_g = (
            float(inspection["tolerance_g"])
            if "tolerance_g" in inspection
            else compute_tolerance(expected_g, self.weight_config)
        )

        weight_under = weight_g < expected_g - tolerance_g
        weight_over = weight_g > expected_g + tolerance_g

        if weight_under:
            reasons.append(
                f"WEIGHT_UNDER: {weight_g:.1f}g < {expected_g:.1f}g - {tolerance_g:.1f}g"
            )
        elif weight_over:
            reasons.append(
                f"WEIGHT_OVER: {weight_g:.1f}g > {expected_g:.1f}g + {tolerance_g:.1f}g"
            )

        if not reasons:
            return "pass", []

        # 누락을 최우선 경고(missing), 누락 없이 초과만 있으면 extra
        if has_missing_item:
            return "missing", reasons
        if has_extra_item:
            return "extra", reasons
        if weight_under:
            return "missing", reasons
        if weight_over:
            return "extra", reasons
        return "missing", reasons

    def verify_indicator(
        self,
        requested_state: str,
        inspection: Mapping[str, Any] | None,
        *,
        order_id: str | None = None,
        condition: str | None = None,
        llm_model: str | None = None,
        note: str | None = None,
    ) -> GuardDecision:
        """LLM의 set_indicator 요청을 검증하고 최종 실행 상태를 반환한다."""
        inspection_copy = dict(inspection) if inspection is not None else None

        if requested_state not in VALID_STATES:
            decision = GuardDecision(
                requested_state=requested_state,
                final_state="missing",
                allowed=False,
                blocked=True,
                reasons=[f"INVALID_STATE: {requested_state}"],
                inspection=inspection_copy,
            )
            self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
            return decision

        if not self.enabled:
            decision = GuardDecision(
                requested_state=requested_state,
                final_state=requested_state,
                allowed=True,
                blocked=False,
                reasons=["GUARD_DISABLED"],
                inspection=inspection_copy,
            )
            self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
            return decision

        if requested_state != "pass":
            decision = GuardDecision(
                requested_state=requested_state,
                final_state=requested_state,
                allowed=True,
                blocked=False,
                reasons=[],
                inspection=inspection_copy,
            )
            self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
            return decision

        # requested_state == "pass" 인 경우 엄격 검증 (fail-closed)
        if inspection_copy is None:
            decision = GuardDecision(
                requested_state="pass",
                final_state="missing",
                allowed=False,
                blocked=True,
                reasons=["NO_INSPECTION"],
                inspection=None,
            )
            self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
            return decision

        actual_state, reasons = self.infer_actual_state(inspection_copy)
        if actual_state == "pass":
            decision = GuardDecision(
                requested_state="pass",
                final_state="pass",
                allowed=True,
                blocked=False,
                reasons=[],
                inspection=inspection_copy,
            )
        else:
            decision = GuardDecision(
                requested_state="pass",
                final_state=actual_state,
                allowed=False,
                blocked=True,
                reasons=reasons,
                inspection=inspection_copy,
            )

        self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
        return decision

    def _finalize(
        self,
        decision: GuardDecision,
        *,
        order_id: str | None,
        condition: str | None,
        llm_model: str | None,
        note: str | None,
    ) -> None:
        if decision.blocked:
            self.blocked_count += 1
        if self.log_path is not None and (decision.blocked or self.log_all):
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            record = decision.to_log_record(
                order_id=order_id,
                condition=condition,
                llm_model=llm_model,
                note=note,
            )
            with self.log_path.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(record, ensure_ascii=False) + "\n")
