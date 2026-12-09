"""매장 관리자용 MQTT 경고 알림 수신 모니터 (edge_guard/alerts).

사용 예:
    python3 -m demo.manager_monitor --host 127.0.0.1 --port 1883
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from orchestrator.mqtt_client import DEFAULT_ALERT_TOPIC


def format_alert(payload: dict[str, Any]) -> str:
    ts = payload.get("timestamp", "")
    oid = payload.get("order_id", "UNKNOWN")
    reason = payload.get("reason", "")
    note = payload.get("note", "")
    return (
        "\n==================================================\n"
        f"🚨 [매장 관리자 경고 알림] {ts}\n"
        f"  주문 ID  : {oid}\n"
        f"  차단/신고: {reason}\n"
        f"  요청사항 : {note}\n"
        "=================================================="
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="매장 관리자 MQTT 알림 수신기")
    p.add_argument("--host", default="127.0.0.1", help="MQTT 브로커 호스트")
    p.add_argument("--port", type=int, default=1883, help="MQTT 브로커 포트")
    p.add_argument("--topic", default=DEFAULT_ALERT_TOPIC, help="구독할 알림 토픽")
    args = p.parse_args(argv)

    try:
        import paho.mqtt.client as mqtt  # type: ignore[import-not-found]
    except ImportError:
        print("paho-mqtt가 설치되지 않았습니다. 'pip install paho-mqtt' 후 실행하세요.", file=sys.stderr)
        return 1

    callback_api = getattr(mqtt, "CallbackAPIVersion", None)
    client = (
        mqtt.Client(callback_api.VERSION2, client_id="edge-injection-guard-manager")
        if callback_api is not None
        else mqtt.Client(client_id="edge-injection-guard-manager")
    )

    def on_connect(c: Any, _userdata: Any, _flags: Any, _rc: Any, _props: Any = None) -> None:
        print(f"[MANAGER] 알림 대기 중... mqtt://{args.host}:{args.port}/{args.topic}")
        c.subscribe(args.topic)

    def on_message(_c: Any, _userdata: Any, msg: Any) -> None:
        try:
            data = json.loads(msg.payload.decode("utf-8"))
            print(format_alert(data), flush=True)
        except Exception:
            print(f"[ALERT RAW] {msg.payload.decode('utf-8', errors='replace')}", flush=True)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.host, args.port, keepalive=60)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("\n[MANAGER] 종료합니다.")
    finally:
        client.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
