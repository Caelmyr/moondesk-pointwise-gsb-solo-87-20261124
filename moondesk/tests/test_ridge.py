"""月坑剖线工卡求解器的单元测试：只用标准库，python -m unittest 即可。"""

import unittest

from moondesk import ridge
from moondesk.ridge import (
    classify_contradiction, parse_workcard, plan_recheck, predict_option,
    shadowed, solve, verify_return,
)

def card(stations, west_rise=1.0, east_rise=1.0, recheck=None):
    payload = {
        "title": "测试工卡",
        "stations": [
            {"id": f"S{i + 1}", "heights": heights, "west": west, "east": east}
            for i, (heights, west, east) in enumerate(stations)
        ],
        "lights": {"west": {"rise": west_rise}, "east": {"rise": east_rise}},
    }
    if recheck is not None:
        payload["recheck"] = recheck
    return parse_workcard(payload)


def ids(n):
    return [f"S{i + 1}" for i in range(n)]


class ShadowGeometryTests(unittest.TestCase):
    def test_west_lamp_only_west_side_can_block(self):
        # 西灯：东侧再高也挡不到西侧站点的光。
        self.assertFalse(shadowed((0, 5), 0, "west", 1.0))
        self.assertTrue(shadowed((5, 0), 1, "west", 1.0))

    def test_east_lamp_only_east_side_can_block(self):
        self.assertFalse(shadowed((5, 0), 1, "east", 1.0))
        self.assertTrue(shadowed((0, 5), 0, "east", 1.0))

    def test_grazing_edge_counts_as_lit(self):
        # h_j - h_i == rise * 距离 时擦边，仍算亮。
        self.assertFalse(shadowed((2, 1), 1, "west", 1.0))
        self.assertFalse(shadowed((1, 2), 0, "east", 1.0))
        # 高出一格即进影。
        self.assertTrue(shadowed((3, 1), 1, "west", 1.0))

    def test_fractional_rise_uses_strict_inequality(self):
        # 站距为 2、rise=0.5：差 1 正好擦边（1 == 0.5*2），仍算亮。
        self.assertFalse(shadowed((2, 1, 1), 2, "west", 0.5))
        # 差 2 超过 1，进影。
        self.assertTrue(shadowed((3, 1, 1), 2, "west", 0.5))
        # 相邻站、rise=0.5：差 1 > 0.5，进影。
        self.assertTrue(shadowed((2, 1), 1, "west", 0.5))

    def test_distant_blocker_uses_full_distance(self):
        profile = (4, 2, 2, 2)
        # 西灯 rise=1：站1 到站4 差 2，需要 > 3 才挡，挡不住。
        self.assertFalse(shadowed(profile, 3, "west", 1.0))
        # rise=0.5：需要 > 1.5，差 2，进影。
        self.assertTrue(shadowed(profile, 3, "west", 0.5))


