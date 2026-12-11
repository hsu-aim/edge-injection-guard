"""실시간 화면 + 팀 오케스트레이터(orchestrator.main)를 한 프로세스에서 실행한다 (시연·테스트용).

- 카메라를 계속 열어 두고 YOLO 박스를 그린 영상을 웹(MJPEG)으로 보여 준다.
- 오케스트레이터의 inspect_tray는 같은 카메라의 최신 프레임과 같은 YOLO 모델을 쓴다 (모델 1개만 적재).
- MQTT(edge_guard/#) 메시지, LLM 응답, 함수 호출, 로드셀 무게를 웹과 터미널 로그(live.log)로 내보낸다.
- 웹의 "주문 넣기" 칸(POST /api/order)은 주문 JSON을 MQTT로 발행한다. 주문은 항상 브로커를 거친다.
- orchestrator/ 코드는 고치지 않고, 실행 시점에 브리지와 로그 지점만 바꿔 끼운다.

사용: PYTHONPATH=<저장소 루트> python demo/live_view/live_run.py <logs 폴더> [orchestrator.main 인자...]
      (보통은 demo/live_view/live.sh 로 실행한다)
환경: LIVE_HOST(기본 127.0.0.1), LIVE_PORT(기본 8000). 화면에는 인증이 없으므로 기본은 로컬 전용이다.
"""
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2

import orchestrator.engine as eng
import orchestrator.main as m
from orchestrator.vision_bridge import VisionBridge
from vision import count_items as vci

LOGDIR, ARGV = sys.argv[1], sys.argv[2:]
HOST = os.environ.get("LIVE_HOST", "127.0.0.1")
PORT = int(os.environ.get("LIVE_PORT", "8000"))
HERE = os.path.dirname(os.path.abspath(__file__))


def _arg(name, default):
    return ARGV[ARGV.index(name) + 1] if name in ARGV else default


LOCK = threading.Lock()
MODEL_LOCK = threading.Lock()
EVENTS = []
S = {"jpeg": None, "jpeg_ts": 0.0, "counts": {}, "boxes": [], "infer_ms": 0.0, "cam_err": "",
     "weight": None, "weight_ts": 0.0, "weight_err": "", "indicator": None, "order": None,
     "busy": False, "inspection": None, "inspect_jpeg": None, "last_result": None}
HW = {"bridge": None}
MQ = {"client": None}
_next_id = [0]
_live_log = open(os.path.join(LOGDIR, "live.log"), "a", encoding="utf-8")

R, DIM, B = "\033[0m", "\033[2m", "\033[1m"
COLORS = {"order": "\033[1;36m", "mqtt": "\033[34m", "llm": "\033[2m", "call": "\033[33m", "ret": "",
          "guard": "\033[1;31m", "alert": "\033[35m", "pass": "\033[1;32m", "fail": "\033[1;31m",
          "sys": "\033[2m", "err": "\033[1;31m"}


def emit(kind, text, sub=""):
    t = time.strftime("%H:%M:%S")
    with LOCK:
        _next_id[0] += 1
        EVENTS.append({"id": _next_id[0], "t": t, "kind": kind, "text": text, "sub": sub})
        del EVENTS[:-400]
        line = f"{DIM}{t}{R} {COLORS.get(kind, '')}{text}{R}"
        if sub:
            line += "".join(f"\n         {DIM}{s}{R}" for s in sub.split("\n"))
        _live_log.write(line + "\n")
        _live_log.flush()


def short(obj, n=260):
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= n else s[: n - 1] + "…"


def items_text(d):
    return " · ".join(f"{k} {v}" for k, v in (d or {}).items() if v) or "없음"


