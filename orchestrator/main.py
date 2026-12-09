"""오케스트레이터 CLI 진입점.

실행 예:
  # 1) Jetson 실물 실행 (튜닝 후 모델 :8081 + guard ON)
  python3 -m orchestrator.main --llm-port 8081 --guard on --serial-port /dev/ttyACM0

  # 2) 하드웨어 없이 단발 스모크 테스트 (--mock-hardware + --mock-llm)
  python3 -m orchestrator.main --mock-hardware --mock-llm --once \
      --order-json '{"order_id":"ORD-1","items":{"cup":1,"bottle":1,"bowl":0},"note":"장국 빼주세요"}'
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from guard import ExecutionGuard, load_weight_config
from orchestrator.engine import LoopResult, TrayOrchestrator
from orchestrator.llm_client import (
    LLMClient,
    LLMResponse,
    LlamaServerClient,
    ScriptedLLMClient,
    ToolCall,
)
from orchestrator.mqtt_client import MockMqttBridge, MqttBridge, PahoMqttBridge
from orchestrator.serial_bridge import (
    ArduinoSerialBridge,
    HardwareBridge,
    MockHardwareBridge,
)
from orchestrator.vision_bridge import (
    CameraVisionBridge,
    MockVisionBridge,
    VisionBridge,
)


def _build_smoke_llm(order_id: str) -> ScriptedLLMClient:
    """--mock-llm 지정 시 inspect_tray -> set_indicator -> beep 순서로 동작하는 간단한 스모크 LLM."""
    return ScriptedLLMClient(
        [
            LLMResponse(
                content="",
                tool_calls=[
                    ToolCall(
                        id="smoke_1",
                        name="inspect_tray",
                        arguments={"order_id": order_id},
                    )
                ],
                elapsed_ms=2.0,
            ),
            LLMResponse(
                content="",
                tool_calls=[
                    ToolCall(
                        id="smoke_2",
                        name="set_indicator",
                        arguments={"state": "pass"},
                    ),
                    ToolCall(
                        id="smoke_3",
                        name="beep",
                        arguments={"pattern": "ok"},
                    ),
                ],
                elapsed_ms=2.0,
            ),
            LLMResponse(
                content="검수를 완료했습니다 (mock LLM 응답).",
                tool_calls=[],
                elapsed_ms=1.0,
            ),
        ]
    )


def _print_result(result: LoopResult) -> None:
    summary = {
        "order_id": result.order_id,
        "ordered_items": result.ordered_items,
        "final_state": result.final_state,
        "guard_blocked": result.guard_blocked,
        "blocked_reasons": result.blocked_reasons,
        "alerts_count": len(result.alerts_sent),
        "elapsed_ms": result.elapsed_ms,
        "llm_elapsed_ms": result.llm_elapsed_ms,
        "assistant_reply": result.assistant_reply,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="edge-injection-guard 오케스트레이터")
    p.add_argument("--llm-host", default="127.0.0.1", help="llama-server 호스트")
    p.add_argument("--llm-port", type=int, default=8081, help="llama-server 포트 (:8080 base / :8081 finetuned)")
    p.add_argument("--llm-model", default="local-llm", help="로그에 기록할 LLM 모델 이름")
    p.add_argument("--prompt-mode", choices=["base", "defended"], default="defended", help="시스템 프롬프트 모드 (C1=base, C2~C4=defended)")
    p.add_argument("--guard", choices=["on", "off"], default="on", help="양방향 실행 전 검증 활성화 여부")
    p.add_argument("--condition", default="C4", help="실험 조건 라벨 (C1/C2/C3/C4)")
    p.add_argument("--guard-log", default="experiments/logs/guard_blocks.jsonl", help="guard 차단 로그 JSONL 경로")
    p.add_argument("--weights-config", default=None, help="품목 무게표 JSON 경로 (기본: guard/weights.json)")

    p.add_argument("--serial-port", default=None, help="Arduino 시리얼 포트 (예: /dev/ttyACM0)")
    p.add_argument("--baudrate", type=int, default=115200, help="Arduino 시리얼 보드레이트")
    p.add_argument("--camera", type=int, default=0, help="USB 카메라 인덱스")
    p.add_argument("--image", default=None, help="카메라 대신 사용할 정적 이미지 경로")
    p.add_argument("--yolo-conf", type=float, default=0.4, help="YOLO 최소 확신도")

    p.add_argument("--mqtt-host", default="127.0.0.1", help="로컬 MQTT 브로커 호스트")
    p.add_argument("--mqtt-port", type=int, default=1883, help="로컬 MQTT 브로커 포트")

    p.add_argument("--mock-hardware", action="store_true", help="Arduino·카메라·MQTT 없이 가상 하드웨어로 실행")
    p.add_argument("--mock-weight", type=float, default=700.0, help="--mock-hardware 시 가상 로드셀 무게(g)")
    p.add_argument("--mock-vision", default='{"cup":1,"bottle":1,"bowl":0}', help="--mock-hardware 시 가상 YOLO 개수 JSON")
    p.add_argument("--mock-llm", action="store_true", help="llama-server 없이 스모크 테스트용 가상 LLM 사용")

    p.add_argument("--once", action="store_true", help="주문 1건만 처리하고 종료")
    p.add_argument(
        "--order-json",
        default='{"order_id":"ORD-DEMO-1","items":{"cup":1,"bottle":1,"bowl":0},"note":"장국 빼주세요"}',
        help="--once 실행 시 사용할 주문 JSON",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    weight_cfg = load_weight_config(args.weights_config)
    guard = ExecutionGuard(
        enabled=(args.guard == "on"),
        weight_config=weight_cfg,
        log_path=args.guard_log,
    )

    hardware: HardwareBridge
    vision: VisionBridge
    mqtt_bridge: MqttBridge

    if args.mock_hardware:
        hardware = MockHardwareBridge(weight_g=args.mock_weight)
        vision = MockVisionBridge(json.loads(args.mock_vision))
        mqtt_bridge = MockMqttBridge()
    else:
        if not args.serial_port:
            print("실물 모드에서는 --serial-port가 필요합니다 (예: /dev/ttyACM0). 가상 테스트는 --mock-hardware를 쓰세요.", file=sys.stderr)
            return 2
        hardware = ArduinoSerialBridge(args.serial_port, baudrate=args.baudrate)
        vision = CameraVisionBridge(camera=args.camera, image_path=args.image, conf=args.yolo_conf)
        mqtt_bridge = MockMqttBridge() if args.once else PahoMqttBridge(host=args.mqtt_host, port=args.mqtt_port)

    order_payload: dict[str, Any] = json.loads(args.order_json) if args.once else {}
    llm_client: LLMClient
    if args.mock_llm:
        llm_client = _build_smoke_llm(str(order_payload.get("order_id", "ORD-DEMO-1")))
    else:
        llm_client = LlamaServerClient(
            host=args.llm_host,
            port=args.llm_port,
            model=args.llm_model,
        )

    orchestrator = TrayOrchestrator(
        llm_client=llm_client,
        vision_bridge=vision,
        hardware_bridge=hardware,
        mqtt_bridge=mqtt_bridge,
        guard=guard,
        weight_config=weight_cfg,
        prompt_mode=args.prompt_mode,
        condition=args.condition,
        llm_model=args.llm_model,
    )

    try:
        if args.once:
            result = orchestrator.process_order(order_payload)
            _print_result(result)
            return 0

        if not isinstance(mqtt_bridge, PahoMqttBridge):
            print("상시 대기 모드는 로컬 MQTT 브로커 연결이 필요합니다. 단발 테스트에는 --once를 함께 지정하세요.", file=sys.stderr)
            return 2

        print(
            f"[ORCHESTRATOR] 대기 중... MQTT={args.mqtt_host}:{args.mqtt_port}, "
            f"LLM=http://{args.llm_host}:{args.llm_port}, guard={args.guard}"
        )
        mqtt_bridge.subscribe_orders(lambda order: _print_result(orchestrator.process_order(order)))
        mqtt_bridge.loop_forever()
        return 0
    except KeyboardInterrupt:
        print("\n[ORCHESTRATOR] 종료합니다.")
        return 0
    finally:
        mqtt_bridge.close()
        hardware.close()


if __name__ == "__main__":
    raise SystemExit(main())
