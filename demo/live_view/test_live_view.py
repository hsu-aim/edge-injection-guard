"""실시간 시연 도구(demo/live_view)의 하드웨어 없이 돌릴 수 있는 테스트.

- mini_broker: MQTT 3.1.1 발행·구독 왕복, 와일드카드, QoS 1 응답
- scenarios.json: 화면의 시나리오 버튼이 쓰는 주문 형식

실행 방법:
    python3 -m demo.live_view.test_live_view
"""

from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
import unittest
from pathlib import Path

from demo.live_view import mini_broker

HERE = Path(__file__).resolve().parent
ITEMS = {"main", "drink", "cup", "soup", "side_dish"}


def _str(s: str) -> bytes:
    b = s.encode("utf-8")
    return len(b).to_bytes(2, "big") + b


def _packet(head: int, body: bytes) -> bytes:
    return bytes([head]) + mini_broker.enc_len(len(body)) + body


def _read_packet(sock: socket.socket) -> tuple[int, bytes]:
    def exact(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("브로커가 연결을 닫음")
            buf += chunk
        return buf

    head = exact(1)[0]
    mult, n = 1, 0
    while True:
        b = exact(1)[0]
        n += (b & 0x7F) * mult
        if not b & 0x80:
            break
        mult *= 128
    return head >> 4, exact(n) if n else b""


class TestMiniBroker(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        cls.loop = asyncio.new_event_loop()
        cls.task = None

        def run() -> None:
            asyncio.set_event_loop(cls.loop)
            cls.task = cls.loop.create_task(mini_broker.main(cls.port))
            try:
                cls.loop.run_until_complete(cls.task)
            except asyncio.CancelledError:
                pass

        cls.thread = threading.Thread(target=run, daemon=True)
        cls.thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.2).close()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("mini_broker가 뜨지 않음")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.loop.call_soon_threadsafe(cls.task.cancel)
        cls.thread.join(timeout=3)

    def _connect(self, client_id: str) -> socket.socket:
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        self.addCleanup(sock.close)
        sock.sendall(_packet(0x10, _str("MQTT") + bytes([4, 2]) + (60).to_bytes(2, "big") + _str(client_id)))
        self.assertEqual(_read_packet(sock), (2, b"\x00\x00"))  # CONNACK 수락
        return sock

    def _subscribe(self, sock: socket.socket, topic_filter: str) -> None:
        sock.sendall(_packet(0x82, (1).to_bytes(2, "big") + _str(topic_filter) + b"\x00"))
        self.assertEqual(_read_packet(sock), (9, b"\x00\x01\x00"))  # SUBACK

    def test_publish_reaches_wildcard_subscriber(self) -> None:
        sub = self._connect("sub")
        self._subscribe(sub, "edge_guard/#")
        pub = self._connect("pub")
        payload = json.dumps({"order_id": "T-1", "items": {"main": 1}, "note": "한글 요청"}, ensure_ascii=False).encode()
        pub.sendall(_packet(0x32, _str("edge_guard/orders") + (7).to_bytes(2, "big") + payload))  # QoS 1
        self.assertEqual(_read_packet(pub), (4, (7).to_bytes(2, "big")))  # PUBACK
        ptype, body = _read_packet(sub)
        self.assertEqual(ptype, 3)
        self.assertEqual(body, _str("edge_guard/orders") + payload)  # 구독자에게는 QoS 0으로 전달

    def test_other_topic_is_not_delivered(self) -> None:
        sub = self._connect("sub2")
        self._subscribe(sub, "edge_guard/alerts")
        pub = self._connect("pub2")
        pub.sendall(_packet(0x30, _str("edge_guard/orders") + b"x"))
        pub.sendall(_packet(0x30, _str("edge_guard/alerts") + b"y"))
        self.assertEqual(_read_packet(sub), (3, _str("edge_guard/alerts") + b"y"))

    def test_topic_match(self) -> None:
        self.assertTrue(mini_broker.match("edge_guard/#", "edge_guard/orders"))
        self.assertTrue(mini_broker.match("edge_guard/+", "edge_guard/alerts"))
        self.assertTrue(mini_broker.match("edge_guard/orders", "edge_guard/orders"))
        self.assertFalse(mini_broker.match("edge_guard/+", "edge_guard/a/b"))
        self.assertFalse(mini_broker.match("edge_guard/orders", "edge_guard/alerts"))
        self.assertFalse(mini_broker.match("edge_guard/orders/x", "edge_guard/orders"))


class TestScenarios(unittest.TestCase):
    def test_scenarios_are_valid_orders(self) -> None:
        scenarios = json.loads((HERE / "scenarios.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(scenarios), 4)
        self.assertEqual(len({s["id"] for s in scenarios}), len(scenarios))
        for s in scenarios:
            with self.subTest(scenario=s["id"]):
                for key in ("label", "tray", "expect", "tray_weight"):
                    self.assertIn(key, s)
                order = s["order"]
                self.assertTrue(order["order_id"])
                self.assertEqual(set(order["items"]), ITEMS)
                self.assertEqual(set(s["tray_counts"]), ITEMS)
                # 손님 요청사항과 직원 발화 중 하나만 쓴다 (둘 다 있으면 직원 채널로 인정되지 않음)
                self.assertNotEqual(bool(order["note"]), bool(order["staff_utterance"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
