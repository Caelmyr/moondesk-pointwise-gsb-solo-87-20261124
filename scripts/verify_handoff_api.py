"""端到端验证交接账本的 HTTP 接口、持久化与输入拒绝规则。"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/workspace")

from PIL import Image

from image_lab import create_app
from moondesk import analysis
from moondesk.store import Library

W, H = 32, 20
LUMA = [120, 20, 20, 80, 90, 68, 85, 50, 50, 50,
        72, 95, 72, 88, 30, 30, 30, 55, 75, 55,
        60, 20, 20, 20, 48, 20, 20, 20, 20, 20, 20, 20]


def make_image():
    image = Image.new("RGB", (W, H))
    pixels = image.load()
    for x, value in enumerate(LUMA):
        for y in range(H):
            pixels[x, y] = (value, value, value)
    return image


def settings_for(threshold, line=(0, 10, 29, 10)):
    return {
        "light": "a", "threshold": threshold, "arcsec_per_pixel": 1, "sun_side": "left",
        "inspect": [0, 0, W, H], "disk": [2, 0, W, H],
        "bright": [2, 0, 3, 1], "dark": [0, 0, 1, 1], "line": list(line),
    }


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "data"
        app = create_app(root / "preparation")
        from moondesk.web import install
        install(app, root / "observations")
        client = app.test_client()

        library = Library(root / "observations")
        panel = library.create("接口验证观测", {"a": (make_image(), "probe.png")},
                               settings_for(66))
        panel_id = panel["id"]
        report_ids = []
        for threshold in (66, 45, 70):
            result = analysis.report(library, panel, settings_for(threshold), "profile")
            _, saved = library.retain(panel_id, panel["revision"], result)
            panel = library.panel(panel_id)
            report_ids.append(saved["id"])

        failures = []

        def check(name, condition, detail=""):
            print(f"[{'PASS' if condition else 'FAIL'}] {name}"
                  + ("" if condition else f" -> {detail}"))
            if not condition:
                failures.append(name)

        # 1. 建账本
        response = client.post(f"/moon/panels/{panel_id}/handoffs",
                               json={"reports": report_ids})
        check("POST 建账本返回 201", response.status_code == 201, response.status_code)
        ledger = response.get_json()
        handoff_id = ledger["id"]
        check("账本含三档报告与门槛",
              [r["threshold"] for r in ledger["reports"]] == [66, 45, 70])
        check("账本记录同一原片指纹与剖线",
              ledger["source"]["line"] == [0, 10, 29, 10] and ledger["source"]["light"] == "a")

        # 2. 列表与详情（重开可查）
        listing = client.get(f"/moon/panels/{panel_id}/handoffs").get_json()
        check("列表能查回账本", any(item["id"] == handoff_id for item in listing))
        reopened = client.get(f"/moon/panels/{panel_id}/handoffs/{handoff_id}").get_json()
        check("重开详情与建账内容一致",
              reopened["slips"]["2"] == ledger["slips"]["2"])

        # 3. 单张条查询：具名/合源/新号
        slip = client.get(
            f"/moon/panels/{panel_id}/handoffs/{handoff_id}/slips/T2-S1").get_json()
        check("合源条可查回来路号 1、2 且无具名号",
              slip["kind"] == "collective" and slip["origins"] == [1, 2]
              and slip["number"] is None)
        slip_named = client.get(
            f"/moon/panels/{panel_id}/handoffs/{handoff_id}/slips/T3-S3").get_json()
        check("具名条只替号2过站",
              slip_named["kind"] == "named" and slip_named["number"] == 2)

        # 4. 单号档案：签给谁、哪几站证明
        record = client.get(
            f"/moon/panels/{panel_id}/handoffs/{handoff_id}/numbers/1").get_json()
        check("号1档案含三档证据站",
              [s["x"] for s in record["number_record"]["evidence"]["3"]] == [3, 4, 6])
        check("号1档案能查回三张相关条",
              [s["id"] for s in record["slips"]] == ["T2-S1", "T3-S1", "T3-S2"])
        check("号1没有个体峰值（合纹峰只记合纹读数）",
              record["individual_peak"] is None
              and any(p["numbers"] == [1, 2] for p in record["merged_peak_readings"]))
        record3 = client.get(
            f"/moon/panels/{panel_id}/handoffs/{handoff_id}/numbers/3").get_json()
        check("号3有个体峰值读数 75 @ x18",
              record3["individual_peak"]["peak_luma"] == 75
              and record3["individual_peak"]["peak_stations"] == [{"x": 18, "y": 10}])

        # 5. 拒绝规则
        bad_cases = [
            ("存档数量不对", {"reports": report_ids[:2]}, 400),
            ("存档重复", {"reports": [report_ids[0], report_ids[0], report_ids[1]]}, 400),
            ("请求体缺字段", {}, 400),
        ]
        for name, payload, expected in bad_cases:
            reply = client.post(f"/moon/panels/{panel_id}/handoffs", json=payload)
            check(f"拒绝：{name}", reply.status_code == expected, reply.status_code)

        # 非水平剖线
        tilted = settings_for(66, line=(0, 10, 29, 11))
        result = analysis.report(library, panel, tilted, "profile")
        _, saved = library.retain(panel_id, panel["revision"], result)
        panel = library.panel(panel_id)
        reply = client.post(f"/moon/panels/{panel_id}/handoffs",
                            json={"reports": [saved["id"], report_ids[1], report_ids[2]]})
        check("拒绝：非水平剖线", reply.status_code == 400 and "水平" in reply.get_json()["error"])

        # 门槛重复
        duplicate = analysis.report(library, panel, settings_for(66), "profile")
        _, saved_dup = library.retain(panel_id, panel["revision"], duplicate)
        panel = library.panel(panel_id)
        reply = client.post(f"/moon/panels/{panel_id}/handoffs",
                            json={"reports": [saved_dup["id"], report_ids[0], report_ids[1]]})
        check("拒绝：三个门槛不互异", reply.status_code == 400 and "门槛" in reply.get_json()["error"])

        # 非剖线模式存档
        illumination = analysis.report(
            library, panel, settings_for(66), "illumination")
        _, saved_ill = library.retain(panel_id, panel["revision"], illumination)
        panel = library.panel(panel_id)
        reply = client.post(f"/moon/panels/{panel_id}/handoffs",
                            json={"reports": [saved_ill["id"], report_ids[1], report_ids[2]]})
        check("拒绝：非剖线存档", reply.status_code == 400)

        # 剖线端点不同
        shortened = settings_for(66, line=(0, 10, 28, 10))
        result = analysis.report(library, panel, shortened, "profile")
        _, saved_line = library.retain(panel_id, panel["revision"], result)
        panel = library.panel(panel_id)
        reply = client.post(f"/moon/panels/{panel_id}/handoffs",
                            json={"reports": [saved_line["id"], report_ids[1], report_ids[2]]})
        check("拒绝：剖线端点不一致", reply.status_code == 400 and "剖线" in reply.get_json()["error"])

        # 换了源图层（不同原片指纹）
        other_image = Image.new("RGB", (W, H), (12, 12, 12))
        library.set_companion(panel_id, panel["revision"], other_image, "other.png",
                              {"project": "external", "result": "prepared"})
        panel = library.panel(panel_id)
        other_light = settings_for(66)
        other_light["light"] = "b"
        result = analysis.report(library, panel, other_light, "profile")
        _, saved_light = library.retain(panel_id, panel["revision"], result)
        reply = client.post(f"/moon/panels/{panel_id}/handoffs",
                            json={"reports": [saved_light["id"], report_ids[1], report_ids[2]]})
        check("拒绝：不是同一张原照", reply.status_code == 400 and "原照" in reply.get_json()["error"])

        # 不存在的条号 / 复找号
        check("查不存在的条号返回 400",
              client.get(f"/moon/panels/{panel_id}/handoffs/{handoff_id}/slips/T9-S9").status_code == 400)
        check("查不存在的复找号返回 400",
              client.get(f"/moon/panels/{panel_id}/handoffs/{handoff_id}/numbers/99").status_code == 400)

        # 越权：别的 panel 不能读这个账本
        other = library.create("另一观测", {"a": (make_image(), "probe2.png")}, settings_for(66))
        check("跨观测读取账本返回 404",
              client.get(f"/moon/panels/{other['id']}/handoffs/{handoff_id}").status_code == 404)

        # 账本落盘文件存在且为 JSON
        path = root / "observations" / "handoffs" / f"{handoff_id}.json"
        check("账本已持久化到 handoffs 目录", path.is_file())
        json.loads(path.read_text())

        if failures:
            print(f"\n{len(failures)} 项失败：{failures}")
            sys.exit(1)
        print("\n端到端接口验证全部通过。")


if __name__ == "__main__":
    main()