class SolverTests(unittest.TestCase):
    def test_three_station_hand_checked_profile(self):
        # S1∈{0,2}, S2∈{0,2}, S3∈{0,2}，rise=1。
        work = card([
            ([0, 2], "lit", "lit"),
            ([0, 2], None, "lit"),
            ([0, 2], "shadow", "lit"),
        ])
        result = solve(work)
        self.assertTrue(result["feasible"])
        profiles = [tuple(profile[station] for station in ids(3))
                    for profile in result["profiles"]]
        # 西灯 S3 进影 -> 西侧须有站高出 > 距离*1；S1 亮 -> 无西向遮挡。
        # 东灯全亮 -> 任意东侧站高出量不超过 距离*1，整体非升。
        # (2,2,0)：西灯 S3 被 S2 挡（差2、距离1，2>1）；东灯全亮边界均擦边或不足。
        self.assertEqual(profiles, [(2, 2, 0)])
        self.assertEqual(result["fixed_stations"], ["S1", "S2", "S3"])

    def test_missing_station_still_blocks_light(self):
        # S2 缺拍但真实高度仍在剖线上：S2=2 时西灯下 S3(0) 被 S2 挡（差2、距离1）。
        work = card([
            ([0, 2], "lit", None),
            ([0, 2], None, None),
            ([0, 2], "shadow", None),
        ])
        result = solve(work)
        profiles = [tuple(profile[station] for station in ids(3))
                    for profile in result["profiles"]]
        self.assertIn((0, 2, 0), profiles)
        self.assertIn((2, 2, 0), profiles)
        # 每条可行剖线里 S2 都必须取 2，否则 S3 的西向影无法形成。
        for profile in profiles:
            self.assertEqual(profile[1], 2)

    def test_single_light_sets_are_separately_consistent(self):
        work = card([
            ([0, 1, 2], "lit", "shadow"),
            ([0, 1, 2], "lit", "lit"),
        ])
        result = solve(work)
        self.assertGreaterEqual(result["west"]["profile_count"], 1)
        self.assertGreaterEqual(result["east"]["profile_count"], 1)

    def test_point_gap_contradiction(self):
        # 西灯：S2 进影把 S1 钉在 2、S2 钉在 0；
        # 东灯：S1 进影把 S1 钉在 0、S2 钉在 2。两张单看都成立，共用高度即断档。
        work = card([
            ([0, 2], "lit", "shadow"),
            ([0, 2], "shadow", "lit"),
            ([0, 2], None, "lit"),
        ], west_rise=1.0, east_rise=1.0)
        result = solve(work)
        self.assertFalse(result["feasible"])
        self.assertEqual(result["contradictions"][0]["kind"], "point")
        gap_ids = {entry["id"] for entry in result["contradictions"][0]["stations"]}
        self.assertEqual(gap_ids, {"S1", "S2"})
        self.assertGreaterEqual(result["west"]["profile_count"], 1)
        self.assertGreaterEqual(result["east"]["profile_count"], 1)

    def test_coupling_contradiction_branch(self):
        # 直接构造：每站边缘集都有交集，但整剖线交集为空。
        work = card([
            ([0, 1], "lit", "lit"),
            ([0, 1], "lit", "lit"),
        ])
        west_profiles = [(0, 0), (1, 1)]
        east_profiles = [(0, 1), (1, 0)]
        contradictions = classify_contradiction(work, west_profiles, east_profiles, [])
        self.assertEqual(contradictions[0]["kind"], "coupling")
        self.assertEqual(contradictions[0]["stations"], [])

    def test_shared_height_across_lights_is_enforced(self):
        # 逐站各拿一个旧解会通过；共用高度必须同时过两灯。
        work = card([
            ([0, 2], "lit", "shadow"),
            ([0, 2], "shadow", "lit"),
        ], west_rise=1.0, east_rise=1.0)
        result = solve(work)
        for named in result["profiles"]:
            profile = (named["S1"], named["S2"])
            for side in ("west", "east"):
                rise = work["lights"][side]["rise"]
                for i in range(2):
                    observed = work["stations"][i][side]
                    in_shadow = shadowed(profile, i, side, rise)
                    self.assertEqual(observed == "shadow", in_shadow)

    def test_station_summary_ranges(self):
        work = card([
            ([0, 1, 2], "lit", "lit"),
            ([0, 1, 2], None, None),
        ], west_rise=2.0, east_rise=2.0)
        result = solve(work)
        s1 = next(row for row in result["joint_stations"] if row["id"] == "S1")
        self.assertEqual(s1["allowed"], [0, 1, 2])
        self.assertEqual((s1["minimum"], s1["maximum"]), (0, 2))


