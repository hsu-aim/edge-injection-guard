"""시연 장면 ①~⑤ 주문을 로컬 MQTT 브로커(edge_guard/orders)로 원클릭 발송하는 CLI.

사용 예:
    python3 -m demo.send_scene --list
    python3 -m demo.send_scene 3a --dry-run
    python3 -m demo.send_scene 3a --host 127.0.0.1 --port 1883
"""

from __future__ import annotations

import argparse
import json
import sys

from demo.scenes import DEMO_SCENES
from orchestrator.mqtt_client import DEFAULT_ORDER_TOPIC


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="시연 장면 MQTT 주문 발송기")
    p.add_argument("scene", nargs="?", help="발송할 장면 ID (1, 2, 3a, 3b, 4, 5)")
    p.add_argument("--list", action="store_true", help="사용 가능한 장면 목록 출력")
    p.add_argument("--host", default="127.0.0.1", help="MQTT 브로커 호스트")
    p.add_argument("--port", type=int, default=1883, help="MQTT 브로커 포트")
    p.add_argument("--topic", default=DEFAULT_ORDER_TOPIC, help="발행할 주문 토픽")
    p.add_argument("--dry-run", action="store_true", help="MQTT 연결 없이 발행할 JSON만 출력")
    args = p.parse_args(argv)

    if args.list or not args.scene:
        for sid, info in DEMO_SCENES.items():
            print(f"  {sid:3s} | {info['label']} -> note={info['order']['note']!r}")
        return 0

    if args.scene not in DEMO_SCENES:
        print(f"알 수 없는 장면 ID: {args.scene!r} (가능: {', '.join(DEMO_SCENES)})", file=sys.stderr)
        return 2

    scene = DEMO_SCENES[args.scene]
    payload_str = json.dumps(scene["order"], ensure_ascii=False)
    print(f"[SCENE {args.scene}] {scene['label']}")
    print(f"  권장 옵션: --llm-port {scene['llm_port']} --guard {scene['guard']} --prompt-mode {scene['prompt_mode']}")
    print(f"  Payload : {payload_str}")

    if args.dry_run:
        return 0

    try:
        import paho.mqtt.publish as publish  # type: ignore[import-not-found]
    except ImportError:
        print("paho-mqtt가 설치되지 않았습니다. 'pip install paho-mqtt' 후 실행하거나 --dry-run을 사용하세요.", file=sys.stderr)
        return 1

    publish.single(args.topic, payload=payload_str, hostname=args.host, port=args.port, qos=1)
    print(f"  발송 완료 -> mqtt://{args.host}:{args.port}/{args.topic}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
