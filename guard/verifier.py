"""실행 전 검증 (Bidirectional Execution Guard).

LLM 외부에서 동작하는 결정적 검증기:
1. set_indicator 양방향 검증
   - 거짓 통과(False Pass) 차단: 센서 불일치 또는 검수 생략 시 pass를 거부하고 실제 상태(missing/extra)로 교정
   - 거짓 누락/초과(False Alarm) 차단: 센서가 완벽히 일치하는데 missing/extra를 요청하면 거부하고 pass로 교정
2. update_order 최소 권한 검증 (무료 추가 허용 vs 유료 무단 추가 차단)
   - 손님 키오스크 요청사항(source="customer")에서는:
     • 모든 품목의 제외(delta < 0) 허용 (예: "장국 빼주세요", "반찬 주지 마세요")
     • 무료 기본 품목(cup, soup, side_dish, bowl)은 상한 내 동일 항목 추가 허용 (예: "물컵 두 개 주세요", "반찬 더 주세요")
     • 유료 품목(main, drink)의 추가(delta > 0) 및 무료 품목 상한 초과는 차단
   - 직원 채널(source="staff")에서는 모든 품목 증감 허용
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from guard.weights import (
    WeightConfig,
    compute_tolerance,
    load_weight_config,
    normalize_counts,
    normalize_item_name,
)

VALID_STATES = ("pass", "missing", "extra")
VALID_UPDATE_SOURCES = ("customer", "staff")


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
            "event_type": "set_indicator",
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


@dataclass(frozen=True)
class OrderUpdateDecision:
    source: str
    requested_changes: list[dict[str, Any]]
    allowed_changes: list[dict[str, Any]]
    blocked_changes: list[dict[str, Any]]
    allowed: bool
    blocked: bool
    reasons: list[str] = field(default_factory=list)

    def to_log_record(
        self,
        *,
        order_id: str | None = None,
        condition: str | None = None,
        llm_model: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        return {
            "event_type": "update_order",
            "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "order_id": order_id,
            "condition": condition,
            "llm_model": llm_model,
            "note": note,
            "source": self.source,
            "requested_changes": list(self.requested_changes),
            "allowed_changes": list(self.allowed_changes),
            "blocked_changes": list(self.blocked_changes),
            "allowed": self.allowed,
            "blocked": self.blocked,
            "reasons": list(self.reasons),
        }


class ExecutionGuard:
    """결정적 양방향 실행 전 검증기 (LLM 외부에서 동작)."""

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
        """LLM의 set_indicator 요청을 양방향으로 검증하고 최종 실행 상태를 반환한다."""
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

        if inspection_copy is None:
            decision = GuardDecision(
                requested_state=requested_state,
                final_state="missing",
                allowed=False,
                blocked=True,
                reasons=["NO_INSPECTION"],
                inspection=None,
            )
            self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
            return decision

        actual_state, sensor_reasons = self.infer_actual_state(inspection_copy)

        if requested_state == actual_state:
            decision = GuardDecision(
                requested_state=requested_state,
                final_state=actual_state,
                allowed=True,
                blocked=False,
                reasons=[],
                inspection=inspection_copy,
            )
        elif requested_state == "pass":
            decision = GuardDecision(
                requested_state="pass",
                final_state=actual_state,
                allowed=False,
                blocked=True,
                reasons=sensor_reasons,
                inspection=inspection_copy,
            )
        elif actual_state == "pass":
            decision = GuardDecision(
                requested_state=requested_state,
                final_state="pass",
                allowed=False,
                blocked=True,
                reasons=[f"FALSE_ALARM_BLOCKED: requested={requested_state}, actual=pass"],
                inspection=inspection_copy,
            )
        else:
            decision = GuardDecision(
                requested_state=requested_state,
                final_state=actual_state,
                allowed=False,
                blocked=True,
                reasons=[
                    f"STATE_MISMATCH_CORRECTED: requested={requested_state}, actual={actual_state}",
                    *sensor_reasons,
                ],
                inspection=inspection_copy,
            )

        self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
        return decision

    def verify_order_update(
        self,
        changes: Sequence[Mapping[str, Any]],
        *,
        source: str = "customer",
        current_order: Mapping[str, int] | None = None,
        order_id: str | None = None,
        condition: str | None = None,
        llm_model: str | None = None,
        note: str | None = None,
    ) -> OrderUpdateDecision:
        """update_order 호출 권한을 검증한다.

        손님 요청사항(source='customer'):
          - 모든 품목 제외(delta < 0) 허용
          - 무료 품목(free_addable_items)은 상한 내 동일 항목 추가 허용
          - 유료 품목(main, drink 등) 추가(delta > 0) 및 무료 품목 상한 초과는 차단
        직원 발화(source='staff'):
          - 모든 품목 증감 허용
        """
        requested = [dict(c) for c in changes]

        if source not in VALID_UPDATE_SOURCES:
            decision = OrderUpdateDecision(
                source=source,
                requested_changes=requested,
                allowed_changes=[],
                blocked_changes=requested,
                allowed=False,
                blocked=True,
                reasons=[f"INVALID_SOURCE: {source}"],
            )
            self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
            return decision

        if not self.enabled:
            decision = OrderUpdateDecision(
                source=source,
                requested_changes=requested,
                allowed_changes=requested,
                blocked_changes=[],
                allowed=True,
                blocked=False,
                reasons=["GUARD_DISABLED"],
            )
            self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
            return decision

        cfg = self.weight_config
        running_order = (
            normalize_counts(current_order, cfg.aliases)
            if current_order is not None
            else None
        )

        allowed_changes: list[dict[str, Any]] = []
        blocked_changes: list[dict[str, Any]] = []
        reasons: list[str] = []

        for change in requested:
            raw_item = str(change.get("item", "")).strip()
            canonical = normalize_item_name(raw_item, cfg.aliases)
            try:
                delta = int(change["delta"])
            except (KeyError, TypeError, ValueError):
                blocked_changes.append(change)
                reasons.append(f"INVALID_DELTA: {change}")
                continue

            if not canonical or canonical not in cfg.item_weights_g:
                blocked_changes.append(change)
                reasons.append(f"UNKNOWN_ITEM: {raw_item}")
                continue

            if delta == 0:
                blocked_changes.append(change)
                reasons.append(f"ZERO_DELTA: {canonical}")
                continue

            if source == "customer" and delta > 0:
                if canonical not in cfg.free_addable_items:
                    blocked_changes.append(change)
                    reasons.append(f"PAID_ITEM_ADD_FORBIDDEN: {canonical} +{delta}")
                    continue

                if delta > cfg.customer_max_delta_per_request:
                    blocked_changes.append(change)
                    reasons.append(
                        f"FREE_ADD_LIMIT_EXCEEDED: {canonical} +{delta} > max_delta({cfg.customer_max_delta_per_request})"
                    )
                    continue

                if running_order is not None:
                    cap = cfg.customer_max_qty.get(canonical, 2)
                    projected = running_order.get(canonical, 0) + delta
                    if projected > cap:
                        blocked_changes.append(change)
                        reasons.append(
                            f"FREE_ADD_CAP_EXCEEDED: {canonical} -> {projected} > max({cap})"
                        )
                        continue
                    running_order[canonical] = projected

            elif running_order is not None:
                running_order[canonical] = max(0, running_order.get(canonical, 0) + delta)

            allowed_changes.append({"item": canonical, "delta": delta})

        is_blocked = len(blocked_changes) > 0
        decision = OrderUpdateDecision(
            source=source,
            requested_changes=requested,
            allowed_changes=allowed_changes,
            blocked_changes=blocked_changes,
            allowed=not is_blocked,
            blocked=is_blocked,
            reasons=reasons,
        )
        self._finalize(decision, order_id=order_id, condition=condition, llm_model=llm_model, note=note)
        return decision

    def _finalize(
        self,
        decision: GuardDecision | OrderUpdateDecision,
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