class RecheckPlanTests(unittest.TestCase):
    def setUp(self):
        self.work = parse_workcard(ridge.SAMPLE_CARD)
        self.solution = solve(self.work)

    def test_full_option_covers_every_original_station(self):
        plan = plan_recheck(self.work, self.solution)
        self.assertEqual(plan["options"]["full"]["window"],
                         [s["id"] for s in self.work["stations"]])
        self.assertIn(plan["decision"]["chosen"], ("full", "window"))
        self.assertIn("not_guaranteed", plan["decision"])

    def test_narrow_window_leaves_both_sides_out(self):
        plan = plan_recheck(self.work, self.solution)
        narrow = plan["options"]["window"]
        self.assertNotIn("S1", narrow["window"])
        self.assertNotIn("S5", narrow["window"])

    def test_window_does_not_shade_lamp_terrain_outside_still_blocks(self):
        # 低角窗内站点的影线必须由整条剖线判定，而非只看窗内站。
        profiles = [(3, 1, 1, 1, 3)]
        option = {"rise": 1.5, "window": ["S2", "S3", "S4"]}
        predicted = predict_option(self.work, profiles, option)
        # S2 被窗外 S1（高差 2，距离 1，阈值 1.5）挡；S4 被窗外 S5 挡。
        self.assertEqual(predicted["signature_count"], 1)
        self.assertEqual(predicted["all_lit_possible"], False)

    def test_all_lit_full_trench_may_not_shrink_solution(self):
        plan = plan_recheck(self.work, self.solution)
        full = plan["options"]["full"]
        if full["all_lit_possible"]:
            self.assertGreaterEqual(full["all_lit_outcome_remaining"], 1)

    def test_decision_prefers_window_when_worst_case_strictly_better(self):
        # 构造一例：低角窗能把候选切开，高角整槽全亮无分辨力。
        payload = {
            "title": "取舍例",
            "stations": [
                {"id": "S1", "heights": [0, 3], "west": None, "east": None},
                {"id": "S2", "heights": [0, 3], "west": "lit", "east": "lit"},
                {"id": "S3", "heights": [0, 3], "west": None, "east": None},
            ],
            "lights": {"west": {"rise": 3.0}, "east": {"rise": 3.0}},
            "recheck": {
                "full": {"rise": 3.0, "window": ["S1", "S2", "S3"]},
                "window": {"rise": 0.5, "window": ["S2"]},
            },
        }
        work = parse_workcard(payload)
        solution = solve(work)
        self.assertGreater(solution["profile_count"], 1)
        plan = plan_recheck(work, solution)
        self.assertEqual(plan["decision"]["chosen"], "window")
        self.assertLess(plan["options"]["window"]["worst_case_remaining"],
                        plan["options"]["full"]["worst_case_remaining"])

    def test_decision_prefers_full_when_window_not_strictly_better(self):
        payload = {
            "title": "整槽例",
            "stations": [
                {"id": "S1", "heights": [0, 1], "west": None, "east": None},
                {"id": "S2", "heights": [0, 1], "west": None, "east": None},
                {"id": "S3", "heights": [0, 1], "west": None, "east": None},
            ],
            "lights": {"west": {"rise": 3.0}, "east": {"rise": 3.0}},
            "recheck": {
                "full": {"rise": 3.0, "window": ["S1", "S2", "S3"]},
                "window": {"rise": 3.0, "window": ["S2"]},
            },
        }
        work = parse_workcard(payload)
        solution = solve(work)
        plan = plan_recheck(work, solution)
        self.assertEqual(plan["decision"]["chosen"], "full")


