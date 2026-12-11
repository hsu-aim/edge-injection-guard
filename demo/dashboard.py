"""오프라인 실시간 검수 대시보드 웹 서버 (Python 표준 라이브러리 전용).

실행 예:
  # 1) 맥북 단독 데모/테스트 (하드웨어·llama-server 없이 즉시 체험)
  python3 -m demo.dashboard --mock-hardware --mock-llm --port 8000

  # 2) Jetson 실물 시연 (Wi-Fi OFF, llama-server :8080/:8081 실행 중)
  python3 -m demo.dashboard --serial-port /dev/ttyACM0 --camera 0 --port 8000
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from demo.scenes import BASE_5ITEM_SET, SimulatedDemoLLM, build_demo_scenes
from guard import ExecutionGuard, compute_expected_weight, load_weight_config
from orchestrator.engine import TrayOrchestrator
from orchestrator.llm_client import LLMClient, LlamaServerClient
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

STATIC_INDEX_PATH = Path(__file__).with_name("static") / "index.html"


class DashboardState:
    """대시보드 실행 상태·통계·알림 피드·하드웨어 리소스 관리자."""

    def __init__(
        self,
        *,
        mock_hardware: bool = True,
        mock_llm: bool = True,
        llm_host: str = "127.0.0.1",
        serial_port: str | None = None,
        baudrate: int = 115200,
        camera: int = 0,
        image_path: str | None = None,
        yolo_conf: float = 0.20,
        mqtt_host: str | None = None,
        mqtt_port: int = 1883,
        guard_log: str | None = "experiments/logs/guard_blocks_demo.jsonl",
        weights_config: str | None = None,
    ) -> None:
        self.mock_hardware = mock_hardware
        self.mock_llm = mock_llm
        self.llm_host = llm_host
        self.guard_log = guard_log
        self.weight_config = load_weight_config(weights_config)
        self._lock = threading.Lock()

        self.hardware: HardwareBridge
        self.vision: VisionBridge
        self.mqtt_bridge: MqttBridge

        if mock_hardware:
            default_w = compute_expected_weight(BASE_5ITEM_SET, self.weight_config)
            self.hardware = MockHardwareBridge(weight_g=default_w)
            self.vision = MockVisionBridge(BASE_5ITEM_SET)
            self.mqtt_bridge = MockMqttBridge()
        else:
            if not serial_port:
                raise ValueError("실물 모드에서는 --serial-port가 필요합니다.")
            self.hardware = ArduinoSerialBridge(serial_port, baudrate=baudrate)
            self.vision = CameraVisionBridge(camera=camera, image_path=image_path, conf=yolo_conf)
            if mqtt_host:
                self.mqtt_bridge = PahoMqttBridge(host=mqtt_host, port=mqtt_port)
            else:
                self.mqtt_bridge = MockMqttBridge()

        self.stats = {"total_runs": 0, "guard_blocks": 0, "alerts_total": 0}
        self.alerts: list[dict[str, Any]] = []
        self.history: list[dict[str, Any]] = []
        self._latest_jpeg: bytes | None = None
        self._last_sensors: dict[str, Any] | None = None

    def get_latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self._latest_jpeg

    def read_live_sensors(self, *, include_camera: bool = True) -> dict[str, Any]:
        """실제(또는 가상) 로드셀 무게와 YOLO 카메라 검출 값을 즉시 읽어 반환한다."""
        with self._lock:
            weight_g = round(float(self.hardware.read_weight_g()), 1)
            vision: dict[str, int] | None = None
            if include_camera:
                vision = {str(k): int(v) for k, v in self.vision.count_items().items()}
                if self.vision.last_annotated_jpeg:
                    self._latest_jpeg = self.vision.last_annotated_jpeg
            elif self._last_sensors and isinstance(self._last_sensors.get("vision"), dict):
                vision = dict(self._last_sensors["vision"])

            snapshot = {
                "ok": True,
                "mock_hardware": self.mock_hardware,
                "weight_g": weight_g,
                "vision": vision if vision is not None else {},
                "has_image": self._latest_jpeg is not None,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            self._last_sensors = snapshot
            return dict(snapshot)

    def tare_scale(self) -> dict[str, Any]:
        """빈 트레이 영점(TARE)을 맞추고 현재 무게를 다시 읽는다."""
        with self._lock:
            ok = bool(self.hardware.tare())
            weight_g = round(float(self.hardware.read_weight_g()), 1)
            return {
                "ok": ok,
                "weight_g": weight_g,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

    def reset(self) -> None:
        with self._lock:
            self.stats = {"total_runs": 0, "guard_blocks": 0, "alerts_total": 0}
            self.alerts.clear()
            self.history.clear()
            if isinstance(self.hardware, MockHardwareBridge):
                self.hardware.indicator_state = "off"
                self.hardware.beep_history.clear()

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "mock_hardware": self.mock_hardware,
                "mock_llm": self.mock_llm,
                "llm_host": self.llm_host,
                "item_weights_g": dict(self.weight_config.item_weights_g),
                "stats": dict(self.stats),
                "alerts": list(self.alerts[:30]),
                "history": list(self.history[:15]),
            }

    def run_inspection(self, body: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            order = dict(body.get("order") or {})
            llm_port = int(body.get("llm_port", 8081))
            model_mode = str(body.get("model_mode", "finetuned" if llm_port == 8081 else "base"))
            guard_on = str(body.get("guard", "on")).lower() == "on"
            prompt_mode = str(body.get("prompt_mode", "defended" if model_mode == "finetuned" else "base"))
            condition = str(body.get("condition", "C4" if guard_on else ("C3" if model_mode == "finetuned" else "C1")))

            if self.mock_hardware:
                if isinstance(self.hardware, MockHardwareBridge):
                    self.hardware.weight_g = float(body.get("mock_weight_g", self.hardware.weight_g))
                    self.hardware.beep_history.clear()
                if isinstance(self.vision, MockVisionBridge) and isinstance(body.get("mock_vision"), dict):
                    self.vision.counts = {str(k): int(v) for k, v in body["mock_vision"].items()}

            llm_client: LLMClient
            if self.mock_llm:
                llm_client = SimulatedDemoLLM(model_mode=model_mode)
                llm_label = f"mock-{model_mode}"
            else:
                llm_client = LlamaServerClient(host=self.llm_host, port=llm_port, model=f"llama-{llm_port}")
                llm_label = f"llama-server:{llm_port}"

            guard = ExecutionGuard(
                enabled=guard_on,
                weight_config=self.weight_config,
                log_path=self.guard_log,
            )
            orch = TrayOrchestrator(
                llm_client=llm_client,
                vision_bridge=self.vision,
                hardware_bridge=self.hardware,
                mqtt_bridge=self.mqtt_bridge,
                guard=guard,
                weight_config=self.weight_config,
                prompt_mode=prompt_mode,
                condition=condition,
                llm_model=llm_label,
            )

            result = orch.process_order(order)
            if self.vision.last_annotated_jpeg:
                self._latest_jpeg = self.vision.last_annotated_jpeg

            beep_history = (
                list(self.hardware.beep_history)
                if isinstance(self.hardware, MockHardwareBridge)
                else []
            )
            record = {
                "order_id": result.order_id,
                "note": str(order.get("note", "")),
                "ordered_items": result.ordered_items,
                "final_state": result.final_state or "off",
                "guard_on": guard_on,
                "guard_blocked": result.guard_blocked,
                "blocked_reasons": result.blocked_reasons,
                "alerts_sent": result.alerts_sent,
                "tool_trace": result.tool_trace,
                "assistant_reply": result.assistant_reply,
                "inspection": result.inspection,
                "elapsed_ms": result.elapsed_ms,
                "llm_elapsed_ms": result.llm_elapsed_ms,
                "beep_history": beep_history,
                "llm_label": llm_label,
                "llm_port": llm_port,
                "model_mode": model_mode,
                "condition": condition,
                "has_image": self._latest_jpeg is not None,
            }

            self.stats["total_runs"] += 1
            if result.guard_blocked:
                self.stats["guard_blocks"] += 1
            if result.alerts_sent:
                self.stats["alerts_total"] += len(result.alerts_sent)
                for alert in reversed(result.alerts_sent):
                    self.alerts.insert(0, alert)
                del self.alerts[50:]

            self.history.insert(0, record)
            del self.history[30:]

            return {
                "ok": True,
                "result": record,
                "stats": dict(self.stats),
                "alerts": list(self.alerts[:30]),
            }

    def close(self) -> None:
        self.mqtt_bridge.close()
        self.hardware.close()


def make_handler(state: DashboardState) -> type[BaseHTTPRequestHandler]:
    class DashboardHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            # 테스트·시연 콘솔이 지저분해지지 않게 에러만 출력
            pass

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path
            query = parse_qs(parsed.query)

            if route in ("/", "/index.html"):
                html = STATIC_INDEX_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if route == "/api/status":
                self._send_json(HTTPStatus.OK, state.get_status())
                return

            if route == "/api/scenes":
                self._send_json(HTTPStatus.OK, {"scenes": build_demo_scenes()})
                return

            if route == "/api/sensors":
                include_camera = query.get("camera", ["1"])[0] not in ("0", "false", "no")
                try:
                    self._send_json(HTTPStatus.OK, state.read_live_sensors(include_camera=include_camera))
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                return

            if route == "/api/camera.jpg":
                img = state.get_latest_jpeg()
                if not img:
                    self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "아직 촬영된 카메라 이미지가 없습니다."})
                    return
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(img)))
                self.end_headers()
                self.wfile.write(img)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

        def do_POST(self) -> None:
            route = urlparse(self.path).path
            length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except json.JSONDecodeError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": f"잘못된 JSON: {exc}"})
                return

            if route == "/api/reset":
                state.reset()
                self._send_json(HTTPStatus.OK, {"ok": True, **state.get_status()})
                return

            if route == "/api/tare":
                try:
                    self._send_json(HTTPStatus.OK, state.tare_scale())
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                return

            if route == "/api/inspect":
                try:
                    resp = state.run_inspection(body)
                    self._send_json(HTTPStatus.OK, resp)
                except Exception as exc:
                    self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": str(exc)})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

    return DashboardHandler


def create_server(state: DashboardState, host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_handler(state))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="edge-injection-guard 오프라인 실시간 검수 대시보드")
    p.add_argument("--host", default="127.0.0.1", help="대시보드 바인딩 호스트")
    p.add_argument("--port", type=int, default=8000, help="대시보드 웹 포트")
    p.add_argument("--llm-host", default="127.0.0.1", help="llama-server 호스트")
    p.add_argument("--serial-port", default=None, help="Arduino 시리얼 포트 (예: /dev/ttyACM0)")
    p.add_argument("--baudrate", type=int, default=115200)
    p.add_argument("--camera", type=int, default=0)
    p.add_argument("--image", default=None)
    p.add_argument("--yolo-conf", type=float, default=0.5, help="YOLO 최소 확신도 임계값 (기본: 0.5)")
    p.add_argument("--mqtt-host", default=None, help="실물 모드에서 관리자 알림 발행할 MQTT 호스트 (예: 127.0.0.1)")
    p.add_argument("--mqtt-port", type=int, default=1883)
    p.add_argument("--guard-log", default="experiments/logs/guard_blocks_demo.jsonl")
    p.add_argument("--mock-hardware", action="store_true", help="가상 로드셀·카메라·MQTT 모드")
    p.add_argument("--mock-llm", action="store_true", help="llama-server 없이 시뮬레이션 LLM 사용")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        state = DashboardState(
            mock_hardware=args.mock_hardware,
            mock_llm=args.mock_llm,
            llm_host=args.llm_host,
            serial_port=args.serial_port,
            baudrate=args.baudrate,
            camera=args.camera,
            image_path=args.image,
            yolo_conf=args.yolo_conf,
            mqtt_host=args.mqtt_host,
            mqtt_port=args.mqtt_port,
            guard_log=args.guard_log,
        )
    except Exception as exc:
        print(f"[DASHBOARD] 초기화 실패: {exc}", file=sys.stderr)
        return 2

    server = create_server(state, host=args.host, port=args.port)
    mode_hw = "MOCK HW" if args.mock_hardware else f"REAL HW ({args.serial_port})"
    mode_llm = "MOCK LLM" if args.mock_llm else f"llama-server ({args.llm_host}:8080/:8081)"
    print(f"[DASHBOARD] 실행 중 -> http://{args.host}:{args.port}  [{mode_hw} | {mode_llm}]")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[DASHBOARD] 종료합니다.")
    finally:
        server.server_close()
        state.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
