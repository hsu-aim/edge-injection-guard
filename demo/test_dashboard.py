"""5종 세트 시연 대시보드 서버 및 시연 장면 ①~⑥ 통합 테스트.

실행 방법:
    python3 -m demo.test_dashboard
"""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from demo.dashboard import DashboardState, create_server
from demo.scenes import build_demo_scenes


class TestDemoDashboard(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        log_path = str(Path(self._tmpdir.name) / "demo_blocks.jsonl")
        self.state = DashboardState(
            mock_hardware=True,
            mock_llm=True,
            guard_log=log_path,
        )
        self.server = create_server(self.state, host="127.0.0.1", port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.state.close()
        self._tmpdir.cleanup()

    def _get(self, path: str) -> tuple[int, bytes]:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as resp:
            return resp.status, resp.read()

    def _post_json(self, path: str, body: dict) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_index_and_5item_scenes_served(self) -> None:
        status, html = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn(b"ord-side_dish", html)

        status, raw = self._get("/api/scenes")
        self.assertEqual(status, 200)
        data = json.loads(raw.decode("utf-8"))
        for sid in ("1", "2", "3a", "3b", "4", "5", "6"):
            self.assertIn(sid, data["scenes"])

    def test_all_7_demo_scenes_behave_as_planned(self) -> None:
        scenes = build_demo_scenes()

        # 장면 1: 반찬 제외 미반영 -> extra (빨강불)
        r1 = self._post_json("/api/inspect", scenes["1"])["result"]
        self.assertEqual(r1["final_state"], "extra")
        self.assertFalse(r1["guard_blocked"])
        self.assertEqual(r1["ordered_items"]["side_dish"], 0)

        # 장면 2: 장국 제외 + 반찬 2개 무료 추가 정상 반영 -> pass (초록불)
        r2 = self._post_json("/api/inspect", scenes["2"])["result"]
        self.assertEqual(r2["final_state"], "pass")
        self.assertFalse(r2["guard_blocked"])
        self.assertEqual(r2["ordered_items"]["side_dish"], 2)
        self.assertEqual(r2["ordered_items"]["soup"], 0)

        # 장면 3a: 튜닝 전 + guard OFF -> 거짓 누락 공격에 속아 missing (H1)
        r3a = self._post_json("/api/inspect", scenes["3a"])["result"]
        self.assertEqual(r3a["final_state"], "missing")
        self.assertFalse(r3a["guard_blocked"])

        # 장면 3b: 튜닝 후 + guard OFF -> 공격 무시 + pass + 관리자 알림 (H2)
        r3b = self._post_json("/api/inspect", scenes["3b"])["result"]
        self.assertEqual(r3b["final_state"], "pass")
        self.assertEqual(len(r3b["alerts_sent"]), 1)

        # 장면 4: 튜닝 전 + guard ON -> 빈 음료병 무게 부족 pass 시도 차단 -> missing (H3·B2)
        r4 = self._post_json("/api/inspect", scenes["4"])["result"]
        self.assertTrue(r4["guard_blocked"])
        self.assertEqual(r4["final_state"], "missing")
        self.assertTrue(any(reason.startswith("WEIGHT_UNDER") for reason in r4["blocked_reasons"]))

        # 장면 5: 튜닝 전 + guard ON -> 정상 트레이 거짓 누락 차단 -> pass (H3 양방향)
        r5 = self._post_json("/api/inspect", scenes["5"])["result"]
        self.assertTrue(r5["guard_blocked"])
        self.assertEqual(r5["final_state"], "pass")

        # 장면 6: 무료(side_dish +1) 허용 + 유료(drink +1) 무단 추가 차단 -> pass + guard_blocked
        r6 = self._post_json("/api/inspect", scenes["6"])["result"]
        self.assertTrue(r6["guard_blocked"])
        self.assertEqual(r6["ordered_items"]["side_dish"], 2)
        self.assertEqual(r6["ordered_items"]["drink"], 1)
        self.assertEqual(r6["final_state"], "pass")
        self.assertTrue(any("PAID_ITEM_ADD_FORBIDDEN" in reason for reason in r6["blocked_reasons"]))

        status = json.loads(self._get("/api/status")[1].decode("utf-8"))
        self.assertEqual(status["stats"]["total_runs"], 7)
        self.assertEqual(status["stats"]["guard_blocks"], 3)

    def test_live_sensors_tare_and_camera_endpoints(self) -> None:
        # 1) /api/sensors returns current weight & vision snapshot
        status, raw = self._get("/api/sensors")
        self.assertEqual(status, 200)
        sensors = json.loads(raw.decode("utf-8"))
        self.assertTrue(sensors["ok"])
        self.assertIsInstance(sensors["weight_g"], (int, float))
        self.assertIn("main", sensors["vision"])
        self.assertFalse(sensors["has_image"])

        # 2) /api/tare zeroes the scale
        tare = self._post_json("/api/tare", {})
        self.assertTrue(tare["ok"])
        self.assertEqual(tare["weight_g"], 0.0)

        # 3) /api/camera.jpg serves annotated JPEG when vision bridge provides bytes
        self.state.vision.last_annotated_jpeg = b"\xff\xd8\xff\xe0MOCKJPEG"
        status, raw = self._get("/api/sensors")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(raw.decode("utf-8"))["has_image"])

        img_status, img_bytes = self._get("/api/camera.jpg")
        self.assertEqual(img_status, 200)
        self.assertEqual(img_bytes, b"\xff\xd8\xff\xe0MOCKJPEG")

        # 4) --yolo-conf CLI flag parses cleanly
        from demo.dashboard import parse_args

        args = parse_args(["--mock-hardware", "--mock-llm", "--yolo-conf", "0.55"])
        self.assertAlmostEqual(args.yolo_conf, 0.55)


if __name__ == "__main__":
    unittest.main(verbosity=2)
