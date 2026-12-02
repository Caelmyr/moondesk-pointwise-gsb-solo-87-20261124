"""三闪移动单子系统的端到端与判据测试。

直接用临时存档根跑工作流，覆盖：工卡几何、(2/3)vvᵀ 散布增量、净光加权矩、
剪切/缺窗留缺、相容步向量枚举、四种核签结论，以及存单/回片/核签的重开。
"""

import io
import math
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import numpy as np

from moondesk.flash import imaging, planning, statistics
from moondesk.flash.cards import JOB_CARD, load_card, step_matrix, window_rect
from moondesk.flash.cli import main as cli_main
from moondesk.flash.workflow import FlashWorkflow


class CardTests(unittest.TestCase):
    def test_fixed_job_card_values(self):
        card = load_card()
        self.assertEqual((card["width"], card["height"]), (80, 80))
        self.assertEqual([list(spot) for spot in card["spots"]], [[26, 37], [58, 37]])
        self.assertEqual(card["dark_window"], [8, 30, 11, 34])
        self.assertEqual(window_rect(card, card["spots"][0]), [20, 31, 32, 43])
        self.assertEqual(window_rect(card, card["spots"][1]), [52, 31, 64, 43])
        self.assertEqual(card["step_length"], 5.0)
        self.assertEqual(card["tolerance"], 0.1)
        self.assertEqual(card["variance_limit"], 7.0)

    def test_step_moment_factor(self):
        # 三次等亮站位 -1,0,+1 的二阶矩恰为 2/3。
        offsets = np.array(JOB_CARD["flash_offsets"])
        self.assertAlmostEqual(float((offsets ** 2).mean()), 2.0 / 3.0)
        matrix = step_matrix(load_card(), (3.0, 4.0))
        self.assertAlmostEqual(matrix[0][0], 6.0)      # 2/3*9
        self.assertAlmostEqual(matrix[1][1], 10.6666667)  # 2/3*16
        self.assertAlmostEqual(matrix[0][1], 8.0)      # 2/3*12，符号保留


