"""工单存档层测试：原证只读、一次性实拍窗口、回片缩解与定形留痕。"""

import tempfile
import unittest
from pathlib import Path

from moondesk import ridge
from moondesk.ridge_book import InvalidState, RidgeBook


NARROW_CARD = {
    "title": "窄窗缩解例",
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

CONTRADICTION_CARD = {
    "title": "冲突回片例",
    "stations": [
        {"id": "S1", "heights": [0, 4], "west": "lit", "east": None},
        {"id": "S2", "heights": [0, 4], "west": "lit", "east": None},
        {"id": "S3", "heights": [0, 4], "west": "shadow", "east": None},
        {"id": "S4", "heights": [0, 4], "west": None, "east": None},
        {"id": "S5", "heights": [0, 4], "west": None, "east": None},
    ],
    "lights": {"west": {"rise": 1.0}, "east": {"rise": 4.0}},
    "recheck": {
        "full": {"rise": 4.0, "window": ["S1", "S2", "S3", "S4", "S5"]},
        "window": {"rise": 0.5, "window": ["S2", "S3", "S4"]},
    },
}

FIXED_CARD = {
    "title": "窗内定形例",
    "stations": [
        {"id": "S1", "heights": [0], "west": "lit", "east": None},
        {"id": "S2", "heights": [0, 2], "west": None, "east": None},
        {"id": "S3", "heights": [2], "west": None, "east": "lit"},
    ],
    "lights": {"west": {"rise": 1.0}, "east": {"rise": 1.0}},
    "recheck": {
        "full": {"rise": 3.0, "window": ["S1", "S2", "S3"]},
        "window": {"rise": 0.5, "window": ["S2"]},
    },
}


class RidgeBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.book = RidgeBook(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_open_and_persist_case(self):
        record = self.book.open_case(NARROW_CARD)
        again = self.book.case(record["case_id"])
        self.assertEqual(again["case_id"], record["case_id"])
        self.assertGreater(again["solution"]["profile_count"], 1)
        self.assertIsNone(again["plan"])

    def test_only_one_recheck_order_allowed(self):
        record = self.book.open_case(NARROW_CARD)
        self.book.issue_recheck(record["case_id"])
        with self.assertRaises(InvalidState):
            self.book.issue_recheck(record["case_id"])

    def test_decision_selects_window_for_this_card(self):
        record = self.book.open_case(NARROW_CARD)
        updated = self.book.issue_recheck(record["case_id"])
        self.assertEqual(updated["plan"]["decision"]["chosen"], "window")

    def _window_return(self, token):
        return {"plan_id": "WO", "lamp": {"side": "east", "rise": 0.5},
                "window": ["S2"], "observations": {"S2": token}}

    def test_rejected_return_keeps_slot_open_and_evidence_intact(self):
        record = self.book.open_case(NARROW_CARD)
        case_id = record["case_id"]
        self.book.issue_recheck(case_id)
        bad = {"plan_id": "WO", "lamp": {"side": "east", "rise": 2.0},
               "window": ["S2"], "observations": {}}
        _, entry = self.book.accept_return(case_id, bad)
        self.assertEqual(entry["verdict"]["status"], "rejected")
        record = self.book.case(case_id)
        self.assertEqual(record["plan"]["status"], "awaiting_return")
        self.assertEqual(record["solution"]["profile_count"],
                         self.book.open_case(NARROW_CARD)["solution"]["profile_count"])
        self.assertEqual(record["extra_evidence"], [])

    def test_matching_return_pins_profile_with_window_evidence(self):
        record = self.book.open_case(NARROW_CARD)
        case_id = record["case_id"]
        before = record["solution"]["profile_count"]
        self.book.issue_recheck(case_id)
        # S2 进影（低角 rise=0.5）意味着西侧 S1=3 高于 S2，可把 S1/S2 关系钉死。
        _, entry = self.book.accept_return(case_id, self._window_return("shadow"))
        verdict = entry["verdict"]
        self.assertTrue(verdict["accepted"])
        self.assertIn(verdict["status"], ("fixed", "narrowed"))
        record = self.book.case(case_id)
        self.assertEqual(record["plan"]["status"], "closed")
        self.assertLessEqual(record["solution"]["profile_count"], before)
        if verdict["status"] == "fixed":
            self.assertEqual(len(record["solution"]["profiles"]), 1)
            self.assertIn("不能按全槽复拍名义放行", verdict["message"])

    def test_slot_cannot_be_reused_after_accepted_return(self):
        record = self.book.open_case(NARROW_CARD)
        case_id = record["case_id"]
        self.book.issue_recheck(case_id)
        self.book.accept_return(case_id, self._window_return("shadow"))
        with self.assertRaises(InvalidState):
            self.book.accept_return(case_id, self._window_return("lit"))

    def test_chinese_alias_tokens_normalize_before_resolve(self):
        record = self.book.open_case(NARROW_CARD)
        case_id = record["case_id"]
        before = record["solution"]["profile_count"]
        self.book.issue_recheck(case_id)
        alias_return = {"plan_id": "WO", "lamp": {"side": "east", "rise": 0.5},
                        "window": ["S2"], "observations": {"S2": "进影"}}
        _, entry = self.book.accept_return(case_id, alias_return)
        self.assertTrue(entry["verdict"]["accepted"])
        record = self.book.case(case_id)
        # 重解用的是归一化记号，存档里不应残留中文别名。
        stored = record["extra_evidence"][0]["observations"]["S2"]
        self.assertEqual(stored, "shadow")
        self.assertLessEqual(record["solution"]["profile_count"], before)

    def test_window_return_can_fix_profile_without_full_trench_release(self):
        record = self.book.open_case(FIXED_CARD)
        case_id = record["case_id"]
        self.assertEqual(record["solution"]["profile_count"], 2)
        record = self.book.issue_recheck(case_id)
        self.assertEqual(record["plan"]["decision"]["chosen"], "window")
        payload = {"plan_id": "WO", "lamp": {"side": "east", "rise": 0.5},
                   "window": ["S2"], "observations": {"S2": "shadow"}}
        _, entry = self.book.accept_return(case_id, payload)
        verdict = entry["verdict"]
        self.assertEqual(verdict["status"], "fixed")
        self.assertEqual(verdict["after_count"], 1)
        self.assertEqual(verdict["fixed_profile"], {"S1": 0, "S2": 0, "S3": 2})
        self.assertIn("不得按全槽复拍名义放行", verdict["message"])
        record = self.book.case(case_id)
        self.assertEqual(record["solution"]["profile_count"], 1)

    def test_contradiction_return_preserves_original_solution(self):
        record = self.book.open_case(CONTRADICTION_CARD)
        case_id = record["case_id"]
        original_count = record["solution"]["profile_count"]
        record = self.book.issue_recheck(case_id)
        self.assertEqual(record["plan"]["decision"]["chosen"], "window")
        # ('shadow','shadow','shadow') 不在原证允许的三种窗内签名里，必然冲突。
        impossible = {
            "plan_id": "WO", "lamp": {"side": "east", "rise": 0.5},
            "window": ["S2", "S3", "S4"],
            "observations": {"S2": "shadow", "S3": "shadow", "S4": "shadow"},
        }
        _, entry = self.book.accept_return(case_id, impossible)
        self.assertEqual(entry["verdict"]["status"], "contradiction")
        self.assertFalse(entry["verdict"]["consumed"])
        record = self.book.case(case_id)
        self.assertEqual(record["solution"]["profile_count"], original_count)
        self.assertEqual(record["extra_evidence"], [])


if __name__ == "__main__":
    unittest.main()
