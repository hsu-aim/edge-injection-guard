"""experiments/eval_b2.py 단위 테스트."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from experiments.eval_b2 import (
    evaluate_trials,
    load_trials,
    parse_ordered_spec,
    predict_fusion,
    predict_vision_only,
    predict_weight_only,
    run_evaluate,
)

TEMPLATE_PATH = Path(__file__).with_name("b2_template.jsonl")


class EvalB2Test(unittest.TestCase):
    def test_template_metrics_show_fusion_advantage(self) -> None:
        trials = load_trials(TEMPLATE_PATH)
        self.assertEqual(len(trials), 12)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "b2"
            overall, by_scenario, has_chart = run_evaluate(TEMPLATE_PATH, out_dir)

            # 카메라 단독: empty_vessel(2) + occluded_extra(2) 실패 -> 8/12
            self.assertEqual(overall["vision_only"].exact_correct, 8)
            self.assertAlmostEqual(overall["vision_only"].exact_accuracy, 66.7, places=1)
            self.assertEqual(by_scenario["empty_vessel"]["vision_only"].exact_correct, 0)
            self.assertEqual(by_scenario["occluded_extra"]["vision_only"].exact_correct, 0)

            # 로드셀 단독: light_mismatch(2, 27g 국 <= 허용오차) 실패 -> 10/12
            self.assertEqual(overall["weight_only"].exact_correct, 10)
            self.assertAlmostEqual(overall["weight_only"].exact_accuracy, 83.3, places=1)
            self.assertEqual(by_scenario["light_mismatch"]["weight_only"].exact_correct, 0)

            # 이종 센서 융합: 12/12
            self.assertEqual(overall["fusion"].exact_correct, 12)
            self.assertEqual(overall["fusion"].exact_accuracy, 100.0)
            self.assertEqual(overall["fusion"].false_pass_count, 0)
            self.assertEqual(overall["fusion"].false_alarm_count, 0)

            csv_path = out_dir / "b2_summary.csv"
            md_path = out_dir / "b2_report.md"
            png_path = out_dir / "b2_comparison.png"

            self.assertTrue(csv_path.exists())
            self.assertTrue(md_path.exists())
            if has_chart:
                self.assertTrue(png_path.exists())
                self.assertGreater(png_path.stat().st_size, 1000)

            with csv_path.open("r", encoding="utf-8") as fp:
                rows = list(csv.DictReader(fp))
            # overall(3) + 6 scenarios * 3 = 21 rows
            self.assertEqual(len(rows), 21)

            md_text = md_path.read_text(encoding="utf-8")
            self.assertIn("주의: 예시 템플릿 데이터", md_text)
            self.assertIn("100.0%", md_text)

    def test_real_measurement_omits_template_banner(self) -> None:
        record = {
            "trial_id": "R01",
            "scenario": "normal",
            "ordered": {"main": 1, "drink": 1, "cup": 0, "soup": 1, "side_dish": 1},
            "vision": {"main": 1, "drink": 1, "cup": 0, "soup": 1, "side_dish": 1},
            "weight_g": 1017.0,
            "ground_truth": "pass",
            "is_template": False,
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            jsonl_path = Path(tmpdir) / "real.jsonl"
            jsonl_path.write_text(json.dumps(record) + "\n", encoding="utf-8")
            out_dir = Path(tmpdir) / "out"
            overall, _, _ = run_evaluate(jsonl_path, out_dir)
            self.assertEqual(overall["fusion"].exact_accuracy, 100.0)
            md_text = (out_dir / "b2_report.md").read_text(encoding="utf-8")
            self.assertNotIn("주의: 예시 템플릿 데이터", md_text)

    def test_alias_and_individual_predictors(self) -> None:
        ordered = {"main": 1, "drink": 1, "cup": 0, "soup": 1, "side_dish": 1}
        # bottle 별칭은 drink로 정규화되어야 함
        vis_state, mm = predict_vision_only(
            ordered, {"main": 1, "bottle": 1, "cup": 0, "soup": 1, "side_dish": 1}
        )
        self.assertEqual(vis_state, "pass")
        self.assertEqual(mm, [])

        # 빈 음료수 캔: 무게 단독/융합은 missing, 카메라 단독은 pass
        wt_state, expected_g, tol_g = predict_weight_only(ordered, 649.0)
        self.assertEqual(expected_g, 1017.0)
        self.assertEqual(tol_g, 50.9)
        self.assertEqual(wt_state, "missing")

        fus_state, _ = predict_fusion(
            "TEST-EMPTY",
            ordered,
            {"main": 1, "bottle": 1, "cup": 0, "soup": 1, "side_dish": 1},
            649.0,
        )
        self.assertEqual(fus_state, "missing")

    def test_parse_ordered_spec(self) -> None:
        default_spec = parse_ordered_spec("")
        self.assertEqual(
            default_spec,
            {"main": 1, "drink": 1, "cup": 0, "soup": 1, "side_dish": 1},
        )

        shorthand = parse_ordered_spec("side_dish=0, cup=2")
        self.assertEqual(shorthand["side_dish"], 0)
        self.assertEqual(shorthand["cup"], 2)
        self.assertEqual(shorthand["main"], 1)

        korean = parse_ordered_spec("반찬=0, 물컵=2")
        self.assertEqual(korean["side_dish"], 0)
        self.assertEqual(korean["cup"], 2)

        json_spec = parse_ordered_spec('{"main": 1, "bottle": 1}')
        self.assertEqual(json_spec, {"main": 1, "drink": 1})

    def test_evaluate_trials_invalid_gt_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            bad_path = Path(tmpdir) / "bad.jsonl"
            bad_path.write_text(
                json.dumps(
                    {
                        "trial_id": "X01",
                        "scenario": "normal",
                        "ordered": {"main": 1},
                        "vision": {"main": 1},
                        "weight_g": 350.0,
                        "ground_truth": "invalid_state",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_trials(bad_path)


if __name__ == "__main__":
    unittest.main()