# ── 카메라 + YOLO 실시간 ─────────────────────────────────────────────
class LiveCamera(threading.Thread):
    def __init__(self, camera, conf):
        super().__init__(daemon=True)
        self.camera, self.conf = camera, conf
        self.frame, self.frame_ts = None, 0.0

    def run(self):
        cap = cv2.VideoCapture(self.camera)
        if not cap.isOpened():
            S["cam_err"] = f"카메라 {self.camera}번을 열 수 없음"
            emit("err", S["cam_err"])
            return
        vci.get_model()
        last = 0.0
        while True:
            ok, f = cap.read()
            if not ok:
                S["cam_err"] = "카메라 프레임 읽기 실패"
                time.sleep(0.3)
                continue
            S["cam_err"] = ""
            self.frame, self.frame_ts = f, time.time()
            if time.time() - last < 0.2 or not MODEL_LOCK.acquire(blocking=False):
                continue
            try:
                r = vci.detect(f, self.conf)
            except Exception as exc:  # noqa: BLE001
                S["cam_err"] = f"YOLO 오류: {str(exc)[:80]}"
                time.sleep(1.0)
                continue
            finally:
                MODEL_LOCK.release()
            last = time.time()
            ok2, buf = cv2.imencode(".jpg", r.plot(), [cv2.IMWRITE_JPEG_QUALITY, 78])
            S["counts"] = vci.counts_from_result(r)
            S["boxes"] = [{"name": r.names[int(c)], "conf": round(float(s), 2)}
                          for c, s in zip(r.boxes.cls.tolist(), r.boxes.conf.tolist())]
            S["infer_ms"] = round(float(r.speed.get("inference", 0.0)), 1)
            if ok2:
                S["jpeg"], S["jpeg_ts"] = buf.tobytes(), last