class PlanningTests(unittest.TestCase):
    def test_no_vector_keeps_both_textures_at_step_five(self):
        plan = planning.plan_motion(load_card(), "horizontal")
        self.assertFalse(plan["can_keep_both"])
        # 任何单位方向的两分量新增方差之和为 (2/3)*25 ≈ 16.67，单上限 7 无法双保。
        for item in plan["candidates"]:
            total = item["added_var_x"] + item["added_var_y"]
            self.assertAlmostEqual(total, 2.0 / 3.0 * 25.0, places=4)

    def test_horizontal_choice_promises_horizontal_texture(self):
        plan = planning.plan_motion(load_card(), "horizontal")
        chosen = plan["chosen"]
        self.assertEqual(chosen["vector"], [5.0, 0.0])
        self.assertTrue(chosen["horizontal_texture_kept"])
        self.assertFalse(chosen["vertical_texture_kept"])
        self.assertEqual(plan["promise"]["kept_textures"], ["horizontal"])
        self.assertEqual(plan["promise"]["smeared_textures"], ["vertical"])

    def test_vertical_choice(self):
        plan = planning.plan_motion(load_card(), "vertical")
        self.assertEqual(plan["chosen"]["vector"], [0.0, 5.0])
        self.assertFalse(plan["chosen"]["horizontal_texture_kept"])
        self.assertTrue(plan["chosen"]["vertical_texture_kept"])


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        self.card = load_card()
        self.scene = imaging.build_scene(self.card)

    def _diffs(self, vector, **kwargs):
        static = imaging.render_static(self.card, self.scene, **{k: v for k, v in kwargs.items() if k in ("seed",)})
        flash = imaging.render_flash(self.card, self.scene, vector,
                                     **{k: v for k, v in kwargs.items() if k in ("seed",)})
        ms = statistics.measure_photo(static, self.card)
        mf = statistics.measure_photo(flash, self.card)
        return statistics.all_diffs(ms, mf)

    def test_axis_aligned_motion_matches_theory(self):
        for vector, theory in (((5.0, 0.0), (2.0 / 3 * 25, 0.0, 0.0)),
                               ((0.0, 5.0), (0.0, 2.0 / 3 * 25, 0.0))):
            diffs = self._diffs(vector, seed=7)
            for diff in diffs:
                self.assertLess(abs(diff["d_var_x"] - theory[0]), 0.05)
                self.assertLess(abs(diff["d_var_y"] - theory[1]), 0.05)
                self.assertLess(abs(diff["d_cov_xy"] - theory[2]), 0.05)

    def test_diagonal_motion_covariance_sign_preserved(self):
        vector = (5.0 / math.sqrt(2), 5.0 / math.sqrt(2))
        diffs = self._diffs(vector, seed=7)
        expected_cov = 2.0 / 3 * vector[0] * vector[1]
        self.assertTrue(all(diff["d_cov_xy"] > 0 for diff in diffs))
        for diff in diffs:
            self.assertLess(abs(diff["d_cov_xy"] - expected_cov), 0.3)

    def test_clipping_marks_spot_missing(self):
        # 把光点抬到触顶：静态峰值 225 + boost，>=253 即剪切。
        static = imaging.render_static(self.card, self.scene, spot_boost=40.0, seed=3)
        measurement = statistics.measure_photo(static, self.card)
        self.assertTrue(all(spot["missing"] for spot in measurement["spots"]))
        self.assertTrue(any("光点剪切" in spot["reasons"][0] for spot in measurement["spots"]))

    def test_window_out_of_frame_marks_missing(self):
        static = imaging.render_static(self.card, self.scene, seed=3)
        # 直接喂一张高度不足的图，使光点检查窗（下沿 y=43）无法拍全。
        measurement = statistics.measure_photo(static[:40], self.card)
        self.assertFalse(measurement["window_complete"])
        self.assertTrue(any(spot["missing"] for spot in measurement["spots"]))
        self.assertTrue(any("检查窗未拍全" in reason
                            for spot in measurement["spots"] for reason in spot["reasons"]))

    def test_zero_net_light_marks_missing(self):
        dark = np.zeros((self.card["height"], self.card["width"], 3), dtype=np.uint8) + 5
        measurement = statistics.measure_photo(dark, self.card, floor=5.0)
        for spot in measurement["spots"]:
            self.assertTrue(spot["missing"])
            self.assertIn("净光无法使用", spot["reasons"])

    def test_enumeration_rejects_wrong_step_length(self):
        # 理论 (2/3)vvᵀ，但枚举只接受步长 5；构造步长 3 的实测差应无向量可解释。
        diffs = [{
            "spot_index": i,
            "d_var_x": 2.0 / 3 * 9.0, "d_var_y": 0.0, "d_cov_xy": 0.0,
        } for i in range(2)]
        accepted, _, clusters = statistics.compatible_vectors(self.card, diffs, 0.02)
        self.assertEqual(accepted, [])
        self.assertEqual(clusters, [])


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wf = FlashWorkflow(Path(self.tmp.name) / "flash")

    def tearDown(self):
        self.tmp.cleanup()

    def _happy_path(self, vector=(5.0, 0.0)):
        sheet = self.wf.create("测试单", preferred="horizontal")
        sheet = self.wf.shoot(sheet["id"], actual_vector=vector)
        sheet = self.wf.recheck_synthetic(sheet["id"])
        return self.wf.verify(sheet["id"])

    def test_happy_path_signs(self):
        sheet = self._happy_path()
        self.assertEqual(sheet["stage"], "signed")
        self.assertEqual(sheet["verification"]["outcome"], "signed")
        self.assertTrue(sheet["verification"]["common_intersection"])
        self.assertTrue(sheet["verification"]["all_honor_commitment"])
        # 相容方向应聚在 0°（含 180° 环形）附近，而非铺满全方向。
        clusters = sheet["verification"]["compatible_clusters"]
        self.assertTrue(clusters)
        self.assertLessEqual(max(c["width_deg"] for c in clusters), 5.0)

    def test_vertical_motion_honors_vertical_promise(self):
        sheet = self.wf.create("竖移单", preferred="vertical")
        sheet = self.wf.shoot(sheet["id"], actual_vector=(0.0, 5.0))
        sheet = self.wf.recheck_synthetic(sheet["id"])
        sheet = self.wf.verify(sheet["id"])
        self.assertEqual(sheet["verification"]["outcome"], "signed")

    def test_pending_when_no_recheck(self):
        sheet = self.wf.create("无回片单")
        sheet = self.wf.shoot(sheet["id"])
        sheet = self.wf.verify(sheet["id"])
        self.assertEqual(sheet["verification"]["outcome"], "pending")
        self.assertIn("缺少同格回照", sheet["verification"]["reasons"][0])

    def test_pending_when_evidence_missing(self):
        sheet = self.wf.create("剪切单")
        sheet = self.wf.shoot(sheet["id"])
        # 构造一张光点触顶（>=253）的回照，使两枚光点都因剪切留缺。
        card = sheet["card"]
        rgb = np.full((card["height"], card["width"], 3), 20, dtype=np.uint8)
        for cx, cy in card["spots"]:
            rgb[cy - 1:cy + 2, cx - 1:cx + 2] = 254
        sheet = self.wf.import_recheck(sheet["id"], rgb)
        self.assertTrue(all(spot["missing"]
                            for spot in sheet["recheck"]["measurement"]["spots"]))
        sheet = self.wf.verify(sheet["id"])
        self.assertEqual(sheet["verification"]["outcome"], "pending")
        self.assertTrue(any("留缺" in reason for reason in sheet["verification"]["reasons"]))

    def test_returned_when_no_common_vector(self):
        sheet = self.wf.create("无相容单")
        sheet = self.wf.shoot(sheet["id"])
        # 手工构造一张回照，其两点散布差各自合理但互不一致（不同步长）。
        card = sheet["card"]
        gray = np.full((card["height"], card["width"], 3), 20, dtype=np.uint8)
        sheet = self.wf.import_recheck(sheet["id"], gray)
        # 直接改写回照差值，模拟两点指向矛盾方向。
        sheet["recheck"]["diffs_to_static"] = [
            {"spot_index": 0, "d_var_x": 2.0 / 3 * 25, "d_var_y": 0.0, "d_cov_xy": 0.0},
            {"spot_index": 1, "d_var_x": 0.0, "d_var_y": 2.0 / 3 * 25, "d_cov_xy": 0.0},
        ]
        sheet = self.wf.store.save(sheet)
        sheet = self.wf.verify(sheet["id"])
        self.assertEqual(sheet["verification"]["outcome"], "returned")
        self.assertTrue(any("整张共用" in reason for reason in sheet["verification"]["reasons"]))

    def test_pending_when_honor_mixed_across_compatible_moves(self):
        # 竖纹承诺的阈值角约 49.6°；构造相容窗横跨该角的差值，使一部分向量
        # 兑现、另一部分不兑现 => 先待补。
        sheet = self.wf.create("混合承诺单", preferred="vertical")
        sheet = self.wf.shoot(sheet["id"], actual_vector=(0.0, 5.0))
        theta = math.radians(49.6 - 0.05)
        vx, vy = 5.0 * math.cos(theta), 5.0 * math.sin(theta)
        factor = 2.0 / 3.0
        diffs = [{
            "spot_index": i, "d_var_x": factor * vx * vx,
            "d_var_y": factor * vy * vy, "d_cov_xy": factor * vx * vy,
        } for i in range(2)]
        sheet["recheck"] = {
            "image": {"hash": "controlled", "role": "recheck", "width": 80, "height": 80},
            "note": "受控差值", "measurement": {}, "diffs_to_static": diffs,
        }
        sheet = self.wf.store.save(sheet)
        sheet = self.wf.verify(sheet["id"])
        self.assertEqual(sheet["verification"]["outcome"], "pending")
        honored = sum(item["honors_commitment"] for item in sheet["verification"]["honor_details"])
        self.assertGreater(honored, 0)
        self.assertLess(honored, len(sheet["verification"]["honor_details"]))

    def test_returned_when_legal_moves_all_break_commitment(self):
        # 原单承诺 (5,0) 保横纹；回照实际走 45°，两方向新增方差都 >7，全不兑现。
        sheet = self.wf.create("斜向退回单", preferred="horizontal")
        sheet = self.wf.shoot(sheet["id"])
        diagonal = (5.0 / math.sqrt(2), 5.0 / math.sqrt(2))
        sheet = self.wf.recheck_synthetic(sheet["id"], vector=diagonal)
        sheet = self.wf.verify(sheet["id"])
        self.assertEqual(sheet["verification"]["outcome"], "returned")
        self.assertTrue(sheet["verification"]["common_intersection"])
        self.assertFalse(sheet["verification"]["all_honor_commitment"])
        self.assertTrue(any("不兑现" in reason for reason in sheet["verification"]["reasons"]))

    def test_reopen_distinguishes_storage_recheck_verification(self):
        sheet = self._happy_path()
        reopened = self.wf.get(sheet["id"])
        self.assertIsNotNone(reopened["plan"])
        self.assertIn("static", reopened["images"])
        self.assertIn("flash", reopened["images"])
        self.assertIsNotNone(reopened["adopted_vector"])
        self.assertIsNotNone(reopened["commitment"])
        self.assertIsNotNone(reopened["recheck"]["image"])
        self.assertEqual(reopened["verification"]["outcome"], "signed")
        # 原照按内容哈希不可变存放并可重新读取。
        payload = self.wf.image_bytes(sheet["id"], "static")
        self.assertTrue(payload[:8].startswith(b"\x89PNG\r\n\x1a\n"))

    def test_revision_conflict_detection(self):
        sheet = self.wf.create("冲突单")
        stale = dict(sheet)
        self.wf.plan(sheet["id"])
        with self.assertRaises(ValueError):
            stale["plan"] = {"tampered": True}
            self.wf.store.save(stale)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = str(Path(self.tmp.name) / "cli")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *argv):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = cli_main(["--root", self.root, *argv])
        self.assertEqual(code, 0)
        return buffer.getvalue()

    def test_full_cli_workflow_signs(self):
        import json
        sheet = json.loads(self._run("create", "CLI单"))
        sheet_id = sheet["id"]
        self._run("shoot", sheet_id)
        self._run("recheck", sheet_id)
        verified = json.loads(self._run("verify", sheet_id))
        self.assertEqual(verified["verification"]["outcome"], "signed")
        listing = json.loads(self._run("list"))
        self.assertTrue(any(item["id"] == sheet_id for item in listing))
        # 导出原照到临时文件。
        out = Path(self.tmp.name) / "static.png"
        self._run("export-image", sheet_id, "static", str(out))
        self.assertTrue(out.read_bytes()[:4] == b"\x89PNG")


if __name__ == "__main__":
    unittest.main()
