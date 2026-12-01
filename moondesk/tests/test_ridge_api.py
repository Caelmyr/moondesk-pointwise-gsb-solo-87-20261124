"""剖线工单 HTTP 接口测试：走 Flask 测试客户端，不绑定真实端口。"""

import tempfile
import unittest
from pathlib import Path

from image_lab import create_app

from moondesk import ridge
from moondesk.web import install


def build_app():
    tmp = tempfile.TemporaryDirectory()
    app = create_app(Path(tmp.name) / "preparation")
    install(app, Path(tmp.name) / "observations")
    return app, tmp


class RidgeApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp_holder, self.tmp = build_app()
        self.client = self.tmp_holder.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_preview_reports_feasible_profiles(self):
        response = self.client.post("/moon/ridge/preview", json=ridge.SAMPLE_CARD)
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["solution"]["feasible"])
        self.assertGreater(body["solution"]["profile_count"], 1)

    def test_full_case_lifecycle_and_rejected_return_does_not_consume_slot(self):
        created = self.client.post("/moon/ridge/cases", json=ridge.SAMPLE_CARD).get_json()
        case_id = created["case_id"]

        recheck = self.client.post(f"/moon/ridge/cases/{case_id}/recheck").get_json()
        chosen = recheck["plan"]["decision"]["chosen"]
        option = recheck["plan"]["options"][chosen]

        bad = {"plan_id": "x", "lamp": {"side": "east", "rise": option["rise"] + 1},
               "window": option["window"], "observations": {}}
        verdict = self.client.post(f"/moon/ridge/cases/{case_id}/returns", json=bad).get_json()
        self.assertEqual(verdict["return"]["verdict"]["status"], "rejected")
        still_open = self.client.get(f"/moon/ridge/cases/{case_id}").get_json()
        self.assertEqual(still_open["plan"]["status"], "awaiting_return")

        # 第二次开单应被拒绝（窗口仍只等一张合证回片，不重开新单）。
        duplicate = self.client.post(f"/moon/ridge/cases/{case_id}/recheck")
        self.assertEqual(duplicate.status_code, 409)

    def test_invalid_workcard_returns_400(self):
        response = self.client.post("/moon/ridge/preview",
                                    json={"stations": [], "lights": {}})
        self.assertEqual(response.status_code, 400)

    def test_unknown_case_returns_404(self):
        response = self.client.get("/moon/ridge/cases/" + "0" * 32)
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