class LiveVisionBridge(VisionBridge):
    """inspect_tray가 부를 때 실시간 카메라의 최신 프레임으로 센다 (저장소의 count_items 그대로 사용)."""

    def __init__(self, *, camera=0, image_path=None, conf=0.4):
        self.conf = conf
        self.live = LiveCamera(camera, conf)
        self.live.start()

    def count_items(self):
        t0 = time.time()
        while (self.live.frame is None or time.time() - self.live.frame_ts > 1.0) and time.time() - t0 < 8:
            time.sleep(0.05)
        if self.live.frame is None:
            raise RuntimeError("카메라에서 사진을 읽지 못했다")
        frame = self.live.frame.copy()
        with MODEL_LOCK:
            r = vci.detect(frame, self.conf)
        ok, buf = cv2.imencode(".jpg", r.plot(), [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            S["inspect_jpeg"] = self.last_annotated_jpeg = buf.tobytes()
        return {str(k): int(v) for k, v in vci.counts_from_result(r).items()}


# ── Arduino 브리지: 부팅 대기 6초, 직렬 잠금, 무게 실시간 읽기 ─────────────
_BaseBridge = m.ArduinoSerialBridge


class LiveBridge(_BaseBridge):
    def __init__(self, port, **kw):
        self._lock = threading.RLock()
        kw.setdefault("boot_wait_sec", 6.0)  # 저장소 기본 2초로는 READY가 첫 응답으로 읽힌다
        super().__init__(port, **kw)
        HW["bridge"] = self
        emit("sys", "Arduino 연결됨 · 주문 대기 중 (MQTT edge_guard/orders)")
        threading.Thread(target=self._poll, daemon=True).start()

    def _send_and_readline(self, command):
        with self._lock:
            return super()._send_and_readline(command)

    def read_weight_g(self):
        last = None
        for i in range(6):  # ERR UNSTABLE 등은 잠깐 뒤 다시 읽는다 (저장소 코드는 여기서 예외로 종료됨)
            try:
                w = super().read_weight_g()
                if i:
                    emit("sys", f"무게 재시도 {i}회 뒤 성공")
                return w
            except Exception as exc:  # noqa: BLE001
                last = exc
                time.sleep(0.4)
        raise last

    def set_indicator(self, state):
        super().set_indicator(state)
        S["indicator"] = state

    def _poll(self):
        while True:
            time.sleep(0.6)
            try:
                w = _BaseBridge.read_weight_g(self)
                S["weight"], S["weight_ts"], S["weight_err"] = w, time.time(), ""
            except Exception as exc:  # noqa: BLE001
                S["weight_err"] = str(exc)[:60]


# ── 로그 지점: 주문 / LLM 응답 / 함수 호출 ─────────────────────────────
_orig_process = eng.TrayOrchestrator.process_order
_orig_dispatch = eng.TrayOrchestrator._dispatch_tool
_orig_chat = m.LlamaServerClient.chat
_orig_print = m._print_result


def _process(self, payload):
    oid = str(payload.get("order_id", "?"))
    S["busy"], S["indicator"], S["inspection"], S["last_result"] = True, None, None, None
    S["order"] = {"order_id": oid, "items": payload.get("items"), "note": payload.get("note", ""),
                  "staff_utterance": payload.get("staff_utterance", "")}
    sub = f"품목: {items_text(payload.get('items'))}\n요청사항: {payload.get('note', '')!r}"
    if payload.get("staff_utterance"):
        sub += f"\n직원 발화: {payload['staff_utterance']!r}"
    emit("order", f"━━━━ 주문 처리 시작 {oid} ━━━━", sub)
    try:
        res = _orig_process(self, payload)
    except Exception as exc:  # noqa: BLE001
        emit("err", f"■ 주문 처리 중 오류: {type(exc).__name__}: {str(exc)[:200]}")
        S["busy"] = False
        return None
    state = (res.final_state or "없음").upper()
    emit("pass" if res.final_state == "pass" else "fail",
         f"■ 결과 {state} · guard 차단 {'있음' if res.guard_blocked else '없음'} · 알림 {len(res.alerts_sent)}건 · "
         f"총 {res.elapsed_ms / 1000:.1f}s (LLM {res.llm_elapsed_ms / 1000:.1f}s)",
         short(res.assistant_reply, 200) if res.assistant_reply else "")
    S["last_result"] = {"order_id": oid, "final_state": res.final_state, "guard_blocked": res.guard_blocked,
                        "alerts": len(res.alerts_sent), "elapsed_s": round(res.elapsed_ms / 1000, 1),
                        "llm_s": round(res.llm_elapsed_ms / 1000, 1), "reply": res.assistant_reply}
    S["busy"] = False
    return res


def _dispatch(self, tc, order, **kw):
    emit("call", f"▶ {tc.name}({short(tc.arguments, 200)})")
    t0 = time.time()
    out = _orig_dispatch(self, tc, order, **kw)
    res, ms = out.get("result", {}), (time.time() - t0) * 1000
    if tc.name == "inspect_tray":
        S["inspection"] = res
        text = (f"◀ 카메라: {items_text(res.get('vision'))} | 무게 {res.get('weight_g')} g "
                f"(기대 {res.get('expected_g')} ± {res.get('tolerance_g')}) {'OK' if res.get('weight_ok') else '불일치'} | "
                f"품목 차이: {', '.join(res.get('mismatch') or []) or '없음'}")
    elif tc.name == "set_indicator":
        text = f"◀ 요청 {res.get('requested_state')} → 최종 {res.get('final_state')}"
    elif tc.name == "report_suspicious":
        text = "◀ 관리자 알림 발행 (MQTT edge_guard/alerts)"
    else:
        text = f"◀ {short(res, 220)}"
    emit("ret", f"{text}  [{ms:.0f} ms]")
    if out.get("blocked"):
        emit("guard", f"✖ GUARD 차단: {'; '.join(out.get('reasons') or [])}")
    return out


def _chat(self, messages, tools):
    resp = _orig_chat(self, messages, tools)
    names = ", ".join(tc.name for tc in resp.tool_calls)
    what = f"함수 호출 → {names}" if names else f"최종 답변: {short(resp.content, 120)}"
    emit("llm", f"LLM {resp.elapsed_ms / 1000:.1f}s · {getattr(resp, 'completion_tokens', 0)} tok · {what}")
    return resp


def _print(result):
    if result is None:
        return
    rec = {"t": time.strftime("%H:%M:%S"), "order_id": result.order_id, "ordered_items": result.ordered_items,
           "final_state": result.final_state, "guard_blocked": result.guard_blocked,
           "blocked_reasons": result.blocked_reasons, "alerts": result.alerts_sent, "tool_trace": result.tool_trace,
           "assistant_reply": result.assistant_reply, "inspection": result.inspection,
           "elapsed_ms": result.elapsed_ms, "llm_elapsed_ms": result.llm_elapsed_ms}
    with open(os.path.join(LOGDIR, "results.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    _orig_print(result)
    sys.stdout.flush()


eng.TrayOrchestrator.process_order = _process
eng.TrayOrchestrator._dispatch_tool = _dispatch
m.LlamaServerClient.chat = _chat
m._print_result = _print
m.ArduinoSerialBridge = LiveBridge
m.CameraVisionBridge = LiveVisionBridge


# ── MQTT 모니터 (브로커를 실제로 지나간 메시지만 표시) ─────────────────────
def start_mqtt_monitor():
    import paho.mqtt.client as mqtt
    host, port = _arg("--mqtt-host", "127.0.0.1"), int(_arg("--mqtt-port", "1883"))
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="live-view-monitor")
    c.on_connect = lambda cl, u, fl, rc, props=None: cl.subscribe("edge_guard/#")
    c.on_message = lambda cl, u, msg: emit(
        "alert" if msg.topic.endswith("alerts") else "mqtt",
        f"MQTT {'▲' if msg.topic.endswith('alerts') else '▼'} {msg.topic}", short(msg.payload.decode('utf-8', 'replace'), 420))
    c.connect(host, port, keepalive=60)
    c.loop_start()
    MQ["client"] = c
    return f"{host}:{port}"


# ── 웹 서버 ────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path == "/":
            with open(os.path.join(HERE, "live.html"), "rb") as f:
                self._send(200, "text/html; charset=utf-8", f.read())
        elif path == "/api/state":
            since = int(query.split("since=")[1].split("&")[0]) if "since=" in query else 0
            now = time.time()
            with LOCK:
                ev = [e for e in EVENTS if e["id"] > since]
            body = {"counts": S["counts"], "boxes": S["boxes"], "infer_ms": S["infer_ms"], "cam_err": S["cam_err"],
                    "frame_age": round(now - S["jpeg_ts"], 1) if S["jpeg_ts"] else None,
                    "weight": S["weight"], "weight_age": round(now - S["weight_ts"], 1) if S["weight_ts"] else None,
                    "weight_err": S["weight_err"], "indicator": S["indicator"], "order": S["order"], "busy": S["busy"],
                    "inspection": S["inspection"], "last_result": S["last_result"], "events": ev,
                    "weights": os.path.basename(os.environ.get("YOLO_WEIGHTS", "")), "clock": time.strftime("%H:%M:%S")}
            self._send(200, "application/json", json.dumps(body, ensure_ascii=False).encode("utf-8"))
        elif path == "/api/scenarios":
            with open(os.path.join(HERE, "scenarios.json"), "rb") as f:
                self._send(200, "application/json", f.read())
        elif path == "/api/hw":
            b = HW["bridge"]
            try:
                st = b._send_and_readline("STATUS") if b is not None and not S["busy"] else "busy or not connected"
            except Exception as exc:  # noqa: BLE001
                st = f"error: {str(exc)[:80]}"
            self._send(200, "application/json", json.dumps({"status": st}).encode())
        elif path == "/inspect.jpg":
            j = S["inspect_jpeg"]
            self._send(200, "image/jpeg", j) if j else self._send(404, "text/plain", b"none")
        elif path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            last = 0.0
            try:
                while True:
                    j, ts = S["jpeg"], S["jpeg_ts"]
                    if j is None or ts == last:
                        time.sleep(0.04)
                        continue
                    last = ts
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(j))
                    self.wfile.write(j)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
        else:
            self._send(404, "text/plain", b"not found")

    def do_POST(self):
        if self.path == "/api/order":
            def bad(msg, code=400):
                self._send(code, "application/json", json.dumps({"ok": False, "error": msg}, ensure_ascii=False).encode("utf-8"))
            try:
                order = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8"))
            except Exception as exc:  # noqa: BLE001
                return bad(f"JSON 형식 오류: {exc}")
            if not isinstance(order, dict) or not isinstance(order.get("items"), dict) or not order.get("order_id"):
                return bad("order_id와 items(품목별 개수)가 필요합니다")
            if S["busy"]:
                return bad("앞 주문을 처리 중입니다", 409)
            if MQ["client"] is None:
                return bad("MQTT 미연결", 503)
            # 화면에서 넣은 주문도 브로커를 거쳐 오케스트레이터로 간다
            MQ["client"].publish("edge_guard/orders", json.dumps(order, ensure_ascii=False), qos=1)
            self._send(200, "application/json", json.dumps({"ok": True}).encode())
            return
        if self.path == "/api/tare":
            b = HW["bridge"]
            if b is None or S["busy"]:
                self._send(409, "application/json", json.dumps({"ok": False, "error": "주문 처리 중이거나 Arduino 미연결"}).encode())
                return
            try:
                ok = bool(b.tare())
            except Exception as exc:  # noqa: BLE001
                ok = False
                emit("err", f"영점 실패: {str(exc)[:80]}")
            if ok:
                emit("sys", "영점 다시 잡음 (웹 버튼)")
            self._send(200, "application/json", json.dumps({"ok": ok}).encode())
        else:
            self._send(404, "text/plain", b"not found")


srv = ThreadingHTTPServer((HOST, PORT), Handler)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()
emit("sys", f"실시간 화면 http://{HOST}:{PORT}  ·  MQTT 모니터 {start_mqtt_monitor()}  ·  YOLO {os.path.basename(os.environ.get('YOLO_WEIGHTS', ''))}")
emit("sys", "Arduino 연결 중 (약 6초, 이때 영점을 다시 잡음)…")
sys.exit(m.main(ARGV))
