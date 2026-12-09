"""로컬 MQTT 브리지 (주문 수신 edge_guard/orders · 관리자 알림 edge_guard/alerts)."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Callable

DEFAULT_ORDER_TOPIC = "edge_guard/orders"
DEFAULT_ALERT_TOPIC = "edge_guard/alerts"


class MqttBridge(ABC):
    """MQTT 송수신 추상 인터페이스."""

    @abstractmethod
    def publish_alert(
        self,
        order_id: str,
        reason: str,
        *,
        note: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """매장 관리자 알림 토픽으로 경고 JSON을 발행한다."""

    def subscribe_orders(self, on_order: Callable[[dict[str, Any]], None]) -> None:
        """주문 토픽을 구독해 주문 JSON이 도착할 때마다 콜백을 호출한다."""
        raise NotImplementedError

    def loop_forever(self) -> None:
        """블로킹 이벤트 루프를 실행한다."""
        raise NotImplementedError

    def close(self) -> None:
        """브로커 연결을 종료한다."""


def build_alert_payload(
    order_id: str,
    reason: str,
    *,
    note: str = "",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "order_id": order_id,
        "reason": reason,
        "note": note,
        "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
    }
    if extra:
        payload.update(extra)
    return payload


class PahoMqttBridge(MqttBridge):
    """Jetson 로컬 MQTT 브로커(Mosquitto)와 paho-mqtt로 연동하는 브리지."""

    def __init__(
        self,
        *,
        host: str = "127.0.0.1",
        port: int = 1883,
        order_topic: str = DEFAULT_ORDER_TOPIC,
        alert_topic: str = DEFAULT_ALERT_TOPIC,
        client_id: str = "edge-injection-guard-orchestrator",
    ) -> None:
        try:
            import paho.mqtt.client as mqtt  # type: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "paho-mqtt가 설치되지 않았습니다. 'pip install paho-mqtt' 후 실행하거나 --mock-hardware를 사용하세요."
            ) from exc

        self.host = host
        self.port = port
        self.order_topic = order_topic
        self.alert_topic = alert_topic

        # paho-mqtt v2 / v1 호환 초기화
        callback_api = getattr(mqtt, "CallbackAPIVersion", None)
        if callback_api is not None:
            self._client = mqtt.Client(callback_api.VERSION2, client_id=client_id)
        else:
            self._client = mqtt.Client(client_id=client_id)

        self._on_order: Callable[[dict[str, Any]], None] | None = None
        self._client.on_connect = self._handle_connect
        self._client.on_message = self._handle_message
        self._client.connect(self.host, self.port, keepalive=60)

    def _handle_connect(self, client: Any, userdata: Any, flags: Any, rc: Any, properties: Any = None) -> None:
        if self._on_order is not None:
            client.subscribe(self.order_topic)

    def _handle_message(self, client: Any, userdata: Any, msg: Any) -> None:
        if self._on_order is None:
            return
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception as exc:
            print(f"[MQTT] 잘못된 주문 JSON 무시: {exc}")
            return
        if isinstance(payload, dict):
            self._on_order(payload)

    def subscribe_orders(self, on_order: Callable[[dict[str, Any]], None]) -> None:
        self._on_order = on_order
        self._client.subscribe(self.order_topic)

    def publish_alert(
        self,
        order_id: str,
        reason: str,
        *,
        note: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = build_alert_payload(order_id, reason, note=note, extra=extra)
        self._client.publish(
            self.alert_topic,
            json.dumps(payload, ensure_ascii=False),
            qos=1,
        )
        return payload

    def loop_forever(self) -> None:
        self._client.loop_forever()

    def close(self) -> None:
        try:
            self._client.disconnect()
        except Exception:
            pass


class MockMqttBridge(MqttBridge):
    """브로커 없이 테스트·단발 실행(--once)에 쓰는 인메모리 MQTT 브리지."""

    def __init__(self) -> None:
        self.published_alerts: list[dict[str, Any]] = []

    def publish_alert(
        self,
        order_id: str,
        reason: str,
        *,
        note: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = build_alert_payload(order_id, reason, note=note, extra=extra)
        self.published_alerts.append(payload)
        return payload