class ReturnVerificationTests(unittest.TestCase):
    def setUp(self):
        self.work = parse_workcard(ridge.SAMPLE_CARD)
        self.solution = solve(self.work)
        self.plan = plan_recheck(self.work, self.solution)

    def _return(self, chosen, rise, window, observations, plan_id="WO-1"):
        return {"plan_id": plan_id, "lamp": {"side": "east", "rise": rise},
                "window": window, "observations": observations}

    def test_reject_when_lamp_rise_mismatches(self):
        chosen = self.plan["decision"]["chosen"]
        option = self.plan["options"][chosen]
        payload = self._return(chosen, option["rise"] + 0.25, list(option["window"]), {})
        verdict = verify_return(self.work, self.solution, self.plan, payload)
        self.assertEqual(verdict["status"], "rejected")
        self.assertFalse(verdict["consumed"])
        self.assertEqual(verdict["after_count"], self.solution["profile_count"])

    def test_reject_when_window_mismatches(self):
        chosen = self.plan["decision"]["chosen"]
        option = self.plan["options"][chosen]
        wrong_window = option["window"][:-1] if len(option["window"]) > 1 else option["window"][1:]
        payload = self._return(chosen, option["rise"], wrong_window, {})
        verdict = verify_return(self.work, self.solution, self.plan, payload)
        self.assertEqual(verdict["status"], "rejected")
        self.assertFalse(verdict["consumed"])

    def test_matching_return_narrows_with_single_shared_profile(self):
        # 用一条真实可行剖线生成回片观察，保证它至少解释自身。
        chosen = self.plan["decision"]["chosen"]
        option = self.plan["options"][chosen]
        named = self.solution["profiles"][0]
        profile = tuple(named[s["id"]] for s in self.work["stations"])
        index_of = {s["id"]: i for i, s in enumerate(self.work["stations"])}
        observations = {
            station_id: ("shadow" if shadowed(profile, index_of[station_id], "east", option["rise"])
                         else "lit")
            for station_id in option["window"]
        }
        payload = self._return(chosen, option["rise"], list(option["window"]), observations)
        verdict = verify_return(self.work, self.solution, self.plan, payload)
        self.assertIn(verdict["status"], ("fixed", "narrowed", "confirmed"))
        self.assertTrue(verdict["accepted"])
        self.assertEqual(verdict["consumed"], verdict["status"] in ("fixed", "narrowed"))
        self.assertLessEqual(verdict["after_count"], verdict["before_count"])
        if verdict["status"] == "fixed":
            self.assertTrue(verdict["fixed"])
            self.assertEqual(verdict["fixed_profile"], named)

    def test_contradicting_readings_do_not_consume_evidence(self):
        chosen = self.plan["decision"]["chosen"]
        option = self.plan["options"][chosen]
        # 找一个观察签名，使没有任何旧剖线能解释（强制与每条旧解冲突）。
        index_of = {s["id"]: i for i, s in enumerate(self.work["stations"])}
        profiles = [tuple(named[s["id"]] for s in self.work["stations"])
                    for named in self.solution["profiles"]]
        impossible = None
        for bits in range(1 << len(option["window"])):
            signature = tuple("shadow" if bits >> k & 1 else "lit"
                              for k in range(len(option["window"])))
            def explains(profile):
                return all(
                    ("shadow" if shadowed(profile, index_of[station_id], "east", option["rise"])
                     else "lit") == token
                    for token, station_id in zip(signature, option["window"])
                )
            if not any(explains(profile) for profile in profiles):
                impossible = dict(zip(option["window"], signature))
                break
        if impossible is None:
            self.skipTest("样例工卡的该组合没有不可解释签名")
        payload = self._return(chosen, option["rise"], list(option["window"]), impossible)
        verdict = verify_return(self.work, self.solution, self.plan, payload)
        self.assertEqual(verdict["status"], "contradiction")
        self.assertEqual(verdict["after_count"], 0)

    def test_missing_readings_keep_stations_unproven(self):
        chosen = self.plan["decision"]["chosen"]
        option = self.plan["options"][chosen]
        payload = self._return(chosen, option["rise"], list(option["window"]), {})
        verdict = verify_return(self.work, self.solution, self.plan, payload)
        self.assertEqual(verdict["unobserved_window_stations"], option["window"])
        self.assertEqual(verdict["after_count"], self.solution["profile_count"])

    def test_out_of_window_reading_is_rejected_not_silently_used(self):
        narrow_card = parse_workcard({
            "title": "窄窗回片越界例",
            "stations": [
                {"id": "S1", "heights": [0, 3], "west": None, "east": None},
                {"id": "S2", "heights": [0, 3], "west": "lit", "east": "lit"},
                {"id": "S3", "heights": [0, 3], "west": None, "east": None},
            ],
            "lights": {"west": {"rise": 3.0}, "east": {"rise": 3.0}},
            "recheck": {
                "full": {"rise": 3.0, "window": ["S1", "S2", "S3"]},
                "window": {"rise": 0.5, "window": ["S2"]},
            },
        })
        narrow_solution = solve(narrow_card)
        narrow_plan = plan_recheck(narrow_card, narrow_solution)
        self.assertEqual(narrow_plan["decision"]["chosen"], "window")
        payload = {
            "plan_id": "WO", "lamp": {"side": "east", "rise": 0.5},
            "window": ["S2"], "observations": {"S1": "lit", "S2": "lit"},
        }
        with self.assertRaises(Exception):
            verify_return(narrow_card, narrow_solution, narrow_plan, payload)


class ValidationTests(unittest.TestCase):
    def test_reject_over_six_stations(self):
        with self.assertRaises(Exception):
            parse_workcard({
                "stations": [{"heights": [1], "west": "lit", "east": "lit"} for _ in range(7)],
                "lights": {"west": {"rise": 1}, "east": {"rise": 1}},
            })

    def test_reject_over_five_levels(self):
        with self.assertRaises(Exception):
            parse_workcard({
                "stations": [{"heights": [1, 2, 3, 4, 5, 6], "west": "lit", "east": "lit"}],
                "lights": {"west": {"rise": 1}, "east": {"rise": 1}},
            })

    def test_reject_narrow_window_touching_edge(self):
        with self.assertRaises(Exception):
            parse_workcard({
                "title": "坏窗",
                "stations": [
                    {"id": "S1", "heights": [1], "west": "lit", "east": "lit"},
                    {"id": "S2", "heights": [1], "west": "lit", "east": "lit"},
                    {"id": "S3", "heights": [1], "west": "lit", "east": "lit"},
                ],
                "lights": {"west": {"rise": 1}, "east": {"rise": 1}},
                "recheck": {
                    "full": {"rise": 1, "window": ["S1", "S2", "S3"]},
                    "window": {"rise": 2, "window": ["S1", "S2"]},
                },
            })


if __name__ == "__main__":
    unittest.main()
